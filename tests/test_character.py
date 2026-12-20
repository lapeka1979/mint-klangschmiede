"""Signal-character heuristics and conservative adaptive intensity bounds."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from klangschmiede.character import classify, estimate_pulse, Pulse
from klangschmiede.diagnostics import Diagnosis, Region, inspect_samples
from klangschmiede.engine import Analysis, EngineError
from klangschmiede.adaptive import render_adaptive
from klangschmiede.listening import beginner_report


class CharacterTest(unittest.TestCase):
    def rows(self,bpm=120,seconds=36):
        t=np.arange(seconds*100)*.01
        x=.0003+.15*np.exp(-((t%(60/bpm))/.055)**2)
        return list(zip(t,t+.01,x))

    def test_stable_pulse_and_no_false_exact_genre(self):
        for bpm in (120,128,150):
            with self.subTest(bpm=bpm):
                p=estimate_pulse(self.rows(bpm))
                self.assertIsNotNone(p)
                self.assertAlmostEqual(p.per_minute,bpm,delta=2)
                self.assertEqual(p.matching_windows,3)
                d=Diagnosis(36,[],36,8,Analysis(-15,-3,3),pulse=p)
                c=classify(d)
                self.assertEqual(c.profile,"rhythmic")
                self.assertEqual(c.maximum(20),20)
                self.assertIn("Keine gesicherte Genre-Erkennung",c.text())

    def test_short_constant_silent_irregular_and_disagreeing_pulses(self):
        self.assertIsNone(estimate_pulse(self.rows(seconds=12)))
        t=np.arange(3600)*.01
        for energy in (np.zeros(len(t)),np.full(len(t),.1),
                       np.random.default_rng(42).uniform(.001,.2,len(t))):
            self.assertIsNone(estimate_pulse(list(zip(t,t+.01,energy))))
        # Each third has different periodicity, no global pulse asserted.
        a=np.array(self.rows(120,12));b=np.array(self.rows(150,12));c=np.array(self.rows(170,12))
        b[:,:2]+=12;c[:,:2]+=24
        self.assertIsNone(estimate_pulse(np.concatenate([a,b,c])))

    def test_samples_reuse_envelope_and_channel_energy(self):
        rate=8000
        t=np.arange(36*rate)/rate
        _,_,rms=np.array(self.rows()).T
        amp=np.sqrt(2*np.repeat(rms,80))
        x=(amp*np.sin(2*np.pi*440*t)).astype(np.float32)
        d=inspect_samples(np.stack([x,-x],axis=1),rate)
        self.assertIsNotNone(d.pulse)
        self.assertAlmostEqual(d.pulse.per_minute,120,delta=2)

    def test_dynamic_profile_priority_and_no_raise(self):
        d=Diagnosis(60,[],60,13,Analysis(-16,-3,9),pulse=Pulse(120,3,3))
        c=classify(d)
        self.assertEqual(c.profile,"dynamic")
        self.assertEqual(c.maximum(20),10)
        self.assertEqual(c.maximum(5),5)
        self.assertIn("bis 10 %",beginner_report(d))
        d.level=Analysis(-16,-3,3)
        self.assertEqual(classify(d).profile,"rhythmic")
        d.pulse=None
        self.assertEqual(classify(d).profile,"neutral")

    def test_cap_applies_only_to_easy_and_validation_not_bypassed(self):
        d=Diagnosis(60,[Region("tame_highs",3,6,9)],60,14,Analysis(-16,-3,9))
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"source.wav";p.write_bytes(b"placeholder")
            for easy,expected in [(True,{"0 % · Originalgetreu","10 % · Höhen"}),
                                  (False,{"0 % · Originalgetreu","10 % · Höhen","20 % · Höhen"})]:
                with patch("klangschmiede.adaptive.diagnostics.cached_inspect",return_value=(d,False)), \
                     patch("klangschmiede.adaptive.diagnostics.inspect",return_value=d), \
                     patch("klangschmiede.adaptive.duration",return_value=60), \
                     patch("klangschmiede.adaptive.render_comparison",side_effect=EngineError("stop")) as render:
                    with self.assertRaisesRegex(EngineError,"stop"):
                        render_adaptive(str(p),maximum=20,fast_original=easy)
                    self.assertEqual(set(render.call_args.args[1]),expected)
            with self.assertRaises(EngineError):
                render_adaptive(str(p),maximum=100,fast_original=True)

    def test_preference_categories_require_measurable_character(self):
        from klangschmiede.character import preference_character
        d=Diagnosis(36,[],36,8,Analysis(-16,-3,3),pulse=Pulse(120,3,3))
        self.assertEqual(preference_character(d),"rhythmic-v1")
        d.pulse=None
        self.assertEqual(preference_character(d),"neutral-v1")
        d.seconds=12
        self.assertIsNone(preference_character(d))
        d.crest_db=14
        d.level=Analysis(-16,-3,9)
        self.assertEqual(preference_character(d),"dynamic-v1")
        for bad in (None,float("nan"),float("inf")):
            d.crest_db=bad
            self.assertIsNone(preference_character(d))
        self.assertIsNone(preference_character(None))
