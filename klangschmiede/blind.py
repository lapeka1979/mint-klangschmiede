"""Blindhörvergleich und lokale, vorsichtig ausgewertete Hörpräferenzen."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import math
import os
import random
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .comparison import Comparison, ORIGINAL, source_identity
from .character import PREFERENCE_CHARACTER_LABELS
from .engine import EngineError, analyze

LEVEL_TOLERANCE = 0.3  # LU, tatsächlich gemessene Ausschnittslautheit
MIN_SONGS = 3
# 2.7 speichert die tatsächlich hörbaren Bandstärken je Fensterplan.
# Frühere Stimmen bleiben getrennt.
PREFERENCE_SCHEMA = ":window-v1"


@dataclass
class BlindSession:
    names: tuple[str, ...]       # zufällige Zuordnung, erst nach Abstimmung offenlegen
    levels: tuple[float, ...]
    strengths: dict[str, int | str] | None = None
    song_hash: str | None = None
    format: str = "wav"
    voted: bool = False
    winner: str | None = None

    def reveal(self, choice: int | None) -> str | None:
        if self.voted:
            raise ValueError("Bereits abgestimmt.")
        if choice is not None and not 0 <= choice < len(self.names):
            raise ValueError("Ungültige Variante.")
        self.voted = True
        self.winner = None if choice is None else self.names[choice]
        return self.winner


def voice_rating_from_selection(session: BlindSession, selected: int) -> str | None:
    """Map a blinded dropdown selection only after the general vote is revealed."""
    if (not session.voted or len(session.names) != 2 or not session.strengths
            or set(session.strengths) != set(session.names)
            or sum(v == 0 for v in session.strengths.values()) != 1):
        raise ValueError("Keine gültige aufgedeckte Zweierbewertung.")
    if selected == 0:
        return None  # no audible voice / not judgeable
    if selected == 3:
        return "equal"
    if selected not in (1, 2):
        raise ValueError("Ungültige Gesangsbewertung.")
    return "original" if session.strengths[session.names[selected-1]] == 0 else "proposal"


def fingerprint(path: str) -> str:
    """Nur den Hash speichern, keine Dateinamen oder Audioinhalte."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def window_profile_token(windows) -> str:
    strengths = {}
    for (key,_,_),p in windows.items():
        strengths.setdefault(key,set()).add(p)
    return ";".join(f"{key}={'/'.join(map(str,sorted(values)))}" for key,values in sorted(strengths.items()))

def profile_token(candidate) -> int | str:
    windows = getattr(candidate, "window_strengths", {})
    if windows:
        return window_profile_token(windows)
    profile = getattr(candidate, "band_strengths", {})
    return ";".join(f"{key}={value}" for key,value in sorted(profile.items())) if profile else candidate.intensity


def preference_label(token: int | str) -> str:
    if isinstance(token, int):
        return f"{token} %"
    labels = {"demud": "Tiefmitten", "tame_highs": "Höhen"}
    return " + ".join(f"{labels.get(key, key)} {value} %" for key,value in
                      (part.split("=", 1) for part in token.split(";")))


def preview_covers_profile(comparison: Comparison, profile, regions) -> bool:
    start, end = comparison.source_start, comparison.source_start + comparison.seconds
    return all(any(min(end,b)-max(start,a) >= min(2.,comparison.seconds,b-a)-1e-6
                   for a,b in regions.get(key, ())) for key in profile)


def preview_covers_window_strengths(comparison: Comparison, windows) -> bool:
    start,end = comparison.source_start,comparison.source_start+comparison.seconds
    # Jede Band-Stärke-Kombination muss mindestens einmal durch einen
    # tatsächlich korrigierten Abschnitt im Ausschnitt vertreten sein.
    required = {(key,p) for (key,_,_),p in windows.items()}
    audible = {(key,p) for (key,a,b),p in windows.items()
               if min(end,b)-max(start,a) >= min(2.,comparison.seconds,b-a)-1e-6}
    return required <= audible


