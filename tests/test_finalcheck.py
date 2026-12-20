import unittest
from dataclasses import replace
from types import SimpleNamespace
from klangschmiede.comparison import ORIGINAL
from klangschmiede.engine import Analysis
from klangschmiede.finalcheck import check_full
from klangschmiede.quality import Signature, QualityReport, Change


class FinalCheckTest(unittest.TestCase):
    def make(self, before=None, after=None):
        before = before or Analysis(-16,-3,3)
        after = after or before
        sig = Signature(180.,48000,2,{},10,5,30,.8)
        report = QualityReport(sig,sig,before,after,[],"")
        return SimpleNamespace(full_reports={"m":report},full_report_errors={},
                               full_analyses={ORIGINAL:before,"m":after},
                               source_seconds=180.,export_seconds={"m":180.},
                               offsets={"m":0.},matched=True)

    def test_complete_and_peak_reduction(self):
        self.assertTrue(check_full(self.make(),"m").passed)
        self.assertTrue(check_full(self.make(Analysis(-16,1,3),Analysis(-18,-1,3)),"m").passed)
        self.assertFalse(check_full(self.make(Analysis(-16,1,3),Analysis(-20,-2,3)),"m").passed)

    def test_peak_loudness_and_invalid_values(self):
        for after in (Analysis(-16,-.8,3),Analysis(-18,-3,3),Analysis(-15,-3,3),Analysis(float("nan"),-3,3)):
            with self.subTest(after=after):
                self.assertFalse(check_full(self.make(after=after),"m").passed)

    def test_missing_full_duration_or_offset_never_uses_clip(self):
        for attr,value in (("source_seconds",None),("offsets",{"m":.2}),("export_seconds",{"m":178.})):
            pv=self.make()
            setattr(pv,attr,value)
            self.assertFalse(check_full(pv,"m").passed)
        pv=self.make()
        pv.full_reports["m"].master=replace(pv.full_reports["m"].master,seconds=30)
        self.assertFalse(check_full(pv,"m").passed)

    def test_warning_and_report_inconsistency(self):
        pv=self.make()
        pv.full_reports["m"].warnings.append(Change("Stereo","Verlust"))
        self.assertFalse(check_full(pv,"m").passed)
        pv=self.make()
        pv.full_analyses["m"]=Analysis(-15,-3,3)
        self.assertFalse(check_full(pv,"m").passed)

