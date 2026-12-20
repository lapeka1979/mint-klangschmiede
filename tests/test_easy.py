"""Beginner workflow: no unsafe suggestion, optional AI fallback and raw stem checks."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from klangschmiede.adaptive import Candidate, PEAK_ONLY
from klangschmiede.comparison import ORIGINAL, source_identity
from klangschmiede.easy import EASY_MAXIMUM, choose_suggestion, render_easy, inspect_stems
from klangschmiede.engine import Analysis, EngineError, Cancelled
from klangschmiede.match import encode_wav


class EasyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = Path(self.tmp.name)/'original.wav'
        self.src.write_bytes(b'original')
        w = ('tame_highs',2.,4.)
        self.candidate = Candidate('high',10,'Messbar wirksamer Hörkandidat',{},[],
                                   window_strengths={w:10},eligible_windows={w})
        self.pv = SimpleNamespace(matched=True,clips={ORIGINAL:'a','high':'b'},exports={'high':'b'},
                                  source_identity=source_identity(self.src))
        self.adaptive = SimpleNamespace(comparison=self.pv,recommended='high',candidates=[self.candidate],cleanup=lambda:None)

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_confirmed_and_equal_loud(self):
        with patch('klangschmiede.easy.analyze',return_value=Analysis(-16,-3,8)):
            self.assertEqual(choose_suggestion(self.adaptive)[0],'high')
            self.candidate.eligible_windows.clear()
            self.assertIsNone(choose_suggestion(self.adaptive)[0])
            self.candidate.eligible_windows.update(self.candidate.window_strengths)
        with patch('klangschmiede.easy.analyze',side_effect=[Analysis(-16,-3,8),Analysis(-15,-3,8)]):
            self.assertIsNone(choose_suggestion(self.adaptive)[0])
        self.adaptive.recommended=None
        self.assertIsNone(choose_suggestion(self.adaptive)[0])

    def test_automatic_no_ai_by_default_and_graceful_failure(self):
        with patch('klangschmiede.easy.render_adaptive',return_value=self.adaptive) as render, \
             patch('klangschmiede.easy.analyze',return_value=Analysis(-16,-3,8)), \
             patch('klangschmiede.easy.inspect_stems',side_effect=EngineError('not installed')) as ai:
            result = render_easy(str(self.src))
            self.assertEqual(result.suggestion,'high')
            self.assertEqual(render.call_args.args[2],EASY_MAXIMUM)
            self.assertTrue(render.call_args.kwargs['level_match'])
            ai.assert_not_called()
            result = render_easy(str(self.src),use_ai=True)
            self.assertEqual(result.suggestion,'high')
            self.assertIn('Normale Klangprüfung bleibt gültig',result.ai_note)
            ai.assert_called_once()
        with patch('klangschmiede.easy.render_adaptive',return_value=self.adaptive), \
             patch('klangschmiede.easy.analyze',return_value=Analysis(-16,-3,8)), \
             patch('klangschmiede.easy.inspect_stems',side_effect=Cancelled('cancel')):
            with self.assertRaises(Cancelled):
                render_easy(str(self.src),use_ai=True)
        self.assertEqual(self.src.read_bytes(),b'original')

    def test_successful_ai_only_adds_report(self):
        from klangschmiede.diagnostics import Diagnosis, ListeningHint
        from klangschmiede.easy import StemDiagnosis
        event = ListeningHint("tonal_high",2.,2.3,10.,.8)
        original = Diagnosis(10,[],10,10,hints=[event],short_supported=True)
        other = Diagnosis(10,[],10,10,short_supported=True)
        self.adaptive.diagnosis = original
        with patch('klangschmiede.easy.render_adaptive',return_value=self.adaptive), \
             patch('klangschmiede.easy.analyze',return_value=Analysis(-16,-3,8)), \
             patch('klangschmiede.easy.inspect_stems',return_value=StemDiagnosis(original,other,-30)):
            baseline = render_easy(str(self.src))
            with_ai = render_easy(str(self.src),use_ai=True)
        self.assertEqual(baseline.suggestion,with_ai.suggestion)
        self.assertIs(baseline.comparison,with_ai.comparison)
        self.assertIn("Nur in der Gesangsspur wiedergefunden",with_ai.ai_note)
        self.assertEqual(self.src.read_bytes(),b'original')

    def test_stem_diagnosis_reconstructs_raw_mix_and_rejects_bad_sum(self):
        sr=44100
        t=np.arange(sr*4)/sr
        voc=(.12*np.sin(2*np.pi*440*t)).astype(np.float32)
        drum=(.10*np.sin(2*np.pi*3000*t)).astype(np.float32)
        zero=np.zeros_like(voc)
        stereo=lambda a: np.stack((a,a),axis=1)
        encode_wav(stereo(voc+drum),str(self.src),sr)
        original=self.src.read_bytes()
        work=[]
        def separate(src,folder,progress):
            work.append(Path(folder))
            tracks={}
            for k,a in [('vocals',voc),('drums',drum),('bass',zero),('other',zero)]:
                p=Path(folder)/(k+'.wav');encode_wav(stereo(a),str(p),sr);tracks[k]=p
            return tracks
        with patch('klangschmiede.easy.stems.separate',side_effect=separate):
            report=inspect_stems(str(self.src))
        self.assertLess(report.residual_db,-80)
        self.assertEqual(report.vocals.active_windows,4)
        self.assertEqual(report.backing.active_windows,4)
        self.assertFalse(work[0].exists())
        def bad(src,folder,progress):
            tracks=separate(src,folder,progress)
            encode_wav(stereo(zero),str(tracks['vocals']),sr)
            return tracks
        with patch('klangschmiede.easy.stems.separate',side_effect=bad):
            with self.assertRaisesRegex(EngineError,'zu stark'):
                inspect_stems(str(self.src))
        self.assertFalse(work[-1].exists())
        self.assertEqual(self.src.read_bytes(),original)


class StemListeningReportTest(unittest.TestCase):
    def test_only_same_kind_and_sufficient_overlap(self):
        from klangschmiede.diagnostics import Diagnosis, ListeningHint
        from klangschmiede.easy import StemDiagnosis
        def h(kind, start, end):
            return ListeningHint(kind,start,end,10,.5)
        def report(*hints, supported=True):
            return Diagnosis(40,[],30,10,hints=list(hints),short_supported=supported)
        broad, tonal = "broad_high", "tonal_high"
        original = report(h(broad,2,2.4),h(tonal,8,8.4),h(broad,15,15.4),h(tonal,20,20.4))
        vocal = report(h(broad,2,2.3),h(broad,15,15.4),h(broad,8,8.4),h(tonal,20.35,20.5))
        backing = report(h(tonal,8,8.4),h(broad,15.1,15.4),h(broad,20,20.4),h(broad,30,30.4))
        text = StemDiagnosis(vocal,backing,-30).text(original)
        self.assertIn("Nur in der Gesangsspur wiedergefunden: 1; z. B. 0:02,0",text)
        self.assertIn("Nur in der Begleitung wiedergefunden: 1; z. B. 0:08,0",text)
        self.assertIn("In beiden Spuren wiedergefunden: 1; z. B. 0:15,0",text)
        self.assertIn("In keiner Spur eindeutig wiedergefunden: 1; z. B. 0:20,0",text)
        self.assertNotIn("0:30",text)
        self.assertIn("keine bestätigten Fehler",text)
        self.assertNotIn("wiedergefunden",StemDiagnosis(vocal,report(supported=False),-30).text(original))
        self.assertIn("keine Zuordnung",StemDiagnosis(vocal,report(supported=False),-30).text(original))
        self.assertIn("keine kurzen Höhenmuster",StemDiagnosis(vocal,backing,-30).text(report()))
        self.assertIn("nicht zuverlässig messbar",StemDiagnosis(vocal,backing,-30).text(None))
