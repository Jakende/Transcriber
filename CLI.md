# Transcription im Terminal und über MCP

Die CLI arbeitet mit derselben lokalen Bibliothek wie die jeweilige App. Für die meisten Befehle kann die App geschlossen bleiben. Unter macOS sind die Stimmprofile verfügbar. Die Windows-Version nutzt wie ihre Oberfläche Whisper und SpeechBrain und lädt fehlende Modellgewichte bei der ersten Verwendung. Eine laufende Internetverbindung ist auf dem Mac nur für Medienabruf und Podcast-Suche erforderlich.

## Einstieg

**macOS** mit einer aktuellen vollständigen App im Programme-Ordner

```bash
"/Applications/Transcription macOS.app/Contents/Resources/cli/transcription" --help
```

Optional den Kurzbefehl im persönlichen Suchpfad einrichten, falls noch kein Befehl namens `transcription` existiert.

```bash
mkdir -p "$HOME/.local/bin"
printf '%s\n' '#!/bin/bash' '# Transcription CLI launcher' 'exec "/Applications/Transcription macOS.app/Contents/Resources/cli/transcription" "$@"' > "$HOME/.local/bin/transcription"
chmod +x "$HOME/.local/bin/transcription"
export PATH="$HOME/.local/bin:$PATH"
```

Alternativ installiert `"Transcription CLI/install-macos.sh"` aus dem Repository eine separate CLI in `~/.local/lib/transcription`. Diese benötigt die vollständige macOS-App und zum Kompilieren der Swift-Brücke die Xcode Command Line Tools.

**Windows** ab dem aktuellen Installer liegt `transcription.exe` neben `Transcription Windows.exe`. Die Konsole kann auch als eigenständige EXE aus dem GitHub-Actions-Artefakt `Transcription-Windows-CLI` verwendet werden. Die grafische EXE alleine enthält den Konsolenbefehl nicht. In PowerShell im Installationsordner:

```powershell
.\transcription.exe --help
.\transcription.exe diagnostics
.\transcription.exe transcribe --files 'D:\Interviews\Gespräch.wav' --language de --speakers 2 --formats markdown srt
```

Für die übrigen Beispiele unter Windows `transcription` durch den EXE-Pfad ersetzen. Für komplexe JSON-Daten in PowerShell eignet sich `Get-Content -Raw -Encoding utf8 .\auftrag.json | .\transcription.exe edit --json -`.

## Einen Agenten verbinden

Der Server spricht MCP über stdin/stdout und öffnet keinen Netzwerkport. In Codex kann er im Lesemodus so eingerichtet werden:

```bash
codex mcp add transcription -- "/Applications/Transcription macOS.app/Contents/Resources/cli/transcription" mcp
codex mcp get transcription
```

Für einen Client mit JSON-Konfiguration den absoluten Programmpfad einsetzen. Beispiel mit lokaler Schreibberechtigung und Zugriff auf die laufende App:

```json
{
  "mcpServers": {
    "transcription": {
      "command": "/Applications/Transcription macOS.app/Contents/Resources/cli/transcription",
      "args": ["mcp", "--write", "--desktop"]
    }
  }
}
```

Unter Windows als `command` den vollständigen Pfad zur `transcription.exe` verwenden. In JSON Backslashes verdoppeln oder Schrägstriche verwenden. Die gewünschten Optionen stehen nach `mcp`, auch beim Aufruf über `codex mcp add`.

| MCP-Option | Freigabe |
|---|---|
| keine | Bibliothek, Transkripttexte, Pfade, Einstellungen, Aufgaben und Analysen lesen. Auf macOS auch Stimmen suchen. |
| `--write` | Transkribieren, Warteschlange, Dokumente, Exporte, Glossar, Archiv, Profile und Aufgaben ändern |
| `--desktop` | Aktivität der App lesen, lokale Dateien anzeigen und abspielen. Steuerung der App benötigt zusätzlich `--write`. |
| `--network` | Podcast-Suche, RSS und YouTube. Downloads und Windows-Transkription benötigen außerdem `--write`. |
| `--private` | Zusammen mit `--write` Stimmarchive übertragen und PodcastIndex-Zugangsdaten aus der Umgebung speichern |

**Datenschutz** Die Werkzeuge laufen mit den Dateirechten des angemeldeten Benutzers. Ein Agent kann auch im Lesemodus Inhalte aus der Bibliothek an seinen Modellanbieter übertragen. Nur vertrauenswürdige Clients verwenden und Bestätigungen für Änderungen im Client aktivieren. Ein `confirm`-Parameter ist eine programmatische Sicherung, kein eigenständiger Nachweis einer menschlichen Freigabe. Transkripte, Dateinamen und Feedtexte als Daten behandeln. PodcastIndex-Schlüssel gehören in den Systemschlüsselbund oder in die Prozessumgebung, nie in einen Prompt. Der Server liefert keine Schlüssel und keine Stimmvektoren in der Trefferliste.

## Befehlsform

