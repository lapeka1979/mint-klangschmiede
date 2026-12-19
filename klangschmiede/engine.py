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
    intensity: float = 1.0         # Stärke der Klangkorrekturen (0 = Bypass)
    bypass: bool = False           # keine Filter, Pegeländerung oder Stem-Trennung
    intelligent: bool = False      # konservative, songbezogene Analyse
    preserve_dynamics: bool = False  # ausschließlich konstanter Pegel statt Limiter
    preserve_level: bool = False   # nicht auf einen festen LUFS-Wert zwingen
    dynamic_regions: dict[str, tuple[tuple[float, float], ...]] | None = None  # Zeitmasken für adaptiven EQ
    dynamic_amounts: dict[str, float] | None = None  # unabhängige EQ-Bandstärken
    dynamic_windows: dict[str, tuple[tuple[float, float, float], ...]] | None = None  # Stärke je Zeitfenster


INTELLIGENT_PRESET = "Intelligent"
ORIGINAL_PRESET = "Originalgetreu"
GENTLE = Settings(highpass=False, tame_highs=False, demud=False, mono_bass=False,
                  air=False, saturation=0, compression=0, trim_silence=False,
                  multiband=False, preserve_dynamics=True, intensity=0.2)

PRESETS: dict[str, Settings] = {
    INTELLIGENT_PRESET: replace(GENTLE, intelligent=True, preserve_level=True),
    ORIGINAL_PRESET: replace(GENTLE, bypass=True, intensity=0),
    "Studio Master": replace(GENTLE, intelligent=True, intensity=0.4, compression=0.2),
    "Vocal Clear": replace(GENTLE, presence=True, tame_highs=True, intensity=0.35),
    "Warm & Natural": replace(GENTLE, saturation=0.25, intensity=0.4),
    "Dynamic & Punch": replace(GENTLE, preserve_level=True),
    "Disco Polo": replace(GENTLE, presence=True, bass_boost=True, intensity=0.35),
    "Schlager & Pop": replace(GENTLE, presence=True, intensity=0.3),
    "Dance & Techno": replace(GENTLE, bass_boost=True, target_lufs=-11, intensity=0.4),
    "Ballade": replace(GENTLE, target_lufs=-16, intensity=0.15),
    "Streaming (−14 LUFS)": Settings(),
    "Laut (−10 LUFS)": Settings(target_lufs=-10.0, true_peak=-1.0, lra=7.0, compression=0.8),
    "Dynamisch (−16 LUFS)": Settings(target_lufs=-16.0, lra=14.0, compression=0.25),
    "Referenzsong angleichen": replace(GENTLE, match_strength=0.35, intensity=0.5),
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
                p.stdout.close()
                p.stderr.close()
                if _cancelled():
                    raise Cancelled("Abgebrochen.") from None
                raise EngineError(f"ffmpeg hat nach {STEP_TIMEOUT // 60} Minuten nicht "
                                  "geantwortet und wurde abgebrochen.") from None
    for t in threads:
        t.join()
    p.stdout.close()
    p.stderr.close()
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
    strength = max(0.0, min(1.0, s.intensity))
    if s.bypass or strength == 0:
        return "[0:a]anull[pre]"
    if not bounds and not any((s.highpass, s.demud and not s.dynamic_eq,
                               s.tame_highs and not s.dynamic_eq, s.bass_boost, s.presence,
                               s.exciter, s.compression, abs(s.width - 1) > 0.01,
                               s.mono_bass, s.air, s.saturation)):
        return "[0:a]anull[pre]"
    needs_stereo = not s.preserve_dynamics or s.mono_bass or s.air or abs(s.width - 1) > 0.01
    steps: list[str] = ["aformat=sample_fmts=fltp" + (":channel_layouts=stereo" if needs_stereo else "")]
    if bounds:
        steps += [f"atrim=start={bounds[0]:.3f}:end={bounds[1] + 0.05:.3f}",
                  "asetpts=PTS-STARTPTS", "afade=t=in:d=0.01"]
    if s.highpass:
        steps.append(f"highpass=f=30:poles=2:m={strength:.3f}")
    if not s.dynamic_eq:  # sonst erledigt das dynamics.py vorher, nur bei Bedarf
        if s.demud:
            steps.append(f"equalizer=f=300:t=q:w=1.0:g={-2 * strength:g}")
        if s.tame_highs:
            steps.append(f"deesser=i={0.35 * strength:g}:m=0.5:f=0.5:s=o")
            steps.append(f"equalizer=f=9500:t=q:w=1.2:g={-2 * strength:g}")
    if s.bass_boost:
        steps.append(f"bass=g={2.5 * strength:g}:f=90:t=q:w=0.7")
    if s.presence:
        steps.append(f"equalizer=f=3000:t=q:w=1.0:g={1.5 * strength:g}")
    if s.exciter:
        steps.append(f"aexciter=amount={1.5 * strength:g}:drive=6:freq=6000:ceil=20000:blend=0")

    graph = "[0:a]" + ",".join(steps)
    c = max(0.0, min(1.0, s.compression)) * strength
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

    width = 1 + (s.width - 1) * strength
    if abs(width - 1.0) > 0.01:
        graph += f",stereotools=mlev=1:slev={max(0.0, min(2.0, width)):.2f}"
    if s.mono_bass or s.air:
        # Mitte/Seite: L/R -> M/S, nur die Seite bearbeiten, zurück nach L/R
        ms = ["pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0-0.5*c1"]
        if s.mono_bass:
            ms += [f"highpass=f=120:poles=2:c=FR:m={strength:.3f}"] * 2
        if s.air:
            ms.append(f"highshelf=f=8000:g={2 * strength:g}:c=FR")
        ms.append("pan=stereo|c0=c0+c1|c1=c0-c1")
        graph += "," + ",".join(ms)
    sat = max(0.0, min(1.0, s.saturation)) * strength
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
    """Erzeugt einen zeit- und lautheitsgleichen Ausschnitt aus dem tatsächlichen Export."""
    from .comparison import ORIGINAL, render_comparison
    comparison = render_comparison(src, {"B Master": settings}, start_fraction, seconds,
                                   level_match, progress)
    return Preview(comparison.original, comparison.master, comparison.analyses[ORIGINAL],
                   comparison.analyses["B Master"], comparison.folder)


def master_file(
    src: str,
    out_dir: str,
    settings: Settings,
    progress: Callable[[str, float], None] | None = None,
    out_stem: str | None = None,
    meta_src: str | None = None,
    timing: dict | None = None,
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
        if s.bypass or s.intensity <= 0:
            say("Originalgetreu: keine Klang- oder Pegelbearbeitung", 0.1)
            outputs = export_audio(src, src, out_dir, s, say, out_stem, meta_src, bypass=True)
            say("Fertig", 1.0)
            return outputs
        if s.intelligent:
            from .advisor import recommend
            adv = recommend(src, conservative=True)
            say("Intelligente Analyse: " + " ".join(adv.notes), 0.01)
            # Manuell aktivierte Korrekturen bleiben möglich. Die Automatik
            # ergänzt ausschließlich vorsichtige EQ-Korrekturen.
            for key in ("highpass", "demud", "tame_highs"):
                setattr(s, key, getattr(s, key) or adv.changes.get(key, False))
        if s.preserve_dynamics:
            s.sample_rate = native_sample_rate(src) or s.sample_rate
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
            matched = os.path.join(tmpdir, "matched.wav")
            match.match_to_reference(work_input, s.reference, matched,
                                     strength=s.match_strength * s.intensity, sample_rate=s.sample_rate)
            work_input = matched

        total = max(1.0, duration(work_input))

        def step(msg: str, lo: float, hi: float) -> None:
            say(msg, lo)
            set_step_progress(lambda t: say(f"{msg} {min(100, int(100 * t / total))} %",
                                            lo + (hi - lo) * min(1.0, t / total)))

        if s.dynamic_eq and (s.tame_highs or s.demud):
            say("Dynamischer EQ …", 0.25)
            from . import dynamics, match
            channels = native_channels(work_input) if s.preserve_dynamics else 2
            x = match.decode(work_input, s.sample_rate, channels=channels or 2)
            y, stats = dynamics.process(x, s.sample_rate, harsh=s.tame_highs, mud=s.demud,
                                        amount=s.intensity, regions=s.dynamic_regions, amounts=s.dynamic_amounts,
                                        sibilance=s.dynamic_regions is None and s.dynamic_windows is None, windows=s.dynamic_windows)
            del x
            if stats and any(v > 0 for v in stats.values()):
                say("Dynamischer EQ: " + ", ".join(f"{k} Ø −{v:.1f} dB" for k, v in stats.items()), 0.28)
            work_input = os.path.join(tmpdir, "dyneq.wav")
            match.encode_wav(y, work_input, s.sample_rate)
            del y
        say("Stille wird gesucht …", 0.3)
        bounds = silence_bounds(work_input) if s.trim_silence else None
        if timing is not None:
            timing["source_start"] = bounds[0] if bounds else 0.0
        step("Messung (Durchgang 1) …", 0.35, 0.6)
        chain = build_chain(s, bounds)
        master_wav = os.path.join(tmpdir, "master.wav")
        if s.preserve_dynamics:
            # Pegel nach Resampling messen; nur konstante Verstärkung, niemals
            # dynamisches loudnorm oder Limiter erzwingen.
            processed = os.path.join(tmpdir, "processed.wav")
            _run([ff, "-hide_banner", "-nostats", "-y", "-i", work_input,
                  "-filter_complex", chain, "-map", "[pre]", "-ar", str(s.sample_rate),
                  "-c:a", "pcm_f32le", processed])
            set_step_progress(None)
            measured = analyze(processed)
            gain = 0.0 if s.preserve_level else s.target_lufs - measured.lufs
            if measured.lufs <= -70:
                gain = 0.0
            gain = min(gain, s.true_peak - measured.true_peak - 0.1)
            say(f"Dynamikgeschützt: konstanter Pegel {gain:+.2f} dB (kein Limiter)", 0.65)
            _run([ff, "-hide_banner", "-nostats", "-y", "-i", processed,
                  "-af", f"volume={gain:.4f}dB", "-c:a", "pcm_f32le", master_wav])
        else:
            proc = _run([ff, "-hide_banner", "-nostats", "-i", work_input,
                         "-filter_complex", chain + ";[pre]" + _loudnorm(s, None) + "[out]",
                         "-map", "[out]", "-f", "null", "-"])
            measured = _parse_loudnorm(proc.stderr.decode(errors="replace"))
            step("Mastering (Durchgang 2) …", 0.6, 0.85)
            _run([ff, "-hide_banner", "-nostats", "-y", "-i", work_input,
                  "-filter_complex", chain + ";[pre]" + _loudnorm(s, measured)
                  + f",alimiter=limit={10 ** (s.true_peak / 20):.4f}:level=disabled:attack=5:release=50:latency=1"
                  + f",aresample={s.sample_rate}[out]",
                  "-map", "[out]", "-c:a", "pcm_f32le", master_wav])
        set_step_progress(None)
        outputs = export_audio(src, master_wav, out_dir, s, say, out_stem, meta_src)
        if s.stems and s.instrumental:
            say("Instrumental-Version wird gemastert …", 0.98)
            inst = master_file(instrumental_src, out_dir,
                               replace(s, stems=False, instrumental=False, export_stems=False),
                               None, (out_stem or Path(src).stem) + "_instrumental", meta_src or src)
            outputs.update({f"{k}_instrumental": v for k, v in inst.items()})
        say("Fertig", 1.0)
        return outputs
    finally:
        set_step_progress(None)
        shutil.rmtree(tmpdir, ignore_errors=True)


def native_sample_rate(path: str) -> int:
    return _stream_integer(path, "sample_rate")


def native_channels(path: str) -> int:
    return _stream_integer(path, "channels")


def _stream_integer(path: str, field: str) -> int:
    exe = shutil.which("ffprobe")
    if not exe:
        return 0
    proc = _run([exe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                 f"stream={field}", "-of", "default=nw=1:nk=1", path])
    return int(_num(proc.stdout.decode().strip(), 0))


def export_audio(src, master, out_dir, s, say, out_stem=None, meta_src=None, bypass=False):
    ff = ffmpeg_bin()
    fade = None
    if not bypass and s.fade_out > 0:
        length = duration(str(master))
        d = min(s.fade_out, length / 2)
        fade = f"afade=t=out:st={length - d:.3f}:d={d:.3f}:curve=qsin"
    outputs = output_paths(src, out_dir, s.formats, out_stem)
    before = analyze(src) if not bypass else None
    for i, (fmt, dest) in enumerate(outputs.items()):
        say(f"Export {fmt.upper()} …", 0.85 + 0.13 * i / max(1, len(outputs)))
        if dest.resolve() == Path(src).resolve():
            raise EngineError("Ausgabe würde das Original überschreiben.")
        # MP3/FLAC im Originalmodus nicht nochmals kodieren.
        copy = bypass and fmt in ("mp3", "flac") and Path(src).suffix.lower() == "." + fmt
        args = ["-c:a", "copy"] if copy else FORMAT_ARGS[fmt][1]
        filters = [] if copy else _filters(fade, FORMAT_FILTER.get(fmt))
        fd, tmp = tempfile.mkstemp(prefix=".klangschmiede-", suffix=dest.suffix, dir=dest.parent)
        os.close(fd)
        partial = Path(tmp)
        try:
            _run([ff, "-hide_banner", "-nostats", "-y", "-i", str(master), "-i", meta_src or src,
                  "-map", "0:a:0", "-map_metadata", "1", *filters, *args, str(partial)])
            if not bypass:
                measured = analyze(str(partial))
                if s.preserve_dynamics:
                    # Lossy codecs can create new intersample peaks. Re-encode
                    # from the float master with constant attenuation, never
                    # recompress the already encoded file or insert a limiter.
                    attenuation = 0.0
                    for _ in range(3):
                        overshoot = measured.true_peak - s.true_peak
                        if overshoot <= 0.05:
                            break
                        attenuation -= overshoot + 0.15
                        say(f"{fmt.upper()}: Codec-Spitzenpegel, korrigiere {attenuation:+.2f} dB",
                            0.85 + 0.13 * i / max(1, len(outputs)))
                        safe_filters = _filters(fade, f"volume={attenuation:.4f}dB",
                                                FORMAT_FILTER.get(fmt))
                        _run([ff, "-hide_banner", "-nostats", "-y", "-i", str(master),
                              "-i", meta_src or src, "-map", "0:a:0", "-map_metadata", "1",
                              *safe_filters, *args, str(partial)])
                        measured = analyze(str(partial))
                say(f"{fmt.upper()}: {measured.text()}", 0.85 + 0.13 * (i + 1) / max(1, len(outputs)))
                if before.lra - measured.lra > 2:
                    say(f"Hinweis: Lautheitsumfang um {before.lra - measured.lra:.1f} LU reduziert.",
                        0.85 + 0.13 * (i + 1) / max(1, len(outputs)))
                if measured.true_peak > s.true_peak + 0.2:
                    say(f"Hinweis: {fmt.upper()} überschreitet True-Peak-Ziel nach Export.", 0.85 + 0.13 * (i + 1) / max(1, len(outputs)))
            os.replace(partial, dest)
        finally:
            partial.unlink(missing_ok=True)
    return outputs


def resolve_song_settings(path: str, settings: Settings, auto: bool = False,
                          targets: dict[str, float] | None = None,
                          note: Callable[[str], None] | None = None) -> Settings:
    """Identische effektive Einstellungen für Preview und Stapel-Export."""
    chosen = settings
    if auto and not (settings.intelligent or settings.bypass or settings.intensity <= 0):
        from .advisor import recommend
        advice = recommend(path, conservative=True)
        chosen = replace(settings, **advice.changes)
        if note:
            note(" ".join(advice.notes))
    if targets and path in targets and not (chosen.bypass or chosen.intensity <= 0):
        chosen = replace(chosen, target_lufs=targets[path], preserve_level=False)
    return chosen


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
