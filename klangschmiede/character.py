"""Conservative acoustic character, not a trained genre classifier."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

import numpy as np

from .engine import Cancelled, _cancelled

if TYPE_CHECKING:
    from .diagnostics import Diagnosis


@dataclass(frozen=True)
class Pulse:
    per_minute: float
    matching_windows: int
    usable_windows: int


def _window_period(energy, hz):
    """Estimate recurrent rises in the energy envelope, not musical downbeats."""
    # Require activity and real envelope modulation; numerical ripple on a
    # sustained tone is not evidence of rhythm.
    if np.count_nonzero(energy >= max(1e-7,float(np.max(energy))*1e-3)) < .35*len(energy):
        return None
    db = 10*np.log10(np.maximum(energy,1e-10))
    if np.percentile(db,90)-np.percentile(db,10) < 3:
        return None
    smooth = np.convolve(db,np.ones(3)/3,mode="valid")
    onset = np.maximum(0.,np.diff(smooth))
    if np.percentile(onset,95) < .15:
        return None
    # Uncentred energy-normalized correlation of positive rises. A baseline
    # from a diffuse envelope does not by itself qualify as a sharp peak.
    onset = onset - np.mean(onset)
    min_lag = math.ceil(hz*60/180)
    max_lag = math.floor(hz*60/70)
    if len(onset) < max_lag*6 or np.linalg.norm(onset) < 1e-8:
        return None
    def corr(lag):
        a,b = onset[:-lag],onset[lag:]
        scale = np.linalg.norm(a)*np.linalg.norm(b)
        return float(np.dot(a,b)/scale) if scale > 1e-12 else 0.
    corrs = np.array([corr(lag) for lag in range(min_lag-1,max_lag+2)])
    peaks=[i for i in range(1,len(corrs)-1)
           if corrs[i]>=.45 and corrs[i]>=corrs[i-1] and corrs[i]>=corrs[i+1]]
    if not peaks:
        return None
    best=max(corrs[i] for i in peaks)
    # Prefer the shorter near-equivalent period, rather than a multiple.
    i=min(i for i in peaks if corrs[i]>=best-.07)
    lag=min_lag+i-1
    # An equally strong unrelated periodicity means the result is ambiguous.
    if any(abs(j-i)>3 and abs((min_lag+j-1)/lag-2)>.07 and
           abs(lag/(min_lag+j-1)-2)>.07 and corrs[j]>=best-.07 for j in peaks):
        return None
    return 60*hz/lag


def estimate_pulse(rows):
    """Check up to five approximately 12-s, non-overlapping sections.

    No estimate if fewer than two sections agree; subdivision/double time
    remains ambiguous even with good agreement.
    """
    if len(rows)<2400:
        return None
    arr=np.asarray(rows,dtype=float)
    starts,ends,energy=arr.T
    step=float(np.median(ends-starts))
    if not .008<=step<=.012:
        return None
    hz=1/step
    length=round(12*hz)
    blocks=len(rows)//length
    if blocks<2:
        return None
    indices=np.unique(np.linspace(0,blocks-1,min(5,blocks),dtype=int))
    estimates=[]
    for i in indices:
        if _cancelled():
            raise Cancelled("Rhythmusanalyse abgebrochen.")
        a=int(i)*length
        b=a+length
        if np.max(np.abs(starts[a+1:b]-ends[a:b-1]))>.002:
            continue
        pulse=_window_period(energy[a:b],hz)
        if pulse is not None:
            estimates.append(pulse)
    if len(estimates)<2:
        return None
    centre=float(np.median(estimates))
    matching=[v for v in estimates if abs(v-centre)<=max(2.,centre*.03)]
    # At least 2/3 of sampled sections. Silence and disagreement count against
    # the result rather than being silently omitted.
    if len(matching)<2 or len(matching)*3<len(indices)*2:
        return None
    return Pulse(float(np.median(matching)),len(matching),len(indices))


@dataclass(frozen=True)
class Character:
    profile: str
    pulse: Pulse | None

    def maximum(self, requested: int) -> int:
        # Only reduce an existing ceiling; never create a new correction.
        return min(requested,10) if self.profile=="dynamic" else requested

    def text(self) -> str:
        if self.profile=="dynamic":
            style="Große gemessene Dynamik – besonders zurückhaltend prüfen."
        elif self.profile=="rhythmic":
            style="Regelmäßiger rhythmischer Puls – vorhandenen Rhythmus und Klang erhalten."
        else:
            style="Kein eindeutiges Muster – neutrale, sanfte Prüfung."
        if self.pulse:
            style+=f" Wiederkehrender Puls ca. {self.pulse.per_minute:.0f}/min ({self.pulse.matching_windows} von {self.pulse.usable_windows} geprüften Abschnitten); halbes oder doppeltes musikalisches Tempo möglich."
        return style+" Keine gesicherte Genre-Erkennung."


def classify(diag: Diagnosis) -> Character:
    level=diag.level
    dynamic=(diag.active_windows>=10 and level is not None and
             math.isfinite(level.lufs) and level.lufs>-70 and
             math.isfinite(level.lra) and level.lra>=8 and
             diag.crest_db is not None and math.isfinite(diag.crest_db) and diag.crest_db>=12)
    return Character("dynamic" if dynamic else "rhythmic" if diag.pulse else "neutral",diag.pulse)


# Version the measured categories, so changing classification thresholds in
# future releases cannot silently reinterpret previously recorded judgments.
PREFERENCE_CHARACTER_LABELS = {
    "unclassified": "Frühere / nicht zugeordnete Bewertungen",
    "dynamic-v1": "Große Dynamik",
    "rhythmic-v1": "Regelmäßiger rhythmischer Puls",
    "neutral-v1": "Kein eindeutiges Muster",
}


def preference_character(diag: Diagnosis | None) -> str | None:
    """Group only sufficiently measurable music; no genre or exact BPM labels."""
    if diag is None or diag.active_windows < 10 or diag.level is None:
        return None
    if (diag.crest_db is None or not math.isfinite(diag.crest_db)
            or not math.isfinite(diag.level.lufs) or diag.level.lufs <= -70
            or not math.isfinite(diag.level.lra)):
        return None
    profile = classify(diag).profile
    # Without a pulse, a short clip is not evidence for the neutral group;
    # the pulse estimator requires at least two 12-second sections.
    if not math.isfinite(diag.seconds) or (profile=="neutral" and diag.seconds<24):
        return None
    return profile + "-v1"
