"""Conservative local preference ranking; no model, audio upload or new effects."""
from __future__ import annotations

from dataclasses import dataclass
from .adaptive import PEAK_ONLY, BASELINE
from .section import sections
from .blind import MIN_SONGS, profile_token, preview_covers_window_strengths
from .comparison import ORIGINAL, source_identity
from .engine import EngineError
from .character import preference_character, PREFERENCE_CHARACTER_LABELS

CONFIRMED = "Messbar wirksamer Hörkandidat"


@dataclass(frozen=True)
class ListeningVote:
    song_hash: str
    format: str
    profile: str
    suggestion: str
    source_identity: tuple
    character: str = "unclassified"


def technically_eligible(result, candidate):
    p = result.comparison
    return (candidate.status == CONFIRMED and bool(candidate.window_strengths)
            and set(candidate.window_strengths) == candidate.eligible_windows
            and p.matched and p.seconds >= 1 and candidate.name in p.exports
            and candidate.name in p.clips and ORIGINAL in p.clips)

def eligible(result, candidate):
    return technically_eligible(result,candidate) and preview_covers_window_strengths(result.comparison,candidate.window_strengths)

def section_eligible(result, candidate):
    # Transfer section judgments only to plans whose every independent group
    # has the same exact EQ profile. Never extrapolate a mixed profile.
    if not technically_eligible(result,candidate) or BASELINE not in result.comparison.exports:
        return False
    groups = sections(result,candidate.name)
    return bool(groups) and all(g.profile == profile_token(candidate) for g in groups)


def vote_context(result, suggestion, digest):
    character = preference_character(getattr(result,"diagnosis",None))
    if not digest or not suggestion or character is None:
        return None
    c = next((c for c in result.candidates if c.name==suggestion),None)
    if c is None or not eligible(result,c):
        return None
    return ListeningVote(digest,result.comparison.format,profile_token(c),suggestion,
                         result.comparison.source_identity,character)


def record_vote(store, vote, source, choice):
    if vote is None or choice not in ("original","proposal","equal"):
        raise EngineError("Keine gültige A/B-Bewertung verfügbar.")
    if source_identity(source) != vote.source_identity:
        raise EngineError("Quelldatei verändert; Hörbewertung nicht gespeichert.")
    store.record_easy(vote.song_hash,vote.format,vote.profile,choice,vote.character)


def apply_preferences(result, store, digest):
    """Only choose an already confirmed subset with no increased window strength.

    Require three different files, at least two thirds agreeing. No opinion
    on a profile not actually heard. Exclude the current input hash.
    """
    default = next((c for c in result.candidates if c.name==result.recommended),None)
    if default is None or not (eligible(result,default) or section_eligible(result,default)):
        return ""
    character = preference_character(getattr(result,"diagnosis",None))
    if character is None:
        return "Klangcharakter nicht ausreichend messbar; kein persönliches Hörprofil angewendet."
    label = PREFERENCE_CHARACTER_LABELS[character]
    fmt = result.comparison.format
    evidence = store.easy_counts(fmt,exclude=digest,character=character)
    whole_evidence = store.easy_counts(fmt,exclude=digest,character=character,include_sections=False)
    voice_evidence = store.voice_counts(fmt,exclude=digest,character=character)
    def voice_veto(c):
        # Only exact independent section profiles transfer. A preference for
        # a processed voice never increases correction strength.
        votes = voice_evidence.get(profile_token(c),{}) if section_eligible(result,c) else {}
        n = sum(votes.values())
        return n >= MIN_SONGS and votes.get("original",0)*3 >= 2*n
    def preference(c):
        if voice_veto(c):
            return -1
        token = profile_token(c)
        votes = (evidence if section_eligible(result,c) else whole_evidence).get(token,{})
        n = sum(votes.values())
        if n >= MIN_SONGS:
            if votes.get("original",0)*3 >= 2*n:
                return -1
            if votes.get("proposal",0)*3 >= 2*n:
                return 1
        return 0
    safe = [c for c in result.candidates if (eligible(result,c) or section_eligible(result,c))
            and all(w in default.window_strengths and p<=default.window_strengths[w]
                    for w,p in c.window_strengths.items())]
    initial = preference(default)
    positive = [c for c in safe if preference(c)==1]
    if initial == 1:
        return f"Dein Hörprofil ({label}) bestätigt den technisch geprüften Vorschlag."
    if positive:
        chosen = min(positive,key=lambda c:(-len(c.window_strengths),sum(c.window_strengths.values()),c.name))
    elif initial == -1:
        others = [c for c in safe if preference(c)>=0]
        chosen = min(others,key=lambda c:(-len(c.window_strengths),sum(c.window_strengths.values()),c.name)) if others else None
    else:
        return f"Hörprofil ({label}): noch keine eindeutige Präferenz für einen passenden Vorschlag."
    if chosen:
        result.recommended = chosen.name
    else:
        result.recommended = PEAK_ONLY if any(c.name==PEAK_ONLY and c.status=="Kandidat für Pegelschutz"
                                                for c in result.candidates) else None
    vocal_note = " Gesangsschutz aus Blindhörurteilen: Format-Referenz häufiger natürlicher bewertet." if voice_veto(default) else ""
    result.reason = (f"Persönliches Hörprofil ({label}): bereits geprüfte schonendere Alternative gewählt."
                     if chosen else f"Persönliches Hörprofil ({label}): diese Korrektur häufiger abgelehnt; Pegelschutz oder Original bevorzugt.")
    result.reason += vocal_note
    return result.reason
