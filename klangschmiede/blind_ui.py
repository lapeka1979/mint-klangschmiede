"""GTK-Dialog: anonyme Varianten abspielen, erst nach Wahl aufdecken."""
from gi.repository import Gtk


class BlindWindow(Gtk.Window):
    def __init__(self, parent, session, comparison, on_vote, on_close):
        super().__init__(title="Blindhörvergleich", transient_for=parent, modal=True)
        self.set_default_size(520, 460)
        self.session = session
        self.comparison = comparison
        self.on_vote = on_vote
        self.on_done = on_close
        self.media = None
        self.heard = set()
        self.buttons = []
        self.radios = []
        self.threshold = int(min(2.0, comparison.seconds / 2) * 1_000_000)
        self.connect("close-request", self._close)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        self.set_child(box)
        box.append(Gtk.Label(label="Welche Variante klingt für dich besser?", xalign=0, wrap=True))
        self.info = Gtk.Label(label="Zufällige Reihenfolge. Derselbe Ausschnitt, gemessener "
                              "Lautheitsunterschied höchstens 0,3 LU. Höre jede Variante mindestens kurz an.",
                              xalign=0, wrap=True)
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
        for radio in [*self.radios, self.tie]:
            radio.set_active(False)
            radio.connect("toggled", self._update_vote)

    def _stop(self):
        if self.media is not None:
            media, self.media = self.media, None
            media.pause()

    def _play(self, _button, index):
        self._stop()
        media = Gtk.MediaFile.new_for_filename(str(self.comparison.clips[self.session.names[index]]))
        self.media = media
        media.connect("notify::timestamp", self._timestamp, index)
        media.connect("notify::error", self._error)
        self.status.set_text(f"Variante {index+1} wird abgespielt.")
        media.play()

    def _error(self, media, *_args):
        if self.media is media and media.get_error() is not None:
            self.status.set_text("Wiedergabe fehlgeschlagen. Prüfe die Audio-Ausgabe.")

    def _timestamp(self, media, _prop, index):
        if self.media is not media or self.session.voted or media.get_timestamp() < self.threshold:
            return
        self.heard.add(index)
        self.buttons[index].set_label(f"▶ Variante {index+1} ✓")
        ready = len(self.heard) == len(self.session.names)
        for radio in [*self.radios, self.tie]:
            radio.set_sensitive(ready)
        self._update_vote()
        self.status.set_text(f"{len(self.heard)} von {len(self.session.names)} Varianten gehört.")

    def _update_vote(self, *_args):
        chosen = any(r.get_active() for r in [*self.radios, self.tie])
        self.vote_button.set_sensitive(not self.session.voted and chosen
                                       and len(self.heard) == len(self.session.names))

    def _vote(self, *_args):
        if (self.session.voted or len(self.heard) != len(self.session.names)
                or not any(r.get_active() for r in [*self.radios, self.tie])):
            return
        choice = next((i for i, r in enumerate(self.radios) if r.get_active()), None)
        winner = self.session.reveal(choice)
        self._stop()
        self.vote_button.set_sensitive(False)
        for radio in [*self.radios, self.tie]:
            radio.set_sensitive(False)
        for i, name in enumerate(self.session.names):
            self.buttons[i].set_label(f"▶ {i+1}: {name}")
        self.info.set_text("Auflösung: " + ("Keine Präferenz" if winner is None else winner))
        self.status.set_text(self.on_vote(self.session, winner))

    def _close(self, *_args):
        self._stop()
        self.on_done()
        return False
