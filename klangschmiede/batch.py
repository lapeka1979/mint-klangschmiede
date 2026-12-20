"""Sequential beginner review queue, with bounded temporary exports per song."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
import shutil
import tempfile
import math
import time

from .comparison import Comparison, ORIGINAL, save_variant, source_identity
from .easy import render_easy
from .personal import ListeningVote
from .adaptive import BASELINE
from .section import Section, sections, prepare_section_from_comparison
from .character import preference_character
from .engine import AUDIO_EXT, Cancelled, EngineError, _cancelled


def unique_sources(paths):
    """Preserve selection order; skip duplicate paths and hard links."""
    seen, result = set(), []
    for path in paths:
        if not path or Path(path).suffix.lower() not in AUDIO_EXT:
            continue
        p = Path(path).expanduser().absolute()
        try:
            stat = p.stat()
            key = (stat.st_dev,stat.st_ino)
        except OSError:
            key = str(p)
        if key not in seen:
            seen.add(key)
            result.append(str(p))
    return result


@dataclass
class BatchItem:
    source: str
    status: str = "waiting"
    message: str = "Noch nicht geprüft."
    comparison: Comparison | None = None
    suggestion: str | None = None
    ai_note: str = ""
    saved_path: Path | None = None
    save_error: str = ""
    quality_note: str = ""
    listening_vote: ListeningVote | None = None
    rating: str = ""
    review_sections: tuple[Section, ...] = ()
    review_character: str | None = None
    section_ratings: dict[Section, str] = field(default_factory=dict)

    def prepare_section(self, section, shuffle=None):
        if not self.comparison or section not in self.review_sections:
            raise EngineError("Kein bestätigter Klangabschnitt verfügbar.")
        return prepare_section_from_comparison(self.comparison,self.suggestion,section,shuffle)

    def rate_section(self, store, preview, winner):
        if (not self.comparison or preview.section not in self.review_sections
                or not preview.session.voted or winner != preview.session.winner
                or set(preview.session.names) != {BASELINE,self.suggestion}
                or source_identity(self.source) != self.comparison.source_identity):
            raise EngineError("Abschnitt oder Quelldatei verändert; Urteil nicht gespeichert.")
        choice = "Gleich gut" if winner is None else ("Original" if winner == BASELINE else "Vorschlag")
        saved = bool(self.review_character and store.record_easy_section(preview,winner,self.review_character))
        self.section_ratings[preview.section] = choice
        return saved

    @property
    def can_save(self):
        return self.status == "suggested" and self.comparison is not None and self.suggestion is not None

    @property
    def label(self):
        status = {"waiting":"Nicht geprüft", "suggested":"Vorschlag", "original":"Original behalten",
                  "error":"Fehler", "saved":"Gespeichert", "declined":"Original gewählt"}[self.status]
        if self.save_error:
            status = "Speicherfehler – erneut versuchen"
        return f"{Path(self.source).name} · {status}"

    def cleanup(self):
        if self.comparison:
            self.comparison.cleanup()
            self.comparison = None
        self.review_sections = ()

    def decline(self):
        if self.can_save:
            self.cleanup()
            self.status = "declined"
            self.message = "Original gewählt. Kein Master gespeichert."
            self.save_error = ""

    def save(self,out_dir=None):
        if not self.can_save:
            raise EngineError("Kein noch nicht gespeicherter Vorschlag.")
        try:
            if source_identity(self.source)!=self.comparison.source_identity:
                raise EngineError("Quelldatei verändert. Bitte erneut prüfen.")
            target = out_dir or str(Path(self.source).parent/"klangschmiede")
            self.saved_path = save_variant(self.comparison,self.suggestion,target)
            self.status = "saved"
            self.save_error = ""
            return self.saved_path
        except (EngineError,OSError) as exc:
            self.save_error = str(exc)
            raise


@dataclass
class BatchResult:
    items: list[BatchItem] = field(default_factory=list)
    cancelled: bool = False

    def cleanup(self):
        for item in self.items:
            item.cleanup()

    def summary(self):
        counts = {status:sum(i.status==status for i in self.items) for status in
                  ("suggested","original","declined","saved","error","waiting")}
        return (f"Songs: {len(self.items)} · Vorschläge: {counts['suggested']} · "
                f"Originale: {counts['original']+counts['declined']} · Gespeichert: {counts['saved']} · "
                f"Fehler: {counts['error']} · Nicht geprüft: {counts['waiting']}")


def compact_result(result):
    """Retain two clips, the confirmed master and, for EQ review, its format reference."""
    pv = result.comparison
    name = result.suggestion
    names = [ORIGINAL]+([name] if name else [])
    adaptive = getattr(result,"adaptive",None)
    review = tuple(sections(adaptive,name)) if name and pv.matched and BASELINE in pv.exports else ()
    character = preference_character(getattr(adaptive,"diagnosis",None)) if review else None
    folder = Path(tempfile.mkdtemp(prefix="klangschmiede-stapel-"))
    try:
        root = Path(pv.folder).resolve()
        def owned(path):
            path = Path(path)
            if not path.resolve().is_relative_to(root):
                raise EngineError("Vergleichspfad liegt außerhalb des temporären Ordners.")
            return path
        clips, exports = {}, {}
        for i,k in enumerate(names):
            src = owned(pv.clips[k])
            dest = folder/f"clip-{i}{src.suffix}"
            shutil.move(str(src),dest)
            clips[k] = dest
        if name:
            src = owned(pv.exports[name])
            dest = folder/f"master{src.suffix}"
            # Comparisons normally have distinct clip and master paths; if
            # an export aliases a clip, preserve the exact bytes here too.
            if not src.exists():
                alias = next((clips[k] for k in names if Path(pv.clips[k])==src),None)
                if alias is None:
                    raise EngineError("Geprüfter Voll-Export fehlt.")
                shutil.copy2(alias,dest)
            else:
                shutil.move(str(src),dest)
            exports[name] = dest
        if review:
            src = owned(pv.exports[BASELINE])
            dest = folder/f"reference{src.suffix}"
            if src.exists():
                shutil.move(str(src),dest)
            else:
                alias = next((clips[k] for k in names if Path(pv.clips[k])==src),None)
                if Path(pv.exports[name])==src:
                    alias = exports[name]
                if alias is None:
                    raise EngineError("Geprüfte Formatreferenz fehlt.")
                shutil.copy2(alias,dest)
            exports[BASELINE] = dest
        compact = replace(pv,folder=str(folder),clips=clips,exports=exports)
        return BatchItem(pv.source,"suggested" if name else "original",result.message,compact,name,result.ai_note,quality_note=getattr(result,"quality_note",""),
                         listening_vote=getattr(result,"listening_vote",None),review_sections=review,review_character=character)
    except BaseException:
        shutil.rmtree(folder,ignore_errors=True)
        raise
    finally:
        result.cleanup()


def render_batch(sources,fmt="wav",use_ai=False,progress=None,preferences=None,learn=True):
    """One song at a time; errors isolated; cancellation retains completed rows."""
    say = progress or (lambda m,f:None)
    items = [BatchItem(src) for src in unique_sources(sources)]
    batch = BatchResult(items)
    total = len(items)
    if not total:
        raise EngineError("Keine Audiodateien ausgewählt.")
    completed_times = []
    try:
        for i,item in enumerate(items):
            if _cancelled():
                batch.cancelled = True
                break
            last = 0.
            started = time.monotonic()
            def report(msg,f):
                nonlocal last
                last = max(last,min(1.,max(0.,f)))
                suffix = ""
                if completed_times and i+last < total:
                    average = sum(completed_times)/len(completed_times)
                    estimate = average*(total-i-1)
                    if last < 1.:
                        estimate += max(0., average-(time.monotonic()-started))
                    if estimate > 0:
                        suffix = f" · noch ca. {max(1,math.ceil(estimate/60))} Min."
                say(f"{i+1}/{total} · {Path(item.source).name}: {msg}{suffix}",(i+last)/total)
            report("wird geprüft",0.)
            try:
                result = (render_easy(item.source,fmt,use_ai,report,preferences=preferences,learn=learn)
                          if preferences is not None else render_easy(item.source,fmt,use_ai,report))
                if _cancelled():
                    result.cleanup()
                    raise Cancelled("Abgebrochen")
                items[i] = compact_result(result)
            except Cancelled:
                batch.cancelled = True
                break
            except (EngineError,OSError,ValueError,MemoryError) as exc:
                item.status = "error"
                item.message = f"Klangprüfung fehlgeschlagen: {exc}"
            report("fertig",1.)
            if items[i].status in ("suggested","original"):
                completed_times.append(time.monotonic()-started)
        return batch
    except BaseException:
        batch.cleanup()
        raise


def save_suggestions(batch,out_dir=None,progress=None):
    """Explicit bulk accept; never save skipped, rejected or failed rows."""
    say = progress or (lambda m,f:None)
    work = [item for item in batch.items if item.can_save]
    for i,item in enumerate(work):
        if _cancelled():
            break
        say(f"Speichern {i+1}/{len(work)} · {Path(item.source).name}",i/len(work))
        try:
            item.save(out_dir)
        except (EngineError,OSError):
            pass  # per-row error is visible and retryable
        say(f"Speichern {i+1}/{len(work)} abgeschlossen",(i+1)/len(work))
