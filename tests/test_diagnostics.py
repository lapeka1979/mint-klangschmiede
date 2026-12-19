"""Zeitliche Diagnostik und Maskierung mit deterministischen Testsignalen."""
import unittest
from unittest.mock import patch
import numpy as np

from klangschmiede.diagnostics import inspect_samples, Diagnosis, ListeningHint
from klangschmiede.dynamics import HARSH, apply_band, process
from klangschmiede.engine import Analysis, Cancelled, EngineError
from klangschmiede.adaptive import measure_local_effects, choose_preview_fraction, BASELINE
from types import SimpleNamespace
from pathlib import Path


class DiagnosticsTest(unittest.TestCase):
    rate = 24000

    def signal(self, duration=10, burst=(3, 5), freq=7000, opposite=False):
        t = np.arange(self.rate * duration) / self.rate
        base = 0.12*np.sin(2*np.pi*440*t)
        extra = 0.18*np.sin(2*np.pi*freq*t)*((t>=burst[0]) & (t<burst[1]))
        return np.stack((base+extra, base-extra if opposite else base+extra), axis=1).astype(np.float32)

    def test_detect_highs_time_and_antiphase(self):
        for opposite in (False, True):
            report = inspect_samples(self.signal(opposite=opposite), self.rate)
            self.assertEqual(report.correction_regions(), {"tame_highs": ((3., 5.),)})
            self.assertEqual(report.active_windows, 10)
            self.assertIn("3.0–5.0 s", report.text())

    def test_no_constant_or_isolated_event_and_no_silence(self):
        for x in (self.signal(burst=(0, 10)), self.signal(burst=(3, 4)),
                  np.zeros((self.rate*8, 2), dtype=np.float32)):
            self.assertFalse(inspect_samples(x, self.rate).regions)
        self.assertFalse(inspect_samples(self.signal(duration=4, burst=(1,3)), self.rate).regions)

    def test_bass_is_only_hint_and_dynamics_not_inferred_proof(self):
        report = inspect_samples(self.signal(freq=100), self.rate, Analysis(-8, -1, 2))
        self.assertTrue(any(r.band == "bass" for r in report.regions))
        self.assertFalse(report.correction_regions())
        self.assertIn("keine gesicherte diagnose", report.text().lower())

    def test_presence_loss_only_hint(self):
        t = np.arange(self.rate*10)/self.rate
        x = 0.1*np.sin(2*np.pi*440*t) + 0.13*np.sin(2*np.pi*3000*t)*((t<3)|(t>=5))
        report = inspect_samples(x[:, None], self.rate)
        self.assertTrue(any(r.band == "presence_low" and r.start == 3 and r.end == 5
                            and r.excess_db < -6 for r in report.regions))
        self.assertFalse(report.correction_regions())

    def test_gain_invariance_and_low_sample_rate(self):
        x = self.signal()
        self.assertEqual(inspect_samples(x, self.rate).correction_regions(),
                         inspect_samples(x*0.1, self.rate).correction_regions())
        low = x[::3]
        self.assertNotIn("tame_highs", inspect_samples(low, self.rate//3).correction_regions())

    def short_signal(self, bursts, tonal=False, opposite=False):
        from scipy import signal
        t = np.arange(self.rate*10)/self.rate
        base = .12*np.sin(2*np.pi*440*t)
        if tonal:
            extra = .18*np.sin(2*np.pi*7000*t)
        else:
            rng = np.random.default_rng(2029)
            extra = signal.sosfiltfilt(signal.butter(4,[5500,9000],fs=self.rate,btype="bandpass",output="sos"),rng.normal(size=len(t)))
            extra = .10*extra/np.std(extra)
        gate = np.zeros(len(t),dtype=bool)
        for a,b in bursts:
            gate |= (t>=a)&(t<b)
        extra *= gate
        return np.stack((base+extra,base-extra if opposite else base+extra),axis=1).astype(np.float32)

    def test_short_broadband_and_tonal_are_separated_and_only_hints(self):
        bursts = [(2.,2.25),(6.,6.25)]
        for opposite in (False,True):
            broad = self.short_signal(bursts,opposite=opposite)
            report = inspect_samples(broad,self.rate)
            self.assertEqual([h.kind for h in report.hints],["broad_high","broad_high"])
            self.assertAlmostEqual(report.hints[0].start,2.,places=2)
            self.assertAlmostEqual(report.hints[1].end,6.25,places=2)
            self.assertFalse(report.correction_regions())
            quieter = inspect_samples(broad*.1,self.rate)
            self.assertEqual([(h.kind,h.start,h.end) for h in report.hints],[(h.kind,h.start,h.end) for h in quieter.hints])
        tonal = inspect_samples(self.short_signal(bursts,tonal=True),self.rate)
        self.assertEqual([h.kind for h in tonal.hints],["tonal_high","tonal_high"])
        self.assertFalse(tonal.correction_regions())

    def test_short_transients_and_unsupported_rates_do_not_flag(self):
        for spans in ([(2.,2.25)],[(2.,2.05),(6.,6.05)],[(2.,3.5),(6.,7.5)]):
            report = inspect_samples(self.short_signal(spans),self.rate)
            self.assertFalse(any(h.kind=="broad_high" for h in report.hints))
        low = inspect_samples(self.short_signal([(2.,2.25),(6.,6.25)])[::3],self.rate//3)
        self.assertFalse(low.short_supported)
        self.assertFalse(low.hints)
        silent = inspect_samples(np.zeros((self.rate*10,1)),self.rate)
        self.assertFalse(silent.short_supported)
        self.assertFalse(silent.hints)

    def test_dark_and_uniform_are_context_not_automatic_corrections(self):
        t = np.arange(self.rate*10)/self.rate
        report = inspect_samples((.12*np.sin(2*np.pi*440*t))[:,None],self.rate,Analysis(-18,-10,1))
        self.assertEqual(report.dark_share,1.)
        self.assertLess(report.rms_spread_db,.01)
        self.assertIn("Keine automatische Anhebung",report.text())
        self.assertIn("Nicht zusätzlich komprimieren",report.text())
        self.assertFalse(report.correction_regions())
        bright = inspect_samples((.12*np.sin(2*np.pi*7000*t))[:,None],self.rate)
        self.assertEqual(bright.dark_share,0.)
        self.assertFalse(bright.hints)
        self.assertFalse(bright.correction_regions())

    def test_short_hint_display_is_bounded_but_data_retained(self):
        hints = [ListeningHint("broad_high",float(i),i+.25,20.-i*.01,.5) for i in range(100)]
        report = Diagnosis(100.,[],100,12.,hints=hints,short_supported=True)
        chosen = report.highlight_hints()
        self.assertEqual(len(chosen),10)
        self.assertTrue(all(b.start-a.start>=5 for a,b in zip(chosen,chosen[1:])))
        self.assertIn("100 breitbandige",report.text())
        self.assertIn("10 zeitlich verteilte Beispiele",report.text())
        self.assertEqual(report.text(all_hints=True).count("Kurzer breitbandiger Höhenimpuls"),100)
        self.assertEqual(len(report.hints),100)

    def test_mask_is_sample_exact_outside_regions(self):
        x = self.signal()
        y, avg = apply_band(x, self.rate, HARSH, 0.5, ((3., 5.),))
        a, b = 3*self.rate, 5*self.rate
        np.testing.assert_array_equal(x[:a], y[:a])
        np.testing.assert_array_equal(x[b:], y[b:])
        self.assertGreater(avg, 0)
        self.assertGreater(np.max(np.abs(x[a:b] - y[a:b])), 0.001)
        np.testing.assert_array_equal(process(x, self.rate, True, True, regions={})[0], x)

    def test_variable_window_strengths_match_single_strength_and_leave_gap_untouched(self):
        x=self.signal(duration=14,burst=(2,7))
        y,_=apply_band(x,self.rate,HARSH,windows=((2.,4.,.1),(5.,7.,.3)))
        y1,_=apply_band(x,self.rate,HARSH,.1,((2.,4.),))
        y2,_=apply_band(x,self.rate,HARSH,.3,((5.,7.),))
        rate=self.rate
        self.assertGreater(np.max(np.abs(y[2*rate:4*rate]-x[2*rate:4*rate])),0.001)
        self.assertGreater(np.max(np.abs(y[5*rate:7*rate]-x[5*rate:7*rate])),0.001)
        np.testing.assert_allclose(y[2*rate:4*rate],y1[2*rate:4*rate],atol=2e-7)
        np.testing.assert_allclose(y[5*rate:7*rate],y2[5*rate:7*rate],atol=2e-7)
        np.testing.assert_array_equal(y[4*rate:5*rate],x[4*rate:5*rate])
        np.testing.assert_array_equal(y[:2*rate],x[:2*rate])
        np.testing.assert_array_equal(y[7*rate:],x[7*rate:])
        with self.assertRaises(ValueError):
            apply_band(x,rate,HARSH,windows=((2,4,.1),(3,5,.3)))

    def test_invalid_and_cancel(self):
        with self.assertRaises(EngineError):
            inspect_samples(np.array([[np.nan]] * self.rate), self.rate)
        with patch("klangschmiede.diagnostics._cancelled", return_value=True):
            with self.assertRaises(Cancelled):
                inspect_samples(self.signal(), self.rate)

    def test_adaptive_preview_contains_corrected_region(self):
        regions = {"demud": ((100, 103),)}
        f = choose_preview_fraction(200, 30, 0.1, regions)
        self.assertLessEqual(f*200, 100)
        self.assertGreaterEqual(f*200+30, 103)
        self.assertEqual(choose_preview_fraction(200, 30, 0.45, regions), 0.45)
        self.assertEqual(choose_preview_fraction(20, 30, 0.4, regions), 0.4)

    def test_preview_prefers_overlap_with_both_bands(self):
        regions = {"demud": ((5,8),), "tame_highs": ((16,19),)}
        f = choose_preview_fraction(100, 20, 0.7, regions)
        self.assertLessEqual(f*100,6)
        self.assertGreaterEqual(f*100+20,18)

    def test_local_effect_longest_span_and_failure_not_credited(self):
        comparison = SimpleNamespace(exports={BASELINE: Path("base.wav"), "10 %": Path("candidate.wav")})
        with patch("klangschmiede.adaptive.signature", side_effect=[
            SimpleNamespace(focus_db={"tame_highs": -10}),
            SimpleNamespace(focus_db={"tame_highs": -10.5})]) as measure:
            effects = measure_local_effects(comparison, {"tame_highs": ((3, 5), (10, 13))})
        self.assertEqual(effects["10 %"], {"tame_highs": -0.5})
        self.assertEqual(measure.call_args.kwargs, {"start": 10, "seconds": 3})
        with patch("klangschmiede.adaptive.signature", side_effect=EngineError("missing")):
            self.assertFalse(measure_local_effects(comparison, {"tame_highs": ((3,5),)})["10 %"])
