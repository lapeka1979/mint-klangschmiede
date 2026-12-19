"""Signalbezogene Regressionstests für Quality First (keine Hörtests)."""
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
from klangschmiede.engine import PRESETS, analyze, master_file, render_preview, native_sample_rate, build_chain
from klangschmiede.match import decode


class QualityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.source = self.dir / "original.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "aevalsrc=0.16*sin(2*PI*440*t)|0.1*sin(2*PI*600*t):s=48000:d=6",
                        "-c:a", "pcm_s24le", str(self.source)], check=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_original_waveform_and_sample_rate(self):
        s = replace(PRESETS["Originalgetreu"], formats=("wav",), fade_out=3, stems=True)
        original = self.source.read_bytes()
        out = master_file(str(self.source), str(self.dir / "out"), s)["wav"]
        self.assertEqual(native_sample_rate(str(out)), 48000)
        np.testing.assert_array_equal(decode(str(self.source), 48000), decode(str(out), 48000))
        self.assertEqual(self.source.read_bytes(), original)

    def test_zero_intensity_bypasses_legacy_profile(self):
        s = replace(PRESETS["Laut (−10 LUFS)"], intensity=0, formats=("wav",))
        out = master_file(str(self.source), str(self.dir / "zero"), s)["wav"]
        np.testing.assert_array_equal(decode(str(self.source), 48000), decode(str(out), 48000))

    def test_dynamics_preserved_with_constant_gain(self):
        s = replace(PRESETS["Dynamic & Punch"], formats=("wav",), preserve_level=False,
                    target_lufs=-10)
        out = master_file(str(self.source), str(self.dir / "dynamic"), s)["wav"]
        a, b = decode(str(self.source), 48000), decode(str(out), 48000)
        gain = np.sum(a * b) / np.sum(a * a)
        np.testing.assert_allclose(b, a * gain, atol=2e-6)
        self.assertLessEqual(analyze(str(out)).true_peak, -0.8)

    def test_original_mp3_no_reencoding(self):
        src = self.dir / "original.mp3"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(self.source),
                        "-c:a", "libmp3lame", "-b:a", "192k", str(src)], check=True)
        out = master_file(str(src), str(self.dir / "out"),
                          replace(PRESETS["Originalgetreu"], formats=("mp3",)))["mp3"]
        np.testing.assert_array_equal(decode(str(src), 48000), decode(str(out), 48000))

    def test_intelligent_defaults_and_advice(self):
        from klangschmiede.advisor import recommend
        s = PRESETS["Intelligent"]
        self.assertEqual(next(iter(PRESETS)), "Intelligent")
        self.assertTrue(s.preserve_dynamics and s.preserve_level)
        self.assertEqual(s.compression, 0)
        adv = recommend(str(self.source), conservative=True)
        for key in ("mono_bass", "exciter", "bass_boost"):
            self.assertFalse(adv.changes[key])
        self.assertEqual(adv.changes["compression"], 0)

    def test_intelligent_preserves_mono_layout(self):
        from klangschmiede.engine import native_channels
        mono = self.dir / "mono.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(self.source),
                        "-ac", "1", "-c:a", "pcm_s24le", str(mono)], check=True)
        s = replace(PRESETS["Intelligent"], formats=("wav",), tame_highs=True)
        out = master_file(str(mono), str(self.dir / "mono-out"), s)["wav"]
        self.assertEqual(native_channels(str(out)), 1)
        self.assertEqual(native_sample_rate(str(out)), 48000)

    def test_preview_from_export(self):
        s = replace(PRESETS["Originalgetreu"], formats=("mp3",))
        pv = render_preview(str(self.source), s, seconds=2, level_match=False)
        try:
            self.assertTrue(any(Path(pv.folder).glob("*_klangschmiede.mp3")))
            self.assertAlmostEqual(len(decode(str(pv.master), 48000)) / 48000, 2, delta=0.05)
        finally:
            pv.cleanup()

    def test_stereo_energy_detects_out_of_phase_signal(self):
        from klangschmiede import dynamics
        from klangschmiede.match import average_spectrum
        sr = 44100
        t = np.arange(sr * 3) / sr
        low = 0.1 * np.sin(2 * np.pi * 440 * t)
        high = 0.2 * np.sin(2 * np.pi * 7000 * t) * ((t > 1) & (t < 1.6))
        x = np.stack((low + high, low - high), axis=1).astype(np.float32)
        red = dynamics.band_reduction(x, sr, dynamics.HARSH)
        self.assertGreater(float(red.max()), 2.0)
        anti = np.stack((low, -low), axis=1)
        same = np.stack((low, low), axis=1)
        np.testing.assert_allclose(average_spectrum(anti, sr)[1],
                                   average_spectrum(same, sr)[1])
        self.assertEqual(float(dynamics.band_reduction(x, 8000, dynamics.HARSH).max()), 0)

    def test_peak_guard_on_encoded_mp3(self):
        s = replace(PRESETS["Dynamic & Punch"], formats=("mp3",),
                    preserve_level=False, target_lufs=-7, true_peak=-1)
        out = master_file(str(self.source), str(self.dir / "peak"), s)["mp3"]
        self.assertLessEqual(analyze(str(out)).true_peak, -0.9)
