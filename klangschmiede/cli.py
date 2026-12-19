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
    p.add_argument("dateien", nargs="+")
    p.add_argument("--preset", default="Streaming (−14 LUFS)",
                   help="Preset-Name oder: streaming, laut, dynamisch")
    p.add_argument("--referenz", help="Referenzsong für den Klangabgleich")
    p.add_argument("--ziel", help="Ausgabeordner (Standard: Unterordner 'klangschmiede')")
    p.add_argument("--formate", default="wav,mp3", help="wav,flac,mp3")
    p.add_argument("--nur-analyse", action="store_true")
    a = p.parse_args(argv)

    short = {"streaming": 0, "laut": 1, "dynamisch": 2}
    names = list(PRESETS)
    name = names[short[a.preset]] if a.preset in short else a.preset
    if name not in PRESETS:
        p.error(f"Unbekanntes Preset: {a.preset}")
    settings = replace(PRESETS[name], formats=tuple(f.strip() for f in a.formate.split(",") if f.strip()),
                       reference=a.referenz)

    ok = True
    for f in a.dateien:
        try:
            print(f"{f}: vorher {analyze(f).text()}")
            if a.nur_analyse:
                continue
            out_dir = a.ziel or str(Path(f).resolve().parent / "klangschmiede")
            outs = master_file(f, out_dir, settings, lambda m, _: print("  " + m))
            for path in outs.values():
                print(f"  → {path}  ({analyze(str(path)).text()})")
        except EngineError as e:
            ok = False
            print(f"{f}: {e}", file=sys.stderr)
    return 0 if ok else 1
