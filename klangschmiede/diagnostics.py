"""Zeitlich lokalisierte, relative Klanghinweise – keine KI-Artefakt-Klassifikation."""
from __future__ import annotations

from dataclasses import dataclass, field
from collections import OrderedDict
from copy import deepcopy
import hashlib
import os
from pathlib import Path
from threading import Lock

import numpy as np
from scipy import signal

from .engine import Analysis, Cancelled, EngineError, _cancelled, analyze, native_channels, native_sample_rate
from .match import decode
from .character import Pulse, estimate_pulse, classify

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
SHORT_SECONDS = 0.05
SHORT_DELTA = 8.0
SHORT_MIN_HIGH = -20.0
SHORT_LABELS = {
    "broad_high": "Kurzer breitbandiger Höhenimpuls (möglicher Zischlaut/Becken)",
    "tonal_high": "Schmalbandige Höhenbetonung (möglicher Ton/Resonanz)",
}


@dataclass(frozen=True)
class ListeningHint:
    kind: str
    start: float
    end: float
    excess_db: float
    shape: float  # broadband: median spectral flatness; tonal: median peak share

    @property
    def label(self) -> str:
        return SHORT_LABELS[self.kind]


def _short_features(block: np.ndarray, rate: int, start: int):
    """50-ms independent-channel spectra; no vocal/source attribution."""
    size = round(rate * SHORT_SECONDS)
    if rate / 2 * .95 < 10000 or size < 32 or len(block) < size:
        return []
    n = len(block) // size
    frames = block[:n*size].reshape(n,size,-1)
    rms = np.mean(frames**2,axis=(1,2))
    fft_size = 1 << (size-1).bit_length()
    fft = np.fft.rfft(frames*np.hanning(size)[None,:,None],n=fft_size,axis=1)
    power = np.mean(np.abs(fft)**2,axis=2)
    f = np.fft.rfftfreq(fft_size,1/rate)
    highs = power[:,(f>=5000)&(f<10000)]
    band = highs.sum(axis=1)
    relative = 10*np.log10(np.maximum(band/np.maximum(power.sum(axis=1),1e-30),1e-20))
    floor = np.maximum(highs.max(axis=1,keepdims=True)*1e-12,1e-30)
    flatness = np.exp(np.mean(np.log(np.maximum(highs,floor)),axis=1))/np.maximum(highs.mean(axis=1),1e-30)
    # Three neighbouring bins capture a narrow Hann-windowed line without
    # confusing a wide noise band with a single tonal peak.
    peak = np.max(highs[:,:-2]+highs[:,1:-1]+highs[:,2:],axis=1)/np.maximum(band,1e-30)
    times = (start+np.arange(n)*size)/rate
    return list(zip(times,times+size/rate,rms,relative,flatness,peak))


def _short_hints(rows):
    if not rows:
        return []
    arr = np.asarray(rows)
    starts,ends,energy,relative,flatness,peak = arr.T
    active = energy >= max(10**(-65/10),float(energy.max())*10**(-35/10))
    if active.sum() < 60:  # three seconds of active reference material
        return []
    excess = relative - np.median(relative[active])
    loud_high = active & (excess >= SHORT_DELTA) & (relative >= SHORT_MIN_HIGH)
    groups = []
    for kind, marked, shape, minimum, maximum in (
        ("broad_high",loud_high & (flatness >= .10) & (peak <= .20),flatness,.10,.65),
        ("tonal_high",loud_high & (peak >= .55) & (flatness <= .12),peak,.15,float('inf')),
    ):
        runs = []
        first = None
        for i,hit in enumerate(np.r_[marked,False]):
            contiguous = i==0 or i==len(marked) or starts[i]-ends[i-1] < .001
            if first is not None and (not hit or not contiguous):
                seconds = ends[i-1]-starts[first]
                if minimum-1e-6 <= seconds <= maximum+1e-6:
                    runs.append(ListeningHint(kind,float(starts[first]),float(ends[i-1]),
                                              float(np.max(excess[first:i])),float(np.median(shape[first:i]))))
                first = None
            if hit and first is None:
                first = i
        # A single broadband burst could simply be a drum hit. Temporal
        # recurrence is required, and even recurrence is only a hearing hint.
        if kind == "tonal_high" or (len(runs)>=2 and runs[-1].start-runs[0].end >= .20):
            groups.extend(runs)
    return sorted(groups,key=lambda h:(h.start,h.kind))


