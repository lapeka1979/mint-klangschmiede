"""Startet die Oberfläche headless, erstellt eine Vorschau und schaltet A/B um.

Aufruf in CI: xvfb-run -a python3 tests/gui_smoke.py song.mp3
"""

import os
import sys
from pathlib import Path

from gi.repository import GLib

from klangschmiede.app import App

song = sys.argv[1]
app = App()
result = {"ok": False}


def start():
    win = app.props.active_window
    win.set_default_size(1180, 800)
    assert win.mode_stack.get_visible_child_name() == "easy"
    assert not win.easy_page.start.get_sensitive()
    assert win.easy_page._chosen([song,song])
    assert len(win.easy_page.sources)==1
    assert win.easy_page.start.get_sensitive()
    win.expert_toggle.set_active(True)
    assert win.mode_stack.get_visible_child_name() == "expert"
    from klangschmiede.engine import PRESETS
    names = list(PRESETS)
    win.preset.set_selected(names.index("Laut (−10 LUFS)"))
    assert win.current_settings().compression == 0.8
    win.preset.set_selected(names.index("Dynamisch (−16 LUFS)"))
    assert win.current_settings().compression == 0.25
    win.preset.set_selected(names.index("Intelligent"))
    assert win.current_settings().intensity == 0.2
    win.add_files([song])
    win._auto_worker(song)          # Empfehlung (synchron im Test)
    while GLib.MainContext.default().iteration(False):
        pass
    if getattr(win, "last_advice", None) is None:
        print("Empfehlung fehlt")
        app.quit()
        return False
    win.cb_auto_batch.set_active(True)
    win.fade.set_value(2)
    win._master_worker([song], win.current_settings(), True)
    import os
    out = os.path.join(os.path.dirname(song), "klangschmiede")
    if not any(n.endswith(".mp3") for n in os.listdir(out)):
        print("Stapel-Mastering hat nichts erzeugt")
        app.quit()
        return False
    # Abbrechen: darf nicht abstürzen und muss im Protokoll stehen
    from klangschmiede.engine import set_cancel_event
    win.cancel_event.set()
    set_cancel_event(win.cancel_event)
    win._master_worker([song], win.current_settings())
    set_cancel_event(None)
    win.cancel_event.clear()
    while GLib.MainContext.default().iteration(False):
        pass
    buf = win.log.get_buffer()
    if "Abgebrochen" not in buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False):
        print("Abbrechen fehlt im Protokoll")
        app.quit()
        return False
    # Ordner überwachen: neue Datei wird erkannt und landet in der Warteschlange/Bearbeitung
    import shutil, tempfile, time
    wdir = tempfile.mkdtemp()
    win.watch_folder = wdir
    win.watch_switch.set_active(True)
    shutil.copy(song, os.path.join(wdir, "neu.mp3"))
    win.watcher.settle = 0
    win.watcher.poll()
    time.sleep(0.1)
    found = win.watcher.poll()
    win.watch_switch.set_active(False)
    if found != [os.path.join(wdir, "neu.mp3")]:
        print("Ordnerüberwachung hat neue Datei nicht erkannt")
        app.quit()
        return False
    # Status in der Liste + Ordner hinzufügen
    st = win.status_labels[song].get_text()
    if "LUFS" not in st and "abgebrochen" not in st:
        print("Status in der Songliste fehlt:", st)
        app.quit()
        return False
    fdir = tempfile.mkdtemp()
    os.makedirs(os.path.join(fdir, "unter", "klangschmiede"))
    shutil.copy(song, os.path.join(fdir, "a.mp3"))
    shutil.copy(song, os.path.join(fdir, "unter", "b.m4a"))
    shutil.copy(song, os.path.join(fdir, "unter", "klangschmiede", "a_klangschmiede.mp3"))
    found = win.expand_paths([fdir])
    if [Path(p).name for p in found] != ["a.mp3", "b.m4a"]:
        print("Ordner-Erweiterung falsch:", found)
        app.quit()
        return False
    win.on_compare_preview(None)
    GLib.timeout_add(500, check, win, 0)
    return False