def prepare(comparison: Comparison, adaptive=None, shuffle=None) -> BlindSession:
    if not comparison.matched:
        raise EngineError("Für den Blindtest zuerst „Gleich laut vergleichen“ aktivieren und neu rendern.")
    if comparison.seconds < 1:
        raise EngineError("Der Ausschnitt ist für den Blindtest zu kurz.")
    strengths = None
    if adaptive is not None:
        # Format-Referenz und reiner Gain sind keine eigenen EQ-Stufen;
        # sie würden die Wahl zugunsten mehrfach vorhandener Originale verzerren.
        strengths = {ORIGINAL: 0}
        for c in adaptive.candidates:
            if c.intensity <= 0:
                continue
            profile = getattr(c, "band_strengths", {})
            regions = getattr(adaptive, "regions", {})
            # Bei echten 2.6-Profilen keine unbestätigten oder im Hörfenster
            # nicht enthaltenen Bandwirkungen als persönliche Wahl speichern.
            windows = getattr(c,"window_strengths",{})
            covered = (preview_covers_window_strengths(comparison,windows) if windows
                       else preview_covers_profile(comparison,profile,regions))
            if profile and (c.status != "Messbar wirksamer Hörkandidat" or not covered):
                continue
            strengths[c.name] = profile_token(c)
        names = list(strengths)
    else:
        names = [ORIGINAL, *comparison.exports]
    if len(names) < 2:
        raise EngineError("Keine unterschiedliche EQ-Stufe mit bestätigter Wirkung im Hör-Ausschnitt vorhanden. Original oder regulären Variantenvergleich verwenden.")
    (shuffle or random.SystemRandom().shuffle)(names)
    levels = tuple(analyze(str(comparison.clips[n])).lufs for n in names)
    if (any(not math.isfinite(v) or v <= -70 for v in levels)
            or max(levels) - min(levels) > LEVEL_TOLERANCE + 1e-8):
        raise EngineError("Blindtest nicht möglich: Ausschnitte sind nicht innerhalb von 0,3 LU angeglichen.")
    source_hash = None
    if strengths is not None:
        try:
            if comparison.source_identity == source_identity(comparison.source):
                digest = fingerprint(comparison.source)
                if comparison.source_identity == source_identity(comparison.source):
                    source_hash = digest
        except OSError:
            pass  # Anhören bleibt möglich; keine personenbezogene Zuordnung speichern.
    return BlindSession(tuple(names), levels, strengths, source_hash, comparison.format)


