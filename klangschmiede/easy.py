"""Conservative one-button analysis; optional local AI is diagnostic only."""
from __future__ import annotations

from dataclasses import dataclass
import math
import tempfile

import numpy as np

from . import diagnostics, stems
from .adaptive import AdaptiveResult, PEAK_ONLY, render_adaptive
from .blind import LEVEL_TOLERANCE
from .comparison import ORIGINAL, source_identity
from .engine import Cancelled, EngineError, analyze, native_channels, _cancelled
from .match import decode
from .listening import beginner_report

EASY_MAXIMUM = 20


@dataclass(frozen=True)
class StemDiagnosis:
    vocals: diagnostics.Diagnosis
    backing: diagnostics.Diagnosis
    residual_db: float

    def text(self, original: diagnostics.Diagnosis | None = None):
        """Compare like-for-like events in the original and separated tracks.

        Absence of a matching hint is not evidence that a source is clean.
        Demucs can distribute a sound between tracks or introduce artifacts.
        """
        lines = ["Lokale KI: Gesang und Begleitung getrennt untersucht."]
        if original is None or not original.short_supported:
            lines.append("Kurze Höhenmuster im Original nicht zuverlässig messbar.")
        elif not original.hints:
            lines.append("Im Original keine kurzen Höhenmuster nach der Messschwelle erkannt.")
        elif not self.vocals.short_supported or not self.backing.short_supported:
            lines.append("Zu wenig messbares Signal in mindestens einer KI-Spur; keine Zuordnung.")
        else:
            labels = {"vocals": "Nur in der Gesangsspur wiedergefunden",
                      "backing": "Nur in der Begleitung wiedergefunden",
                      "both": "In beiden Spuren wiedergefunden",
                      "neither": "In keiner Spur eindeutig wiedergefunden"}
            kinds = {"broad_high": "helle Impulse", "tonal_high": "schmale helle Töne"}
            groups = {key: [] for key in labels}
            for event in sorted(original.hints, key=lambda h: h.start):
                if event.kind not in kinds or event.end <= event.start:
                    continue
                def matches(report):
                    # Same spectral pattern and at least half the original
                    # event, not just a neighbouring drum hit.
                    return any(h.kind == event.kind and
                               min(event.end, h.end)-max(event.start, h.start)
                               >= .5*(event.end-event.start)-1e-6
                               for h in report.hints)
                v, b = matches(self.vocals), matches(self.backing)
                key = "both" if v and b else "vocals" if v else "backing" if b else "neither"
                groups[key].append(event)
            for key, events in groups.items():
                if events:
                    examples = []
                    for h in events:
                        if not examples or h.start-examples[-1].start >= 1:
                            examples.append(h)
                        if len(examples) == 3:
                            break
                    def timestamp(t):
                        minutes, tenths = divmod(round(t*10), 600)
                        return f"{minutes}:{tenths//10:02d},{tenths%10}"
                    times = ", ".join(f"{timestamp(h.start)} ({kinds[h.kind]})" for h in examples)
                    lines.append(f"{labels[key]}: {len(events)}; z. B. {times}.")
        lines.append("Hörhinweise, keine bestätigten Fehler oder eindeutige Ursachen. "
                     "KI-Spuren können Übersprechen oder Trennartefakte enthalten. "
                     "Eine fehlende Übereinstimmung bedeutet nicht, dass die Spur fehlerfrei ist. "
                     "Die KI-Spuren werden nicht in den Master gemischt.")
        return "\n\n".join(lines)


