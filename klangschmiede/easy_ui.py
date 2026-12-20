"""Beginner-facing workflow. Expert controls are deliberately separate."""
from pathlib import Path

from gi.repository import Gtk, Gdk

from .comparison import ORIGINAL, save_variant, source_identity
from .easy import render_easy
from .engine import AUDIO_EXT, Cancelled, EngineError


class EasyPage(Gtk.ScrolledWindow):
    FORMATS = ("wav","mp3","flac","wav16")

    def __init__(self,parent):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.parent_window = parent
        self.source = None
        self.result = None
        self.players = {}
        self.active = None
        self.saved = False
        self.saved_path = None
        self.ai_ready = False
        self.busy = False
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=18,
                       margin_top=26,margin_bottom=26,margin_start=24,margin_end=24,
                       width_request=320)
        root.set_halign(Gtk.Align.CENTER)
        self.set_child(root)
        title = Gtk.Label(label="Klangschmiede · Automatik",xalign=0,wrap=True)
        title.add_css_class("title-1")
        root.append(title)
        root.append(Gtk.Label(label="Musik sanft verbessern, ohne ihren Charakter zu verlieren.",xalign=0,wrap=True))
        self.pick = Gtk.Button(label="Song auswählen …")
        self.pick.connect("clicked",lambda *_:parent._open_files("Song auswählen",False,self._chosen))
        root.append(self.pick)
        self.file = Gtk.Label(label="Noch kein Song gewählt",xalign=0,wrap=True)
        root.append(self.file)
        drop = Gtk.DropTarget.new(Gdk.FileList,Gdk.DragAction.COPY)
        drop.connect("drop",self._drop)
        root.add_controller(drop)
        fmtrow = Gtk.Box(spacing=8)
        fmtrow.append(Gtk.Label(label="Ausgabeformat"))
        self.format = Gtk.DropDown.new_from_strings(["WAV – empfohlen","MP3 – kleinere Datei","FLAC – verlustfrei","WAV – 16 Bit"])
        self.format.set_hexpand(True)
        self.format.connect("notify::selected",lambda *_:self._invalidate())
        fmtrow.append(self.format)
        root.append(fmtrow)
        self.ai = Gtk.CheckButton(label="Gesang und Instrumente zusätzlich mit KI prüfen")
        self.ai.set_sensitive(False)
        self.ai.connect("toggled",lambda *_:self._invalidate())
        root.append(self.ai)
        self.ai_info = Gtk.Label(label="Optionale lokale KI; kein Upload deiner Musik. Installation und erster Modellabruf benötigen Internet.",wrap=True,xalign=0)
        self.ai_info.add_css_class("dim-label")
        root.append(self.ai_info)
        self.install = Gtk.Button(label="KI einrichten (optional, ca. 1,2 GB)")
        self.install.connect("clicked",lambda *_:parent.on_install_stems(None))
        root.append(self.install)
        self.start = Gtk.Button(label="Klang automatisch prüfen")
        self.start.add_css_class("suggested-action")
        self.start.connect("clicked",self._start)
        root.append(self.start)
        self.progress = Gtk.ProgressBar(show_text=True,text="Bereit")
        root.append(self.progress)
        parent.progress.connect("notify::fraction",lambda p,*_:self.progress.set_fraction(p.get_fraction()))
        parent.progress.connect("notify::text",lambda p,*_:self.progress.set_text(p.get_text() or ""))
        self.cancel = Gtk.Button(label="Abbrechen")
        self.cancel.connect("clicked",lambda *_:(parent.cancel_event.set(),parent.progress.set_text("Wird abgebrochen …")))
        root.append(self.cancel)
        self.message = Gtk.Label(label="Die Automatik prüft verschiedene sanfte Varianten. Das Original bleibt erhalten.",xalign=0,wrap=True)
        self.message.add_css_class("heading")
        self.message.set_max_width_chars(64)
        self.message.set_selectable(True)
        root.append(self.message)
        self.ai_report = Gtk.Label(xalign=0,wrap=True)
        self.ai_report.set_visible(False)
        self.ai_report.set_max_width_chars(64)
        root.append(self.ai_report)
        self.listen = Gtk.Box(spacing=8,homogeneous=True)
        self.original = Gtk.Button(label="Original hören")
        self.original.connect("clicked",lambda *_:self._play(ORIGINAL))
        self.proposal = Gtk.Button(label="Vorschlag hören")
        self.proposal.connect("clicked",lambda *_:self._play(self.result.suggestion if self.result else None))
        pause = Gtk.Button(label="Pause")
        pause.connect("clicked",lambda *_:self.pause())
        for b in (self.original,self.proposal,pause):
            self.listen.append(b)
        root.append(self.listen)
        self.position = Gtk.Label(xalign=0,wrap=True)
        root.append(self.position)
        self.save = Gtk.Button(label="Vorschlag speichern")
        self.save.add_css_class("suggested-action")
        self.save.connect("clicked",self._save)
        root.append(self.save)
        self.open_folder = Gtk.Button(label="Gespeicherten Ordner öffnen")
        self.open_folder.connect("clicked",self._open_saved)
        root.append(self.open_folder)
        self.keep = Gtk.Button(label="Original behalten")
        self.keep.connect("clicked",self._keep)
        root.append(self.keep)
        self._refresh()

    def _refresh(self):
        available = self.result is not None and not self.busy
        suggested = available and self.result.suggestion is not None
        self.pick.set_sensitive(not self.busy)
        self.format.set_sensitive(not self.busy)
        self.ai.set_sensitive(not self.busy and self.ai_ready)
        self.install.set_visible(not self.ai_ready)
        self.install.set_sensitive(not self.busy)
        self.start.set_sensitive(bool(self.source) and not self.busy)
        self.cancel.set_sensitive(self.busy)
        self.listen.set_visible(available)
        self.proposal.set_sensitive(bool(suggested))
        self.save.set_visible(bool(suggested))
        self.save.set_sensitive(bool(suggested and not self.saved))
        self.open_folder.set_visible(bool(available and self.saved_path))
        self.keep.set_visible(available)
        self.keep.set_label("Fertig" if self.saved else "Original behalten")
        self.position.set_visible(available)

    def set_busy(self,busy):
        self.busy = busy
        self._refresh()

    def set_ai_ready(self,ready):
        self.ai_ready = ready
        self._refresh()

    def _drop(self,_target,files,*_):
        if self.busy:
            return False
        paths = [f.get_path() for f in files.get_files()]
        if len(paths)!=1:
            self.message.set_text("Bitte im Automatik-Modus genau einen Song auswählen.")
            return False
        return self._chosen(paths)

    def _chosen(self,paths):
        if self.busy or not paths or not paths[0] or Path(paths[0]).suffix.lower() not in AUDIO_EXT:
            return False
        self.source = paths[0]
        self.file.set_text(Path(self.source).name)
        self._invalidate()
        self.message.set_text("Bereit. Klang automatisch prüfen lassen.")
        return True

    def pause(self):
        for media in self.players.values():
            media.pause()
        if self.active:
            self.position.set_text("Wiedergabe pausiert.")

    def cleanup(self):
        self.pause()
        self.players.clear()
        self.active = None
        if self.result:
            self.result.cleanup()
            self.result = None

    def _invalidate(self):
        if not hasattr(self,"message"):
            return
        self.cleanup()
        self.saved = False
        self.saved_path = None
        self.ai_report.set_visible(False)
        self.position.set_text("")
        self.message.set_text("Klangprüfung für diese Auswahl starten.")
        self._refresh()

    def _start(self,*_):
        if self.busy or not self.source:
            return
        self._invalidate()
        self.message.set_text("Musik wird analysiert. Das kann einige Minuten dauern.")
        self.parent_window._run_background(self._worker,self.source,self.FORMATS[self.format.get_selected()],self.ai.get_active() and self.ai_ready)

    def _worker(self,source,fmt,use_ai):
        parent = self.parent_window
        result = None
        def progress(msg,frac):
            parent._ui(parent.progress.set_text,msg)
            parent._ui(parent.progress.set_fraction,frac)
        try:
            result = render_easy(source,fmt,use_ai,progress)
            if parent.closing or parent.cancel_event.is_set():
                return
            parent._ui(self._ready,result)
            result = None
        except Cancelled:
            parent._ui(self.message.set_text,"Klangprüfung abgebrochen. Original unverändert.")
        except Exception as e:
            parent._ui(self.message.set_text,f"Klangprüfung fehlgeschlagen: {e}")
        finally:
            if result:
                result.cleanup()
            parent._ui(parent._finish,"Bereit")

    def _ready(self,result):
        if self.parent_window.closing or self.parent_window.cancel_event.is_set():
            result.cleanup()
            return
        self.cleanup()
        self.result = result
        self.saved = False
        self.saved_path = None
        self.message.set_text(result.message)
        self.ai_report.set_text(result.ai_note)
        self.ai_report.set_visible(bool(result.ai_note))
        pv = result.comparison
        names = [ORIGINAL]+([result.suggestion] if result.suggestion else [])
        for name in names:
            media = Gtk.MediaFile.new_for_filename(str(pv.clips[name]))
            media.set_loop(True)
            media.connect("notify::error",self._media_error)
            self.players[name] = media
        self.position.set_text(f"Hörprobe ab {pv.source_start:.0f} Sekunden; Original und Vorschlag gleich laut, soweit verfügbar.")
        self._refresh()

    def _media_error(self,media,*_):
        if media.get_error() is not None:
            self.position.set_text("Wiedergabe fehlgeschlagen. Audio-Ausgabe prüfen.")

    def _play(self,name):
        if self.busy or name not in self.players:
            return
        current = self.players.get(self.active)
        target = self.players[name]
        if current is not None and current is not target:
            ts = current.get_timestamp()
            current.pause()
            if target.is_seekable():
                target.seek(ts)
        self.active = name
        target.play()
        self.position.set_text("Original wird abgespielt." if name==ORIGINAL else "Vorschlag wird abgespielt.")

    def _keep(self,*_):
        self.cleanup()
        self.message.set_text("Gespeicherter Master bleibt erhalten. Original unverändert." if self.saved else
                              "Original bleibt unverändert. Kein Master gespeichert.")
        self.saved = False
        self.saved_path = None
        self.ai_report.set_visible(False)
        self._refresh()

    def _open_saved(self,*_):
        if self.saved_path:
            self.parent_window.last_out_dir = str(self.saved_path.parent)
            self.parent_window.on_open_result(None)

    def _save(self,*_):
        if self.busy or not self.result or not self.result.suggestion or self.saved:
            return
        pv = self.result.comparison
        try:
            if source_identity(pv.source)!=pv.source_identity:
                raise EngineError("Der Song wurde geändert. Bitte erneut prüfen.")
            folder = self.parent_window.out_dir or str(Path(pv.source).parent/"klangschmiede")
            dest = save_variant(pv,self.result.suggestion,folder)
            self.saved = True
            self.saved_path = dest
            self.parent_window.last_out_dir = str(dest.parent)
            self.parent_window.open_result.set_sensitive(True)
            self.message.set_text(f"Gespeichert: {dest}\nDeine Originaldatei bleibt unverändert.")
        except (EngineError,OSError) as e:
            self.message.set_text(f"Speichern fehlgeschlagen: {e}")
        self._refresh()
