# Transcription macOS App

Native SwiftUI-App für vollständig lokale Audio- und Video-Transkription auf Apple Silicon. Die App verwendet `whisper.cpp` mit Metal und kann Stimmen mit Silero VAD sowie SpeechBrain ECAPA-TDNN unterscheiden.

## Funktionen

- Stapelverarbeitung per Dateiauswahl oder Drag-and-drop
- Medien-Dialog für ausgewählte Podcast-Folgen aus RSS/PodcastIndex und einzelne YouTube-Videos
- YouTube-Audio als MP3 mit optionaler zusätzlicher Videodatei und optionalem Transkriptionsstart
- Direkte Tonspurextraktion aus MP4, MOV, M4V, MKV, WebM, AVI, MPEG/MPG, MTS/M2TS, TS, VOB, FLV, 3GP und WMV
- Deutsch, Englisch und automatische Erkennung für gemischtsprachige Aufnahmen
- Whisper Small, Medium und Large-v3-Turbo
- Optionale Sprechererkennung mit automatischer oder begrenzter Sprecherzahl
- Sprecher-Hörproben, frei benennbare Sprecher und nachträgliches Zusammenführen falsch getrennter Stimmen
- Mehrfenster-Transkript-Editor mit Audio-Wiedergabe, Schleife und Geschwindigkeit
- Automatisch gespeicherte Bearbeitungsstände und wiederhergestellte Ergebnisliste
- Rückgängig/Wiederholen und automatische Sicherungsversionen für die Nachbearbeitung
- Ergebnisbibliothek mit Suche, Archiv und Papierkorb-Aktion
- Segment-Suche sowie Teilen und Verbinden von Segmenten
- Persistente Dateiwarteschlange und bestätigte Glossarbegriffe als Whisper-Kontext
- Abschnittsweise DE/EN-Kennzeichnung im gemischtsprachigen Editor
- Zweisprachige Begriffsprüfung mit spaCy
- Import vorhandener VTT-Dateien mit optionaler Audiodatei
- Auswählbare Markdown-, VTT-, SRT-, TXT- und CSV-Ausgabe
- Obsidian-kompatibles YAML-Frontmatter
- Abbruch, strukturierter Fortschritt und isolierte Fehler pro Datei

Markdown ist standardmäßig das einzige aktivierte Ausgabeformat. Vorhandene Dateien werden nicht still überschrieben; neue Transkripte erhalten bei Namenskollisionen einen fortlaufenden Suffix.

Bei Videodateien verarbeitet die App gezielt die erste Audiospur. Dateien ohne Audiospur werden übersprungen und mit einer verständlichen Fehlermeldung im Aktivitätsprotokoll ausgewiesen.

## Entwicklungsbetrieb

Voraussetzungen:

- macOS 13 oder neuer auf Apple Silicon
- Swift 5.9 beziehungsweise Xcode Command Line Tools
- Python mit `torch`, `soundfile`, SpeechBrain, Silero VAD und scikit-learn
- `whisper-cli`, ffmpeg und passende GGML-Modelle
- Für YouTube-Downloads: yt-dlp und Deno; im vollständigen App-Bundle sind beide enthalten

Syntaxprüfungen und Tests:

```bash
python3 -m py_compile Sources/TranscriptionMacOSApp/Resources/transcribe_bulk.py Sources/TranscriptionMacOSApp/Resources/transcription_backend/*.py
python3 -m unittest ../tests/test_macos_transcription_backend.py
swift test
```

Lokalen Entwicklungsbuild erstellen:

```bash
./script/build_and_run.sh --no-run
```

Sind bereits vollständige Offline-Ressourcen in `.bundle-cache` vorhanden, werden sie auch in den lokalen Build übernommen. Andernfalls kennzeichnet das Skript das Ergebnis ausdrücklich als Entwicklungsbundle ohne Transkriptionslaufzeit. Veröffentlichbare Builds müssen mit `--bundle` erstellt werden.

## Vollständig gebündelte App

Der Offline-Build lädt reproduzierbar eine ARM64-CPython-Laufzeit, gepinnte Python-Pakete einschließlich yt-dlp, Deno, `whisper.cpp`, ffmpeg, drei Whisper-Modelle, ECAPA-TDNN und beide spaCy-Sprachmodelle. Dafür werden mehrere Gigabyte Speicher und beim ersten Build eine schnelle Internetverbindung benötigt.

```bash
./script/build_and_run.sh --bundle --no-run
```

