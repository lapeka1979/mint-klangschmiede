import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from klangschmiede.engine import PRESETS, analyze, master_file


def make_song(path: Path, seconds: int = 12) -> None:
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         f"aevalsrc='0.9*sin(2*PI*60*t)*exp(-8*mod(t,0.5))+0.1*sin(2*PI*440*t)"
         f"|0.8*sin(2*PI*60*t)*exp(-8*mod(t,0.5))+0.1*sin(2*PI*660*t)':d={seconds}",
         "-b:a", "192k", str(path)],
        check=True,
    )


class EngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.song = cls.dir / "song.mp3"
        cls.ref = cls.dir / "ref.m4a"
        make_song(cls.song)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "anoisesrc=d=10:c=pink:a=0.3", "-ac", "2", str(cls.ref)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check_preset(self, name, **extra):
        s = replace(PRESETS[name], formats=("wav", "mp3", "flac"), **extra)
        outs = master_file(str(self.song), str(self.dir / name[:4]), s)
        self.assertEqual(set(outs), {"wav", "mp3", "flac"})
        result = analyze(str(outs["wav"]))
        self.assertAlmostEqual(result.lufs, s.target_lufs, delta=1.0)
        self.assertLessEqual(result.true_peak, s.true_peak + 0.3)
        return result

    def test_streaming(self):
        self.check_preset("Streaming (−14 LUFS)")

    def test_laut(self):
        self.check_preset("Laut (−10 LUFS)")

    def test_dynamisch_ohne_korrekturen(self):
        self.check_preset("Dynamisch (−16 LUFS)", highpass=False, tame_highs=False,
                          demud=False, mono_bass=False, compression=0.0)

    def test_referenz(self):
        s = replace(PRESETS["Referenzsong angleichen"], reference=str(self.ref), formats=("wav",))
        outs = master_file(str(self.song), str(self.dir / "ref_out"), s)
        self.assertTrue(outs["wav"].exists())
        self.assertLessEqual(analyze(str(outs["wav"])).true_peak, -0.7)


    def test_vorschau(self):
        from klangschmiede.engine import duration, render_preview
        self.assertAlmostEqual(duration(str(self.song)), 12, delta=0.2)
        pv = render_preview(str(self.song), PRESETS["Laut (−10 LUFS)"], seconds=5)
        try:
            self.assertAlmostEqual(duration(str(pv.master)), 5, delta=0.2)
            # A und B spielen gleich laut, und das Original wird nicht übersteuert
            a, b = analyze(str(pv.original)), analyze(str(pv.master))
            self.assertAlmostEqual(a.lufs, b.lufs, delta=0.5)
            self.assertLessEqual(a.true_peak, -0.7)
        finally:
            pv.cleanup()
        self.assertFalse(Path(pv.folder).exists())

    def test_frequenzkurve(self):
        from klangschmiede.match import spectrum_curve
        f, db = spectrum_curve(str(self.song))
        self.assertEqual(len(f), len(db))
        self.assertAlmostEqual(f[0], 20, delta=0.1)
        self.assertTrue((db == db).all())  # keine NaN

    def _noise(self, name, flt, stereo="-ac 2"):
        out = self.dir / f"{name}.mp3"
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
               "anoisesrc=d=10:c=pink:a=0.2", "-af", flt] + stereo.split() + [str(out)]
        subprocess.run(cmd, check=True)
        return str(out)

    def test_empfehlung(self):
        from klangschmiede.advisor import recommend
        neutral = recommend(self._noise("neutral", "volume=1"))
        self.assertFalse(neutral.changes["demud"])
        self.assertFalse(neutral.changes["tame_highs"])
        self.assertEqual(neutral.changes["width"], 1.15)  # mono-Rauschen -> breiter
        self.assertTrue(recommend(self._noise("scharf", "equalizer=f=7000:t=q:w=1:g=9")).changes["tame_highs"])
        self.assertTrue(recommend(self._noise("matschig", "equalizer=f=300:t=q:w=1:g=9")).changes["demud"])
        # Bass, der links und rechts verschieden ist -> Mono-Bass empfehlen
        wide = self.dir / "breitbass.mp3"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "aevalsrc='0.4*sin(2*PI*60*t)|0.4*sin(2*PI*60*t+2)':d=8", str(wide)], check=True)
        self.assertTrue(recommend(str(wide)).changes["mono_bass"])

    def test_stille_und_ausblenden(self):
        from klangschmiede.engine import duration
        src = self.dir / "stille.mp3"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "aevalsrc='if(between(t,3,9),0.3*sin(2*PI*220*t),0)':d=12",
                        "-ac", "2", str(src)], check=True)
        s = replace(PRESETS["Streaming (−14 LUFS)"], formats=("wav",), fade_out=2.0)
        out = master_file(str(src), str(self.dir / "stille_out"), s)["wav"]
        self.assertAlmostEqual(duration(str(out)), 6.0, delta=0.4)
        # letzte halbe Sekunde deutlich leiser als die Mitte (ausgeblendet)
        tail = self.dir / "tail.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-sseof", "-0.5", "-i", str(out),
                        str(tail)], check=True)
        mid = self.dir / "mid.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "2", "-t", "0.5", "-i", str(out),
                        str(mid)], check=True)
        from klangschmiede.match import decode
        import numpy as np
        rms = lambda p: float(np.sqrt(np.mean(decode(str(p), 44100) ** 2)))
        self.assertLess(rms(tail), rms(mid) * 0.5)

    def test_bass_anheben_in_kette(self):
        from klangschmiede.engine import build_chain
        self.assertIn("bass=g=2.5", build_chain(replace(PRESETS["Streaming (−14 LUFS)"], bass_boost=True)))
        self.assertNotIn("bass=g", build_chain(PRESETS["Streaming (−14 LUFS)"]))

    def test_wav16(self):
        s = replace(PRESETS["Streaming (−14 LUFS)"], formats=("wav", "wav16"))
        outs = master_file(str(self.song), str(self.dir / "w16"), s)
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name",
                                "-of", "csv=p=0", str(outs["wav16"])], capture_output=True, text=True)
        self.assertEqual(probe.stdout.strip(), "pcm_s16le")
        self.assertTrue(outs["wav16"].name.endswith("_16bit.wav"))

    def test_album(self):
        from klangschmiede.engine import album_targets
        quiet_song = self._noise("ballade", "volume=-20dB")
        loud_song = self._noise("party", "volume=0dB")
        t = album_targets([quiet_song, loud_song], PRESETS["Streaming (−14 LUFS)"])
        self.assertLess(t[quiet_song], t[loud_song])
        self.assertAlmostEqual((t[quiet_song] + t[loud_song]) / 2, -14, delta=0.2)
        self.assertGreaterEqual(t[quiet_song], -17.0)

    def test_abbrechen(self):
        import threading
        from klangschmiede.engine import Cancelled, set_cancel_event
        ev = threading.Event()
        ev.set()
        set_cancel_event(ev)
        try:
            with self.assertRaises(Cancelled):
                master_file(str(self.song), str(self.dir / "abbruch"), PRESETS["Streaming (−14 LUFS)"])
        finally:
            set_cancel_event(None)

    def test_glanz_empfehlung(self):
        from klangschmiede.advisor import recommend
        cut = self._noise("abgeschnitten", "lowpass=f=15500:poles=2,lowpass=f=15500:poles=2,lowpass=f=16000")
        self.assertTrue(recommend(cut).changes["exciter"])
        full = self.dir / "voll.flac"  # MP3 würde selbst die Höhen abschneiden
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "anoisesrc=d=10:c=pink:a=0.2", "-ac", "2", str(full)], check=True)
        self.assertFalse(recommend(str(full)).changes["exciter"])
        s = replace(PRESETS["Streaming (−14 LUFS)"], exciter=True, presence=True, formats=("wav",))
        out = master_file(cut, str(self.dir / "glanz"), s)["wav"]
        self.assertTrue(out.exists())

    def test_ordner_ueberwachen(self):
        import shutil
        import time
        from klangschmiede.watcher import FolderWatcher
        folder = self.dir / "downloads"
        folder.mkdir()
        shutil.copy(self.song, folder / "alt.mp3")
        w = FolderWatcher(str(folder), settle_seconds=0)
        self.assertEqual(w.poll(), [])                       # alte Datei wird ignoriert
        shutil.copy(self.song, folder / "neu.mp3")
        (folder / "neu_klangschmiede.mp3").write_bytes(b"x")  # eigene Ausgabe ignorieren
        self.assertEqual(w.poll(), [])                       # erst Größe merken
        time.sleep(0.1)
        self.assertEqual(w.poll(), [str(folder / "neu.mp3")])
        self.assertEqual(w.poll(), [])                       # nur einmal melden

    def test_fortschritt(self):
        seen = []
        master_file(str(self.song), str(self.dir / "fort"),
                    replace(PRESETS["Streaming (−14 LUFS)"], formats=("mp3",)),
                    lambda m, f: seen.append((m, f)))
        fracs = [f for _, f in seen]
        self.assertEqual(fracs, sorted(fracs))                      # nur vorwärts
        self.assertTrue(any("%" in m for m, _ in seen))            # Prozent je Schritt
        self.assertEqual(fracs[-1], 1.0)

    def test_dynamischer_eq_nur_bei_bedarf(self):
        import numpy as np
        from scipy import signal
        from klangschmiede import dynamics
        sr = 44100
        t = np.arange(sr * 8) / sr
        rng = np.random.default_rng(1)
        b, a = signal.butter(1, 2000, fs=sr)
        base = signal.lfilter(b, a, rng.standard_normal(len(t))) * 0.3
        sos = signal.butter(4, [5000, 10000], "bandpass", fs=sr, output="sos")
        bursts = signal.sosfilt(sos, rng.standard_normal(len(t))) * 0.5 * (((t > 2) & (t < 3)) | ((t > 5) & (t < 6)))
        x = np.stack([base + bursts] * 2, axis=1).astype(np.float32)
        y, _ = dynamics.process(x, sr, harsh=True, mud=False)

        def level(z, mask):
            return 10 * np.log10(np.mean(signal.sosfilt(sos, z[:, 0])[mask] ** 2))
        burst, quiet = (t > 2.2) & (t < 2.8), (t > 0.5) & (t < 1.8)
        self.assertLess(level(y, burst) - level(x, burst), -2.0)          # scharfe Stelle gezähmt
        self.assertAlmostEqual(level(y, quiet) - level(x, quiet), 0, delta=0.3)  # Rest unberührt

    def test_kette_2(self):
        from klangschmiede.engine import build_chain
        base = PRESETS["Streaming (−14 LUFS)"]
        g = build_chain(base)
        for part in ("acrossover", "highshelf=f=8000", "asoftclip", "c=FR"):
            self.assertIn(part, g)
        self.assertNotIn("equalizer=f=300", g)  # Matsch macht jetzt der dynamische EQ
        old = build_chain(replace(base, dynamic_eq=False, multiband=False, air=False, saturation=0))
        self.assertIn("equalizer=f=300", old)
        self.assertNotIn("acrossover", old)
        for variant in (base, replace(base, mono_bass=False, air=False, saturation=0, compression=0)):
            out = master_file(str(self.song), str(self.dir / "k2"), replace(variant, formats=("wav",)))
            r = analyze(str(out["wav"]))
            self.assertAlmostEqual(r.lufs, -14, delta=1.0)
            self.assertLessEqual(r.true_peak, -0.7)

    def test_stem_remix_ohne_demucs(self):
        """Neu-Mischen mit vier künstlichen Spuren (Demucs selbst testet der CI-Job „Profi-Modus“)."""
        from klangschmiede import stems
        parts = {}
        for name, flt in (("vocals", "sine=f=440:d=6"), ("drums", "anoisesrc=d=6:a=0.1"),
                          ("bass", "sine=f=60:d=6"), ("other", "sine=f=1000:d=6")):
            parts[name] = self.dir / f"stem_{name}.wav"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", flt,
                            "-ac", "2", "-ar", "44100", str(parts[name])], check=True)
        out, inst = self.dir / "remix.wav", self.dir / "instrumental.wav"
        stems.remix(parts, str(out), vocal_gain_db=2.0, clean=0.7, instrumental_wav=str(inst))
        from klangschmiede.engine import duration
        from klangschmiede.match import decode
        import numpy as np
        from scipy import signal
        self.assertAlmostEqual(duration(str(out)), 6, delta=0.2)
        self.assertAlmostEqual(duration(str(inst)), 6, delta=0.2)

        def at_440(p):  # Pegel des „Gesangs“ (440-Hz-Ton)
            f, psd = signal.welch(decode(str(p), 44100).mean(axis=1), 44100, nperseg=8192)
            return 10 * np.log10(psd[(f > 430) & (f < 450)].mean())
        self.assertGreater(at_440(out) - at_440(inst), 30)  # Instrumental ohne Gesang
        saved = stems.export_stems(parts, self.dir / "spuren")
        self.assertEqual(sorted(p.name for p in saved), ["Bass.wav", "Drums.wav", "Gesang.wav", "Rest.wav"])


if __name__ == "__main__":
    unittest.main()
