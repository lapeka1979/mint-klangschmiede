"""Local lyric transcription. No song is sent to a service."""
from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .engine import Cancelled, EngineError, _cancelled

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "mint-klangschmiede"
VENV = DATA / "lyrics-venv"
CACHE = DATA / "lyrics-modelle"
MODELS = ("small", "medium", "large-v3")
LANGUAGES = ("auto", "pl", "de", "en", "tr", "ro", "es", "fr", "it")
PACKAGE = "faster-whisper>=1.1,<2"


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    text: str
    uncertain: bool


@dataclass(frozen=True)
class Transcript:
    language: str
    lines: tuple[Line, ...]

    def text(self, timestamps=False):
        return "\n".join(
            (f"[{_stamp(line.start)}] " if timestamps else "")
            + line.text + (" [unsicher]" if line.uncertain else "")
            for line in self.lines
        )

    def srt(self):
        return "\n\n".join(
            f"{i}\n{_stamp(line.start, True)} --> {_stamp(line.end, True)}\n"
            + line.text + (" [unsicher]" if line.uncertain else "")
            for i, line in enumerate(self.lines, 1)
        ) + ("\n" if self.lines else "")


def _stamp(seconds, srt=False):
    ms = round(seconds * 1000)
    hours, ms = divmod(ms, 3600000)
    minutes, ms = divmod(ms, 60000)
    secs, ms = divmod(ms, 1000)
    return (f"{hours:02}:{minutes:02}:{secs:02},{ms:03}" if srt
            else f"{hours:02}:{minutes:02}:{secs:02}")


def parse_result(raw):
    lines = []
    for item in raw["segments"]:
        start, end = float(item["start"]), float(item["end"])
        prob, silence = float(item["avg_logprob"]), float(item["no_speech_prob"])
        if not all(map(math.isfinite, (start, end, prob, silence))) or start < 0 or end <= start:
            raise ValueError("Ungültige Zeit- oder Erkennungswerte.")
        text = " ".join(item["text"].split())
        if text:
            lines.append(Line(start, end, text, prob < -0.8 or silence > 0.5))
    return Transcript(str(raw["language"]), tuple(lines))


def _python():
    return VENV / "bin" / "python"


def _stop(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        process.wait()


def _run(args, progress, env=None, timeout=7200):
    """Cancellable subprocess with bounded log memory; kills child group on cancel."""
    if _cancelled():
        raise Cancelled("Abgebrochen.")
    with tempfile.TemporaryFile() as output:
        p = subprocess.Popen([str(a) for a in args], stdout=output, stderr=subprocess.STDOUT,
                             env=env, start_new_session=True)
        deadline = time.monotonic() + timeout
        offset = 0
        last = ""
        try:
            while True:
                if _cancelled():
                    raise Cancelled("Abgebrochen.")
                if time.monotonic() > deadline:
                    raise EngineError("Zeitlimit der Liedtexterkennung überschritten.")
                # pread leaves the child's output file position unchanged.
                chunk = os.pread(output.fileno(), 16384, offset)
                offset += len(chunk)
                if chunk:
                    text = chunk.decode("utf-8", errors="replace").strip()
                    if text:
                        last = (last + "\n" + text)[-1200:]
                        progress(text.splitlines()[-1][-300:])
                if p.poll() is not None and not chunk:
                    if p.returncode:
                        raise EngineError(last or f"KI-Prozess fehlgeschlagen (Code {p.returncode}).")
                    return
                time.sleep(0.1)
        finally:
            if p.poll() is None:
                _stop(p)


def _ensure_backend(progress, allow_download):
    if _python().is_file():
        try:
            _run([_python(), "-c", "import faster_whisper"], lambda _: None, timeout=60)
            return
        except EngineError:
            pass
    if not allow_download:
        raise EngineError("Whisper ist noch nicht installiert. Einmalig Downloads erlauben.")
    progress("Lokale Python-Umgebung wird eingerichtet …")
    VENV.parent.mkdir(parents=True, exist_ok=True)
    if not _python().is_file():
        _run([sys.executable, "-m", "venv", VENV], progress, timeout=300)
    progress("Whisper wird einmalig installiert …")
    _run([_python(), "-m", "pip", "install", "--disable-pip-version-check", "--progress-bar", "off",
          PACKAGE], progress)
    _run([_python(), "-c", "import faster_whisper"], lambda _: None, timeout=60)


def transcribe(source, *, language="auto", model="medium", isolate=False,
               allow_download=True, progress=None):
    """Transcribe in a separate process, optionally using existing Demucs vocals."""
    if language not in LANGUAGES or model not in MODELS:
        raise ValueError("Unbekannte Sprache oder Modellgröße.")
    source = Path(source).resolve(strict=True)
    if not source.is_file():
        raise ValueError("Bitte eine Audiodatei wählen.")
    say = progress or (lambda _: None)
    if isolate:
        from . import stems
        if not stems.is_installed():
            raise EngineError("Gesangstrennung benötigt den installierten Demucs-Profi-Modus.")
        if not allow_download:
            raise EngineError("Gesangstrennung kann ein Demucs-Modell nachladen. Offline bitte deaktivieren.")
    _ensure_backend(say, allow_download)
    CACHE.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, HF_HUB_DISABLE_TELEMETRY="1")
    if not allow_download:
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    with tempfile.TemporaryDirectory(prefix="klangschmiede-lyrics-") as tmp:
        audio = source
        if isolate:
            audio = stems.separate(str(source), tmp, lambda msg, _: say(msg))["vocals"]
        result = Path(tmp) / "result.json"
        _run([_python(), Path(__file__).with_name("lyrics_worker.py"), audio, model,
              language, CACHE, result, "0" if allow_download else "1"], say, env=env)
        if _cancelled():
            raise Cancelled("Abgebrochen.")
        if not result.is_file():
            raise EngineError("Die KI lieferte kein Ergebnis.")
        return parse_result(json.loads(result.read_text(encoding="utf-8")))


def save_text(destination, text, source):
    """Never overwrite the original audio, including symlinks or hardlinks."""
    destination, source = Path(destination), Path(source)
    if destination.resolve() == source.resolve() or (
        destination.exists() and source.exists() and destination.samefile(source)
    ):
        raise ValueError("Die Originaldatei darf nicht überschrieben werden.")
    # Exclusive creation avoids replacing existing files or following symlinks.
    with destination.open("x", encoding="utf-8") as file:
        file.write(text)
