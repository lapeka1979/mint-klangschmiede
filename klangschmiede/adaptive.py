"""Konservativer Kandidatenvergleich, keine automatische Klangbenotung.

Nur gezielte dynamische EQ-Absenkungen werden in mehreren Intensitäten
getestet. Original bleibt Referenz. Pegelschutz ist ein eigener Kandidat.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable

from . import diagnostics
from .comparison import Comparison, ORIGINAL, render_comparison
from .engine import Cancelled, EngineError, PRESETS, duration
from .quality import signature

BASELINE = "0 % · Originalgetreu"
PEAK_ONLY = "Nur Pegelschutz"
TARGETS = {"demud": "Tiefmitten 200–500 Hz", "tame_highs": "Höhen 5–10 kHz"}
MIN_REDUCTION_DB = 0.2  # nachweisbare mittlere Abweichung, keine Hörschwelle
PEAK_TARGET = -1.0


@dataclass
class Candidate:
    name: str
    intensity: int
    status: str
    changes_db: dict[str, float]
    details: list[str]


@dataclass
class AdaptiveResult:
    comparison: Comparison
    candidates: list[Candidate]
    recommended: str | None  # None = A Original, kein Master als Empfehlung
    reason: str
    notes: list[str]

    def text(self) -> str:
        lines = [*self.notes, ""]
        for c in self.candidates:
            lines.append(f"{c.name}: {c.status}")
            lines.extend(f"  {TARGETS[k]}: {v:+.2f} dB gegenüber 0 %-Export"
                         for k, v in c.changes_db.items())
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


def build_candidates(path: str, fmt: str, maximum: int):
    """Analyse einmalig, anschließend feste identische Effekte, nur Stärke variiert."""
    strengths = intensities(maximum)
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
    for p in strengths if enabled else []:
        label = f"{p} % · Sanfte Korrektur"
        variants[label] = replace(base, intensity=p/100,
                                  demud="demud" in enabled, tame_highs="tame_highs" in enabled,
                                  dynamic_regions=regions)
        values[label] = p
    notes = ["Dynamikschutz; keine Stem-Trennung, keine Stereo-Änderung, kein Limiter.",
             "Auswahl nach Gesamtsong-Messung, Hör-Ausschnitt und längstem markiertem Zeitraum je Zielband; 0 % ist Format-Referenz."]
    if enabled:
        notes.append("Geprüfte Bereiche: " + ", ".join(TARGETS[k] for k in enabled) +
                     ". Spektrale Auffälligkeiten sind keine erwiesenen Klangfehler.")
    else:
        notes.append("Keine eindeutige EQ-Korrektur empfohlen. Keine überflüssigen EQ-Exporte.")
    notes.extend(diagnosis.text().splitlines())
    return variants, values, enabled, notes


def evaluate(comparison: Comparison, values: dict[str, int], enabled: list[str],
             notes: list[str], local_effects: dict[str, dict[str, float]] | None = None) -> AdaptiveResult:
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
        elif (len(effects) == len(enabled) and any(v <= -MIN_REDUCTION_DB for v in effects.values())
              and all(v <= MIN_REDUCTION_DB for v in effects.values())):
            status = "Messbar wirksamer Hörkandidat"
            details = ["Keine deutliche Abweichung nach den Erhaltungs-Prüfschwellen."]
            suitable.append((p, name))
        else:
            status = "Keine eindeutige Zielkorrektur"
            details = ["Keine messbare Zielbandabsenkung von mindestens 0,2 dB oder gegenläufige Änderung."]
        candidates.append(Candidate(name, p, status, effects, details))
    if suitable:
        _, name = min(suitable)
        reason = "Kleinste getestete Intensität mit messbarer Zielkorrektur und ohne deutliche Erhaltungswarnung. Gleich laut gegen A hören."
    elif conversion_ok and any(c.name == PEAK_ONLY and c.status == "Kandidat für Pegelschutz" for c in candidates):
        name = PEAK_ONLY
        reason = "Keine eindeutige schonende EQ-Korrektur; nur konstante Pegelabsenkung gegen Spitzenpegel."
    else:
        name = None
        reason = ("Format-Referenz nicht zuverlässig bzw. auffällig; Original behalten und gegebenenfalls WAV/FLAC versuchen."
                  if not conversion_ok else "Keine eindeutig wirksame, schonende Korrektur nach den Messkriterien. Original bevorzugen.")
    return AdaptiveResult(comparison, candidates, name, reason, notes)


def measure_local_effects(comparison: Comparison, regions: dict[str, tuple[tuple[float, float], ...]],
                          progress=None) -> dict[str, dict[str, float]]:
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
            if name in (BASELINE, PEAK_ONLY):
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
    start = min(total-seconds, total*max(0., min(1., fraction)))
    if any(min(start+seconds, b)-max(start, a) >= min(2., seconds, b-a) - 1e-6
           for a,b in spans):
        return fraction
    a,b = max(spans, key=lambda span: span[1]-span[0])
    return max(0., min(total-seconds, (a+b-seconds)/2))/total


def render_adaptive(path: str, fmt: str = "wav", maximum: int = 35, start_fraction: float = 0.4,
                    seconds: float = 30, level_match: bool = True,
                    progress: Callable[[str, float], None] | None = None) -> AdaptiveResult:
    say = progress or (lambda msg, frac: None)
    say("Adaptiver Assistent: Original wird analysiert", 0.0)
    variants, values, enabled, notes = build_candidates(path, fmt, maximum)
    regions = next((s.dynamic_regions for s in variants.values() if s.dynamic_regions), {})
    if regions:
        fraction = choose_preview_fraction(duration(path), seconds, start_fraction, regions)
        if fraction != start_fraction:
            notes.append("Hör-Ausschnitt automatisch zu einem markierten Zeitraum verschoben, damit die Korrektur hörbar verglichen werden kann.")
        start_fraction = fraction
    comparison = render_comparison(path, variants, start_fraction=start_fraction, seconds=seconds,
                                   level_match=level_match, progress=lambda m, f: say(m, f*0.98),
                                   measure_full=True)
    try:
        # Der Pegelschutz benutzt intern eine positive Intensität, damit die
        # Engine den konstanten Gain ausführt. Keine EQ-Stärke suggerieren.
        for reports in (comparison.reports, comparison.full_reports):
            rep = reports.get(PEAK_ONLY)
            if rep and rep.suggested_intensity is not None:
                rep.suggested_intensity = None
                rep.advice = "Nur konstanter Pegelschutz; bei Klangabweichung Zielformat und Codec prüfen."
        effects = measure_local_effects(comparison, regions, say) if regions else None
        result = evaluate(comparison, values, enabled, notes, effects)
        say("Adaptiver Hörvergleich bereit", 1.0)
        return result
    except BaseException:
        comparison.cleanup()
        raise
