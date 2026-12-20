"""Independent, level-checked listening sections and explicit approval plans."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import random
import shutil
import tempfile

from .adaptive import BASELINE, TARGETS, evaluate_windows, measure_window_checks, planned_settings
from .blind import BlindSession, fingerprint, LEVEL_TOLERANCE, window_profile_token
from .comparison import source_identity, render_comparison
from .engine import EngineError, analyze, duration, ffmpeg_bin, _run

CONFIRMED = "Messbar wirksamer Hörkandidat"
APPROVED = "Persönlich bestätigte Abschnitte"


@dataclass(frozen=True)
class Section:
    windows: tuple[tuple[str, float, float, int], ...]

    @property
    def start(self):
        return min(a for _, a, _, _ in self.windows)

    @property
    def end(self):
        return max(b for _, _, b, _ in self.windows)

    @property
    def label(self):
        bands = ", ".join(dict.fromkeys(f"{TARGETS[k].split(' ')[0]} {p} %" for k, _, _, p in self.windows))
        return f"{self.start:.1f}–{self.end:.1f} s · {bands}"

    @property
    def profile(self):
        return window_profile_token({(k,a,b):p for k,a,b,p in self.windows})


def sections(adaptive, name=None):
    """Overlapping corrections are inseparable in a pre-rendered audio clip."""
    if adaptive is None:
        return []
    c = next((c for c in adaptive.candidates if c.name == (name if name is not None else adaptive.recommended)
              and c.status == CONFIRMED), None)
    if not c or not c.window_strengths or set(c.window_strengths) != c.eligible_windows:
        return []
    groups = []
    for (k,a,b),p in sorted(c.window_strengths.items(), key=lambda item: (item[0][1], item[0][2], item[0][0])):
        if groups and a < max(w[2] for w in groups[-1]):
            groups[-1].append((k,a,b,p))
        else:
            groups.append([(k,a,b,p)])
    return [Section(tuple(g)) for g in groups]


@dataclass
class SectionPreview:
    clips: dict[str, Path]
    seconds: float
    folder: str
    session: BlindSession
    section: Section

    def cleanup(self):
        shutil.rmtree(self.folder, ignore_errors=True)


def prepare_section(adaptive, section, shuffle=None):
    """Cut existing masters, never re-encode or re-render full tracks."""
    if section not in sections(adaptive):
        raise EngineError("Abschnitt ist nicht mehr als schonend bestätigt.")
    return prepare_section_from_comparison(adaptive.comparison, adaptive.recommended, section, shuffle)


def prepare_section_from_comparison(pv, name, section, shuffle=None):
    if not pv.matched or BASELINE not in pv.exports or name not in pv.exports or name == BASELINE:
        raise EngineError("Geprüfte Abschnittsexporte fehlen.")
    if pv.source_identity != source_identity(pv.source):
        raise EngineError("Quelle wurde verändert. Vergleich neu erstellen.")
    sources = {BASELINE: pv.exports[BASELINE], name: pv.exports[name]}
    # No neighbouring corrections inside this clip. The complete overlapping
    # group is evaluated together, not attributed to an individual band.
    start,end = section.start,section.end
    root = Path(tempfile.mkdtemp(prefix="klangschmiede-abschnitt-"))
    try:
        clips, levels = {}, {}
        for i,(label,path) in enumerate(sources.items()):
            offset = pv.offsets[label]
            if start < offset or end > offset + duration(str(path)) + 0.001:
                raise EngineError("Zeitfenster nicht vollständig in beiden Exporten vorhanden.")
            clip = root / f"clip-{i}.wav"
            _run([ffmpeg_bin(),"-v","error","-y","-ss",f"{start-offset:.6f}","-i",str(path),
                  "-t",f"{end-start:.6f}","-map","0:a:0","-c:a","pcm_f32le",str(clip)])
            clips[label] = clip
            levels[label] = analyze(str(clip))
        if end-start < 1 or any(not math.isfinite(a.lufs) or a.lufs <= -70 or not math.isfinite(a.true_peak) for a in levels.values()):
            raise EngineError("Abschnitt zu kurz oder zu leise für zuverlässigen Hörvergleich.")
        common = min(min(a.lufs,a.lufs-1-a.true_peak) for a in levels.values())
        for i,(label,clip) in enumerate(list(clips.items())):
            gain = min(0., common-levels[label].lufs)
            if gain < -0.005:
                out = root / f"level-{i}.wav"
                _run([ffmpeg_bin(),"-v","error","-y","-i",str(clip),"-af",f"volume={gain:.4f}dB",
                      "-c:a","pcm_f32le",str(out)])
                clips[label] = out
        names = list(clips)
        (shuffle or random.SystemRandom().shuffle)(names)
        measured = tuple(analyze(str(clips[n])).lufs for n in names)
        if any(not math.isfinite(v) or v <= -70 for v in measured) or max(measured)-min(measured)>LEVEL_TOLERANCE+1e-8:
            raise EngineError("Abschnitt nicht innerhalb von 0,3 LU angeglichen.")
        digest = fingerprint(pv.source)
        if pv.source_identity != source_identity(pv.source):
            raise EngineError("Quelle wurde während des Hörvergleichs verändert.")
        session = BlindSession(tuple(names),measured,{BASELINE:0,name:section.profile},digest,pv.format)
        return SectionPreview(clips,end-start,str(root),session,section)
    except BaseException:
        shutil.rmtree(root,ignore_errors=True)
        raise


def render_approved(adaptive, decisions, progress=None):
    """Render only explicitly accepted groups, with the original quality gates."""
    eligible = sections(adaptive)
    plan = {(k,a,b):p for section in eligible if decisions.get(section) is True
            for k,a,b,p in section.windows}
    if not plan:
        raise EngineError("Keine persönlich bestätigten Abschnitte. Original beibehalten.")
    pv = adaptive.comparison
    if pv.source_identity != source_identity(pv.source):
        raise EngineError("Quelle wurde verändert. Vergleich neu erstellen.")
    variants = {BASELINE:pv.render_settings[BASELINE],APPROVED:planned_settings(pv.render_settings,plan)}
    # Reuse the full reference when possible; render_comparison requires its
    # reuse object to contain only exports that are present in the new request.
    from dataclasses import replace
    reuse = replace(pv,exports={BASELINE:pv.exports[BASELINE]})
    total = duration(pv.source)
    length = min(pv.seconds,total)
    first = min(a for _,a,_ in plan)
    start = max(0.,min(total-length,first-length/4))
    result = render_comparison(pv.source,variants,start_fraction=start/total,seconds=length,
                               level_match=True,measure_full=True,reuse=reuse,progress=progress)
    try:
        checks = measure_window_checks(result,adaptive.regions,progress)
        rated = evaluate_windows(result,{BASELINE:0,APPROVED:max(plan.values())},list(adaptive.regions),
                                 ["Nur persönlich akzeptierte Abschnitte; erneute Qualitätsprüfung."],checks,variants,adaptive.regions)
        if rated.recommended != APPROVED:
            raise EngineError("Persönlicher Plan nicht erneut als schonend bestätigt. Bisheriger Vergleich bleibt erhalten.")
        return rated
    except BaseException:
        result.cleanup()
        raise
