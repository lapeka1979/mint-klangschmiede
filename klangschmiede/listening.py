"""Plain-language diagnostic report, never a quality score or correction trigger."""
from __future__ import annotations

import math
from .diagnostics import Diagnosis
from .character import classify, preference_character, PREFERENCE_CHARACTER_LABELS


def _time(seconds):
    m,s = divmod(max(0,round(seconds)),60)
    return f"{m}:{s:02d}"


def _examples(events):
    # Spread examples across the song rather than listing every drum hit.
    selected = []
    for h in sorted(events,key=lambda h:h.start):
        if not selected or h.start-selected[-1].start >= 5:
            selected.append(h)
        if len(selected)==3:
            break
    return ", ".join(_time(h.start) for h in selected)


def beginner_report(diag: Diagnosis | None) -> str:
    if diag is None:
        return ""
    character = classify(diag)
    limit = character.maximum(20)
    lines = [f"Klangcharakter: {character.text()} Sanfte EQ-Prüfung bis {limit} %."]
    bucket = preference_character(diag)
    if bucket is None:
        lines.append("Persönliches Hörprofil: Klangcharakter nicht ausreichend messbar; diese Datei liefert keine Lernbewertung.")
    else:
        lines.append(f"Persönliches Hörprofil: {PREFERENCE_CHARACTER_LABELS[bucket]}. Nur Bewertungen aus dieser Gruppe und demselben Zielformat zählen.")
    level = diag.level
    if level and math.isfinite(level.true_peak) and math.isfinite(level.lufs) and level.lufs > -70:
        if level.true_peak > -1:
            lines.append(f"Pegel: Spitzen bei {level.true_peak:.1f} dBTP. Wenig Reserve; Pegelschutz kann sinnvoll sein.")
        else:
            lines.append(f"Pegel: Spitzen bei {level.true_peak:.1f} dBTP. Nach der Messung mindestens 1 dB Reserve.")
    else:
        lines.append("Pegel nicht zuverlässig beurteilbar.")
    flat = [h for h in diag.technical if h.kind=="flat_peak"]
    if flat:
        lines.append(f"Flache Spitzen nahe Vollaussteuerung – mögliche Verzerrung, z. B. {_examples(flat)}. Absenken repariert vorhandene Verzerrung nicht.")
    elif not diag.peak_samples_supported:
        lines.append("Flache Spitzen wegen Abtastratenumwandlung nicht geprüft.")
    else:
        lines.append("Keine flachen Spitzen nach der Messschwelle gefunden.")
    gaps = [h for h in diag.technical if h.kind=="quiet_gap"]
    if gaps:
        lines.append(f"Kurze fast stumme Stellen zwischen lauteren Abschnitten, z. B. {_examples(gaps)}. Kann ein gewollter Schnitt sein.")
    elif diag.seconds >= .23:
        lines.append("Keine kurzen Fast-Stille-Muster nach der Messschwelle gefunden.")
    if diag.active_windows < 5:
        lines.append("Zu wenig aktives Signal für eine verlässliche Klangbalance-Diagnose.")
    elif level and diag.crest_db is not None and diag.crest_db < 8 and level.lra < 4:
        lines.append("Geringe gemessene Dynamik. Kann bewusst so produziert sein; keine zusätzliche Kompression empfohlen.")
    elif diag.crest_db is not None:
        lines.append("Dynamik: Kein Hinweis nach der engen Schwelle für geringe Dynamik. Das schließt Überkompression nicht aus.")
    if diag.dark_share is not None and diag.dark_share >= .8:
        lines.append("Wenig Präsenz und Höhen über weite Teile des Songs. Kann zum Musikstil gehören.")
    for kind,label in (("broad_high","Kurze helle Impulse (z. B. Zischlaute oder Becken)"),
                       ("tonal_high","Schmalbandige helle Töne (z. B. Resonanzen oder metallischer Klang)")):
        events = [h for h in diag.hints if h.kind==kind]
        if events:
            lines.append(f"{label}: Beispiele bei {_examples(events)}. Keine bestätigten Fehler.")
    if not diag.short_supported:
        lines.append("Kurze Höhenmuster nicht zuverlässig messbar.")
    elif not diag.hints:
        lines.append("Keine kurzen Höhenmuster nach diesen Messschwellen erkannt.")
    lines.append("Zeitangaben beziehen sich auf den ganzen Song. Ob Gesang künstlich klingt, lässt sich daraus nicht sicher ableiten. Hörhinweise lösen keine zusätzlichen Effekte aus.")
    return "\n\n".join(lines)
