"""Local quality regression harness; no playback, training or persistent audio export."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import tempfile
import time

import numpy as np

from . import __version__
from .batch import compact_result
from .adaptive import BASELINE, PEAK_ONLY
from .character import classify, preference_character
from .comparison import ORIGINAL, file_digest
from .easy import render_easy
from .engine import EngineError, Cancelled
from .match import encode_wav


def synthetic_sources(folder):
    """Deterministic signal proxies, not music or genre examples."""
    rate = 48000
    t = np.arange(rate*36)/rate
    def tone(freq):
        return np.sin(2*np.pi*freq*t)
    def write(name,left,right=None):
        path = Path(folder)/(name+".wav")
        encode_wav(np.stack((left,left if right is None else right),axis=1).astype(np.float32),str(path),rate)
        return path
    # Clean, stable rhythmic envelope without local excess. A high level of
    # rhythmic bass alone is not a defect.
    pulse = np.exp(-(np.minimum(t%.5,.5-t%.5)/.045)**2)
    kick = .45*pulse*tone(90)
    yield write("rhythmic-120",kick+.09*tone(440),kick+.09*tone(550)), "rhythmic", "original"
    # High crest and very quiet/loud long sections create dynamic material.
    envelope = np.where((t//6)%2==0,.16,.65)
    phrase = envelope*sum(tone(220*k) for k in range(1,13))/12
    yield write("dynamic-phrases",phrase), "dynamic", "original"
    # Constant dense dark and bright signals must not be "repaired" simply
    # because their spectra differ; thresholds are local relative deviations.
    yield write("steady-dark",.16*tone(90)+.12*tone(350)), "neutral", "original"
    yield write("steady-bright",.14*tone(440)+.13*tone(7000)), "neutral", "original"
    # Identically timed deliberate treble increases: tests local, rather than
    # global, EQ behavior. The WAV positive control expects a candidate.
    local = ((t>=7)&(t<10))|((t>=25)&(t<28))
    yield write("local-highs",.14*tone(1000)+(.006+.09*local)*tone(7000)), "neutral", "suggested"
    # Near-full-scale input: only a peak candidate or original, no invented EQ.
    yield write("peak-protection",.99*tone(440)), "neutral", "suggested"
    # Missing usable signal must never lead to a proposed export.
    yield write("silence",np.zeros_like(t)), "neutral", "original"


def audit_candidates(adaptive):
    """Expose already measured decisions, including rejected corrections."""
    pv = adaptive.comparison
    rows = []
    for c in adaptive.candidates:
        report = pv.full_reports.get(c.name)
        rows.append(dict(name=c.name, status=c.status, intensity=c.intensity,
                         kind="format_reference" if c.name==BASELINE else
                              "peak_only" if c.name==PEAK_ONLY else "eq",
                         details=list(c.details),
                         windows=[dict(band=key,start=a,end=b,
                                       strength=c.window_strengths.get((key,a,b),0),
                                       delta_db=check.delta,
                                       confirmed=(key,a,b) in c.eligible_windows,
                                       warnings=list(check.warnings))
                                  for (key,a,b),check in sorted(c.window_checks.items())],
                         full_report=report.json_data() if report else None,
                         full_report_error=pv.full_report_errors.get(c.name)))
    return rows


def evaluate_file(path, fmt="wav", expected_character=None, expected_status=None, progress=None):
    """Render the actual automatic workflow, audit and save only into temporary space."""
    path = Path(path).resolve()
    started = time.monotonic()
    before = file_digest(path)
    result = render_easy(str(path),fmt,progress=progress)
    item = None
    try:
        diagnostic = result.adaptive.diagnosis
        character = classify(diagnostic)
        suggestion = result.suggestion
        candidate = next((c for c in result.adaptive.candidates if c.name==suggestion),None)
        pv = result.comparison
        source_level = pv.full_analyses.get(ORIGINAL)
        master_level = pv.full_analyses.get(suggestion)
        strengths = tuple(candidate.window_strengths.values()) if candidate else ()
        row = dict(file=path.name,format=fmt,character=character.profile,
                   learning_group=preference_character(diagnostic),
                   pulse_per_minute=character.pulse.per_minute if character.pulse else None,
                   seconds=diagnostic.seconds,crest_db=diagnostic.crest_db,
                   expected_character=expected_character,expected_status=expected_status,
                   original_level=asdict(source_level) if source_level else None,
                   master_level=asdict(master_level) if master_level else None,
                   suggestion=suggestion,windows=len(strengths),maximum_strength=max(strengths,default=0),
                   reasons=result.message,
                   candidates=audit_candidates(result.adaptive))
        item = compact_result(result)
        result = None
        row.update(status=item.status,final_check_passed=item.final_check.passed if item.final_check else None,
                   issues=list(item.final_check.issues) if item.final_check else [],
                   final_check_metrics=list(item.final_check.metrics) if item.final_check else [],
                   review_sections=len(item.review_sections),
                   export_verified=None)
        failures=[]
        if expected_character and character.profile!=expected_character:
            failures.append(f"Erwarteter Klangcharakter: {expected_character}")
        if expected_status and item.status!=expected_status:
            failures.append(f"Erwarteter Status: {expected_status}")
        if expected_status=="suggested":
            # Synthetic positive controls, not rules for user-supplied filenames.
            if path.stem=="peak-protection" and suggestion!=PEAK_ONLY:
                failures.append("Reiner Pegelschutz erwartet")
            if path.stem=="local-highs" and (row["windows"]!=2 or suggestion==PEAK_ONLY):
                failures.append("Zwei gezielte Höhenkorrekturen erwartet")
        if suggestion and candidate is None:
            failures.append("Vorschlag nicht zu einem Kandidaten zugeordnet")
        if row["maximum_strength"] > character.maximum(20):
            failures.append("Intensitätsgrenze überschritten")
        if item.can_save:
            with tempfile.TemporaryDirectory(prefix="klangschmiede-benchmark-export-") as target:
                exported=item.save(target)
                row["export_verified"]=file_digest(exported)==item.master_digest
                if not row["export_verified"]:
                    failures.append("Export-Prüfsumme inkorrekt")
                if not row["final_check_passed"]:
                    failures.append("Export trotz nicht bestandener Abschlusskontrolle")
        elif item.status=="suggested":
            failures.append("Vorschlag nicht speicherbar")
        row["original_unchanged"]=file_digest(path)==before
        if not row["original_unchanged"]:
            failures.append("Original verändert")
        row["failures"]=failures
        row["elapsed_seconds"]=round(time.monotonic()-started,2)
        return row
    finally:
        if item is not None:
            item.cleanup()
        elif result is not None:
            result.cleanup()


def main(argv=None):
    parser=argparse.ArgumentParser(description="Lokaler Automatik-Benchmark (ohne dauerhaftes Audioexportieren).")
    parser.add_argument("files",nargs="*",type=Path)
    parser.add_argument("--synthetic",action="store_true",help="Reproduzierbare Testsignale einschließen")
    parser.add_argument("--format",choices=("wav","wav16","flac","mp3"),default="wav")
    args=parser.parse_args(argv)
    if not args.files and not args.synthetic:
        parser.error("Mindestens eine Audiodatei oder --synthetic erforderlich.")
    rows=[]
    def run(path,expected_character=None,expected_status=None):
        print(f"Prüfe {path.name} ({args.format}) …",file=sys.stderr,flush=True)
        try:
            row=evaluate_file(path,args.format,expected_character,expected_status)
        except (Cancelled,KeyboardInterrupt):
            raise
        except (EngineError,OSError,ValueError,MemoryError) as exc:
            row=dict(file=path.name,format=args.format,status="error",failures=[str(exc)])
        rows.append(row)
        print(f"  {row['status']}: {row.get('character','–')} / {row.get('suggestion') or 'kein Master'} / {row['failures'] or 'OK'}",file=sys.stderr,flush=True)
    with tempfile.TemporaryDirectory(prefix="klangschmiede-benchmark-") as folder:
        if args.synthetic:
            for path,character,status in synthetic_sources(folder):
                # Different codecs may introduce additional peak/format effects;
                # the original-only expectation is specific to lossless WAV.
                run(path,character,status if args.format=="wav" else None)
        for path in args.files:
            run(path)
    print(json.dumps(dict(version=__version__,format=args.format,results=rows),ensure_ascii=False,indent=2,allow_nan=False))
    return int(any(row["failures"] for row in rows))


if __name__=="__main__":
    raise SystemExit(main())