def inspect_stems(src, progress=None):
    """Use the existing four-stem model, sum backing without gain or filters."""
    say = progress or (lambda m,f: None)
    if native_channels(src) not in (1,2):
        raise EngineError("KI-Spurdiagnose unterstützt Mono- und Stereo-Dateien.")
    identity = source_identity(src)
    with tempfile.TemporaryDirectory(prefix="klangschmiede-ki-diagnose-") as folder:
        files = stems.separate(src,folder,lambda m,f:say(m,.75*f))
        say("KI-Spuren werden geprüft",.76)
        sr = 44100
        source = decode(src,sr)
        vocals = decode(str(files["vocals"]),sr)
        backing = np.zeros_like(vocals)
        if abs(len(source)-len(vocals)) > round(sr*.05):
            raise EngineError("KI-Spuren passen zeitlich nicht zur Quelle.")
        for name in ("drums","bass","other"):
            if _cancelled():
                raise Cancelled("KI-Diagnose abgebrochen.")
            track = decode(str(files[name]),sr)
            if track.shape != vocals.shape:
                raise EngineError("KI-Spuren haben unterschiedliche Längen.")
            backing += track
            del track
        n = min(len(source),len(vocals))
        if n < sr or not all(np.isfinite(a).all() for a in (source,vocals,backing)):
            raise EngineError("KI-Spuren sind nicht zuverlässig messbar.")
        energy = error = 0.
        for i in range(0,n,sr):
            if _cancelled():
                raise Cancelled("KI-Diagnose abgebrochen.")
            sl = slice(i,min(n,i+sr))
            original = source[sl].astype(np.float64)
            diff = original-vocals[sl]-backing[sl]
            energy += float(np.sum(original**2))
            error += float(np.sum(diff**2))
        residual = 10*math.log10(max(error,1e-30)/max(energy,1e-30))
        # A low reconstruction error is necessary, never proof of clean source separation.
        if energy <= n*2*10**(-65/10) or residual > -15:
            raise EngineError("KI-Spurensumme weicht zu stark vom Original ab; Hinweise verworfen.")
        del source
        say("Gesangsspur analysieren",.80)
        vocal_report = diagnostics.inspect_samples(vocals[:n],sr)
        say("Instrumentalspuren analysieren",.90)
        backing_report = diagnostics.inspect_samples(backing[:n],sr)
        if source_identity(src)!=identity:
            raise EngineError("Quelldatei wurde bei der KI-Diagnose verändert.")
        say("KI-Diagnose fertig",1.)
        return StemDiagnosis(vocal_report,backing_report,residual)


@dataclass
class EasyResult:
    adaptive: AdaptiveResult
    suggestion: str | None
    message: str
    ai: StemDiagnosis | None = None
    ai_note: str = ""
    quality_note: str = ""

    @property
    def comparison(self):
        return self.adaptive.comparison

    def cleanup(self):
        self.adaptive.cleanup()


def choose_suggestion(adaptive):
    """Only a certified and genuinely level-matched recommendation reaches the simple UI."""
    name = adaptive.recommended
    pv = adaptive.comparison
    if name is None:
        return None,"Keine eindeutige schonende Verbesserung gefunden. Lass deinen Song unverändert."
    if not pv.matched or name not in pv.exports or name not in pv.clips or ORIGINAL not in pv.clips:
        return None,"Kein fairer Hörvergleich möglich. Behalte das Original."
    levels = [analyze(str(pv.clips[n])).lufs for n in (ORIGINAL,name)]
    if any(not math.isfinite(v) or v<=-70 for v in levels) or abs(levels[0]-levels[1])>LEVEL_TOLERANCE+1e-8:
        return None,"Hörvergleich nicht ausreichend gleich laut. Behalte das Original."
    candidate = next((c for c in adaptive.candidates if c.name==name),None)
    if name == PEAK_ONLY and candidate is not None and candidate.status=="Kandidat für Pegelschutz":
        return name,"Ich empfehle nur eine kleine Pegelabsenkung gegen zu hohe Spitzen. Der Klang selbst wird nicht gefiltert."
    if candidate is None or candidate.status!="Messbar wirksamer Hörkandidat" or not candidate.window_strengths or set(candidate.window_strengths)!=candidate.eligible_windows:
        return None,"Keine vollständig geprüfte Klangkorrektur gefunden. Behalte das Original."
    return name,f"Vorschlag: {len(candidate.window_strengths)} kurze Klangstellen sanft korrigieren. Vergleiche beide Fassungen und speichere nur, wenn dir der Vorschlag besser gefällt."


def render_easy(src, fmt="wav", use_ai=False, progress=None):
    say = progress or (lambda m,f: None)
    identity = source_identity(src)
    result = None
    try:
        finish = .70 if use_ai else .98
        result = render_adaptive(src,fmt,EASY_MAXIMUM,level_match=True,
                                 progress=lambda m,f:say(m,finish*f),fast_original=True)
        name,msg = choose_suggestion(result)
        if not result.comparison.exports:
            msg = "Vorprüfung: keine gezielte Korrektur gefunden. Kein Master erzeugt; Original behalten."
        ai, note = None,""
        if use_ai:
            try:
                ai = inspect_stems(src,lambda m,f:say(m,.70+.28*f))
                note = ai.text(getattr(result,"diagnosis",None))
            except Cancelled:
                raise
            except (EngineError,OSError,ValueError,MemoryError) as e:
                note = f"KI-Spurdiagnose nicht verfügbar: {e} Normale Klangprüfung bleibt gültig."
        if _cancelled():
            raise Cancelled("Klangprüfung abgebrochen.")
        if source_identity(src)!=identity or result.comparison.source_identity!=identity:
            raise EngineError("Quelldatei wurde verändert. Bitte erneut prüfen.")
        say("Hörvergleich bereit",1.)
        return EasyResult(result,name,msg,ai,note,beginner_report(getattr(result,"diagnosis",None)))
    except BaseException:
        if result:
            result.cleanup()
        raise
