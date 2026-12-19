"""Echter Profi-Modus-Test mit Demucs. Läuft nur, wenn KLANGSCHMIEDE_STEMS_VENV gesetzt ist."""
import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from klangschmiede import stems
from klangschmiede.engine import PRESETS, analyze, master_file


@unittest.skipUnless(os.environ.get("KLANGSCHMIEDE_STEMS_VENV"), "Demucs-Umgebung nicht gesetzt")
class DemucsTest(unittest.TestCase):
    def test_installation_und_mastering(self):
        if not stems.is_installed():
            steps = []
            stems.install(lambda m, f: steps.append(f), print)
            self.assertEqual(steps[-1], 1.0)
        self.assertTrue(stems.is_installed())
        with tempfile.TemporaryDirectory() as d:
            song = Path(d) / "song.mp3"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "aevalsrc='0.3*sin(2*PI*110*t)+0.2*sin(2*PI*440*t)*gt(sin(2*PI*2*t),0)':d=12",
                            "-ac", "2", str(song)], check=True)
            seen = []
            s = replace(PRESETS["Streaming (−14 LUFS)"], stems=True, vocal_gain=1.0, formats=("wav",),
                        instrumental=True, export_stems=True)
            out = master_file(str(song), str(Path(d) / "out"), s, lambda m, f: seen.append((m, f)))
            self.assertTrue(out["wav_instrumental"].name.endswith("song_instrumental_klangschmiede.wav"))
            self.assertEqual(len(list((Path(d) / "out" / "song_spuren").glob("*.wav"))), 4)
            r = analyze(str(out["wav"]))
            self.assertAlmostEqual(r.lufs, -14, delta=1.0)
            self.assertTrue(any("Stem-Trennung" in m for m, _ in seen))
            fr = [f for _, f in seen]
            self.assertEqual(fr, sorted(fr))
            print("Profi-Modus:", r.text())
            # hohe Qualität (htdemucs_ft, vier Modelle): Fortschritt muss trotzdem nur vorwärts laufen
            seen = []
            hq = replace(s, stem_quality="hoch", instrumental=False, export_stems=False)
            out = master_file(str(song), str(Path(d) / "hq"), hq, lambda m, f: seen.append((m, f)))
            fr = [f for _, f in seen]
            self.assertEqual(fr, sorted(fr))
            self.assertTrue(any("Stem-Trennung 7" in m or "Stem-Trennung 8" in m for m, _ in seen))
            print("Profi-Modus hoch:", analyze(str(out["wav"])).text())


if __name__ == "__main__":
    unittest.main()
