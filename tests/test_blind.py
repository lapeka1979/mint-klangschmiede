"""Blindtest: tatsächliche Pegelprüfung, Zufallszuordnung und lokale Präferenzen."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from klangschmiede.adaptive import BASELINE, PEAK_ONLY, Candidate
from klangschmiede.blind import BlindSession, PreferenceStore, prepare, fingerprint
from klangschmiede.comparison import Comparison, ORIGINAL, source_identity
from klangschmiede.engine import Analysis, EngineError


class BlindTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source.wav"
        self.source.write_bytes(b"synthetic")
        self.names = [BASELINE, PEAK_ONLY, "10 %", "20 %"]
        self.clips = {name: self.root / f"{i}.wav" for i, name in enumerate([ORIGINAL, *self.names])}
        self.comparison = Comparison(str(self.source), self.clips,
                                     {n: self.clips[n] for n in self.names}, {}, {}, {}, True,
                                     "wav", 0, 30, str(self.root),
                                     source_identity=source_identity(str(self.source)))
        self.adaptive = SimpleNamespace(candidates=[
            Candidate(BASELINE, 0, "Format-Referenz", {}, []),
            Candidate(PEAK_ONLY, 0, "Kandidat für Pegelschutz", {}, []),
            Candidate("10 %", 10, "Messbar wirksamer Hörkandidat", {}, []),
            Candidate("20 %", 20, "Auffällig – nicht vorgeschlagen", {}, []),
        ])
        self.store = PreferenceStore(self.root / "prefs.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_blind_excludes_duplicate_gain_and_format_and_reveals_once(self):
        with patch("klangschmiede.blind.analyze", return_value=Analysis(-17, -3, 5)) as measure:
            session = prepare(self.comparison, self.adaptive, shuffle=lambda x: x.reverse())
        self.assertEqual(session.names, ("20 %", "10 %", ORIGINAL))
        self.assertEqual(measure.call_count, 3)
        self.assertEqual(session.song_hash, fingerprint(str(self.source)))
        self.assertEqual(session.reveal(0), "20 %")
        with self.assertRaises(ValueError):
            session.reveal(1)

    def test_actual_loudness_difference_blocks_vote(self):
        with patch("klangschmiede.blind.analyze", side_effect=[Analysis(-17, -3, 5),
                   Analysis(-16.5, -3, 5), Analysis(-17, -3, 5)]):
            with self.assertRaisesRegex(EngineError, "0,3 LU"):
                prepare(self.comparison, self.adaptive)

    def test_silence_unmatched_and_no_eq(self):
        with patch("klangschmiede.blind.analyze", return_value=Analysis(-70, -70, 0)):
            with self.assertRaises(EngineError):
                prepare(self.comparison, self.adaptive)
        self.comparison.matched = False
        with self.assertRaises(EngineError):
            prepare(self.comparison, self.adaptive)
        self.comparison.matched = True
        self.adaptive.candidates = self.adaptive.candidates[:2]
        with self.assertRaisesRegex(EngineError, "Keine unterschiedliche EQ"):
            prepare(self.comparison, self.adaptive)

    def test_changed_source_does_not_train(self):
        self.source.write_bytes(b"another song")
        with patch("klangschmiede.blind.analyze", return_value=Analysis(-17, -3, 5)):
            session = prepare(self.comparison, self.adaptive)
        self.assertIsNone(session.song_hash)
        self.assertFalse(self.store.record(session, session.reveal(0)))

    def test_manual_comparison_never_trains(self):
        with patch("klangschmiede.blind.analyze", return_value=Analysis(-17, -3, 5)):
            session = prepare(self.comparison, shuffle=lambda x: None)
        self.assertEqual(len(session.names), 5)
        self.assertFalse(self.store.record(session, session.reveal(0)))
        self.assertFalse(self.store.path.exists())

    def vote(self, song, index, fmt="wav"):
        session = BlindSession((ORIGINAL, "10 %", "20 %"), (-17, -17, -17),
                               {ORIGINAL: 0, "10 %": 10, "20 %": 20}, song, fmt)
        self.assertFalse(self.store.record(session, None))  # never before revealing
        self.assertTrue(self.store.record(session, session.reveal(index)))

    def test_latest_vote_per_file_format_and_reset(self):
        self.vote("a", 0)
        self.vote("a", 1)
        self.vote("a", 0, "mp3")
        self.assertEqual(self.store.counts("wav"), {10: 1})
        self.assertEqual(self.store.counts("mp3"), {0: 1})
        self.store.clear()
        self.assertFalse(self.store.counts("wav"))
        self.assertFalse(self.store.counts("mp3"))

    def test_previous_global_stength_votes_are_not_reused_for_local_eq(self):
        from contextlib import closing
        with closing(self.store._open()) as conn, conn:
            conn.execute("INSERT INTO votes VALUES (?, ?, ?)", ("legacy", "wav", 20))
        self.assertFalse(self.store.counts("wav"))
        self.vote("legacy", 1)
        self.assertEqual(self.store.counts("wav"), {10: 1})
        with closing(self.store._open()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0], 2)

    def test_band_profiles_are_not_interchangeable_and_must_be_in_clip(self):
        self.adaptive.candidates[2].band_strengths={"demud":10}
        self.adaptive.candidates[3].band_strengths={"tame_highs":10}
        self.adaptive.candidates[3].status="Messbar wirksamer Hörkandidat"
        self.adaptive.regions={"demud":((2,4),),"tame_highs":((50,52),)}
        with patch("klangschmiede.blind.analyze",return_value=Analysis(-17,-3,5)):
            session=prepare(self.comparison,self.adaptive,shuffle=lambda x:None)
        self.assertEqual(session.strengths,{ORIGINAL:0,"10 %":"demud=10"})
        self.assertTrue(self.store.record(session,session.reveal(1)))
        self.assertEqual(self.store.counts("wav"),{"demud=10":1})
        self.comparison.source_start=40
        with patch("klangschmiede.blind.analyze",return_value=Analysis(-17,-3,5)):
            session=prepare(self.comparison,self.adaptive,shuffle=lambda x:None)
        self.assertEqual(session.strengths,{ORIGINAL:0,"20 %":"tame_highs=10"})
        self.assertTrue(self.store.record(session,session.reveal(1)))
        self.assertEqual(self.store.counts("wav"),{"tame_highs=10":1})

    def test_window_profiles_require_each_strength_visible(self):
        candidate=self.adaptive.candidates[2]
        candidate.band_strengths={"tame_highs":20}
        candidate.window_strengths={("tame_highs",2.,4.):10,("tame_highs",40.,42.):20}
        self.adaptive.candidates=self.adaptive.candidates[:3]
        with patch("klangschmiede.blind.analyze",return_value=Analysis(-17,-3,5)):
            with self.assertRaises(EngineError):
                prepare(self.comparison,self.adaptive)
            self.comparison.seconds=50
            session=prepare(self.comparison,self.adaptive,shuffle=lambda x:None)
        self.assertEqual(session.strengths["10 %"],"tame_highs=10/20")

    def test_minimum_evidence_and_no_override_of_quality_warnings(self):
        self.vote("a", 1)
        self.vote("b", 1)
        self.assertIn("mindestens 3", self.store.summary("wav", self.adaptive))
        self.vote("c", None)
        self.assertIn("10 % häufiger gewählt", self.store.summary("wav", self.adaptive))
        self.vote("a", 2)
        self.vote("b", 2)
        self.assertIn("nicht als schonender Kandidat bestätigt", self.store.summary("wav", self.adaptive))
        self.assertNotIn("20 % häufiger gewählt", self.store.summary("wav", self.adaptive))
        self.vote("a", 0)
        self.vote("b", 0)
        self.assertIn("Original bevorzugt", self.store.summary("wav", self.adaptive))
        self.vote("a", None)
        self.assertIn("Keine eindeutige", self.store.summary("wav", self.adaptive))
