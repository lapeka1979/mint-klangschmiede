"""Automatische Empfehlung: analysiert einen Song und schlägt Einstellungen vor.

Grundlage: Ein typisches fertiges Master fällt im Spektrum ungefähr gleichmäßig
zu den Höhen hin ab. Wir legen eine Gerade (dB über Oktaven, 100 Hz–8 kHz) durch
das geglättete Spektrum und schauen, welche Bereiche deutlich darüber oder
darunter liegen. Dazu kommen Stereo-Messungen im Bass und die Dynamik.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import signal

from .engine import analyze
from .match import decode

SR = 44100


@dataclass
class Advice:
    changes: dict = field(default_factory=dict)   # Settings-Feld -> Wert
    notes: list[str] = field(default_factory=list)
    bands: dict = field(default_factory=dict)     # Messwerte für Tests/Anzeige


def _band_db(f, resid, lo, hi) -> float:
    m = (f >= lo) & (f <= hi)
    return float(resid[m].mean())


def _ratio_db(a: np.ndarray, b: np.ndarray) -> float:
    return float(10 * np.log10((np.mean(a ** 2) + 1e-20) / (np.mean(b ** 2) + 1e-20)))


def recommend(path: str, conservative: bool = False) -> Advice:
    x = decode(path, SR)
    adv = Advice()

    # --- Frequenzbalance ---------------------------------------------------
    mono = x.mean(axis=1)
    nperseg = min(8192, len(x))
    if nperseg < 512:
        return adv
    if conservative:
        # Energie beider Kanäle statt Mono-Summe: keine Auslöschung
        # gegenphasiger Klanganteile bei der Frequenzanalyse.
        f, power = signal.welch(x, fs=SR, nperseg=nperseg, noverlap=nperseg // 2, axis=0)
        psd = power.mean(axis=1)
    else:
        f, psd = signal.welch(mono, fs=SR, nperseg=nperseg, noverlap=nperseg // 2)
    db = 10 * np.log10(psd + 1e-20)
    grid = np.geomspace(20, 16000, 120)
    curve = np.empty(len(grid))
    for i, g in enumerate(grid):
        m = (f >= g / 2 ** (1 / 12)) & (f <= g * 2 ** (1 / 12))
        curve[i] = db[m].mean() if m.any() else np.interp(g, f, db)
    fit = (grid >= 100) & (grid <= 8000)
    slope, icept = np.polyfit(np.log2(grid[fit]), curve[fit], 1)
    resid = curve - (slope * np.log2(grid) + icept)

    sub = _band_db(grid, resid, 20, 35)
    mud = _band_db(grid, resid, 200, 500)
    harsh = _band_db(grid, resid, 5000, 10000)
    bass = _band_db(grid, resid, 50, 120)
    adv.bands = {"sub": sub, "mud": mud, "harsh": harsh, "bass": bass, "slope": float(slope)}

    adv.changes["highpass"] = True  # schadet praktisch nie
    if sub > 3:
        adv.notes.append("Viel Rumpeln unter 35 Hz – Hochpass bleibt an.")

    adv.changes["demud"] = bool(mud > 1.5)
    adv.notes.append("Mitten um 300 Hz wirken matschig – werden abgesenkt." if mud > 1.5
                     else "Mitten sind sauber – keine Absenkung nötig.")

    adv.changes["tame_highs"] = bool(harsh > 1.5 or slope > -2.0)
    if harsh > 1.5:
        adv.notes.append(f"Höhen 5–10 kHz sind deutlich zu scharf (+{harsh:.1f} dB) – werden gezähmt.")
    elif slope > -2.0:
        adv.notes.append("Klang insgesamt sehr hell – Höhen werden leicht gezähmt.")
    else:
        adv.notes.append("Höhen sind unauffällig.")
    # Abgeschnittene Höhen (typisch für MP3/M4A aus Suno): kaum Energie über 16,5 kHz
    hi = (f >= 16500) & (f <= 19500)
    ref = (f >= 10000) & (f <= 14000)
    cutoff = float(db[hi].mean() - db[ref].mean())
    adv.bands["cutoff"] = cutoff
    adv.changes["exciter"] = bool(cutoff < -25)
    if cutoff < -25:
        adv.notes.append("Höhen über 16 kHz fehlen (typisch für komprimierte Suno-Dateien) – "
                         "„Glanz“ ergänzt Obertöne.")

    adv.changes["bass_boost"] = bool(bass < -4)
    if bass < -4:
        adv.notes.append("Bass ist eher dünn – wird um 90 Hz leicht angehoben.")

    # --- Stereo ------------------------------------------------------------
    sos = signal.butter(4, 120, "lowpass", fs=SR, output="sos")
    low = signal.sosfilt(sos, x, axis=0)
    mid_l, side_l = (low[:, 0] + low[:, 1]) / 2, (low[:, 0] - low[:, 1]) / 2
    bass_side = _ratio_db(side_l, mid_l)
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    width = _ratio_db(side, mid)
    adv.bands.update(bass_side=bass_side, width=width)

    adv.changes["mono_bass"] = bool(bass_side > -20)
    if bass_side > -20:
        adv.notes.append("Bass ist stereo verteilt – wird für mehr Druck in Mono gelegt.")
    if width < -18:
        adv.changes["width"] = 1.15
        adv.notes.append("Song klingt sehr schmal (fast mono) – Stereobreite +15 %.")
    elif width > -5:
        adv.changes["width"] = 0.9
        adv.notes.append("Stereobild sehr breit – leicht verschmälert für bessere Mono-Wiedergabe.")
    else:
        adv.changes["width"] = 1.0

    # --- Dynamik -----------------------------------------------------------
    an = analyze(path)
    adv.bands.update(lufs=an.lufs, lra=an.lra)
    if an.lra > 10:
        adv.changes["compression"] = 0.65
        adv.notes.append(f"Große Lautstärkeschwankungen (LRA {an.lra:.0f} LU) – kräftigere Kompression.")
    elif an.lra < 5 or an.lufs > -11:
        adv.changes["compression"] = 0.2
        adv.notes.append("Song ist schon stark verdichtet – nur leichte Kompression.")
    else:
        adv.changes["compression"] = 0.45
    if conservative:
        # Eine Abweichung vom groben Spektralmodell ist kein erwiesener
        # Klangfehler. Nur starke Ausreißer rechtfertigen vorsichtige Hinweise.
        changes = dict(highpass=False, demud=bool(mud > 5),
                       tame_highs=bool(harsh > 5), mono_bass=False,
                       bass_boost=False, exciter=False, compression=0.0, width=1.0)
        adv.changes = changes
        adv.notes = []
        if changes["demud"]:
            adv.notes.append(f"Deutlich erhöhte Tiefmitten ({mud:+.1f} dB): sanfter dynamischer EQ.")
        if changes["tame_highs"]:
            adv.notes.append(f"Deutlich erhöhte Höhen ({harsh:+.1f} dB): sanfter dynamischer EQ.")
        if not adv.notes:
            adv.notes.append("Keine eindeutige EQ-Korrektur empfohlen; Originalklang erhalten.")
        adv.notes.append("Keine automatische Kompression, Stereoveränderung oder künstlichen Obertöne.")
    return adv