class PreferenceStore:
    """Pro Dateihash und Zielformat höchstens ein Vote; neueste Wahl zählt."""
    def __init__(self, path: Path):
        self.path = Path(path)

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=3)
        try:
            os.chmod(self.path, 0o600)
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("""CREATE TABLE IF NOT EXISTS votes (
                song_hash TEXT NOT NULL, format TEXT NOT NULL, strength INTEGER,
                PRIMARY KEY(song_hash, format))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS section_votes (
                song_hash TEXT NOT NULL, format TEXT NOT NULL, section TEXT NOT NULL,
                profile TEXT NOT NULL, accepted INTEGER,
                PRIMARY KEY(song_hash,format,section))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS easy_votes (
                song_hash TEXT NOT NULL, format TEXT NOT NULL, profile TEXT NOT NULL,
                choice TEXT NOT NULL CHECK(choice IN ('original','proposal','equal')),
                character TEXT NOT NULL DEFAULT 'unclassified',
                PRIMARY KEY(song_hash,format))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS easy_section_votes (
                song_hash TEXT NOT NULL, format TEXT NOT NULL, section TEXT NOT NULL,
                profile TEXT NOT NULL, choice TEXT NOT NULL CHECK(choice IN ('original','proposal','equal')),
                character TEXT NOT NULL,
                PRIMARY KEY(song_hash,format,section))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS easy_voice_votes (
                song_hash TEXT NOT NULL, format TEXT NOT NULL, section TEXT NOT NULL,
                profile TEXT NOT NULL, choice TEXT NOT NULL CHECK(choice IN ('original','proposal','equal')),
                character TEXT NOT NULL,
                PRIMARY KEY(song_hash,format,section))""")
            # Preserve old votes without inferring character from their hashes.
            # Serialize schema upgrades and re-check under the write lock.
            if "character" not in {r[1] for r in conn.execute("PRAGMA table_info(easy_votes)")}:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if "character" not in {r[1] for r in conn.execute("PRAGMA table_info(easy_votes)")}:
                        conn.execute("ALTER TABLE easy_votes ADD COLUMN character TEXT NOT NULL DEFAULT 'unclassified'")
        except BaseException:
            conn.close()
            raise
        return conn

    def record(self, session: BlindSession, winner: str | None):
        if not session.voted or session.strengths is None or session.song_hash is None:
            return False
        if winner != session.winner:
            raise ValueError("Bewertung stimmt nicht mit aufgedeckter Wahl überein.")
        strength = None if winner is None else session.strengths[winner]
        with closing(self._open()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO votes VALUES (?, ?, ?)",
                         (session.song_hash, session.format + PREFERENCE_SCHEMA, strength))
        return True

    def record_section(self, preview, winner):
        session = preview.session
        if not session.voted or session.song_hash is None or winner != session.winner:
            return False
        accepted = None if winner is None else int(session.strengths[winner] != 0)
        section = json.dumps(preview.section.windows, separators=(",", ":"))
        with closing(self._open()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO section_votes VALUES (?,?,?,?,?)",
                         (session.song_hash,session.format,section,preview.section.profile,accepted))
        return True

    def section_summary(self, fmt):
        if not self.path.exists():
            return "Noch keine Abschnittsbewertungen."
        with closing(self._open()) as conn:
            rows = conn.execute("SELECT song_hash,profile,accepted FROM section_votes WHERE format=?", (fmt,)).fetchall()
        by_profile = {}
        for song,profile,vote in rows:
            by_profile.setdefault(profile,{}).setdefault(song,set()).add(vote)
        lines = []
        for profile,songs in sorted(by_profile.items()):
            count = Counter(next(iter(v)) if len(v)==1 else None for v in songs.values())
            n = len(songs)
            hint = ""
            if n >= MIN_SONGS:
                if count[1]*3 >= n*2:
                    hint = " · häufiger akzeptiert; erneut hören"
                elif count[0]*3 >= n*2:
                    hint = " · häufiger Originalgetreu bevorzugt"
            lines.append(f"{preference_label(profile)}: {n} Dateien, {count[1]} akzeptiert, {count[0]} abgelehnt, {count[None]} uneindeutig{hint}.")
        return "\n".join(lines) or "Noch keine Abschnittsbewertungen."

    def counts(self, fmt: str) -> Counter:
        if not self.path.exists():
            return Counter()
        with closing(self._open()) as conn:
            return Counter(dict(conn.execute(
                "SELECT strength, count(*) FROM votes WHERE format=? GROUP BY strength", (fmt + PREFERENCE_SCHEMA,))))

    def record_easy(self, song_hash, fmt, profile, choice, character="unclassified"):
        if character not in PREFERENCE_CHARACTER_LABELS:
            raise ValueError("Unbekannter Klangcharakter.")
        with closing(self._open()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO easy_votes (song_hash,format,profile,choice,character) VALUES (?,?,?,?,?)",
                         (song_hash,fmt,profile,choice,character))

    def record_easy_section(self, preview, winner, character, voice_choice=None):
        session = preview.session
        if (character not in PREFERENCE_CHARACTER_LABELS or character == "unclassified"
                or not session.voted or not session.song_hash or winner != session.winner
                or not session.strengths or len(session.names) != 2):
            return False
        if voice_choice not in (None,"original","proposal","equal"):
            raise ValueError("Ungültige Gesangsbewertung.")
        choice = "equal" if winner is None else ("original" if session.strengths[winner] == 0 else "proposal")
        section = json.dumps(preview.section.windows, separators=(",", ":"))
        with closing(self._open()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO easy_section_votes VALUES (?,?,?,?,?,?)",
                         (session.song_hash,session.format,section,preview.section.profile,choice,character))
            if voice_choice is None:
                # A new explicitly unjudgeable review supersedes any previous
                # voice judgement on exactly the same section and format.
                conn.execute("DELETE FROM easy_voice_votes WHERE song_hash=? AND format=? AND section=?",
                             (session.song_hash,session.format,section))
            else:
                conn.execute("INSERT OR REPLACE INTO easy_voice_votes VALUES (?,?,?,?,?,?)",
                             (session.song_hash,session.format,section,preview.section.profile,voice_choice,character))
        return True

    def _easy_rows(self, fmt, exclude="", character=None, include_sections=True):
        if not self.path.exists():
            return []
        with closing(self._open()) as conn:
            suffix = " WHERE format=? AND song_hash<>?"
            args = (fmt,exclude)
            if character is not None:
                suffix += " AND character=?"
                args += (character,)
            columns = "SELECT song_hash,character,profile,choice FROM "
            rows = conn.execute(columns+"easy_votes"+suffix,args).fetchall()
            if include_sections:
                rows += conn.execute(columns+"easy_section_votes"+suffix,args).fetchall()
        return rows

    def easy_counts(self, fmt, exclude="", character=None, include_sections=True):
        # One vote per song and exact profile, even across whole-song and
        # section comparisons. Conflicting evidence is inconclusive.
        groups = {}
        for song,_,profile,choice in self._easy_rows(fmt,exclude,character,include_sections):
            groups.setdefault((song,profile),set()).add(choice)
        counts = {}
        for (_,profile),choices in groups.items():
            choice = next(iter(choices)) if len(choices)==1 else "equal"
            counts.setdefault(profile,Counter())[choice] += 1
        return counts

    def _voice_rows(self, fmt, exclude="", character=None):
        if not self.path.exists():
            return []
        query = "SELECT song_hash,character,profile,choice FROM easy_voice_votes WHERE format=? AND song_hash<>?"
        args = (fmt,exclude)
        if character is not None:
            query += " AND character=?"
            args += (character,)
        with closing(self._open()) as conn:
            return conn.execute(query,args).fetchall()

    def voice_counts(self, fmt, exclude="", character=None):
        # At most one independent judgement per file/profile. Conflicting
        # sections are inconclusive; unjudgeable sections are not evidence.
        groups = {}
        for song,_,profile,choice in self._voice_rows(fmt,exclude,character):
            groups.setdefault((song,profile),set()).add(choice)
        counts = {}
        for (_,profile),choices in groups.items():
            choice = next(iter(choices)) if len(choices)==1 else "equal"
            counts.setdefault(profile,Counter())[choice] += 1
        return counts

    def voice_summary(self, fmt):
        rows = self._voice_rows(fmt)
        if not rows:
            return "Gesang: noch keine beurteilbaren Blindhörurteile."
        lines = ["Gesang (separat; nur Schutz vor als unnatürlich empfundenen Korrekturen):"]
        for character in sorted({r[1] for r in rows}):
            lines.append(PREFERENCE_CHARACTER_LABELS[character] + ":")
            for profile,votes in sorted(self.voice_counts(fmt,character=character).items()):
                lines.append(f"{preference_label(profile)}: Format-Referenz {votes['original']}, Vorschlag {votes['proposal']}, gleich/uneindeutig {votes['equal']}.")
        return "\n".join(lines)

    def easy_summary(self, fmt):
        rows = self._easy_rows(fmt)
        groups = {}
        for song,character,profile,choice in rows:
            groups.setdefault(character,{}).setdefault(profile,{}).setdefault(song,set()).add(choice)
        total = len({r[0] for r in rows})
        lines = [f"Automatik: {total} bewertete Dateien ({fmt.upper()}); Lernen ab drei verschiedenen Dateien je Klangcharakter und EQ-Profil. Abschnittsurteile zählen pro Datei und Profil nur einmal."]
        for character,profiles in sorted(groups.items()):
            lines.append(PREFERENCE_CHARACTER_LABELS.get(character,"Unbekannter Klangcharakter") + ":")
            for profile,songs in sorted(profiles.items()):
                votes = Counter(next(iter(v)) if len(v)==1 else "equal" for v in songs.values())
                lines.append(f"{preference_label(profile)}: Original {votes['original']}, Vorschlag {votes['proposal']}, gleich gut {votes['equal']} (inkl. widersprüchlicher Urteile).")
        return "\n".join(lines) + "\n" + self.voice_summary(fmt)

    def clear(self):
        if self.path.exists():
            with closing(self._open()) as conn, conn:
                conn.execute("DELETE FROM votes")
                conn.execute("DELETE FROM section_votes")
                conn.execute("DELETE FROM easy_votes")
                conn.execute("DELETE FROM easy_section_votes")
                conn.execute("DELETE FROM easy_voice_votes")

    def summary(self, fmt: str, adaptive=None) -> str:
        counts = self.counts(fmt)
        n = sum(counts.values())
        if not n:
            return f"Noch keine adaptiven Blindbewertungen für {fmt.upper()}."
        parts = [f"{n} verschiedene Ausgangsdateien ({fmt.upper()}):",
                 f"Original {counts[0]}, bearbeitet {sum(v for k, v in counts.items() if k not in (0, None))}, "
                 f"keine Präferenz {counts[None]}."]
        if n < MIN_SONGS:
            parts.append("Noch keine persönliche Empfehlung (mindestens 3 verschiedene Dateien).")
        else:
            # Unentschiedene zählen zum Nenner. Keine Empfehlung aus einer
            # relativen Mehrheit, keine Warnungen überstimmen.
            winners = [k for k, v in counts.items() if k is not None and v * 3 >= n * 2]
            if winners == [0]:
                parts.append("Persönlicher Hörhinweis: Original bevorzugt erneut gegenhören.")
            elif len(winners) == 1:
                p = winners[0]
                if adaptive is None:
                    parts.append(f"{preference_label(p)} wurde in mindestens zwei Dritteln der Tests gewählt.")
                elif any(profile_token(c) == p and c.status == "Messbar wirksamer Hörkandidat"
                       for c in adaptive.candidates):
                    parts.append(f"Persönlicher Hörhinweis: {preference_label(p)} häufiger gewählt, hier messbar unauffällig. Erneut hören.")
                else:
                    parts.append("Häufig gewählte Stärke bzw. Bandkombination ist hier nicht als schonender Kandidat bestätigt.")
            else:
                parts.append("Keine eindeutige übertragbare Stärke.")
        parts.append("Keine automatische Änderung oder Qualitätsgarantie.")
        return " ".join(parts)