@dataclass(frozen=True)
class Region:
    band: str
    start: float
    end: float
    excess_db: float


@dataclass(frozen=True)
class TechnicalHint:
    kind: str
    start: float
    end: float


def _quiet_gaps(rows):
    """30–250 ms of near-silence surrounded by active audio, not intentionality."""
    if len(rows) < 23:
        return []
    arr = np.asarray(rows)
    starts, ends, energy = arr.T
    quiet = energy <= 1e-8  # -80 dBFS RMS
    hints = []
    first = None
    for i, hit in enumerate(np.r_[quiet, False]):
        contiguous = i == 0 or i == len(quiet) or abs(starts[i]-ends[i-1]) < .001
        if first is not None and (not hit or not contiguous):
            duration = ends[i-1]-starts[first]
            if (.03-1e-6 <= duration <= .25+1e-6 and first >= 10 and i+10 <= len(quiet)
                    and np.all(energy[first-10:first] >= 10**(-45/10))
                    and np.all(energy[i:i+10] >= 10**(-45/10))
                    and np.all(np.abs(starts[first-9:i+10]-ends[first-10:i+9]) < .001)):
                hints.append(TechnicalHint("quiet_gap",float(starts[first]),float(ends[i-1])))
            first = None
        if hit and first is None:
            first = i
    return hints


def _flat_peak(block, rate, start):
    """At least three adjacent nearly identical, near-full-scale samples on one channel."""
    if len(block) < 3:
        return None
    near = np.abs(block) >= .999
    step = (np.abs(np.diff(block,axis=0)) <= 1e-5) & near[:-1] & near[1:]
    indices = np.flatnonzero(np.any(step[:-1] & step[1:],axis=1))
    if len(indices):
        # One representative time per second rather than thousands of runs.
        i = int(indices[0])
        return TechnicalHint("flat_peak",(start+i)/rate,(start+i+3)/rate)
    return None