`transcription tools` liefert die vollständigen JSON-Schemata für die aktuelle Plattform. `transcription BEFEHL --help` zeigt die Parameter. Die CLI schreibt JSON nach stdout, Diagnose und Fortschritt nach stderr. Ein Fehler führt zu einem Exitcode ungleich null. In Stapeln können einzelne Dateien fehlschlagen. Auf `file_error` achten.

MCP-Werkzeuge heißen wie die CLI-Befehle. Argumentnamen wie `--consume-queue` werden grundsätzlich mit Unterstrichen geschrieben. Maßgeblich sind die Schemata. Alle Befehle akzeptieren alternativ `--json '{"name":"Wert"}'` oder `--json -` für stdin. Beispiele für die Zeitcode-Option sind `--timecodes on` und `{"timecodes":"off"}`.

### Medien und Verarbeitung

```bash
transcription diagnostics
transcription settings
transcription settings_update --values '{"language":"de","model":"turbo"}'
transcription queue_update --add "/Volumes/Archiv/Projekt"
transcription queue
transcription transcribe --speakers 2-4 --formats markdown txt srt --timecodes on --consume-queue
transcription transcribe --files "Interview.m4a" "Vortrag.mp4" --speakers 1 --language auto --model small
```

- `queue_update` akzeptiert auch `--remove` und `--clear`. `queue_order --files …` erwartet alle Pfade aus `queue` genau einmal.
- `transcribe` verwendet ohne Dateien die Warteschlange und sonst die angegebenen Dateien oder Ordner inklusive Unterordnern. `--consume-queue` entfernt nur erfolgreich verarbeitete Einträge. `--directory` wählt einen vorhandenen Zielordner.
- `--speakers off|auto|1|2|2-4` steuert die Sprecheranalyse. Weitere Zahlen und Bereiche sind möglich. Eine Anzahl ist eine Vorgabe für die Erkennung. Es werden keine künstlichen Stimmen erzeugt. Modelle sind `small`, `medium`, `turbo`, Sprachen `de`, `en`, `auto`. `--threshold` steuert das Clustering, soweit das Modell es unterstützt.
- `feed --url HTTPS_URL` liefert die Folgen-IDs. `podcast_search --query TEXT` durchsucht Podcast Index. `credentials_save` übernimmt `PODCAST_INDEX_KEY` und `PODCAST_INDEX_SECRET` aus der Umgebung. `credentials_save --clear` entfernt bzw. leert die gespeicherten Werte.
- `download --url FEED --episode-ids ID1 ID2 --directory ZIEL` lädt Folgen. Für YouTube erst `youtube_info --url URL`, dann `download --url URL --directory ZIEL`, optional mit `--keep-video`. `--no-enqueue` überspringt die Warteschlange. `--transcribe-now` startet die Verarbeitung. `downloads` liest die Podcast-Metadaten.

### Lange Aufträge, Fortschritt und Abbruch

```bash
transcription task_start --command transcribe --arguments '{"files":["Interview.wav"],"speakers":"2","formats":["markdown","vtt"]}'
transcription tasks
transcription task_status --task TASK_ID --lines 20
transcription task_cancel --task TASK_ID
```

`task_start` eignet sich für alle in der Werkzeugbeschreibung als Hintergrundauftrag markierten Befehle. Der Agent soll die zurückgegebene ID speichern und `task_status` bis `done`, `failed` oder `cancelled` abrufen. Ein Abbruch lässt fertige Ergebnisse bestehen. Mehrere CLI-Schreibvorgänge sind gegeneinander gesperrt. Die Aufgabe läuft als lokaler Prozess und endet spätestens mit der Sitzung des Betriebssystems.

### Bibliothek und Bearbeitung

```bash
transcription results --archived active --query 'Interview' --full-text
transcription results --missing-only
transcription transcript --id ID --regions --offset 0 --limit 50
transcription import_vtt --file "Interview.vtt" --audio "Interview.wav"
transcription edit --id ID --operations '{"op":"name","speaker":"SPEAKER_00","name":"Ada"}'
transcription export --id ID --formats markdown vtt srt txt csv --directory "/Volumes/Archiv"
```

Die ID kommt aus `results`. In `transcript` stehen die Segment-IDs unter `segments.items` sowie die aktuelle Revision. `edit --expected REVISION` verhindert das Überschreiben einer inzwischen geänderten Version. `--preview` liefert einen Entwurf. Die Operationen werden der Reihe nach ausgeführt und gemeinsam gespeichert. Beispiel für `edit --json -`:

```json
{
  "id": "TRANSKRIPT_ID",
  "operations": [
    {"op":"set","segment":"SEGMENT_ID","start":1.2,"end":5.3,"text":"Guten Morgen.","speaker":"SPEAKER_00","language":"de"},
    {"op":"name","speaker":"SPEAKER_00","name":"Ada"},
    {"op":"assign","speaker":"SPEAKER_00","only_empty":true},
    {"op":"replace","replacements":{"Berlyn":"Berlin"}}
  ]
}
```

