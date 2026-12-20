"""New read-only technical hints and plain-language reports."""
import unittest
from types import SimpleNamespace
import numpy as np
from klangschmiede.diagnostics import inspect_samples, Diagnosis, ListeningHint
from klangschmiede.engine import Analysis
from klangschmiede.listening import beginner_report


class ListeningTest(unittest.TestCase):
    rate=24000

    def audio(self,duration=8):
        t=np.arange(self.rate*duration)/self.rate
        return (.2*np.sin(2*np.pi*440*t))[:,None].astype(np.float32)

    def test_short_gap_not_intro_outro_or_long_break(self):
        x=self.audio()
        x[:self.rate//10]=0
        x[2*self.rate:2*self.rate+self.rate//10]=0
        x[4*self.rate:5*self.rate]=0
        x[-self.rate//10:]=0
        d=inspect_samples(x,self.rate,Analysis(-16,-3,8))
        events=[h for h in d.technical if h.kind=="quiet_gap"]
        self.assertEqual(len(events),1)
        self.assertAlmostEqual(events[0].start,2)
        self.assertAlmostEqual(events[0].end,2.1)
        self.assertIn("gewollter Schnitt",beginner_report(d))
        self.assertFalse(d.correction_regions())

    def test_flat_peak_requires_same_channel_and_native_rate(self):
        x=self.audio()
        start=self.rate-1
        x[start:start+7]=1.
        x[2*self.rate:2*self.rate+8]=-.9999
        d=inspect_samples(x,self.rate,Analysis(-14,.3,7))
        self.assertTrue(any(h.kind=="flat_peak" and abs(h.start-1)<.01 for h in d.technical))
        self.assertTrue(any(h.kind=="flat_peak" and abs(h.start-2)<.01 for h in d.technical))
        self.assertIn("repariert vorhandene Verzerrung nicht",beginner_report(d))
        self.assertFalse(any(h.kind=="flat_peak" for h in inspect_samples(x,self.rate,native_samples=False).technical))
        x=self.audio()
        x[2*self.rate:2*self.rate+6,0]=[1,-1,1,-1,1,-1]
        self.assertFalse(any(h.kind=="flat_peak" for h in inspect_samples(x,self.rate).technical))

    def test_clean_does_not_claim_verified_sound(self):
        d=inspect_samples(self.audio(),self.rate,Analysis(-16,-3,8))
        self.assertFalse(d.technical)
        self.assertFalse(d.correction_regions())
        note=beginner_report(d)
        self.assertIn("nicht sicher ableiten",note)
        self.assertIn("\n\n",note)
        self.assertNotIn(r"\n",note)
        self.assertNotIn("mögliche Verzerrung",note)
        self.assertNotIn("Keine Fehler",note)

    def test_explanation_limited_and_explicit(self):
        d=Diagnosis(60,[],60,6,Analysis(-10,-.3,2),[
            ListeningHint("tonal_high",i,i+.2,10,.8) for i in range(1,30)],short_supported=True)
        note=beginner_report(d)
        self.assertIn("0:01, 0:06, 0:11",note)
        self.assertNotIn("0:16",note)
        self.assertIn("Geringe gemessene Dynamik",note)
        self.assertIn("keine zusätzlichen Effekte",note)
