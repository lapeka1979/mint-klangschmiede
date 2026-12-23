# Änderungsprotokoll

## 4.8.0 – Lokale Liedtexterkennung

- Eigenständiger Dialog in Automatik und Expertenmodus: Whisper, Sprachauswahl, optionale Demucs-Gesangstrennung, editierbarer Text, Zeitmarken und TXT-/SRT-Export.
- Optionale lokale KI-Installation in eigener Umgebung; Offline-Modus mit vorhandenen Modellen. Keine Änderung der Mastering-Filter oder Originaldateien.
- CLI-Modus `--liedtext` für die Texterkennung ohne Mastering.

## 4.7.0 – Blindhörvergleich bei Wiedergabefehlern

- Fehlerhafte Blindhörvarianten verlieren ihre Hörfreigabe; andere Varianten behalten ihre Hörzeit. Ein Fehler kann keine neue Hörzeit freigeben.
- Optionaler GUI-Audiotest prüft auch den Kontextdialog, beide Varianten und ein simuliertes separates Gesangsurteil. Keine Klangfilter geändert.

## 4.6.0 – Automatik-Oberflächentest ohne Paketbau

- Separater GUI-Praxistest für die Automatik: echte Kontrollsignale, defekte Quelldatei, Vorschlag/Original/Fehler/Sperre, Kontextdialog und Speicherziel. Optional echte Wiedergabe und Hörurteil.
- Isolierte temporäre Konfiguration, Hörprofil und Export; eigenständiger Test ohne GTK verfügbar. Keine Änderung der Klangverarbeitung.

## 4.5.0 – Automatik verständlicher bedienen

- Ergebnisüberschrift und nächster Schritt je Status; technische Abschlusskontrolle aufklappbar, bei Sperre geöffnet. Optionale KI- und Hörprofil-Einstellungen zusammengefasst.
- Tatsächlicher Ausgabeordner vor dem Speichern sichtbar und in der Automatik änderbar; Stapelbestätigung weist auch auf ungeprüfte Hörpräferenzen hin.
- Allgemeine Hörbewertung erst nach gemessener, voneinander unabhängiger Wiedergabe beider Varianten statt bloßem Klick. Wiederholte Fragmente, Sprünge und Wiedergabefehler zählen nicht.
- Filter, Diagnose und Exportprüfung unverändert.

## 4.4.0 – Hörvergleich mit musikalischem Kontext

- In der Automatik optional bis zu fünf Sekunden unkorrektierter Kontext vor und nach einer Klangstelle (standardmäßig aktiv). Grenzen sind benachbarte Korrekturgruppen und Songenden.
- Lautheitsabgleich sowohl der gesamten Hörprobe als auch der eigentlichen Korrekturstelle wird geprüft. Bei Abweichung kurze Hörprobe wählen.
- Abstimmung erst nach tatsächlichem Anhören der Korrekturstelle beider Varianten; Kontext, Sprünge und wiederholte identische Fragmente zählen nicht. Kein neuer Master, keine Filteränderung.

## 4.3.0 – Nachvollziehbare Automatik-Prüfberichte

- Benchmark dokumentiert auch verworfene Kandidaten, gemessene Zeitfenster und Warnungen, vollständige Klangberichte (sofern verfügbar), Abschlusskontroll-Messwerte und Anzahl möglicher Abschnittshörtests.
- Keine zusätzliche Audiobearbeitung, Messung, Hörprofiländerung oder automatische Klangnote.

## 4.2.0 – Gesang bewusst im Blindvergleich bewerten

- Optionales unabhängiges Urteil zur Natürlichkeit des Gesangs an jeder korrigierten Klangstelle; erst nach Anhören beider anonymen Varianten aktiv.
- Nicht hörbar/nicht beurteilbar ist ausdrücklich möglich und liefert keine Gesangsevidenz. Ein wiederholtes Urteil ersetzt das vorherige derselben Stelle.
- Gesangspräferenzen lokal separat speichern. Erst mindestens drei andere Dateien desselben Formats, Klangcharakters und exakten Abschnittprofils mit zwei Dritteln für die Format-Referenz können eine Korrektur für zukünftige Songs ablehnen. Positive Gesangsurteile allein erhöhen keine Korrektur.
- Aktueller Master bleibt unverändert; Expertendialog, KI-Spurtrennung und Klangfilter unverändert.

