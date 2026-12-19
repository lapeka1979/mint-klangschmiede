"""Messbarer Klangvergleich – keine automatische Benotung musikalischer Qualität."""
from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass, asdict, field
from pathlib import Path

import numpy as np
from scipy import signal

from .engine import (Analysis, Cancelled, EngineError, _cancelled, _run,
                     analyze, duration, ffmpeg_bin, native_channels, native_sample_rate)

RATE = 48000
FRAME = RATE // 20  # 50 ms
FOCUS_BANDS = (("demud", 200, 500), ("tame_highs", 5000, 10000))
BANDS = (
    ("Subbass", 20, 60), ("Bass", 60, 250), ("Mitten", 250, 2000),
    ("Präsenz", 2000, 6000), ("Höhen", 6000, 12000), ("Brillanz", 12000, 20000),
)


@dataclass
class Signature:
    seconds: float
    sample_rate: int
    channels: int
    bands_db: dict[str, float | None]
    crest_db: float | None
    rms_span_db: float | None
    side_percent: float | None
    correlation: float | None
    focus_db: dict[str, float | None] = field(default_factory=dict)


@dataclass
class Change:
    area: str
    message: str


@dataclass
class QualityReport:
    original: Signature
    master: Signature
    original_level: Analysis
    master_level: Analysis
    warnings: list[Change]
    advice: str
    suggested_intensity: int | None = None

    def summary(self) -> str:
        if self.original.crest_db is None or self.master.crest_db is None:
            return "Kein belastbarer Klangvergleich in diesem Ausschnitt."
        count = len(self.warnings)
        return ("Keine deutlichen Abweichungen nach den Prüfschwellen."
                if not count else f"{count} deutliche Änderung(en) / Hinweise – bitte anhören.")

    def text(self) -> str:
        def fmt(v, unit):
            return "n. m." if v is None else f"{v:.1f} {unit}".rstrip()

        def pair(a, b, unit, delta_unit=None):
            delta = "" if a is None or b is None else f" ({b-a:+.1f} {delta_unit or unit})"
            return f"{fmt(a, unit)} → {fmt(b, unit)}{delta}"

        a, b = self.original, self.master
        lines = [
            f"Messbereich: {min(a.seconds, b.seconds):.1f} s (vor A/B-Pegelangleichung)",
            f"Lautheit: {pair(self.original_level.lufs, self.master_level.lufs, 'LUFS', 'LU')}",
            f"True Peak: {pair(self.original_level.true_peak, self.master_level.true_peak, 'dBTP')}",
            f"Peak/RMS (Crest): {pair(a.crest_db, b.crest_db, 'dB')}",
            f"RMS-Dynamik (P95–P10): {pair(a.rms_span_db, b.rms_span_db, 'dB')}",
            f"Stereo-Seitenenergie: {pair(a.side_percent, b.side_percent, '%', 'pp')}",
            f"Stereokorrelation: {a.correlation:.2f} → {b.correlation:.2f}" if a.correlation is not None and b.correlation is not None else "Stereokorrelation: n. m.",
            f"Quelle/Export: {a.sample_rate} → {b.sample_rate} Hz · {a.channels} → {b.channels} Kanäle",
            "Frequenzanteile relativ zur Gesamtenergie (kein absoluter Pegel):",
        ]
        lines.extend(f"  {name} ({lo}–{hi} Hz): {pair(a.bands_db[name], b.bands_db[name], 'dB')}"
                     for name, lo, hi in BANDS)
        if self.warnings:
            lines.append("Hinweise:")
            lines.extend(f"  • {w.area}: {w.message}" for w in self.warnings)
        lines.append(self.advice)
        lines.append("Messwerte zeigen Veränderungen, nicht musikalische Qualität. n. m. = nicht messbar.")
        return "\n".join(lines)

    def json_data(self) -> dict:
        return asdict(self)


def _check_cancel():
    if _cancelled():
        raise Cancelled("Qualitätsanalyse abgebrochen.")


def signature(path: str, start: float = 0, seconds: float | None = None) -> Signature:
    """Stereo-Downmix für gemeinsame Messung, energiebezogen statt Mono-Summe."""
    channels = native_channels(path)
    native_rate = native_sample_rate(path)
    # Native mono bleibt mono; für Vergleich mit Stereo benutzen wir identische
    # L/R-Kanäle. FFmpeg-Downmix bei >2 Kanälen wird ausdrücklich gekennzeichnet.
    measured_channels = 1 if channels == 1 else 2
    seek = ["-ss", f"{start:.6f}"] if start > 0 else []
    limit = ["-t", f"{seconds:.6f}"] if seconds is not None else []
    raw = _run([ffmpeg_bin(), "-hide_banner", "-nostats", *seek, "-i", path, *limit,
                "-map", "0:a:0", "-ar", str(RATE), "-ac", str(measured_channels),
                "-f", "f32le", "-"]).stdout
    x = np.frombuffer(raw, dtype=np.float32).reshape(-1, measured_channels)
    return signature_samples(x, native_rate, channels)


