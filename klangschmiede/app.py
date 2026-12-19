"""GTK4-Oberfläche der Klangschmiede."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import __version__  # noqa: E402
from .engine import AUDIO_EXT, PRESETS, EngineError, analyze, master_file, render_preview  # noqa: E402

APP_ID = "de.lapeka.Klangschmiede"
REF_PRESET = "Referenzsong angleichen"


class Window(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application):
        super().__init__(application=app, title="Klangschmiede")
        self.set_default_size(760, 720)
        self.files: list[str] = []
        self.reference: str | None = None
        self.out_dir: str | None = None
        self.busy = False
        self.preview = None
        self.players: dict[str, Gtk.MediaFile] = {}
        self.connect("close-request", self.on_close)

        header = Gtk.HeaderBar()
        about = Gtk.Button(icon_name="help-about-symbolic", tooltip_text="Über")
        about.connect("clicked", self.on_about)
        header.pack_end(about)
        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        outer = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        outer.set_child(root)
        self.set_child(outer)

        # --- Dateien -------------------------------------------------------
        root.append(self._heading("1. Songs (MP3, M4A, WAV …) – auch per Drag & Drop"))
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.set_placeholder(Gtk.Label(label="Noch keine Songs. Hierher ziehen oder „Hinzufügen“.",
                                               margin_top=20, margin_bottom=20))
        scroller = Gtk.ScrolledWindow(min_content_height=140, vexpand=False)
        scroller.set_child(self.listbox)
        frame = Gtk.Frame(child=scroller)
        root.append(frame)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self.on_drop)
        frame.add_controller(drop)

        row = Gtk.Box(spacing=6)
        for label, cb in (("Hinzufügen …", self.on_add), ("Entfernen", self.on_remove),
                          ("Analysieren", self.on_analyze)):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            row.append(b)
        root.append(row)

        # --- Preset --------------------------------------------------------
        root.append(self._heading("2. Ziel"))
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        root.append(grid)
        grid.attach(Gtk.Label(label="Preset:", xalign=0), 0, 0, 1, 1)
        self.preset = Gtk.DropDown.new_from_strings(list(PRESETS))
        self.preset.connect("notify::selected", self.on_preset)
        grid.attach(self.preset, 1, 0, 1, 1)

        self.ref_button = Gtk.Button(label="Referenzsong wählen …")
        self.ref_button.connect("clicked", self.on_pick_reference)
        self.ref_label = Gtk.Label(label="", xalign=0, ellipsize=3)
        grid.attach(self.ref_button, 0, 1, 1, 1)
        grid.attach(self.ref_label, 1, 1, 1, 1)
        self.strength = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.strength.set_value(70)
        self.strength.set_hexpand(True)
        self.strength_label = Gtk.Label(label="Angleich-Stärke:", xalign=0)
        grid.attach(self.strength_label, 0, 2, 1, 1)
        grid.attach(self.strength, 1, 2, 1, 1)

        # --- Korrekturen ---------------------------------------------------
        root.append(self._heading("3. Suno-Korrekturen"))
        fixes = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2)
        self.cb_highpass = Gtk.CheckButton(label="Rumpeln unter 30 Hz entfernen", active=True)
        self.cb_highs = Gtk.CheckButton(label="Scharfe Höhen / Zischeln zähmen", active=True)
        self.cb_mud = Gtk.CheckButton(label="Matschige Mitten absenken", active=True)
        self.cb_bass = Gtk.CheckButton(label="Bass in Mono (unter 120 Hz)", active=True)
        for cb in (self.cb_highpass, self.cb_highs, self.cb_mud, self.cb_bass):
            fixes.append(cb)
        root.append(fixes)

        grid2 = Gtk.Grid(column_spacing=12, row_spacing=8)
        root.append(grid2)
        self.compression = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.compression.set_value(50)
        self.compression.set_hexpand(True)
        self.width = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 50, 150, 5)
        self.width.set_value(100)
        self.width.add_mark(100, Gtk.PositionType.BOTTOM, None)
        grid2.attach(Gtk.Label(label="Kompression:", xalign=0), 0, 0, 1, 1)
        grid2.attach(self.compression, 1, 0, 1, 1)
        grid2.attach(Gtk.Label(label="Stereobreite %:", xalign=0), 0, 1, 1, 1)
        grid2.attach(self.width, 1, 1, 1, 1)

        # --- Vorhören ------------------------------------------------------
        root.append(self._heading("4. Vorhören (A = Original, B = Master)"))
        pv = Gtk.Box(spacing=6)
        self.pv_build = Gtk.Button(label="Vorschau erstellen")
        self.pv_build.set_tooltip_text("30-Sekunden-Ausschnitt des markierten Songs mit den aktuellen Einstellungen")
        self.pv_build.connect("clicked", self.on_build_preview)
        pv.append(self.pv_build)
        self.btn_a = Gtk.ToggleButton(label="A  Original")
        self.btn_b = Gtk.ToggleButton(label="B  Master", group=self.btn_a, active=True)
        self.btn_a.connect("toggled", self.on_ab)
        self.play = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text="Abspielen / Pause")
        self.play.connect("clicked", self.on_play)
        for w in (self.btn_a, self.btn_b, self.play):
            w.set_sensitive(False)
            pv.append(w)
        root.append(pv)
        pv2 = Gtk.Box(spacing=12)
        self.cb_level = Gtk.CheckButton(label="Gleich laut vergleichen", active=True)
        self.cb_level.set_tooltip_text("Sonst klingt der Master nur deshalb besser, weil er lauter ist")
        pv2.append(self.cb_level)
        pv2.append(Gtk.Label(label="Ausschnitt ab:"))
        self.pv_pos = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 90, 5)
        self.pv_pos.set_value(40)
        self.pv_pos.set_hexpand(True)
        self.pv_pos.set_format_value_func(lambda _s, v: f"{v:.0f} %")
        pv2.append(self.pv_pos)
        root.append(pv2)
        self.pv_info = Gtk.Label(label="Tipp: Leertaste spielt ab, Taste A/B wechselt.", xalign=0, wrap=True)
        self.pv_info.add_css_class("dim-label")
        root.append(self.pv_info)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)

        # --- Ausgabe -------------------------------------------------------
        root.append(self._heading("5. Ausgabe"))
        out = Gtk.Box(spacing=12)
        self.cb_wav = Gtk.CheckButton(label="WAV 24 Bit", active=True)
        self.cb_flac = Gtk.CheckButton(label="FLAC")
        self.cb_mp3 = Gtk.CheckButton(label="MP3 320 kbps", active=True)
        for cb in (self.cb_wav, self.cb_flac, self.cb_mp3):
            out.append(cb)
        self.dir_button = Gtk.Button(label="Zielordner …")
        self.dir_button.connect("clicked", self.on_pick_dir)
        out.append(self.dir_button)
        self.dir_label = Gtk.Label(label="Unterordner „klangschmiede“ neben dem Song",
                                   xalign=0, ellipsize=3, hexpand=True)
        out.append(self.dir_label)
        root.append(out)

        # --- Start + Fortschritt ------------------------------------------
        self.start = Gtk.Button(label="Mastern starten")
        self.start.add_css_class("suggested-action")
        self.start.connect("clicked", self.on_start)
        root.append(self.start)
        self.progress = Gtk.ProgressBar(show_text=True, text="Bereit")
        root.append(self.progress)

        self.log = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        log_scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=120)
        log_scroll.set_child(self.log)
        root.append(log_scroll)

        self.on_preset()

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _heading(text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.add_css_class("heading")
        return lbl

    def write(self, text: str) -> None:
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), text + "\n")
        self.log.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0)

    def add_files(self, paths) -> None:
        for p in paths:
            if p and Path(p).suffix.lower() in AUDIO_EXT and p not in self.files:
                self.files.append(p)
                self.listbox.append(Gtk.Label(label=Path(p).name, xalign=0,
                                              margin_start=8, margin_top=4, margin_bottom=4))

    def preset_name(self) -> str:
        return list(PRESETS)[self.preset.get_selected()]

    def current_settings(self):
        formats = tuple(f for f, cb in (("wav", self.cb_wav), ("flac", self.cb_flac),
                                        ("mp3", self.cb_mp3)) if cb.get_active())
        name = self.preset_name()
        return replace(
            PRESETS[name],
            highpass=self.cb_highpass.get_active(),
            tame_highs=self.cb_highs.get_active(),
            demud=self.cb_mud.get_active(),
            mono_bass=self.cb_bass.get_active(),
            compression=self.compression.get_value() / 100,
            width=self.width.get_value() / 100,
            reference=self.reference if name == REF_PRESET else None,
            match_strength=self.strength.get_value() / 100,
            formats=formats,
        )

    def _open_files(self, title: str, multiple: bool, callback) -> None:
        dialog = Gtk.FileDialog(title=title)
        flt = Gtk.FileFilter(name="Audio")
        for ext in sorted(AUDIO_EXT):
            flt.add_suffix(ext.lstrip("."))
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(flt)
        dialog.set_filters(store)

        def done(dlg, res):
            try:
                if multiple:
                    model = dlg.open_multiple_finish(res)
                    callback([model.get_item(i).get_path() for i in range(model.get_n_items())])
                else:
                    callback([dlg.open_finish(res).get_path()])
            except GLib.Error:
                pass  # abgebrochen

        if multiple:
            dialog.open_multiple(self, None, done)
        else:
            dialog.open(self, None, done)

    # --------------------------------------------------------------- handlers
    def on_drop(self, _target, value, _x, _y) -> bool:
        self.add_files([f.get_path() for f in value.get_files()])
        return True

    def on_add(self, _b) -> None:
        self._open_files("Songs hinzufügen", True, self.add_files)

    def on_remove(self, _b) -> None:
        row = self.listbox.get_selected_row()
        if row is not None:
            del self.files[row.get_index()]
            self.listbox.remove(row)

    def on_preset(self, *_args) -> None:
        is_ref = self.preset_name() == REF_PRESET
        for w in (self.ref_button, self.ref_label, self.strength, self.strength_label):
            w.set_visible(is_ref)

    def on_pick_reference(self, _b) -> None:
        def chosen(paths):
            self.reference = paths[0]
            self.ref_label.set_text(Path(self.reference).name)
        self._open_files("Referenzsong wählen", False, chosen)

    def on_pick_dir(self, _b) -> None:
        dialog = Gtk.FileDialog(title="Zielordner wählen")

        def done(dlg, res):
            try:
                self.out_dir = dlg.select_folder_finish(res).get_path()
                self.dir_label.set_text(self.out_dir)
            except GLib.Error:
                pass
        dialog.select_folder(self, None, done)

    def on_analyze(self, _b) -> None:
        if not self.files or self.busy:
            return
        row = self.listbox.get_selected_row()
        targets = [self.files[row.get_index()]] if row else list(self.files)
        self._run_background(self._analyze_worker, targets)

    def on_start(self, _b) -> None:
        if self.busy:
            return
        settings = self.current_settings()
        if not self.files:
            self.write("Bitte zuerst Songs hinzufügen.")
            return
        if not settings.formats:
            self.write("Bitte mindestens ein Ausgabeformat wählen.")
            return
        if self.preset_name() == REF_PRESET and not self.reference:
            self.write("Bitte einen Referenzsong wählen.")
            return
        self._run_background(self._master_worker, list(self.files), settings)

    def on_about(self, _b) -> None:
        Gtk.AboutDialog(transient_for=self, modal=True, program_name="Klangschmiede",
                        version=__version__, logo_icon_name="mint-klangschmiede",
                        comments="Mastering für Suno-Songs: Pegel, Klang, Stereobild.",
                        website="https://github.com/lapeka1979/mint-klangschmiede",
                        license_type=Gtk.License.MIT_X11).present()

    # -------------------------------------------------------------- vorhören
    def _selected_file(self) -> str | None:
        row = self.listbox.get_selected_row()
        if row is not None:
            return self.files[row.get_index()]
        return self.files[0] if self.files else None

    def _stop_players(self) -> None:
        for m in self.players.values():
            m.pause()
        self.players = {}
        self.play.set_icon_name("media-playback-start-symbolic")

    def on_build_preview(self, _b) -> None:
        src = self._selected_file()
        if not src:
            self.write("Bitte zuerst einen Song hinzufügen.")
            return
        if self.busy:
            return
        settings = self.current_settings()
        if settings.reference is None and self.preset_name() == REF_PRESET:
            self.write("Bitte einen Referenzsong wählen.")
            return
        self._stop_players()
        for w in (self.btn_a, self.btn_b, self.play, self.pv_build):
            w.set_sensitive(False)
        self._run_background(self._preview_worker, src, settings,
                             self.pv_pos.get_value() / 100, self.cb_level.get_active())

    def _preview_worker(self, src, settings, start, level) -> None:
        def progress(msg, frac):
            self._ui(self.progress.set_fraction, frac)
            self._ui(self.progress.set_text, f"Vorschau: {msg}")
        try:
            pv = render_preview(src, settings, start_fraction=start, level_match=level,
                                progress=progress)
            self._ui(self._preview_ready, pv, Path(src).name, level)
        except EngineError as e:
            self._ui(self.write, f"Vorschau fehlgeschlagen: {e}")
            self._ui(self.pv_build.set_sensitive, True)
        self._ui(self._finish, "Bereit")

    def _preview_ready(self, pv, name, level) -> None:
        if self.preview:
            self.preview.cleanup()
        self.preview = pv
        self.players = {"A": Gtk.MediaFile.new_for_filename(str(pv.original)),
                        "B": Gtk.MediaFile.new_for_filename(str(pv.master))}
        for m in self.players.values():
            m.set_loop(True)
        for w in (self.btn_a, self.btn_b, self.play, self.pv_build):
            w.set_sensitive(True)
        hint = "  (zum Vergleich gleich laut abgespielt)" if level else ""
        self.pv_info.set_text(f"{name}\nvorher:  {pv.before.text()}\n"
                              f"nachher: {pv.after.text()}{hint}")

    def _active(self) -> str:
        return "A" if self.btn_a.get_active() else "B"

    def on_play(self, _b) -> None:
        m = self.players.get(self._active())
        if not m:
            return
        if m.get_playing():
            m.pause()
            self.play.set_icon_name("media-playback-start-symbolic")
        else:
            m.play()
            self.play.set_icon_name("media-playback-pause-symbolic")

    def on_ab(self, _b) -> None:
        """Wechselt A/B an derselben Stelle im Ausschnitt."""
        if not self.players:
            return
        now = self._active()
        target = self.players[now]
        other = self.players["B" if now == "A" else "A"]
        playing = other.get_playing()
        ts = other.get_timestamp()
        other.pause()
        target.seek(ts)
        if playing:
            target.play()

    def on_key(self, _ctrl, keyval, _code, _state) -> bool:
        if not self.players:
            return False
        if keyval == Gdk.KEY_space:
            self.on_play(None)
            return True
        if keyval in (Gdk.KEY_a, Gdk.KEY_A):
            self.btn_a.set_active(True)
            return True
        if keyval in (Gdk.KEY_b, Gdk.KEY_B):
            self.btn_b.set_active(True)
            return True
        return False

    def on_close(self, *_args) -> bool:
        self._stop_players()
        if self.preview:
            self.preview.cleanup()
        return False

    # ------------------------------------------------------------- background
    def _run_background(self, func, *args) -> None:
        self.busy = True
        self.start.set_sensitive(False)
        threading.Thread(target=func, args=args, daemon=True).start()

    def _ui(self, func, *args) -> None:
        GLib.idle_add(lambda: (func(*args), False)[1])

    def _finish(self, text: str) -> None:
        self.busy = False
        self.start.set_sensitive(True)
        self.progress.set_text(text)

    def _analyze_worker(self, files) -> None:
        for f in files:
            try:
                self._ui(self.write, f"{Path(f).name}: {analyze(f).text()}")
            except EngineError as e:
                self._ui(self.write, f"{Path(f).name}: {e}")
        self._ui(self._finish, "Analyse fertig")

    def _master_worker(self, files, settings) -> None:
        total = len(files)
        errors = 0
        for i, f in enumerate(files):
            name = Path(f).name
            out_dir = self.out_dir or str(Path(f).parent / "klangschmiede")

            def progress(msg, frac, i=i, name=name):
                self._ui(self.progress.set_fraction, (i + frac) / total)
                self._ui(self.progress.set_text, f"{name}: {msg}")

            try:
                before = analyze(f)
                outs = master_file(f, out_dir, settings, progress)
                first = next(iter(outs.values()))
                after = analyze(str(first))
                self._ui(self.write, f"✔ {name}\n   vorher:  {before.text()}\n   nachher: {after.text()}"
                                     f"\n   → {first.parent}")
            except EngineError as e:
                errors += 1
                self._ui(self.write, f"✘ {name}: {e}")
        self._ui(self.progress.set_fraction, 1.0)
        self._ui(self._finish, "Fertig" if not errors else f"Fertig, {errors} Fehler")


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_activate(self):
        win = self.props.active_window or Window(self)
        win.present()

    def do_open(self, files, _n, _hint):
        self.do_activate()
        self.props.active_window.add_files([f.get_path() for f in files])


def main() -> int:
    import sys
    return App().run(sys.argv)
