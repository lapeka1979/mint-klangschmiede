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
from klangschmiede.diagnostics import Diagnosis
from klangschmiede.character import Pulse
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
                                    reason="",diagnosis=Diagnosis(36,[],36,8,Analysis(-16,-3,3),pulse=Pulse(120,3,3)),cleanup=lambda:None)

    def tearDown(self):
        self.tmp.cleanup()

    def votes(self,profile,choice,fmt="wav",songs=("a","b","c"),character="rhythmic-v1"):
        for song in songs:
            self.store.record_easy(song,fmt,profile,choice,character)

    def test_vote_identity_latest_reset_and_format(self):
        vote=vote_context(self.result,"20","hash")
        record_vote(self.store,vote,self.src,"original")
        record_vote(self.store,vote,self.src,"equal")
        self.assertEqual(self.store.easy_counts("wav"),{"tame_highs=20":{"equal":1}})
        self.assertEqual(vote.character,"rhythmic-v1")
        self.assertIn("Regelmäßiger rhythmischer Puls",self.store.easy_summary("wav"))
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
        self.assertIn("noch keine eindeutige Präferenz",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")
        self.votes("tame_highs=10","proposal")
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")

    def test_negative_threshold_excludes_current_and_falls_back(self):
        self.votes("tame_highs=20","original",songs=("a","b"))
        self.assertIn("noch keine eindeutige Präferenz",apply_preferences(self.result,self.store,"current"))
        self.store.record_easy("current","wav","tame_highs=20","original","rhythmic-v1")
        self.assertIn("noch keine eindeutige Präferenz",apply_preferences(self.result,self.store,"current"))
        self.store.record_easy("c","wav","tame_highs=20","equal","rhythmic-v1")
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")
        self.result.recommended="20"
        self.votes("tame_highs=10","original",songs=("d","e","f"))
        self.assertTrue(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,PEAK_ONLY)

    def test_legacy_and_blind_votes_not_assigned_character(self):
        for song in ("a","b","c"):
            session=BlindSession((ORIGINAL,"low"),(-16,-16),{ORIGINAL:0,"low":"tame_highs=10"},song)
            self.store.record(session,session.reveal(1))
        self.votes("tame_highs=10","proposal",character="unclassified")
        self.assertIn("noch keine eindeutige Präferenz",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")
        self.assertEqual(self.store.counts("wav"),{"tame_highs=10":3})

    def test_opposing_character_preferences_never_mix(self):
        self.votes("tame_highs=20","original",character="rhythmic-v1")
        self.votes("tame_highs=10","proposal",songs=("d","e","f"),character="rhythmic-v1")
        self.votes("tame_highs=20","proposal",songs=("g","h","i"),character="neutral-v1")
        self.assertIn("rhythmischer Puls",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")
        self.result.recommended="20"
        self.result.diagnosis.pulse=None
        self.assertIn("Kein eindeutiges Muster",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")
        self.result.diagnosis.crest_db=14
        self.result.diagnosis.level=Analysis(-16,-3,9)
        self.assertIn("noch keine eindeutige Präferenz",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")

    def test_unmeasurable_does_not_train_or_use_preferences(self):
        self.votes("tame_highs=10","proposal")
        self.result.diagnosis.active_windows=3
        self.assertIn("nicht ausreichend messbar",apply_preferences(self.result,self.store,"current"))
        self.assertIsNone(vote_context(self.result,"20","hash"))
        self.assertEqual(self.result.recommended,"20")

    def test_migration_from_37_and_replacement(self):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.store.path)) as conn, conn:
            conn.execute("CREATE TABLE easy_votes (song_hash TEXT NOT NULL, format TEXT NOT NULL, profile TEXT NOT NULL, choice TEXT NOT NULL, PRIMARY KEY(song_hash,format))")
            conn.execute("INSERT INTO easy_votes VALUES ('a','wav','tame_highs=10','proposal')")
        self.assertEqual(self.store.easy_counts("wav",character="unclassified"),{"tame_highs=10":{"proposal":1}})
        self.assertFalse(self.store.easy_counts("wav",character="rhythmic-v1"))
        self.assertIn("nicht zugeordnete",self.store.easy_summary("wav"))
        self.store.record_easy("a","wav","tame_highs=10","original","rhythmic-v1")
        self.assertFalse(self.store.easy_counts("wav",character="unclassified"))
        self.assertEqual(self.store.easy_counts("wav",character="rhythmic-v1"),{"tame_highs=10":{"original":1}})
        self.store.clear()
        self.assertFalse(self.store.easy_counts("wav"))

    def test_unheard_or_unmatched_cannot_train(self):
        self.pv.source_start=5
        self.assertIsNone(vote_context(self.result,"20","hash"))
        self.assertFalse(apply_preferences(self.result,self.store,"hash"))
        self.pv.source_start=0
        self.pv.matched=False
        self.assertIsNone(vote_context(self.result,"20","hash"))

    def test_section_learning_deduplicates_and_supports_uncovered_windows(self):
        from klangschmiede.adaptive import BASELINE
        from klangschmiede.section import Section
        self.pv.exports[BASELINE] = "reference"
        self.pv.source_start = 5
        sec = Section((("tame_highs",2.,4.,20),))
        def vote(song,section,choice,character="rhythmic-v1",fmt="wav"):
            session = BlindSession((BASELINE,"20"),(-16,-16),{BASELINE:0,"20":section.profile},song,fmt)
            preview = SimpleNamespace(session=session,section=section)
            self.assertFalse(self.store.record_easy_section(preview,None,character))
            self.assertTrue(self.store.record_easy_section(preview,session.reveal(choice),character))
        vote("a",sec,1)
        vote("a",Section((("tame_highs",8.,10.,20),)),1)
        self.store.record_easy("a","wav",sec.profile,"original","rhythmic-v1")
        self.assertEqual(self.store.easy_counts("wav",character="rhythmic-v1"),{sec.profile:{"equal":1}})
        vote("b",sec,0)
        vote("c",sec,0,"neutral-v1")
        vote("d",sec,0,fmt="mp3")
        self.assertFalse(apply_preferences(self.result,self.store,"current").startswith("Persönliches"))
        vote("e",sec,0)
        self.assertIn("schonendere Alternative",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")
        self.assertEqual(self.store.easy_counts("wav",exclude="e",character="rhythmic-v1"),{sec.profile:{"equal":1,"original":1}})
        self.store.clear()
        self.assertFalse(self.store.easy_counts("wav"))

    def test_mixed_section_profiles_do_not_transfer(self):
        from klangschmiede.adaptive import BASELINE
        self.pv.exports[BASELINE] = "reference"
        other = ("demud",12.,14.)
        self.base.window_strengths[other] = 10
        self.base.eligible_windows.add(other)
        self.pv.source_start = 5
        self.votes("tame_highs=20;demud=10","original")
        self.assertFalse(apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")

    def test_voice_veto_overrides_general_preference_but_only_with_independent_files(self):
        from klangschmiede.adaptive import BASELINE
        from klangschmiede.section import Section
        self.pv.exports[BASELINE] = "reference"
        sec = Section((("tame_highs",2.,4.,20),))
        def vote(song,voice,character="rhythmic-v1",fmt="wav"):
            session=BlindSession((BASELINE,"20"),(-16,-16),{BASELINE:0,"20":sec.profile},song,fmt)
            preview=SimpleNamespace(session=session,section=sec)
            self.store.record_easy_section(preview,session.reveal(1),character,voice)
        vote("a","original")
        vote("b","original")
        vote("other-char","original","neutral-v1")
        vote("other-format","original",fmt="mp3")
        vote("current","original")
        self.assertNotIn("Gesangsschutz aus Blindhörurteilen",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")
        vote("c","equal")
        self.assertIn("Gesangsschutz aus Blindhörurteilen",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"10")

    def test_positive_voice_opinion_does_not_promote_a_correction(self):
        from klangschmiede.adaptive import BASELINE
        from klangschmiede.section import Section
        self.pv.exports[BASELINE] = "reference"
        sec=Section((("tame_highs",2.,4.,10),))
        for song in ("a","b","c"):
            session=BlindSession((BASELINE,"10"),(-16,-16),{BASELINE:0,"10":sec.profile},song)
            preview=SimpleNamespace(session=session,section=sec)
            self.store.record_easy_section(preview,session.reveal(None),"rhythmic-v1","proposal")
        self.assertIn("noch keine eindeutige Präferenz",apply_preferences(self.result,self.store,"current"))
        self.assertEqual(self.result.recommended,"20")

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
