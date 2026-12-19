"""Zeitlich lokalisierte, relative Klanghinweise – keine KI-Artefakt-Klassifikation."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal

from .engine import Analysis, Cancelled, EngineError, _cancelled, analyze, native_channels, native_sample_rate
from .match import decode

# Band, Unter-/Obergrenze, minimale absolute Energie im Fenster (dB relativ zum Gesamtsignal).
BANDS = {
    "bass": (60, 180, -15),
    "demud": (200, 500, -15),
    "presence": (2000, 4000, -23),
    "tame_highs": (5000, 10000, -22),
}
LABELS = {"bass": "Bassbetonung", "demud": "Tiefmittenbetonung",
          "presence": "Präsenzbetonung", "presence_low": "Präsenzrückgang",
          "tame_highs": "Höhenbetonung"}
MIN_DELTA = 6.0
MIN_WINDOWS = 2


@dataclass(frozen=True)
class Region:
    band: str
    start: float
    end: float
    excess_db: float


@dataclass
class Diagnosis:
    seconds: float
    regions: list[Region]
    active_windows: int
    crest_db: float | None
    level: Analysis | None = None

    def correction_regions(self) -> dict[str, tuple[tuple[float, float], ...]]:
        return {key: tuple((r.start, r.end) for r in self.regions if r.band == key)
                for key in ("demud", "tame_highs")
                if any(r.band == key for r in self.regions)}

    def text(self) -> str:
        lines = [f"Zeitliche Klangdiagnose · {self.seconds:.1f} s · {self.active_windows} aktive Messfenster",
                 "1-s-Fenster, mindestens zwei aufeinanderfolgende Fenster mit ≥6 dB zusätzlichem Bandanteil "
                 "gegenüber dem songinternen Median (Präsenz auch Rückgang)."]
        if self.level:
            lines.append(self.level.text())
        if self.crest_db is not None:
            lines.append(f"Peak/RMS (aktive Fenster): {self.crest_db:.1f} dB")
            if self.level and self.crest_db < 8 and self.level.lra < 4:
                lines.append("Geringe gemessene Dynamik: keine weitere automatische Kompression empfohlen.")
        if not self.regions:
            lines.append("Keine länger anhaltenden relativen Bandausreißer nach diesen Schwellen erkannt.")
        for r in sorted(self.regions, key=lambda r: (r.start, r.band)):
            action = "lokaler EQ-Hörkandidat" if r.band in ("demud", "tame_highs") else "nur Hörhinweis"
            lines.append(f"{r.start:.1f}–{r.end:.1f} s: {LABELS[r.band]} "
                         f"(bis {r.excess_db:+.1f} dB vs. Median; {action})")
        lines.append("Keine gesicherte Diagnose von KI-Flirren, Stimmen, Verzerrung oder Überkompression. "
                     "Instrumente und Arrangement können dieselben Messwerte erzeugen; konstante Auffälligkeiten "
                     "werden durch den relativen Zeitvergleich nicht erkannt.")
        return "\n".join(lines)


def inspect_samples(x: np.ndarray, rate: int, level: Analysis | None = None) -> Diagnosis:
    if x.ndim != 2 or not len(x) or rate < 1:
        raise EngineError("Keine gültigen Audiodaten für die Klangdiagnose.")
    total, peaks, powers, ends = [], [], [], []
    nfft = min(4096, rate)
    if nfft < 32:
        raise EngineError("Abtastrate für die Klangdiagnose zu niedrig.")
    f = np.fft.rfftfreq(nfft, 1 / rate)
    masks = {key: (f >= lo) & (f < hi) for key, (lo, hi, _) in BANDS.items()
             if hi <= rate / 2 * 0.95}
    for start in range(0, len(x), rate):
        if _cancelled():
            raise Cancelled("Klangdiagnose abgebrochen.")
        block = x[start:start+rate].astype(np.float64)
        if not np.all(np.isfinite(block)):
            raise EngineError("Ungültige Audio-Samples in Klangdiagnose.")
        if len(block) < rate / 2:  # sehr kurzes Restfenster nicht klassifizieren
            break
        total.append(float(np.mean(block**2)))
        peaks.append(float(np.max(np.abs(block))))
        ends.append((start+len(block))/rate)
        _, psd = signal.welch(block, fs=rate, nperseg=min(nfft,len(block)), nfft=nfft, axis=0)
        power = psd.mean(axis=1)
        powers.append([float(power[m].sum() / max(power.sum(), 1e-30)) for m in masks.values()])
    seconds = len(x)/rate
    if not total:
        return Diagnosis(seconds, [], 0, None, level)
    energies = np.asarray(total)
    active = energies >= max(10**(-65/10), float(energies.max()) * 10**(-35/10))
    n = int(active.sum())
    if not n:
        return Diagnosis(seconds, [], 0, None, level)
    crest = float(20*np.log10(max(np.asarray(peaks)[active])/np.sqrt(energies[active].mean())))
    rel = 10*np.log10(np.maximum(np.asarray(powers), 1e-20))
    regions = []
    # Mindestens drei Referenzfenster und zwei auffällige Fenster.
    if n >= 5:
        for i, key in enumerate(masks):
            median = np.median(rel[active, i])
            excess = rel[:, i] - median
            flagged = active & (excess >= MIN_DELTA) & (rel[:, i] >= BANDS[key][2])
            flags = [(key, flagged, excess)]
            if key == "presence" and median >= BANDS[key][2]:
                flags.append(("presence_low", active & (excess <= -MIN_DELTA), excess))
            for label, marked, delta in flags:
                start = None
                for j, hit in enumerate(np.r_[marked, False]):
                    if hit and start is None:
                        start = j
                    elif not hit and start is not None:
                        if j-start >= MIN_WINDOWS:
                            extreme = min(delta[start:j]) if label == "presence_low" else max(delta[start:j])
                            regions.append(Region(label, float(start), ends[j-1], float(extreme)))
                        start = None
    return Diagnosis(seconds, regions, n, crest, level)


def inspect(path: str) -> Diagnosis:
    rate = min(48000, native_sample_rate(path))
    channels = native_channels(path)
    if rate <= 0 or channels <= 0:
        raise EngineError("Audioformat konnte nicht bestimmt werden.")
    # Bei Mehrkanalquellen alle Kanäle gemeinsam energetisch auswerten.
    x = decode(path, rate, channels=channels)
    result = inspect_samples(x, rate)
    del x
    result.level = analyze(path)
    return result
