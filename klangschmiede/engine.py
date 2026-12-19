"""Mastering-Kern der Klangschmiede.

Alles läuft über ffmpeg (Filter + zweistufige EBU-R128-Normalisierung).
Der Referenz-Abgleich (match.py) braucht zusätzlich numpy/scipy.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

# Formate, die vor dem Speichern noch ein eigenes Filter brauchen
FORMAT_FILTER = {"wav16": "aresample=osf=s16:dither_method=triangular_hp"}

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}


@dataclass
class Settings:
    """Alle Einstellungen eines Mastering-Durchlaufs."""

    target_lufs: float = -14.0
    true_peak: float = -1.0
    lra: float = 11.0
    # Suno-Korrekturen
    highpass: bool = True          # Rumpeln unter 30 Hz entfernen
    tame_highs: bool = True        # scharfe Höhen / "Zischeln" zähmen
    demud: bool = True             # matschige Mitten (um 300 Hz) absenken
    mono_bass: bool = True         # Bass unter 120 Hz in Mono
    bass_boost: bool = False       # dünnen Bass um 90 Hz anheben
    presence: bool = False         # Gesang/Präsenz um 3 kHz leicht anheben
    exciter: bool = False          # „Glanz“: Obertöne über 16 kHz ergänzen (abgeschnittene MP3-Höhen)
    # Mastering-Kette 2.0
    dynamic_eq: bool = True        # Schärfe/Matsch/Zischlaute nur bei Bedarf absenken
    multiband: bool = True         # Kompression in 3 Bändern statt einem
    air: bool = True               # Seiten-Signal ab 8 kHz +2 dB („Luft“, wirkt breiter)
    saturation: float = 0.2        # sanfte Wärme (0 = aus)
    # Profi-Modus (Stem-Trennung, braucht installiertes Demucs)
    stems: bool = False
    vocal_gain: float = 0.0        # Gesang lauter/leiser in dB (−3 … +3)
    punch: float = 0.5             # Drum-Punch 0..1
    vocal_clean: float = 0.5       # Gesang säubern (Rauschen/Artefakte) 0..1
    stem_quality: str = "schnell"  # "schnell" (htdemucs) oder "hoch" (htdemucs_ft, ~4x Zeit)
    instrumental: bool = False     # zusätzlich gemasterte Instrumental-Version
    export_stems: bool = False     # rohe Spuren zusätzlich als WAV speichern
    trim_silence: bool = True      # Stille am Anfang/Ende entfernen
    fade_out: float = 0.0          # Ausblenden am Ende in Sekunden (0 = aus)
    width: float = 1.0             # Stereobreite (1.0 = unverändert)
    compression: float = 0.5       # 0 = aus, 1 = kräftig
    # Referenz
    reference: str | None = None
    match_strength: float = 0.7    # 0..1, wie stark der Klang angeglichen wird
    # Ausgabe
    formats: tuple[str, ...] = ("wav", "mp3")
    sample_rate: int = 44100


PRESETS: dict[str, Settings] = {
    "Streaming (−14 LUFS)": Settings(),
    "Laut (−10 LUFS)": Settings(target_lufs=-10.0, true_peak=-1.0, lra=7.0, compression=0.8),
    "Dynamisch (−16 LUFS)": Settings(target_lufs=-16.0, lra=14.0, compression=0.25),
    "Referenzsong angleichen": Settings(),
}

FORMAT_ARGS = {
    "wav": (".wav", ["-c:a", "pcm_s24le"]),
    "wav16": ("_16bit.wav", ["-c:a", "pcm_s16le"]),
    "flac": (".flac", ["-c:a", "flac", "-sample_fmt", "s32"]),
    "mp3": (".mp3", ["-c:a", "libmp3lame", "-b:a", "320k"]),
}


@dataclass
class Analysis:
    lufs: float
    true_peak: float
    lra: float
    threshold: float = 0.0

    def text(self) -> str:
        return f"{self.lufs:.1f} LUFS · Peak {self.true_peak:.1f} dBTP · LRA {self.lra:.1f} LU"


class EngineError(RuntimeError):
    pass


def ffmpeg_bin() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise EngineError("ffmpeg wurde nicht gefunden. Bitte installieren: sudo apt install ffmpeg")
    return exe


STEP_TIMEOUT = 900  # Sekunden pro ffmpeg-Schritt, damit nichts ewig hängt


class Cancelled(EngineError):
    """Der Benutzer hat abgebrochen."""


_local = threading.local()


def set_cancel_event(event: threading.Event | None) -> None:
    """Abbruch-Signal für alle ffmpeg-Aufrufe im aktuellen Thread."""
    _local.cancel = event


def _cancelled() -> bool:
    ev = getattr(_local, "cancel", None)
    return bool(ev and ev.is_set())


def set_step_progress(callback: Callable[[float], None] | None) -> None:
    """Rückmeldung der Abspielzeit (Sekunden) während eines ffmpeg-Schritts."""
    _local.step_cb = callback


def _proc(args: list[str], input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    """Wie subprocess.run, aber abbrechbar, mit Zeitlimit und Fortschritt."""
    if _cancelled():
        raise Cancelled("Abgebrochen.")
    step_cb = getattr(_local, "step_cb", None)
    if step_cb and args and os.path.basename(args[0]).startswith("ffmpeg"):
        args = [args[0], "-progress", "pipe:2", *args[1:]]
    p = subprocess.Popen(args, stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []

    def read_out():
        for chunk in iter(lambda: p.stdout.read(65536), b""):
            out_chunks.append(chunk)

    def read_err():
        for line in iter(p.stderr.readline, b""):
            err_chunks.append(line)
            if step_cb and line.startswith(b"out_time_us="):
                try:
                    step_cb(int(line[12:]) / 1e6)
                except (ValueError, Exception):  # Fortschritt ist nur Anzeige
                    pass

    def write_in():
        try:
            p.stdin.write(input_bytes)
            p.stdin.close()
        except (BrokenPipeError, OSError):
            pass

    threads = [threading.Thread(target=read_out, daemon=True),
               threading.Thread(target=read_err, daemon=True)]
    if input_bytes is not None:
        threads.append(threading.Thread(target=write_in, daemon=True))
    for t in threads:
        t.start()
    deadline = time.monotonic() + STEP_TIMEOUT
    while True:
        try:
            p.wait(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if _cancelled() or time.monotonic() > deadline:
                p.kill()
                p.wait()
                for t in threads:
                    t.join(timeout=2)
                if _cancelled():
                    raise Cancelled("Abgebrochen.") from None
                raise EngineError(f"ffmpeg hat nach {STEP_TIMEOUT // 60} Minuten nicht "
                                  "geantwortet und wurde abgebrochen.") from None
    for t in threads:
        t.join()
    return subprocess.CompletedProcess(args, p.returncode, b"".join(out_chunks), b"".join(err_chunks))


def _run(args: list[str], input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    proc = _proc(args, input_bytes)
    if proc.returncode != 0:
        tail = proc.stderr.decode(errors="replace").strip().splitlines()[-8:]
        raise EngineError("ffmpeg-Fehler:\n" + "\n".join(tail))
    return proc


def _parse_loudnorm(stderr: str) -> dict:
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.S)
    if not match:
        raise EngineError("Lautheitsmessung fehlgeschlagen (keine loudnorm-Daten).")
    return json.loads(match.group(0))


def _num(value: str, fallback: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return fallback
    return fallback if v != v or v in (float("inf"), float("-inf")) else v


def analyze(path: str, prefilter: str = "") -> Analysis:
    """Misst integrierte Lautheit, True Peak und Lautheitsumfang."""
    chain = (prefilter + "," if prefilter else "") + "loudnorm=print_format=json"
    proc = _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", path,
                 "-af", chain, "-f", "null", "-"])
    data = _parse_loudnorm(proc.stderr.decode(errors="replace"))
    return Analysis(
        lufs=_num(data.get("input_i"), -70.0),
        true_peak=_num(data.get("input_tp"), -70.0),
        lra=_num(data.get("input_lra"), 0.0),
        threshold=_num(data.get("input_thresh"), -70.0),
    )


def silence_bounds(path: str, threshold_db: float = -60.0) -> tuple[float, float] | None:
    """Liefert (Anfang, Ende) des hörbaren Teils oder None, wenn nichts zu kürzen ist."""
    total = duration(path)
    proc = _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", path,
                 "-af", f"silencedetect=n={threshold_db}dB:d=0.05", "-f", "null", "-"])
    log = proc.stderr.decode(errors="replace")
    starts = [float(v) for v in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(v) for v in re.findall(r"silence_end: (-?[\d.]+)", log)]
    begin, end = 0.0, total
    if starts and starts[0] <= 0.01 and ends:
        begin = ends[0]
    if starts and (len(ends) < len(starts) or ends[-1] >= total - 0.05):
        end = starts[-1]
    if end - begin < 1.0 or (begin < 0.02 and end > total - 0.02):
        return None
    return begin, end


def build_chain(s: Settings, bounds: tuple[float, float] | None = None) -> str:
    """Baut die Filterkette (ohne Lautheitsnormalisierung) als -filter_complex-Teil.

    Eingang [0:a], Ausgang [pre]. Reihenfolge: Aufräumen → Klangfarbe →
    Kompression (Mehrband) → Stereo (Mitte/Seite) → Sättigung.
    """
    steps: list[str] = ["aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if bounds:
        steps += [f"atrim=start={bounds[0]:.3f}:end={bounds[1] + 0.05:.3f}",
                  "asetpts=PTS-STARTPTS", "afade=t=in:d=0.01"]
    if s.highpass:
        steps.append("highpass=f=30:poles=2")
    if not s.dynamic_eq:  # sonst erledigt das dynamics.py vorher, nur bei Bedarf
        if s.demud:
            steps.append("equalizer=f=300:t=q:w=1.0:g=-2")
        if s.tame_highs:
            steps.append("deesser=i=0.35:m=0.5:f=0.5:s=o")
            steps.append("equalizer=f=9500:t=q:w=1.2:g=-2")
    if s.bass_boost:
        steps.append("bass=g=2.5:f=90:t=q:w=0.7")
    if s.presence:
        steps.append("equalizer=f=3000:t=q:w=1.0:g=1.5")
    if s.exciter:
        steps.append("aexciter=amount=1.5:drive=6:freq=6000:ceil=20000:blend=0")

    graph = "[0:a]" + ",".join(steps)
    c = max(0.0, min(1.0, s.compression))
    if c > 0 and s.multiband:
        # Drei Bänder (Linkwitz-Riley, summiert exakt flach), je eigener Kompressor
        bands = (
            (f"threshold={-18 - 8 * c:.1f}dB:ratio={1.5 + 2.0 * c:.2f}:attack=30:release=200"),
            (f"threshold={-16 - 8 * c:.1f}dB:ratio={1.3 + 1.5 * c:.2f}:attack=15:release=150"),
            (f"threshold={-20 - 8 * c:.1f}dB:ratio={1.3 + 1.5 * c:.2f}:attack=5:release=80"),
        )
        graph += ",acrossover=split=120 2500:order=4th[mb0][mb1][mb2];"
        graph += "".join(f"[mb{i}]acompressor={b}:knee=6[mc{i}];" for i, b in enumerate(bands))
        graph += "[mc0][mc1][mc2]amix=inputs=3:normalize=0"
    elif c > 0:
        graph += (f",acompressor=threshold={-14 - 10 * c:.1f}dB:ratio={1.5 + 2.5 * c:.2f}"
                  ":attack=25:release=250:knee=6")

    if abs(s.width - 1.0) > 0.01:
        graph += f",stereotools=mlev=1:slev={max(0.0, min(2.0, s.width)):.2f}"
    if s.mono_bass or s.air:
        # Mitte/Seite: L/R -> M/S, nur die Seite bearbeiten, zurück nach L/R
        ms = ["pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0-0.5*c1"]
        if s.mono_bass:
            ms += ["highpass=f=120:poles=2:c=FR", "highpass=f=120:poles=2:c=FR"]
        if s.air:
            ms.append("highshelf=f=8000:g=2:c=FR")
        ms.append("pan=stereo|c0=c0+c1|c1=c0-c1")
        graph += "," + ",".join(ms)
    sat = max(0.0, min(1.0, s.saturation))
    if sat > 0.01:
        drive, wet = 3 + 9 * sat, 0.5 * sat
        graph += (f",asplit=2[sd][sw];[sw]volume={drive:.1f}dB,asoftclip=type=tanh:oversample=2,"
                  f"volume={-drive:.1f}dB[sw2];[sd][sw2]amix=inputs=2:weights={1 - wet:.3f} {wet:.3f}"
                  ":normalize=0")
    return graph + "[pre]"


def _loudnorm(s: Settings, measured: dict | None) -> str:
    base = f"loudnorm=I={s.target_lufs}:TP={s.true_peak}:LRA={s.lra}"
    if measured is None:
        return base + ":print_format=json"
    return (
        base
        + f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        + f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        + f":offset={measured['target_offset']}:linear=true:print_format=summary"
    )


def _filters(*parts: str | None) -> list[str]:
    chain = ",".join(p for p in parts if p)
    return ["-af", chain] if chain else []


def output_paths(src: str, out_dir: str, formats: tuple[str, ...],
                 name: str | None = None) -> dict[str, Path]:
    stem = (name or Path(src).stem) + "_klangschmiede"
    return {fmt: Path(out_dir) / (stem + FORMAT_ARGS[fmt][0]) for fmt in formats}


def duration(path: str) -> float:
    """Länge in Sekunden (über ffprobe)."""
    exe = shutil.which("ffprobe")
    if not exe:
        raise EngineError("ffprobe wurde nicht gefunden (gehört zum Paket ffmpeg).")
    proc = _run([exe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=nw=1:nk=1", path])
    return _num(proc.stdout.decode().strip(), 0.0)


@dataclass
class Preview:
    original: Path   # Ausschnitt Original (ggf. lautheitsangeglichen)
    master: Path     # derselbe Ausschnitt gemastert
    before: Analysis
    after: Analysis
    folder: str

    def cleanup(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def render_preview(
    src: str,
    settings: Settings,
    start_fraction: float = 0.4,
    seconds: float = 30.0,
    level_match: bool = True,
    progress: Callable[[str, float], None] | None = None,
) -> Preview:
    """Erzeugt einen kurzen A/B-Ausschnitt: Original und Master.

    Mit level_match wird das Original auf dieselbe Lautheit gebracht wie der
    Master, damit man den Klang vergleicht und nicht nur „lauter = besser“ hört.
    """
    say = progress or (lambda msg, frac: None)
    ff = ffmpeg_bin()
    folder = tempfile.mkdtemp(prefix="klangschmiede-vorschau-")
    try:
        total = duration(src)
        seconds = min(seconds, total) if total > 0 else seconds
        start = max(0.0, min(total - seconds, total * start_fraction)) if total > 0 else 0.0
        say("Ausschnitt wird erstellt …", 0.05)
        clip = os.path.join(folder, "ausschnitt.wav")
        _run([ff, "-hide_banner", "-nostats", "-y", "-ss", f"{start:.2f}", "-t", f"{seconds:.2f}",
              "-i", src, "-ac", "2", "-ar", str(settings.sample_rate), "-c:a", "pcm_f32le", clip])

        def sub(msg, frac):
            say(msg, 0.1 + 0.75 * frac)

        outs = master_file(clip, folder, replace(settings, formats=("wav",), instrumental=False,
                                                 export_stems=False), sub)
        master = outs["wav"]
        after = analyze(str(master))
        before = analyze(clip)

        original = Path(clip)
        if level_match:
            # Gemeinsamer Pegel ohne Limiter: Original nur so weit anheben, wie
            # sein Peak es erlaubt, den Master bei Bedarf auf dasselbe Niveau absenken.
            say("Lautstärken werden angeglichen …", 0.9)
            headroom = settings.true_peak - before.true_peak
            common = min(after.lufs, before.lufs + headroom)
            original = Path(folder) / "A_original.wav"
            _run([ff, "-hide_banner", "-nostats", "-y", "-i", clip,
                  "-af", f"volume={common - before.lufs:.2f}dB", "-c:a", "pcm_f32le", str(original)])
            if after.lufs - common > 0.05:
                quiet = Path(folder) / "B_master.wav"
                _run([ff, "-hide_banner", "-nostats", "-y", "-i", str(master),
                      "-af", f"volume={common - after.lufs:.2f}dB", "-c:a", "pcm_f32le", str(quiet)])
                master = quiet
        say("Vorschau bereit", 1.0)
        return Preview(original, master, before, after, folder)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def master_file(
    src: str,
    out_dir: str,
    settings: Settings,
    progress: Callable[[str, float], None] | None = None,
    out_stem: str | None = None,
    meta_src: str | None = None,
) -> dict[str, Path]:
    """Mastert eine Datei und gibt die erzeugten Ausgabedateien zurück.

    out_stem: Dateiname ohne Endung (Standard: Name der Quelle); meta_src: Datei,
    aus der Titel/Interpret übernommen werden (Standard: src).
    """
    say = progress or (lambda msg, frac: None)
    ff = ffmpeg_bin()
    os.makedirs(out_dir, exist_ok=True)
    s = replace(settings)
    work_input = src
    tmpdir = tempfile.mkdtemp(prefix="klangschmiede-")
    try:
        if s.stems:
            from . import stems as stem_mod
            outer = say
            stem_files = stem_mod.separate(work_input, tmpdir, lambda m, f: outer(m, 0.02 + 0.43 * f),
                                           s.stem_quality)
            if s.export_stems:
                outer("Spuren werden gespeichert …", 0.45)
                stem_mod.export_stems(stem_files, Path(out_dir) / f"{out_stem or Path(src).stem}_spuren")
            outer("Spuren werden einzeln bearbeitet und neu gemischt …", 0.46)
            work_input = os.path.join(tmpdir, "remix.wav")
            instrumental_src = os.path.join(tmpdir, "instrumental.wav") if s.instrumental else None
            stem_mod.remix(stem_files, work_input, s.vocal_gain, s.punch, s.vocal_clean,
                           instrumental_src)
            for f in stem_files.values():
                f.unlink(missing_ok=True)
            say = lambda m, f: outer(m, 0.5 + 0.5 * f)  # noqa: E731  restliche Schritte
        if s.reference:
            say("Referenz wird analysiert …", 0.05)
            from . import match  # numpy/scipy nur hier nötig

            ref_an = analyze(s.reference)
            s.target_lufs = max(-20.0, min(-7.0, round(ref_an.lufs, 1)))
            say("Klang wird an die Referenz angeglichen …", 0.15)
            work_input = os.path.join(tmpdir, "matched.wav")
            match.match_to_reference(src, s.reference, work_input,
                                     strength=s.match_strength, sample_rate=s.sample_rate)

        total = max(1.0, duration(work_input))

        def step(msg: str, lo: float, hi: float) -> None:
            say(msg, lo)
            set_step_progress(lambda t: say(f"{msg} {min(100, int(100 * t / total))} %",
                                            lo + (hi - lo) * min(1.0, t / total)))

        if s.dynamic_eq and (s.tame_highs or s.demud):
            say("Dynamischer EQ …", 0.25)
            from . import dynamics, match
            x = match.decode(work_input, s.sample_rate)
            y, stats = dynamics.process(x, s.sample_rate, harsh=s.tame_highs, mud=s.demud)
            del x
            if stats and any(v > 0 for v in stats.values()):
                say("Dynamischer EQ: " + ", ".join(f"{k} Ø −{v:.1f} dB" for k, v in stats.items()), 0.28)
            work_input = os.path.join(tmpdir, "dyneq.wav")
            match.encode_wav(y, work_input, s.sample_rate)
            del y
        say("Stille wird gesucht …", 0.3)
        bounds = silence_bounds(work_input) if s.trim_silence else None
        step("Messung (Durchgang 1) …", 0.35, 0.6)
        chain = build_chain(s, bounds)
        proc = _run([ff, "-hide_banner", "-nostats", "-i", work_input,
                     "-filter_complex", chain + ";[pre]" + _loudnorm(s, None) + "[out]",
                     "-map", "[out]", "-f", "null", "-"])
        measured = _parse_loudnorm(proc.stderr.decode(errors="replace"))

        step("Mastering (Durchgang 2) …", 0.6, 0.85)
        master_wav = os.path.join(tmpdir, "master.wav")
        _run([ff, "-hide_banner", "-nostats", "-y", "-i", work_input,
              "-filter_complex", chain + ";[pre]" + _loudnorm(s, measured)
              + f",alimiter=limit={10 ** (s.true_peak / 20):.4f}:level=disabled:attack=5:release=50"
              + f",aresample={s.sample_rate}[out]",
              "-map", "[out]", "-c:a", "pcm_f32le", master_wav])

        set_step_progress(None)
        fade = None
        if s.fade_out > 0:
            length = duration(master_wav)
            d = min(s.fade_out, length / 2)
            fade = f"afade=t=out:st={length - d:.3f}:d={d:.3f}:curve=qsin"

        outputs = output_paths(src, out_dir, s.formats, out_stem)
        for i, (fmt, dest) in enumerate(outputs.items()):
            say(f"Export {fmt.upper()} …", 0.85 + 0.15 * i / max(1, len(outputs)))
            # Titel/Interpret usw. aus der Originaldatei übernehmen, Cover weglassen
            _run([ff, "-hide_banner", "-nostats", "-y", "-i", master_wav, "-i", meta_src or src,
                  "-map", "0:a", "-map_metadata", "1", *_filters(fade, FORMAT_FILTER.get(fmt)),
                  *FORMAT_ARGS[fmt][1], str(dest)])
        if s.stems and s.instrumental:
            say("Instrumental-Version wird gemastert …", 0.95)
            inst = master_file(instrumental_src, out_dir,
                               replace(s, stems=False, instrumental=False, export_stems=False),
                               None, (out_stem or Path(src).stem) + "_instrumental", meta_src or src)
            outputs.update({f"{k}_instrumental": v for k, v in inst.items()})
        say("Fertig", 1.0)
        return outputs
    finally:
        set_step_progress(None)
        shutil.rmtree(tmpdir, ignore_errors=True)


ALBUM_MAX_SPREAD = 3.0  # LU: so weit dürfen Songs im Album vom Ziel abweichen


def album_targets(files: list[str], settings: Settings,
                  progress: Callable[[str, float], None] | None = None) -> dict[str, float]:
    """Album-Modus: Lautheitsunterschiede zwischen den Songs bleiben erhalten.

    Jeder Song wird mit der Filterkette gemessen. Der Durchschnitt landet auf dem
    Ziel, jeder Song behält seinen Abstand dazu (begrenzt auf ±3 LU). Eine
    ruhige Ballade bleibt so leiser als der Party-Song.
    """
    say = progress or (lambda msg, frac: None)
    measured: dict[str, float] = {}
    for i, f in enumerate(files):
        say(f"Album-Messung {i + 1}/{len(files)}: {Path(f).name}", i / max(1, len(files)))
        bounds = silence_bounds(f) if settings.trim_silence else None
        proc = _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", f,
                     "-filter_complex", build_chain(settings, bounds)
                     + ";[pre]loudnorm=print_format=json[out]",
                     "-map", "[out]", "-f", "null", "-"])
        measured[f] = _num(_parse_loudnorm(proc.stderr.decode(errors="replace")).get("input_i"), -70.0)
    mean = sum(measured.values()) / len(measured)
    return {f: round(settings.target_lufs
                     + max(-ALBUM_MAX_SPREAD, min(ALBUM_MAX_SPREAD, v - mean)), 1)
            for f, v in measured.items()}
