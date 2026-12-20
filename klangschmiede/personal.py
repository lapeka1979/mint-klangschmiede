"""Conservative local preference ranking; no model, audio upload or new effects."""
from __future__ import annotations

from dataclasses import dataclass
from .adaptive import PEAK_ONLY
from .blind import MIN_SONGS, profile_token, preview_covers_window_strengths
from .comparison import ORIGINAL, source_identity
from .engine import EngineError

CONFIRMED = "Messbar wirksamer Hörkandidat"


@dataclass(frozen=True)
class ListeningVote:
    song_hash: str
    format: str
    profile: str
    suggestion: str
    source_identity: tuple


def eligible(result, candidate):
    p = result.comparison
    return (candidate.status == CONFIRMED and bool(candidate.window_strengths)
            and set(candidate.window_strengths) == candidate.eligible_windows
            and p.matched and p.seconds >= 1 and candidate.name in p.exports
            and candidate.name in p.clips and ORIGINAL in p.clips
            and preview_covers_window_strengths(p,candidate.window_strengths))


def vote_context(result, suggestion, digest):
    if not digest or not suggestion:
        return None
    c = next((c for c in result.candidates if c.name==suggestion),None)
    if c is None or not eligible(result,c):
        return None
    return ListeningVote(digest,result.comparison.format,profile_token(c),suggestion,
                         result.comparison.source_identity)


def record_vote(store, vote, source, choice):
    if vote is None or choice not in ("original","proposal","equal"):
        raise EngineError("Keine gültige A/B-Bewertung verfügbar.")
    if source_identity(source) != vote.source_identity:
        raise EngineError("Quelldatei verändert; Hörbewertung nicht gespeichert.")
    store.record_easy(vote.song_hash,vote.format,vote.profile,choice)


def apply_preferences(result, store, digest):
    """Only choose an already confirmed subset with no increased window strength.

    Require three different files, at least two thirds agreeing. No opinion
    on a profile not actually heard. Exclude the current input hash.
    """
    default = next((c for c in result.candidates if c.name==result.recommended),None)
    if default is None or not eligible(result,default):
        return ""
    fmt = result.comparison.format
    evidence = store.easy_counts(fmt,exclude=digest)
    prior = store.blind_counts_excluding(fmt,digest)
    def preference(c):
        token = profile_token(c)
        votes = evidence.get(token,{})
        n = sum(votes.values())
        if n >= MIN_SONGS:
            if votes.get("original",0)*3 >= 2*n:
                return -1
            if votes.get("proposal",0)*3 >= 2*n:
                return 1
        # Older expert blind preferences can endorse an exact profile, but
        # cannot establish rejection of a profile they may not have heard.
        total = sum(prior.values())
        if not n and total >= MIN_SONGS and prior.get(token,0)*3 >= 2*total:
            return 1
        return 0
    safe = [c for c in result.candidates if eligible(result,c)
            and all(w in default.window_strengths and p<=default.window_strengths[w]
                    for w,p in c.window_strengths.items())]
    initial = preference(default)
    positive = [c for c in safe if preference(c)==1]
    if initial == 1:
        return "Dein Hörprofil bestätigt den technisch geprüften Vorschlag."
    if positive:
        chosen = min(positive,key=lambda c:(-len(c.window_strengths),sum(c.window_strengths.values()),c.name))
    elif initial == -1:
        others = [c for c in safe if preference(c)>=0]
        chosen = min(others,key=lambda c:(-len(c.window_strengths),sum(c.window_strengths.values()),c.name)) if others else None
    else:
        return ""
    if chosen:
        result.recommended = chosen.name
    else:
        result.recommended = PEAK_ONLY if any(c.name==PEAK_ONLY and c.status=="Kandidat für Pegelschutz"
                                                for c in result.candidates) else None
    result.reason = ("Persönliches Hörprofil: bereits geprüfte schonendere Alternative gewählt."
                     if chosen else "Persönliches Hörprofil: diese Korrektur häufiger abgelehnt; Pegelschutz oder Original bevorzugt.")
    return result.reason
