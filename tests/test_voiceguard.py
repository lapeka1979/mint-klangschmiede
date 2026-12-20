import unittest
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from klangschmiede import voiceguard
from klangschmiede.adaptive import Candidate, WindowCheck, PEAK_ONLY, measure_window_checks
from klangschmiede.easy import protect_suggestion
from klangschmiede.engine import Analysis, Cancelled
from klangschmiede.quality import signature_samples


class VoiceGuardTest(unittest.TestCase):
    def test_mix_protects_presence_not_constant_gain(self):
        sr=48000
        t=np.arange(sr*2)/sr
        x=.1*np.sin(2*np.pi*440*t)+.06*np.sin(2*np.pi*3000*t)
        y=.1*np.sin(2*np.pi*440*t)+.04*np.sin(2*np.pi*3000*t)
        a=signature_samples(x[:,None],sr,1)
        self.assertFalse(voiceguard.mix_warnings(a,signature_samples((x*.5)[:,None],sr,1)))
        b=signature_samples(y[:,None],sr,1)
        self.assertTrue(any("Präsenz" in w for w in voiceguard.mix_warnings(a,b)))
        self.assertTrue(voiceguard.mix_warnings(a,None))

    def test_dominant_band_and_local_residual(self):
        sr=44100
        t=np.arange(sr*4)/sr
        voice=.08*np.sin(2*np.pi*7000*t)*(t<2)+.08*np.sin(2*np.pi*440*t)
        bg=.08*np.sin(2*np.pi*7000*t)*(t>=2)+.06*np.sin(2*np.pi*1200*t)
        voice,bg=voice[:,None],bg[:,None]
        regions={"tame_highs":((0,2),(2,4),(4,6))}
        self.assertEqual(voiceguard.dominant_windows(voice+bg,voice,bg,sr,regions),
                         {("tame_highs",0,2)})
        self.assertFalse(voiceguard.dominant_windows(voice+bg+.2,voice,bg,sr,regions))
        with patch("klangschmiede.voiceguard._cancelled",return_value=True):
            with self.assertRaises(Cancelled):
                voiceguard.dominant_windows(voice+bg,voice,bg,sr,regions)

    def test_veto_and_fallback_only_certified(self):
        w=("tame_highs",2.,4.)
        def candidate(name,delta):
            return Candidate(name,10,"Messbar wirksamer Hörkandidat",{},[],
                             window_strengths={w:10},window_checks={w:WindowCheck(delta)},
                             eligible_windows={w})
        a,b=candidate("strong",-.75),candidate("gentle",-.3)
        peak=Candidate(PEAK_ONLY,0,"Kandidat für Pegelschutz",{},[])
        ai=SimpleNamespace(protected_windows={w})
        result=SimpleNamespace(candidates=[a,b,peak],recommended=a.name)
        self.assertIn("zurückgefallen",protect_suggestion(result,ai))
        self.assertEqual(result.recommended,b.name)
        self.assertFalse(a.eligible_windows)
        b.window_checks[w]=WindowCheck(-.8)
        protect_suggestion(result,ai)
        self.assertEqual(result.recommended,PEAK_ONLY)
        self.assertFalse(voiceguard.unsafe_candidate(peak,{w}))
        a=candidate("only",None)
        result=SimpleNamespace(candidates=[a],recommended=a.name)
        protect_suggestion(result,ai)
        self.assertIsNone(result.recommended)

    def test_window_guard_only_when_enabled(self):
        from klangschmiede.adaptive import BASELINE
        sr=48000
        t=np.arange(sr*2)/sr
        x=.1*np.sin(2*np.pi*440*t)+.06*np.sin(2*np.pi*3000*t)
        y=.1*np.sin(2*np.pi*440*t)+.049*np.sin(2*np.pi*3000*t)
        a=signature_samples(x[:,None],sr,1)
        b=signature_samples(y[:,None],sr,1)
        span=(0,2)
        comp=SimpleNamespace(source="orig",exports={BASELINE:"base","trial":"trial"},
                             full_analyses={BASELINE:Analysis(-16,-3,6)})
        def read(path,spans):
            return {span:b if path=="trial" else a}
        with patch("klangschmiede.adaptive.window_signatures",side_effect=read):
            unguarded=measure_window_checks(comp,{"demud":(span,)})
            guarded=measure_window_checks(comp,{"demud":(span,)},protect_voice=True)
        self.assertFalse(any("Stimmbereich" in w for w in unguarded["trial"][("demud",0,2)].warnings))
        self.assertTrue(any("Stimmbereich" in w for w in guarded["trial"][("demud",0,2)].warnings))

    def test_easy_uses_ai_veto_without_extra_render(self):
        import tempfile
        from pathlib import Path
        from klangschmiede.comparison import ORIGINAL, source_identity
        from klangschmiede.diagnostics import Diagnosis
        from klangschmiede.easy import render_easy, StemDiagnosis
        w=("tame_highs",2.,4.)
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/"source.wav"
            src.write_bytes(b"untouched")
            candidate=Candidate("risk",20,"Messbar wirksamer Hörkandidat",{},[],
                                window_strengths={w:20},window_checks={w:WindowCheck(-.8)},
                                eligible_windows={w})
            pv=SimpleNamespace(matched=True,clips={ORIGINAL:"a","risk":"b"},exports={"risk":"b"},
                               source_identity=source_identity(src))
            diag=Diagnosis(10,[],10,10)
            result=SimpleNamespace(comparison=pv,candidates=[candidate],recommended="risk",
                                   diagnosis=diag,regions={"tame_highs":((2.,4.),)},cleanup=lambda:None)
            ai=StemDiagnosis(diag,diag,-30,frozenset({w}))
            with patch("klangschmiede.easy.render_adaptive",return_value=result) as render, \
                 patch("klangschmiede.easy.inspect_stems",return_value=ai) as inspect, \
                 patch("klangschmiede.easy.analyze",return_value=Analysis(-16,-3,8)):
                output=render_easy(str(src),use_ai=True)
            self.assertIsNone(output.suggestion)
            self.assertIn("KI-Stimmenschutz",output.message)
            self.assertIn("1 Korrekturfenster",output.quality_note)
            self.assertEqual(inspect.call_args.args[2],result.regions)
            render.assert_called_once()
            self.assertEqual(src.read_bytes(),b"untouched")