## 4.1.0 – Reproduzierbarer Automatik-Benchmark

- Lokales Prüfwerkzeug für unterschiedliche messbare Klangcharaktere und eigene Audiodateien.
- Sieben deterministische Testsignale: Rhythmus, Dynamik, dunkle/helle Dauerklänge, gezielte Höhenbetonung, Spitzenpegel und Stille.
- Durchläuft die echte Automatik einschließlich Abschlusskontrolle, verifiziert temporäre Exporte und Originalintegrität. JSON-Protokoll; keine dauerhaften Audioexporte, keine Hörprofiländerungen.
- Keine Änderung der Mastering-Filter oder Erkennungsschwellen.

## 4.0.0 – Abschlusskontrolle der Automatik

- Gesamtsong-Bericht wird vor dem Speichern erneut ausgewertet: vollständiger Zeitbereich, Pegel, Dynamik, Frequenzanteile und Stereo. Fehlende Messungen und Auffälligkeiten sperren den Vorschlag.
- Original und Master werden per SHA-256 der Prüfung zugeordnet; auch die temporäre Zieldatei wird vor dem atomaren Veröffentlichen verifiziert.
- Keine erneute Klangbearbeitung oder Dekodierung unveränderter Dateien. Einzel- und Stapelspeichern laufen im Hintergrund und sind abbrechbar.
- Experten- und CLI-Vergleich bleiben bewusst unverändert.

## 3.9.0 – Einzelne Klangstellen in der Automatik

- Jede bestätigte Korrekturgruppe kann separat, anonym und lautheitsangepasst angehört werden, auch außerhalb der normalen Hörprobe.
- Die Automatik verwendet die vorhandenen, geprüften Exporte; keine zusätzlichen Mastering-Effekte. Der aktuelle Vorschlag bleibt unverändert.
- Lokale Abschnittsurteile zählen je Datei und Profil nur einmal; widersprüchliche Urteile sind uneindeutig. Lernen weiterhin erst ab drei anderen Dateien im gleichen Klangcharakter und Format.
- Abschnittsurteile werden nur auf bereits geprüfte Pläne übertragen, deren unabhängige Gruppen dasselbe exakte EQ-Profil besitzen. Expertenurteile bleiben getrennt.

## 3.8.0 – Charakterabhängiges Hörprofil

- Automatik-Hörurteile getrennt nach großer Dynamik, regelmäßigem rhythmischen Puls und ausreichend gemessenem neutralen Klang speichern und auswerten.
- Drei andere Dateien und zwei Drittel Übereinstimmung innerhalb desselben Klangcharakters, EQ-Profils und Zielformats erforderlich. Keine genrespezifischen Behauptungen.
- Bestehende Datenbank automatisch erweitern; 3.7-Hörurteile und Expertenbewertungen bleiben erhalten, werden aber mangels Klangcharakter nicht auf neue Gruppen übertragen.
- Bei unzureichender Messung keine Lernbewertung; bisherige technische Schutzgrenzen und sichere Ausweichvarianten unverändert.

## 3.7.0 – Persönliches Hörprofil für die Automatik

- Nach einem gleich lauten A/B-Vergleich bewusst Original, Vorschlag oder Gleich gut bewerten; getrennt vom Speichern, keine automatischen Stimmen.
- Lokal je Dateiinhalt und Zielformat nur das letzte Urteil speichern, keine Audioinhalte oder Dateinamen.
- Ab drei anderen Dateien und zwei Dritteln Übereinstimmung bestätigte gleich starke oder schwächere Teilpläne bevorzugen; häufig abgelehnte Profile vermeiden. Frühere Blindtests können nur exakt passende Profile positiv stützen.
- Schutzregeln bleiben aktiv; kein zusätzlicher Export und kein ungeprüfter Effekt. Hörprofil ausschaltbar und löschbar.

## 3.6.0 – Vorsichtiger Stimmenschutz

