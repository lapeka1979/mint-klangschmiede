"""GTK-Dialog: anonyme Varianten abspielen, erst nach Wahl aufdecken."""
from gi.repository import Gtk
from .blind import voice_rating_from_selection
from .section import credit_target


class BlindWindow(Gtk.Window):
    def __init__(self, parent, session, comparison, on_vote, on_close, section_label=None, voice_review=False):
        super().__init__(title="Blindhörvergleich", transient_for=parent, modal=True)
        self.set_default_size(520, 550 if voice_review else 460)
        self.voice_review = voice_review
        self.session = session
        self.comparison = comparison
        self.on_vote = on_vote
        self.on_done = on_close
        self.media = None
        self.section_mode = section_label is not None
        self.section_media = {}
        self.target_intervals = {}
        self.last_timestamp = None
        self.heard = set()
        self.buttons = []
        self.radios = []
        target = comparison.target_bounds if self.section_mode else (0,comparison.seconds)
        self.target_bounds = tuple(round(v*1_000_000) for v in target)
        self.threshold = int(min(2.0, (target[1]-target[0])/2) * 1_000_000)
        self.connect("close-request", self._close)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        self.set_child(box)
        box.append(Gtk.Label(label="Welche Variante klingt für dich besser?", xalign=0, wrap=True))
        self.info = Gtk.Label(label="Zufällige Reihenfolge. Derselbe Ausschnitt, gemessener "
                              "Lautheitsunterschied höchstens 0,3 LU. Höre jede Variante mindestens kurz an.",
                              xalign=0, wrap=True)
        if section_label:
            self.info.set_text(f"{section_label} – Vergleich mit 0-%-Formatreferenz, nicht mit einer anderen Kodierung. "
                               "Zufällige Reihenfolge, höchstens 0,3 LU Unterschied. Beide Varianten anhören. "
                               "Bei Überschneidungen wird die Gruppe zusammen bewertet. "
                               f"Hörprobe {comparison.seconds:.1f} s, Korrektur bei {target[0]:.1f}–{target[1]:.1f} s. "
                               "Bewertung erst nach Anhören der Korrekturstelle in beiden Varianten.")
        box.append(self.info)
        # Bei zwei Zielbändern sind bis zu neun EQ-Varianten möglich.
        # Die Bedienelemente für die Abstimmung bleiben deshalb außerhalb
        # der scrollbaren Variantenliste sichtbar.
        variant_scroll = Gtk.ScrolledWindow(vexpand=True)
        variant_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        variant_scroll.set_min_content_height(120)
        variant_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        variant_scroll.set_child(variant_box)
        box.append(variant_scroll)
        group = None
        for i in range(len(session.names)):
            row = Gtk.Box(spacing=10)
            play = Gtk.Button(label=f"▶ Variante {i+1}")
            play.set_hexpand(True)
            play.connect("clicked", self._play, i)
            row.append(play)
            radio = Gtk.CheckButton(label="Bevorzugt")
            if group is not None:
                radio.set_group(group)
            else:
                group = radio
            radio.set_sensitive(False)
            row.append(radio)
            variant_box.append(row)
            self.buttons.append(play)
            self.radios.append(radio)
        self.tie = Gtk.CheckButton(label="Keine Präferenz")
        self.tie.set_group(group)
        self.tie.set_sensitive(False)
        box.append(self.tie)
        if voice_review:
            box.append(Gtk.Label(label="Gesang: Welche Variante klingt natürlicher? (optional)",xalign=0,wrap=True))
            self.voice_select = Gtk.DropDown.new_from_strings([
                "Nicht hörbar / nicht beurteilbar","Variante 1","Variante 2","Gleich natürlich"])
            self.voice_select.set_selected(0)
            self.voice_select.set_sensitive(False)
            box.append(self.voice_select)
        self.status = Gtk.Label(label="Noch keine Variante gehört.", xalign=0, wrap=True)
        box.append(self.status)
        actions = Gtk.Box(spacing=8)
        stop = Gtk.Button(label="Stopp")
        stop.connect("clicked", lambda *_: self._stop())
        actions.append(stop)
        self.vote_button = Gtk.Button(label="Bewertung abgeben & aufdecken")
        self.vote_button.set_sensitive(False)
        self.vote_button.connect("clicked", self._vote)
        actions.append(self.vote_button)
        close = Gtk.Button(label="Schließen")
        close.connect("clicked", lambda *_: self.close())
        actions.append(close)
        box.append(actions)
        if self.section_mode:
            for i,name in enumerate(session.names):
                media = Gtk.MediaFile.new_for_filename(str(comparison.clips[name]))
                media.connect("notify::timestamp",self._timestamp,i)
                media.connect("notify::error",self._error,i)
                self.section_media[i] = media
        for radio in [*self.radios, self.tie]:
            radio.set_active(False)
            radio.connect("toggled", self._update_vote)

    def _stop(self):
        if self.media is not None:
            media, self.media = self.media, None
            media.pause()

    def _play(self, _button, index):
        position = (self.media.get_timestamp() if self.section_mode and self.media is not None
                    and self.media.get_playing() else 0)
        self._stop()
        if (self.section_mode and index in self.section_media
                and self.section_media[index].get_error() is None):
            media = self.section_media[index]
        else:
            media = Gtk.MediaFile.new_for_filename(str(self.comparison.clips[self.session.names[index]]))
            media.connect("notify::timestamp", self._timestamp, index)
            media.connect("notify::error", self._error, index)
            if self.section_mode:
                self.section_media[index] = media
        self.last_timestamp = None
        if self.section_mode and media.is_seekable():
            media.seek(position)
        self.media = media
        self.status.set_text(f"Variante {index+1} wird abgespielt.")
        if media.get_error() is not None:
            self._error(media, None, index)
            return
        media.play()

    def _error(self, media, _prop, index):
        if self.session.voted or media.get_error() is None:
            return
        if self.media is not media and self.section_media.get(index) is not media:
            return
        # A failed stream cannot supply valid listening evidence. Keep other
        # variants' credit, but require this variant to be heard again.
        self.heard.discard(index)
        self.target_intervals.pop(index, None)
        if self.media is media:
            self.last_timestamp = None
        self.buttons[index].set_label(f"▶ Variante {index+1}")
        self._sync_review_controls()
        self.status.set_text("Wiedergabe fehlgeschlagen. Prüfe die Audio-Ausgabe.")

    def _timestamp(self, media, _prop, index):
        if self.media is not media or self.session.voted or media.get_error() is not None:
            return
        timestamp = media.get_timestamp()
        if self.section_mode:
            # Context and repeated playback of the same fragment do not count.
            previous, self.last_timestamp = self.last_timestamp, timestamp
            if media.get_property("seeking"):
                self.last_timestamp = None
                return
            if media.get_playing():
                self.target_intervals[index] = credit_target(self.target_intervals.get(index,[]),
                                                             previous,timestamp,self.target_bounds)
            if sum(b-a for a,b in self.target_intervals.get(index,[])) < self.threshold:
                return
        elif timestamp < self.threshold:
            return
        self.heard.add(index)
        self.buttons[index].set_label(f"▶ Variante {index+1} ✓")
        self._sync_review_controls()
        self.status.set_text(f"{len(self.heard)} von {len(self.session.names)} Varianten gehört.")

    def _sync_review_controls(self):
        ready = not self.session.voted and len(self.heard) == len(self.session.names)
        for radio in [*self.radios, self.tie]:
            radio.set_sensitive(ready)
        if self.voice_review:
            self.voice_select.set_sensitive(ready)
        self._update_vote()

    def _update_vote(self, *_args):
        chosen = any(r.get_active() for r in [*self.radios, self.tie])
        self.vote_button.set_sensitive(not self.session.voted and chosen
                                       and len(self.heard) == len(self.session.names))

    def _vote(self, *_args):
        if (self.session.voted or len(self.heard) != len(self.session.names)
                or not any(r.get_active() for r in [*self.radios, self.tie])):
            return
        choice = next((i for i, r in enumerate(self.radios) if r.get_active()), None)
        voice_selection = self.voice_select.get_selected() if self.voice_review else 0
        winner = self.session.reveal(choice)
        self._stop()
        self.vote_button.set_sensitive(False)
        for radio in [*self.radios, self.tie]:
            radio.set_sensitive(False)
        for i, name in enumerate(self.session.names):
            self.buttons[i].set_label(f"▶ {i+1}: {name}")
        self.info.set_text("Auflösung: " + ("Keine Präferenz" if winner is None else winner))
        if self.voice_review:
            self.voice_select.set_sensitive(False)
            voice = voice_rating_from_selection(self.session,voice_selection)
            self.status.set_text(self.on_vote(self.session,winner,voice))
        else:
            self.status.set_text(self.on_vote(self.session, winner))

    def _close(self, *_args):
        self._stop()
        self.section_media.clear()
        self.on_done()
        return False
