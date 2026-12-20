"""Small end-to-end benchmark smoke test; full signal matrix is manual."""
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from klangschmiede.benchmark import audit_candidates, evaluate_file, main, synthetic_sources
from klangschmiede.adaptive import BASELINE, PEAK_ONLY, Candidate, WindowCheck


class BenchmarkTest(unittest.TestCase):
    def test_real_rhythmic_signal_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            generator=synthetic_sources(folder)
            try:
                path,character,status=next(generator)
                row=evaluate_file(path,expected_character=character,expected_status=status)
                self.assertEqual(row["character"],"rhythmic")
                self.assertEqual(row["status"],"original")
                self.assertTrue(row["original_unchanged"])
                self.assertIsNone(row["export_verified"])
                self.assertFalse(row["failures"])
                self.assertEqual(row["review_sections"],0)
                self.assertEqual(row["final_check_metrics"],[])
                self.assertEqual(row["candidates"],[])
                self.assertEqual(list(Path(folder).iterdir()),[path])
            finally:
                generator.close()

    def test_audit_includes_rejected_candidates_and_unknown_measurements(self):
        window=("demud",2.,5.)
        candidates=[Candidate(BASELINE,0,"Referenz",{},[]),
                    Candidate(PEAK_ONLY,0,"Kandidat",{},[]),
                    Candidate("EQ",10,"Nicht bestätigt",{},["Grund"],
                              window_strengths={window:10},
                              window_checks={window:WindowCheck(-.2,("Warnung",))})]
        report=SimpleNamespace(json_data=lambda: {"original":{"seconds":30}})
        pv=SimpleNamespace(full_reports={PEAK_ONLY:report},
                           full_report_errors={"EQ":"Fehlende Messung"})
        rows=audit_candidates(SimpleNamespace(comparison=pv,candidates=candidates))
        self.assertEqual([r["kind"] for r in rows],["format_reference","peak_only","eq"])
        self.assertIsNone(rows[0]["full_report"])
        self.assertEqual(rows[1]["full_report"],report.json_data())
        self.assertEqual(rows[2]["status"],"Nicht bestätigt")
        self.assertEqual(rows[2]["full_report_error"],"Fehlende Messung")
        self.assertEqual(rows[2]["windows"],[dict(band="demud",start=2.,end=5.,strength=10,
                                                  delta_db=-.2,confirmed=False,warnings=["Warnung"])])
        json.dumps(rows,allow_nan=False)

    def test_failed_file_does_not_prevent_testing_next(self):
        from klangschmiede.engine import EngineError
        with patch("klangschmiede.benchmark.evaluate_file",side_effect=[
            EngineError("Ungültige Audioquelle"),{"status":"original","failures":[]}]) as evaluate:
            out=StringIO()
            with redirect_stdout(out),redirect_stderr(StringIO()):
                code=main(["bad.wav","good.wav"])
            self.assertEqual(code,1)
            self.assertEqual(evaluate.call_count,2)
            result=json.loads(out.getvalue())["results"]
            self.assertEqual(result[0]["status"],"error")
            self.assertEqual(result[1]["status"],"original")
