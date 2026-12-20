"""Conservative voice-range protection; never a voice quality classifier."""
from __future__ import annotations

import math
import numpy as np
from scipy import signal

from .engine import Cancelled, _cancelled

# Relative band-energy loss compared with the format reference, not volume.
# Thresholds are deliberately conservative heuristics, not perceptual limits.
RANGES = {"Mitten": 1.0, "Präsenz": 1.0, "Höhen": 1.5}
STEM_LIMIT_DB = .6
TARGETS = {"demud": (200, 500), "tame_highs": (5000, 10000)}


def mix_warnings(before, after):
    """No separation needed: protect voice-relevant bands of the whole mix."""
    if before is None or after is None:
        return ("Stimmbereich nicht zuverlässig messbar.",)
    warnings = []
    for key, limit in RANGES.items():
        a, b = before.bands_db.get(key), after.bands_db.get(key)
        if a is None or not math.isfinite(a) or a < -30:
            continue
        if b is None or not math.isfinite(b) or a-b >= limit-1e-8:
            warnings.append(f"Stimmbereich-Schutz: {key} verliert zu viel relativen Energieanteil.")
    return tuple(warnings)


def dominant_windows(source, vocals, backing, rate, regions):
    """Mark windows with substantial target-band energy in the estimated vocal stem.

    A valid reconstruction is necessary, but cannot prove accurate separation.
    Use calibrated absolute mean-square energy, independent channels and a
    local residual check; never infer that an unmarked window is voice-free.
    """
    protected = set()
    for key, spans in regions.items():
        if key not in TARGETS:
            continue
        lo, hi = TARGETS[key]
        for a,b in spans:
            if _cancelled():
                raise Cancelled("Stimmenschutz abgebrochen.")
            start,end = round(a*rate),round(b*rate)
            if not (0 <= start < end <= min(len(x) for x in (source,vocals,backing))) or end-start < rate//2:
                continue
            # Compute blockwise so a very long window cannot allocate large FFT arrays.
            energies = np.zeros(2)
            total = error = 0.
            for i in range(start,end,rate):
                if _cancelled():
                    raise Cancelled("Stimmenschutz abgebrochen.")
                s = slice(i,min(i+rate,end))
                orig, v, bg = (x[s].astype(np.float64) for x in (source,vocals,backing))
                total += float(np.sum(orig**2))
                error += float(np.sum((orig-v-bg)**2))
                n = min(4096,len(v))
                if n < 32:
                    continue
                for j, x in enumerate((v,bg)):
                    f,p = signal.welch(x,fs=rate,nperseg=n,axis=0)
                    energies[j] += float(p[(f>=lo)&(f<hi)].sum(axis=0).mean() * rate/n * len(x))
            if (total > 0 and error <= total*10**(-15/10)
                    and energies[0] >= (end-start)*10**(-60/10)
                    and energies[0] >= 2*energies[1]):
                protected.add((key,a,b))
    return frozenset(protected)


def unsafe_candidate(candidate, protected):
    """Only veto measured EQ cuts, not constant gain or the original."""
    for window in candidate.window_strengths.keys() & protected:
        check = candidate.window_checks.get(window)
        if check is None or check.delta is None or not math.isfinite(check.delta) or check.delta <= -STEM_LIMIT_DB+1e-8:
            return True
    return False
