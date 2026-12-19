"""Profi-Modus: Stem-Trennung mit Demucs und getrennte Bearbeitung der Spuren.

Demucs (mit PyTorch) ist zu groß für das .deb-Paket. Es wird auf Wunsch in eine
eigene Python-Umgebung unter ~/.local/share/mint-klangschmiede/ installiert
(ca. 1,2 GB) und dort ausgeführt. Das System bleibt unberührt; Löschen des
Ordners entfernt alles wieder.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from .engine import Cancelled, EngineError, _cancelled, _run, ffmpeg_bin

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "mint-klangschmiede"
VENV = Path(os.environ.get("KLANGSCHMIEDE_STEMS_VENV") or DATA / "stems-venv")
MODEL = "htdemucs"
MODELS = {
    "schnell": "htdemucs",      # 1 Modell
    "hoch": "htdemucs_ft",      # 4 feinjustierte Modelle (je Spur eins), saubererer Gesang, ~4x Zeit
}
STEMS = ("vocals", "drums", "bass", "other")
TORCH_INDEX = "https://download.pytorch.org/whl/cpu"

Progress = Callable[[str, float], None]


def venv_python() -> Path:
    return VENV / "bin" / "python"


def is_installed() -> bool:
    py = venv_python()
    if not py.exists():
        return False
    proc = subprocess.run([str(py), "-c", "import demucs, numpy, soundfile"],
                          capture_output=True)
    return proc.returncode == 0


def _stream(args: list[str], on_line: Callable[[str], None], timeout: float) -> int:
    """Führt einen Befehl aus, meldet jede Ausgabezeile (auch \\r-Fortschritt), abbrechbar."""
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    os.set_blocking(p.stdout.fileno(), False)
    buf = b""
    deadline = time.monotonic() + timeout
    while True:
        chunk = None
        try:
            chunk = p.stdout.read()
        except (BlockingIOError, OSError):
            pass
        if chunk:
            buf += chunk
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for part in parts:
                if part.strip():
                    on_line(part.decode(errors="replace").strip())
        if p.poll() is not None and not chunk:
            if buf.strip():
                on_line(buf.decode(errors="replace").strip())
            return p.returncode
        if _cancelled() or time.monotonic() > deadline:
            p.kill()
            p.wait()
            if _cancelled():
                raise Cancelled("Abgebrochen.")
            raise EngineError("Zeitlimit überschritten.")
        time.sleep(0.1)


def install(progress: Progress | None = None, log: Callable[[str], None] | None = None) -> None:
    """Installiert Demucs in eine eigene Umgebung. Braucht Internet, ca. 1,2 GB."""
    say = progress or (lambda m, f: None)
    out = log or (lambda line: None)
    base_py = sys.executable or shutil.which("python3")
    if not venv_python().exists():
        say("Python-Umgebung wird angelegt …", 0.02)
        VENV.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run([base_py, "-m", "venv", str(VENV)], capture_output=True, text=True)
        if proc.returncode != 0:
            shutil.rmtree(VENV, ignore_errors=True)
            raise EngineError("Python-Umgebung konnte nicht angelegt werden. Bitte installieren:\n"
                              "sudo apt install python3-venv\n" + proc.stderr.strip()[-300:])
    pip = [str(venv_python()), "-m", "pip", "install", "--progress-bar", "off",
           "--disable-pip-version-check"]
    steps = (
        ("pip wird aktualisiert …", 0.05, pip + ["--upgrade", "pip"]),
        ("PyTorch wird geladen (ca. 700 MB) …", 0.10, pip + ["torch", "torchaudio",
                                                             "--index-url", TORCH_INDEX]),
        ("Demucs wird installiert …", 0.80, pip + ["demucs", "numpy", "soundfile"]),
    )
    for msg, frac, cmd in steps:
        say(msg, frac)

        def line(text, msg=msg):
            if text.startswith(("Downloading", "Installing", "Successfully", "ERROR", "error")):
                out(text[:160])
        code = _stream(cmd, line, timeout=3600)
        if code != 0:
            raise EngineError(f"Installation fehlgeschlagen bei: {msg} (Internet prüfen und erneut versuchen)")
    if not is_installed():
        raise EngineError("Installation unvollständig – Demucs lässt sich nicht laden.")
    say("Profi-Modus installiert", 1.0)


def uninstall() -> None:
    shutil.rmtree(VENV, ignore_errors=True)


def separate(src: str, workdir: str, progress: Progress | None = None,
             quality: str = "schnell") -> dict[str, Path]:
    """Trennt einen Song in Gesang, Drums, Bass und Rest (WAV, 32 Bit float)."""
    say = progress or (lambda m, f: None)
    if not is_installed():
        raise EngineError("Profi-Modus ist nicht installiert (Knopf „Installieren …“).")
    # Demucs liest WAV am zuverlässigsten: vorher mit ffmpeg umwandeln
    wav = os.path.join(workdir, "stem_input.wav")
    _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-y", "-i", src, "-ac", "2", "-ar", "44100",
          "-c:a", "pcm_f32le", wav])
    out_root = os.path.join(workdir, "stems")
    say("Stem-Trennung 0 %", 0.0)
    model = MODELS.get(quality, MODEL)
    passes = 4 if model == "htdemucs_ft" else 1  # htdemucs_ft zeigt 4 Fortschrittsbalken
    state = {"pass": 0, "last": -1}

    def line(text):
        m = re.search(r"(\d+)%\|", text)
        if m:
            pct = int(m.group(1))
            if pct < state["last"]:      # neuer Balken = nächstes Teilmodell
                state["pass"] = min(passes - 1, state["pass"] + 1)
            state["last"] = pct
            frac = (state["pass"] + pct / 100) / passes
            say(f"Stem-Trennung {int(frac * 100)} %", frac)

    env_cmd = [str(venv_python()), "-m", "demucs", "-n", model, "--float32",
               "-j", str(max(1, min(4, (os.cpu_count() or 2) // 2))), "-o", out_root, wav]
    code = _stream(env_cmd, line, timeout=3600)
    folder = Path(out_root) / model / Path(wav).stem
    result = {name: folder / f"{name}.wav" for name in STEMS}
    if code != 0 or not all(p.exists() for p in result.values()):
        raise EngineError("Stem-Trennung fehlgeschlagen.")
    say("Stem-Trennung fertig", 1.0)
    return result


def stem_chain(vocal_gain_db: float = 0.0, punch: float = 0.5, clean: float = 0.5,
               with_vocals: bool = True) -> str:
    """ffmpeg-Graph: 4 Eingänge (Gesang, Drums, Bass, Rest) → bearbeitet → [mix].

    Ohne Gesang (Instrumental) wird Eingang 0 ignoriert.
    """
    p = max(0.0, min(1.0, punch))
    c = max(0.0, min(1.0, clean))
    # Leises Rauschen/„digitales Flirren“ nur in der Stimme mindern (adaptiv, sanft)
    denoise = f"afftdn=nr={6 + 14 * c:.1f}:nf=-50:tn=1:gs=3," if c > 0.01 else ""
    vocals = (f"[0:a]highpass=f=80:poles=2,{denoise}deesser=i=0.4:m=0.5:f=0.5:s=o,"
              f"equalizer=f=3000:t=q:w=1:g=1,"
              f"acompressor=threshold=-20dB:ratio=2.5:attack=5:release=80:knee=4,"
              f"volume={vocal_gain_db:.1f}dB[v]")
    # langsamer Attack lässt Anschläge durch → mehr Punch
    drums = (f"[1:a]highpass=f=30:poles=2,"
             f"acompressor=threshold={-14 - 8 * p:.1f}dB:ratio={1.5 + 2.5 * p:.2f}:"
             f"attack={10 + 30 * p:.0f}:release=120:knee=4[d]")
    bass = ("[2:a]highpass=f=30:poles=2,pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,"
            "acompressor=threshold=-20dB:ratio=3:attack=20:release=150:knee=6[b]")
    # Rest (Gitarren, Synths, Chöre) etwas breiter – der Gesang bleibt in der Mitte
    other = "[3:a]highpass=f=50:poles=2,equalizer=f=300:t=q:w=1:g=-1.5,stereotools=slev=1.15[o]"
    drums += ";[d]stereotools=slev=1.05[d2]"
    if not with_vocals:
        return (";".join((drums, bass, other)) + ";[0:a]anullsink;"
                "[d2][b][o]amix=inputs=3:normalize=0[mix]")
    return ";".join((vocals, drums, bass, other)) + ";[v][d2][b][o]amix=inputs=4:normalize=0[mix]"


def export_stems(stems: dict[str, Path], folder: Path) -> list[Path]:
    """Speichert die rohen Spuren als WAV 24 Bit (z. B. für einen eigenen Mix)."""
    folder.mkdir(parents=True, exist_ok=True)
    names = {"vocals": "Gesang", "drums": "Drums", "bass": "Bass", "other": "Rest"}
    out = []
    for key, path in stems.items():
        dest = folder / f"{names.get(key, key)}.wav"
        _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-y", "-i", str(path), "-c:a", "pcm_s24le",
              str(dest)])
        out.append(dest)
    return out


def remix(stems: dict[str, Path], out_wav: str, vocal_gain_db: float = 0.0,
          punch: float = 0.5, clean: float = 0.5, instrumental_wav: str | None = None) -> None:
    """Bearbeitet die Spuren einzeln (Gesang zusätzlich mit dyn. De-Esser) und mischt neu."""
    from . import dynamics, match
    sr = 44100
    vox = match.decode(str(stems["vocals"]), sr)
    vox, _ = dynamics.process(vox, sr, harsh=True, mud=False, sibilance=True)
    vox_path = str(Path(out_wav).with_name("vocals_dyn.wav"))
    match.encode_wav(vox, vox_path, sr)
    del vox
    args = [ffmpeg_bin(), "-hide_banner", "-nostats", "-y", "-i", vox_path]
    for name in ("drums", "bass", "other"):
        args += ["-i", str(stems[name])]
    _run(args + ["-filter_complex", stem_chain(vocal_gain_db, punch, clean), "-map", "[mix]",
                 "-c:a", "pcm_f32le", out_wav])
    if instrumental_wav:
        _run(args + ["-filter_complex", stem_chain(vocal_gain_db, punch, clean, with_vocals=False),
                     "-map", "[mix]", "-c:a", "pcm_f32le", instrumental_wav])
