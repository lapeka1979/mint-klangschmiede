# Klangschmiede

Mastering für Suno-Songs unter Linux Mint, wie Mixea bei DistroKid, nur lokal und kostenlos.

![Klangschmiede](https://raw.githubusercontent.com/lapeka1979/mint-klangschmiede/screenshots/fenster.png)

*(Screenshot wird bei jedem Build automatisch erneuert.)*

## Version 2.0 – Quality First

**Intelligent** ist das neue Standardprofil. Es untersucht den Song mit
konservativen Schwellenwerten, übernimmt keine automatischen Stereo-, Exciter-
oder Kompressionseingriffe und behält den Originalpegel bei. Nur bei auffälligen
Frequenzbereichen wird ein sanfter dynamischer EQ vorgeschlagen bzw. angewendet.
Falls der True Peak zu hoch ist, senkt ein konstanter Gain das Signal ab; ein
bestimmtes LUFS-Ziel wird nicht durch einen Limiter erzwungen.

**Originalgetreu** (oder Intensität 0 %) überspringt sämtliche Filter,
Stem-Trennung, Fades, Normalisierung und Limiter. Das gewählte Zielformat wird
weiterhin erzeugt. MP3 → MP3 und FLAC → FLAC werden dabei ohne Neukodierung
übernommen. WAV 24 Bit kann bei höherauflösenden oder Float-Quellen quantisieren.
Ein Formatwechsel ist nicht grundsätzlich bitidentisch.

Die Intensität skaliert EQ, Kompression, Stereobreite, Sättigung und Referenz-EQ.
Manuell aktivierte Stem-Trennung, Fades und die Lautheitszielsetzung sind bei
Intensität über 0 % separate Funktionen. Stilprofile sind Startpunkte, keine
garantierte Verbesserung. Für alle dynamikgeschützten Profile wird das
Lautheitsziel nur soweit möglich ohne Limiter erreicht.

Beim Wechsel eines Presets werden dessen Regler und Klangschalter übernommen.
Beim ersten Start nach 1.x werden alte Klangregler absichtlich auf Intelligent
zurückgesetzt, damit aggressive Alt-Einstellungen nicht weiterwirken. Ausgabeformate,
gewählte Ordner und A/B-Einstellungen bleiben erhalten.

Die A/B-Vorschau verarbeitet zuerst den **ganzen Song im ersten ausgewählten
Exportformat** und spielt anschließend denselben Ausschnitt beider Dateien ab.
Das dauert länger als bisher, berücksichtigt aber die tatsächliche Verarbeitung
und den Codec. Beim Export werden die Messwerte und mögliche True-Peak- oder
Lautheitsumfang-Abweichungen angezeigt. Diese Messungen sind keine Hörbewertung.

## Version 2.1 – Hörvergleich

Im Bereich **Vorhören** rendert „Vorschau erstellen“ die aktuelle Einstellung,
„Varianten vergleichen“ zusätzlich Intelligent und ein frei wählbares Profil
(identische Einstellungen werden nur einmal gerendert). A ist das Original,
B wählt eine der fertigen Varianten. Beim Umschalten bleibt die Abspielposition
erhalten. Der Vergleich benutzt denselben Original-Zeitbereich, auch wenn ein
Master führende oder nachlaufende Stille entfernt hat. Lautheitsangleichung
ist optional und beeinflusst nur die Vergleichswiedergabe, niemals den Export.

Mit **B speichern** wird der vollständige, bereits gerenderte Export im ersten
ausgewählten Ausgabeformat in den Unterordner `vergleich` des Zielordners
kopiert. Vorherige Vergleichsdaten bleiben erhalten; bei Namenskollisionen
wird ein neuer Name gewählt. Auto- und Album-Einstellungen werden für die
Vorschau genauso berechnet wie für den Stapel-Export.

Stereo-Frequenzmessungen berücksichtigen nun die Energie aller Kanäle. Beim
dynamikgeschützten Export werden nach der Kodierung auftretende Spitzenpegel
bei Bedarf mit bis zu drei erneuten Exportversuchen aus dem Float-Master
korrigiert. Diese nutzen ausschließlich konstante Pegelabsenkung; der
Originalmodus bleibt unberührt.

## Version 2.2 – Messbarer Klangvergleich

Nach einer Vorschau zeigt **Klangveränderungen und Empfehlung** die Messwerte für
die gewählte B-Variante. Sie beziehen sich auf den gemeinsamen Ausschnitt vor der
Lautheitsangleichung der Wiedergabe:

- Peak/RMS (Crest) und Spanne aktiver 50-ms-RMS-Fenster (95. minus 10. Perzentil)
- Frequenzenergie in sechs Bändern von Subbass bis Brillanz, relativ zur Gesamtenergie
- Stereo-Seitenenergie, L/R-Korrelation, Kanalzahl und Abtastrate
- integrierte Lautheit und True Peak
- Hinweise bei deutlichen Änderungen und gegebenenfalls eine vorgeschlagene
  halbierte Intensität für einen weiteren Hörvergleich

Die Schwellen (z. B. 2 dB Dynamikverlust, 2,5 dB relative Bandänderung oder
8 Prozentpunkte Seitenenergie) sind bewusst heuristisch. Sie sind keine
Klangnote und keine Aussage, dass ein Genre zu viel Bass oder zu wenig
Höhen hat. Reine Pegeländerungen verändern die energiebezogenen Werte
nicht. Bei Stille oder zu wenig Signal sind Werte nicht messbar.
Bei Mehrkanaldateien bezieht sich die Stereoanalyse auf den Downmix.

**Vorhandenen Master analysieren …** vergleicht den markierten Originalsong
direkt mit einer schon bearbeiteten Datei; beide werden nur gelesen.
Die GUI vergleicht ab 0 s für die gemeinsame Dauer. Für einen bekannten
Zeitversatz oder eine begrenzte Dauer gibt es die CLI:

```bash
mint-klangschmiede --cli original.wav --qualitaetsvergleich master.mp3
mint-klangschmiede --cli original.wav --qualitaetsvergleich master.wav --original-start 1.2 --vergleich-dauer 30
mint-klangschmiede --cli original.wav --qualitaetsvergleich master.wav --qualitaet-json
```

Der Zeitversatz wird nicht automatisch ermittelt; beide Dateien müssen
inhaltlich zusammengehören. Die Analyse beweist nicht, welche Variante
besser klingt.

## Version 2.3 – Adaptiver Mastering-Assistent

Hinweis: Ab 2.5 ersetzt die zeitliche Klangdiagnose die globale Spektralheuristik
für die adaptive Kandidatenwahl (siehe unten).

Im Vorhörbereich **Adaptiver Assistent** wählen und eine maximale Intensität
(5–50 %, Standard 35 %) festlegen. Der Assistent verwendet das erste ausgewählte
Ausgabeformat und eine eigene, dynamikgeschützte Mastering-Kette. Manuelle
Effekte, Stem-Trennung, Album-Modus, Referenzabgleich und Fades werden in diesem
Modus bewusst nicht eingesetzt.

1. Das Original wird einmal konservativ auf auffällige Tiefmitten (200–500 Hz)
   und Höhen (5–10 kHz) untersucht.
2. 0 % im gleichen Ausgabeformat dient als Format-Referenz. Bei möglichem
   Spitzenpegelproblem gibt es außerdem eine reine Pegelschutz-Variante.
3. Nur bei EQ-Auffälligkeit werden die Stufen 10, 20, 35 und gegebenenfalls 50 %
   bis zur gewählten Obergrenze gerendert (keine doppelten Stufen).
4. Für alle Kandidaten werden Gesamtsong und Hör-Ausschnitt geprüft. Auffällige
   Dynamik-/Spektral-/Stereoänderungen, technische Warnungen oder nicht
   zuverlässig messbare Signale verhindern eine Empfehlung.
5. Als Hörvorschlag gilt die kleinste getestete Intensität mit mindestens
   0,2 dB mittlerer Absenkung in einem Zielband gegenüber dem 0 %-Export, ohne
   gegenläufige Änderung >0,2 dB in einem anderen Zielband. Das ist eine
   Messschwelle, keine behauptete Hörschwelle. Ist keine eindeutige Korrektur
   belegt, bleibt A (Original) der Vorschlag; bei reinem Spitzenpegelproblem
   kann stattdessen der konstante Pegelschutz vorgeschlagen werden.

Die Format-Referenz trennt Codec-Effekte von der EQ-Wirkung. Alle gerenderten
Kandidaten bleiben für den Hörvergleich wählbar – **B speichern** kopiert nur
die vom Nutzer gewählte Datei. Die Prüfung von Gesamtmessung und Ausschnitt
garantiert nicht, dass zu jeder Zeit alle Artefakte erkannt werden.

CLI (expliziter Variantenexport in den Unterordner `vergleich`):

```bash
mint-klangschmiede --cli song.wav --adaptiv --adaptiv-max 35 --formate wav
```

## Version 2.4 – Blindhörvergleich und Hörpräferenzen

Nach einer lautheitsangepassten Vorschau **Blindhörvergleich** öffnen.
Die Software misst die fertigen Wiedergabeausschnitte erneut; bei Stille,
fehlender Angleichung oder mehr als 0,3 LU Unterschied wird der Test abgelehnt.
Anonyme, zufällig sortierte Varianten spielen denselben Abschnitt ab.
Erst nach dem Anhören aller Varianten kann man abstimmen oder „Keine Präferenz“
wählen. Die Auflösung zeigt die Namen; der Favorit wird zum regulären Vorhören
ausgewählt, aber nicht automatisch exportiert.

Beim adaptiven Assistenten stehen nur Original und tatsächliche EQ-Stufen zur
Wahl: 0-%-Formatreferenz und reiner Pegelschutz würden als zusätzliche
Original-ähnliche Kandidaten die Auswahl verzerren. Ohne EQ-Stufe gibt es
keinen adaptiven Blindtest. Im gewöhnlichen Vergleich bleiben alle Varianten
hörbar, dessen heterogene Einstellungen werden nicht als EQ-Präferenz gelernt.

Adaptive Bewertungen werden lokal in einer SQLite-Datei neben den Einstellungen
gespeichert (SHA-256 der Ausgangsdatei, Zielformat, bevorzugte Stärke oder keine
Präferenz). Wiederholung derselben Dateiversion und desselben Formats ersetzt
die vorherige Wahl. Anders kodierte Dateien können als verschiedene Quellen
zählen. Erst ab drei verschiedenen Dateien pro Format und mindestens zwei
Dritteln gleichlautender Entscheidungen erscheint ein persönlicher Hörhinweis.
Eine bevorzugte EQ-Stärke wird nur bei einem aktuell messbar geeigneten
Kandidaten empfohlen. Die Messregeln bleiben unverändert; keine automatische
Klangänderung oder Modelltraining. Unter **Hörpräferenzen** lassen sich die
Bewertungen ansehen und nach Bestätigung löschen.

## Version 2.5 – Zeitliche Klangdiagnose

**Zeitliche Klangdiagnose** neben dem Vorhörbereich analysiert den ausgewählten
Song ohne Export. Alternativ:

```bash
mint-klangschmiede --cli song.m4a --klangdiagnose
```

- Energieanteile der Frequenzbänder werden pro Sekunde über alle Kanäle gemessen,
  nicht aus einer Mono-Summe. Leise Fenster werden ausgeschlossen.
- Markiert werden mindestens zwei aufeinanderfolgende Fenster, deren Anteil um
  mindestens 6 dB über dem Median desselben Songs liegt und einen bandbezogenen
  Mindestanteil erreicht (Bass 60–180 Hz, Tiefmitten 200–500 Hz, Präsenz
  2–4 kHz, Höhen 5–10 kHz). Präsenzrückgang wird bei ausreichend vorhandener
  Präsenz im Median auch als relativer Abfall gemeldet.
- Mindestens fünf aktive Fenster sind notwendig. Kurze Einzelereignisse,
  gleichbleibende Klangbalance und nicht messbare Frequenzbänder werden nicht
  als zeitliche Auffälligkeit gemeldet.
- Die Diagnose enthält Zeitgrenzen; der GTK-Dialog kann den Vorschauausschnitt
  auf die deutlichste EQ-Kandidatenstelle setzen.
- Im adaptiven Assistenten lösen ausschließlich Tiefmitten-/Höhen-Zeitfenster
  EQ-Kandidaten aus. Die vorhandene dynamische EQ-Absenkung ist auf diese
  Fenster begrenzt, mit 50-ms-Flanken innerhalb der Grenzen. Enthält die
  gewählte Vorschau keine ausreichende Überlappung, wird sie zu einem
  markierten Abschnitt verschoben. Keine zusätzliche
  Sibilanzbearbeitung, kein Bass-/Präsenz-Boost, kein automatisches
  Stem-Mastering. Konstanter Pegelschutz bleibt separat möglich.
- Die Wirkung wird für jedes Zielband im längsten markierten Zeitfenster
  gegenüber der 0-%-Formatreferenz kontrolliert (mindestens 0,2 dB Absenkung,
  keine gegenläufige Änderung >0,2 dB). Gesamtsong- und Ausschnitts-
  Qualitätswarnungen bleiben Ausschlussgründe. Das testet Wirkung, nicht
  subjektive Verbesserung. Alte globale EQ-Blindbewertungen bleiben lokal
  gespeichert, werden aber nicht als Präferenzen für den neuen lokalen EQ
  verwendet; neue Bewertungen beginnen getrennt.

Diese heuristische Analyse erkennt weder die Herkunft aus Suno/Mureka noch
Stimmen, KI-Flirren oder Überkompression zuverlässig. Geringe Crest-/LRA-Werte
sind ein Dynamikhinweis, kein Beweis einer Kompression. Ein gleichmäßig
auffälliges Spektrum kann unbemerkt bleiben; natürliche Instrumente können
relative Ausreißer erzeugen. Der normale Intelligent-Modus und manuelle
Profile behalten ihre bisherigen Einstellungen. Der Blindhörvergleich bleibt
die Entscheidungsgrundlage.

## Version 2.6 – Unabhängige Bandkorrekturen

Der adaptive Assistent rendert je erkanntem Zielband (Tiefmitten bzw. Höhen)
getrennte Kandidaten in den gewählten Intensitätsstufen. Eine Einzelkorrektur
muss in ihrem eigenen Zielband mindestens 0,2 dB lokale Absenkung gegenüber
dem 0-%-Export erreichen. Messwerte der anderen erkannten Zielbänder dürfen
nicht um mehr als 0,2 dB ansteigen; fehlende Messungen oder Qualitätswarnungen
blockieren die Empfehlung.

Erst wenn beide Bänder unabhängig bestätigt sind, entsteht genau eine
Kombination aus ihren jeweils kleinsten wirksamen Intensitäten. Diese
Kombination wird erneut als Ganzes überprüft; jedes angewendete Band muss
weiterhin die Wirkungsschwelle erreichen. Bereits gerenderte Einzelvarianten
und Format-Referenz werden ohne neue Kodierung wiederverwendet. Bei nicht
bestätigter Kombination bleibt die kleinste geeignete Einzelvariante (oder
Original bzw. Pegelschutz) der Hörvorschlag. Die Anzahl gerenderter
EQ-Varianten beträgt maximal acht Einzelvarianten plus eine Kombination,
abhängig von gewählter Obergrenze und erkannten Bändern.

Der gemeinsame Hör-Ausschnitt soll möglichst beide Zielbänder enthalten.
Sind Zeitfenster zu weit voneinander entfernt, können nicht alle Effekte
im selben kurzen Ausschnitt hörbar sein. Der adaptive Blindvergleich nimmt
nur bestätigte Profile auf, deren jeweilige Zielbänder im Ausschnitt liegen.
Die normale Vorschau bietet weiterhin alle gerenderten Varianten an.
Persönliche Blindbewertungen speichern die konkrete Band-Stärke-Kombination
statt nur einer Prozentzahl. Frühere globale und gemeinsame lokale Stimmen
bleiben lokal gespeichert, werden aber nicht mit 2.6-Bandprofilen vermischt.
Das Verfahren bleibt eine Messheuristik; keine automatische Klanggarantie.

## Version 2.7 – Individuelle Zeitfenster statt pauschaler Bandstärke

Ab Version 2.7 wird die Wirkung in **jedem** markierten Abschnitt gemessen.
Für jede EQ-Einzelvariante und die 0-%-Referenz werden die Audiodaten einmal
dekodiert und anschließend alle Fenster mit derselben spektralen Messlogik
untersucht. Die Anzahl der vollständigen Test-Exporte wächst dadurch nicht
mit der Zahl der Zeitfenster.

Ein Zeitfenster zählt nur dann als bestätigt, wenn seine lokale
Zielbandenergie relativ zur Gesamtsignalenergie um mindestens 0,2 dB sinkt,
keine lokalen Erhaltungs-/Codec-Warnungen auftreten und der zugrunde
liegende Einzelkandidat auch die bisherigen globalen Prüfungen erfüllt.
Die schwächste bestätigte Stärke wird pro Zeitfenster ausgewählt. Ein
teilweise wirksamer Einzeltest ist kein eigenständiger Hörvorschlag.

Wenn die ausgewählten Fenster nicht genau einer bereits bestätigten
Variante entsprechen, erzeugt der Assistent höchstens einen zusätzlichen
Endkandidaten mit variabler Stärke pro Zeitfenster und 50-ms-Flanken.
Die bisherigen Test-Exporte werden wiederverwendet. Der Endkandidat muss
an allen angewendeten Fenstern erneut wirksam sein. Alle übrigen markierten
Fenster dürfen höchstens 0,2 dB vom Format-Referenzwert abweichen und
keine lokalen Warnungen zeigen. Bei fehlender Bestätigung fällt die
Empfehlung auf eine vollständig bestätigte Einzelvariante, Pegelschutz oder
Original zurück. Die normalen Varianten bleiben zum eigenen Anhören
verfügbar. Kein automatischer Export durch die GUI.

Der Detailbericht zeigt Zeit, Band, getestete Stärke, Messdifferenz und
Status pro Fenster. Der Blindtest setzt voraus, dass jede gewählte
Band-Stärke-Kombination wenigstens in einem bestätigten Fenster im
gemeinsamen Ausschnitt vertreten ist; er kann nicht alle weit auseinander
liegenden Abschnitte abdecken. Bewertungen werden unter einer neuen
Schema-Version gespeichert; frühere Bandprofile bleiben getrennt erhalten.
Es wird keine Klangqualität garantiert: 0,2 dB ist eine technische
Messschwelle, keine nachgewiesene Hörschwelle.

## Was es macht

0. **Automatisch einstellen**: analysiert den markierten Song (Frequenzbalance, Bass-Stereo, Dynamik), setzt Häkchen und Regler passend und erklärt im Protokoll, warum. Beim Stapelbetrieb kann jeder Song seine eigene Empfehlung bekommen („Jeden Song automatisch einstellen“).

1. **Suno-Korrekturen** (einzeln abschaltbar)
   - Rumpeln unter 30 Hz entfernen
   - scharfe Höhen und „Zischeln“ zähmen (De-Esser und Absenkung um 9,5 kHz)
   - matschige Mitten um 300 Hz absenken
   - Bass unter 120 Hz in Mono
   - dünnen Bass um 90 Hz anheben
   - Gesang hervorheben (sanft um 3 kHz)
   - **Glanz**: Viele Suno-MP3s haben über 16 kHz nichts mehr. Ein Exciter ergänzt dort Obertöne. Die automatische Einstellung erkennt abgeschnittene Höhen selbst.
   - Stille am Anfang und Ende entfernen, optional am Ende ausblenden (Sekunden einstellbar)
2. **Mastering-Kette 2.0**
   - **Dynamischer EQ**: Schärfe (4,5–10 kHz), Matsch (180–500 Hz) und Zischlaute werden nur in den Momenten abgesenkt, in denen sie lauter sind als sonst in diesem Song. Ruhige Stellen bleiben unberührt.
   - **Mehrband-Kompression**: Bass, Mitten und Höhen werden getrennt verdichtet (Weichen bei 120 Hz und 2,5 kHz), kein „Pumpen“ durch laute Bässe.
   - **Mitte/Seite**: Bass-Mono und „Luft“ (+2 dB ab 8 kHz) nur auf dem Seitensignal. Gesang in der Mitte bleibt unverändert.
   - **Wärme**: sanfte, parallele Sättigung gegen den sterilen Digitalklang.
   - Kompression, Stereobreite und Wärme stufenlos einstellbar.
3. **Lautheit nach EBU R128** in zwei Durchgängen und **True-Peak-Limiter**
4. **Vorhören (A/B)**: 30-Sekunden-Ausschnitt mit den aktuellen Einstellungen. Original und Master lassen sich an derselben Stelle umschalten, auf Wunsch gleich laut, damit man den Klang vergleicht und nicht nur die Lautstärke. Leertaste spielt ab, Taste A/B wechselt. Darunter zeigt eine **Frequenzkurve** Original und Master übereinander.
5. **Export** als WAV 24 Bit, WAV 16 Bit (mit Dither, für Vertriebe wie DistroKid), FLAC und/oder MP3 320 kbps. Titel und Interpret werden übernommen.
6. **Album-Modus**: Bei mehreren Songs bleiben die Lautheitsunterschiede erhalten (höchstens ±3 LU um das Ziel). Eine Ballade bleibt leiser als der Party-Song.

Laufende Vorgänge lassen sich jederzeit **abbrechen**. Fertige Songs bleiben erhalten.

### Presets

Die neuen Profile Intelligent, Originalgetreu, Studio Master, Vocal Clear,
Warm & Natural, Dynamic & Punch, Disco Polo, Schlager & Pop, Dance & Techno und
Ballade arbeiten mit klangschonenden Startwerten. Die folgenden klassischen
Lautheitsprofile bleiben für gezielte Bearbeitung verfügbar:


| Preset | Ziel | Wofür |
|---|---|---|
| Streaming | −14 LUFS, −1 dBTP | Spotify, YouTube, Apple Music |
| Laut | −10 LUFS, −1 dBTP | Club, Autoradio, „so laut wie die Charts“ |
| Dynamisch | −16 LUFS | ruhige Songs, Balladen |
| Referenzsong angleichen | Lautheit der Referenz | Klangfarbe an einen Lieblingssong angleichen |

Beim Referenz-Abgleich werden die mittleren Frequenzspektren beider Songs verglichen. Aus dem Unterschied entsteht ein geglätteter, auf ±6 dB begrenzter Equalizer (linearphasig). Die Stärke ist einstellbar.

Alle Einstellungen werden beim Schließen gespeichert (`~/.config/mint-klangschmiede/einstellungen.json`) und beim nächsten Start wiederhergestellt.

## Installation

`.deb` aus den [Releases](../../releases) oder aus dem letzten Actions-Lauf (Artefakt) laden, dann:

```sh
sudo apt install ./mint-klangschmiede_*_all.deb
```

Danach steht „Klangschmiede“ im Menü. Songs können per Drag & Drop (auch ganze Ordner), über „Ordner …“ oder über „Öffnen mit“ hineingegeben werden. In der Songliste steht neben jedem Song sein Status (Lautheit, läuft, fertig mit vorher → nachher, Fehler). Der Ordner-Knopf neben „Abbrechen“ öffnet die fertigen Dateien im Dateimanager.

## Profi-Modus: Stem-Trennung

Mit „Installieren …“ wird [Demucs](https://github.com/adefossez/demucs) samt PyTorch (ca. 1,2 GB, einmalig, braucht Internet) in eine eigene Umgebung unter `~/.local/share/mint-klangschmiede/stems-venv` installiert. Das System bleibt unberührt. Wer den Ordner löscht, entfernt alles wieder.

Ist „Stem-Trennung“ an, wird jeder Song per KI in **Gesang, Drums, Bass und Rest** zerlegt und jede Spur einzeln bearbeitet:

- **Gesang**: dynamischer De-Esser und Schärfe-Zähmung nur auf der Stimme, leichte Präsenz, sanfte Kompression, Lautstärke −3 … +3 dB einstellbar
- **Drums**: Kompressor mit langsamem Attack, der die Anschläge durchlässt (Regler „Drum-Punch“)
- **Bass**: Mono und verdichtet
- **Rest**: Mitten leicht entschlackt, etwas breiter. Der Gesang bleibt in der Mitte.
- **Gesang säubern**: sanfte, adaptive Rauschminderung nur auf der Stimme gegen das „digitale Flirren“ mancher Suno-Stimmen

Optional zusätzlich: eine **gemasterte Instrumental-Version** (`<Song>_instrumental_klangschmiede.*`) und die **rohen Spuren** als WAV 24 Bit (Ordner `<Song>_spuren`).

Danach wird neu gemischt und die normale Mastering-Kette läuft über den neuen Mix. Dauer: etwa 1–2 Minuten pro Song (CPU).

**Trennqualität**: „schnell“ (Modell `htdemucs`) oder „hoch“ (`htdemucs_ft`, vier feinjustierte Modelle, sauberer getrennter Gesang, etwa viermal so lange).

## Ordner überwachen

Schalter „Ordner überwachen“ einschalten (Standard: Downloads). Jeder neue Song, der dort landet, wird automatisch gemastert und in den Unterordner `klangschmiede` gelegt. Schon vorhandene Dateien werden nicht angefasst. Mit „Jeden Song automatisch einstellen“ bekommt jeder Song seine eigene Empfehlung.

## Kommandozeile (Stapelbetrieb)

```sh
mint-klangschmiede --cli *.mp3 --preset intelligent --formate wav
mint-klangschmiede --cli song.wav --preset original --formate wav
mint-klangschmiede --cli song.wav --varianten "original,intelligent,Studio Master" --formate wav
mint-klangschmiede --cli song.wav --preset "Disco Polo" --intensitaet 20 --formate wav
mint-klangschmiede --cli *.mp3 --preset streaming --formate wav,mp3
mint-klangschmiede --cli song.m4a --referenz vorbild.mp3
mint-klangschmiede --cli *.mp3 --nur-analyse
mint-klangschmiede --cli --ueberwachen ~/Downloads --auto
mint-klangschmiede --cli --profi-installieren
mint-klangschmiede --cli song.mp3 --profi --instrumental --spuren
```

Mit `--varianten` werden die gewählten Profile in getrennte Unterordner exportiert;
so bleiben sie ohne Überschreiben für den eigenen Hörvergleich verfügbar.

## Hinweis

Was die MP3/M4A-Kompression schon entfernt hat, kann kein Mastering zurückholen. Das beste Ergebnis gibt es mit dem WAV-Download aus Suno als Ausgangsmaterial.

## Neue Version veröffentlichen

Versionsnummer in `klangschmiede/__init__.py` erhöhen, dann einen Tag `vX.Y.Z` pushen. GitHub Actions testet, baut die `.deb` und hängt sie an das Release.

### Persönlicher Abschnitts-Hörvergleich (2.8)

Nach dem adaptiven Vergleich zeigt **Abschnitt prüfen** die bestätigten Fenster des
empfohlenen EQ-Kandidaten. Überlappende Fenster bilden eine gemeinsame Hörgruppe.
Die Software schneidet beide Varianten aus vorhandenen Exporten: 0-%-Formatreferenz
und korrigierte Version, zufällig angeordnet, mit maximal 0,3 LU gemessenem
Lautheitsunterschied. Das trennt die EQ-Wirkung möglichst von Formatänderungen;
der Originaldatei-Vergleich bleibt in der normalen A/B-Ansicht verfügbar.
Bei vorbereitetem, seekfähigem GTK-Audio wird beim Wechsel dieselbe Position
angefahren; sonst beginnt der Ausschnitt erneut. Kein garantierter lückenloser Wechsel.

Nach dem Aufdecken wird die Entscheidung lokal je Datei, Format, Fenster und Stärke
gespeichert (nur Hash und Bewertungsdaten). Dieselbe Datei zählt für persönliche
Hinweise pro Profil höchstens einmal. Widersprüchliche Entscheidungen zählen als
uneindeutig. Ab drei Dateien und mindestens zwei Dritteln Zustimmung bzw. Ablehnung
erscheint ein Hörhinweis, keine automatische Einstellung.

**Nur akzeptierte Abschnitte vorbereiten** nutzt ausschließlich in der aktuellen
Sitzung ausdrücklich akzeptierte Gruppen. Nicht bewertete, abgelehnte und
unentschiedene Abschnitte entfallen. Sind alle akzeptiert, bleibt der vorhandene
Export erhalten. Andernfalls wird der reduzierte Plan neu gerendert und auf
Globalklang und alle ursprünglichen Fenster überprüft. Bei fehlender Bestätigung
bleibt der alte Vergleich erhalten. Anschließend kann B wie gewohnt gespeichert
werden; Originaldatei und bisherige Exporte werden nicht überschrieben.

### Differenzierte Klangdiagnose (2.9)

Die bestehende 1-s-Analyse bleibt unverändert für die Wahl möglicher EQ-Korrekturen.
Zusätzlich werden pro 50-ms-Block die Kanalenergien summiert und der Anteil der
5–10-kHz-Höhen, spektrale Flatness und der Energieanteil der stärksten drei
Nachbarbins gemessen. Die Kurzzeitanalyse benötigt mindestens drei Sekunden
aktives Signal und eine Abtastrate, die das gesamte Band unterstützt.

- **Kurzer breitbandiger Höhenimpuls:** mindestens +8 dB gegenüber dem
  songinternen Median, Bandanteil mindestens −20 dB, Flatness ≥0,10 und
  Spitzenanteil ≤0,20; 100–650 ms, mindestens zwei getrennte Ereignisse.
  Kann ein Zischlaut, Becken oder ein anderer Geräuschanteil sein.
- **Schmalbandige Höhenbetonung:** gleiche Energiegrenzen, Spitzenanteil ≥0,55
  und Flatness ≤0,12, mindestens 150 ms. Kann eine Note, ein Synthesizer oder
  eine Resonanz sein, nicht zwingend metallische Verzerrung.
- **Gleichförmiger Pegel:** RMS-P90−P10 der aktiven Sekunden und Peak/RMS;
  geringe Werte sind ein Hinweis auf wenig gemessene Dynamik, kein
  Nachweis von Überkompression.
- **Dunkler Klang:** in mindestens zehn aktiven Sekunden wird der gemeinsame
  Energieanteil von 2–4 und 5–10 kHz erfasst. Liegt er in ≥80 % der aktiven
  Sekunden unter −25 dB, erscheint ein Hinweis, keine automatische Anhebung.

Die Schwellen sind konservative, testbare Heuristiken, keine kalibrierten
Psychoakustik- oder KI-Artefakt-Klassifikatoren. Arrangement und Instrumente
können identische Werte erzeugen. Hinweise bleiben separat von den
Korrekturfenstern. Standardmäßig erscheinen je Form höchstens zehn über den Song
verteilte Beispiele (mindestens fünf Sekunden Abstand), geordnet nach Zeit.
Die Gesamtzahl ist keine Fehleranzahl. Im Diagnosefenster können alle kurzen
Messereignisse eingeblendet und für die nächste reguläre Vorschau bzw. den
Variantenvergleich ausgewählt werden.

## Version 3.0 – Automatik für Einsteiger

Beim Programmstart erscheint die einfache Ansicht **Automatik**. Die bisherigen
Einstellungen bleiben im **Expertenmodus** über den Kopfzeilenknopf erreichbar.

1. Song auswählen oder hineinziehen.
2. **Klang automatisch prüfen**: Die Software testet sanfte Korrekturen bis 20 %
   mit den bisherigen globalen und lokalen Qualitätsprüfungen. Kein manuelles
   Einstellen von EQ, Kompression oder Stereobreite nötig.
3. Original und vorgeschlagenen Master aus demselben Ausschnitt anhören. Nur bei
   tatsächlich überprüfter Lautheitsangleichung (höchstens 0,3 LU) und vollständig
   bestätigter Korrektur erscheint ein speicherbarer Vorschlag.
4. **Vorschlag speichern** oder **Original behalten**. Die Originaldatei wird
   nie überschrieben. Ohne ausreichend sichere Korrektur bleibt nur das Original.

Standard-Ausgabeformat ist WAV (24 Bit). MP3, FLAC oder WAV (16 Bit) sind wählbar.
Die vorhandene Ordnerüberwachung arbeitet nur im Expertenmodus, damit die
Einsteigeransicht nicht unerwartet Stapelbearbeitungen startet.

### Optionale lokale KI

Demucs und PyTorch können mit dem vorhandenen Installationsweg ausdrücklich
installiert werden. Installation und erster Modellabruf benötigen Internet;
Audiodaten werden für die Trennung lokal verarbeitet. Ist die KI verfügbar,
kann die zusätzliche Spurdiagnose aktiviert werden. Sie untersucht den geschätzten
Gesang und die Summe der drei Instrumentalspuren separat. Die zeitliche Länge
und die Spurensumme gegen das dekodierte Original werden geprüft; bei mehr als
−15 dB relativem Rekonstruktionsfehler werden die Hinweise verworfen. Auch eine
gute Spurensumme beweist keine saubere Trennung. Die KI liefert zusätzliche
Hörhinweise, nicht automatisch eine andere Klangbearbeitung. Kein Remix der
KI-Spuren, kein Upload, kein automatisches Speichern. Bei fehlender KI oder einem
Trennfehler funktioniert die normale Automatik weiter.

## Version 3.1 – Automatische Song-Warteschlange

Im Automatik-Modus können mehrere Audiodateien auf einmal ausgewählt oder
hineingezogen werden. Die Software prüft sie nacheinander mit denselben
konservativen Regeln wie bei einem einzelnen Song. Gleiche Dateipfade und
Hardlinks werden nur einmal verarbeitet. Ein kaputter Song blockiert nicht den
Rest der Warteschlange. Beim Abbruch bleiben abgeschlossene Prüfungen verfügbar;
die noch nicht geprüften Songs sind entsprechend gekennzeichnet.

Die Ergebnisliste zeigt pro Song, ob ein Hörvorschlag vorliegt, keine sichere
Korrektur gefunden wurde, ein Fehler auftrat oder eine Datei gespeichert wurde.
Die Hörprobe des gewählten Songs lässt sich direkt vergleichen. Einzelne
Vorschläge kannst du speichern oder ablehnen. **Alle noch offenen Vorschläge
speichern** erfordert eine Bestätigung und speichert nur geprüfte, nicht
abgelehnte und noch nicht gespeicherte Vorschläge. Eine technisch geprüfte
Korrektur ist weiterhin keine Garantie für subjektiv besseren Klang.

Die Render-Alternativen werden nach jedem Song entfernt. Bis zur Entscheidung
bleiben pro vorgeschlagenem Titel nur der vollständige geprüfte Master und zwei
Hörproben temporär erhalten; bei keinem Vorschlag nur die Original-Hörprobe.
Der Speicherbedarf wächst damit mit den tatsächlich zu prüfenden Ergebnissen,
nicht mit allen Kandidaten. Bei neuer Auswahl, neuer Prüfung oder Schließen
werden die temporären Ergebnisse entfernt. Gespeicherte Ausgaben bleiben
erhalten. Wurde eine Quelldatei seit der Prüfung verändert, wird ihr Master
nicht exportiert. Fehler beim Speichern bleiben pro Song sichtbar und können
erneut versucht werden. Die optionale KI wird nur auf Wunsch pro Song ausgeführt.


## Version 3.2 – Schnellere Automatik

Wenn die Vorprüfung ausreichend aktive Messfenster, keinen gezielten EQ-Kandidaten
und eine Spitzenreserve von mindestens 1,05 dBTP ergibt, erzeugt die Automatik
bei WAV/FLAC nur die Original-Hörprobe. Es wird kein Master und keine
Format-Referenz erzeugt; das ist keine Bestätigung fehlerfreien Klangs.
Bei MP3, möglichem Pegelschutz oder EQ-Korrekturen bleibt die vollständige
Kandidatenprüfung unverändert. Der Experten-Assistent behält die Format-Referenz.

Abgeschlossene Klangdiagnosen bleiben für bis zu 16 Dateien im Arbeitsspeicher
der laufenden Anwendung. Ein SHA-256-Abgleich erkennt auch byteidentische Kopien
mit gleicher Dateiendung; geänderte Dateien werden neu analysiert. Keine
Audiodaten, KI-Spuren oder Master werden im Diagnosecache gespeichert.
Nach einem Programmneustart ist der Cache leer. Bei mehreren Songs zeigt der
Fortschritt nach der ersten erfolgreichen Prüfung eine grobe Restzeit an.
Unterschiedliche Songlängen, Korrekturbedarf und optionale KI können die Dauer
stark verändern; die Schätzung ist keine Zeitgarantie.


## Version 3.3 – Verständliche Qualitätsdiagnose

Nach der automatischen Prüfung zeigt **Was wurde im Song erkannt?** einen
optionalen, allgemeinverständlichen Bericht je Song. Er nutzt die bereits
ermittelte Diagnose, auch wenn kein Master vorgeschlagen wird. Zeitangaben
beziehen sich auf den ganzen Song und nicht nur die A/B-Hörprobe.

- Pegelreserve und geringe Dynamik nach den bestehenden Messschwellen.
- Kurze breitbandige oder schmalbandige Höhenereignisse (z. B. Zischlaute,
  Becken oder Resonanzen), maximal drei zeitlich verteilte Beispiele je Typ.
- Flache Spitzen: mindestens drei benachbarte dekodierte Samples desselben Kanals
  nahe Vollaussteuerung (Betrag ≥0,999, benachbarte Differenz ≤0,00001),
  höchstens ein repräsentativer Hinweis je Sekundenblock. Wenn für die
  Diagnose resampelt wurde, wird diese Prüfung nicht durchgeführt.
- Kurze Fast-Stille: 30–250 ms mit RMS ≤−80 dBFS, davor und danach jeweils
  100 ms mit in jedem 10-ms-Fenster RMS ≥−45 dBFS. Absichtliche Schnitte
  können gleich aussehen; Ein- und Auslauf werden nicht markiert.

Die Ergebnisse sind Hinweise und keine Klangnote, kein Nachweis von
KI-Artefakten oder abgeschnittenen Wellenformen. Ein geringerer Pegel
repariert verzerrte Samples nicht. Die Automatik verwendet dafür keine
zusätzlichen Filter oder KI-Modelle; automatische Korrekturen und ihr
Qualitätsschutz sind unverändert. Die optionale Demucs-Spurdiagnose bleibt
separat verfügbar.


## Version 3.4 – Automatischer Klangcharakter

Die Einsteigerautomatik berücksichtigt die gemessene Struktur des Songs,
ohne nach Genre zu raten. Unter **Was wurde im Song erkannt?** steht die
Auswahl und die maximale EQ-Prüfstärke.

- **Dynamisch:** mindestens zehn aktive Sekundenfenster, LRA ≥ 8 LU und
  Peak/RMS ≥ 12 dB bei messbarer Lautheit. Die Prüfgrenze wird auf höchstens
  10 % reduziert. Diese Schwellen sind heuristisch und nicht genrespezifisch.
- **Rhythmisch:** wiederkehrender, konsistenter Energiepuls. Die bisherigen
  vorsichtigen Kandidaten bis 20 % bleiben verfügbar.
- **Neutral:** keine eindeutige rhythmische oder dynamische Zuordnung.
  Die bisherigen vorsichtigen Kandidaten bis 20 % bleiben verfügbar.

Die Pulsanalyse nutzt vorhandene 10-ms-Energiewerte (alle Kanäle gemeinsam)
und die Autokorrelation positiver Pegelanstiege. Bis zu fünf unabhängige
12-Sekunden-Abschnitte werden geprüft. Mindestens zwei und mindestens zwei
Drittel aller untersuchten Abschnitte müssen innerhalb von etwa 3 % bzw.
2 Impulsen pro Minute übereinstimmen. Der Suchbereich liegt bei ungefähr
70–180 Impulsen/min. Bei unklarer Rhythmik wird kein Puls genannt.
Ein Energiepuls kann eine Unterteilung oder ein Vielfaches des tatsächlichen
musikalischen Tempos sein. Es handelt sich nicht um eine BPM- oder
Genre-Klassifikation durch ein trainiertes Modell.

Große Dynamik hat Vorrang vor erkanntem Puls. Kein Profil aktiviert neue
Filter, ändert die Wiedergabegeschwindigkeit oder erhöht die Prüfintensität.
Pegelschutz und bestehende Qualitätsprüfung jedes Kandidaten bleiben erhalten.
Der Experten-Assistent behält seine manuell eingestellte Prüfgrenze.
Eine geringere Prüfgrenze kann dazu führen, dass ein sonst möglicher
stärkerer Korrekturkandidat bewusst nicht erzeugt wird.


## Version 3.5 – Zeitbezogene KI-Hörhinweise

Die optionale lokale Demucs-Diagnose vergleicht kurze helle Impulse und
schmalbandige helle Töne, die bereits im Original gemessen wurden, mit
denselben Mustern in der Gesangsspur und der Begleitung. Ein Treffer
benötigt mindestens die halbe Dauer des Originalereignisses als zeitliche
Überschneidung. Der Bericht gruppiert die Treffer und nennt bis zu drei
Hörbeispiele pro Gruppe. Bei zu wenig messbarem Signal erfolgt keine
Zuordnung. Die Treffer belegen weder eine Ursache noch einen KI-Fehler;
auch Trennartefakte und Übersprechen können eine Rolle spielen. Keine
Übereinstimmung bedeutet nicht, dass eine Spur fehlerfrei klingt. Die
Mastering-Empfehlung wird unabhängig davon berechnet und keine getrennte
Spur in den Automatik-Master gemischt.


## Version 3.6 – Vorsichtiger Stimmenschutz

Die Einsteigerautomatik schützt ohne Modellabruf den gesamten Mix: In jedem
bereits markierten EQ-Zeitfenster werden relative Verluste in Mitten
(250–2000 Hz) und Präsenz (2000–6000 Hz) ab 1 dB sowie Höhen
(6000–12000 Hz) ab 1,5 dB zusätzlich ausgeschlossen, sofern das
betreffende Band in der 0-%-Referenz mindestens -30 dB relative Energie
hat. Das ist kein Gesangsdetektor; Instrumente werden ebenfalls geschützt.

Bei eingeschalteter Demucs-Diagnose werden Zielband-Fenster zusätzlich
markiert, wenn die geschätzte Gesangsspur mindestens doppelt so viel
Bandenergie wie die Begleitung aufweist, ihre mittlere Bandenergie
mindestens -60 dBFS beträgt und der lokale Rekonstruktionsfehler höchstens
-15 dB relativ zur Originalenergie ist. Ab einer gemessenen relativen
Zielbandabsenkung von 0,6 dB wird ein solcher Kandidat ausgeschlossen.
Nur bereits vollständig geprüfte Alternativen oder konstanter Pegelschutz
kommen noch infrage, andernfalls bleibt das Original. Keine KI-Spur wird
in den Export gemischt, keine neue Bearbeitung erzeugt. Alle Schwellen
sind vorsichtige Heuristiken und nicht als Hör- oder Qualitätsgrenzen
validiert. Eine unauffällige Messung beweist keinen natürlichen Gesang.
Bei fehlender lokaler KI bleibt der normale Stimmbereich-Schutz aktiv.
Der Experten-Assistent behält seine bisherigen Regeln.


## Version 3.7 – Persönliches Hörprofil

In der Automatik können nach dem Start beider gleich lauter Hörproben
**Original**, **Vorschlag** oder **Gleich gut** bewertet werden. Es werden
nur vollständig technisch bestätigte EQ-Profile bewertet, deren jeweilige
Band-Stärke-Kombination im Hörfenster vorkommt; Pegelschutz allein zählt
nicht. Bewerten und Speichern bleiben getrennt, auch beim Stapel-Export.

Die SQLite-Datenbank speichert lokal SHA-256-Dateihash, Zielformat,
Band-Stärke-Profil und Urteil. Je Datei und Format gilt das letzte Urteil;
die aktuell geprüfte Datei zählt nicht als Lernbeleg. Bei mindestens drei
anderen Dateien je exaktem Profil und mindestens zwei Dritteln gleicher
Urteile kann die Automatik ein bereits bestätigtes Profil bevorzugen oder
verwerfen. Gleiche Urteile zählen zum Nenner. Ältere Blindbewertungen
können ein exakt passendes Profil stützen, sofern keine Automatik-Urteile
für dieses Profil vorliegen; sie werden nicht als Ablehnung für andere
Profile ausgelegt.

Eine Alternative darf keine neuen Fenster oder höhere Einzelstärken als
der ursprüngliche technisch geprüfte Vorschlag enthalten. Stimmenschutz,
Dynamikschutz und Pegelangleichung gelten weiterhin. Bei Ablehnung ohne
schonende Alternative bleibt Pegelschutz oder Original. Es werden keine
weiteren Exporte erzeugt. Das Hörprofil kann vor der Prüfung deaktiviert
und unter Hörprofil vollständig gelöscht werden. Es ist eine lokale
statistische Präferenzregel, kein trainiertes KI-Modell und keine
Klanggarantie.


## Version 3.8 – Charakterabhängiges Hörprofil

Die persönliche Automatik unterscheidet nun drei messbare Klangcharaktere:

- Große Dynamik (wie bei der Charakteranalyse seit 3.4).
- Regelmäßiger rhythmischer Puls.
- Kein eindeutiges Muster bei mindestens 24 Sekunden Dauer.

Mindestens zehn aktive Messfenster, endliche Lautheit und Dynamikwerte
sind für eine Lernzuordnung erforderlich. Das sind keine Musikgenres;
Disco Polo und Techno können zur gleichen Gruppe gehören. Es wird keine
zusätzliche Audioanalyse benötigt. Persönliche Urteile zählen nur bei
gleichem Charakter, Zielformat und exaktem EQ-Profil. Wie bisher sind drei
andere Dateihashes und mindestens zwei Drittel übereinstimmende Urteile
notwendig. Keine automatische Übertragung zwischen Gruppen.

Die bestehende SQLite-Tabelle wird um eine Charakterspalte erweitert.
Bewertungen aus 3.7 bleiben als nicht zugeordnet erhalten; ältere
Experten-Blindbewertungen bleiben ebenfalls sichtbar, beeinflussen aber
die charakterabhängige Automatik nicht. Ein neues Urteil derselben Datei
und desselben Formats ersetzt das alte Urteil. Alle bisherigen
Schutzregeln, Intensitätsgrenzen, Abwahl und Löschfunktionen gelten weiter.


## Version 3.9 – Einzelne Klangstellen anhören

Bei einem bestätigten EQ-Vorschlag zeigt die Automatik optional jede korrigierte
Zeitspanne an. Überlappende Korrekturen bilden eine gemeinsame Gruppe.
„Klangstelle anhören und bewerten“ erstellt auf Anfrage zwei kurze Ausschnitte
aus der bereits geprüften Formatreferenz und dem vorgeschlagenen Master,
prüft ihre Lautheitsdifferenz (höchstens 0,3 LU) und mischt die Reihenfolge.
Nach Anhören beider Varianten kann eine Präferenz oder „Keine Präferenz“
abgegeben werden. Der aktuelle Master wird dadurch nicht geändert.

Für das lokale Hörprofil gelten dieselben Grenzen wie in 3.8. Mehrere
Abschnittsurteile und die normale A/B-Wertung derselben Datei zählen je
exaktem Profil zusammen höchstens einmal. Widersprüche sind uneindeutig.
Die Automatik überträgt Abschnittsurteile nur auf technisch bestätigte Pläne
mit demselben exakten EQ-Profil in jeder unabhängigen Korrekturgruppe.
Ohne messbaren Klangcharakter bleibt die Bewertung auf die Sitzung beschränkt.
Für die Hörprüfung wird nur die zusätzliche Formatreferenz temporär behalten.


## Version 4.0 – Abschlusskontrolle vor dem Speichern

Bei der Automatik ist der vollständige Klangbericht jetzt Voraussetzung für
den Export. Die Software kontrolliert, dass Original und Master über die
gesamte Zeitachse (bis 60 ms Toleranz für Codec-/Container-Rundung) verglichen
wurden, die Pegel plausibel sind und keine Erhaltungswarnungen vorliegen.
Ein absichtlich konstanter Pegelabschlag zum Spitzenpegelschutz ist erlaubt;
eine unerwartete Lautheitsänderung über 0,5 LU außerhalb dieses Spielraums
führt zur Sperre. Messwerte sind keine Garantie für subjektiven Klang.

Original und Master erhalten bei der Abschlusskontrolle eine lokale
SHA-256-Prüfsumme. Beim Speichern werden die Originaldatei, die kopierten
Masterbytes und die temporäre Zieldatei verifiziert, bevor die Zieldatei
atomar und ohne Überschreiben veröffentlicht wird. Fehlende Messung,
veränderte Datei oder fehlerhafte Kopie sperren den Vorschlag; andere
Stapelpositionen bleiben unabhängig. Kein automatischer Export. Es wird
kein weiterer Filter und keine weitere Audioanalyse gestartet.
Der manuelle Experten- und CLI-Vergleich bleibt davon unberührt.


## Version 4.1 – Automatik systematisch prüfen

Der lokale Benchmark führt die echte Automatik mit deaktiviertem Lernen und
ohne KI-Spurtrennung aus. Es werden weder Originale verändert noch Master
dauerhaft exportiert. Bei einem Vorschlag wird der komplette geprüfte Master
in einem temporären Ordner gespeichert und bytegenau verifiziert.

Im Repository ausführen:

```bash
python3 -m klangschmiede.benchmark --synthetic > messwerte.json
python3 -m klangschmiede.benchmark "song1.wav" "song2.mp3" > eigene-messwerte.json
python3 -m klangschmiede.benchmark --format mp3 "song1.wav" > mp3-messwerte.json
```

Der JSON-Bericht enthält Dateinamen, messbaren Klangcharakter, Pegel,
Vorschlag, Intensität, Abschlusskontrolle und etwaige Testfehler. Keine
Musikdateien oder Prüfsummen werden im Bericht gespeichert. Der Exitcode
ist 1, wenn eine Prüfung fehlschlägt. Ein bewusst unverändertes Original
oder aus Sicherheitsgründen gesperrter Vorschlag ist bei eigenen Songs
nicht automatisch ein Fehler.

Die sieben künstlichen Signale decken kontrollierte rhythmische, dynamische
und gleichförmige Eigenschaften, lokale Höhenabweichungen, Spitzenpegel und
Stille ab. Sie sind keine Musikgenres und kein subjektiver Hörtest. Für
Disco Polo, Techno und andere Stile sind zusätzliche echte Aufnahmen und
bewusste Hörurteile nötig. Die Filter und Erkennungsschwellen bleiben gleich.


## Version 4.2 – Gesang im Blindhörvergleich

Im optionalen Vergleich einzelner Klangstellen erscheint zusätzlich zur
allgemeinen Klangpräferenz die Frage „Welche Variante klingt natürlicher?“
für den Gesang. Die Auswahl ist erst verfügbar, nachdem beide anonymen
Varianten angehört wurden. Kein hörbarer Gesang oder keine sichere
Beurteilung ist als eigene Option möglich. Die Zuordnung zur unbearbeiteten
Formatreferenz und zum Vorschlag wird erst nach der Abstimmung aufgedeckt.

Gesangsurteile werden getrennt von der allgemeinen Präferenz lokal
gespeichert. Wiederholte bzw. widersprüchliche Abschnittsurteile zählen
pro Datei und exaktem Profil höchstens einmal. Nicht beurteilbare Stellen
liefern keine Evidenz. Erst mindestens drei andere Dateien im gleichen
Klangcharakter und Zielformat mit mindestens zwei Dritteln für die
natürlicher empfundene Formatreferenz können einen bereits technisch
geprüften Korrekturplan ablehnen. Das gilt nur für Pläne mit identischem
EQ-Profil in jeder unabhängigen Korrekturgruppe. Eine positive
Gesangsbewertung allein führt dagegen zu keiner stärkeren Korrektur.

Der aktuelle Vorschlag und die Speicherentscheidung bleiben unverändert.
Es gibt keine automatische Erkennung subjektiver Stimmqualität und keine
neuen Klangfilter. Die neue Tabelle wird bei Bedarf erzeugt; ältere
Hörurteile bleiben unverändert, und „Hörprofil löschen“ entfernt auch
die Gesangsurteile.


## Version 4.3 – Prüfbericht mit Entscheidungsdetails

Der lokale Benchmark enthält zusätzlich je gerendertem Kandidaten den
Status, seine Art (Formatreferenz, Pegelschutz oder EQ), die Gründe,
Zeitfenster-Messungen und Warnungen sowie den vollständigen Klangbericht,
sofern vorhanden. Nicht gemessene Berichte bleiben null; ein vorhandener
Messfehler wird ausgewiesen. Auch bei verworfenen Kandidaten bleiben die
bereits vorhandenen Messungen nachvollziehbar. Der Bericht ergänzt die
Messwerte der Abschlusskontrolle und die Zahl möglicher Abschnittshörtests.
Das benötigt keine weiteren Render- oder Messdurchläufe. Keine subjektive
Klangbewertung und keine Änderung der Automatik.


## Version 4.4 – Musikalischer Kontext im Blindhörvergleich

In der Automatik ist bei Einzelstellen die Option „Mit musikalischem
Kontext“ standardmäßig aktiviert. Bis zu fünf Sekunden vor und nach der
Korrekturstelle werden ergänzt, aber niemals eine benachbarte Korrekturgruppe
oder ein Songende überschritten. Der Dialog nennt die Länge und Position
der eigentlichen Korrektur. Die vorhandenen vollständigen Master werden
nur ausgeschnitten; kein erneuter Mastering-Durchlauf.

Beide Hörproben und die enthaltene Korrekturstelle werden auf höchstens
0,3 LU Lautheitsdifferenz geprüft. Falls das mit Kontext nicht gelingt,
Option ausschalten und den kurzen Vergleich nutzen. Nur tatsächlich
angehörte Teile der Korrekturstelle zählen zur Freigabe der Bewertung
(mindestens die Hälfte, maximal zwei Sekunden); Sprünge und wiederholtes
Abspielen desselben Fragments liefern keine zusätzlichen Hörsekunden.
Die Experten-Abschnittsauswahl bleibt kurz. Bewertung und Hörprofil
beziehen sich weiterhin ausschließlich auf dieselbe Korrekturgruppe.


## Version 4.5 – Verständliche Automatik

KI und persönliches Hörprofil liegen unter optionalen Einstellungen. Das
Ergebnis zeigt einen klaren Status und nächsten Schritt. Die vollständige
technische Abschlusskontrolle bleibt aufklappbar und wird bei Sperre
automatisch geöffnet. Bei speicherbaren Vorschlägen steht der tatsächliche
Zielordner inklusive Vergleichsunterordner direkt vor der Speicheraktion;
er kann dort geändert werden. Stapelspeichern erfordert weiterhin eine
Bestätigung und weist darauf hin, dass auch noch nicht gehörte Vorschläge
gespeichert werden können.

Allgemeine persönliche Hörurteile sind erst nach tatsächlicher Wiedergabe
beider Varianten möglich (je mindestens die Hälfte des Ausschnitts, maximal
zwei Sekunden). Springen, mehrfaches Wiederholen desselben Fragments und
Wiedergabefehler geben keine zusätzlichen Hörsekunden. Dies bestätigt
Wiedergabe, nicht die Aufmerksamkeit der Person. Abschnittsblindtests
bleiben für gezielte Beurteilungen verfügbar. Keine neuen Filter.


## Version 4.6 – Automatik-Oberflächentest ohne Paketbau

Aus dem Repository-Stammverzeichnis (vorhandene Linux-Mint-Abhängigkeiten):

```bash
PYTHONPATH=. /usr/bin/python3 tests/gui_easy_smoke.py --fixtures-only
PYTHONPATH=. xvfb-run -a /usr/bin/python3 tests/gui_easy_smoke.py
PYTHONPATH=. /usr/bin/python3 tests/gui_easy_smoke.py --audio
```

Der erste Aufruf prüft die echten Kontrollsignale und den Export ohne GTK.
Der zweite prüft die tatsächliche GTK-Oberfläche, einschließlich Songauswahl,
Stapelstatus, Kontextdialog, gesperrter Bewertung vor Wiedergabe und Speicherziel.
Der dritte prüft zusätzlich echte Wiedergabe und Hörurteil und benötigt eine
funktionierende Audioausgabe. Kein Paketbau, keine eigene Musik und keine
Anmeldung erforderlich. Konfiguration, Hörprofil, Testsignale und Exporte
liegen in einem temporären Verzeichnis; eine vorhandene App-Instanz wird
nicht zur Testinstanz. Fehlende GTK-Abhängigkeiten oder fehlendes Display
führen zu Exitcode 2, eine fehlgeschlagene Prüfung zu einem Fehlercode.


## Version 4.7 – Blindhörvergleich bei Wiedergabefehlern

Bei einem Wiedergabefehler im Blindhörvergleich wird der Hörnachweis der
betroffenen Variante verworfen; die Bewertung bleibt gesperrt, bis alle
Varianten wieder ausreichend gehört wurden. Nach bereits abgegebenem
Urteil wird dieses nicht nachträglich verändert. Der optionale GUI-Test
mit `--audio` prüft zusätzlich beide Varianten im Kontextdialog und eine
simulierte Gesangsauswahl in der temporären Testdatenbank. Die synthetischen
Kontrollsignale enthalten keinen Gesang; dies ist ein Bedienfunktionstest,
keine Aussage über Stimmqualität.

## Liedtext erkennen (ab 4.8.0)

Im Kopfbereich **Liedtext …** wählen (Automatik und Expertenmodus).
Die Funktion arbeitet unabhängig vom Mastering und verändert die Musikdatei nicht.
Ein Song kann auch direkt über den Dateiauswahldialog geöffnet werden.

- Sprache automatisch erkennen oder z. B. Polnisch, Deutsch, Englisch auswählen.
- Modell wählen: small (schneller), medium (Standard) oder large-v3 (höherer
  Ressourcenbedarf, möglicherweise bessere Erkennung). Die Berechnung läuft
  auf der CPU mit INT8.
- Optional den Gesang mit dem vorhandenen Demucs-Profi-Modus isolieren.
- Ergebnis lesen, bearbeiten, kopieren, Zeitmarken in den unveränderten
  Text einfügen oder als TXT speichern. SRT enthält den unveränderten
  KI-Rohtext mit Zeitmarken; manuelle Korrekturen werden nur im TXT gespeichert.
- Markierungen für unsichere Stellen basieren auf Modellwerten und sind
  keine Garantie. Gesang, Refrains und Instrumentalpassagen können falsch
  erkannt werden. Strophen/Refrains und Sänger werden nicht automatisch zugeordnet.

Die erste Erkennung installiert bei erlaubten Downloads Faster-Whisper
in einer eigenen Python-Umgebung unter `~/.local/share/mint-klangschmiede/lyrics-venv`
und lädt das gewählte Modell nach `lyrics-modelle` (je nach Modell mehrere GB).
Danach kann die Erkennung mit geladenem Modell ohne Internet erfolgen:
Download-Erlaubnis abschalten. Demucs ist dann vorsorglich deaktiviert,
weil es selbst Modelle nachladen kann. Kein Upload des Songs, keine API-Schlüssel
oder laufenden Cloud-Kosten. Löschen der beiden genannten Ordner entfernt
Whisper und dessen Modellcache. Bei abgebrochener Installation erneut starten.

Kommandozeile, ohne Mastering:

```sh
mint-klangschmiede --cli --liedtext song.mp3 --sprache pl --modell medium
mint-klangschmiede --cli --liedtext song.mp3 --offline --zeitmarken --ausgabe liedtext.txt
mint-klangschmiede --cli --liedtext song.mp3 --srt --ausgabe liedtext.srt
```

Der Export überschreibt keine bestehende Datei.
