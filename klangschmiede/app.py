"""GTK4-Oberfläche der Klangschmiede."""

from __future__ import annotations

import json
import math
import os
import threading
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_foreign("cairo")  # für die Frequenzkurve (Paket python3-gi-cairo)
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import __version__  # noqa: E402
from .engine import (AUDIO_EXT, PRESETS, ORIGINAL_PRESET, Cancelled, EngineError, album_targets, analyze,  # noqa: E402
                     master_file, resolve_song_settings, set_cancel_event)
from .comparison import ORIGINAL, render_comparison, save_variant  # noqa: E402
from .blind import PreferenceStore  # noqa: E402

APP_ID = "de.lapeka.Klangschmiede"
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                      "mint-klangschmiede", "einstellungen.json")
REF_PRESET = "Referenzsong angleichen"


class Window(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application):
        super().__init__(application=app, title="Klangschmiede")
        self.set_default_size(1180, 800)
        self.files: list[str] = []
        self.reference: str | None = None
        self.out_dir: str | None = None
        self.busy = False
        self.cancel_event = threading.Event()
        self.status_labels: dict[str, Gtk.Label] = {}
        self.last_out_dir: str | None = None
        self.preview = None
        self.adaptive_result = None
        self.blind_window = None
        self.lyrics_window = None
        self.section_items = []
        self.section_decisions = {}
        self.preferences = PreferenceStore(Path(CONFIG).with_name("hoerpraeferenzen.sqlite3"))
        self.players: dict[str, Gtk.MediaFile] = {}
        self.curves = None
        self.comparison_curves = {}
        self.active_player = None
        self.variant_names = []
        self.closing = False
        self.connect("close-request", self.on_close)

        header = Gtk.HeaderBar()
        about = Gtk.Button(icon_name="help-about-symbolic", tooltip_text="Über")
        about.connect("clicked", self.on_about)
        header.pack_end(about)
        self.lyrics_button = Gtk.Button(label="Liedtext …")
        self.lyrics_button.connect("clicked", self.on_lyrics)
        header.pack_end(self.lyrics_button)
        self.set_titlebar(header)

        # Zwei Spalten: links Songs/Ziel/Ausgabe/Protokoll, rechts Klang + Vorhören
        columns = Gtk.Box(spacing=24, homogeneous=True, margin_top=12, margin_bottom=12,
                          margin_start=16, margin_end=16)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        columns.append(left)
        columns.append(right)
        self.columns = columns
        outer = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        outer.set_child(columns)
        self.set_child(outer)
        root = left

        # --- Dateien -------------------------------------------------------
        root.append(self._heading("Songs (MP3, M4A, WAV …) – auch per Drag & Drop"))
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
        for label, cb in (("Hinzufügen …", self.on_add), ("Ordner …", self.on_add_folder),
                          ("Entfernen", self.on_remove),
                          ("Analysieren", self.on_analyze),
                          ("Automatisch einstellen", self.on_auto)):
            b = Gtk.Button(label=label)
            b.connect("clicked", cb)
            row.append(b)
        root.append(row)

        # --- Preset --------------------------------------------------------
        root.append(self._heading("Ziel"))
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        root.append(grid)
        grid.attach(Gtk.Label(label="Preset:", xalign=0), 0, 0, 1, 1)
        self.preset = Gtk.DropDown.new_from_strings(list(PRESETS))
        grid.attach(self.preset, 1, 0, 1, 1)
        self.preset_info = Gtk.Label(xalign=0, wrap=True)
        grid.attach(self.preset_info, 0, 3, 2, 1)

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

        # --- Korrekturen (rechte Spalte) ----------------------------------
        root = right
        root.append(self._heading("Klang – Suno-Korrekturen"))
        fixes = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2)
        self.cb_highpass = Gtk.CheckButton(label="Rumpeln unter 30 Hz entfernen", active=True)
        self.cb_highs = Gtk.CheckButton(label="Scharfe Höhen / Zischeln zähmen", active=True)
        self.cb_mud = Gtk.CheckButton(label="Matschige Mitten absenken", active=True)
        self.cb_bass = Gtk.CheckButton(label="Bass in Mono (unter 120 Hz)", active=True)
        self.cb_boost = Gtk.CheckButton(label="Dünnen Bass anheben (90 Hz)")
        self.cb_trim = Gtk.CheckButton(label="Stille am Anfang/Ende entfernen", active=True)
        self.cb_presence = Gtk.CheckButton(label="Gesang hervorheben (3 kHz)")
        self.cb_exciter = Gtk.CheckButton(label="Glanz: fehlende Höhen über 16 kHz ergänzen")
        self.cb_dyneq = Gtk.CheckButton(label="Nur bei Bedarf eingreifen (dyn. EQ)", active=True)
        self.cb_dyneq.set_tooltip_text("Schärfe, Matsch und Zischlaute werden nur in den Momenten "
                                       "abgesenkt, in denen sie zu laut sind")
        self.cb_multiband = Gtk.CheckButton(label="Mehrband-Kompression", active=True)
        self.cb_multiband.set_tooltip_text("Bass, Mitten und Höhen getrennt verdichten – kein „Pumpen“")
        self.cb_air = Gtk.CheckButton(label="Luft auf den Seiten (ab 8 kHz)", active=True)
        self.cb_air.set_tooltip_text("Nur das Stereo-Seitensignal wird heller: wirkt breiter, "
                                     "Gesang in der Mitte bleibt unverändert")
        for cb in (self.cb_highpass, self.cb_highs, self.cb_mud, self.cb_bass,
                   self.cb_boost, self.cb_trim, self.cb_presence, self.cb_exciter,
                   self.cb_dyneq, self.cb_multiband, self.cb_air):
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
        grid2.attach(Gtk.Label(label="Stereobreite:", xalign=0), 0, 1, 1, 1)
        grid2.attach(self.width, 1, 1, 1, 1)
        self.intensity = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.intensity.set_value(20)
        self.intensity.set_tooltip_text("0 %: keine Filter oder Pegeländerung; höhere Werte verstärken Klangkorrekturen.")
        grid2.attach(Gtk.Label(label="Mastering-Intensität:", xalign=0), 0, 4, 1, 1)
        grid2.attach(self.intensity, 1, 4, 1, 1)
        self.saturation = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.saturation.set_value(20)
        self.saturation.set_tooltip_text("Sanfte Sättigung: macht den digitalen Klang runder und wärmer")
        grid2.attach(Gtk.Label(label="Wärme:", xalign=0), 0, 2, 1, 1)
        grid2.attach(self.saturation, 1, 2, 1, 1)
        self.fade = Gtk.SpinButton.new_with_range(0, 15, 0.5)
        self.fade.set_value(0)
        self.fade.set_tooltip_text("0 = aus. Praktisch, wenn ein Suno-Song abrupt endet.")
        fade_box = Gtk.Box(spacing=6)
        fade_box.append(self.fade)
        fade_box.append(Gtk.Label(label="Sekunden (0 = aus)"))
        grid2.attach(Gtk.Label(label="Ausblenden am Ende:", xalign=0), 0, 3, 1, 1)
        grid2.attach(fade_box, 1, 3, 1, 1)

        # --- Profi-Modus ---------------------------------------------------
        root.append(self._heading("Profi-Modus – Spuren einzeln bearbeiten"))
        pro = Gtk.Box(spacing=8)
        self.cb_stems = Gtk.CheckButton(label="Stem-Trennung (Gesang/Drums/Bass/Rest)", sensitive=False)
        self.cb_stems.set_tooltip_text("Der Song wird per KI (Demucs) in vier Spuren zerlegt, jede wird "
                                       "einzeln bearbeitet und neu gemischt. Dauert ca. 1–2 Minuten pro Song.")
        pro.append(self.cb_stems)
        self.stems_state = Gtk.Label(label="wird geprüft …", xalign=0)
        self.stems_state.add_css_class("dim-label")
        pro.append(self.stems_state)
        root.append(pro)
        self.stems_install = Gtk.Button(label="Profi-Modus installieren … (ca. 1,2 GB)", visible=False,
                                        halign=Gtk.Align.START)
        self.stems_install.connect("clicked", self.on_install_stems)
        root.append(self.stems_install)
        grid3 = Gtk.Grid(column_spacing=12, row_spacing=4)
        self.vocal_gain = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -3, 3, 0.5)
        self.vocal_gain.set_value(0)
        self.vocal_gain.add_mark(0, Gtk.PositionType.BOTTOM, None)
        self.vocal_gain.set_hexpand(True)
        self.punch = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.punch.set_value(50)
        grid3.attach(Gtk.Label(label="Gesang:", xalign=0), 0, 0, 1, 1)
        grid3.attach(self.vocal_gain, 1, 0, 1, 1)
        grid3.attach(Gtk.Label(label="Drum-Punch:", xalign=0), 0, 1, 1, 1)
        grid3.attach(self.punch, 1, 1, 1, 1)
        self.vocal_clean = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.vocal_clean.set_value(50)
        self.vocal_clean.set_tooltip_text("Mindert leises Rauschen und digitales Flirren nur in der Stimme")
        grid3.attach(Gtk.Label(label="Gesang säubern:", xalign=0), 0, 2, 1, 1)
        grid3.attach(self.vocal_clean, 1, 2, 1, 1)
        self.stem_quality = Gtk.DropDown.new_from_strings(["schnell", "hoch (ca. 4× länger)"])
        self.stem_quality.set_tooltip_text("„hoch“ nutzt vier feinjustierte Modelle – sauberer getrennter "
                                           "Gesang, dauert aber etwa viermal so lange")
        self.stem_quality.set_halign(Gtk.Align.START)
        grid3.attach(Gtk.Label(label="Trennqualität:", xalign=0), 0, 4, 1, 1)
        grid3.attach(self.stem_quality, 1, 4, 1, 1)
        extras = Gtk.Box(spacing=12)
        self.cb_instrumental = Gtk.CheckButton(label="Instrumental-Version zusätzlich")
        self.cb_instrumental.set_tooltip_text("Gemasterte Fassung ohne Gesang, z. B. als Hintergrundmusik")
        self.cb_export_stems = Gtk.CheckButton(label="Spuren als WAV speichern")
        self.cb_export_stems.set_tooltip_text("Gesang, Drums, Bass und Rest einzeln – Ordner „<Song>_spuren“")
        extras.append(self.cb_instrumental)
        extras.append(self.cb_export_stems)
        grid3.attach(extras, 0, 3, 2, 1)
        self.stems_controls = grid3
        grid3.set_sensitive(False)
        root.append(grid3)
        self.stems_ready = False
        self.cb_stems.connect("toggled", lambda cb: grid3.set_sensitive(cb.get_active() and self.stems_ready))
        threading.Thread(target=self._check_stems, daemon=True).start()

        # --- Vorhören ------------------------------------------------------
        root.append(self._heading("Vorhören (A = Original, B = Master)"))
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
        compare_row = Gtk.Box(spacing=6)
        self.compare_presets = [name for name in PRESETS if name != REF_PRESET]
        self.compare_profile = Gtk.DropDown.new_from_strings(self.compare_presets)
        self.compare_profile.set_selected(self.compare_presets.index("Studio Master"))
        self.compare_profile.set_hexpand(True)
        self.compare_profile.set_tooltip_text("Zusätzliches Profil: Original, aktuelle Einstellung und Intelligent vergleichen")
        self.compare_build = Gtk.Button(label="Varianten vergleichen")
        self.compare_build.connect("clicked", self.on_compare_preview)
        compare_row.append(self.compare_build)
        compare_row.append(self.compare_profile)
        root.append(compare_row)
        adaptive_row = Gtk.Box(spacing=6)
        self.adaptive_build = Gtk.Button(label="Adaptiver Assistent")
        self.adaptive_build.set_tooltip_text("Testet schonende EQ-Intensitäten; verwendet keine manuelle Stem-, Album- oder Referenzbearbeitung")
        self.adaptive_build.connect("clicked", self.on_adaptive_preview)
        adaptive_row.append(self.adaptive_build)
        adaptive_row.append(Gtk.Label(label="Max. Intensität:"))
        self.adaptive_max = Gtk.SpinButton.new_with_range(5, 50, 5)
        self.adaptive_max.set_value(35)
        adaptive_row.append(self.adaptive_max)
        adaptive_row.append(Gtk.Label(label="%"))
        root.append(adaptive_row)
        self.adaptive_summary = Gtk.Label(xalign=0, wrap=True)
        self.adaptive_summary.set_visible(False)
        root.append(self.adaptive_summary)
        self.adaptive_expander = Gtk.Expander(label="Kandidaten und Auswahlgrund")
        self.adaptive_details = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.adaptive_expander.set_child(self.adaptive_details)
        self.adaptive_expander.set_visible(False)
        root.append(self.adaptive_expander)
        blind_row = Gtk.Box(spacing=6)
        self.blind_button = Gtk.Button(label="Blindhörvergleich")
        self.blind_button.set_sensitive(False)
        self.blind_button.connect("clicked", self.on_blind)
        blind_row.append(self.blind_button)
        self.preferences_button = Gtk.Button(label="Hörpräferenzen …")
        self.preferences_button.connect("clicked", self.on_preferences)
        blind_row.append(self.preferences_button)
        root.append(blind_row)
        self.section_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        section_row = Gtk.Box(spacing=6)
        self.section_select = Gtk.DropDown.new_from_strings([])
        self.section_select.set_hexpand(True)
        section_row.append(self.section_select)
        self.section_button = Gtk.Button(label="Abschnitt prüfen")
        self.section_button.connect("clicked", self.on_section)
        section_row.append(self.section_button)
        self.section_box.append(section_row)
        self.section_info = Gtk.Label(xalign=0, wrap=True)
        self.section_box.append(self.section_info)
        self.section_apply = Gtk.Button(label="Nur akzeptierte Abschnitte vorbereiten")
        self.section_apply.connect("clicked", self.on_section_apply)
        self.section_box.append(self.section_apply)
        self.section_box.set_visible(False)
        root.append(self.section_box)
        self.preference_hint = Gtk.Label(xalign=0, wrap=True)
        self.preference_hint.set_visible(False)
        root.append(self.preference_hint)
        choose_row = Gtk.Box(spacing=6)
        choose_row.append(Gtk.Label(label="B:"))
        self.compare_select = Gtk.DropDown.new_from_strings([])
        self.compare_select.set_hexpand(True)
        self.compare_select.set_sensitive(False)
        self.compare_select.connect("notify::selected", self.on_variant_selected)
        choose_row.append(self.compare_select)
        self.save_variant_button = Gtk.Button(label="B speichern")
        self.save_variant_button.set_tooltip_text("Speichert den vollständigen Export der gewählten Variante, nicht den angeglichenen Ausschnitt")
        self.save_variant_button.set_sensitive(False)
        self.save_variant_button.connect("clicked", self.on_save_variant)
        choose_row.append(self.save_variant_button)
        root.append(choose_row)
        pv2 = Gtk.Box(spacing=12)
        self.cb_level = Gtk.CheckButton(label="Gleich laut vergleichen", active=True)
        self.cb_level.set_tooltip_text("Sonst klingt der Master nur deshalb besser, weil er lauter ist")
        pv2.append(self.cb_level)
        pv2.append(Gtk.Label(label="Ausschnitt ab:"))
        self.pv_pos = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 90, 5)
        self.pv_pos.set_value(40)
        self.pv_pos.set_hexpand(True)
        pv2.append(self.pv_pos)
        root.append(pv2)
        self.pv_info = Gtk.Label(label="Tipp: Leertaste spielt ab, Taste A/B wechselt.", xalign=0, wrap=True)
        self.pv_info.add_css_class("dim-label")
        root.append(self.pv_info)
        self.curve_area = Gtk.DrawingArea(content_height=170, hexpand=True)
        self.curve_area.set_draw_func(self.draw_curves)
        root.append(self.curve_area)
        self.quality_summary = Gtk.Label(label="Qualitätsanalyse nach Vorschau verfügbar.", xalign=0, wrap=True)
        self.quality_summary.add_css_class("dim-label")
        root.append(self.quality_summary)
        self.quality_expander = Gtk.Expander(label="Klangveränderungen und Empfehlung")
        self.quality_details = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.quality_details.set_margin_start(8)
        self.quality_details.set_margin_top(6)
        self.quality_expander.set_child(self.quality_details)
        self.quality_expander.set_sensitive(False)
        root.append(self.quality_expander)
        self.external_quality_button = Gtk.Button(label="Vorhandenen Master analysieren …")
        self.external_quality_button.set_tooltip_text("Markierten Song mit einer bereits bearbeiteten Datei vergleichen; keine neue Bearbeitung")
        self.external_quality_button.connect("clicked", self.on_external_quality)
        root.append(self.external_quality_button)
        self.diagnostic_button = Gtk.Button(label="Zeitliche Klangdiagnose …")
        self.diagnostic_button.set_tooltip_text("Messbare Klangauffälligkeiten mit Zeitstempeln, ohne Bearbeitung")
        self.diagnostic_button.connect("clicked", self.on_diagnostic)
        root.append(self.diagnostic_button)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)

        # --- Ausgabe (linke Spalte) ---------------------------------------
        root = left
        root.append(self._heading("Ausgabe"))
        out = Gtk.Box(spacing=12)
        opts = Gtk.Box(spacing=12)
        dir_box = Gtk.Box(spacing=8)
        self.cb_wav = Gtk.CheckButton(label="WAV 24 Bit", active=True)
        self.cb_flac = Gtk.CheckButton(label="FLAC")
        self.cb_mp3 = Gtk.CheckButton(label="MP3 320 kbps", active=True)
        self.cb_wav16 = Gtk.CheckButton(label="WAV 16 Bit")
        self.cb_wav16.set_tooltip_text("Mit Dither – für DistroKid & Co., falls 16 Bit verlangt wird")
        for cb in (self.cb_wav, self.cb_wav16, self.cb_flac, self.cb_mp3):
            out.append(cb)
        self.cb_auto_batch = Gtk.CheckButton(label="Jeden Song automatisch einstellen")
        self.cb_auto_batch.set_tooltip_text("Beim Mastern mehrerer Songs bekommt jeder seine eigene Empfehlung")
        opts.append(self.cb_auto_batch)
        self.cb_album = Gtk.CheckButton(label="Album-Modus")
        self.cb_album.set_tooltip_text("Lautheitsunterschiede zwischen den Songs bleiben erhalten "
                                       "(Ballade bleibt leiser als der Party-Song, max. ±3 LU)")
        opts.append(self.cb_album)
        self.dir_button = Gtk.Button(label="Zielordner …")
        self.dir_button.connect("clicked", self.on_pick_dir)
        dir_box.append(self.dir_button)
        self.dir_label = Gtk.Label(label="Unterordner „klangschmiede“ neben dem Song",
                                   xalign=0, ellipsize=3, hexpand=True)
        dir_box.append(self.dir_label)
        root.append(out)
        root.append(opts)
        root.append(dir_box)

        # --- Ordner überwachen --------------------------------------------
        watch_box = Gtk.Box(spacing=8)
        self.watch_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.watch_switch.connect("notify::active", self.on_watch_toggle)
        watch_box.append(self.watch_switch)
        watch_box.append(Gtk.Label(label="Ordner überwachen:"))
        self.watch_button = Gtk.Button(label="Ordner wählen …")
        self.watch_button.connect("clicked", self.on_pick_watch)
        watch_box.append(self.watch_button)
        self.watch_label = Gtk.Label(label="z. B. Downloads",
                                     xalign=0, ellipsize=3, hexpand=True)
        self.watch_label.add_css_class("dim-label")
        self.watch_switch.set_tooltip_text("Neue Songs in diesem Ordner werden automatisch gemastert")
        watch_box.append(self.watch_label)
        root.append(watch_box)
        self.watch_folder = os.path.expanduser("~/Downloads") if os.path.isdir(
            os.path.expanduser("~/Downloads")) else None
        self.watcher = None
        self.watch_queue: list[str] = []
        if self.watch_folder:
            self.watch_label.set_text(self.watch_folder)

        # --- Start + Fortschritt ------------------------------------------
        self.start = Gtk.Button(label="Mastern starten")
        self.start.add_css_class("suggested-action")
        self.start.connect("clicked", self.on_start)
        self.cancel = Gtk.Button(label="Abbrechen", sensitive=False)
        self.cancel.add_css_class("destructive-action")
        self.cancel.connect("clicked", lambda _b: (self.cancel_event.set(),
                                                   self.progress.set_text("Wird abgebrochen …")))
        run_box = Gtk.Box(spacing=6, homogeneous=False)
        self.start.set_hexpand(True)
        run_box.append(self.start)
        run_box.append(self.cancel)
        self.open_result = Gtk.Button(icon_name="folder-open-symbolic", sensitive=False,
                                      tooltip_text="Ordner mit den fertigen Songs öffnen")
        self.open_result.connect("clicked", self.on_open_result)
        run_box.append(self.open_result)
        root.append(run_box)
        self.progress = Gtk.ProgressBar(show_text=True, text="Bereit")
        root.append(self.progress)

        self.log = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                left_margin=8, right_margin=8, top_margin=6, bottom_margin=6)
        log_scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=180)
        log_scroll.set_child(self.log)
        root.append(log_scroll)

        self.vocal_gain.set_draw_value(True)
        self.vocal_gain.set_value_pos(Gtk.PositionType.RIGHT)
        self.vocal_gain.set_digits(1)
        self.vocal_gain.set_format_value_func(lambda _s, v: f"{v:+.1f} dB")
        for scale, fmt in ((self.compression, "{:.0f} %"), (self.width, "{:.0f} %"),
                           (self.punch, "{:.0f} %"), (self.vocal_clean, "{:.0f} %"),
                           (self.saturation, "{:.0f} %"), (self.intensity, "{:.0f} %"),
                           (self.strength, "{:.0f} %"), (self.pv_pos, "{:.0f} %")):
            scale.set_draw_value(True)
            scale.set_value_pos(Gtk.PositionType.RIGHT)
            scale.set_digits(0)
            scale.set_format_value_func(lambda _s, v, f=fmt: f.format(v))
        self.preset.connect("notify::selected", self.on_preset)
        self.on_preset()
        self.load_settings()
        from .easy_ui import EasyPage
        self.set_child(None)
        self.mode_stack = Gtk.Stack(hhomogeneous=False,vhomogeneous=False)
        self.mode_stack.add_named(outer,"expert")
        self.easy_page = EasyPage(self)
        self.mode_stack.add_named(self.easy_page,"easy")
        self.mode_stack.set_visible_child_name("easy")
        self.set_child(self.mode_stack)
        self.expert_toggle = Gtk.ToggleButton(label="Expertenmodus")
        self.expert_toggle.connect("toggled",self._mode_changed)
        header.pack_start(self.expert_toggle)
        self.easy_page.set_ai_ready(self.stems_ready)

    def _mode_changed(self,button):
        if button.get_active():
            self.easy_page.pause()
            if self.easy_page.source:
                self.add_files(self.easy_page.sources)
                if self.easy_page.source in self.files:
                    self.listbox.select_row(self.listbox.get_row_at_index(self.files.index(self.easy_page.source)))
            self.mode_stack.set_visible_child_name("expert")
            button.set_label("Zur Automatik")
        else:
            for media in self.players.values():
                media.pause()
            self.play.set_icon_name("media-playback-start-symbolic")
            self.mode_stack.set_visible_child_name("easy")
            button.set_label("Expertenmodus")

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

    @staticmethod
    def expand_paths(paths) -> list[str]:
        """Dateien direkt, Ordner rekursiv (ohne eigene Ausgabeordner „klangschmiede“)."""
        out = []
        for p in paths:
            if not p:
                continue
            if os.path.isdir(p):
                for base, dirs, names in os.walk(p):
                    dirs[:] = sorted(d for d in dirs if d != "klangschmiede" and not d.startswith("."))
                    out += [os.path.join(base, n) for n in sorted(names)
                            if "_klangschmiede" not in n]
            else:
                out.append(p)
        return [p for p in out if Path(p).suffix.lower() in AUDIO_EXT]

    def add_files(self, paths) -> None:
        for p in self.expand_paths(paths):
            if p in self.files:
                continue
            self.files.append(p)
            row = Gtk.Box(spacing=8, margin_start=8, margin_end=8, margin_top=4, margin_bottom=4)
            row.append(Gtk.Label(label=Path(p).name, xalign=0, hexpand=True, ellipsize=3))
            status = Gtk.Label(label="", xalign=1)
            status.add_css_class("dim-label")
            row.append(status)
            self.status_labels[p] = status
            self.listbox.append(row)

    def set_status(self, path: str, text: str) -> None:
        label = self.status_labels.get(path)
        if label is not None:
            label.set_text(text)

    def preset_name(self) -> str:
        return list(PRESETS)[self.preset.get_selected()]

    def current_settings(self):
        formats = tuple(f for f, cb in (("wav", self.cb_wav), ("wav16", self.cb_wav16),
                                        ("flac", self.cb_flac), ("mp3", self.cb_mp3))
                        if cb.get_active())
        name = self.preset_name()
        return replace(
            PRESETS[name],
            highpass=self.cb_highpass.get_active(),
            tame_highs=self.cb_highs.get_active(),
            demud=self.cb_mud.get_active(),
            mono_bass=self.cb_bass.get_active(),
            bass_boost=self.cb_boost.get_active(),
            presence=self.cb_presence.get_active(),
            exciter=self.cb_exciter.get_active(),
            dynamic_eq=self.cb_dyneq.get_active(),
            multiband=self.cb_multiband.get_active(),
            air=self.cb_air.get_active(),
            saturation=self.saturation.get_value() / 100,
            intensity=self.intensity.get_value() / 100,
            stems=self.cb_stems.get_active() and self.stems_ready,
            vocal_gain=self.vocal_gain.get_value(),
            punch=self.punch.get_value() / 100,
            vocal_clean=self.vocal_clean.get_value() / 100,
            stem_quality="hoch" if self.stem_quality.get_selected() == 1 else "schnell",
            instrumental=self.cb_instrumental.get_active(),
            export_stems=self.cb_export_stems.get_active(),
            trim_silence=self.cb_trim.get_active(),
            fade_out=self.fade.get_value(),
            compression=self.compression.get_value() / 100,
            width=self.width.get_value() / 100,
            reference=self.reference if name == REF_PRESET else None,
            match_strength=self.strength.get_value() / 100,
            formats=formats,
        )

    def _open_files(self, title: str, multiple: bool, callback) -> None:
        dialog = Gtk.FileDialog(title=title)
        dialog.set_accept_label("Hinzufügen")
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

    def on_add_folder(self, _b) -> None:
        dialog = Gtk.FileDialog(title="Ordner mit Songs hinzufügen")

        def done(dlg, res):
            try:
                self.add_files([dlg.select_folder_finish(res).get_path()])
            except GLib.Error:
                pass
        dialog.select_folder(self, None, done)

    def on_open_result(self, _b) -> None:
        if self.last_out_dir and os.path.isdir(self.last_out_dir):
            Gtk.FileLauncher(file=Gio.File.new_for_path(self.last_out_dir)).launch(self, None, None)

    def on_remove(self, _b) -> None:
        row = self.listbox.get_selected_row()
        if row is not None:
            path = self.files.pop(row.get_index())
            self.status_labels.pop(path, None)
            self.listbox.remove(row)

    def on_preset(self, *_args) -> None:
        name = self.preset_name()
        is_ref = name == REF_PRESET
        for w in (self.ref_button, self.ref_label, self.strength, self.strength_label):
            w.set_visible(is_ref)
        if not hasattr(self, "intensity"):
            return
        preset = PRESETS[name]
        if preset.bypass:
            info = "Keine Klang- oder Pegelbearbeitung; nur Ausgabeformat."
        elif preset.preserve_level:
            info = "Originalpegel erhalten; bei Bedarf Spitzenpegel durch konstante Absenkung schützen."
        elif preset.preserve_dynamics:
            info = "Zielpegel nur soweit ohne Limiter möglich; Dynamik bleibt Vorrang."
        else:
            info = "Klassisches Mastering mit festem Lautheitsziel und Limiter."
        self.preset_info.set_text(info)
        for field, cb in (("highpass", self.cb_highpass), ("tame_highs", self.cb_highs),
                          ("demud", self.cb_mud), ("mono_bass", self.cb_bass),
                          ("bass_boost", self.cb_boost), ("presence", self.cb_presence),
                          ("exciter", self.cb_exciter), ("dynamic_eq", self.cb_dyneq),
                          ("multiband", self.cb_multiband), ("air", self.cb_air),
                          ("trim_silence", self.cb_trim)):
            cb.set_active(getattr(preset, field))
        for field, scale in (("compression", self.compression), ("width", self.width),
                             ("saturation", self.saturation), ("intensity", self.intensity),
                             ("match_strength", self.strength)):
            scale.set_value(getattr(preset, field) * 100)
        self.fade.set_value(preset.fade_out)
        if name == ORIGINAL_PRESET:
            self.cb_stems.set_active(False)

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
                self.easy_page.refresh_destination()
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
        self._run_background(self._master_worker, list(self.files), settings,
                             self.cb_auto_batch.get_active(), self.cb_album.get_active())

    def on_lyrics(self, _button):
        if self.busy or self.blind_window:
            return
        if self.lyrics_window:
            self.lyrics_window.present()
            return
        from .lyrics_ui import LyricsWindow
        source = self._selected_file() if self.expert_toggle.get_active() else self.easy_page.source

        def open_lyrics(paths):
            if paths and paths[0] and not self.busy and not self.blind_window:
                if self.lyrics_window is None:
                    self.lyrics_window = LyricsWindow(self, paths[0])
                    self.lyrics_window.present()

        if source:
            open_lyrics([source])
        else:
            self._open_files("Song für Liedtexterkennung wählen", False, open_lyrics)

    def on_about(self, _b) -> None:
        Gtk.AboutDialog(transient_for=self, modal=True, program_name="Klangschmiede",
                        version=__version__, logo_icon_name="mint-klangschmiede",
                        comments="Mastering für Suno-Songs: Pegel, Klang, Stereobild.",
                        website="https://github.com/lapeka1979/mint-klangschmiede",
                        license_type=Gtk.License.MIT_X11).present()

    # ------------------------------------------------------------- empfehlung
    def on_auto(self, _b) -> None:
        src = self._selected_file()
        if not src:
            self.write("Bitte zuerst einen Song hinzufügen.")
            return
        if not self.busy:
            self._run_background(self._auto_worker, src)

    def _auto_worker(self, src) -> None:
        self._ui(self.progress.set_text, f"Analysiere {Path(src).name} …")
        self._ui(self.progress.pulse)
        try:
            from .advisor import recommend
            adv = recommend(src, conservative=True)
            self._ui(self._apply_advice, adv, Path(src).name)
        except Exception as e:
            self._ui(self.write, f"Automatische Einstellung fehlgeschlagen: {e}")
        self._ui(self._finish, "Bereit")

    def _apply_advice(self, adv, name) -> None:
        c = adv.changes
        for key, cb in (("highpass", self.cb_highpass), ("tame_highs", self.cb_highs),
                        ("demud", self.cb_mud), ("mono_bass", self.cb_bass),
                        ("bass_boost", self.cb_boost), ("exciter", self.cb_exciter)):
            if key in c:
                cb.set_active(bool(c[key]))
        if "compression" in c:
            self.compression.set_value(c["compression"] * 100)
        if "width" in c:
            self.width.set_value(c["width"] * 100)
        self.write(f"Empfehlung für {name}:\n  • " + "\n  • ".join(adv.notes)
                   + "\n  → Einstellungen übernommen. Mit „Vorschau erstellen“ anhören.")
        self.last_advice = adv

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
        self.active_player = None
        self.play.set_icon_name("media-playback-start-symbolic")

    def on_build_preview(self, _b) -> None:
        self._start_preview(multiple=False)

    def on_compare_preview(self, _b) -> None:
        self._start_preview(multiple=True)

    def on_adaptive_preview(self, _b):
        src = self._selected_file()
        if not src or self.busy:
            if not src:
                self.write("Bitte zuerst einen Song hinzufügen.")
            return
        formats = self.current_settings().formats
        fmt = formats[0] if formats else "wav"
        self._stop_players()
        for w in (self.btn_a, self.btn_b, self.play, self.pv_build, self.compare_build,
                  self.adaptive_build, self.compare_select, self.save_variant_button):
            w.set_sensitive(False)
        self._run_background(self._adaptive_worker, src, fmt, self.adaptive_max.get_value_as_int(),
                             self.pv_pos.get_value() / 100, self.cb_level.get_active())

    def _adaptive_worker(self, src, fmt, maximum, start, level):
        from .adaptive import render_adaptive
        result = None
        def progress(msg, frac):
            self._ui(self.progress.set_fraction, frac)
            self._ui(self.progress.set_text, msg)
        try:
            result = render_adaptive(src, fmt, maximum, start_fraction=start,
                                     level_match=level, progress=progress)
            comparison = result.comparison
            curves = self._comparison_spectra(comparison)
            if self.closing:
                return
            self._ui(self._preview_ready, comparison, curves, result)
            result = None
        except Cancelled:
            self._ui(self.write, "Adaptiver Hörvergleich abgebrochen.")
        except Exception as e:
            self._ui(self.write, f"Adaptiver Hörvergleich fehlgeschlagen: {e}")
        finally:
            if result:
                result.cleanup()
            self._ui(self._finish, "Bereit")

    def _comparison_spectra(self, comparison):
        curves = {}
        try:
            from .match import spectrum_curve
            f, a = spectrum_curve(str(comparison.original))
            for name in comparison.exports:
                _, b = spectrum_curve(str(comparison.clips[name]))
                curves[name] = (f, a, b)
        except Exception as e:
            self._ui(self.write, f"Frequenzkurve nicht verfügbar: {e}")
        return curves

    def _start_preview(self, multiple: bool) -> None:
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
        variants = {f"Aktuell: {self.preset_name()}": settings}
        if multiple:
            chosen = self.compare_presets[self.compare_profile.get_selected()]
            for name in dict.fromkeys(("Intelligent", chosen)):
                preset = replace(PRESETS[name], formats=settings.formats)
                if preset not in variants.values():
                    variants[name] = preset
        self._stop_players()
        for w in (self.btn_a, self.btn_b, self.play, self.pv_build, self.compare_build,
                  self.compare_select, self.save_variant_button):
            w.set_sensitive(False)
        self._run_background(self._preview_worker, src, variants,
                             self.pv_pos.get_value() / 100, self.cb_level.get_active(),
                             self.cb_auto_batch.get_active(),
                             list(self.files) if self.cb_album.get_active() else [])

    def _preview_worker(self, src, variants, start, level, auto=False, album_files=None) -> None:
        comparison = None
        def progress(msg, frac):
            self._ui(self.progress.set_fraction, frac)
            self._ui(self.progress.set_text, f"Vorschau: {msg}")
        try:
            effective = {}
            for name, settings in variants.items():
                targets = {}
                if album_files and len(album_files) > 1:
                    try:
                        targets = album_targets(album_files, settings)
                    except Cancelled:
                        raise
                    except EngineError as e:
                        self._ui(self.write, f"Album-Messung fehlgeschlagen, normaler Modus: {e}")
                effective[name] = resolve_song_settings(src, settings, auto, targets)
            comparison = render_comparison(src, effective, start_fraction=start,
                                           level_match=level, progress=progress)
            curves = self._comparison_spectra(comparison)
            if self.closing:
                return
            self._ui(self._preview_ready, comparison, curves)
            comparison = None  # Eigentum an UI übergeben
        except Cancelled:
            self._ui(self.write, "Vorschau abgebrochen.")
        except Exception as e:
            self._ui(self.write, f"Vorschau fehlgeschlagen: {e}")
        finally:
            if comparison:
                comparison.cleanup()
            self._ui(self._finish, "Bereit")

    def _preview_ready(self, comparison, curves, adaptive=None) -> None:
        if self.closing:
            comparison.cleanup()
            return
        self._stop_players()
        if self.preview:
            self.preview.cleanup()
        self.preview = comparison
        self.adaptive_result = adaptive
        from .section import sections
        self.section_items = sections(adaptive)
        self.section_decisions = {}
        self._refresh_sections()
        self.comparison_curves = curves
        self.variant_names = list(comparison.exports)
        self.compare_select.set_model(Gtk.StringList.new(self.variant_names))
        self.compare_select.set_selected(self.variant_names.index(adaptive.recommended)
                                         if adaptive and adaptive.recommended in self.variant_names else 0)
        self.adaptive_summary.set_visible(adaptive is not None)
        self.adaptive_expander.set_visible(adaptive is not None)
        if adaptive:
            self.adaptive_summary.set_text(f"Hörvorschlag: {adaptive.recommended or ORIGINAL} – {adaptive.reason}")
            self.adaptive_details.set_text(adaptive.text())
            (self.btn_a if adaptive.recommended is None else self.btn_b).set_active(True)
        self.players = {name: Gtk.MediaFile.new_for_filename(str(path))
                        for name, path in comparison.clips.items()}
        for m in self.players.values():
            m.set_loop(True)
        self.active_player = self._active()
        for w in (self.btn_a, self.btn_b, self.play, self.pv_build, self.compare_build,
                  self.compare_select, self.save_variant_button, self.adaptive_build):
            w.set_sensitive(True)
        self._update_comparison()
        self._refresh_preferences()
        self.blind_button.set_sensitive(comparison.matched)

    def _selected_variant(self):
        index = self.compare_select.get_selected()
        return self.variant_names[index] if index < len(self.variant_names) else None

    def _active(self):
        return ORIGINAL if self.btn_a.get_active() else self._selected_variant()

    def _update_comparison(self):
        pv = self.preview
        name = self._selected_variant()
        if not pv or not name:
            return
        self.curves = self.comparison_curves.get(name)
        self.curve_area.queue_draw()
        hint = "Alle Varianten gleich laut (nur Wiedergabe)." if pv.matched else "Originalpegel (keine Lautheitsangleichung)."
        self.pv_info.set_text(
            f"{Path(pv.source).name} · {pv.format.upper()} · ab {pv.source_start:.1f} s\n"
            f"Original (ganzer Song): {pv.full_analyses[ORIGINAL].text()}\n"
            f"{name}: {pv.full_analyses[name].text()}\n{hint}")

        report = pv.reports.get(name)
        if report:
            self.quality_summary.set_text(report.summary())
            self.quality_details.set_text(report.text())
            self.quality_expander.set_sensitive(True)
        else:
            self.quality_summary.set_text("Qualitätsanalyse nicht verfügbar.")
            self.quality_details.set_text(pv.report_errors.get(name, "Keine Messdaten."))
            self.quality_expander.set_sensitive(bool(pv.report_errors.get(name)))

    def on_diagnostic(self, _button):
        if self.busy or self.blind_window:
            return
        src = self._selected_file()
        if not src:
            self.write("Bitte zuerst einen Song auswählen.")
            return
        self._run_background(self._diagnostic_worker, src)

    def _diagnostic_worker(self, src):
        from .diagnostics import inspect
        try:
            self._ui(self.progress.set_text, "Zeitliche Klangdiagnose …")
            result = inspect(src)
            self._ui(self._show_diagnostic, src, result)
        except Cancelled:
            self._ui(self.write, "Klangdiagnose abgebrochen.")
        except (EngineError, OSError, ValueError, MemoryError) as e:
            self._ui(self.write, f"Klangdiagnose fehlgeschlagen: {e}")
        finally:
            self._ui(self._finish, "Bereit")

    def _show_diagnostic(self, src, result):
        if self.closing:
            return
        dialog = Gtk.Window(title="Zeitliche Klangdiagnose", transient_for=self, modal=True)
        dialog.set_default_size(700, 550)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_start=14, margin_end=14, margin_top=14, margin_bottom=14)
        box.append(Gtk.Label(label=Path(src).name, xalign=0, wrap=True))
        detail = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        detail.get_buffer().set_text(result.text())
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(detail)
        box.append(scroll)
        from .diagnostics import LABELS
        events = []
        def fill_events(all_hints=False):
            events[:] = [(r.start,r.end,LABELS[r.band]) for r in result.regions]
            events.extend((h.start,h.end,h.label) for h in (result.hints if all_hints else result.highlight_hints()))
            events.sort(key=lambda e:(e[0],e[1],e[2]))
        fill_events()
        if events:
            box.append(Gtk.Label(label="Hörstelle für die nächste 30-s-Vorschau auswählen:",xalign=0,wrap=True))
            def event_labels():
                return [f"{a:.2f}–{b:.2f} s · {label}" for a,b,label in events]
            choices = Gtk.DropDown.new_from_strings(event_labels())
            choices.set_hexpand(True)
            box.append(choices)
            if len(result.hints)>len(result.highlight_hints()):
                all_events = Gtk.CheckButton(label="Alle kurzen Messereignisse anzeigen")
                def toggle(cb):
                    full = cb.get_active()
                    fill_events(full)
                    detail.get_buffer().set_text(result.text(all_hints=full))
                    choices.set_model(Gtk.StringList.new(event_labels()))
                    choices.set_selected(0)
                all_events.connect("toggled",toggle)
                box.append(all_events)
            jump = Gtk.Button(label="Vorschauposition übernehmen")
            def select(*_):
                if self._selected_file() != src:
                    self.write("Bitte zuerst die analysierte Datei auswählen.")
                    return
                index = choices.get_selected()
                if index >= len(events) or result.seconds <= 0:
                    return
                a,b,_ = events[index]
                start = max(0, min(result.seconds-30, (a+b)/2-15))
                self.pv_pos.set_value(100 * start / result.seconds)
                self.write("Vorschauposition gesetzt. Für diese Hörstelle reguläre Vorschau oder Variantenvergleich neu erstellen.")
                dialog.close()
            jump.connect("clicked", select)
            box.append(jump)
        close = Gtk.Button(label="Schließen")
        close.connect("clicked", lambda *_: dialog.close())
        box.append(close)
        dialog.set_child(box)
        dialog.present()

    def on_external_quality(self, _b):
        if self.busy:
            return
        original = self._selected_file()
        if not original:
            self.write("Bitte zuerst den Originalsong in der Liste auswählen.")
            return

        def chosen(paths):
            if paths and not self.busy and not self.closing:
                self._run_background(self._external_quality_worker, original, paths[0])
        self._open_files("Bereits bearbeiteten Master wählen", False, chosen)

    def _external_quality_worker(self, original, master):
        from .quality import compare_files
        try:
            self._ui(self.progress.set_text, "Vergleiche vorhandene Dateien …")
            result = compare_files(original, master)
            self._ui(self._show_external_quality, original, master, result)
        except Cancelled:
            self._ui(self.write, "Qualitätsvergleich abgebrochen.")
        except (EngineError, OSError, ValueError, MemoryError) as e:
            self._ui(self.write, f"Qualitätsvergleich fehlgeschlagen: {e}")
        finally:
            self._ui(self._finish, "Bereit")

    def _show_external_quality(self, original, master, report):
        if self.closing:
            return
        dialog = Gtk.Window(title="Qualitätsvergleich – vorhandene Dateien",
                            transient_for=self, modal=True)
        dialog.set_default_size(700, 620)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                          margin_start=14, margin_end=14, margin_top=14, margin_bottom=14)
        title = Gtk.Label(label=f"Original: {Path(original).name}\nMaster: {Path(master).name}",
                          xalign=0, wrap=True, selectable=True)
        content.append(title)
        hint = Gtk.Label(label="Beide Dateien ab 0 s, gemeinsamer Zeitraum. Bei geschnittenen Dateien "
                               "muss der Zeitversatz für einen genauen Vergleich bekannt sein (CLI).",
                         xalign=0, wrap=True)
        hint.add_css_class("dim-label")
        content.append(hint)
        detail = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        detail.get_buffer().set_text(report.text())
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(detail)
        content.append(scroll)
        close = Gtk.Button(label="Schließen", halign=Gtk.Align.END)
        close.connect("clicked", lambda *_: dialog.close())
        content.append(close)
        dialog.set_child(content)
        dialog.present()

    def _refresh_preferences(self):
        self.preference_hint.set_visible(self.adaptive_result is not None)
        if self.adaptive_result is not None:
            try:
                self.preference_hint.set_text(self.preferences.summary(self.preview.format, self.adaptive_result) + "\n" + self.preferences.section_summary(self.preview.format))
            except Exception as e:
                self.preference_hint.set_text(f"Hörpräferenzen nicht lesbar: {e}")

    def on_preferences(self, _button):
        if self.busy or self.blind_window:
            return
        dialog = Gtk.Window(title="Lokale Hörpräferenzen", transient_for=self, modal=True)
        dialog.set_default_size(540, 300)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16,
                      margin_bottom=16, margin_start=16, margin_end=16)
        dialog.set_child(box)
        info = Gtk.Label(xalign=0, wrap=True, selectable=True)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(info)
        box.append(scroll)
        def refresh():
            try:
                info.set_text("Adaptive Blindbewertungen, Abschnittsentscheidungen und Automatik-Hörurteile werden lokal gespeichert. "
                              "Keine Audiodateien oder Dateinamen. Seit 3.8 lernt die Automatik getrennt nach messbarem Klangcharakter. Frühere Bewertungen bleiben sichtbar, beeinflussen diese gruppenspezifischen Vorschläge aber nicht.\n\n" +
                              "\n\n".join(self.preferences.easy_summary(fmt) + "\n" + self.preferences.summary(fmt) + "\n" + self.preferences.section_summary(fmt) for fmt in ("wav", "wav16", "flac", "mp3")))
            except Exception as e:
                info.set_text(f"Hörpräferenzen nicht lesbar: {e}")
        refresh()
        confirm = Gtk.CheckButton(label="Alle gespeicherten Hörbewertungen löschen")
        box.append(confirm)
        remove = Gtk.Button(label="Bewertungen löschen", sensitive=False)
        confirm.connect("toggled", lambda cb: remove.set_sensitive(cb.get_active()))
        def clear(*_):
            if confirm.get_active():
                try:
                    self.preferences.clear()
                    if self.easy_page.batch:
                        for item in self.easy_page.batch.items:
                            item.rating = ""
                        self.easy_page.rating_label.set_text("Hörbewertungen gelöscht. Neue Bewertungen sind möglich.")
                    confirm.set_active(False)
                    refresh()
                    self._refresh_preferences()
                except Exception as e:
                    info.set_text(f"Löschen fehlgeschlagen: {e}")
        remove.connect("clicked", clear)
        box.append(remove)
        done = Gtk.Button(label="Schließen")
        done.connect("clicked", lambda *_: dialog.close())
        box.append(done)
        dialog.present()

    def _refresh_sections(self):
        idx = self.section_select.get_selected()
        labels = []
        for section in self.section_items:
            status = ("offen" if section not in self.section_decisions else
                      {True:"akzeptiert", False:"abgelehnt", None:"keine Präferenz"}[self.section_decisions[section]])
            labels.append(f"{section.label} · {status}")
        self.section_select.set_model(Gtk.StringList.new(labels))
        if labels:
            self.section_select.set_selected(min(idx,len(labels)-1) if idx < len(labels) else 0)
        self.section_box.set_visible(bool(labels))
        self.section_button.set_sensitive(bool(labels) and not self.busy)
        self.section_apply.set_sensitive(not self.busy and any(v is True for v in self.section_decisions.values()))
        self.section_info.set_text(f"{sum(v is True for v in self.section_decisions.values())} von {len(labels)} Abschnitten akzeptiert. "
                                   "Offene, abgelehnte und unentschiedene Abschnitte entfallen im persönlichen Plan.")

    def on_section(self, _button):
        index = self.section_select.get_selected()
        if self.busy or self.blind_window or index >= len(self.section_items):
            return
        for media in self.players.values():
            media.pause()
        self.play.set_icon_name("media-playback-start-symbolic")
        self._run_background(self._section_worker, self.adaptive_result, self.section_items[index])

    def _section_worker(self, adaptive, section):
        from .section import prepare_section
        local = None
        try:
            self._ui(self.progress.set_text,"Abschnitt aus vorhandenen Exporten vorbereiten …")
            local = prepare_section(adaptive,section)
        except (Cancelled, EngineError, OSError, ValueError, MemoryError) as e:
            self._ui(self.write,f"Abschnittsvergleich: {e}")
        finally:
            self._ui(self._finish,"Bereit")
        if local is not None:
            if self.cancel_event.is_set() or self.closing:
                local.cleanup()
            else:
                self._ui(self._show_section,adaptive,local)

    def _show_section(self, adaptive, local):
        if self.closing or self.busy or self.adaptive_result is not adaptive:
            local.cleanup()
            return
        from .blind_ui import BlindWindow
        from .adaptive import BASELINE
        def vote(session,winner):
            self.section_decisions[local.section] = None if winner is None else winner != BASELINE
            self._refresh_sections()
            try:
                saved = self.preferences.record_section(local,winner)
                message = "Lokal gespeichert." if saved else "Nur für diese Sitzung bewertet."
            except Exception as e:
                message = f"Speichern fehlgeschlagen: {e}"
            self._refresh_preferences()
            return message + " Kein automatischer Export."
        def close():
            local.cleanup()
            self._blind_closed()
        self.blind_window = BlindWindow(self, local.session, local, vote, close,
                                       section_label=local.section.label)
        self.blind_window.present()

    def on_section_apply(self, _button):
        if self.busy or self.blind_window or not any(v is True for v in self.section_decisions.values()):
            return
        if all(self.section_decisions.get(section) is True for section in self.section_items):
            self.compare_select.set_selected(self.variant_names.index(self.adaptive_result.recommended))
            self.btn_b.set_active(True)
            self.write("Alle Abschnitte akzeptiert. Der bereits geprüfte Export steht als B bereit; keine neue Kodierung.")
            return
        for media in self.players.values():
            media.pause()
        self.play.set_icon_name("media-playback-start-symbolic")
        self._run_background(self._section_apply_worker,self.adaptive_result,dict(self.section_decisions))

    def _section_apply_worker(self, adaptive, decisions):
        from .section import render_approved
        result = None
        def progress(msg, frac):
            self._ui(self.progress.set_text,msg)
            self._ui(self.progress.set_fraction,frac)
        try:
            result = render_approved(adaptive,decisions,progress)
            curves = self._comparison_spectra(result.comparison)
            if self.closing or self.cancel_event.is_set():
                return
            self._ui(self._preview_ready,result.comparison,curves,result)
            result = None
        except Exception as e:
            self._ui(self.write,f"Persönlicher Plan: {e}")
        finally:
            if result:
                result.cleanup()
            self._ui(self._finish,"Bereit")

    def on_blind(self, _button):
        if self.busy or self.blind_window or not self.preview or not self.players:
            return
        if not self.preview.matched:
            self.write("Für den Blindtest gleich laut vergleichen und Vorschau neu erstellen.")
            return
        for media in self.players.values():
            media.pause()
        self.play.set_icon_name("media-playback-start-symbolic")
        self._run_background(self._blind_worker, self.preview, self.adaptive_result)

    def _blind_worker(self, comparison, adaptive):
        from .blind import prepare
        session = None
        try:
            self._ui(self.progress.set_text, "Blindtest: Wiedergabepegel überprüfen …")
            session = prepare(comparison, adaptive)
        except Cancelled:
            self._ui(self.write, "Blindtest abgebrochen.")
        except (EngineError, OSError, ValueError, MemoryError) as e:
            self._ui(self.write, f"Blindtest: {e}")
        finally:
            self._ui(self._finish, "Bereit")
        if session is not None and not self.cancel_event.is_set():
            self._ui(self._show_blind, session, comparison)

    def _show_blind(self, session, comparison):
        if self.closing or self.preview is not comparison or self.busy:
            return
        from .blind_ui import BlindWindow
        self.blind_window = BlindWindow(self, session, comparison, self._blind_vote, self._blind_closed)
        self.blind_window.present()

    def _blind_vote(self, session, winner):
        try:
            saved = self.preferences.record(session, winner)
            message = ("Bewertung lokal gespeichert." if saved else
                       "Keine adaptive Bewertung gespeichert (normaler Vergleich oder fehlende Quelldatei).")
        except Exception as e:
            message = f"Bewertung konnte nicht gespeichert werden: {e}"
        if winner == ORIGINAL:
            self.btn_a.set_active(True)
        elif winner in self.variant_names:
            self.compare_select.set_selected(self.variant_names.index(winner))
            self.btn_b.set_active(True)
        self._refresh_preferences()
        return message + " Keine Datei automatisch exportiert."

    def _blind_closed(self):
        self.blind_window = None

    def on_variant_selected(self, *_args):
        if not self.players:
            return
        self._update_comparison()
        self._switch_player()

    def on_save_variant(self, _b):
        if self.busy or not self.players or not self.preview:
            return
        name = self._selected_variant()
        if not name:
            return
        folder = self.out_dir or str(Path(self.preview.source).parent / "klangschmiede")
        try:
            dest = save_variant(self.preview, name, folder)
            self.last_out_dir = str(dest.parent)
            self.open_result.set_sensitive(True)
            self.write(f"✔ Vergleichsvariante gespeichert: {dest}")
        except (EngineError, OSError) as e:
            self.write(f"Variante konnte nicht gespeichert werden: {e}")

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

    def _switch_player(self):
        now = self._active()
        if now == self.active_player or now not in self.players:
            return
        target = self.players[now]
        other = self.players.get(self.active_player)
        if other:
            playing = other.get_playing()
            ts = other.get_timestamp()
            other.pause()
            target.seek(ts)
            if playing:
                target.play()
        self.active_player = now

    def on_ab(self, _b):
        """Wechselt A/B an derselben Stelle im Ausschnitt."""
        self._switch_player()

    def on_key(self, _ctrl, keyval, _code, _state) -> bool:
        if self.blind_window or not self.players:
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

    def draw_curves(self, _area, cr, w, h) -> None:
        cr.set_source_rgb(0.12, 0.14, 0.18)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        cr.select_font_face("Sans")
        cr.set_font_size(10)
        if not self.curves:
            cr.set_source_rgb(0.6, 0.62, 0.66)
            cr.move_to(12, h / 2)
            cr.show_text("Frequenzkurve vorher/nachher erscheint nach „Vorschau erstellen“.")
            return
        freqs, a, b = self.curves
        pad_l, pad_b = 6, 16
        top = max(float(a.max()), float(b.max())) + 3
        span = 54.0

        def x(f):
            return pad_l + (w - pad_l - 6) * math.log10(f / 20) / 3

        def y(d):
            return 6 + (h - pad_b - 6) * min(1.0, max(0.0, (top - d) / span))

        cr.set_line_width(1)
        for f, lbl in ((50, "50"), (100, "100"), (200, "200"), (500, "500"), (1000, "1k"),
                       (2000, "2k"), (5000, "5k"), (10000, "10k")):
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.move_to(x(f), 6)
            cr.line_to(x(f), h - pad_b)
            cr.stroke()
            cr.set_source_rgb(0.6, 0.62, 0.66)
            cr.move_to(x(f) - 8, h - 4)
            cr.show_text(lbl)
        for curve, rgb in ((a, (0.62, 0.64, 0.68)), (b, (1.0, 0.6, 0.24))):
            cr.set_source_rgb(*rgb)
            cr.set_line_width(2 if curve is b else 1.5)
            for i, (f, d) in enumerate(zip(freqs, curve)):
                (cr.line_to if i else cr.move_to)(x(f), y(d))
            cr.stroke()
        for i, (text, rgb) in enumerate((("A Original", (0.62, 0.64, 0.68)),
                                         ("B Master", (1.0, 0.6, 0.24)))):
            cr.set_source_rgb(*rgb)
            cr.move_to(w - 160 + i * 80, 18)
            cr.show_text(text)

    # ------------------------------------------------------------ profi-modus
    def _check_stems(self) -> None:
        from . import stems
        ready = stems.is_installed()
        self._ui(self._stems_state, ready)

    def _stems_state(self, ready: bool) -> None:
        self.stems_ready = ready
        self.cb_stems.set_sensitive(ready)
        self.stems_install.set_visible(not ready)
        self.stems_controls.set_sensitive(ready and self.cb_stems.get_active())
        self.stems_state.set_text("bereit" if ready else "nicht installiert")
        if hasattr(self,"easy_page"):
            self.easy_page.set_ai_ready(ready)

    def on_install_stems(self, _b) -> None:
        if self.busy:
            return
        self.stems_install.set_sensitive(False)
        self.write("Profi-Modus wird installiert: Demucs und PyTorch (ca. 1,2 GB) in eine eigene "
                   "Umgebung unter ~/.local/share/mint-klangschmiede/. Das System bleibt unberührt.")
        self._run_background(self._install_worker)

    def _install_worker(self) -> None:
        from . import stems
        try:
            stems.install(lambda m, f: (self._ui(self.progress.set_text, m),
                                        self._ui(self.progress.set_fraction, f)),
                          lambda line: self._ui(self.write, "   " + line))
            self._ui(self.easy_page.message.set_text,"KI eingerichtet. Optional aktivieren und Song prüfen.")
            self._ui(self.write, "✔ Profi-Modus installiert. Das KI-Modell (ca. 80 MB) wird beim "
                                 "ersten Einsatz einmalig geladen.")
            self._ui(self._stems_state, True)
            self._ui(self._activate_expert_stems)
        except Cancelled:
            self._ui(self.write, "Installation abgebrochen.")
            self._ui(self.easy_page.message.set_text,"KI-Installation abgebrochen. Die Automatik funktioniert auch ohne KI.")
        except (EngineError,OSError,ValueError) as e:
            self._ui(self.write, f"✘ {e}")
            self._ui(self.easy_page.message.set_text,f"KI-Installation fehlgeschlagen: {e} Die Automatik funktioniert auch ohne KI.")
        self._ui(self.stems_install.set_sensitive, True)
        self._ui(self._finish, "Bereit")

    def _activate_expert_stems(self):
        if self.expert_toggle.get_active():
            self.cb_stems.set_active(True)

    # ------------------------------------------------------ ordner überwachen
    def on_pick_watch(self, _b) -> None:
        dialog = Gtk.FileDialog(title="Ordner zum Überwachen wählen")

        def done(dlg, res):
            try:
                self.watch_folder = dlg.select_folder_finish(res).get_path()
                self.watch_label.set_text(self.watch_folder)
                if self.watch_switch.get_active():
                    self._start_watch()
            except GLib.Error:
                pass
        dialog.select_folder(self, None, done)

    def on_watch_toggle(self, *_args) -> None:
        if self.watch_switch.get_active():
            if not self.watch_folder:
                self.write("Bitte zuerst einen Ordner zum Überwachen wählen.")
                self.watch_switch.set_active(False)
                return
            self._start_watch()
        else:
            self.watcher = None
            self.write("Ordnerüberwachung aus.")

    def _start_watch(self) -> None:
        from .watcher import FolderWatcher
        first = self.watcher is None
        self.watcher = FolderWatcher(self.watch_folder)
        self.write(f"Überwache {self.watch_folder}. Neue Songs landen in {self.watcher.out_dir}"
                   + (" (jeder Song wird automatisch eingestellt)." if self.cb_auto_batch.get_active()
                      else "."))
        if first:
            GLib.timeout_add_seconds(3, self._watch_tick)

    def _watch_tick(self) -> bool:
        if self.watcher is None:
            return False  # Timer beenden
        self.watch_queue += [f for f in self.watcher.poll() if f not in self.watch_queue]
        if (self.watch_queue and not self.busy and not self.blind_window
                and not self.lyrics_window and self.expert_toggle.get_active()):
            files, self.watch_queue = self.watch_queue, []
            self.write("Neue Songs gefunden: " + ", ".join(Path(f).name for f in files))
            settings = self.current_settings()
            if not settings.formats:
                settings = replace(settings, formats=("wav", "mp3"))
            self._run_background(self._master_worker, files, settings,
                                 self.cb_auto_batch.get_active(), False, self.watcher.out_dir)
        return True

    # ---------------------------------------------------------- einstellungen
    def _widgets(self) -> dict:
        return {
            "highpass": self.cb_highpass, "highs": self.cb_highs, "mud": self.cb_mud,
            "bass": self.cb_bass, "wav": self.cb_wav, "flac": self.cb_flac, "mp3": self.cb_mp3,
            "level": self.cb_level, "compression": self.compression, "width": self.width,
            "boost": self.cb_boost, "trim": self.cb_trim, "fade": self.fade,
            "auto_batch": self.cb_auto_batch, "album": self.cb_album, "wav16": self.cb_wav16,
            "presence": self.cb_presence, "exciter": self.cb_exciter,
            "dyneq": self.cb_dyneq, "multiband": self.cb_multiband, "air": self.cb_air,
            "saturation": self.saturation, "intensity": self.intensity, "adaptive_max": self.adaptive_max,
            "stems": self.cb_stems, "vocal_gain": self.vocal_gain, "punch": self.punch,
            "vocal_clean": self.vocal_clean, "instrumental": self.cb_instrumental,
            "export_stems": self.cb_export_stems,
            "strength": self.strength, "pv_pos": self.pv_pos,
        }

    def load_settings(self) -> None:
        try:
            with open(CONFIG, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        names = list(PRESETS)
        # 1.x-Voreinstellungen können die alten aggressiven Schalter enthalten.
        # Beim ersten Start von 2.0 bewusst das neue sichere Profil übernehmen.
        migrated = data.get("quality_schema") != 2
        if not migrated and data.get("preset") in names:
            self.preset.set_selected(names.index(data["preset"]))
        keep = {"wav", "wav16", "flac", "mp3", "level", "pv_pos"}
        for key, w in self._widgets().items():
            if key not in data or (migrated and key not in keep):
                continue
            if isinstance(w, Gtk.CheckButton):
                w.set_active(bool(data[key]))
            else:
                w.set_value(float(data[key]))
        if data.get("stem_quality") in (0, 1):
            self.stem_quality.set_selected(data["stem_quality"])
        if data.get("reference") and os.path.exists(data["reference"]):
            self.reference = data["reference"]
            self.ref_label.set_text(Path(self.reference).name)
        if data.get("watch_folder") and os.path.isdir(data["watch_folder"]):
            self.watch_folder = data["watch_folder"]
            self.watch_label.set_text(self.watch_folder)
        if data.get("out_dir") and os.path.isdir(data["out_dir"]):
            self.out_dir = data["out_dir"]
            self.dir_label.set_text(self.out_dir)

    def save_settings(self) -> None:
        data = {k: (w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_value())
                for k, w in self._widgets().items()}
        data.update(stem_quality=self.stem_quality.get_selected())
        data.update(quality_schema=2, preset=self.preset_name(), reference=self.reference, out_dir=self.out_dir,
                    watch_folder=self.watch_folder)
        try:
            os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
            with open(CONFIG, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
        except OSError:
            pass

    def on_close(self, *_args) -> bool:
        if self.lyrics_window and self.lyrics_window.running:
            self.lyrics_window.close()
            return True
        if self.easy_page.saving:
            self.cancel_event.set()
            self.progress.set_text("Speichervorgang wird sicher beendet …")
            self.easy_page.message.set_text("Der laufende Speichervorgang wird beendet. Danach kannst du das Fenster schließen.")
            return True
        self.closing = True
        self.cancel_event.set()
        self.easy_page.cleanup()
        self.save_settings()
        if self.blind_window:
            self.blind_window.close()
        if self.lyrics_window:
            self.lyrics_window.close()
        self._stop_players()
        if self.preview:
            self.preview.cleanup()
        return False

    # ------------------------------------------------------------- background
    def _run_background(self, func, *args) -> None:
        self.busy = True
        self.cancel_event.clear()
        self.easy_page.set_busy(True)
        self.expert_toggle.set_sensitive(False)
        self.lyrics_button.set_sensitive(False)
        self.start.set_sensitive(False)
        self.compare_build.set_sensitive(False)
        self.adaptive_build.set_sensitive(False)
        self.external_quality_button.set_sensitive(False)
        self.diagnostic_button.set_sensitive(False)
        self.pv_build.set_sensitive(False)
        self.save_variant_button.set_sensitive(False)
        self.blind_button.set_sensitive(False)
        self.section_button.set_sensitive(False)
        self.section_apply.set_sensitive(False)
        self.preferences_button.set_sensitive(False)
        self.cancel.set_sensitive(True)

        def runner():
            set_cancel_event(self.cancel_event)
            try:
                func(*args)
            except Cancelled:
                self._ui(self.write, "Abgebrochen.")
                self._ui(self._finish, "Abgebrochen")
        threading.Thread(target=runner, daemon=True).start()

    def _ui(self, func, *args) -> None:
        GLib.idle_add(lambda: (func(*args), False)[1])

    def _finish(self, text: str) -> None:
        self.busy = False
        self.easy_page.set_busy(False)
        self.expert_toggle.set_sensitive(True)
        self.lyrics_button.set_sensitive(True)
        self.start.set_sensitive(True)
        self.cancel.set_sensitive(False)
        self.pv_build.set_sensitive(True)
        self.compare_build.set_sensitive(True)
        self.adaptive_build.set_sensitive(True)
        self.external_quality_button.set_sensitive(True)
        self.diagnostic_button.set_sensitive(True)
        self.save_variant_button.set_sensitive(bool(self.players))
        self.blind_button.set_sensitive(bool(self.players and self.preview and self.preview.matched))
        self.preferences_button.set_sensitive(True)
        self._refresh_sections()
        self.progress.set_text(text)

    def _analyze_worker(self, files) -> None:
        for f in files:
            try:
                an = analyze(f)
                self._ui(self.write, f"{Path(f).name}: {an.text()}")
                self._ui(self.set_status, f, f"{an.lufs:.1f} LUFS")
            except EngineError as e:
                self._ui(self.write, f"{Path(f).name}: {e}")
        self._ui(self._finish, "Analyse fertig")

    def _master_worker(self, files, settings, auto=False, album=False, force_out=None) -> None:
        total = len(files)
        errors = 0
        targets = {}
        if album and total > 1:
            try:
                targets = album_targets(files, settings, lambda m, fr: (
                    self._ui(self.progress.set_text, m), self._ui(self.progress.set_fraction, fr * 0.1)))
                self._ui(self.write, "Album-Modus – Ziel-Lautheit je Song:\n" + "\n".join(
                    f"   {Path(f).name}: {t:.1f} LUFS" for f, t in targets.items()))
            except Cancelled:
                self._ui(self.write, "Abgebrochen.")
                self._ui(self._finish, "Abgebrochen")
                return
            except EngineError as e:
                self._ui(self.write, f"Album-Messung fehlgeschlagen, normaler Modus: {e}")
        for i, f in enumerate(files):
            name = Path(f).name
            out_dir = force_out or self.out_dir or str(Path(f).parent / "klangschmiede")

            def progress(msg, frac, i=i, name=name):
                self._ui(self.progress.set_fraction, (i + frac) / total)
                self._ui(self.progress.set_text, f"{name}: {msg}")
                if msg.startswith("Hinweis:"):
                    self._ui(self.write, f"⚠ {name}: {msg}")

            self._ui(self.set_status, f, "⏳ läuft …")
            try:
                before = analyze(f)
                song_settings = resolve_song_settings(f, settings, auto, targets,
                    lambda msg: self._ui(self.write, f"• {name}: {msg}"))
                outs = master_file(f, out_dir, song_settings, progress)
                first = next(iter(outs.values()))
                after = analyze(str(first))
                self._ui(self.write, f"✔ {name}\n   vorher:  {before.text()}\n   nachher: {after.text()}"
                                     f"\n   → {first.parent}")
                extra = [x for x, ok in (("Instrumental-Version", any(k.endswith("_instrumental") for k in outs)),
                                         ("Spuren", song_settings.stems and song_settings.export_stems)) if ok]
                if extra:
                    self._ui(self.write, "   + " + " und ".join(extra))
                self._ui(self.set_status, f, f"✔ {before.lufs:.1f} → {after.lufs:.1f} LUFS")
                self.last_out_dir = str(first.parent)
                self._ui(self.open_result.set_sensitive, True)
            except Cancelled:
                self._ui(self.write, f"■ Abgebrochen bei {name}. Fertige Songs bleiben erhalten.")
                self._ui(self.set_status, f, "■ abgebrochen")
                self._ui(self._finish, "Abgebrochen")
                return
            except EngineError as e:
                errors += 1
                self._ui(self.write, f"✘ {name}: {e}")
                self._ui(self.set_status, f, "✘ Fehler")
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
