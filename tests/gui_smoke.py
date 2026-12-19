"""Startet die Oberfläche headless, erstellt eine Vorschau und schaltet A/B um.

Aufruf in CI: xvfb-run -a python3 tests/gui_smoke.py song.mp3
"""

import sys

from gi.repository import GLib

from klangschmiede.app import App

song = sys.argv[1]
app = App()
result = {"ok": False}


def start():
    win = app.props.active_window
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
    win.on_build_preview(None)
    GLib.timeout_add(500, check, win, 0)
    return False


def check(win, n):
    if win.players:
        win.on_play(None)
        win.btn_a.set_active(True)   # A/B-Wechsel
        win.btn_b.set_active(True)
        win.on_play(None)
        result["ok"] = win.preview is not None and win.preview.master.exists()
        if win.curves is None:
            print("Frequenzkurve fehlt")
            result["ok"] = False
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
    if n > 60:
        print("Vorschau wurde nicht fertig")
        app.quit()
        return False
    GLib.timeout_add(500, check, win, n + 1)
    return False


app.connect("activate", lambda *_: GLib.idle_add(start))
app.run([sys.argv[0]])
print("GUI-Test:", "OK" if result["ok"] else "FEHLER")
sys.exit(0 if result["ok"] else 1)
