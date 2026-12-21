import unittest
from pathlib import Path
from types import SimpleNamespace
from klangschmiede.easy_view import PlaybackEvidence, outcome, export_folder


class EasyViewTest(unittest.TestCase):
    def test_outcome_does_not_offer_blocked_or_incomplete_master(self):
        for status in ('blocked','suggested','error','waiting','original','declined','saved'):
            view=outcome(SimpleNamespace(status=status,can_save=False))
            self.assertNotEqual(view.title,'Vorschlag zum Anhören')
            self.assertTrue(view.next_step)
        self.assertEqual(outcome(SimpleNamespace(status='suggested',can_save=True)).title,'Vorschlag zum Anhören')
        self.assertEqual(outcome(SimpleNamespace(status='saved',can_save=False)).title,'Neue Datei gespeichert')

    def test_export_folder_matches_default_and_explicit_target(self):
        self.assertEqual(export_folder('/music/song.wav'),Path('/music/klangschmiede/vergleich'))
        self.assertEqual(export_folder('/music/song.wav','/other'),Path('/other/vergleich'))

    def test_playback_requires_distinct_heard_time_and_separate_variants(self):
        e=PlaybackEvidence(12)
        self.assertFalse(e.update('A',0,True))
        self.assertFalse(e.update('A',400_000,True))
        self.assertFalse(e.update('A',900_000,False))
        e.update('A',0,True); e.update('A',400_000,True)
        self.assertFalse(e.heard('A'))
        self.assertFalse(e.update('A',8_000_000,True,True))
        self.assertFalse(e.update('A',8_100_000,True))
        e.reset_position()
        for t in range(0,2_100_000,100_000): e.update('A',t,True)
        self.assertTrue(e.heard('A')); self.assertFalse(e.heard('B'))
        self.assertFalse(e.update('B',2_000_000,True))
        for t in range(2_100_000,4_100_000,100_000): e.update('B',t,True)
        self.assertTrue(e.heard('B'))
        e.discard('A'); self.assertFalse(e.heard('A')); self.assertTrue(e.heard('B'))

    def test_short_preview_threshold_and_no_credit_for_jump(self):
        e=PlaybackEvidence(2)
        self.assertFalse(e.update('A',0,True))
        self.assertFalse(e.update('A',1_000_000,True))
        e.reset_position()
        for t in range(0,1_100_000,100_000): e.update('A',t,True)
        self.assertTrue(e.heard('A'))
        self.assertFalse(PlaybackEvidence(0).update('A',0,True))
