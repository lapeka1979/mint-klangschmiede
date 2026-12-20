"""Conservative full-song export gate for the beginner automation."""
from __future__ import annotations

from dataclasses import dataclass
import math

from .adaptive import PEAK_TARGET
from .comparison import ORIGINAL

# Allow container/decoder rounding and codec padding, not intentional trimming.
LENGTH_TOLERANCE = .06
# A gain reduction needed for peak protection is not a sound loss.
LEVEL_TOLERANCE = .5


@dataclass(frozen=True)
class FinalCheck:
    issues: tuple[str, ...]
    metrics: tuple[str, ...] = ()

    @property
    def passed(self):
        return not self.issues

    def text(self):
        if not self.passed:
            return "Abschlusskontrolle: Nicht speichern – " + "\n".join(self.issues)
        return ("Abschlusskontrolle: Kein auffälliger technischer Verlust nach den Prüfschwellen. "
                "Keine Klanggarantie.\n" + "\n".join(self.metrics))


def finite(value):
    return value is not None and math.isfinite(value)


def check_full(pv, name):
    """Reuse the already measured full report, never a short listening clip.

    A common overlap alone is insufficient: verify coverage of both exports.
    Unknown or contradictory results cannot certify an automatic export.
    """
    issues, metrics = [], []
    report = pv.full_reports.get(name)
    if report is None or name in pv.full_report_errors:
        return FinalCheck(("Gesamtsong-Messung fehlt. Original behalten oder erneut prüfen.",))
    a,b = report.original,report.master
    before,after = pv.full_analyses.get(ORIGINAL),pv.full_analyses.get(name)
    total, length, offset = pv.source_seconds,pv.export_seconds.get(name),pv.offsets.get(name)
    if (not all(finite(v) for v in (total,length,offset,a.seconds,b.seconds))
            or min(total,length,a.seconds,b.seconds) <= 0
            or abs(offset) > .001
            or max(total,length,a.seconds,b.seconds)-min(total,length,a.seconds,b.seconds) > LENGTH_TOLERANCE):
        issues.append("Gesamter Song nicht vollständig auf derselben Zeitachse gemessen (Länge/Versatz).")
    else:
        metrics.append(f"Gesamtsong: {total:.1f} s vollständig geprüft.")
    if not all(finite(v) for v in (a.crest_db,b.crest_db)):
        issues.append("Dynamik/Signal nicht zuverlässig messbar.")
    if before is None or after is None or before != report.original_level or after != report.master_level:
        issues.append("Gesamtpegel-Messung fehlt oder passt nicht zum Bericht.")
    elif (not all(finite(v) for v in (before.lufs,before.true_peak,before.lra,after.lufs,after.true_peak,after.lra))
          or min(before.lufs,after.lufs) <= -70):
        issues.append("Lautheit oder Spitzenpegel nicht zuverlässig messbar.")
    else:
        if after.true_peak > PEAK_TARGET + .05:
            issues.append("Spitzenpegel überschreitet die Automatik-Grenze.")
        # Peak protection can legitimately reduce global gain. Allow this
        # only to the extent needed by source peak plus codec/padding tolerance.
        permitted_drop = max(0.,before.true_peak-PEAK_TARGET) + LEVEL_TOLERANCE
        difference = after.lufs-before.lufs
        if difference > LEVEL_TOLERANCE or difference < -permitted_drop:
            issues.append(f"Unerwartete Lautheitsänderung ({difference:+.2f} LU).")
        metrics.append(f"Lautheit {before.lufs:.2f} → {after.lufs:.2f} LUFS · True Peak {after.true_peak:.2f} dBTP.")
    issues.extend(f"{w.area}: {w.message}" for w in report.warnings)
    if not pv.matched:
        issues.append("Fairer Hörvergleich fehlt.")
    return FinalCheck(tuple(dict.fromkeys(issues)),tuple(metrics))