@dataclass
class Diagnosis:
    seconds: float
    regions: list[Region]
    active_windows: int
    crest_db: float | None
    level: Analysis | None = None
    hints: list[ListeningHint] = field(default_factory=list)
    rms_spread_db: float | None = None
    dark_share: float | None = None
    short_supported: bool = False
    technical: list[TechnicalHint] = field(default_factory=list)
    peak_samples_supported: bool = False
    pulse: Pulse | None = None

    def correction_regions(self) -> dict[str, tuple[tuple[float, float], ...]]:
        return {key: tuple((r.start, r.end) for r in self.regions if r.band == key)
                for key in ("demud", "tame_highs")
                if any(r.band == key for r in self.regions)}

    def highlight_hints(self, limit_per_kind: int = 10) -> list[ListeningHint]:
        """Strong examples spaced across the track; not a severity ranking."""
        chosen = []
        for kind in SHORT_LABELS:
            selected = []
            ordered = sorted((h for h in self.hints if h.kind==kind),key=lambda h:(-h.excess_db,h.start))
            for hint in ordered:
                if len(selected) >= limit_per_kind:
                    break
                if all(abs(hint.start-other.start)>=5 for other in selected):
                    selected.append(hint)
            chosen.extend(selected)
        return sorted(chosen,key=lambda h:(h.start,h.kind))

    def text(self, all_hints: bool = False) -> str:
        lines = [f"Zeitliche Klangdiagnose · {self.seconds:.1f} s · {self.active_windows} aktive Messfenster",
                 "1-s-Fenster, mindestens zwei aufeinanderfolgende Fenster mit ≥6 dB zusätzlichem Bandanteil "
                 "gegenüber dem songinternen Median (Präsenz auch Rückgang)."]
        if self.level:
            lines.append(self.level.text())
        if self.crest_db is not None:
            lines.append(f"Peak/RMS (aktive Fenster): {self.crest_db:.1f} dB")
            if self.level and self.crest_db < 8 and self.level.lra < 4:
                lines.append("Geringe gemessene Dynamik: keine weitere automatische Kompression empfohlen.")
        if self.rms_spread_db is not None:
            lines.append(f"Aktiver 1-s-Pegelbereich (P90−P10): {self.rms_spread_db:.1f} dB")
            if self.rms_spread_db < 4 and self.crest_db is not None and self.crest_db < 8:
                lines.append("Gleichförmiger Pegel und geringe Spitzenreserve; kann Arrangement oder starke Verdichtung sein. Nicht zusätzlich komprimieren.")
        if self.dark_share is not None:
            lines.append(f"Präsenz und Höhen zusammen unter −25 dB in {self.dark_share:.0%} der aktiven Sekunden.")
            if self.dark_share >= .8:
                lines.append("Durchgehend geringer Präsenz-/Höhenanteil: möglicherweise dunkler Klang, aber auch bewusst dunkle Instrumentierung. Keine automatische Anhebung.")
        if not self.regions:
            lines.append("Keine länger anhaltenden relativen Bandausreißer nach diesen Schwellen erkannt.")
        for r in sorted(self.regions, key=lambda r: (r.start, r.band)):
            action = "lokaler EQ-Hörkandidat" if r.band in ("demud", "tame_highs") else "nur Hörhinweis"
            lines.append(f"{r.start:.1f}–{r.end:.1f} s: {LABELS[r.band]} "
                         f"(bis {r.excess_db:+.1f} dB vs. Median; {action})")
        if self.short_supported:
            lines.append("Kurzzeitanalyse (50 ms): relative Höhenenergie, breitbandige bzw. schmalbandige Spektralform. Nur Hörhinweise; keine zusätzliche automatische Korrektur.")
            visible = self.hints if all_hints else self.highlight_hints()
            if self.hints:
                broad = sum(h.kind=="broad_high" for h in self.hints)
                tonal = sum(h.kind=="tonal_high" for h in self.hints)
                lines.append(f"{broad} breitbandige und {tonal} schmalbandige Ereignisse; keine Anzahl nachgewiesener Klangfehler.")
                if len(visible)<len(self.hints):
                    lines.append(f"{len(visible)} zeitlich verteilte Beispiele mit großem relativem Bandanstieg (von {len(self.hints)}).")
            for hint in visible:
                metric = "Flatness" if hint.kind == "broad_high" else "Spitzenanteil"
                lines.append(f"{hint.start:.2f}–{hint.end:.2f} s: {hint.label} (bis {hint.excess_db:+.1f} dB vs. Median; {metric} {hint.shape:.2f})")
            if not self.hints:
                lines.append("Keine kurzen Höhenmuster nach diesen Schwellen erkannt.")
        else:
            lines.append("Kurzzeitanalyse der 5–10-kHz-Höhen nicht verfügbar (zu niedrige Abtastrate oder zu wenig Signal).")
        for kind, label in (("flat_peak","Nahe Vollaussteuerung mit flachen Spitzen"),
                            ("quiet_gap","Kurze Fast-Stille zwischen aktiven Stellen")):
            events = [h for h in self.technical if h.kind == kind]
            if events:
                lines.append(f"{label}: {len(events)} Messhinweise; Beispiele " +
                             ", ".join(f"{h.start:.2f} s" for h in events[:10]) + ".")
        lines.append("Klangcharakter: "+classify(self).text())
        lines.append("Keine gesicherte Diagnose von KI-Flirren, Stimmen, Verzerrung oder Überkompression. "
                     "Instrumente und Arrangement können dieselben Messwerte erzeugen; relative Ausreißer erkennen "
                     "keine konstanten Probleme. Absolute Hinweise sind keine Qualitätsbewertung.")
        return "\n".join(lines)


