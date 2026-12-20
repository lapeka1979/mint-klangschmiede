"""Preference learning must never override the quality/voice gates."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from klangschmiede.adaptive import Candidate, PEAK_ONLY
from klangschmiede.blind import PreferenceStore, BlindSession
from klangschmiede.comparison import ORIGINAL, source_identity
from klangschmiede.engine import EngineError, Analysis
from klangschmiede.personal import apply_preferences, record_vote, vote_context
from klangschmiede.easy import render_easy


class PersonalTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.src=Path(self.tmp.name)/"song.wav"
        self.src.write_bytes(b"untouched")
        self.store=PreferenceStore(Path(self.tmp.name)/"prefs.sqlite")
        self.w=("tame_highs",2.,4.)
        def c(name,p,status="Messbar wirksamer Hörkandidat",w=None):
            window=w or self.w
            return Candidate(name,p,status,{},[],window_strengths={window:p},eligible_windows={window})
        self.base, self.gentle, self.strong = c("20",20), c("10",10), c("35",35)
        self.rejected=c("rejected",5,"Stimmschutz – nicht vorgeschlagen")
        self.other=c("other",10,w=("demud",2.,4.))
        self.peak=Candidate(PEAK_ONLY,0,"Kandidat für Pegelschutz",{},[])
        candidates=[self.base,self.gentle,self.strong,self.rejected,self.other,self.peak]
        names=[c.name for c in candidates]
        self.pv=SimpleNamespace(matched=True,seconds=10,source_start=0,format="wav",
            exports=dict.fromkeys(names,"export"),clips=dict.fromkeys([ORIGINAL,*names],"clip"),
            source_identity=source_identity(self.src))
        self.result=SimpleNamespace(comparison=self.pv,candidates=candidates,recommended="20",
                                    reason="",cleanup=lambda:None)

    def tearDown(self):
        self.tmp.cleanup()

    def votes(self,profile,choice,fmt="wav",songs=("a","b","c")):
        for song in songs:
            self.store.record_easy(song,fmt,profile,choice)

    def test_vote_identity_latest_reset_and_format(self):
        vote=vote_context(self.result,"20","hash")
        record_vote(self.store,vote,self.src,"original")
        record_vote(self.store,vote,self.src,"equal")
        self.assertEqual(self.store.easy_counts("wav"),{"tame_highs=20":{"equal":1}})
        self.assertIn("Original 0, Vorschlag 0, gleich gut 1",self.store.easy_summary("wav"))
        self.assertFalse(self.store.easy_counts("mp3"))
        self.assertFalse(self.store.easy_counts("wav",exclude="hash"))
        self.src.write_bytes(b"changed")
        with self.assertRaises(EngineError):
            record_vote(self.store,vote,self.src,"proposal")
        self.store.clear()
        self.assertFalse(self.store.easy_counts("wav"))

    def test_positive_can_only_choose_verified_no_stronger_subset(self):
        for profile in ("tame_highs=35","tame_highs=5","demud=10"):
            self.votes(profile,"proposal",songs=(profile+"a",profile+"b",profile+"c"))
        self.assertFalse(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")
        self.votes("tame_highs=10","proposal")
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")

    def test_negative_threshold_excludes_current_and_falls_back(self):
        self.votes("tame_highs=20","original",songs=("a","b"))
        self.assertFalse(apply_preferences(self.result,self.store,"current"))
        self.store.record_easy("current","wav","tame_highs=20","original")
        self.assertFalse(apply_preferences(self.result,self.store,"current"))
        self.store.record_easy("c","wav","tame_highs=20","equal")
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")
        self.result.recommended="20"
        self.votes("tame_highs=10","original",songs=("d","e","f"))
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,PEAK_ONLY)

    def test_existing_blind_votes_only_endorse_exact_profile(self):
        for song in ("a","b","c"):
            session=BlindSession((ORIGINAL,"low"),(-16,-16),{ORIGINAL:0,"low":"tame_highs=10"},song)
            self.store.record(session,session.reveal(1))
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")
        self.result.recommended="20"
        self.store.record_easy("d","wav","tame_highs=10","equal")
        self.assertFalse(apply_preferences(self.result,self.store,"current"))

    def test_unheard_or_unmatched_cannot_train(self):
        self.pv.source_start=5
        self.assertIsNone(vote_context(self.result,"20","hash"))
        self.assertFalse(apply_preferences(self.result,self.store,"hash"))
        self.pv.source_start=0
        self.pv.matched=False
        self.assertIsNone(vote_context(self.result,"20","hash"))

    def test_easy_applies_profile_but_optout_keeps_default(self):
        self.votes("tame_highs=10","proposal")
        with patch("klangschmiede.easy.render_adaptive",return_value=self.result) as render, \
             patch("klangschmiede.easy.analyze",return_value=Analysis(-16,-3,8)):
            output=render_easy(str(self.src),preferences=self.store)
            self.assertEqual(output.suggestion,"10")
            self.assertEqual(output.listening_vote.profile,"tame_highs=10")
            self.assertIn("Hörprofil",output.message)
            self.result.recommended="20"
            output=render_easy(str(self.src),preferences=self.store,learn=False)
            self.assertEqual(output.suggestion,"20")
            self.assertEqual(render.call_count,2)
        self.assertEqual(self.src.read_bytes(),b"untouched")
