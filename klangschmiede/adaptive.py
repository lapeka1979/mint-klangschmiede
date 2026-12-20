"""Konservativer Kandidatenvergleich, keine automatische Klangbenotung.

Nur gezielte dynamische EQ-Absenkungen werden in mehreren Intensitäten
getestet. Original bleibt Referenz. Pegelschutz ist ein eigener Kandidat.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable
import math

from . import diagnostics
from .character import classify
from .comparison import Comparison, ORIGINAL, render_comparison, source_identity, original_preview
from .engine import Cancelled, EngineError, PRESETS, duration, FORMAT_ARGS, _cancelled
from .quality import signature, window_signatures, compare_signatures
from .voiceguard import mix_warnings

BASELINE = "0 % · Originalgetreu"
PEAK_ONLY = "Nur Pegelschutz"
TARGETS = {"demud": "Tiefmitten 200–500 Hz", "tame_highs": "Höhen 5–10 kHz"}
MIN_REDUCTION_DB = 0.2  # nachweisbare mittlere Abweichung, keine Hörschwelle
PEAK_TARGET = -1.0
WINDOW_PLAN = "Gezielte Zeitfenster"
Window = tuple[str, float, float]


@dataclass(frozen=True)
class WindowCheck:
    delta: float | None
    warnings: tuple[str, ...] = ()

    @property
    def effective(self):
        return self.delta is not None and self.delta <= -MIN_REDUCTION_DB and not self.warnings

    @property
    def unchanged(self):
        return self.delta is not None and abs(self.delta) <= MIN_REDUCTION_DB and not self.warnings


@dataclass
class Candidate:
    name: str
    intensity: int
    status: str
    changes_db: dict[str, float]
    details: list[str]
    band_strengths: dict[str, int] = field(default_factory=dict)
    window_strengths: dict[Window, int] = field(default_factory=dict)
    window_checks: dict[Window, WindowCheck] = field(default_factory=dict)
    eligible_windows: set[Window] = field(default_factory=set)


@dataclass
class AdaptiveResult:
    comparison: Comparison
    candidates: list[Candidate]
    recommended: str | None  # None = A Original, kein Master als Empfehlung
    reason: str
    notes: list[str]
    regions: dict[str, tuple[tuple[float, float], ...]] = field(default_factory=dict)
    diagnosis: diagnostics.Diagnosis | None = None

    def text(self) -> str:
        lines = [*self.notes, ""]
        for c in self.candidates:
            lines.append(f"{c.name}: {c.status}")
            lines.extend(f"  {TARGETS[k]}: {v:+.2f} dB gegenüber 0 %-Export"
                         for k, v in c.changes_db.items())
            for window, check in sorted(c.window_checks.items(), key=lambda item: (item[0][1],item[0][0])):
                key,a,b = window
                strength = c.window_strengths.get(window,0)
                delta = "nicht messbar" if check.delta is None else f"{check.delta:+.2f} dB"
                status = ("bestätigt" if window in c.eligible_windows else "nicht bestätigt") if strength else ("unauffällig" if check.unchanged else "abweichend")
                lines.append(f"  {a:.1f}–{b:.1f} s · {TARGETS[key]} · {strength} %: {delta} ({status})")
                lines.extend(f"    • {w}" for w in check.warnings)
            lines.extend(f"  • {detail}" for detail in c.details)
        lines.append("")
        lines.append(f"Hörvorschlag: {self.recommended or ORIGINAL}")
        lines.append(self.reason)
        lines.append("Keine automatische Klangnote. Alle Varianten bleiben zum Hörvergleich verfügbar.")
        return "\n".join(lines)

    def cleanup(self):
        self.comparison.cleanup()


def intensities(maximum: int) -> list[int]:
    if not isinstance(maximum, int) or not 5 <= maximum <= 50:
        raise EngineError("Maximalintensität muss zwischen 5 und 50 Prozent liegen.")
    return sorted({min(maximum, p) for p in (10, 20, 35, maximum)})


def build_candidates(path: str, fmt: str, maximum: int, diagnosis=None):
    """Analyse einmalig; je Zielband getrennte Kandidaten mit variierter Stärke."""
    strengths = intensities(maximum)
    if diagnosis is None:
        diagnosis = diagnostics.inspect(path)
    regions = diagnosis.correction_regions()
    enabled = list(regions)
    before = diagnosis.level
    base = replace(PRESETS["Dynamic & Punch"], formats=(fmt,), preserve_dynamics=True,
                   preserve_level=True, true_peak=PEAK_TARGET, intelligent=False,
                   trim_silence=False, stems=False, reference=None)
    variants = {BASELINE: replace(PRESETS["Originalgetreu"], formats=(fmt,))}
    values = {BASELINE: 0}
    # MP3 kann nach der Kodierung zusätzliche Peaks erzeugen. Pegelkandidat
    # auch dann anbieten, wenn die Eingangsmessung bereits unter dem Ziel liegt.
    if fmt == "mp3" or before.true_peak > PEAK_TARGET:
        variants[PEAK_ONLY] = replace(base, intensity=0.1)
        values[PEAK_ONLY] = 0  # keine Klangfilter; nur konstanter Gain
    for key in enabled:
        for p in strengths:
            label = f"{p} % · {TARGETS[key].split(' ')[0]}"
            variants[label] = replace(base, intensity=p/100,
                                      demud=key == "demud", tame_highs=key == "tame_highs",
                                      dynamic_regions={key: regions[key]},
                                      dynamic_amounts={key: p/100})
            values[label] = p
    notes = ["Dynamikschutz; keine Stem-Trennung, keine Stereo-Änderung, kein Limiter.",
             "Auswahl nach Gesamtsong, Hör-Ausschnitt und jedem markierten Zeitfenster; 0 % ist Format-Referenz.",
             "Jedes Band separat testen und jedes Zeitfenster einzeln bestätigen; nur bestätigte Fenster in den gezielten Plan übernehmen."]
    if enabled:
        notes.append("Geprüfte Bereiche: " + ", ".join(TARGETS[k] for k in enabled) +
                     ". Spektrale Auffälligkeiten sind keine erwiesenen Klangfehler.")
    else:
        notes.append("Keine eindeutige EQ-Korrektur empfohlen. Keine überflüssigen EQ-Exporte.")
    notes.extend(diagnosis.text().splitlines())
    return variants, values, enabled, notes


def evaluate(comparison: Comparison, values: dict[str, int], enabled: list[str],
             notes: list[str], local_effects: dict[str, dict[str, float]] | None = None,
             profiles: dict[str, dict[str, int]] | None = None) -> AdaptiveResult:
    baseline = comparison.full_reports.get(BASELINE)
    candidates, suitable = [], []
    def report_usable(rep):
        return rep is not None and rep.original.crest_db is not None and rep.master.crest_db is not None
    def issues(name):
        # Auch lokale Auffälligkeiten im gehörten Ausschnitt berücksichtigen.
        full = comparison.full_reports.get(name)
        clip = comparison.reports.get(name)
        if not report_usable(full) or not report_usable(clip):
            return None
        return list(dict.fromkeys(f"{w.area}: {w.message}" for r in (full, clip) for w in r.warnings))
    baseline_issues = issues(BASELINE)
    # Bei der 0%-Formatreferenz darf ausschließlich ein Peak-Hinweis durch
    # konstante Absenkung kompensiert werden. Codec-Klangverluste nicht dem EQ
    # gutschreiben.
    conversion_ok = baseline_issues is not None and all(
        warning.startswith("Spitzenpegel:") for warning in baseline_issues)
    baseline_peak = comparison.full_analyses[BASELINE].true_peak
    peak_needed = baseline_peak > PEAK_TARGET + 0.05
    for name in comparison.exports:
        p = values[name]
        profile = profiles.get(name, {}) if profiles is not None else dict.fromkeys(enabled, p) if p else {}
        warnings = issues(name)
        report = comparison.full_reports.get(name)
        effects = {}
        if baseline and report:
            for key in enabled:
                a = baseline.master.focus_db.get(key)
                b = report.master.focus_db.get(key)
                if a is not None and b is not None:
                    effects[key] = b-a
        if local_effects is not None:
            effects = local_effects.get(name, {})
        if warnings is None:
            status = "Nicht zuverlässig messbar"
            details = ["Gesamtsong- oder Ausschnittsmessung fehlt bzw. enthält Stille."]
        elif name == BASELINE:
            status = "Format-Referenz"
            details = warnings
        elif warnings:
            status = "Auffällig – nicht vorgeschlagen"
            details = warnings
        elif not conversion_ok:
            status = "Nicht vorgeschlagen"
            details = ["Format-Referenz zeigt bereits nicht durch Pegelschutz erklärbare Auffälligkeiten."]
        elif comparison.full_analyses[name].true_peak > PEAK_TARGET + 0.05:
            status = "Auffällig – nicht vorgeschlagen"
            details = ["Gesamtsong-Spitzenpegel bleibt über dem Ziel."]
        elif name == PEAK_ONLY:
            status = "Kandidat für Pegelschutz" if peak_needed else "Kein zusätzlicher Pegelschutz erforderlich"
            details = []
        elif (profile and all(key in effects for key in enabled)
              and all(effects.get(key, 0.) <= -MIN_REDUCTION_DB for key in profile)
              and all(v <= MIN_REDUCTION_DB for v in effects.values())):
            status = "Messbar wirksamer Hörkandidat"
            details = ["Keine deutliche Abweichung nach den Erhaltungs-Prüfschwellen."]
            suitable.append((p, name))
        else:
            status = "Keine eindeutige Zielkorrektur"
            details = ["Keine messbare Zielbandabsenkung von mindestens 0,2 dB oder gegenläufige Änderung."]
        candidates.append(Candidate(name, p, status, effects, details, profile))
    # Kombination nur empfehlen, solange jedes ihrer Einzelbänder auch nach
    # erneuter gemeinsamer Ausschnittprüfung unabhängig zulässig bleibt.
    singles = {tuple(c.band_strengths.items()) for c in candidates
               if len(c.band_strengths) == 1 and c.status == "Messbar wirksamer Hörkandidat"}
    for c in candidates:
        if len(c.band_strengths) > 1 and c.status == "Messbar wirksamer Hörkandidat":
            if not all(((k, v),) in singles for k, v in c.band_strengths.items()):
                c.status = "Nicht vorgeschlagen"
                c.details.append("Mindestens eine Einzelkorrektur ist nicht unabhängig bestätigt.")
                suitable = [(p, n) for p, n in suitable if n != c.name]
    combined = [c for c in candidates if len(c.band_strengths) > 1
                and c.status == "Messbar wirksamer Hörkandidat"]
    if combined:
        name = min(combined, key=lambda c: (sum(c.band_strengths.values()), c.name)).name
        reason = "Beide Einzelkorrekturen und die Kombination sind messbar wirksam und ohne deutliche Erhaltungswarnung. Gleich laut gegen A hören."
    elif suitable:
        _, name = min(suitable)
        reason = "Kleinste getestete Einzelintensität mit messbarer Zielkorrektur und ohne deutliche Erhaltungswarnung. Gleich laut gegen A hören."
    elif conversion_ok and any(c.name == PEAK_ONLY and c.status == "Kandidat für Pegelschutz" for c in candidates):
        name = PEAK_ONLY
        reason = "Keine eindeutige schonende EQ-Korrektur; nur konstante Pegelabsenkung gegen Spitzenpegel."
    else:
        name = None
        reason = ("Format-Referenz nicht zuverlässig bzw. auffällig; Original behalten und gegebenenfalls WAV/FLAC versuchen."
                  if not conversion_ok else "Keine eindeutig wirksame, schonende Korrektur nach den Messkriterien. Original bevorzugen.")
    return AdaptiveResult(comparison, candidates, name, reason, notes)


def measure_local_effects(comparison: Comparison, regions: dict[str, tuple[tuple[float, float], ...]],
                          progress=None, names: set[str] | None = None) -> dict[str, dict[str, float]]:
    """Ausgabeformat-Effekte in demselben lokalen Zeitfenster vergleichen."""
    measured = {name: {} for name in comparison.exports}
    for key, spans in regions.items():
        start, end = max(spans, key=lambda span: span[1]-span[0])
        base = None
        try:
            base = signature(str(comparison.exports[BASELINE]), start=start, seconds=end-start).focus_db.get(key)
        except Cancelled:
            raise
        except (EngineError, OSError, ValueError, MemoryError):
            continue
        if base is None:
            continue
        for name, path in comparison.exports.items():
            if name in (BASELINE, PEAK_ONLY) or (names is not None and name not in names):
                continue
            if progress:
                progress(f"Lokale Zielbandmessung: {name}", 0.99)
            try:
                value = signature(str(path), start=start, seconds=end-start).focus_db.get(key)
                if value is not None:
                    measured[name][key] = value-base
            except Cancelled:
                raise
            except (EngineError, OSError, ValueError, MemoryError):
                continue
    return measured


def choose_preview_fraction(total: float, seconds: float, fraction: float,
                            regions: dict[str, tuple[tuple[float, float], ...]]) -> float:
    """Falls der ursprüngliche Ausschnitt keine Korrektur enthält, verschieben."""
    spans = [span for values in regions.values() for span in values]
    if not spans or total <= seconds or total <= 0:
        return fraction
    limit = total-seconds
    start = min(limit, total*max(0., min(1., fraction)))
    def covered(pos):
        return sum(any(min(pos+seconds, b)-max(pos, a) >= min(2., seconds, b-a)-1e-6
                       for a,b in values) for values in regions.values())
    options = [start]
    for a,b in spans:
        options.extend(max(0., min(limit, pos)) for pos in (a, b-seconds, (a+b-seconds)/2))
    best = max(options, key=lambda pos: (covered(pos), -abs(pos-start)))
    return fraction if best == start else best/total


def band_profiles(variants) -> dict[str, dict[str, int]]:
    return {name: {key: round(amount*100) for key, amount in (s.dynamic_amounts or {}).items()}
            for name, s in variants.items()}


def combined_settings(result: AdaptiveResult, variants, regions):
    """Höchstens eine Kombination: jeweils schwächste bestätigte Einzelstärke."""
    selected = {}
    for candidate in result.candidates:
        if candidate.status == "Messbar wirksamer Hörkandidat" and len(candidate.band_strengths) == 1:
            key, p = next(iter(candidate.band_strengths.items()))
            if key not in selected or p < selected[key][0]:
                selected[key] = (p, candidate.name)
    if len(selected) < 2:
        return None
    profile = {key: selected[key][0] for key in TARGETS if key in selected}
    label = " + ".join(f"{TARGETS[key].split(' ')[0]} {p} %" for key,p in profile.items())
    template = variants[next(iter(selected.values()))[1]]
    settings = replace(template, intensity=max(profile.values())/100,
                       demud="demud" in profile, tame_highs="tame_highs" in profile,
                       dynamic_amounts={k:p/100 for k,p in profile.items()},
                       dynamic_regions={k:regions[k] for k in profile})
    return label, settings, max(profile.values())


def measure_window_checks(comparison: Comparison, regions, progress=None, names=None, protect_voice=False):
    """Alle markierten Zeitfenster; ein Decoderlauf je Quelle/Export."""
    windows = [(key,a,b) for key, spans in regions.items() for a,b in spans]
    spans = {(a,b) for _,a,b in windows}
    def read(path):
        try:
            return window_signatures(str(path), spans)
        except Cancelled:
            raise
        except (EngineError, OSError, ValueError, MemoryError):
            return {}
    original = read(comparison.source)
    baseline = read(comparison.exports[BASELINE])
    # Pegel werden als Gesamtsong bereits separat überprüft; hier ausschließlich
    # dieselben lokalen spektralen/Dynamik-/Stereo-Schutzregeln anwenden.
    level = comparison.full_analyses[BASELINE]
    def warnings(a,b):
        if a is None or b is None:
            return ("Zeitfenster nicht vollständig messbar.",)
        report = compare_signatures(a,b,level,level)
        return tuple(f"{w.area}: {w.message}" for w in report.warnings if w.area != "Spitzenpegel")
    base_issues = {span:warnings(original.get(span), baseline.get(span)) for span in spans}
    measured = {}
    for name,path in comparison.exports.items():
        if name in (BASELINE, PEAK_ONLY) or (names is not None and name not in names):
            continue
        if progress:
            progress(f"Alle lokalen Zeitfenster messen: {name}",0.99)
        samples = read(path)
        checks = {}
        for key,a,b in windows:
            span = (a,b)
            base, trial = baseline.get(span), samples.get(span)
            before = base.focus_db.get(key) if base else None
            after = trial.focus_db.get(key) if trial else None
            delta = after-before if before is not None and after is not None else None
            issues = tuple(dict.fromkeys((*base_issues[span], *warnings(base,trial),
                                          *(mix_warnings(base,trial) if protect_voice else ()))))
            checks[(key,a,b)] = WindowCheck(delta,issues)
        measured[name] = checks
    return measured


def window_profiles(variants):
    profiles = {}
    for name,s in variants.items():
        if s.dynamic_windows is not None:
            profiles[name] = {(key,a,b):round(p*100) for key,spans in s.dynamic_windows.items() for a,b,p in spans}
        else:
            profiles[name] = {(key,a,b):round((s.dynamic_amounts or {}).get(key,s.intensity)*100)
                              for key,spans in (s.dynamic_regions or {}).items() for a,b in spans}
    return profiles


def evaluate_windows(comparison, values, enabled, notes, checks, variants, regions):
    """Lokale Wirksamkeit unabhängig von anderen Abschnitten desselben Bands."""
    # Aus 2.6 bleiben alle globalen Ausschlussregeln erhalten. Ohne lokale
    # Wirkungsmessung stuft evaluate tonale Varianten bewusst nicht als wirksam ein.
    result = evaluate(comparison, values, enabled, notes, {}, band_profiles(variants))
    profiles = window_profiles(variants)
    required = {(key,a,b) for key,spans in regions.items() for a,b in spans}
    safe = []
    for c in result.candidates:
        c.window_strengths = profiles[c.name]
        c.window_checks = checks.get(c.name,{})
        if not c.window_strengths or c.status != "Keine eindeutige Zielkorrektur":
            continue
        c.eligible_windows = {w for w in c.window_strengths
                              if c.window_checks.get(w,WindowCheck(None)).effective}
        excluded_ok = all(c.window_checks.get(w,WindowCheck(None)).unchanged
                          for w in required-c.window_strengths.keys())
        if c.eligible_windows == set(c.window_strengths) and excluded_ok:
            c.status = "Messbar wirksamer Hörkandidat"
            c.details = ["Jedes angewendete Fenster bestätigt; andere markierte Fenster unauffällig."]
            safe.append(c)
        elif c.eligible_windows:
            c.status = "Teilweise wirksam – nicht vorgeschlagen"
            c.details = ["Nur einzeln bestätigte Fenster für neuen Plan berücksichtigen."]
        else:
            c.details = ["Keine lokal bestätigte Wirkung von mindestens 0,2 dB ohne Erhaltungswarnung."]
    if safe:
        winner = min(safe,key=lambda c:(-len(c.window_strengths),sum(c.window_strengths.values()),c.name))
        result.recommended = winner.name
        result.reason = "Möglichst viele einzeln bestätigte Fenster mit geringster getesteter Gesamtstärke; global und lokal unauffällig. Gleich laut gegen A hören."
    result.regions = regions
    return result


def select_window_plan(result):
    chosen = {}
    for c in result.candidates:
        if c.name == WINDOW_PLAN:
            continue
        for w in c.eligible_windows:
            p = c.window_strengths[w]
            if w not in chosen or p < chosen[w]:
                chosen[w] = p
    return chosen


def planned_settings(variants, plan):
    # Der Plan verwendet die gleiche vorhandene Filterkette; nur die
    # Zeitfenster und Stärken werden explizit unterschiedlich gesetzt.
    template = next(s for s in variants.values() if s.dynamic_regions)
    windows = {key:tuple(sorted((a,b,p/100) for (k,a,b),p in plan.items() if k==key))
               for key in TARGETS if any(k==key for k,_,_ in plan)}
    amounts = {key:max(p for _,_,p in spans) for key,spans in windows.items()}
    return replace(template, intensity=max(amounts.values()), demud="demud" in windows,
                   tame_highs="tame_highs" in windows, dynamic_windows=windows,
                   dynamic_regions={k:tuple((a,b) for a,b,_ in v) for k,v in windows.items()},
                   dynamic_amounts=amounts)


def render_adaptive(path: str, fmt: str = "wav", maximum: int = 35, start_fraction: float = 0.4,
                    seconds: float = 30, level_match: bool = True,
                    progress: Callable[[str, float], None] | None = None,
                    fast_original: bool = False) -> AdaptiveResult:
    say = progress or (lambda msg, frac: None)
    identity = source_identity(path)
    say("Adaptiver Assistent: Original wird analysiert", 0.0)
    if fmt not in FORMAT_ARGS:
        raise EngineError("Unbekanntes Ausgabeformat.")
    intensities(maximum)  # validate before any profile can reduce the ceiling
    diagnosis = None
    character = None
    if fast_original:
        diagnosis, reused = diagnostics.cached_inspect(path)
        if reused:
            say("Vorhandene Klangdiagnose wiederverwendet", 0.0)
        character = classify(diagnosis)
        maximum = character.maximum(maximum)
    variants, values, enabled, notes = build_candidates(path, fmt, maximum, diagnosis)
    if character is not None:
        notes.append(f"Automatik: {character.text()} EQ-Prüfgrenze {maximum} %.")
    if identity != source_identity(path):
        raise EngineError("Quelldatei wurde während der Klangdiagnose verändert.")
    # Only the beginner flow can opt out of generating a 0%-format reference.
    # No correction is offered here; the original file is not converted or saved.
    if (fast_original and list(variants) == [BASELINE] and diagnosis.active_windows >= 5
            and diagnosis.crest_db is not None and math.isfinite(diagnosis.crest_db)
            and all(math.isfinite(v) for v in (diagnosis.level.lufs, diagnosis.level.true_peak))
            and diagnosis.level.lufs > -70 and diagnosis.level.true_peak <= PEAK_TARGET - .05):
        if _cancelled():
            raise Cancelled("Klangprüfung abgebrochen.")
        say("Keine gezielte Korrektur – nur Original-Hörprobe", .8)
        comparison = original_preview(path, fmt, diagnosis.level, identity, start_fraction, seconds)
        try:
            if _cancelled():
                raise Cancelled("Klangprüfung abgebrochen.")
            notes.append("Schnellprüfung: kein Master und keine Format-Referenz erzeugt; Original unverändert.")
            say("Original-Hörprobe bereit", 1.)
            return AdaptiveResult(comparison, [], None, "Keine gezielte Korrektur vorgesehen.", notes, diagnosis=diagnosis)
        except BaseException:
            comparison.cleanup()
            raise
    regions = {k:v for s in variants.values() for k,v in (s.dynamic_regions or {}).items()}
    total = duration(path)
    if regions:
        fraction = choose_preview_fraction(total, seconds, start_fraction, regions)
        if fraction != start_fraction:
            notes.append("Hör-Ausschnitt automatisch zu markierten Zeiträumen verschoben (möglichst beide Zielbänder).")
        start_fraction = fraction
    phase = 0.70 if regions else 0.98
    comparison = render_comparison(path, variants, start_fraction=start_fraction, seconds=seconds,
                                   level_match=level_match, progress=lambda m, f: say(m, f*phase),
                                   measure_full=True)
    try:
        if comparison.source_identity != identity:
            raise EngineError("Quelldatei wurde während der Klangdiagnose verändert.")
        checks = measure_window_checks(comparison, regions, lambda m,_: say(m,phase),
                                       protect_voice=fast_original) if regions else {}
        result = evaluate_windows(comparison, values, enabled, notes, checks, variants, regions)
        plan = select_window_plan(result)
        # Ein bereits gerenderter, vollständig bestätigter Kandidat mit
        # genau diesem Plan ist ausreichend. Keine überflüssige Neukodierung.
        existing = any(c.window_strengths==plan and c.status=="Messbar wirksamer Hörkandidat"
                       for c in result.candidates)
        if plan:
            notes.append(f"Einzelbewertung: {len(plan)} von {sum(map(len,regions.values()))} Zeitfenstern bestätigt.")
        if plan and not existing:
            variants[WINDOW_PLAN] = planned_settings(variants,plan)
            values[WINDOW_PLAN] = max(plan.values())
            chosen_regions = variants[WINDOW_PLAN].dynamic_regions
            fraction = choose_preview_fraction(total,seconds,start_fraction,chosen_regions)
            notes.append("Gezielter Endkandidat: nur einzeln bestätigte Fenster mit jeweils kleinster Stärke; erneute vollständige Prüfung.")
            extended = render_comparison(path, variants, start_fraction=fraction, seconds=seconds,
                                         level_match=level_match,
                                         progress=lambda m,f: say(m, phase+(0.98-phase)*f),
                                         measure_full=True, reuse=comparison)
            comparison.cleanup()
            comparison = extended
            checks.update(measure_window_checks(comparison,regions,say,names={WINDOW_PLAN},
                                                protect_voice=fast_original))
            result = evaluate_windows(comparison,values,enabled,notes,checks,variants,regions)
            # Der Endkandidat darf nur auf Bestätigungen beruhen, deren
            # Einzelvariante auch im neuen gemeinsamen Ausschnitt zulässig bleibt.
            c = next(c for c in result.candidates if c.name==WINDOW_PLAN)
            if c.status == "Messbar wirksamer Hörkandidat" and any(select_window_plan(result).get(w,0)!=p for w,p in plan.items()):
                c.status = "Nicht vorgeschlagen"
                c.details.append("Einzelbestätigung im neuen Ausschnitt nicht mehr gültig.")
                c.eligible_windows.clear()
                others = [x for x in result.candidates if x.name!=WINDOW_PLAN and x.status=="Messbar wirksamer Hörkandidat"]
                result.recommended = min(others,key=lambda x:(-len(x.window_strengths),sum(x.window_strengths.values()),x.name)).name if others else None
                if result.recommended is None and any(x.name==PEAK_ONLY and x.status=="Kandidat für Pegelschutz" for x in result.candidates):
                    result.recommended = PEAK_ONLY
                result.reason = "Gezielter Endkandidat nicht erneut bestätigt; auf bestätigte Einzelvariante, Pegelschutz oder Original zurückfallen."
        elif not plan:
            notes.append("Keine nach den Messkriterien bestätigten Zeitfenster; keine zusätzliche EQ-Kombination.")
        for reports in (comparison.reports, comparison.full_reports):
            rep = reports.get(PEAK_ONLY)
            if rep and rep.suggested_intensity is not None:
                rep.suggested_intensity = None
                rep.advice = "Nur konstanter Pegelschutz; bei Klangabweichung Zielformat und Codec prüfen."
        if identity != source_identity(path):
            raise EngineError("Quelldatei wurde während des Vergleichs verändert.")
        result.diagnosis = diagnosis
        say("Adaptiver Hörvergleich bereit", 1.0)
        return result
    except BaseException:
        comparison.cleanup()
        raise
