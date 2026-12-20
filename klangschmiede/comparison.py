"""Vergleich vollständiger Master auf derselben Original-Zeitachse."""
from __future__ import annotations

import os
import hashlib
import re
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from .engine import (Analysis, Settings, Cancelled, EngineError, FORMAT_ARGS, analyze, duration,
                     ffmpeg_bin, master_file, _run, _cancelled)

from .quality import QualityReport, compare_signatures, signature

ORIGINAL = "A Original"


@dataclass
class Comparison:
    source: str
    clips: dict[str, Path]
    exports: dict[str, Path]
    analyses: dict[str, Analysis]
    full_analyses: dict[str, Analysis]
    gains: dict[str, float]
    matched: bool
    format: str
    source_start: float
    seconds: float
    folder: str
    reports: dict[str, QualityReport] = field(default_factory=dict)
    report_errors: dict[str, str] = field(default_factory=dict)
    full_reports: dict[str, QualityReport] = field(default_factory=dict)
    full_report_errors: dict[str, str] = field(default_factory=dict)
    source_identity: tuple[int, int, int, int] | None = None
    render_settings: dict[str, Settings] = field(default_factory=dict)
    offsets: dict[str, float] = field(default_factory=dict)
    source_seconds: float | None = None
    export_seconds: dict[str, float] = field(default_factory=dict)
    export_identities: dict[str, tuple[int,int,int,int]] = field(default_factory=dict)

    @property
    def original(self) -> Path:
        return self.clips[ORIGINAL]

    @property
    def master(self) -> Path:
        return self.clips[next(iter(self.exports))]

    def cleanup(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def source_identity(path: str) -> tuple[int, int, int, int]:
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def original_preview(src: str, fmt: str, full_analysis: Analysis, identity,
                     start_fraction: float = 0.4, seconds: float = 30) -> Comparison:
    """Only decode an original listening clip; no master or format conversion."""
    if fmt not in FORMAT_ARGS or seconds <= 0:
        raise EngineError("Ungültige Vergleichsauswahl.")
    if source_identity(src) != identity:
        raise EngineError("Quelldatei wurde während der Klangdiagnose verändert.")
    total = duration(src)
    if total <= 0:
        raise EngineError("Kein hörbarer Zeitbereich.")
    length = min(seconds, total)
    start = min(total-length, total*max(0., min(1., start_fraction)))
    folder = tempfile.mkdtemp(prefix="klangschmiede-original-")
    try:
        clip = Path(folder)/"original.wav"
        _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-y",
              "-ss", f"{start:.6f}", "-i", src, "-t", f"{length:.6f}",
              "-map", "0:a:0", "-c:a", "pcm_f32le", str(clip)])
        clip_analysis = analyze(str(clip))
        if source_identity(src) != identity:
            raise EngineError("Quelldatei wurde während der Klangdiagnose verändert.")
        return Comparison(src, {ORIGINAL:clip}, {}, {ORIGINAL:clip_analysis},
                          {ORIGINAL:full_analysis}, {ORIGINAL:0.}, False,
                          fmt, start, length, folder, source_identity=identity)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def render_comparison(src: str, variants: dict[str, Settings], start_fraction: float = 0.4,
                      seconds: float = 30, level_match: bool = True,
                      progress: Callable[[str, float], None] | None = None,
                      measure_full: bool = False, reuse: Comparison | None = None) -> Comparison:
    """Einmal vollständig pro Variante rendern, dann alle auf dieselbe Zeit und Lautheit abgleichen."""
    if not variants or ORIGINAL in variants or seconds <= 0:
        raise EngineError("Ungültige Vergleichsauswahl.")
    say = progress or (lambda msg, frac: None)
    fmt = next(iter(variants.values())).formats
    fmt = fmt[0] if fmt else "wav"
    if fmt not in FORMAT_ARGS:
        raise EngineError("Unbekanntes Ausgabeformat.")
    folder = tempfile.mkdtemp(prefix="klangschmiede-vergleich-")
    root = Path(folder)
    try:
        identity = source_identity(src)
        exports, offsets, lengths, identities = {}, {}, {}, {}
        if reuse is not None and (reuse.source != src or reuse.source_identity != identity
                                  or reuse.format != fmt or any(
                                      name not in variants or reuse.render_settings.get(name) != variants[name]
                                      or name not in reuse.offsets for name in reuse.exports)):
            raise EngineError("Vorhandene Vergleichsexporte passen nicht mehr zur Quelle oder Auswahl.")
        full = {ORIGINAL: reuse.full_analyses[ORIGINAL] if reuse is not None else analyze(src)}
        original_duration = duration(src)
        lo, hi = 0.0, original_duration
        for i, (name, settings) in enumerate(variants.items()):
            # Indizes statt Profilnamen als Ordnerpfad; Namen dürfen beliebige Texte sein.
            dest = root if len(variants) == 1 else root / f"variante-{i}"
            timing = {}
            def sub(msg, frac, index=i, label=name):
                say(f"{label}: {msg}", 0.72 * (index + frac) / len(variants))
            if reuse is not None and name in reuse.exports:
                old_path = reuse.exports[name]
                if name in reuse.export_identities and source_identity(old_path) != reuse.export_identities[name]:
                    raise EngineError("Vorhandener Export wurde nach der Prüfung verändert.")
                dest.mkdir(parents=True, exist_ok=True)
                path = dest / old_path.name
                # Keine neue Kodierung: vorhandenen vollständigen Export übernehmen.
                try:
                    os.link(old_path, path)
                except OSError:
                    shutil.copy2(old_path, path)
                offset = reuse.offsets[name]
                sub("Vorhandener Export übernommen", 1.0)
            else:
                result = master_file(src, str(dest), replace(settings, formats=(fmt,),
                                     instrumental=False, export_stems=False), sub, timing=timing)
                path = result[fmt]
                offset = timing.get("source_start", 0.0)
            exports[name] = path
            offsets[name] = offset
            lo = max(lo, offset)
            identities[name] = source_identity(path)
            lengths[name] = duration(str(path))
            hi = min(hi, offset + lengths[name])
            full[name] = (reuse.full_analyses[name] if reuse is not None and name in reuse.exports
                          else analyze(str(path)))
        available = hi - lo
        if available <= 0:
            raise EngineError("Die Varianten haben keinen gemeinsamen hörbaren Zeitbereich.")
        length = min(seconds, available)
        start = lo + max(0.0, min(available - length, available * max(0.0, min(1.0, start_fraction))))
        clips, analyses = {}, {}
        sources = {ORIGINAL: Path(src), **exports}
        for i, (name, path) in enumerate(sources.items()):
            say(f"Ausschnitt: {name}", 0.74 + 0.15 * i / len(sources))
            clip = root / f"clip-{i}.wav"
            _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-y",
                  "-ss", f"{start - offsets.get(name, 0):.6f}", "-i", str(path),
                  "-t", f"{length:.6f}", "-map", "0:a:0", "-c:a", "pcm_f32le", str(clip)])
            clips[name] = clip
            analyses[name] = analyze(str(clip))
        # Klangmessungen vor der A/B-Pegelangleichung und für alle
        # Varianten auf exakt dem gleichen bereits ausgeschnittenen Zeitraum.
        reports, report_errors = {}, {}
        try:
            original_signature = signature(str(clips[ORIGINAL]))
            for name, settings in variants.items():
                say(f"Qualitätsanalyse: {name}", 0.9)
                try:
                    reports[name] = compare_signatures(
                        original_signature, signature(str(clips[name])),
                        analyses[ORIGINAL], analyses[name],
                        intensity=0 if settings.bypass else settings.intensity,
                        true_peak_target=settings.true_peak,
                        other_processing=(settings.stems or settings.fade_out > 0
                                          or not settings.preserve_level or fmt == "mp3"))
                except Cancelled:
                    raise
                except (EngineError, ValueError, MemoryError) as e:
                    report_errors[name] = str(e)
        except Cancelled:
            raise
        except (EngineError, ValueError, MemoryError) as e:
            report_errors = dict.fromkeys(variants, str(e))
        full_reports, full_errors = {}, {}
        if measure_full:
            try:
                original_full = signature(src, start=lo, seconds=available)
                for name, settings in variants.items():
                    say(f"Gesamtsong-Analyse: {name}", 0.92)
                    try:
                        full_reports[name] = compare_signatures(
                            original_full,
                            signature(str(exports[name]), start=lo-offsets[name], seconds=available),
                            full[ORIGINAL], full[name],
                            intensity=0 if settings.bypass else settings.intensity,
                            true_peak_target=settings.true_peak,
                            other_processing=fmt == "mp3" or not settings.preserve_level)
                    except Cancelled:
                        raise
                    except (EngineError, ValueError, MemoryError) as e:
                        full_errors[name] = str(e)
            except Cancelled:
                raise
            except (EngineError, ValueError, MemoryError) as e:
                full_errors = dict.fromkeys(variants, str(e))
        # Stille ist nicht sinnvoll in LUFS angleichbar. Nie einen leisen Vergleich
        # durch künstliche Anhebung oder einen Limiter verändern.
        matched = level_match and all(a.lufs > -70 for a in analyses.values())
        gains = dict.fromkeys(clips, 0.0)
        if matched:
            peak_ceiling = min(-1.0, *(s.true_peak for s in variants.values()))
            common = min(min(a.lufs, a.lufs + peak_ceiling - a.true_peak)
                         for a in analyses.values())
            for i, (name, clip) in enumerate(list(clips.items())):
                gain = min(0.0, common - analyses[name].lufs)
                gains[name] = gain
                if abs(gain) > 0.005:
                    adjusted = root / f"level-{i}.wav"
                    _run([ffmpeg_bin(), "-hide_banner", "-nostats", "-y", "-i", str(clip),
                          "-af", f"volume={gain:.4f}dB", "-c:a", "pcm_f32le", str(adjusted)])
                    clips[name] = adjusted
        if identity != source_identity(src):
            raise EngineError("Quelldatei wurde während des Vergleichs verändert.")
        if any(source_identity(path) != identities[name] for name,path in exports.items()):
            raise EngineError("Export wurde während der Messung verändert.")
        say("Vergleich bereit", 1.0)
        return Comparison(src, clips, exports, analyses, full, gains, matched,
                          fmt, start, length, folder, reports, report_errors, full_reports, full_errors, identity, dict(variants), offsets, original_duration, lengths, identities)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def file_digest(path, destination=None) -> str:
    """Hash the exact bytes; optionally copy to an unpublished temporary file."""
    digest = hashlib.sha256()
    with open(path,"rb") as stream:
        while True:
            if _cancelled():
                raise Cancelled("Speichern/Dateiprüfung abgebrochen.")
            chunk = stream.read(1024*1024)
            if not chunk:
                break
            digest.update(chunk)
            if destination is not None:
                destination.write(chunk)
    return digest.hexdigest()


