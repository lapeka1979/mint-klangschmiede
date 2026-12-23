"""Separate GTK dialog for local lyric recognition in both main modes."""
from pathlib import Path

from gi.repository import Gtk, Gdk, GLib, GObject

from . import lyrics
from .engine import Cancelled


class LyricsWindow(Gtk.Window):
    def __init__(self, parent, source):
        super().__init__(title="Liedtext erkennen", transient_for=parent, modal=True,
                         default_width=700, default_height=650)
        self.parent_window = parent
        self.source = source
        self.running = False
        self.result = None
        self.connect("close-request", self._close)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                       margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        self.set_child(root)
        root.append(Gtk.Label(label=Path(source).name, wrap=True, xalign=0, selectable=True))
        root.append(Gtk.Label(
            label="Die KI erkennt den Originaltext lokal. Beim ersten Start werden Programm und Modell "
                  "geladen (je nach Auswahl mehrere GB möglich). Gesang kann falsch oder unvollständig "
                  "erkannt werden; bitte den Text nachhören.", wrap=True, xalign=0))
        settings = Gtk.Grid(column_spacing=12, row_spacing=8)
        root.append(settings)
        self.language = Gtk.DropDown.new_from_strings(
            ["Automatisch", "Polnisch", "Deutsch", "Englisch", "Türkisch", "Rumänisch",
             "Spanisch", "Französisch", "Italienisch"])
        self.model = Gtk.DropDown.new_from_strings(
            ["Schnell (small)", "Ausgewogen (medium)", "Genauer (large-v3)"])
        self.model.set_selected(1)
        for i, (label, widget) in enumerate((("Sprache", self.language), ("KI-Modell", self.model))):
            settings.attach(Gtk.Label(label=label, xalign=0), 0, i, 1, 1)
            widget.set_hexpand(True)
            settings.attach(widget, 1, i, 1, 1)
        self.download = Gtk.CheckButton(label="Fehlende KI-Dateien herunterladen erlauben", active=True)
        self.download.connect("toggled", self._update)
        root.append(self.download)
        self.isolate = Gtk.CheckButton(label="Gesang vorher mit Demucs von Musik trennen (optional)")
        self.isolate.set_tooltip_text("Nutzt den bereits installierten Profi-Modus; kann ein Modell nachladen.")
        root.append(self.isolate)
        self.start = Gtk.Button(label="Liedtext erkennen")
        self.start.add_css_class("suggested-action")
        self.start.connect("clicked", self._start)
        self.cancel = Gtk.Button(label="Abbrechen")
        self.cancel.connect("clicked", self._cancel)
        controls = Gtk.Box(spacing=8, homogeneous=True)
        controls.append(self.start)
        controls.append(self.cancel)
        root.append(controls)
        self.status = Gtk.Label(label="Bereit", wrap=True, xalign=0, selectable=True)
        root.append(self.status)
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, editable=False,
                                 left_margin=8, right_margin=8, top_margin=8, bottom_margin=8)
        scroller = Gtk.ScrolledWindow(vexpand=True, min_content_height=180)
        scroller.set_child(self.view)
        root.append(scroller)
        self.show_times = Gtk.Button(label="Zeitmarken in Text einfügen")
        self.show_times.connect("clicked", self._insert_times)
        self.copy = Gtk.Button(label="Text kopieren")
        self.copy.connect("clicked", self._copy)
        self.save = Gtk.Button(label="TXT speichern …")
        self.save.connect("clicked", lambda *_: self._save(False))
        self.srt = Gtk.Button(label="KI-Rohtext als SRT …")
        self.srt.set_tooltip_text("Zeitmarken und unveränderter KI-Text; manuelle Änderungen nur im TXT.")
        self.srt.connect("clicked", lambda *_: self._save(True))
        for pair in ((self.show_times, self.copy), (self.save, self.srt)):
            row = Gtk.Box(spacing=8, homogeneous=True)
            for button in pair:
                row.append(button)
            root.append(row)
        self._update()

    def _text(self):
        buf = self.view.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

    def _update(self, *_):
        self.start.set_sensitive(not self.running)
        self.cancel.set_sensitive(self.running)
        for widget in (self.language, self.model, self.download):
            widget.set_sensitive(not self.running)
        ready = self.parent_window.stems_ready and self.download.get_active()
        self.isolate.set_sensitive(not self.running and ready)
        if not ready:
            self.isolate.set_active(False)
        available = not self.running and bool(self.result and self.result.lines)
        for widget in (self.show_times, self.copy, self.save, self.srt):
            widget.set_sensitive(available)
        self.view.set_editable(available)

    def _copy(self, *_):
        value = GObject.Value(str, self._text())
        Gdk.Display.get_default().get_clipboard().set(value)

    def _insert_times(self, *_):
        # Do not destroy manually corrected text.
        if self.result and self._text() == self.result.text():
            self.view.get_buffer().set_text(self.result.text(timestamps=True))
            self.show_times.set_sensitive(False)
        else:
            self.status.set_text("Zeitmarken nur in unverändertem KI-Text einfügen. SRT enthält sie weiterhin.")

    def _start(self, *_):
        parent = self.parent_window
        if self.running or parent.busy:
            return
        if self.result and self._text() not in (self.result.text(), self.result.text(timestamps=True)):
            self.status.set_text("Text wurde bearbeitet. Bitte speichern oder kopieren und den Dialog erneut öffnen.")
            return
        self.running = True
        self.status.set_text("Liedtexterkennung startet …")
        options = dict(language=lyrics.LANGUAGES[self.language.get_selected()],
                       model=lyrics.MODELS[self.model.get_selected()],
                       isolate=self.isolate.get_active(), allow_download=self.download.get_active())
        self._update()
        parent._run_background(self._worker, options)

    def _worker(self, options):
        parent = self.parent_window
        def progress(message):
            parent._ui(self.status.set_text, message)
        try:
            result = lyrics.transcribe(self.source, progress=progress, **options)
        except Cancelled:
            parent._ui(self._done, None, "Abgebrochen. Bisheriger Text bleibt erhalten.")
        except Exception as exc:
            parent._ui(self._done, None, f"Erkennung fehlgeschlagen: {exc}")
        else:
            parent._ui(self._done, result, "")

    def _done(self, result, message):
        self.running = False
        self.parent_window._finish("Bereit")
        if result is not None:
            self.result = result
            self.view.get_buffer().set_text(result.text())
            message = (f"Erkannte Sprache: {result.language} – {len(result.lines)} Textabschnitte. "
                       "Unsichere Stellen sind markiert; auch andere Fehler sind möglich."
                       if result.lines else "Kein Text erkannt. Andere Sprache, Modell oder Gesangstrennung versuchen.")
        self.status.set_text(message)
        self._update()

    def _cancel(self, *_):
        self.parent_window.cancel_event.set()
        self.status.set_text("Wird abgebrochen …")

    def _close(self, *_):
        if self.running:
            self._cancel()
            return True
        self.parent_window.lyrics_window = None
        return False

    def _save(self, srt):
        if self.running or not self.result:
            return
        dialog = Gtk.FileDialog(title="Liedtext speichern")
        dialog.set_initial_name(Path(self.source).stem + ("_liedtext.srt" if srt else "_liedtext.txt"))
        text = self.result.srt() if srt else self._text()
        def complete(dlg, result):
            try:
                path = dlg.save_finish(result).get_path()
                if not path:
                    raise ValueError("Bitte einen lokalen Speicherort wählen.")
                lyrics.save_text(path, text, self.source)
            except GLib.Error:
                return
            except FileExistsError:
                self.status.set_text("Datei existiert bereits. Bitte einen anderen Namen wählen.")
            except (OSError, ValueError) as exc:
                self.status.set_text(f"Speichern fehlgeschlagen: {exc}")
            else:
                self.status.set_text(f"Gespeichert: {path}")
        dialog.save(self, None, complete)
