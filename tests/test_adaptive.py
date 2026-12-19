"""Adaptive Kandidatenwahl: Messkriterien, kein subjektiver Hörtest."""
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from klangschmiede.adaptive import (BASELINE, PEAK_ONLY, build_candidates, evaluate,
                                   intensities, render_adaptive)
from klangschmiede.advisor import Advice
from klangschmiede.comparison import Comparison, ORIGINAL, save_variant
from klangschmiede.engine import Analysis, EngineError
from klangschmiede.quality import BANDS, Signature, compare_signatures


def report(before=-10, after=-10, peak=-2, warning=False):
    sig = Signature(30, 48000, 2, {name: -10 for name, _, _ in BANDS}, 9, 6, 12, 0.6,
                    {"demud": before, "tame_highs": -16})
    processed = replace(sig, focus_db={"demud": after, "tame_highs": -16},
                        rms_span_db=2 if warning else 6)
    return compare_signatures(sig, processed, Analysis(-14, -2, 5), Analysis(-14, peak, 5))


def fake_comparison(reports):
    levels = {ORIGINAL: Analysis(-14, -2, 5),
              **{name: r.master_level for name, r in reports.items() if r is not None}}
    return Comparison("source.wav", {}, {name: Path("fake.wav") for name in reports},
                      {}, levels, {}, True, "wav", 0, 30, "",
                      {n:r for n,r in reports.items() if r}, {},
                      {n:r for n,r in reports.items() if r}, {})


class AdaptiveTest(unittest.TestCase):
    def test_strength_bounds(self):
        self.assertEqual(intensities(35), [10, 20, 35])
        self.assertEqual(intensities(5), [5])
        self.assertEqual(intensities(50), [10, 20, 35, 50])
        for maximum in [-1, 0, 51, 35.5]:
            with self.assertRaises(EngineError):
                intensities(maximum)

    def test_choose_smallest_safe_effective_strength(self):
        variants = {BASELINE: report(), "10 %": report(after=-10.1),
                    "20 %": report(after=-10.3), "35 %": report(after=-11, warning=True)}
        result = evaluate(fake_comparison(variants),
                          {BASELINE: 0, "10 %": 10, "20 %": 20, "35 %": 35}, ["demud"], [])
        self.assertEqual(result.recommended, "20 %")
        self.assertIn("Auffällig", result.candidates[-1].status)
        self.assertIn("Keine eindeutige", result.candidates[1].status)

    def test_original_when_no_effect_or_missing_measurement(self):
        variants = {BASELINE: report(), "10 %": report(after=-10.05), "20 %": None}
        result = evaluate(fake_comparison(variants), {BASELINE:0, "10 %":10, "20 %":20}, ["demud"], [])
        self.assertIsNone(result.recommended)
        self.assertIn("Nicht zuverlässig", result.candidates[-1].status)

    def test_does_not_credit_codec_change(self):
        variants = {BASELINE: report(after=-11), "10 %": report(after=-11.05)}
        result = evaluate(fake_comparison(variants), {BASELINE:0, "10 %":10}, ["demud"], [])
        self.assertIsNone(result.recommended)
        self.assertAlmostEqual(result.candidates[-1].changes_db["demud"], -0.05)

    def test_peak_only_and_no_tonal_processing(self):
        variants = {BASELINE: report(peak=-0.5), PEAK_ONLY: report(peak=-1.1)}
        result = evaluate(fake_comparison(variants), {BASELINE:0, PEAK_ONLY:0}, [], [])
        self.assertEqual(result.recommended, PEAK_ONLY)

    def test_baseline_codec_warning_blocks_recommendation(self):
        variants = {BASELINE: report(warning=True), "10 %": report(after=-11)}
        result = evaluate(fake_comparison(variants), {BASELINE:0, "10 %":10}, ["demud"], [])
        self.assertIsNone(result.recommended)

    def test_local_warning_blocks_global_candidate(self):
        variants = {BASELINE: report(), "10 %": report(after=-11)}
        comparison = fake_comparison(variants)
        comparison.reports["10 %"] = report(after=-11, warning=True)
        result = evaluate(comparison, {BASELINE:0, "10 %":10}, ["demud"], [])
        self.assertIsNone(result.recommended)

    def test_no_useless_renders_when_no_advice(self):
        with patch("klangschmiede.adaptive.advisor.recommend", return_value=Advice()), \
             patch("klangschmiede.adaptive.analyze", return_value=Analysis(-14, -3, 5)):
            variants, values, enabled, _ = build_candidates("test.wav", "wav", 35)
        self.assertEqual(list(variants), [BASELINE])
        self.assertEqual(values, {BASELINE: 0})
        self.assertFalse(enabled)

    def test_real_render_and_full_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "source.wav"
            t = np.arange(48000 * 4) / 48000
            x = 0.08*np.sin(2*np.pi*440*t) + 0.22*np.sin(2*np.pi*7000*t)*((t>1)&(t<2.8))
            x = np.stack([x, x], axis=1).astype(np.float32)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", "48000", "-ac", "2",
                            "-i", "-", "-c:a", "pcm_s24le", str(src)], input=x.tobytes(), check=True)
            data = src.read_bytes()
            # Deterministic target: selection algorithm is tested against actual
            # rendering rather than relying on a genre heuristic for a test tone.
            with patch("klangschmiede.adaptive.advisor.recommend",
                       return_value=Advice(changes={"tame_highs": True})):
                result = render_adaptive(str(src), "wav", maximum=20, seconds=2)
            try:
                self.assertEqual(len(result.comparison.exports), 3)
                for name, path in result.comparison.exports.items():
                    self.assertTrue(path.exists())
                    self.assertIn(name, result.comparison.full_reports)
                    self.assertIn(name, result.comparison.reports)
                    self.assertGreater(result.comparison.full_reports[name].original.seconds, 3.9)
                    self.assertAlmostEqual(result.comparison.reports[name].original.seconds, 2, places=2)
                self.assertEqual(src.read_bytes(), data)
                if result.recommended:
                    saved = save_variant(result.comparison, result.recommended, folder)
                    self.assertTrue(saved.exists())
            finally:
                result.cleanup()
            self.assertFalse(Path(result.comparison.folder).exists())
