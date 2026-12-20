"""Section decisions, level-matched excerpts, and reduced master regression."""
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from klangschmiede.adaptive import BASELINE, Candidate, evaluate_windows, measure_window_checks
from klangschmiede.blind import BlindSession, PreferenceStore
from klangschmiede.comparison import render_comparison
from klangschmiede.engine import PRESETS, EngineError
from klangschmiede.section import APPROVED, CONFIRMED, sections, prepare_section, render_approved


class SectionTest(unittest.TestCase):
    def test_overlap_and_confirmation(self):
        windows = {('demud',2.,4.):10,('tame_highs',3.,5.):20,('demud',5.,7.):10}
        c = Candidate('candidate',20,CONFIRMED,{},[],window_strengths=windows,eligible_windows=set(windows))
        adaptive = SimpleNamespace(candidates=[c],recommended=c.name)
        grouped = sections(adaptive)
        self.assertEqual([(s.start,s.end) for s in grouped],[(2.,5.),(5.,7.)])
        self.assertEqual(grouped[0].profile,'demud=10;tame_highs=20')
        c.eligible_windows.pop()
        self.assertEqual(sections(adaptive),[])

    def test_votes_count_distinct_files_not_windows(self):
        windows = {('demud',2.,4.):10,('demud',6.,8.):10}
        c = Candidate('candidate',10,CONFIRMED,{},[],window_strengths=windows,eligible_windows=set(windows))
        grouped = sections(SimpleNamespace(candidates=[c],recommended=c.name))
        with tempfile.TemporaryDirectory() as folder:
            store = PreferenceStore(Path(folder)/'votes.sqlite')
            def vote(song, section, choice):
                session = BlindSession((BASELINE,c.name),(-16,-16),{BASELINE:0,c.name:section.profile},song,'wav')
                self.assertTrue(store.record_section(SimpleNamespace(session=session,section=section),session.reveal(choice)))
            vote('a',grouped[0],1)
            vote('a',grouped[1],0)
            self.assertIn('1 Dateien, 0 akzeptiert, 0 abgelehnt, 1 uneindeutig',store.section_summary('wav'))
            vote('a',grouped[1],1)
            vote('b',grouped[0],1)
            vote('c',grouped[1],None)
            self.assertIn('3 Dateien, 2 akzeptiert, 0 abgelehnt, 1 uneindeutig',store.section_summary('wav'))
            self.assertIn('häufiger akzeptiert',store.section_summary('wav'))
            self.assertFalse(store.counts('wav'))
            store.clear()
            self.assertIn('Noch keine',store.section_summary('wav'))

    def test_real_section_and_reduced_export(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/'two.wav'
            t = np.arange(48000*14)/48000
            x = .12*np.sin(2*np.pi*1000*t) + .09*np.sin(2*np.pi*7000*t)*(((t>=2)&(t<4))|((t>=8)&(t<10)))
            x = np.stack((x,x),axis=1).astype(np.float32)
            subprocess.run(['ffmpeg','-v','error','-f','f32le','-ar','48000','-ac','2','-i','-',
                            '-c:a','pcm_s24le',str(src)],input=x.tobytes(),check=True)
            original = src.read_bytes()
            regions = {'tame_highs':((2.,4.),(8.,10.))}
            variants = {BASELINE:replace(PRESETS['Originalgetreu'],formats=('wav',)),
                        'high':replace(PRESETS['Dynamic & Punch'],formats=('wav',),preserve_dynamics=True,
                                       preserve_level=True,true_peak=-1.,intelligent=False,trim_silence=False,
                                       stems=False,reference=None,intensity=.2,demud=False,tame_highs=True,
                                       dynamic_regions=regions,dynamic_amounts={'tame_highs':.2})}
            pv = render_comparison(str(src),variants,seconds=4,measure_full=True)
            try:
                checks = measure_window_checks(pv,regions)
                result = evaluate_windows(pv,{BASELINE:0,'high':20},list(regions),[],checks,variants,regions)
                self.assertEqual(result.recommended,'high',result.text())
                first,second = sections(result)
                with patch('klangschmiede.comparison.master_file',side_effect=AssertionError('no new master')):
                    local = prepare_section(result,second,shuffle=lambda names:names.reverse())
                try:
                    self.assertEqual(local.session.names,('high',BASELINE))
                    self.assertAlmostEqual(local.seconds,2.)
                    self.assertLessEqual(max(local.session.levels)-min(local.session.levels),.3)
                    self.assertTrue(all(p.exists() for p in local.clips.values()))
                finally:
                    local.cleanup()
                self.assertFalse(Path(local.folder).exists())
                with self.assertRaisesRegex(EngineError,'Keine persönlich'):
                    render_approved(result,{first:False,second:None})
                reduced = render_approved(result,{first:False,second:True})
                try:
                    self.assertEqual(reduced.recommended,APPROVED)
                    c = next(c for c in reduced.candidates if c.name==APPROVED)
                    self.assertEqual(c.window_strengths,{('tame_highs',8.,10.):20})
                    self.assertTrue(c.window_checks[('tame_highs',2.,4.)].unchanged)
                    self.assertEqual(src.read_bytes(),original)
                finally:
                    reduced.cleanup()
                self.assertTrue(all(p.exists() for p in pv.exports.values()))
                # Beginner compaction must keep ONLY the necessary two masters.
                from klangschmiede.batch import compact_result
                from klangschmiede.comparison import ORIGINAL
                easy = SimpleNamespace(adaptive=result,comparison=pv,suggestion="high",
                                       message="checked",ai_note="",cleanup=pv.cleanup)
                item = compact_result(easy)
                try:
                    self.assertEqual(set(item.comparison.exports),{BASELINE,"high"})
                    self.assertEqual(set(item.comparison.clips),{ORIGINAL,"high"})
                    self.assertEqual(item.review_sections,(first,second))
                    with patch("klangschmiede.comparison.master_file",side_effect=AssertionError("no new master")):
                        local = item.prepare_section(second,shuffle=lambda names:names.reverse())
                    try:
                        self.assertLessEqual(max(local.session.levels)-min(local.session.levels),.3)
                        item.review_character = "neutral-v1"
                        store = PreferenceStore(Path(folder)/"prefs.sqlite")
                        winner = local.session.reveal(0)
                        self.assertTrue(item.rate_section(store,local,winner,"original"))
                        self.assertEqual(store.voice_counts("wav"),{"tame_highs=20":{"original":1}})
                        self.assertEqual(item.section_ratings[second],"Vorschlag · Gesang: Format-Referenz natürlicher")
                        self.assertEqual(store.easy_counts("wav"),{"tame_highs=20":{"proposal":1}})
                        self.assertTrue(item.can_save)
                        src.write_bytes(b"changed")
                        with self.assertRaises(EngineError):
                            item.rate_section(store,local,winner)
                        with self.assertRaises(EngineError):
                            item.prepare_section(second)
                    finally:
                        local.cleanup()
                finally:
                    item.cleanup()
                src.write_bytes(b'changed')
                with self.assertRaisesRegex(EngineError,'Quelle wurde verändert'):
                    prepare_section(result,second)
            finally:
                pv.cleanup()
