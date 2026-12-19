# Änderungsprotokoll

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
