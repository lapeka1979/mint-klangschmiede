"""Pure presentation and listening evidence for the beginner workflow."""
from dataclasses import dataclass
from pathlib import Path
from .section import credit_target


@dataclass(frozen=True)
class Outcome:
    title: str
    next_step: str


def outcome(item):
    if item.status == "suggested" and item.can_save:
        return Outcome("Vorschlag zum Anhören", "Vergleiche Original und Vorschlag. Speichere nur, wenn dir der Vorschlag besser gefällt.")
    if item.status == "saved":
        return Outcome("Neue Datei gespeichert", "Deine Originaldatei bleibt unverändert. Öffne den Speicherordner, um die neue Datei zu finden.")
    if item.status in ("original", "declined"):
        return Outcome("Original behalten", "Du musst nichts speichern. Deine Originaldatei bleibt erhalten.")
    if item.status == "waiting":
        return Outcome("Noch nicht geprüft", "Starte die Klangprüfung erneut, wenn du diesen Song prüfen möchtest.")
    if item.status == "error":
        return Outcome("Prüfung fehlgeschlagen", "Prüfe die Fehlermeldung. Für diesen Song wurde kein Vorschlag gespeichert.")
    return Outcome("Kein freigegebener Vorschlag", "Nicht speichern. Behalte das Original oder starte die Prüfung erneut.")


def export_folder(source, out_dir=None):
    return Path(out_dir or Path(source).parent / "klangschmiede") / "vergleich"


class PlaybackEvidence:
    """Count distinct, actually played time within the same preview timeline."""
    def __init__(self, seconds):
        self.end = max(0, round(seconds * 1_000_000))
        self.threshold = min(2_000_000, self.end // 2)
        self.intervals = {}
        self.previous = None
        self.active = None

    def reset_position(self):
        self.active = self.previous = None

    def discard(self, name):
        self.intervals.pop(name, None)
        if self.active == name:
            self.reset_position()

    def update(self, name, timestamp, playing, seeking=False):
        if seeking or not playing:
            self.reset_position()
            return self.heard(name)
        previous = self.previous if self.active == name else None
        self.active, self.previous = name, timestamp
        self.intervals[name] = credit_target(self.intervals.get(name, []), previous, timestamp, (0,self.end))
        return self.heard(name)

    def heard(self, name):
        return self.threshold > 0 and sum(b-a for a,b in self.intervals.get(name, [])) >= self.threshold