def inspect_samples(x: np.ndarray, rate: int, level: Analysis | None = None,
                    native_samples: bool = True) -> Diagnosis:
    if x.ndim != 2 or not len(x) or rate < 1:
        raise EngineError("Keine gültigen Audiodaten für die Klangdiagnose.")
    total, peaks, powers, ends, short_rows = [], [], [], [], []
    quiet_rows, technical = [], []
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
        size = round(rate*.01)
        if size >= 1:
            n_frames = len(block)//size
            frames = block[:n_frames*size].reshape(n_frames,size,block.shape[1])
            rms = np.mean(frames**2,axis=(1,2))
            times = (start+np.arange(n_frames)*size)/rate
            quiet_rows.extend(zip(times,times+size/rate,rms))
        if native_samples:
            # Include two preceding samples to recognize a plateau crossing a block boundary.
            edge = max(0,start-2)
            event = _flat_peak(x[edge:min(len(x),start+rate)],rate,edge)
            if event is not None:
                technical.append(event)
        if len(block) < rate / 2:  # sehr kurzes Restfenster nicht klassifizieren
            break
        total.append(float(np.mean(block**2)))
        peaks.append(float(np.max(np.abs(block))))
        ends.append((start+len(block))/rate)
        _, psd = signal.welch(block, fs=rate, nperseg=min(nfft,len(block)), nfft=nfft, axis=0)
        power = psd.mean(axis=1)
        powers.append([float(power[m].sum() / max(power.sum(), 1e-30)) for m in masks.values()])
        short_rows.extend(_short_features(block, rate, start))
    technical.extend(_quiet_gaps(quiet_rows))
    technical.sort(key=lambda h:h.start)
    seconds = len(x)/rate
    if not total:
        return Diagnosis(seconds, [], 0, None, level, technical=technical, peak_samples_supported=native_samples)
    energies = np.asarray(total)
    active = energies >= max(10**(-65/10), float(energies.max()) * 10**(-35/10))
    n = int(active.sum())
    if not n:
        return Diagnosis(seconds, [], 0, None, level, technical=technical, peak_samples_supported=native_samples)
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
    spreads = 10*np.log10(energies[active])
    spread = float(np.percentile(spreads,90)-np.percentile(spreads,10)) if n >= 5 else None
    dark = None
    if n >= 10 and "presence" in masks and "tame_highs" in masks:
        indices = [list(masks).index(k) for k in ("presence","tame_highs")]
        dark = float(np.mean(np.asarray(powers)[active][:,indices].sum(axis=1) < 10**(-25/10)))
    short_energies = np.asarray([row[2] for row in short_rows])
    short_supported = bool(len(short_energies) and np.count_nonzero(short_energies >= max(10**(-65/10),float(short_energies.max())*10**(-35/10))) >= 60)
    return Diagnosis(seconds, regions, n, crest, level, _short_hints(short_rows),spread,dark,short_supported,technical,native_samples,estimate_pulse(quiet_rows))


def inspect(path: str) -> Diagnosis:
    native = native_sample_rate(path)
    rate = min(48000, native)
    channels = native_channels(path)
    if rate <= 0 or channels <= 0:
        raise EngineError("Audioformat konnte nicht bestimmt werden.")
    # Bei Mehrkanalquellen alle Kanäle gemeinsam energetisch auswerten.
    x = decode(path, rate, channels=channels)
    result = inspect_samples(x, rate, native_samples=rate==native)
    del x
    result.level = analyze(path)
    return result


# Session-only cache: no audio, paths or saved master exports are retained.
_CACHE_LIMIT = 16
_cache = OrderedDict()
_cache_lock = Lock()


def cached_inspect(path: str) -> tuple[Diagnosis, bool]:
    """Reuse a completed diagnosis only for byte-identical input in this session."""
    def stamp():
        st = os.stat(path)
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns

    def check():
        if _cancelled():
            raise Cancelled("Klangdiagnose abgebrochen.")
        if stamp() != initial:
            raise EngineError("Quelldatei wurde während der Klangdiagnose verändert.")

    initial = stamp()
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while True:
            check()
            block = source.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    check()
    key = (digest.digest(), Path(path).suffix.lower())
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
            cached = deepcopy(cached)
    if cached is not None:
        check()
        return cached, True
    result = inspect(path)
    check()
    # Do not keep arbitrarily large diagnostics (e.g. hours of audio).
    if len(result.regions) + len(result.hints) + len(result.technical) <= 10000:
        with _cache_lock:
            _cache[key] = deepcopy(result)
            _cache.move_to_end(key)
            while len(_cache) > _CACHE_LIMIT:
                _cache.popitem(last=False)
    return result, False
