"""Referenz-Abgleich: gleicht das Frequenzbild eines Songs an einen Referenzsong an.

Prinzip wie bei Matchering: mittlere Spektren beider Songs vergleichen,
Differenz glätten und begrenzen, daraus ein linearphasiges FIR-Filter bauen.
Lautheit und Limiter übernimmt danach engine.py.
"""

from __future__ import annotations

import subprocess

import numpy as np
from scipy import signal

from .engine import EngineError, ffmpeg_bin

MAX_BOOST_DB = 6.0
NUMTAPS = 4097


def decode(path: str, sample_rate: int) -> np.ndarray:
    """Dekodiert beliebiges Audio zu float32-Stereo (Form: [samples, 2])."""
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostats", "-i", path, "-vn",
         "-ac", "2", "-ar", str(sample_rate), "-f", "f32le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise EngineError(f"Datei konnte nicht gelesen werden: {path}")
    return np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, 2)


def encode_wav(data: np.ndarray, path: str, sample_rate: int) -> None:
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostats", "-y", "-f", "f32le",
         "-ar", str(sample_rate), "-ac", "2", "-i", "-", "-c:a", "pcm_f32le", path],
        input=np.ascontiguousarray(data, dtype=np.float32).tobytes(),
        capture_output=True,
    )
    if proc.returncode != 0:
        raise EngineError("Zwischendatei konnte nicht geschrieben werden.")


def average_spectrum(x: np.ndarray, sample_rate: int) -> tuple[np.ndarray, np.ndarray]:
    mono = x.mean(axis=1)
    freqs, psd = signal.welch(mono, fs=sample_rate, nperseg=8192, noverlap=4096)
    return freqs, 10 * np.log10(psd + 1e-20)


def smooth_octave(freqs: np.ndarray, db: np.ndarray, fraction: float = 3.0) -> np.ndarray:
    """Glättung über 1/fraction Oktave."""
    out = np.empty_like(db)
    factor = 2 ** (1 / (2 * fraction))
    for i, f in enumerate(freqs):
        if f <= 0:
            out[i] = db[i]
            continue
        mask = (freqs >= f / factor) & (freqs <= f * factor)
        out[i] = db[mask].mean()
    return out


def eq_curve(target: np.ndarray, reference: np.ndarray, sample_rate: int,
             strength: float) -> tuple[np.ndarray, np.ndarray]:
    freqs, t_db = average_spectrum(target, sample_rate)
    _, r_db = average_spectrum(reference, sample_rate)
    diff = smooth_octave(freqs, r_db - t_db)
    # Gesamtpegel herausnehmen (das macht später loudnorm), nur Klangfarbe angleichen
    band = (freqs > 100) & (freqs < 8000)
    diff -= diff[band].mean()
    # Ränder des Spektrums nicht verbiegen
    diff[freqs < 25] = 0.0
    diff[freqs > 18000] = np.minimum(diff[freqs > 18000], 0.0)
    diff = np.clip(diff * max(0.0, min(1.0, strength)), -MAX_BOOST_DB, MAX_BOOST_DB)
    return freqs, diff


def match_to_reference(src: str, ref: str, out_wav: str, strength: float = 0.7,
                       sample_rate: int = 44100) -> np.ndarray:
    target = decode(src, sample_rate)
    reference = decode(ref, sample_rate)
    freqs, diff_db = eq_curve(target, reference, sample_rate, strength)
    gains = 10 ** (diff_db / 20)
    nyq = sample_rate / 2
    norm_f = np.concatenate(([0.0], freqs[1:-1] / nyq, [1.0]))
    norm_g = np.concatenate(([gains[0]], gains[1:-1], [gains[-1]]))
    fir = signal.firwin2(NUMTAPS, norm_f, norm_g)
    out = np.stack([signal.oaconvolve(target[:, c], fir, mode="same") for c in range(2)], axis=1)
    peak = np.max(np.abs(out))
    if peak > 0.99:  # Übersteuerung im Zwischenschritt vermeiden
        out *= 0.99 / peak
    encode_wav(out, out_wav, sample_rate)
    return diff_db


def spectrum_curve(path: str, sample_rate: int = 44100,
                   points: int = 160) -> tuple[np.ndarray, np.ndarray]:
    """Frequenzgang zum Anzeigen: 20 Hz–20 kHz, logarithmisch, 1/6 Oktave geglättet (dB)."""
    x = decode(path, sample_rate)
    freqs, db = average_spectrum(x, sample_rate)
    grid = np.geomspace(20, 20000, points)
    out = np.empty(points)
    factor = 2 ** (1 / 12)
    for i, f in enumerate(grid):
        mask = (freqs >= f / factor) & (freqs <= f * factor)
        out[i] = db[mask].mean() if mask.any() else np.interp(f, freqs, db)
    return grid, out