class IntegrityError(EngineError):
    """The checked source or export no longer matches the verified bytes."""


def save_variant(comparison: Comparison, name: str, out_dir: str, *,
                 expected_digest: str | None = None, expected_source_digest: str | None = None) -> Path:
    """Kopiert exakt den vollständigen gehörten Export, ohne vorhandene Dateien zu ersetzen."""
    if name not in comparison.exports:
        raise EngineError("Keine Mastering-Variante ausgewählt.")
    src = comparison.exports[name]
    if expected_digest is not None:
        if expected_source_digest is None or source_identity(comparison.source) != comparison.source_identity or file_digest(comparison.source) != expected_source_digest:
            raise IntegrityError("Original wurde verändert. Bitte erneut prüfen.")
    folder = Path(out_dir) / "vergleich"
    folder.mkdir(parents=True, exist_ok=True)
    label = re.sub(r"[^\w.-]+", "_", name).strip("._") or "Variante"
    base = f"{Path(comparison.source).stem}_{label}_klangschmiede"
    fd, temp = tempfile.mkstemp(prefix=".vergleich-", suffix=src.suffix, dir=folder)
    os.close(fd)
    partial = Path(temp)
    try:
        if expected_digest is None:
            shutil.copy2(src, partial)
        else:
            with partial.open("wb") as stream:
                actual = file_digest(src,stream)
            if actual != expected_digest:
                raise IntegrityError("Geprüfter Master wurde verändert. Kein Export gespeichert.")
            shutil.copystat(src,partial)
            if file_digest(partial) != expected_digest:
                raise IntegrityError("Zieldatei stimmt nicht mit geprüftem Master überein.")
            if source_identity(comparison.source) != comparison.source_identity:
                raise IntegrityError("Original wurde während des Speicherns verändert.")
            if _cancelled():
                raise Cancelled("Speichern abgebrochen.")
        # Hardlink aus derselben Zielpartition: atomar und niemals überschreiben.
        for n in range(1, 10000):
            suffix = "" if n == 1 else f"_{n}"
            dest = folder / f"{base}{suffix}{src.suffix}"
            try:
                if expected_digest is not None and _cancelled():
                    raise Cancelled("Speichern abgebrochen.")
                os.link(partial, dest)
                return dest
            except FileExistsError:
                continue
        raise EngineError("Kein freier Name für die Vergleichsdatei.")
    finally:
        partial.unlink(missing_ok=True)
