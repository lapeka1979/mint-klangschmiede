"""Vergleichs- und Export-Regressionen mit synthetischen Signalen."""
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from klangschmiede.comparison import ORIGINAL, render_comparison, save_variant
from klangschmiede.engine import (PRESETS, Cancelled, analyze,
                                  resolve_song_settings, set_cancel_event)
from klangschmiede.match import decode


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "song.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "aevalsrc=if(lt(t\\,1)\\,0\\,0.12*sin(2*PI*(220*t+10*t*t))):s=44100:d=9",
                        "-c:a", "pcm_s24le", str(self.source)], check=True)
        self.original = replace(PRESETS["Originalgetreu"], formats=("wav",))
        self.dynamic = replace(PRESETS["Dynamic & Punch"], formats=("wav",),
                               preserve_level=False, target_lufs=-15, trim_silence=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_comparison_common_timeline_loudness_and_save(self):
        before = self.source.read_bytes()
        comparison = render_comparison(str(self.source),
                                       {"Unverändert": self.original, "Dynamisch": self.dynamic},
                                       seconds=3, start_fraction=0.4)
        try:
            self.assertTrue(comparison.matched)
            self.assertGreater(comparison.source_start, 1)
            self.assertEqual(list(comparison.clips), [ORIGINAL, "Unverändert", "Dynamisch"])
            levels = [analyze(str(path)).lufs for path in comparison.clips.values()]
            self.assertLess(max(levels)-min(levels), 0.3)
            from klangschmiede.blind import prepare
            blind = prepare(comparison, shuffle=lambda names: names.reverse())
            self.assertEqual(blind.names[0], "Dynamisch")
            self.assertLessEqual(max(blind.levels)-min(blind.levels), 0.3)
            self.assertTrue(all(g <= 0 for g in comparison.gains.values()))
            x = decode(str(comparison.original), 44100)
            y = decode(str(comparison.clips["Dynamisch"]), 44100)
            n = min(len(x), len(y))
            # Ein Chirp deckt bereits kleine Zeitversätze auf.
            self.assertGreater(np.corrcoef(x[:n, 0], y[:n, 0])[0, 1], 0.99)
            expected = comparison.exports["Dynamisch"].read_bytes()
            one = save_variant(comparison, "Dynamisch", str(self.root / "out"))
            two = save_variant(comparison, "Dynamisch", str(self.root / "out"))
            self.assertNotEqual(one, two)
            self.assertEqual(one.read_bytes(), expected)
            self.assertEqual(two.read_bytes(), expected)
            self.assertEqual(self.source.read_bytes(), before)
        finally:
            comparison.cleanup()
        self.assertFalse(Path(comparison.folder).exists())

    def test_cancelled_removes_temp_directory(self):
        import threading
        event = threading.Event()
        event.set()
        set_cancel_event(event)
        try:
            with patch("klangschmiede.comparison.tempfile.mkdtemp",
                       return_value=str(self.root / "cancelled")):
                (self.root / "cancelled").mkdir()
                with self.assertRaises(Cancelled):
                    render_comparison(str(self.source), {"Master": self.original})
            self.assertFalse((self.root / "cancelled").exists())
        finally:
            set_cancel_event(None)

    def test_album_and_auto_settings_apply_same_rules(self):
        from klangschmiede.advisor import Advice
        settings = PRESETS["Dynamisch (−16 LUFS)"]
        with patch("klangschmiede.advisor.recommend",
                   return_value=Advice(changes={"compression": 0.0, "mono_bass": False})):
            resolved = resolve_song_settings(str(self.source), settings, True,
                                             {str(self.source): -17.5})
        self.assertEqual(resolved.compression, 0)
        self.assertFalse(resolved.mono_bass)
        self.assertEqual(resolved.target_lufs, -17.5)
        self.assertFalse(resolved.preserve_level)
        bypass = resolve_song_settings(str(self.source), self.original, True,
                                       {str(self.source): -17.5})
        self.assertEqual(bypass, self.original)

    def test_unmatched_silence_does_not_attenuate_other_audio(self):
        src = self.root / "silence.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=44100:cl=mono", "-t", "2", str(src)], check=True)
        result = render_comparison(str(src), {"Original": self.original}, seconds=1)
        try:
            self.assertFalse(result.matched)
            self.assertEqual(list(result.gains.values()), [0.0, 0.0])
        finally:
            result.cleanup()