- In der Einsteigerautomatik jedes markierte EQ-Zeitfenster zusätzlich auf Verluste in stimmentypischen Mitten, Präsenz und Höhen prüfen.
- Optionale lokale Demucs-Diagnose schützt Fenster, in denen die geschätzte Gesangsspur im Zielband energetisch überwiegt; stärkere EQ-Absenkungen werden verworfen.
- Ausschließlich bereits geprüfte Alternativen, Pegelschutz oder Original zulassen. Keine zusätzlichen Effekte oder KI-Spuren im Master. Heuristiken, keine Garantie für Gesangsqualität.

## 3.5.0 – KI-Hörhinweise mit Zeitposition

- Kurze breit- und schmalbandige Höhenereignisse im Original mit derselben Messform in getrennten Demucs-Spuren vergleichen.
- Verständliche Gruppen für Gesang, Begleitung, beide oder keine eindeutig passende Spur; bis zu drei konkrete Hörstellen je Gruppe.
- Bei nicht ausreichend messbaren Spuren keine Zuordnung; fehlende Übereinstimmung ist kein Nachweis eines sauberen Signals. Automatik, Master und Qualitätsgrenzen bleiben unabhängig von der KI.

## 3.4.0 – Automatischer Klangcharakter

- Rhythmische Regelmäßigkeit aus vorhandenen kurzen Energie-Messfenstern ableiten; nur bei übereinstimmenden Abschnitten einen ungefähren Puls anzeigen.
- Bei großer gemessener Dynamik EQ-Prüfgrenze in der Einsteigerautomatik auf höchstens 10 % reduzieren; neutrale und rhythmische Songs behalten die bisherige 20-%-Grenze.
- Erkannte Charaktereigenschaften und angewandte Prüfgrenze verständlich im Hörbericht erklären. Keine Genre-Zuschreibung, keine neuen Klangfilter, keine Änderung der bisherigen Qualitätsprüfschwellen.

## 3.3.0 – Verständliche Qualitätsdiagnose

- Aufklappbarer Hörbericht in der Automatik für jeden geprüften Song, auch ohne Master-Vorschlag; vorhandene Diagnose wiederverwenden.
- Messhinweise auf flache Spitzen nahe Vollaussteuerung in dekodierten Samples und kurze Fast-Stille zwischen aktiven Abschnitten; keine automatische Reparatur.
- Zusätzlich verständliche Pegel-, Dynamik- und Höhenhinweise mit bis zu drei zeitlich verteilten Hörbeispielen je Ereignistyp.
- Keine automatische Zuschreibung zu KI, Gesang oder Überkompression; keine zusätzlichen Effekte und keine Änderung der Kandidatenprüfung.

## 3.2.0 – Schnellere Automatik

- Bei messbar ausreichend aktivem Song ohne EQ-Kandidat und mit ausreichender Spitzenreserve nur Original-Hörprobe erzeugen; keine vollständige Format-Referenz. MP3 und mögliche Korrekturkandidaten bleiben in der vollständigen Prüfung.
- Abgeschlossene Klangdiagnosen anhand SHA-256 im Arbeitsspeicher wiederverwenden (maximal 16, keine Audiodaten; keine Speicherung über Programmneustart). Änderungen und Abbruch verhindern die Übernahme.
- Grobe Restzeit bei mehreren Songs nach der ersten erfolgreichen Prüfung, anhand tatsächlich gemessener Bearbeitungsdauer.

## 3.1.0 – Automatische Song-Warteschlange

- Mehrere Dateien in der Automatik auswählen, doppelte Dateien überspringen, nacheinander einzeln prüfen.
- Ergebnisliste mit Hörvorschlag, Original, Fehler, gespeichert und nicht geprüft; Abbruch behält abgeschlossene Prüfungen.
- Nur den bestätigten Voll-Export und benötigte Hörproben temporär behalten; Alternativen sofort aufräumen.
- Vorschläge einzeln oder nach ausdrücklicher Sammelbestätigung speichern; Originale und bestehende Ausgaben bleiben unverändert.

## 3.0.0 – Automatik für Einsteiger

