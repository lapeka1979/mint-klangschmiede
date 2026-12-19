"""Signalbezogene Tests für den Qualitätsbericht (keine subjektiven Hörnoten)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from klangschmiede.engine import EngineError, PRESETS, analyze
from klangschmiede.comparison import ORIGINAL, render_comparison
from klangschmiede.quality import compare_files, compare_signatures, signature


class QualityReportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.sr = 48000
        t = np.arange(self.sr * 3) / self.sr
        self.t = t
        # Ein musikalisch vereinfachtes Stereo-Signal mit Bässen, Mitten und Höhen.
        base = 0.1 * np.sin(2*np.pi*100*t) + 0.06*np.sin(2*np.pi*1000*t)
        high = 0.08*np.sin(2*np.pi*8000*t)
        self.x = np.stack((base + high, base - high), axis=1).astype(np.float32)
        self.src = self.write("original", self.x)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, x):
        path = str(self.dir / (name + ".wav"))
        channel_count = x.shape[1] if x.ndim > 1 else 1
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le",
                        "-ar", str(self.sr), "-ac", str(channel_count), "-i", "-",
                        "-c:a", "pcm_f32le", path], input=x.astype(np.float32).tobytes(), check=True)
        return path

    def test_constant_gain_does_not_change_sound_metrics(self):
        quiet = self.write("quiet", self.x * 0.25)
        a, b = signature(self.src), signature(quiet)
        report = compare_signatures(a, b, analyze(self.src), analyze(quiet), intensity=0.2)
        for key in a.bands_db:
            if a.bands_db[key] is not None:
                self.assertAlmostEqual(a.bands_db[key], b.bands_db[key], places=5)
        self.assertAlmostEqual(a.crest_db, b.crest_db, places=5)
        self.assertAlmostEqual(a.side_percent, b.side_percent, places=5)
        self.assertFalse(report.warnings)
        self.assertIsNone(report.suggested_intensity)
        self.assertLess(report.master_level.lufs - report.original_level.lufs, -11.9)
        json.dumps(report.json_data(), allow_nan=False)

    def test_treble_and_stereo_loss_are_detected(self):
        dull_mono = self.write("dull", np.mean(self.x, axis=1))
        report = compare_signatures(signature(self.src), signature(dull_mono),
                                    analyze(self.src), analyze(dull_mono), intensity=0.2)
        areas = {w.area for w in report.warnings}
        self.assertTrue({"Höhen", "Stereo", "Kanäle"}.issubset(areas), areas)
        self.assertEqual(report.suggested_intensity, 10)
        self.assertIn("10 %", report.text())

    def test_reduced_dynamics_is_detected(self):
        t = self.t
        tone = np.sin(2*np.pi*440*t)
        envelope = np.where(t < 1.5, 0.015, 0.4)
        src = self.write("dynamic", np.stack((tone*envelope, tone*envelope), axis=1))
        dest = self.write("flattened", np.stack((tone*0.15, tone*0.15), axis=1))
        report = compare_files(src, dest)
        self.assertIn("Dynamik", {w.area for w in report.warnings})

    def test_silence_is_not_scored(self):
        silent = self.write("silent", np.zeros_like(self.x))
        report = compare_files(silent, silent)
        self.assertIsNone(report.original.crest_db)
        self.assertEqual(report.warnings[0].area, "Messbarkeit")
        self.assertIsNone(report.suggested_intensity)
        json.dumps(report.json_data(), allow_nan=False)

    def test_comparison_report_before_level_matching(self):
        from dataclasses import replace
        s = replace(PRESETS["Dynamic & Punch"], target_lufs=-26,
                    preserve_level=False, formats=("wav",))
        result = render_comparison(self.src, {"Test": s}, seconds=2, level_match=True)
        try:
            self.assertIn("Test", result.reports)
            report = result.reports["Test"]
            self.assertEqual(report.original_level, result.analyses[ORIGINAL])
            self.assertEqual(report.master_level, result.analyses["Test"])
            self.assertAlmostEqual(analyze(str(result.clips["Test"])).lufs,
                                   analyze(str(result.original)).lufs, delta=0.3)
            self.assertGreater(abs(report.master_level.lufs-report.original_level.lufs), 1)
        finally:
            result.cleanup()

    def test_report_failure_does_not_break_audio_preview(self):
        from dataclasses import replace
        with patch("klangschmiede.comparison.signature", side_effect=EngineError("Testfehler")):
            result = render_comparison(self.src, {"Test": replace(PRESETS["Originalgetreu"], formats=("wav",))},
                                       seconds=1)
        try:
            self.assertTrue(result.master.exists())
            self.assertIn("Testfehler", result.report_errors["Test"])
        finally:
            result.cleanup()

    def test_file_pair_offsets_and_validation(self):
        report = compare_files(self.src, self.src, original_start=0.5,
                               master_start=0.5, seconds=1.5)
        self.assertAlmostEqual(report.original.seconds, 1.5, places=3)
        self.assertFalse(report.warnings)
        for value in [-1, float("nan")]:
            with self.assertRaises(EngineError):
                compare_files(self.src, self.src, original_start=value)
