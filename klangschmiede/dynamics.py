"""Dynamischer EQ: senkt Frequenzbereiche nur dann ab, wenn sie gerade zu laut sind.

Für jedes Band wird verfolgt, wie laut es im Verhältnis zum ganzen Signal ist.
Der Median dieses Verhältnisses über den Song ist „normal für diesen Song“.
Nur wenn das Band deutlich darüber liegt (z. B. scharfer Refrain, zischendes
„S“, dröhnende Bassnote), wird es dort kurz abgesenkt. Ruhige Stellen bleiben
unangetastet – anders als bei einem festen EQ.

Technik: y = x − k(t)·band(x), mit nullphasigem Bandpass (sosfiltfilt), so dass
die Absenkung eine saubere Glocke ohne Phasenverschiebung ist.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from scipy import signal

FRAME = 512  # ~11,6 ms bei 44,1 kHz


@dataclass
class Band:
    name: str
    low: float
    high: float
    margin_db: float = 2.0   # so viel über „normal“, bevor eingegriffen wird
    ratio: float = 3.0
    max_cut_db: float = 6.0
    attack_ms: float = 5.0
    release_ms: float = 120.0


HARSH = Band("Schärfe", 4500, 10000)
MUD = Band("Matsch", 180, 500, margin_db=2.5, ratio=2.5, max_cut_db=5.0, attack_ms=15, release_ms=200)
SIBILANCE = Band("Zischlaute", 5500, 9000, margin_db=4.0, ratio=4.0, max_cut_db=8.0,
                 attack_ms=1.5, release_ms=60)


def _env_db(x: np.ndarray) -> np.ndarray:
    """RMS-Hüllkurve je Frame in dB."""
    n = len(x) // FRAME
    if n == 0:
        return np.array([-120.0])
    frames = x[: n * FRAME].reshape(n, -1)
    return 10 * np.log10(np.mean(frames ** 2, axis=1) + 1e-12)


def _smooth(gain_db: np.ndarray, sr: int, attack_ms: float, release_ms: float) -> np.ndarray:
    """Attack/Release auf die Absenkung (größer = mehr Absenkung)."""
    fps = sr / FRAME
    a = np.exp(-1.0 / max(1e-3, attack_ms / 1000 * fps))
    r = np.exp(-1.0 / max(1e-3, release_ms / 1000 * fps))
    out = np.empty_like(gain_db)
    state = 0.0
    for i, g in enumerate(gain_db):
        coef = a if g > state else r
        state = coef * state + (1 - coef) * g
        out[i] = state
    return out


def band_reduction(x: np.ndarray, sr: int, band: Band, amount: float = 1.0) -> np.ndarray:
    """Absenkung in dB je Frame (>= 0)."""
    upper = min(band.high, sr / 2 * 0.95)
    if upper <= band.low:
        return np.zeros(max(1, len(x) // FRAME))
    sos = signal.butter(2, [band.low, upper], "bandpass", fs=sr, output="sos")
    # Leistung beider Kanäle gemeinsam auswerten, nicht vorher zu Mono
    # summieren: gegenphasige Frequenzen dürfen nicht verschwinden.
    total_db = _env_db(x)
    rel = _env_db(signal.sosfilt(sos, x, axis=0)) - total_db
    active = total_db > -60  # Stille nicht bewerten
    normal = np.median(rel[active]) if active.any() else 0.0
    excess = rel - normal - band.margin_db
    red = np.clip(excess * (1 - 1 / band.ratio), 0, band.max_cut_db) * amount
    red[~active] = 0
    return _smooth(red, sr, band.attack_ms, band.release_ms)


def apply_band(x: np.ndarray, sr: int, band: Band, amount: float = 1.0,
               regions: tuple[tuple[float, float], ...] | None = None,
               windows: tuple[tuple[float, float, float], ...] | None = None) -> tuple[np.ndarray, float]:
    """Wendet ein dynamisches Band an. Gibt (Signal, mittlere Absenkung in dB) zurück."""
    if windows is not None:
        previous = 0.
        for start,end,strength in windows:
            if (not all(math.isfinite(v) for v in (start,end,strength))
                    or start < previous or end <= start or not 0 <= strength <= 1):
                raise ValueError("Ungültiges oder überlappendes EQ-Zeitfenster")
            previous = end
        # Lineare Stärke auf der dB-Hüllkurve; pro Fenster dieselbe Filterbasis.
        if not windows:
            return x, 0.0
    red_db = band_reduction(x, sr, band, 1.0 if windows is not None else amount)
    if not red_db.any():
        return x, 0.0
    k_frames = 1 - 10 ** (-red_db / 20)  # Anteil des Bandes, der abgezogen wird
    t_frames = (np.arange(len(k_frames)) + 0.5) * FRAME
    if windows is not None:
        k = np.zeros(len(x), dtype=np.float32)
        for start,end,strength in windows:
            a = max(0, min(len(k), round(start*sr)))
            b = max(a, min(len(k), round(end*sr)))
            if b <= a:
                continue
            # Interpolation genau wie bei einheitlicher Stärke; keine Filter-
            # Vorgeschichte neu initialisieren, nur den Anteil im Fenster setzen.
            frames = 1 - 10 ** (-red_db*strength / 20)
            k[a:b] = np.interp(np.arange(a,b), t_frames, frames)
            ramp = min(round(sr*0.05), (b-a)//2)
            if ramp:
                k[a:a+ramp] *= np.linspace(0,1,ramp,dtype=np.float32)
                k[b-ramp:b] *= np.linspace(1,0,ramp,dtype=np.float32)
        if not k.any():
            return x, 0.0
    else:
        k = np.interp(np.arange(len(x)), t_frames, k_frames).astype(np.float32)
    if regions is not None and windows is None:
        # Nur innerhalb bestätigter Zeitfenster; 50 ms weiche Flanken innerhalb
        # der Grenzen, keine Absenkung außerhalb (auch kein Release-Überhang).
        gated = np.zeros_like(k)
        for start, end in regions:
            a = max(0, min(len(k), round(start*sr)))
            b = max(a, min(len(k), round(end*sr)))
            if b <= a:
                continue
            ramp = min(round(sr*0.05), (b-a)//2)
            gated[a:b] = k[a:b]
            if ramp:
                gated[a:a+ramp] *= np.linspace(0, 1, ramp, dtype=np.float32)
                gated[b-ramp:b] *= np.linspace(1, 0, ramp, dtype=np.float32)
        k = gated
        if not k.any():
            return x, 0.0
    sos = signal.butter(2, [band.low, min(band.high, sr / 2 * 0.95)], "bandpass", fs=sr, output="sos")
    banded = signal.sosfiltfilt(sos, x, axis=0).astype(np.float32)
    y = x - banded * k[:, None]
    if regions is None and windows is None:
        avg = float(red_db.mean())
    else:
        # Absenkung nach Zeitmaske; nur kleine Blöcke für die Statistik.
        avg = sum(float(np.sum(-20*np.log10(np.maximum(1-k[i:i+sr], 1e-8)), dtype=np.float64))
                  for i in range(0, len(k), sr)) / len(k)
    return y, avg


def process(x: np.ndarray, sr: int, harsh: bool, mud: bool, sibilance: bool = True,
            amount: float = 1.0,
            regions: dict[str, tuple[tuple[float, float], ...]] | None = None,
            amounts: dict[str, float] | None = None,
            windows: dict[str, tuple[tuple[float, float, float], ...]] | None = None) -> tuple[np.ndarray, dict]:
    stats = {}
    for flag, band, key in ((mud, MUD, "demud"), (harsh, HARSH, "tame_highs"),
                            (sibilance and harsh, SIBILANCE, "tame_highs")):
        if flag:
            strength = amount if amounts is None else amounts.get(key, 0.)
            x, avg = apply_band(x, sr, band, strength, None if regions is None else regions.get(key, ()),
                                None if windows is None else windows.get(key, ()))
            stats[band.name] = avg
    return x, stats