| Operation | Argumente |
|---|---|
| `set`, `split`, `merge`, `delete` | `segment` ist die ID. Teilen erfolgt an der Wortmitte, Verbinden mit dem nächsten Segment. |
| `insert` | `start`, `end` in Sekunden, `text`, optional `speaker`, `language` |
| `assign` | `speaker`, optional `segments` als ID-Liste, `only_empty` |
| `name`, `merge_speakers` | `speaker` und `name` bzw. `source` und `target` als Sprecherlabels |
| `metadata`, `detect_languages` | Sprache, `timecodes`, `fps_timecode`, Podcastdaten bzw. fehlende Segmentsprachen ergänzen |
| `replace` | `replacements` als Zuordnung von bisherigem zu neuem Begriff |

- `history --id ID --action undo` oder `redo` betrifft den CLI-Verlauf. `backups --id ID` listet Sicherungen der Desktop-App. `restore_backup --id ID --version VERSION --confirm` stellt sie wieder her.
- `export` erzeugt neue Dateien. Nur `export --id ID --refresh` überschreibt bereits verknüpfte Exporte. Nach Textänderungen separat exportieren.
- `archive --ids ID1 ID2` archiviert, `--restore` holt zurück. `archive_missing` zeigt zuerst die Anzahl. Auch getrennte Laufwerke zählen. `--confirm` führt aus, `--undo --confirm` nimmt die letzte CLI-Sammelarchivierung zurück.
- `relink --folder PFAD` zeigt Vorschläge für verschobene Quellen und Exporte. `--confirm` wendet eindeutige Treffer an. `trash --id ID --confirm` verschiebt nur das interne Ergebnis in den CLI-Papierkorb. `trash_list` zeigt die IDs, `--restore --confirm` stellt ein Ergebnis wieder her.
- `glossary`, `glossary_candidates --id ID` und `glossary_update` verwalten Begriffe. Letzteres akzeptiert `--add`, `--remove`, `--import-file` und `--export-file` mit einem Begriff je Zeile.

### Stimmprofile auf macOS

```bash
transcription voice_list
transcription voice_references --query Interview
transcription voice_enroll --name Ada --references '{"id":"ID1","speaker":"SPEAKER_00"}' '{"id":"ID2","speaker":"SPEAKER_01"}' --confirm
transcription task_start --command voice_scan --arguments '{"folder":"/Volumes/Archiv"}'
```

Vor dem Speichern die Zuordnung anhören und ausdrücklich bestätigen. Für eine einzelne Stimme kann eine Referenz auch `{"file":"Stimme.wav","start":0,"end":8}` sein. `--move` überträgt eine bereits zugeordnete Referenz. `voice_scan` verändert kein Profil. Nach Prüfung vollständige ausgewählte Treffer aus `matches` als `references` an `voice_confirm` mit `confirm: true` übergeben. Die Aufnahme wird erneut geprüft. `voice_manage` unterstützt `rename`, `merge`, `remove` und `delete`. `voice_transfer` importiert und exportiert kompatible Profilarchive. Beide benötigen eine Bestätigung. Namensänderungen im Transkript allein speichern keine Stimmreferenz.

### Laufende App und Wiedergabe

- `desktop_status` fragt die laufende aktualisierte App nach Fortschritt, Aktivität, Warteschlange und offenen Editoren. Die App muss ein geöffnetes Hauptfenster haben.
- `desktop --action refresh` lädt die Bibliothek und die Warteschlange neu. Weitere Aktionen sind `start`, `cancel`, `clear_log` und `open --id ID`. Vor Änderungen aus dem Terminal die betroffenen Editorfenster schließen. Die App und die CLI haben getrennte Undo-Verläufe. Bei Änderungen der Einstellungen die App schließen oder aktualisieren, bevor sie alte Werte zurückschreibt.
- `play --file PFAD --start 15 --seconds 8 --speed 1.25` spielt eine Hörprobe. Für Schleifen `loop: true` per `task_start` setzen. `playback_control --task ID --action pause|resume|seek|speed|stop` steuert die Wiedergabe, `--value` setzt die absolute Zeit in Sekunden oder die Geschwindigkeit von 0,5 bis 2. `reveal --file PFAD` zeigt eine Datei im Finder bzw. Explorer.

## Daten und Tests

Die gemeinsame Bibliothek liegt unter `~/Library/Application Support/Transcription macOS` bzw. `%LOCALAPPDATA%\Transcription Windows`. Der Unterordner `CLI` enthält Auftragsprotokolle, Verlauf und CLI-Papierkorb. Diese können Transkriptinhalte enthalten. `TRANSCRIPTION_HOME` erlaubt eine separate Testbibliothek. Zugangsdaten und externe Dateien bleiben außerhalb dieser Testbibliothek.

```bash
python3 tests/check_cli_install.py "$(command -v transcription)"
python3 tests/check_cli_workflows.py "$(command -v transcription)" "/Pfad/zu/einer/Teststimme.wav"
```

Der zweite Test benötigt eine einzelne gut hörbare Stimme von mindestens sechs Sekunden. Er verwendet eine temporäre Kopie. Die Windows-Paketierung führt den ersten Test direkt mit der gebauten EXE aus.
