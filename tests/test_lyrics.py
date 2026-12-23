import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from klangschmiede import lyrics, cli
from klangschmiede.engine import Cancelled, EngineError, set_cancel_event

RAW = {"language": "pl", "segments": [
    {"start": 1.25, "end": 2.5, "text": " Zaśpiewaj jeszcze ", "avg_logprob": -0.2, "no_speech_prob": 0.1},
    {"start": 2.5, "end": 4.001, "text": " dziś ", "avg_logprob": -1.2, "no_speech_prob": 0.1},
]}


class LyricsTest(unittest.TestCase):
    def test_formats(self):
        result = lyrics.parse_result(RAW)
        self.assertEqual(result.text(), "Zaśpiewaj jeszcze\ndziś [unsicher]")
        self.assertIn("[00:00:01] Zaśpiewaj", result.text(True))
        self.assertIn("00:00:02,500 --> 00:00:04,001", result.srt())
        self.assertEqual(lyrics.parse_result({"language": "pl", "segments": []}).srt(), "")

    def test_bad_time(self):
        for start in [-1, float("nan"), 6]:
            with self.subTest(start=start), self.assertRaises(ValueError):
                lyrics.parse_result({"language": "pl", "segments": [{**RAW["segments"][0], "start": start}]})

    def test_save_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "song.mp3"
            source.write_bytes(b"original")
            dest = Path(tmp) / "lyrics.txt"
            lyrics.save_text(dest, "Święta", source)
            self.assertEqual(dest.read_text(), "Święta")
            with self.assertRaises(FileExistsError):
                lyrics.save_text(dest, "new", source)
            with self.assertRaises(ValueError):
                lyrics.save_text(source, "new", source)
            alias = Path(tmp) / "alias.txt"
            alias.hardlink_to(source)
            with self.assertRaises(ValueError):
                lyrics.save_text(alias, "new", source)
            self.assertEqual(source.read_bytes(), b"original")

    def test_offline_missing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(lyrics, "VENV", Path(tmp) / "missing"):
            with self.assertRaisesRegex(EngineError, "nicht installiert"):
                lyrics._ensure_backend(lambda _: None, False)

    def test_cancel_subprocess(self):
        event = threading.Event()
        timer = threading.Timer(0.2, event.set)
        set_cancel_event(event)
        timer.start()
        try:
            with self.assertRaises(Cancelled):
                lyrics._run([sys.executable, "-c", "import time; time.sleep(20)"], lambda _: None)
        finally:
            set_cancel_event(None)
            timer.cancel()
            timer.join()

    def test_worker_pipeline_with_fake_model(self):
        # Exercise the actual process boundary and result transport without any downloads.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = root / "faster_whisper.py"
            module.write_text("""
import os
from types import SimpleNamespace
class WhisperModel:
    def __init__(self, model, **kwargs):
        assert model == "medium"
        assert kwargs["device"] == "cpu"
        assert kwargs["local_files_only"]
        assert os.environ["HF_HUB_OFFLINE"] == "1"
    def transcribe(self, source, **kwargs):
        assert kwargs["language"] == "pl"
        assert kwargs["task"] == "transcribe"
        return iter([SimpleNamespace(start=1.0, end=2.0, text="Święta", avg_logprob=-0.2,
                                     no_speech_prob=0.1)]), SimpleNamespace(language="pl")
""", encoding="utf-8")
            source = root / "song.mp3"
            source.write_bytes(b"fixture")
            venv = root / "venv"
            (venv / "bin").mkdir(parents=True)
            (venv / "bin/python").symlink_to(sys.executable)
            with patch.object(lyrics, "VENV", venv), patch.object(lyrics, "CACHE", root / "cache"), \
                 patch.dict(os.environ, {"PYTHONPATH": str(root)}):
                result = lyrics.transcribe(source, language="pl", allow_download=False)
                self.assertEqual(result.text(), "Święta")
            self.assertEqual(source.read_bytes(), b"fixture")

    def test_cli_separate_mode(self):
        with patch.object(lyrics, "transcribe", return_value=lyrics.parse_result(RAW)) as fake, \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["--liedtext", "song.mp3", "--sprache", "pl", "--offline"]), 0)
            self.assertIn("Zaśpiewaj", out.getvalue())
            self.assertEqual(fake.call_args.kwargs["language"], "pl")
            self.assertFalse(fake.call_args.kwargs["allow_download"])