Jeder vollständige Build wird anschließend mit `script/verify_app_bundle.sh` auf `whisper-cli`, ffmpeg, yt-dlp, Deno, Python, beide spaCy-Modelle, das Sprechermodell und alle Whisper-Modelle geprüft. Die GitHub-Release-Pipeline führt dieselbe Prüfung vor dem Verpacken aus.

Das App-Bundle liegt danach unter:

```text
dist/Transcription macOS.app
```

Die fertige App benötigt für Transkription, Sprechererkennung und Begriffsprüfung keine Netzwerkverbindung. Der Build ist ad-hoc signiert, aber ohne bereitgestellte Apple-Developer-Zugangsdaten nicht notarisiert.

Lizenz- und Quellenhinweise stehen in `../NOTICE` und `../THIRD-PARTY-LICENSES.md` und werden in das App-Bundle kopiert.

## Externe Medien und verschobene Ergebnisse

Unter **Medien laden → Ordner wählen …** einen beschreibbaren Ordner auf dem verbundenen Laufwerk wählen. Mit **Danach transkribieren** und **Neben Quelldatei** bleiben Aufnahme und Exporte zusammen. Das Laufwerk bis zum Abschluss angeschlossen lassen.

Unter **Ergebnisse → Optionen → Ordner neu verknüpfen …** nach einem Umzug den neuen Stammordner wählen. Die App durchsucht auch Unterordner, prüft eindeutige Dateinamen und die Dauer und ordnet fehlende Exporte im Ordner der Aufnahme zu. Bei Markdown prüft sie zusätzlich Textauszüge. Gleichnamige Aufnahmen mit ähnlicher Länge lassen sich allein über diese Merkmale nicht sicher unterscheiden. Bereits erreichbare Quellen werden übersprungen. Sicherungen und Änderungsberichte liegen unter `~/Library/Application Support/Transcription macOS/LinkBackups/`. Die Suche in den Ergebnissen berücksichtigt auch den Ordnerpfad.

Unter **Ergebnisse → Optionen → Alle Ergebnisse mit fehlender Quelle archivieren …** zeigt die App vor der Bestätigung die Anzahl der betroffenen Ergebnisse an. Auch ausgefilterte Ergebnisse und Quellen auf getrennten Laufwerken zählen mit. Die letzte Sammelarchivierung lässt sich bis zum Beenden der App im selben Menü rückgängig machen. Über **Archiv anzeigen** lassen sich auch später einzelne Ergebnisse wiederherstellen. Die Dateien bleiben unverändert.

## Sprecher und Stimmprofile

Bei aktivierter Sprechererkennung unter „Anzahl“ die Option „Genau …“ wählen und eine positive ganze Zahl eingeben. Die bisherigen Bereiche bleiben verfügbar. Bei einer Abweichung nennt das Protokoll Datei, Vorgabe und Ergebnis. Die Zahl ist keine Garantie für korrekt getrennte Stimmen.

