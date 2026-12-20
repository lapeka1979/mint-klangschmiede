"""Small end-to-end benchmark smoke test; full signal matrix is manual."""
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from klangschmiede.benchmark import evaluate_file, main, synthetic_sources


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
                self.assertEqual(list(Path(folder).iterdir()),[path])
            finally:
                generator.close()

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
