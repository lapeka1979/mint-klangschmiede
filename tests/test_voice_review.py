"""Blind vocal judgements are separate, conservative, and never invented."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from klangschmiede.adaptive import BASELINE
from klangschmiede.blind import BlindSession, PreferenceStore, voice_rating_from_selection
from klangschmiede.section import Section


class VoiceReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.store=PreferenceStore(Path(self.tmp.name)/"prefs.sqlite")
        self.section=Section((("tame_highs",2.,4.,10),))

    def tearDown(self):
        self.tmp.cleanup()

    def preview(self,song,section=None,fmt="wav",reverse=False):
        section=section or self.section
        names=("new",BASELINE) if reverse else (BASELINE,"new")
        session=BlindSession(names,(-16,-16),{BASELINE:0,"new":section.profile},song,fmt)
        return SimpleNamespace(session=session,section=section)

    def test_blind_mapping_after_reveal_in_both_orders(self):
        for reversed_order in (False,True):
            session=self.preview("one",reverse=reversed_order).session
            with self.assertRaises(ValueError):
                voice_rating_from_selection(session,1)
            session.reveal(None)
            self.assertEqual(voice_rating_from_selection(session,1),"proposal" if reversed_order else "original")
            self.assertEqual(voice_rating_from_selection(session,2),"original" if reversed_order else "proposal")
            self.assertIsNone(voice_rating_from_selection(session,0))
            self.assertEqual(voice_rating_from_selection(session,3),"equal")
            with self.assertRaises(ValueError):
                voice_rating_from_selection(session,4)

    def vote(self,song,voice,section=None,character="rhythmic-v1",fmt="wav"):
        pv=self.preview(song,section,fmt)
        self.assertTrue(self.store.record_easy_section(pv,pv.session.reveal(1),character,voice))

    def test_voice_separate_deduplicated_and_reset(self):
        self.vote("a","original")
        second=Section((("tame_highs",8.,10.,10),))
        self.vote("a","proposal",second)
        self.assertEqual(self.store.voice_counts("wav"),{"tame_highs=10":{"equal":1}})
        self.assertEqual(self.store.easy_counts("wav"),{"tame_highs=10":{"proposal":1}})
        self.vote("a",None,second)
        self.assertEqual(self.store.voice_counts("wav"),{"tame_highs=10":{"original":1}})
        self.vote("b","original",character="dynamic-v1")
        self.vote("c","original",fmt="mp3")
        self.assertEqual(self.store.voice_counts("wav",character="rhythmic-v1"),{"tame_highs=10":{"original":1}})
        self.assertFalse(self.store.voice_counts("wav",exclude="a",character="rhythmic-v1"))
        self.assertIn("Gesang (separat",self.store.easy_summary("wav"))
        self.vote("a",None)
        self.assertFalse(self.store.voice_counts("wav",character="rhythmic-v1"))
        self.store.clear()
        self.assertFalse(self.store.voice_counts("wav"))
        self.assertFalse(self.store.voice_counts("mp3"))

    def test_invalid_or_unrevealed_cannot_store_voice(self):
        pv=self.preview("invalid")
        self.assertFalse(self.store.record_easy_section(pv,None,"rhythmic-v1","original"))
        winner=pv.session.reveal(1)
        with self.assertRaises(ValueError):
            self.store.record_easy_section(pv,winner,"rhythmic-v1","bad value")
        self.assertFalse(self.store.voice_counts("wav"))
        self.assertFalse(self.store.easy_counts("wav"))