- Einfache Standardansicht: einen Song wählen, sanft prüfen, Original und Vorschlag hören, ausdrücklich speichern oder Original behalten. Alle bisherigen Bedienelemente im Expertenmodus.
- Automatik nutzt den geprüften adaptiven Assistenten bis 20 %, überprüft tatsächliche Ausschnittslautheit (0,3 LU), bietet nur vollständig bestätigte Vorschläge an.
- Optionale lokale Demucs-Diagnose von Gesang und Begleitung, mit Kontrolle der Spurensumme; keine KI-Spur wird in den Master gemischt. Bei Fehler bleibt die normale Prüfung verfügbar.

## 2.9.0 – Differenzierte Klangdiagnose

- Zusätzliche 50-ms-Analyse für wiederkehrende kurze breitbandige Höhenimpulse und schmalbandige Höhenbetonungen; keine Zuordnung zu Stimmen oder KI-Artefakten.
- Gemessene Pegelgleichförmigkeit und dauerhaft geringer Präsenz-/Höhenanteil als reine Hörhinweise; keine automatische Anhebung oder Kompression.
- Alle markierten Hörstellen im Diagnosefenster auswählbar; bestehende adaptive Korrekturregeln unverändert.

## 2.8.0 – Persönlicher Abschnitts-Hörvergleich

- Bestätigte Korrekturfenster einzeln, bei Überschneidung gemeinsam, gegen gleich laute 0-%-Formatreferenz blind hören.
- Vorhandene Voll-Exporte für die Ausschnitte wiederverwenden; keine neue Song-Kodierung.
- Abschnittsentscheidungen getrennt lokal speichern; nach drei verschiedenen Dateien vorsichtige Hinweise je Band-Stärke-Profil.
- Nur explizit akzeptierte Abschnitte auf Wunsch neu rendern und erneut vollständig prüfen.

## 2.7.0 – Individuelle Zeitfensterkorrektur

- Alle markierten Fenster gegen die 0-%-Formatreferenz prüfen, mit lokalen Klangschutzregeln; ein Decoderlauf je Export.
- Kleinste bestätigte Stärke pro Fenster wählen, ineffektive oder auffällige Fenster aus dem gezielten Plan ausschließen.
- Höchstens einen zusätzlichen variablen Endkandidaten rendern und erneut prüfen; vorhandene Exporte wiederverwenden.
- Detailbericht je Fenster; Blindtest prüft hörbare Band-Stärke-Kombinationen und trennt frühere Bewertungen.

## 2.6.0 – Unabhängige Bandkorrekturen

- Tiefmitten und Höhen separat mit mehreren Intensitäten prüfen; unwirksame Einzelkorrekturen nicht kombinieren.
- Höchstens eine Kombination aus jeweils kleinster bestätigter Bandstärke, erneut vollständig prüfen.
- Vorhandene vollständige Exporte wiederverwenden, Quellenänderungen erkennen und gemeinsamen Hör-Ausschnitt möglichst auf beide Bänder ausrichten.
- Blindbewertungen nach konkretem Bandprofil, nur bestätigte und im Ausschnitt vertretene Profile; ältere Stimmen bleiben getrennt.

## 2.5.0 – Zeitliche Klangdiagnose und lokaler adaptiver EQ

- Zeitfensteranalyse mit songinternen Referenzwerten, Aktivitäts- und Mindestdauerprüfung; Bass, Tiefmitten, Präsenz und Höhen mit Zeitstempeln.
- Eigenständige rein lesende Diagnose in GTK und CLI, mit Vorschauposition für auffällige Abschnitte.
- Adaptiver Assistent erzeugt EQ-Kandidaten nur bei lokalen Tiefmitten-/Höhen-Ausreißern; weich begrenzte Zeitmasken schützen übrige Stellen.
- Wirkung im längsten markierten Abschnitt pro Zielband gegen die Format-Referenz prüfen; bestehende globale Qualitätsprüfungen bleiben wirksam.
- Adaptiver Hör-Ausschnitt auf Korrekturfenster ausgerichtet; neue lokale EQ-Bewertungen getrennt von älteren globalen Bewertungen.
- Keine Behauptung, KI-Artefakte oder Stimmen aus einer Stereomischung sicher zu erkennen.

## 2.4.0 – Blindhörvergleich und lokale Hörpräferenzen

