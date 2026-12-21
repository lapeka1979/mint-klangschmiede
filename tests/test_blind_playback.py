"""Headless callback regression: GTK controls represented by simple test doubles."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch, Mock

# Import real dependencies before temporarily substituting the GTK namespace.
from klangschmiede import blind, section


def load_callbacks():
    repository = ModuleType("gi.repository")
    repository.Gtk = SimpleNamespace(Window=object)
    gi = ModuleType("gi")
    gi.repository = repository
    path = Path(__file__).resolve().parents[1] / "klangschmiede" / "blind_ui.py"
    spec = importlib.util.spec_from_file_location("klangschmiede._headless_blind_ui", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"gi": gi, "gi.repository": repository}):
        spec.loader.exec_module(module)
    return module.BlindWindow


class BlindPlaybackTest(unittest.TestCase):
    def setUp(self):
        cls = load_callbacks()
        self.dialog = cls.__new__(cls)
        d = self.dialog
        d.session = SimpleNamespace(voted=False, names=("a", "b"))
        d.heard = {0, 1}
        d.target_intervals = {0: [(0, 2_000_000)], 1: [(0, 2_000_000)]}
        d.last_timestamp = 2_000_000
        d.buttons = [Mock(), Mock()]
        d.radios = [Mock(), Mock()]
        d.tie = Mock()
        d.tie.get_active.return_value = True
        d.voice_review = True
        d.voice_select = Mock()
        d.vote_button = Mock()
        d.status = Mock()
        self.media = Mock()
        self.media.get_error.return_value = RuntimeError("Audio")
        d.media = self.media
        d.section_media = {0: self.media, 1: Mock()}

    def test_error_revokes_only_affected_variant_and_locks_review(self):
        d = self.dialog
        d._error(self.media, None, 0)
        self.assertEqual(d.heard, {1})
        self.assertEqual(set(d.target_intervals), {1})
        self.assertIsNone(d.last_timestamp)
        d.voice_select.set_sensitive.assert_called_once_with(False)
        d.vote_button.set_sensitive.assert_called_once_with(False)
        d.buttons[0].set_label.assert_called_once_with("▶ Variante 1")
        d._timestamp(self.media, None, 0)
        self.assertEqual(d.heard, {1})
        self.media.get_timestamp.assert_not_called()

    def test_retry_requires_new_contiguous_target_playback(self):
        d = self.dialog
        d._error(self.media, None, 0)
        retry = Mock()
        retry.get_error.return_value = None
        retry.get_property.return_value = False
        retry.get_playing.return_value = True
        d.media = d.section_media[0] = retry
        d.section_mode = True
        d.target_bounds = (1_000_000, 4_000_000)
        d.threshold = 1_500_000
        for timestamp in range(0, 2_500_000, 100_000):
            retry.get_timestamp.return_value = timestamp
            d._timestamp(retry, None, 0)
        self.assertEqual(d.heard, {1})
        retry.get_timestamp.return_value = 2_500_000
        d._timestamp(retry, None, 0)
        self.assertEqual(d.heard, {0, 1})
        d.voice_select.set_sensitive.assert_called_with(True)
        d.vote_button.set_sensitive.assert_called_with(True)

    def test_background_stream_error_revokes_its_credit(self):
        d = self.dialog
        d.media = d.section_media[1]
        d._error(self.media, None, 0)
        self.assertEqual(d.heard, {1})
        self.assertEqual(d.last_timestamp, 2_000_000)

    def test_stale_stream_or_already_submitted_vote_is_ignored(self):
        d = self.dialog
        obsolete = Mock()
        d._error(obsolete, None, 0)
        self.assertEqual(d.heard, {0, 1})
        d.session.voted = True
        d._error(self.media, None, 0)
        self.assertEqual(d.heard, {0, 1})
        d.vote_button.set_sensitive.assert_not_called()