def window_signatures(path: str, spans: set[tuple[float, float]]) -> dict[tuple[float, float], Signature]:
    """Ein Decoderlauf pro Export, dann identische Messung je Zeitfenster."""
    if not spans:
        return {}
    channels = native_channels(path)
    native_rate = native_sample_rate(path)
    measured_channels = 1 if channels == 1 else 2
    raw = _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0",
                "-ar", str(RATE), "-ac", str(measured_channels), "-f", "f32le", "-"]).stdout
    x = np.frombuffer(raw, dtype=np.float32).reshape(-1, measured_channels)
    result = {}
    for start,end in sorted(spans):
        _check_cancel()
        a,b = round(start*RATE), round(end*RATE)
        # Nicht über das dekodierte Ende hinaus messen; unvollständiges
        # Zeitfenster wird als fehlende Messung behandelt.
        if 0 <= a < b <= len(x) and b-a >= RATE//2:
            try:
                result[(start,end)] = signature_samples(x[a:b], native_rate, channels)
            except Cancelled:
                raise
            except (EngineError, ValueError, MemoryError):
                continue
    return result


def signature_samples(x: np.ndarray, native_rate: int, channels: int) -> Signature:
    """Gemeinsame spektrale Messlogik für ganze Dateien und lokale Fenster."""
    if not len(x):
        raise EngineError("Keine Audiodaten für Qualitätsanalyse.")
    _check_cancel()
    # Blockweise FFT und Momente: keine große FFT-Matrix für den ganzen Song.
    nfft = 4096
    freqs = np.fft.rfftfreq(nfft, 1 / RATE)
    psd = np.zeros(len(freqs))
    frames = []
    peak = 0.0
    side_energy = total_energy = cross = l_energy = r_energy = 0.0
    for start in range(0, len(x), RATE * 10):
        _check_cancel()
        block = x[start:start + RATE * 10].astype(np.float64)
        if not np.all(np.isfinite(block)):
            raise EngineError("Ungültige Audio-Samples in Qualitätsanalyse.")
        peak = max(peak, float(np.max(np.abs(block))))
        energy = np.mean(block * block, axis=1)
        n = len(energy) // FRAME
        if n:
            frames.extend(np.mean(energy[:n * FRAME].reshape(n, FRAME), axis=1))
        if n * FRAME < len(energy):
            frames.append(float(np.mean(energy[n * FRAME:])))
        l = block[:, 0]
        r = block[:, -1]
        l_energy += float(np.sum(l*l))
        r_energy += float(np.sum(r*r))
        cross += float(np.sum(l*r))
        side_energy += float(np.sum((l-r)**2)) / 4
        total_energy += float(np.dot(l, l) + np.dot(r, r)) / 2
        window = min(nfft, len(block))
        if window >= 16:
            _, powers = signal.welch(block, fs=RATE, nperseg=window,
                                     noverlap=window // 2, nfft=nfft, axis=0)
            psd += np.mean(powers, axis=1) * len(block)
    seconds = len(x) / RATE
    measured = Signature(seconds, native_rate, channels, dict.fromkeys(name for name, _, _ in BANDS),
                         None, None, None, None, dict.fromkeys(name for name, _, _ in FOCUS_BANDS))
    if peak < 1e-7 or total_energy <= 1e-12:
        return measured
    frame_energy = np.array(frames)
    if frame_energy.size:
        active = frame_energy[frame_energy >= max(1e-14, float(frame_energy.max()) * 10 ** (-45 / 10))]
        if active.size and active.mean() > 0:
            measured.crest_db = float(20 * np.log10(peak / np.sqrt(active.mean())))
        if active.size >= 10:
            log = 10 * np.log10(active)
            measured.rms_span_db = float(np.percentile(log, 95) - np.percentile(log, 10))
    measured.side_percent = float(np.clip(100 * side_energy / total_energy, 0, 100))
    if l_energy > 1e-12 and r_energy > 1e-12:
        measured.correlation = float(np.clip(cross / math.sqrt(l_energy * r_energy), -1, 1))
    total = psd[(freqs >= 20) & (freqs < 20000)].sum()
    if total > 0:
        for name, lo, hi in BANDS:
            power = psd[(freqs >= lo) & (freqs < hi)].sum()
            if power > total * 1e-6:
                measured.bands_db[name] = float(10 * np.log10(power / total))
        for name, lo, hi in FOCUS_BANDS:
            power = psd[(freqs >= lo) & (freqs < hi)].sum()
            if power > total * 1e-6:
                measured.focus_db[name] = float(10 * np.log10(power / total))
    return measured


def compare_signatures(a: Signature, b: Signature, original_level: Analysis, master_level: Analysis,
                       intensity: float | None = None, true_peak_target: float = -1.0,
                       other_processing: bool = False) -> QualityReport:
    """Konservative Heuristiken. Deutliche Änderung ist nicht automatisch ein Fehler."""
    warnings = []
    def add(area, message):
        warnings.append(Change(area, message))
    if a.crest_db is None or b.crest_db is None:
        add("Messbarkeit", "Stille oder zu wenig Signal; Klangänderung nicht zuverlässig bewertbar.")
        return QualityReport(a, b, original_level, master_level, warnings,
                             "Einen anderen, hörbaren Ausschnitt wählen.")
    if abs(a.seconds - b.seconds) > 0.05:
        add("Zeitbereich", "Ausschnitte sind unterschiedlich lang; Ergebnisse mit Vorsicht interpretieren.")
    if a.crest_db - b.crest_db >= 2.0:
        add("Transienten", f"Peak/RMS um {a.crest_db-b.crest_db:.1f} dB gesunken.")
    if a.rms_span_db is not None and b.rms_span_db is not None and a.rms_span_db - b.rms_span_db >= 2.0:
        add("Dynamik", f"RMS-Dynamik um {a.rms_span_db-b.rms_span_db:.1f} dB gesunken.")
    for name, _, _ in BANDS:
        x, y = a.bands_db[name], b.bands_db[name]
        if x is not None and y is not None:
            if abs(y-x) >= 2.5 and max(x, y) >= -35:
                add(name, f"Relativer Energieanteil um {y-x:+.1f} dB verändert.")
        elif max(v if v is not None else -120 for v in (x, y)) >= -35:
            add(name, "Energieanteil im Original oder Master unter der Messschwelle.")
    if a.side_percent is not None and b.side_percent is not None and abs(b.side_percent-a.side_percent) >= 8:
        add("Stereo", f"Seitenenergie um {b.side_percent-a.side_percent:+.1f} Prozentpunkte verändert.")
    if a.correlation is not None and b.correlation is not None and b.correlation < -0.1 and b.correlation < a.correlation-0.15:
        add("Stereo", "Korrelation negativer; Mono-Kompatibilität prüfen.")
    if a.channels != b.channels:
        add("Kanäle", f"Kanalzahl verändert ({a.channels} → {b.channels}).")
    if a.channels > 2 or b.channels > 2:
        add("Kanäle", "Stereo-Auswertung erfolgt per Downmix; Mehrkanalbild nicht vollständig bewertet.")
    if a.sample_rate != b.sample_rate:
        add("Abtastrate", f"Abtastrate verändert ({a.sample_rate} → {b.sample_rate} Hz).")
    if master_level.true_peak > true_peak_target + 0.2:
        add("Spitzenpegel", f"True Peak liegt über {true_peak_target:.1f} dBTP.")
    tonal = any(w.area in {"Transienten", "Dynamik", "Stereo", *(n for n, _, _ in BANDS)}
                for w in warnings)
    suggested = None
    if tonal:
        if intensity is not None and intensity > 0:
            suggested = max(0, round(intensity * 100 / 2 / 5) * 5)
            advice = f"Zum Hörvergleich {suggested} % Intensität statt {intensity*100:.0f} % testen (keine Qualitätsgarantie)."
            if other_processing:
                advice += " Stem-Trennung, Fades, Pegelmodus und Codec getrennt prüfen."
        elif intensity == 0:
            advice = "Klangänderung trotz Bypass: Zielformat, Abtastrate und Codec prüfen."
        else:
            advice = "Eine weniger intensive Variante und das Original gleich laut vergleichen."
    elif warnings:
        advice = "Hinweise prüfen; die Messung allein rechtfertigt keine weiteren Effekte."
    else:
        advice = "Keine deutliche Abweichung nach diesen Schwellen. Erst anhören; weitere Filter sind nicht erforderlich."
    return QualityReport(a, b, original_level, master_level, warnings, advice, suggested)


def compare_files(original: str, master: str, original_start: float = 0, master_start: float = 0,
                  seconds: float | None = None) -> QualityReport:
    """Dateipaar vergleichen. Versatz muss bekannt sein; keine automatische Song-Erkennung."""
    if min(original_start, master_start) < 0 or not all(math.isfinite(v) for v in (original_start, master_start)):
        raise EngineError("Startpositionen müssen nichtnegativ und endlich sein.")
    available = min(duration(original)-original_start, duration(master)-master_start)
    if seconds is not None:
        if not math.isfinite(seconds) or seconds <= 0:
            raise EngineError("Vergleichsdauer muss positiv und endlich sein.")
        available = min(available, seconds)
    if available <= 0:
        raise EngineError("Kein gemeinsamer Vergleichszeitraum.")
    with tempfile.TemporaryDirectory(prefix="klangschmiede-qualitaet-") as folder:
        cuts = []
        for i, (src, start) in enumerate(((original, original_start), (master, master_start))):
            dest = str(Path(folder) / f"clip-{i}.wav")
            _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-y", "-ss", str(start), "-i", src,
                  "-t", str(available), "-map", "0:a:0", "-c:a", "pcm_f32le", dest])
            cuts.append(dest)
        return compare_signatures(signature(cuts[0]), signature(cuts[1]),
                                  analyze(cuts[0]), analyze(cuts[1]))
