"""Conservative fast path, content cache and failure/cancellation boundaries."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from klangschmiede import diagnostics
from klangschmiede.adaptive import render_adaptive
from klangschmiede.comparison import ORIGINAL
from klangschmiede.diagnostics import Diagnosis, Region
from klangschmiede.easy import render_easy
from klangschmiede.engine import Analysis, Cancelled, EngineError
from klangschmiede.match import encode_wav


class FastEasyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = Path(self.tmp.name)/"song.wav"
        sample = .15*np.sin(2*np.pi*440*np.arange(44100*8)/44100)
        encode_wav(np.stack((sample,sample),axis=1).astype(np.float32),str(self.src),44100)
        with diagnostics._cache_lock:
            diagnostics._cache.clear()

    def tearDown(self):
        with diagnostics._cache_lock:
            diagnostics._cache.clear()
        self.tmp.cleanup()

    def test_skip_only_original_clip_and_reuse(self):
        before = hashlib.sha256(self.src.read_bytes()).digest()
        for fmt in ("wav","flac"):
            messages = []
            with patch("klangschmiede.adaptive.render_comparison") as render:
                result = render_easy(str(self.src),fmt,progress=lambda m,f:messages.append(m))
            try:
                render.assert_not_called()
                self.assertIsNone(result.suggestion)
                self.assertIn("Pegel:",result.quality_note)
                self.assertIn("keine zusätzlichen Effekte",result.quality_note)
                self.assertEqual(list(result.comparison.clips),[ORIGINAL])
                self.assertFalse(result.comparison.exports)
                self.assertFalse(result.comparison.matched)
                self.assertEqual(len(list(Path(result.comparison.folder).iterdir())),1)
                self.assertEqual(any("wiederverwendet" in m for m in messages),fmt=="flac")
            finally:
                result.cleanup()
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).digest(),before)

    def test_no_shortcut_for_mp3_peak_regions_or_unreliable_measurement(self):
        for fmt, diag in [
            ("mp3",Diagnosis(8,[],8,12,Analysis(-16,-3,5))),
            ("wav",Diagnosis(8,[],8,12,Analysis(-16,-.5,5))),
            ("wav",Diagnosis(8,[Region("demud",2,4,8)],8,12,Analysis(-16,-3,5))),
            ("wav",Diagnosis(8,[],2,None,Analysis(-16,-3,5))),
            ("wav",Diagnosis(8,[],8,12,Analysis(-80,-3,5))),
        ]:
            with self.subTest(fmt=fmt,diag=diag), \
                 patch("klangschmiede.adaptive.diagnostics.cached_inspect",return_value=(diag,False)), \
                 patch("klangschmiede.adaptive.render_comparison",side_effect=EngineError("full comparison")) as render:
                with self.assertRaisesRegex(EngineError,"full comparison"):
                    render_easy(str(self.src),fmt)
                render.assert_called_once()

    def test_expert_retains_format_reference(self):
        with patch("klangschmiede.adaptive.render_comparison",side_effect=EngineError("full comparison")) as render:
            with self.assertRaisesRegex(EngineError,"full comparison"):
                render_adaptive(str(self.src))
            render.assert_called_once()

    def test_cache_no_stale_result_and_bounded(self):
        diag=Diagnosis(8,[],8,12,Analysis(-16,-3,5))
        copy=self.src.with_name("copy.wav")
        copy.write_bytes(self.src.read_bytes())
        with patch("klangschmiede.diagnostics.inspect",return_value=diag) as inspect, \
             patch("klangschmiede.diagnostics._CACHE_LIMIT",2):
            first,hit=diagnostics.cached_inspect(str(self.src))
            self.assertFalse(hit)
            first.regions.append(Region("demud",1,3,7))
            second,hit=diagnostics.cached_inspect(str(copy))
            self.assertTrue(hit)
            self.assertFalse(second.regions)
            self.assertEqual(inspect.call_count,1)
            for n in range(2):
                copy.write_bytes(bytes([n]))
                self.assertFalse(diagnostics.cached_inspect(str(copy))[1])
            self.assertEqual(inspect.call_count,3)
            self.assertEqual(len(diagnostics._cache),2)
            self.assertFalse(diagnostics.cached_inspect(str(self.src))[1])

    def test_mutation_or_cancel_never_cached(self):
        def mutate(path):
            Path(path).write_bytes(b"changed")
            return Diagnosis(8,[],8,12,Analysis(-16,-3,5))
        with patch("klangschmiede.diagnostics.inspect",side_effect=mutate):
            with self.assertRaisesRegex(EngineError,"verändert"):
                diagnostics.cached_inspect(str(self.src))
        self.assertFalse(diagnostics._cache)
        with patch("klangschmiede.diagnostics._cancelled",return_value=True):
            with self.assertRaises(Cancelled):
                diagnostics.cached_inspect(str(self.src))
        self.assertFalse(diagnostics._cache)
