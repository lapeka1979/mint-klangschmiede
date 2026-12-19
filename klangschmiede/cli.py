"""Kommandozeile: mint-klangschmiede --cli datei.mp3 [...]"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .engine import PRESETS, EngineError, analyze, master_file


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mint-klangschmiede --cli",
                                description="Suno-Songs mastern (ohne Oberfläche).")
    p.add_argument("dateien", nargs="*")
    p.add_argument("--ueberwachen", metavar="ORDNER",
                   help="Ordner überwachen und neue Songs automatisch mastern (Strg+C beendet)")
    p.add_argument("--auto", action="store_true", help="Jeden Song automatisch einstellen")
    p.add_argument("--profi", action="store_true", help="Profi-Modus: Stem-Trennung (Demucs nötig)")
    p.add_argument("--instrumental", action="store_true", help="Zusätzlich Instrumental-Version (mit --profi)")
    p.add_argument("--spuren", action="store_true", help="Spuren als WAV speichern (mit --profi)")
    p.add_argument("--trennqualitaet", choices=["schnell", "hoch"], default="schnell",
                   help="Profi-Modus: hoch = htdemucs_ft (sauberer, ca. 4x länger)")
    p.add_argument("--profi-installieren", action="store_true", help="Demucs für den Profi-Modus installieren")
    p.add_argument("--preset", default="Streaming (−14 LUFS)",
                   help="Preset-Name oder: streaming, laut, dynamisch")
    p.add_argument("--referenz", help="Referenzsong für den Klangabgleich")
    p.add_argument("--ziel", help="Ausgabeordner (Standard: Unterordner 'klangschmiede')")
    p.add_argument("--formate", default="wav,mp3", help="wav,flac,mp3")
    p.add_argument("--nur-analyse", action="store_true")
    a = p.parse_args(argv)
    if a.profi_installieren:
        from .stems import install
        try:
            install(lambda m, _: print(m), print)
            return 0
        except EngineError as e:
            print(e, file=sys.stderr)
            return 1

    short = {"streaming": 0, "laut": 1, "dynamisch": 2}
    names = list(PRESETS)
    name = names[short[a.preset]] if a.preset in short else a.preset
    if name not in PRESETS:
        p.error(f"Unbekanntes Preset: {a.preset}")
    settings = replace(PRESETS[name], formats=tuple(f.strip() for f in a.formate.split(",") if f.strip()),
                       reference=a.referenz, stems=a.profi, instrumental=a.instrumental,
                       export_stems=a.spuren, stem_quality=a.trennqualitaet)

    if a.ueberwachen:
        return watch(a.ueberwachen, settings, a.auto)
    if not a.dateien:
        p.error("Keine Dateien angegeben.")

    ok = True
    for f in a.dateien:
        try:
            print(f"{f}: vorher {analyze(f).text()}")
            if a.nur_analyse:
                continue
            out_dir = a.ziel or str(Path(f).resolve().parent / "klangschmiede")
            outs = master_file(f, out_dir, auto_settings(f, settings) if a.auto else settings,
                               lambda m, _: print("  " + m))
            for path in outs.values():
                print(f"  → {path}  ({analyze(str(path)).text()})")
        except EngineError as e:
            ok = False
            print(f"{f}: {e}", file=sys.stderr)
    return 0 if ok else 1


def auto_settings(path: str, settings):
    from .advisor import recommend
    adv = recommend(path)
    for note in adv.notes:
        print("  • " + note)
    return replace(settings, **adv.changes)


def watch(folder: str, settings, auto: bool) -> int:
    import time

    from .watcher import FolderWatcher
    w = FolderWatcher(folder)
    print(f"Überwache {folder} – neue Songs landen in {w.out_dir}. Strg+C beendet.")
    try:
        while True:
            for f in w.poll():
                print(f"Neuer Song: {f}")
                try:
                    s = auto_settings(f, settings) if auto else settings
                    for path in master_file(f, w.out_dir, s).values():
                        print(f"  → {path}")
                except EngineError as e:
                    print(f"  Fehler: {e}", file=sys.stderr)
            time.sleep(3)
    except KeyboardInterrupt:
        return 0
