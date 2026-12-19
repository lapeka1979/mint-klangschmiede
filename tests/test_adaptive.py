"""Adaptive Kandidatenwahl: Messkriterien, kein subjektiver Hörtest."""
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from klangschmiede.adaptive import (BASELINE, PEAK_ONLY, build_candidates, evaluate,
                                   intensities, render_adaptive, combined_settings, band_profiles,
                                   evaluate_windows, select_window_plan, planned_settings, WindowCheck)
from klangschmiede.diagnostics import Diagnosis, Region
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
        with patch("klangschmiede.adaptive.diagnostics.inspect",
                   return_value=Diagnosis(10, [], 10, 12, Analysis(-14, -3, 5))):
            variants, values, enabled, _ = build_candidates("test.wav", "wav", 35)
        self.assertEqual(list(variants), [BASELINE])
        self.assertEqual(values, {BASELINE: 0})
        self.assertFalse(enabled)

    def test_independent_planning_and_ineffective_band_excluded(self):
        diag = Diagnosis(12, [Region("demud",2,4,8), Region("tame_highs",6,8,9)],
                         12, 12, Analysis(-16,-3,8))
        with patch("klangschmiede.adaptive.diagnostics.inspect", return_value=diag):
            variants, values, enabled, notes = build_candidates("test.wav","wav",20)
        profiles = band_profiles(variants)
        self.assertEqual(len(variants), 5)
        self.assertTrue(all(len(p) == 1 for p in profiles.values() if p))
        reports = {n:report() for n in variants}
        effects = {n:{"demud":-0.01, "tame_highs":-0.4 if p.get("tame_highs") else 0}
                   for n,p in profiles.items() if p}
        result = evaluate(fake_comparison(reports),values,enabled,notes,effects,profiles)
        self.assertEqual(result.recommended, "10 % · Höhen")
        self.assertIsNone(combined_settings(result,variants,diag.correction_regions()))
        effects["20 % · Tiefmitten"] = {"demud":-0.3,"tame_highs":0}
        result = evaluate(fake_comparison(reports),values,enabled,notes,effects,profiles)
        name, settings, p = combined_settings(result,variants,diag.correction_regions())
        self.assertEqual(settings.dynamic_amounts, {"demud":.2,"tame_highs":.1})
        self.assertEqual(p,20)
        variants[name] = settings
        values[name]=p
        reports[name]=report()
        profiles=band_profiles(variants)
        effects[name]={"demud":-0.3,"tame_highs":-0.01}
        result=evaluate(fake_comparison(reports),values,enabled,notes,effects,profiles)
        self.assertNotEqual(result.recommended,name)
        effects[name]["tame_highs"]=-0.4
        result=evaluate(fake_comparison(reports),values,enabled,notes,effects,profiles)
        self.assertEqual(result.recommended,name)
        # Re-evaluation must never grant a combined recommendation when one
        # corresponding single candidate produces a warning.
        reports["20 % · Tiefmitten"]=report(warning=True)
        result=evaluate(fake_comparison(reports),values,enabled,notes,effects,profiles)
        self.assertNotEqual(result.recommended,name)

    def test_window_plan_excludes_ineffective_or_damaged_regions(self):
        regions = {"tame_highs":((2.,4.),(6.,8.),(10.,12.))}
        diag = Diagnosis(14,[Region("tame_highs",a,b,9) for a,b in regions["tame_highs"]],
                         14,12,Analysis(-16,-3,8))
        with patch("klangschmiede.adaptive.diagnostics.inspect",return_value=diag):
            variants,values,enabled,notes=build_candidates("test.wav","wav",20)
        a,b,c = [("tame_highs",x,y) for x,y in regions["tame_highs"]]
        checks={"10 % · Höhen":{a:WindowCheck(-.3),b:WindowCheck(-.05),c:WindowCheck(-.4,("Stereo",))},
                "20 % · Höhen":{a:WindowCheck(-.6),b:WindowCheck(-.25),c:WindowCheck(None)}}
        reports={n:report() for n in variants}
        result=evaluate_windows(fake_comparison(reports),values,enabled,notes,checks,variants,regions)
        self.assertIsNone(result.recommended)
        plan=select_window_plan(result)
        self.assertEqual(plan,{a:10,b:20})
        settings=planned_settings(variants,plan)
        self.assertEqual(settings.dynamic_windows,{"tame_highs":((2.,4.,.1),(6.,8.,.2))})
        variants["Gezielte Zeitfenster"]=settings
        values["Gezielte Zeitfenster"]=20
        reports["Gezielte Zeitfenster"]=report()
        checks["Gezielte Zeitfenster"]={a:WindowCheck(-.3),b:WindowCheck(-.25),c:WindowCheck(0.)}
        result=evaluate_windows(fake_comparison(reports),values,enabled,notes,checks,variants,regions)
        self.assertEqual(result.recommended,"Gezielte Zeitfenster")
        checks["Gezielte Zeitfenster"][c]=WindowCheck(.25)
        result=evaluate_windows(fake_comparison(reports),values,enabled,notes,checks,variants,regions)
        self.assertIsNone(result.recommended)
        checks["Gezielte Zeitfenster"][c]=WindowCheck(0.)
        checks["Gezielte Zeitfenster"][b]=WindowCheck(-.05)
        result=evaluate_windows(fake_comparison(reports),values,enabled,notes,checks,variants,regions)
        self.assertIsNone(result.recommended)

    def test_combination_actual_render_reuses_single_exports(self):
        from klangschmiede import comparison as comp
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/"dual.wav"
            t = np.arange(48000*12)/48000
            x = .12*np.sin(2*np.pi*1000*t) + .065*np.sin(2*np.pi*300*t)*((t>=2)&(t<4))
            x += .065*np.sin(2*np.pi*7000*t)*((t>=6)&(t<8))
            x = np.stack([x,x],axis=1).astype(np.float32)
            subprocess.run(["ffmpeg","-v","error","-f","f32le","-ar","48000","-ac","2",
                            "-i","-","-c:a","pcm_s24le",str(src)],input=x.tobytes(),check=True)
            data = src.read_bytes()
            with patch("klangschmiede.comparison.master_file", wraps=comp.master_file) as render:
                result = render_adaptive(str(src),"wav",maximum=20,seconds=10)
            try:
                combinations = [c for c in result.candidates if len(c.band_strengths)==2]
                self.assertEqual(len(combinations),1,result.text())
                self.assertEqual(render.call_count,len(result.comparison.exports))
                self.assertTrue(all(p.exists() for p in result.comparison.exports.values()))
                self.assertEqual(src.read_bytes(),data)
            finally:
                result.cleanup()

    def test_real_render_and_full_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "source.wav"
            t = np.arange(48000 * 8) / 48000
            x = 0.08*np.sin(2*np.pi*440*t) + 0.22*np.sin(2*np.pi*7000*t)*((t>=2)&(t<4))
            x = np.stack([x, x], axis=1).astype(np.float32)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", "48000", "-ac", "2",
                            "-i", "-", "-c:a", "pcm_s24le", str(src)], input=x.tobytes(), check=True)
            data = src.read_bytes()
            # Real localized detection, rendering and measurement on the same artificial signal.
            result = render_adaptive(str(src), "wav", maximum=20, seconds=2)
            try:
                self.assertEqual(len(result.comparison.exports), 3)
                for name, path in result.comparison.exports.items():
                    self.assertTrue(path.exists())
                    self.assertIn(name, result.comparison.full_reports)
                    self.assertIn(name, result.comparison.reports)
                    self.assertGreater(result.comparison.full_reports[name].original.seconds, 7.9)
                    self.assertAlmostEqual(result.comparison.reports[name].original.seconds, 2, places=2)
                self.assertEqual(src.read_bytes(), data)
                if result.recommended:
                    saved = save_variant(result.comparison, result.recommended, folder)
                    self.assertTrue(saved.exists())
            finally:
                result.cleanup()
            self.assertFalse(Path(result.comparison.folder).exists())