- Zufallssortierte anonyme Varianten; unabhängige Nachmessung der Wiedergabepegel (max. 0,3 LU Differenz).
- Anhören aller Varianten vor der Abstimmung; Auflösung und Favorit zum Vorhören, kein automatischer Export.
- Adaptive Hörbewertungen lokal, pro Dateihash und Zielformat nur eine aktuelle Wahl; unentschiedene Stimmen möglich.
- Vorsichtige persönliche Hörhinweise ab drei Dateien, ohne Warnungen zu überstimmen; Bewertungen löschbar.

## 2.3.0 – Adaptiver Mastering-Assistent

- Eigener Hörvergleich mit 0 % Format-Referenz, optionalem reinem Pegelschutz und gezielten sanften Korrekturen bis max. 50 %.
- Einmalige konservative Frequenzanalyse; ohne Auffälligkeit keine überflüssigen EQ-Exporte.
- Messung des Gesamtsongs und des gemeinsamen Hörausschnitts; deutliche Änderungen sperren die Empfehlung.
- Auswahl der kleinsten getesteten Intensität mit messbarer Zielkorrektur gegenüber dem 0 %-Export. Keine Klangnote, kein automatisches Überschreiben.
- Original bleibt Vorschlag, wenn keine wirksame schonende Korrektur belegbar ist.
- GUI-Assistent und CLI-Modus, zeit- und lautheitsgleicher Hörvergleich und verlustfreies Kopieren der gerenderten Favoritendatei.

## 2.2.0 – Messbarer Klangvergleich

- Qualitätsberichte für jede A/B-Variante vor der Wiedergabe-Pegelangleichung.
- Peak/RMS, Kurzzeit-RMS-Dynamik, relative Frequenzenergie, Seitenenergie und Stereokorrelation.
- Vorsichtige Hinweise bei deutlichen Veränderungen, keine erfundene Klangnote.
- Empfehlung einer schwächeren Intensität als zusätzlicher Hörtest, nicht als Qualitätsgarantie.
- Analyse eines vorhandenen Masters neben dem Original ohne erneute Bearbeitung (GUI und CLI).
- CLI unterstützt Startversatz, Vergleichsdauer und maschinenlesbare JSON-Ausgabe.
- Exportwarnungen bleiben im GUI-Protokoll sichtbar.

## 2.1.0 – Hörvergleich

- Vergleich der aktuellen Einstellung, Intelligent und eines wählbaren Profils in GTK.
- Gemeinsame Original-Zeitachse auch bei entferntem Vor-/Nachlauf.
- Gemeinsamer Abhörpegel ohne zusätzliche Kompression; Originalpegel bei nicht messbarer Stille.
- Gewählte B-Variante als vollständigen, exakt gerenderten Export speichern, ohne bestehende Dateien zu überschreiben.
- Vorschau und Stapel verwenden dieselben Auto-/Album-Einstellungen.
- Dynamischer EQ und Spektrumanzeige berücksichtigen die Energie aller Kanäle statt einer Mono-Summe.
- Dynamikgeschützter Export korrigiert Codec-Spitzenpegel bei Bedarf durch konstante Absenkung vom Float-Master.
- Zusätzliche Regressionstests für Vergleich, Abbruch, Stereo-Energie und sicheren Export.

## 2.0.0 – Quality First (Entwicklung)

- Intelligent als vorsichtiger Standard, Originalgetreu als vollständiger DSP-Bypass.
- Dynamikgeschützte Pegelanpassung ohne Limiter, native Abtastrate in diesen Profilen.
- Neue Klangprofile und Mastering-Intensität (0–100 %).
- Preset-Regler in GTK synchronisiert; Migration alter Klangkonfiguration.
- A/B-Vorschau aus vollständigem Master im ausgewählten Exportformat.
- Stems und Referenzabgleich werden korrekt nacheinander angewendet.
- Ausgabeanalyse pro Format und atomare Fertigstellung der Exportdateien.
- Signalbasierte Regressionstests (Wellenform, Abtastrate, Pegel, MP3-Kopie).
- Kein subjektiver Hörtest; GTK- und Demucs-Integration benötigen passende Testumgebung.
