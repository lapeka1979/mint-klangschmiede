"""Kommandozeile: mint-klangschmiede --cli datei.mp3 [...]"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .engine import PRESETS, EngineError, analyze, master_file


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--liedtext":
        return lyrics_main(args[1:])
    p = argparse.ArgumentParser(prog="mint-klangschmiede --cli",
                                description="Suno-Songs mastern (ohne Oberfläche).",
                                epilog="Liedtexterkennung: --liedtext DATEI --help (als erster Parameter).")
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
    p.add_argument("--preset", default="Intelligent",
                   help="Preset-Name oder: intelligent, original, streaming, laut, dynamisch")
    p.add_argument("--adaptiv", action="store_true", help="Schonende Intensitäten testen und Kandidaten getrennt speichern")
    p.add_argument("--adaptiv-max", type=int, choices=range(5, 51), default=35, metavar="5–50")
    p.add_argument("--varianten", metavar="PROFILE",
                   help="Kommagetrennte Profile zum Vergleich, jeweils in eigenem Unterordner")
    p.add_argument("--intensitaet", type=int, choices=range(101), metavar="0–100", help="Mastering-Intensität in Prozent")
    p.add_argument("--referenz", help="Referenzsong für den Klangabgleich")
    p.add_argument("--ziel", help="Ausgabeordner (Standard: Unterordner 'klangschmiede')")
    p.add_argument("--formate", default="wav,mp3", help="wav,flac,mp3")
    p.add_argument("--nur-analyse", action="store_true")
    p.add_argument("--klangdiagnose", action="store_true", help="Zeitliche Klanghinweise ohne Bearbeitung")
    p.add_argument("--qualitaetsvergleich", metavar="MASTER",
                   help="Original und vorhandenen Master ohne neue Bearbeitung vergleichen")
    p.add_argument("--original-start", type=float, default=0, metavar="SEK")
    p.add_argument("--master-start", type=float, default=0, metavar="SEK")
    p.add_argument("--vergleich-dauer", type=float, metavar="SEK")
    p.add_argument("--qualitaet-json", action="store_true", help="Qualitätsvergleich als JSON ausgeben")
    a = p.parse_args(argv)
    if a.klangdiagnose:
        if (len(a.dateien) != 1 or a.adaptiv or a.ueberwachen or a.varianten or a.profi
                or a.profi_installieren or a.referenz or a.instrumental or a.spuren
                or a.nur_analyse or a.qualitaetsvergleich or a.auto or a.intensitaet is not None
                or a.preset != "Intelligent" or a.qualitaet_json or a.original_start
                or a.master_start or a.vergleich_dauer is not None):
            p.error("--klangdiagnose benötigt genau eine Datei ohne weitere Bearbeitungs- oder Analyse-Modi.")
        from .diagnostics import inspect
        try:
            print(inspect(a.dateien[0]).text())
            return 0
        except (EngineError, OSError, ValueError, MemoryError) as e:
            print(e, file=sys.stderr)
            return 1
    if a.adaptiv:
        if (len(a.dateien) != 1 or a.ueberwachen or a.varianten or a.profi or a.profi_installieren
                or a.referenz or a.instrumental or a.spuren or a.nur_analyse or a.qualitaetsvergleich
                or a.auto or a.intensitaet is not None or a.preset != "Intelligent"
                or a.qualitaet_json or a.original_start or a.master_start or a.vergleich_dauer is not None):
            p.error("--adaptiv benötigt genau einen Song ohne andere Bearbeitungs- oder Analyse-Modi.")
        from .adaptive import render_adaptive
        from .comparison import save_variant
        result = None
        try:
            fmt = a.formate.split(",")[0].strip()
            src = a.dateien[0]
            print(f"Adaptiver Vergleich, erstes Ausgabeformat: {fmt.upper()}")
            result = render_adaptive(src, fmt, a.adaptiv_max,
                                     progress=lambda m, _: print("  " + m))
            print(result.text())
            dest = a.ziel or str(Path(src).resolve().parent / "klangschmiede")
            for name in result.comparison.exports:
                print(f"  → {save_variant(result.comparison, name, dest)}")
            return 0
        except (EngineError, OSError, ValueError, MemoryError) as e:
            print(e, file=sys.stderr)
            return 1
        finally:
            if result:
                result.cleanup()

    if a.qualitaetsvergleich:
        if len(a.dateien) != 1 or a.ueberwachen or a.varianten or a.profi_installieren:
            p.error("--qualitaetsvergleich benötigt genau eine Originaldatei und einen Master.")
        from .quality import compare_files
        try:
            report = compare_files(a.dateien[0], a.qualitaetsvergleich, a.original_start,
                                   a.master_start, a.vergleich_dauer)
            if a.qualitaet_json:
                import json
                data = report.json_data()
                data.update(original_start=a.original_start, master_start=a.master_start,
                            original_file=a.dateien[0], master_file=a.qualitaetsvergleich,
                            automatic_alignment=False)
                print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
            else:
                print(f"Original: {a.dateien[0]} (ab {a.original_start:g} s)")
                print(f"Master: {a.qualitaetsvergleich} (ab {a.master_start:g} s)")
                print("Zeitversatz wird nicht automatisch ermittelt.")
                print(report.text())
            return 0
        except (EngineError, OSError, ValueError) as e:
            print(e, file=sys.stderr)
            return 1
    if a.qualitaet_json or a.original_start or a.master_start or a.vergleich_dauer is not None:
        p.error("Vergleichsoptionen erfordern --qualitaetsvergleich.")
    if a.profi_installieren:
        from .stems import install
        try:
            install(lambda m, _: print(m), print)
            return 0
        except EngineError as e:
            print(e, file=sys.stderr)
            return 1

    short = {"streaming": "Streaming (−14 LUFS)", "laut": "Laut (−10 LUFS)",
             "dynamisch": "Dynamisch (−16 LUFS)", "intelligent": "Intelligent",
             "original": "Originalgetreu"}
    name = short.get(a.preset, a.preset)
    if a.referenz and name == "Intelligent":
        name = "Referenzsong angleichen"
    if name not in PRESETS:
        p.error(f"Unbekanntes Preset: {a.preset}")
    settings = replace(PRESETS[name], formats=tuple(f.strip() for f in a.formate.split(",") if f.strip()),
                       reference=a.referenz, stems=a.profi, instrumental=a.instrumental,
                       export_stems=a.spuren, stem_quality=a.trennqualitaet)

    if a.intensitaet is not None:
        settings = replace(settings, intensity=a.intensitaet / 100)
    variants = []
    if a.varianten:
        if a.ueberwachen or a.nur_analyse:
            p.error("--varianten ist nur für den Export ausgewählter Dateien gedacht.")
        for raw in a.varianten.split(","):
            key = raw.strip()
            key = short.get(key, key)
            if key not in PRESETS:
                p.error(f"Unbekanntes Variantenprofil: {key}")
            if key not in variants:
                variants.append(key)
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
            profiles = [(name, settings)] if not variants else [
                (profile, replace(PRESETS[profile], formats=settings.formats,
                                  reference=a.referenz if profile == "Referenzsong angleichen" else None,
                                  **({"intensity": a.intensitaet / 100} if a.intensitaet is not None else {})))
                for profile in variants]
            for profile, chosen in profiles:
                dest = str(Path(out_dir) / profile) if variants else out_dir
                print(f"  Profil: {profile}")
                outs = master_file(f, dest, auto_settings(f, chosen) if a.auto else chosen,
                                   lambda m, _: print("  " + m))
                for path in outs.values():
                    print(f"  → {path}  ({analyze(str(path)).text()})")
        except EngineError as e:
            ok = False
            print(f"{f}: {e}", file=sys.stderr)
    return 0 if ok else 1


def auto_settings(path: str, settings):
    from .engine import resolve_song_settings
    return resolve_song_settings(path, settings, auto=True, note=lambda msg: print("  • " + msg))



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


def lyrics_main(argv):
    from . import lyrics
    p = argparse.ArgumentParser(prog="mint-klangschmiede --cli --liedtext",
                                description="Liedtext lokal erkennen, ohne Mastering.")
    p.add_argument("datei")
    p.add_argument("--sprache", choices=lyrics.LANGUAGES, default="auto")
    p.add_argument("--modell", choices=lyrics.MODELS, default="medium")
    p.add_argument("--gesang-trennen", action="store_true")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--zeitmarken", action="store_true")
    p.add_argument("--srt", action="store_true")
    p.add_argument("--ausgabe", help="Neue Textdatei schreiben statt Standardausgabe")
    a = p.parse_args(argv)
    try:
        result = lyrics.transcribe(a.datei, language=a.sprache, model=a.modell,
                                   isolate=a.gesang_trennen, allow_download=not a.offline,
                                   progress=lambda msg: print(msg, file=sys.stderr))
        if not result.lines:
            print("Kein Text erkannt.", file=sys.stderr)
            return 1
        text = result.srt() if a.srt else result.text(a.zeitmarken) + "\n"
        if a.ausgabe:
            lyrics.save_text(a.ausgabe, text, a.datei)
        else:
            print(text, end="")
        return 0
    except KeyboardInterrupt:
        print("Abgebrochen.", file=sys.stderr)
        return 130
    except (EngineError, OSError, ValueError) as exc:
        print(f"Liedtexterkennung fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
