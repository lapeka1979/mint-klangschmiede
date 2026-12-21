"""Beginner-facing workflow. Expert controls are deliberately separate."""
from pathlib import Path

from gi.repository import Gtk, Gdk

from .comparison import ORIGINAL
from .batch import unique_sources, render_batch, save_suggestions
from .engine import Cancelled, EngineError
from .personal import record_vote
from .character import PREFERENCE_CHARACTER_LABELS
from .easy_view import outcome, export_folder, PlaybackEvidence
import sqlite3


class EasyPage(Gtk.ScrolledWindow):
    FORMATS = ("wav","mp3","flac","wav16")

    def __init__(self,parent):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.parent_window = parent
        self.source = None
        self.sources = []
        self.batch = None
        self.result = None
        self._updating_selection = False
        self.players = {}
        self.active = None
        self.ai_ready = False
        self.busy = False
        self.saving = False
        self.played = set()
        self.evidence = PlaybackEvidence(0)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=18,
                       margin_top=26,margin_bottom=26,margin_start=24,margin_end=24,
                       width_request=320)
        root.set_halign(Gtk.Align.CENTER)
        self.set_child(root)
        title = Gtk.Label(label="Klangschmiede · Automatik",xalign=0,wrap=True)
        title.add_css_class("title-1")
        root.append(title)
        root.append(Gtk.Label(label="Musik sanft verbessern, ohne ihren Charakter zu verlieren.",xalign=0,wrap=True))
        self.pick = Gtk.Button(label="Songs auswählen …")
        self.pick.connect("clicked",lambda *_:parent._open_files("Songs auswählen",True,self._chosen))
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
        options = Gtk.Expander(label="Optionale Einstellungen: KI und Hörprofil")
        option_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
        options.set_child(option_box)
        root.append(options)
        self.ai = Gtk.CheckButton(label="Gesang zusätzlich mit KI prüfen und schützen")
        self.ai.set_sensitive(False)
        self.ai.connect("toggled",lambda *_:self._invalidate())
        option_box.append(self.ai)
        self.ai_info = Gtk.Label(label="Optionale lokale KI; kein Upload deiner Musik. Installation und erster Modellabruf benötigen Internet.",wrap=True,xalign=0)
        self.ai_info.add_css_class("dim-label")
        option_box.append(self.ai_info)
        self.install = Gtk.Button(label="KI einrichten (optional, ca. 1,2 GB)")
        self.install.connect("clicked",lambda *_:parent.on_install_stems(None))
        option_box.append(self.install)
        learning = Gtk.Box(spacing=8)
        self.learn = Gtk.CheckButton(label="Persönlichen Klang bevorzugen",active=True)
        self.learn.set_hexpand(True)
        self.learn.set_tooltip_text("Gespeicherte Hörurteile für neue Vorschläge berücksichtigen. Ausgeschaltet kannst du weiterhin bewusst bewerten.")
        self.learn.connect("toggled",lambda *_:self._invalidate())
        learning.append(self.learn)
        self.preferences = Gtk.Button(label="Hörprofil …")
        self.preferences.connect("clicked",parent.on_preferences)
        learning.append(self.preferences)
        option_box.append(learning)
        self.start = Gtk.Button(label="Songs automatisch prüfen")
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
        self.outcome_title = Gtk.Label(xalign=0,wrap=True)
        self.outcome_title.add_css_class("title-2")
        root.append(self.outcome_title)
        self.next_step = Gtk.Label(xalign=0,wrap=True)
        self.next_step.set_max_width_chars(64)
        root.append(self.next_step)
        self.message = Gtk.Label(label="Die Automatik prüft verschiedene sanfte Varianten. Das Original bleibt erhalten.",xalign=0,wrap=True)
        self.message.add_css_class("heading")
        self.message.set_max_width_chars(64)
        self.message.set_selectable(True)
        root.append(self.message)
        self.batch_summary = Gtk.Label(xalign=0,wrap=True)
        self.batch_summary.set_max_width_chars(64)
        root.append(self.batch_summary)
        self.batch_select = Gtk.DropDown.new_from_strings([])
        self.batch_select.set_hexpand(True)
        self.batch_select.connect("notify::selected",self._selection_changed)
        root.append(self.batch_select)
        self.save_all = Gtk.Button(label="Alle noch offenen Vorschläge speichern")
        self.save_all.connect("clicked",self._save_all)
        root.append(self.save_all)
        self.ai_report = Gtk.Label(xalign=0,wrap=True)
        self.ai_report.set_visible(False)
        self.ai_report.set_selectable(True)
        self.ai_report.set_max_width_chars(64)
        root.append(self.ai_report)
        self.quality_report = Gtk.Label(xalign=0,wrap=True,selectable=True)
        self.quality_report.set_max_width_chars(64)
        self.quality_details = Gtk.Expander(label="Was wurde im Song erkannt?")
        self.quality_details.set_child(self.quality_report)
        self.quality_details.set_visible(False)
        root.append(self.quality_details)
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
        self.rating_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
        self.rating_label = Gtk.Label(label="Nach Anhören: Was klingt besser?",xalign=0,wrap=True)
        self.rating_box.append(self.rating_label)
        rating_buttons = Gtk.Box(spacing=6,homogeneous=True)
        self.rating_buttons = []
        for label,choice in (("Original","original"),("Vorschlag","proposal"),("Gleich gut","equal")):
            button = Gtk.Button(label=label)
            button.connect("clicked",lambda _b,c=choice:self._rate(c))
            rating_buttons.append(button)
            self.rating_buttons.append(button)
        self.rating_box.append(rating_buttons)
        root.append(self.rating_box)
        self.section_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
        self.section_box.append(Gtk.Label(label="Einzelne Klangstellen vergleichen (optional)",xalign=0,wrap=True))
        self.section_select = Gtk.DropDown.new_from_strings([])
        self.section_select.set_hexpand(True)
        self.section_box.append(self.section_select)
        self.section_context = Gtk.CheckButton(label="Mit musikalischem Kontext (bis zu 5 s davor und danach)")
        self.section_context.set_active(True)
        self.section_box.append(self.section_context)
        self.section_button = Gtk.Button(label="Klangstelle anhören und bewerten")
        self.section_button.connect("clicked",self._section_start)
        self.section_box.append(self.section_button)
        self.section_info = Gtk.Label(xalign=0,wrap=True)
        self.section_info.set_max_width_chars(64)
        self.section_box.append(self.section_info)
        root.append(self.section_box)
        self.final_report = Gtk.Label(xalign=0,wrap=True,selectable=True)
        self.final_report.set_max_width_chars(64)
        self.final_details = Gtk.Expander(label="Technische Abschlusskontrolle")
        self.final_details.set_child(self.final_report)
        root.append(self.final_details)
        self.destination = Gtk.Label(xalign=0,wrap=True,selectable=True)
        self.destination.set_max_width_chars(64)
        root.append(self.destination)
        self.pick_destination = Gtk.Button(label="Speicherordner ändern …")
        self.pick_destination.connect("clicked",parent.on_pick_dir)
        root.append(self.pick_destination)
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
        listen = available and self.result.comparison is not None
        suggested = available and self.result.can_save
        has_batch = self.batch is not None and not self.busy
        self.pick.set_sensitive(not self.busy)
        self.format.set_sensitive(not self.busy)
        self.learn.set_sensitive(not self.busy)
        self.preferences.set_sensitive(not self.busy)
        rating = bool(listen and self.result.listening_vote)
        self.rating_box.set_visible(rating)
        review = bool(listen and self.result.review_sections)
        self.section_box.set_visible(review)
        self.section_button.set_sensitive(review and not self.parent_window.blind_window)
        self.section_context.set_sensitive(review and not self.parent_window.blind_window)
        can_rate = rating and {ORIGINAL,self.result.suggestion} <= self.played
        for button in self.rating_buttons:
            button.set_sensitive(bool(can_rate))
        self.ai.set_sensitive(not self.busy and self.ai_ready)
        self.install.set_visible(not self.ai_ready)
        self.install.set_sensitive(not self.busy)
        self.start.set_sensitive(bool(self.sources) and not self.busy)
        self.cancel.set_sensitive(self.busy)
        self.quality_details.set_visible(bool(available and self.result.quality_note))
        self.batch_summary.set_visible(has_batch)
        self.batch_select.set_visible(has_batch)
        self.batch_select.set_sensitive(has_batch)
        self.save_all.set_visible(bool(has_batch and len(self.batch.items)>1 and any(i.can_save for i in self.batch.items)))
        self.save_all.set_sensitive(bool(has_batch))
        self.listen.set_visible(bool(listen))
        self.proposal.set_sensitive(bool(listen and self.result.suggestion in self.players))
        self.final_details.set_visible(bool(available and self.result.final_check))
        self.outcome_title.set_visible(bool(available))
        self.next_step.set_visible(bool(available))
        self.destination.set_visible(bool(suggested))
        self.pick_destination.set_visible(bool(suggested))
        self.pick_destination.set_sensitive(bool(suggested))
        self.refresh_destination()
        self.save.set_visible(bool(suggested))
        self.save.set_sensitive(bool(suggested))
        self.open_folder.set_visible(bool(available and self.result.saved_path))
        self.keep.set_visible(bool(available and self.result.can_decline))
        self.keep.set_label("Original behalten")
        self.position.set_visible(bool(listen))

    def refresh_destination(self):
        if self.result and self.result.can_save:
            self.destination.set_text(f"Neue Datei speichern in: {export_folder(self.result.source,self.parent_window.out_dir)}")

    def set_busy(self,busy):
        self.busy = busy
        self._refresh()

    def set_ai_ready(self,ready):
        self.ai_ready = ready
        self._refresh()

    def _drop(self,_target,files,*_):
        if self.busy:
            return False
        return self._chosen([f.get_path() for f in files.get_files()])

    def _chosen(self,paths):
        if self.busy:
            return False
        sources = unique_sources(paths)
        if not sources:
            self.message.set_text("Bitte mindestens eine Audiodatei auswählen.")
            return False
        self.sources = sources
        self.source = sources[0]
        preview = ", ".join(Path(p).name for p in sources[:3])
        self.file.set_text(f"{len(sources)} {'Song' if len(sources)==1 else 'Songs'}: {preview}" + (" …" if len(sources)>3 else ""))
        self._invalidate()
        self.message.set_text("Bereit. Songs automatisch prüfen lassen.")
        return True

    def pause(self):
        self.evidence.reset_position()
        for media in self.players.values():
            media.pause()
        if self.active:
            self.position.set_text("Wiedergabe pausiert.")

    def _clear_players(self):
        self.pause()
        self.players.clear()
        self.played.clear()
        self.evidence = PlaybackEvidence(0)
        self.active = None

    def cleanup(self):
        self._clear_players()
        self.result = None
        if self.batch:
            self.batch.cleanup()
            self.batch = None

    def _invalidate(self):
        if not hasattr(self,"message"):
            return
        self.cleanup()
        self.ai_report.set_visible(False)
        self.position.set_text("")
        self.message.set_text("Klangprüfung für diese Auswahl starten.")
        self._refresh()

    def _start(self,*_):
        if self.busy or not self.sources:
            return
        self._invalidate()
        self.message.set_text("Musik wird analysiert. Das kann einige Minuten dauern.")
        self.parent_window._run_background(self._worker,tuple(self.sources),self.FORMATS[self.format.get_selected()],self.ai.get_active() and self.ai_ready,self.learn.get_active())

    def _worker(self,sources,fmt,use_ai,learn):
        parent = self.parent_window
        batch = None
        def progress(msg,frac):
            parent._ui(parent.progress.set_text,msg)
            parent._ui(parent.progress.set_fraction,frac)
        try:
            batch = render_batch(sources,fmt,use_ai,progress,preferences=parent.preferences,learn=learn)
            if parent.closing:
                return
            parent._ui(self._ready,batch)
            batch = None
        except Cancelled:
            parent._ui(self.message.set_text,"Klangprüfung abgebrochen. Originale unverändert.")
        except Exception as e:
            parent._ui(self.message.set_text,f"Klangprüfung fehlgeschlagen: {e}")
        finally:
            if batch:
                batch.cleanup()
            parent._ui(parent._finish,"Bereit")

    def _ready(self,batch):
        if self.parent_window.closing:
            batch.cleanup()
            return
        self.cleanup()
        self.batch = batch
        index = next((i for i,item in enumerate(batch.items) if item.can_save),0)
        self._update_batch(index)

    def _update_batch(self,index=None):
        if self.parent_window.closing or self.batch is None:
            return
        if index is None:
            index = self.batch_select.get_selected()
        index = min(index,len(self.batch.items)-1)
        self._updating_selection = True
        try:
            self.batch_select.set_model(Gtk.StringList.new([i.label for i in self.batch.items]))
            self.batch_select.set_selected(index)
        finally:
            self._updating_selection = False
        text = self.batch.summary()
        if self.batch.cancelled:
            text += " · Abgebrochen; fertige Ergebnisse bleiben verfügbar."
        self.batch_summary.set_text(text)
        self._show_item(index)

    def _selection_changed(self,*_):
        if self._updating_selection or self.busy or not self.batch:
            return
        index = self.batch_select.get_selected()
        if index < len(self.batch.items):
            self._show_item(index)

    def _show_item(self,index):
        self._clear_players()
        self.result = item = self.batch.items[index]
        self.source = item.source
        view = outcome(item)
        self.outcome_title.set_text(view.title)
        self.next_step.set_text(view.next_step)
        self.message.set_text(item.message + (f"\nSpeichern fehlgeschlagen: {item.save_error}" if item.save_error else "") +
                              (f"\nGespeichert: {item.saved_path}" if item.saved_path else ""))
        label = PREFERENCE_CHARACTER_LABELS.get(item.listening_vote.character,"") if item.listening_vote else ""
        self.rating_label.set_text(item.rating or ("Höre beide Varianten kurz an. Was klingt besser? Bewertung für " + label + " wird nur lokal gespeichert."))
        self._refresh_section_list(0)
        self.quality_report.set_text(item.quality_note)
        self.final_report.set_text(item.final_check.text() if item.final_check else "")
        self.final_details.set_expanded(bool(item.status=="blocked"))
        self.quality_details.set_expanded(False)
        self.ai_report.set_text(item.ai_note)
        self.ai_report.set_visible(bool(item.ai_note))
        pv = item.comparison
        if pv:
            self.evidence = PlaybackEvidence(pv.seconds)
            for name,path in pv.clips.items():
                media = Gtk.MediaFile.new_for_filename(str(path))
                media.set_loop(True)
                media.connect("notify::error",self._media_error)
                media.connect("notify::timestamp",self._media_timestamp,name)
                self.players[name] = media
            self.position.set_text(f"Hörprobe ab {pv.source_start:.0f} Sekunden; Vorschlag, falls vorhanden, gleich laut.")
        self._refresh()

    def _refresh_section_list(self,index=None):
        item = self.result
        entries = item.review_sections if item else ()
        if index is None:
            index = self.section_select.get_selected()
        self.section_select.set_model(Gtk.StringList.new([
            f"{section.label} · {item.section_ratings.get(section,'offen')}" for section in entries]))
        if entries:
            self.section_select.set_selected(min(index,len(entries)-1))
        n = len(item.section_ratings) if item else 0
        self.section_info.set_text(f"{n} von {len(entries)} bewertet. Urteile ändern den aktuellen Vorschlag nicht."
                                   + (" Klangcharakter nicht messbar: nur Sitzungswertung." if item and not item.review_character else ""))

    def _section_start(self,*_):
        parent = self.parent_window
        item = self.result
        index = self.section_select.get_selected()
        if self.busy or parent.blind_window or not item or index >= len(item.review_sections):
            return
        self.pause()
        from .section import CONTEXT_SECONDS
        context = CONTEXT_SECONDS if self.section_context.get_active() else 0
        parent._run_background(self._section_worker,item,item.review_sections[index],context)

    def _section_worker(self,item,section,context):
        parent = self.parent_window
        local = None
        try:
            parent._ui(parent.progress.set_text,"Klangstelle für Blindvergleich vorbereiten …")
            local = item.prepare_section(section,context_seconds=context)
        except (Cancelled,EngineError,OSError,ValueError,MemoryError) as exc:
            parent._ui(self.section_info.set_text,f"Klangstelle nicht verfügbar: {exc}")
        finally:
            parent._ui(parent._finish,"Bereit")
        if local is not None:
            if parent.closing or parent.cancel_event.is_set():
                local.cleanup()
            else:
                parent._ui(self._show_section,item,local)

    def _show_section(self,item,local):
        parent = self.parent_window
        if parent.closing or parent.busy or parent.blind_window or self.result is not item:
            local.cleanup()
            return
        from .blind_ui import BlindWindow
        def vote(session,winner,voice_choice):
            try:
                saved = item.rate_section(parent.preferences,local,winner,voice_choice)
                self._refresh_section_list()
                parent._refresh_preferences()
                voice_note = " Format-Referenz beim Gesang bevorzugt; höre den Vorschlag noch einmal kritisch an." if voice_choice=="original" else ""
                return ("Lokal für zukünftige Prüfungen gespeichert." if saved else "Nur für diese Sitzung bewertet.") + voice_note + " Aktueller Vorschlag unverändert."
            except (EngineError,OSError,sqlite3.Error,ValueError) as exc:
                return f"Hörurteil nicht gespeichert: {exc}"
        def close():
            local.cleanup()
            parent._blind_closed()
            self._refresh()
        try:
            parent.blind_window = BlindWindow(parent,local.session,local,vote,close,
                                               section_label=local.section.label,voice_review=True)
            parent.blind_window.present()
            self._refresh()
        except BaseException:
            local.cleanup()
            parent._blind_closed()
            raise

    def _media_error(self,media,*_):
        if media.get_error() is not None:
            self.position.set_text("Wiedergabe fehlgeschlagen. Audio-Ausgabe prüfen.")
            for n,player in self.players.items():
                if player is media:
                    self.evidence.discard(n)
                    self.played.discard(n)
            self._refresh()

    def _media_timestamp(self,media,_prop,name):
        if self.busy or self.active != name or self.players.get(name) is not media or media.get_error() is not None:
            return
        if self.evidence.update(name,media.get_timestamp(),media.get_playing(),media.get_property("seeking")) and name not in self.played:
            self.played.add(name)
            self._refresh()
            if self.result and self.result.listening_vote:
                count = len({ORIGINAL,self.result.suggestion} & self.played)
                self.position.set_text(f"{count} von 2 Varianten ausreichend angehört.")

    def _play(self,name):
        if self.busy or name not in self.players:
            return
        self.evidence.reset_position()
        current = self.players.get(self.active)
        target = self.players[name]
        if current is not None and current is not target:
            ts = current.get_timestamp()
            current.pause()
            if target.is_seekable():
                target.seek(ts)
        self.active = name
        target.play()
        self._refresh()
        self.position.set_text("Original wird abgespielt." if name==ORIGINAL else "Vorschlag wird abgespielt.")

    def _rate(self,choice):
        item = self.result
        if self.busy or not item or not item.listening_vote or not item.comparison or not {ORIGINAL,item.suggestion} <= self.played:
            return
        try:
            record_vote(self.parent_window.preferences,item.listening_vote,item.source,choice)
            name = {"original":"Original","proposal":"Vorschlag","equal":"Gleich gut"}[choice]
            item.rating = f"Hörurteil gespeichert: {name}. Gilt für künftige Prüfungen."
            self.rating_label.set_text(item.rating)
        except (EngineError,OSError,sqlite3.Error) as e:
            self.rating_label.set_text(f"Hörurteil nicht gespeichert: {e}")

    def _keep(self,*_):
        if self.busy or not self.result or not self.result.can_decline:
            return
        self._clear_players()
        self.result.decline()
        self._update_batch()

    def _open_saved(self,*_):
        if self.result and self.result.saved_path:
            self.parent_window.last_out_dir = str(self.result.saved_path.parent)
            self.parent_window.on_open_result(None)

    def _save(self,*_):
        if self.busy or not self.result or not self.result.can_save:
            return
        self.pause()
        self.saving = True
        self.parent_window._run_background(self._save_one_worker,self.result,self.parent_window.out_dir)

    def _save_one_worker(self,item,out_dir):
        parent = self.parent_window
        try:
            parent._ui(parent.progress.set_text,"Abschlusskontrolle und Speichern …")
            dest = item.save(out_dir)
            parent._ui(self._saved_one,dest)
        except Cancelled:
            parent._ui(parent.progress.set_text,"Speichern abgebrochen.")
        except (EngineError,OSError):
            pass  # visible on row
        finally:
            parent._ui(self._save_finished)
            parent._ui(parent._finish,"Bereit")

    def _saved_one(self,dest):
        self.parent_window.last_out_dir = str(dest.parent)
        self.parent_window.open_result.set_sensitive(True)

    def _save_all(self,*_):
        if self.busy or not self.batch or not any(i.can_save for i in self.batch.items):
            return
        # Explicit bulk confirmation; no export with analysis alone.
        dialog = Gtk.MessageDialog(transient_for=self.parent_window,modal=True,
                                   text="Alle noch offenen Vorschläge speichern?",
                                   secondary_text="Auch noch nicht angehörte Vorschläge werden gespeichert, sofern die Abschlusskontrolle bestanden ist. Originaldateien bleiben erhalten.",
                                   buttons=Gtk.ButtonsType.OK_CANCEL)
        def response(dlg,answer):
            dlg.destroy()
            if answer == Gtk.ResponseType.OK and not self.busy:
                self.pause()
                self.saving = True
                self.parent_window._run_background(self._save_worker,self.batch,self.parent_window.out_dir)
        dialog.connect("response",response)
        dialog.present()

    def _save_worker(self,batch,out_dir):
        parent = self.parent_window
        def progress(msg,f):
            parent._ui(parent.progress.set_text,msg)
            parent._ui(parent.progress.set_fraction,f)
        try:
            save_suggestions(batch,out_dir,progress)
        except Exception as exc:
            parent._ui(parent.write,f"Stapel speichern: {exc}")
        finally:
            parent._ui(self._save_finished)
            parent._ui(parent._finish,"Bereit")

    def _save_finished(self):
        self.saving = False
        self._update_batch()