def check(win, n):
    if win.players:
        win.on_play(None)
        win.btn_a.set_active(True)   # A/B-Wechsel
        win.btn_b.set_active(True)
        win.on_play(None)
        result["ok"] = win.preview is not None and win.preview.master.exists()
        if not win.preview.reports or not win.quality_expander.get_sensitive():
            print("Qualitätsanalyse fehlt")
            result["ok"] = False
        if len(win.variant_names) < 2:
            print("Vergleichsvarianten fehlen")
            result["ok"] = False
        else:
            win.compare_select.set_selected(1)
            win.on_save_variant(None)
            saved = Path(win.last_out_dir or "")
            if not saved.is_dir() or not list(saved.glob("*_klangschmiede.*")):
                print("Vergleichsexport fehlt")
                result["ok"] = False
        if win.curves is None:
            print("Frequenzkurve fehlt")
            result["ok"] = False
        from klangschmiede.blind import prepare
        session = prepare(win.preview, shuffle=lambda names: names.reverse())
        win._show_blind(session, win.preview)
        assert win.blind_window is not None
        assert all("Variante" in b.get_label() for b in win.blind_window.buttons)
        assert not win.blind_window.vote_button.get_sensitive()
        win.blind_window.close()
        assert win.blind_window is None
        win.adaptive_max.set_value(10)
        win.on_adaptive_preview(None)
        GLib.timeout_add(500, check_adaptive, win, 0)
        return False
    if n > 60:
        print("Vorschau wurde nicht fertig")
        app.quit()
        return False
    GLib.timeout_add(500, check, win, n + 1)
    return False


def check_adaptive(win, n):
    if win.players and not win.busy:
        if not win.adaptive_summary.get_visible() or not win.preview.full_reports:
            print("Adaptiver Hörvergleich fehlt")
            result["ok"] = False
        GLib.timeout_add(500, finish, win)
        return False
    if n > 60:
        print("Adaptiver Hörvergleich wurde nicht fertig")
        result["ok"] = False
        app.quit()
        return False
    GLib.timeout_add(500, check_adaptive, win, n + 1)
    return False


def screenshot(widget, path):
    """Rendert ein Widget (auch ein Fenster) als PNG."""
    from gi.repository import Graphene, Gtk
    paintable = Gtk.WidgetPaintable(widget=widget)
    w, h = widget.get_width(), widget.get_height()
    snap = Gtk.Snapshot()
    paintable.snapshot(snap, w, h)
    node = snap.to_node()
    tex = widget.get_native().get_renderer().render_texture(node, Graphene.Rect().init(0, 0, w, h))
    tex.save_to_png(path)
    print("Screenshot:", path, w, "x", h)


def finish(win):
    shot_dir = os.environ.get("SCREENSHOT_DIR")
    if shot_dir:
        os.makedirs(shot_dir, exist_ok=True)
        try:
            # ganzer Inhalt (auch der nach unten gescrollte Teil)
            screenshot(win.get_child().get_child().get_child(), os.path.join(shot_dir, "inhalt.png"))
            screenshot(win, os.path.join(shot_dir, "fenster.png"))
        except Exception as e:  # Screenshot ist nur Zugabe
            print("Screenshot fehlgeschlagen:", e)
    if True:  # noqa: SIM
        win.compression.set_value(35)
        win.close()
        import json
        from klangschmiede.app import CONFIG
        with open(CONFIG) as fh:
            if json.load(fh).get("compression") != 35:
                print("Einstellungen nicht gespeichert")
                result["ok"] = False
        app.quit()
        return False


app.connect("activate", lambda *_: GLib.idle_add(start))
app.run([sys.argv[0]])
print("GUI-Test:", "OK" if result["ok"] else "FEHLER")
sys.exit(0 if result["ok"] else 1)