Für Community-1 einmalig den [Modellzugriff](https://huggingface.co/pyannote/speaker-diarization-community-1) freischalten und nach dem Build [install_community.command](script/install_community.command) starten. Der Download verwendet das lokal angemeldete Hugging-Face-Konto oder fragt nach einem Lesetoken. Ohne Modell verwendet die App die bisherige lokale Sprechertrennung und protokolliert das. Die Trennungsvoreinstellung gilt für diese Rückfalloption.

Im Transkripteditor unter „Sprecher“ die Hörprobe prüfen, einen eindeutigen Namen eintragen und „Name bestätigen und Profil speichern“ wählen. Dafür muss die Quelldatei erreichbar sein. Verwendet werden bis zu drei lange Abschnitte mit mindestens 1,5 Sekunden je Abschnitt und insgesamt mindestens drei Sekunden. Gleichnamige Bestätigungen ergänzen dasselbe Profil. Verschiedene Menschen brauchen unterschiedliche Namen. „Profil löschen …“ entfernt die Referenzen unter dem angezeigten Namen, bestehende Transkripte bleiben erhalten.

Die App speichert WeSpeaker-Merkmale und Namen lokal unter `~/Library/Application Support/Transcription macOS/voices.json`. Die Datei enthält sensible Daten im Klartext. Keine Referenzaudios werden darin gespeichert. Die automatische Zuordnung ergänzt das Profil erst nach ausdrücklicher Bestätigung. Bei unsicheren Vorschlägen bleibt die Nummer bis zur Bestätigung bestehen. Die Schwellen für Kosinusähnlichkeit (Vorschlag ab 0,45, automatisch ab 0,75 mit Abstand 0,15 und mindestens vier Sekunden) sind heuristisch und keine Wahrscheinlichkeiten. Bei konkurrierenden Treffern wird nur vorgeschlagen.

### Zentrale Verwaltung

Unter **Stimmprofile** ein vorhandenes Profil auswählen oder mit **Neues Profil** einen Namen eingeben. **Aufnahmen auswählen …** listet die Stimmen aus gespeicherten Ergebnissen einschließlich Archiv auf. Nach Titel, Sprecher oder Datum suchen und die Hörproben prüfen. Mehrere Häkchen setzen, auch über verschiedene Suchanfragen hinweg, und **Auswahl bestätigen und speichern** wählen. Bereits gespeicherte Referenzen sind gesperrt. Zum Neuzuordnen zuerst die Referenz beim bisherigen Profil entfernen.

Die App benötigt die Originalmedien. Sie verwendet bis zu drei lange Abschnitte je ausgewählter Stimme und extrahiert die Stimmmerkmale ohne erneute Transkription. Die Hörprobe zeigt den längsten Abschnitt. Bei Ergebnissen ohne Sprecherzuordnung nur reine Einzelstimmen auswählen. Über **Audiodateien hinzufügen …** lassen sich auch Dateien ohne Transkript verarbeiten. Den Start in Sekunden für einen Abschnitt mit einer einzigen Stimme festlegen (bis zu acht Sekunden). Nach dem Schließen sind direkt hinzugefügte Dateien für eine Hörprobe erneut auszuwählen.

**Umbenennen** und **Mehr** ändern nur die Profildatenbank. Beim Zusammenführen übernimmt das Zielprofil alle Referenzen. Das Entfernen der letzten Referenz löscht das Profil. Während der Verarbeitung wird die Auswahl nur vollständig übernommen. Bei fehlenden Dateien die Auswahl korrigieren und erneut bestätigen.

**Exportieren …** sichert alle Namen, Referenzkennungen und Stimmmerkmale unverschlüsselt als JSON. Kennungen direkter Aufnahmen enthalten den Dateinamen und die Dateigröße. Originalmedien und Transkripttexte werden nicht exportiert. **Importieren …** ergänzt gleichnamige Profile und lehnt widersprüchliche Zuordnungen ab.

### Stimmen im Ordner suchen

Unter **Stimmprofile → Ordner durchsuchen …** einen Ordner mit Aufnahmen und Transkripten auswählen. Die Suche prüft alle unterstützten Audio- und Videodateien einschließlich Unterordnern lokal. Versteckte Dateien, App-Pakete und symbolische Links bleiben außen vor. Eine reine Textdatei reicht für einen Stimmvergleich nicht aus.

Für Markdown, VTT, SRT, TXT und gespeicherte `.transcript.json`-Dateien sucht die App zuerst im selben Ordner nach der Quelle aus `source_file`, danach nach dem gleichen Dateistamm und anschließend nach eindeutigen Treffern im gewählten Verzeichnisbaum. Mehrdeutige Zuordnungen und fehlende Aufnahmen erscheinen unter **Hinweise**. Auch Aufnahmen ohne zugeordnetes Transkript werden analysiert. Bei Cloud-Dateien kann macOS die Originale dafür lokal laden.

Wenn vorhanden, verwendet die Suche Zeitbereiche aus gespeicherten App-Ergebnissen oder dem Transkript. Sie prüft bis zu drei lange Abschnitte je Sprecherbezeichnung. Fehlen verwertbare Zuordnungen, prüft sie überlappende Sechs-Sekunden-Fenster mit fünf Sekunden Abstand. Die letzte Probe muss mindestens drei Sekunden lang sein. Die Suche verwendet WeSpeaker und startet keine Transkription.

Je Aufnahme und Profil erscheint höchstens ein Vorschlag. Die Kosinusähnlichkeit muss mindestens 0,45 betragen und bei mehreren Profilen mindestens 0,10 über dem nächsten Treffer liegen. Diese heuristischen Werte sind keine Wahrscheinlichkeiten. Auch ein hoher Wert kann eine andere Stimme oder mehrere Personen enthalten. Identische Dateikopien werden anhand ihres Inhalts erkannt. Die Suche speichert Dateiname, Fingerabdruck, Startzeit und Stimmmerkmale bestätigter Treffer im Profil.

Mit **Hörprobe** den genauen Ausschnitt prüfen, passende Treffer einzeln oder gruppenweise auswählen und **Auswahl bestätigen … → Speichern** wählen. Nicht ausgewählte Vorschläge verfallen beim Schließen. Vorhandene Transkripte und Medien bleiben unverändert.
