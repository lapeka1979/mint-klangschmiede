"""Standalone beginner workflow test: no package build, no personal files.

Run from the repository root with PYTHONPATH=. /usr/bin/python3 ...
Use --fixtures-only without GTK, or --audio on a desktop with working audio.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def fixtures(root):
    from klangschmiede.benchmark import synthetic_sources
    from klangschmiede.comparison import file_digest
    signals = synthetic_sources(root)
    selected = {}
    try:
        for path, _, expected in signals:
            if path.stem in ("steady-dark", "local-highs"):
                selected[expected] = path
            else:
                path.unlink()
            if len(selected) == 2:
                break
    finally:
        signals.close()
    require(set(selected) == {"original", "suggested"}, "Kontrollsignale fehlen")
    broken = root / "defekt.wav"
    broken.write_bytes(b"not a WAV file")
    paths = [selected["suggested"], selected["original"], broken]
    return paths, {path: file_digest(path) for path in paths}


def check_batch(batch):
    require([item.status for item in batch.items] == ["suggested", "original", "error"],
            "Unerwartete Ergebnisse: " + batch.summary())
    item = batch.items[0]
    require(item.can_save and item.listening_vote and item.review_sections,
            "Geprüfter EQ-Vorschlag mit Hörbewertungen fehlt")
    return item


def check_saved(item, target, original_hashes):
    from klangschmiede.comparison import file_digest
    require(item.status == "saved" and item.saved_path is not None, "Speichern fehlgeschlagen")
    require(item.saved_path.parent == target / "vergleich", "Falscher Speicherordner")
    require(file_digest(item.saved_path) == item.master_digest, "Export stimmt nicht mit geprüftem Master überein")
    require(all(file_digest(path) == digest for path, digest in original_hashes.items()),
            "Eine Quelldatei wurde verändert")
    require(len(list((target / "vergleich").iterdir())) == 1, "Unerwarteter weiterer Export")


def run_core(paths, hashes, target):
    from klangschmiede.batch import render_batch
    from klangschmiede.blind import PreferenceStore
    batch = render_batch([str(p) for p in paths], preferences=PreferenceStore(target.parent / "test-prefs.sqlite"), learn=False)
    try:
        item = check_batch(batch)
        require(not target.exists(), "Unbeauftragter Export")
        preview = item.prepare_section(item.review_sections[0], context_seconds=5)
        try:
            require(preview.seconds > preview.section.end-preview.section.start, "Musikalischer Kontext fehlt")
            require(max(preview.target_levels)-min(preview.target_levels)<=.3+1e-8, "Korrekturstelle nicht gleich laut")
        finally:
            preview.cleanup()
        item.save(str(target))
        check_saved(item, target, hashes)
    finally:
        batch.cleanup()


def run_gui(paths, hashes, target, audio):
    from klangschmiede.app import App
    from klangschmiede.comparison import ORIGINAL
    from klangschmiede.batch import BatchItem, BatchResult
    from klangschmiede.finalcheck import FinalCheck
    from gi.repository import Gio, GLib

    app = App()
    app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    result = {"ok": False, "callback_error": False}
    previous_hook = sys.excepthook
    def callback_error(exc_type, exc, tb):
        result["callback_error"] = True
        traceback.print_exception(exc_type, exc, tb)
    sys.excepthook = callback_error

    def wait_for(predicate, message, seconds=90):
        deadline = time.monotonic() + seconds
        context = GLib.MainContext.default()
        while not predicate():
            require(not result["callback_error"], "GTK-Callback fehlgeschlagen")
            require(time.monotonic() < deadline, message)
            while context.pending():
                context.iteration(False)
            time.sleep(.02)

    def test():
        win = app.props.active_window
        page = win.easy_page
        try:
            require(win.mode_stack.get_visible_child_name() == "easy", "Automatik nicht als Startansicht")
            require(not page.start.get_sensitive(), "Start ohne Song möglich")
            require(page._chosen([str(paths[0]),str(paths[0]),*(str(p) for p in paths[1:])]), "Songauswahl fehlgeschlagen")
            require(len(page.sources) == 3, "Doppelte Quelle nicht erkannt")
            page.learn.set_active(False)
            page.start.emit("clicked")
            require(win.busy, "Hintergrundprüfung wurde nicht gestartet")
            wait_for(lambda: not win.busy, "Klangprüfung nicht fertig")
            require(page.batch is not None, "Kein Stapelergebnis")
            item = check_batch(page.batch)
            require(page.result is item and page.save.get_visible(), "Vorschlag nicht speicherbar angezeigt")
            require(page.outcome_title.get_text() == "Vorschlag zum Anhören", "Falsche Ergebnisüberschrift")
            require(not page.final_details.get_expanded(), "Technikdetails anfangs offen")
            require(page.section_context.get_active(), "Musikalischer Kontext nicht standardmäßig aktiv")
            require(page.rating_box.get_visible() and all(not b.get_sensitive() for b in page.rating_buttons), "Ungehörte Bewertung freigegeben")
            page._rate("proposal")
            require(not win.preferences.easy_counts("wav"), "Ungehörtes Urteil gespeichert")
            require(not target.exists(), "Unbeauftragter Export")
            require(str(paths[0].parent / "klangschmiede" / "vergleich") in page.destination.get_text(), "Standardziel falsch")
            win.out_dir = str(target)
            page.refresh_destination()
            require(str(target / "vergleich") in page.destination.get_text(), "Geändertes Ziel nicht angezeigt")
            if audio:
                for name in (ORIGINAL,item.suggestion):
                    page._play(name)
                    wait_for(lambda: name in page.played or page.players[name].get_error() is not None,
                             "Audiowiedergabe liefert keine Hörzeit",20)
                    require(page.players[name].get_error() is None, "Audio-Ausgabe fehlgeschlagen")
                require(all(b.get_sensitive() for b in page.rating_buttons), "Abstimmung nach Wiedergabe nicht freigegeben")
                page._rate("equal")
                require(bool(win.preferences.easy_counts("wav")), "Hörurteil fehlt")
                page.pause()
                print("Audiowiedergabe und Hörurteil: OK",flush=True)
            else:
                print("Audiowiedergabe: übersprungen (optional --audio)",flush=True)
            page.section_button.emit("clicked")
            wait_for(lambda: win.blind_window is not None, "Abschnittsvergleich nicht geöffnet")
            dialog = win.blind_window
            require(dialog.voice_review and not dialog.vote_button.get_sensitive(), "Ungehörter Blindvergleich freigegeben")
            require(not dialog.voice_select.get_sensitive(), "Ungehörtes Gesangsurteil freigegeben")
            require(dialog.comparison.seconds > dialog.comparison.section.end-dialog.comparison.section.start,
                    "Musikalischer Kontext fehlt")
            if audio:
                # Start each anonymous clip at the beginning, not the current
                # A/B switch position. The section includes uncredited context.
                for index, button in enumerate(dialog.buttons):
                    dialog._stop()
                    button.emit("clicked")
                    media = dialog.section_media[index]
                    wait_for(lambda: index in dialog.heard or media.get_error() is not None,
                             "Blindvergleich: Korrekturstelle nicht gehört", 25)
                    require(media.get_error() is None, "Blindvergleich: Audio-Ausgabe fehlgeschlagen")
                    if index == 0:
                        require(not dialog.voice_select.get_sensitive() and not dialog.vote_button.get_sensitive(),
                                "Eine Variante reicht nicht für ein Urteil")
                require(dialog.voice_select.get_sensitive(), "Gesangsauswahl nicht freigegeben")
                require(not dialog.vote_button.get_sensitive(), "Urteil ohne Auswahl freigegeben")
                # Synthetic tones contain no vocals. This is a deliberately
                # simulated UI selection in an isolated test database.
                section = dialog.comparison.section
                dialog.tie.set_active(True)
                dialog.voice_select.set_selected(3)
                require(dialog.vote_button.get_sensitive(), "Bewertung nicht freigegeben")
                dialog.vote_button.emit("clicked")
                require(dialog.session.voted and not dialog.vote_button.get_sensitive(),
                        "Blindurteil nicht aufgedeckt oder doppelt möglich")
                require(win.preferences.voice_counts("wav").get(section.profile, {}).get("equal") == 1,
                        "Separates Gesangsurteil fehlt in Testdatenbank")
                require("Gesang: gleich natürlich" in item.section_ratings.get(section, ""),
                        "Abschnittsurteil fehlt")
                require(item.can_save and not target.exists(), "Blindurteil verändert Speicherentscheidung")
                print("Abschnittswiedergabe und simuliertes Gesangsurteil: OK", flush=True)
            dialog.close()
            require(win.blind_window is None, "Abschnittsvergleich nicht geschlossen")
            page.save.emit("clicked")
            wait_for(lambda: not win.busy, "Speichern nicht fertig")
            check_saved(item,target,hashes)
            require(page.outcome_title.get_text() == "Neue Datei gespeichert" and page.open_folder.get_visible(), "Speicherstatus fehlt")
            page.batch_select.set_selected(1)
            require(page.outcome_title.get_text()=="Original behalten" and not page.save.get_visible(), "Originalzustand falsch")
            page.batch_select.set_selected(2)
            require(page.outcome_title.get_text()=="Prüfung fehlgeschlagen" and not page.save.get_visible(), "Fehlerzustand falsch")
            # Simulated blocked result checks presentation only; integrity is tested elsewhere.
            blocked=BatchItem(str(paths[0]),"blocked","Test-Sperre",final_check=FinalCheck(("Test-Sperre",)))
            page._ready(BatchResult([blocked]))
            require(page.final_details.get_visible() and page.final_details.get_expanded(), "Sperrgrund nicht sichtbar")
            require(not page.save.get_visible(), "Gesperrter Export angeboten")
            result["ok"] = True
        except Exception:
            traceback.print_exc()
        finally:
            win.cancel_event.set()
            if win.busy:
                try:
                    wait_for(lambda: not win.busy,"Abbruch nicht beendet",20)
                except Exception:
                    result["ok"] = False
                    traceback.print_exc()
            win.close()
            app.quit()
        return False

    app.connect("activate", lambda *_: GLib.idle_add(test))
    try:
        code = app.run([sys.argv[0]])
    finally:
        sys.excepthook = previous_hook
    require(code == 0 and result["ok"] and not result["callback_error"], "GUI-Automatiktest fehlgeschlagen")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-only", action="store_true", help="Nur echte Klangprüfung und Export, ohne GTK")
    parser.add_argument("--audio", action="store_true", help="Zusätzlich echte Wiedergabe und Bewertung (funktionierende Audioausgabe nötig)")
    args = parser.parse_args(argv)
    if args.fixtures_only and args.audio:
        parser.error("--audio benötigt die Oberfläche")
    # Set before importing modules that resolve user configuration paths.
    with tempfile.TemporaryDirectory(prefix="klangschmiede-gui-test-") as folder:
        root = Path(folder)
        for name in ("XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_CACHE_HOME"):
            directory = root / name
            directory.mkdir()
            os.environ[name] = str(directory)
        if not args.fixtures_only:
            try:
                import gi
                gi.require_version("Gtk", "4.0")
                from gi.repository import Gtk
            except (ImportError,ValueError) as exc:
                print(f"GTK-4-Test nicht ausführbar: {exc}. --fixtures-only prüft ohne GTK.",file=sys.stderr)
                return 2
            if not Gtk.init_check():
                print("Kein GTK-Display verfügbar. Unter xvfb-run oder auf dem Linux-Desktop starten.",file=sys.stderr)
                return 2
        paths, hashes = fixtures(root)
        target = root / "export"
        if args.fixtures_only:
            run_core(paths,hashes,target)
            print("Kontrollsignale und Export: OK; GTK nicht geprüft")
        else:
            run_gui(paths,hashes,target,args.audio)
            print("GUI-Automatiktest: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
