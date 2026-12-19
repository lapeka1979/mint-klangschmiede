# Klangschmiede

Mastering für Suno-Songs unter Linux Mint, wie Mixea bei DistroKid, nur lokal und kostenlos.

![Klangschmiede](https://raw.githubusercontent.com/lapeka1979/mint-klangschmiede/screenshots/fenster.png)

*(Screenshot wird bei jedem Build automatisch erneuert.)*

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
mint-klangschmiede --cli *.mp3 --preset streaming --formate wav,mp3
mint-klangschmiede --cli song.m4a --referenz vorbild.mp3
mint-klangschmiede --cli *.mp3 --nur-analyse
mint-klangschmiede --cli --ueberwachen ~/Downloads --auto
mint-klangschmiede --cli --profi-installieren
mint-klangschmiede --cli song.mp3 --profi --instrumental --spuren
```

## Hinweis

Was die MP3/M4A-Kompression schon entfernt hat, kann kein Mastering zurückholen. Das beste Ergebnis gibt es mit dem WAV-Download aus Suno als Ausgangsmaterial.

## Neue Version veröffentlichen

Versionsnummer in `klangschmiede/__init__.py` erhöhen, dann einen Tag `vX.Y.Z` pushen. GitHub Actions testet, baut die `.deb` und hängt sie an das Release.
