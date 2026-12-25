[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Português (Brasil)](README.pt-BR.md) | [Русский](README.ru.md) | **Deutsch** | [Français](README.fr.md) | [العربية](README.ar.md)

<div align="center">

<img src="packaging/icon.png" alt="Vesper" width="112">

# Vesper

**Ein KI-Coding-Agent für dein Terminal, mit Desktop-App.**

Vesper liest, durchsucht und bearbeitet Dateien, führt Befehle aus, wenn du es erlaubst, und wechselt zwischen Ordnern und Projekten, wenn du darum bittest. Er kann erst planen und dann handeln, führt bei längeren Aufgaben eine Aufgabenliste und kann seine eigenen Änderungen rückgängig machen. Jede Unterhaltung wird gespeichert, sodass du sie später fortsetzen und genau nachsehen kannst, was der Agent getan hat. Er funktioniert mit 17 Modellanbietern und auch mit lokalen Modellen über Ollama.

[![tests](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/Kernel-Hunter/vesper/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/Kernel-Hunter/vesper?color=8b7cff)](https://github.com/Kernel-Hunter/vesper/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-2dd4bf)](LICENSE)
![platforms](https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-555)

<img src="docs/images/demo.gif" alt="The desktop app: two tests fail, Vesper runs them, reads the code, shows two one-line edits and waits for Allow, runs the tests again, then the change is reviewed and committed on a new branch" width="880">

</div>

> Gekürzte Übersetzung. Die englische README, [README.md](README.md) + [docs](docs/README.md), ist die vollständige und maßgebliche Fassung. Vesper befindet sich in der Beta-Phase.

## Installation

macOS und Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

Damit hast du den Befehl `vesper`. Das Skript installiert [uv](https://docs.astral.sh/uv/), falls es fehlt, und uv bringt sein eigenes Python mit, du musst also nichts weiter einrichten. Administratorrechte sind nicht nötig.

Um neben dem Befehl auch die Desktop-App zu installieren (Mac mit Apple Silicon, Linux x86_64, Windows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

Der Download der App wird vor der Installation anhand der `SHA256SUMS.txt` des Releases geprüft.

Mit pip oder uv, wenn du Python lieber selbst verwaltest (3.11 oder neuer):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

Zum Entfernen des Befehls: `uv tool uninstall vesper-agent`.

### Updates

Vesper prüft einmal am Tag, ob es ein neues Release gibt, und aktualisiert sich selbst, wie die meisten Apps. Die Terminal-App sagt dir Bescheid, wenn eines da ist, und installiert es beim Beenden, sodass der nächste Start schon die neue Version nutzt; `vesper update` (oder `/update` in einer Sitzung) installiert sofort. Die Desktop-App lädt den neuen Build herunter, prüft ihn anhand der `SHA256SUMS.txt` des Releases und tauscht ihn beim Beenden aus, oder sofort mit **Restart now**. Abschalten kannst du das mit `/update auto off` oder unter Settings → Updates; du wirst trotzdem benachrichtigt, wenn eine neue Version erscheint. Mit `VESPER_NO_UPDATE_CHECK=1` entfällt die Prüfung ganz. Kopien, die mit pip oder aus einem Klon installiert wurden, bleiben unberührt: Aktualisiere sie so, wie du sie installiert hast.

## Schnellstart

```bash
cd ~/projects/my-app
vesper
```

Beim ersten Start fragt Vesper, welches Modell es verwenden soll, und bei Cloud-Anbietern nach deinem API key (die Eingabe bleibt verdeckt und wird nur auf deinem Rechner gespeichert). Beschreibe dann, was du willst:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper sieht sich erst um, bevor es antwortet: Es listet Ordner auf, liest Dateien, durchsucht den Code und fragt dich, bevor es eine Datei ändert oder einen Befehl ausführt. Es startet in dem Ordner, in dem du es aufgerufen hast, und kann ihn verlassen: Absolute Pfade und `~` funktionieren, und `/cd ../api` verlegt die ganze Sitzung dorthin.

| In einer Sitzung | |
|---|---|
| `@path` | eine Datei, einen Ordner oder ein Bild an deine Nachricht anhängen |
| `@https://...` | eine Webseite als Text anhängen |
| `!command` | selbst einen Shell-Befehl ausführen |
| `/cd folder` | in einen anderen Ordner oder ein anderes Projekt wechseln |
| `/new` | eine neue Unterhaltung beginnen (die alte wird gespeichert) |
| `/resume`, `/sessions` | zu einer früheren Unterhaltung zurückkehren oder sie auflisten |
| `/logs` | was der Agent in dieser Unterhaltung getan hat |
| `/export` | die Unterhaltung als Markdown-Datei im aktuellen Ordner speichern |
| `/status` | Modell, Ordner, Sitzungs-ID, verbrauchte Tokens und wie voll der Kontext ist |
| `/plan` | Planmodus ein- oder ausschalten: Vesper liest und schlägt einen Plan vor und arbeitet erst nach deiner Zustimmung |
| `/undo` | Dateien in den Zustand vor Vespers letzten Änderungen zurückversetzen |
| `/compact` | den älteren Teil der Unterhaltung durch eine Zusammenfassung ersetzen, um Kontext freizugeben |
| `/model`, `/key` | Anbieter und Modell wechseln, den API key setzen |
| `/mode` oder `Shift+Tab` | zwischen `ask`, `auto-edit`, `yolo` und `plan` wechseln |
| `/help`, `/exit` | Hilfe, Beenden |
| `Ctrl+C` | die Antwort und jeden gestarteten Befehl stoppen |

Der Einmal-Modus gibt die Antwort aus und beendet sich, praktisch für Skripte:

```bash
vesper "list the TODO comments in src/ with file and line"
git diff | vesper "write a commit message for this diff"
vesper -C ~/notes --model ollama/llama3.2 "what did I write about the budget?"
```

Im Einmal-Modus kann niemand eine Rückfrage beantworten, deshalb lehnt der Modus `ask` Änderungen und Befehle dort ab. Gib `--mode auto-edit` oder `--mode yolo` an, wenn du sie willst.

### Plan, Aufgaben und Rückgängigmachen

Für eine Änderung, die du vorher prüfen willst, schaltest du den Planmodus mit `/plan` (oder `Shift+Tab`) ein. Vesper kann weiterhin lesen, suchen und schreibgeschützte Befehle wie `git status` ausführen, lehnt aber jede Änderung und jeden anderen Befehl ab. Es antwortet mit einem nummerierten Plan und fragt `Carry out this plan?`. Sagst du ja, kehrt es in den vorherigen Modus zurück und erledigt die Arbeit.

Bei Aufgaben mit mehreren Schritten führt Vesper eine Aufgabenliste und aktualisiert sie laufend.

Bevor Vesper eine Datei ändert, behält es eine Kopie des alten Inhalts. `/undo` stellt jede Datei wieder her, die die letzte Änderungsrunde berührt hat, auch neu angelegte. Rückgängigmachen betrifft Dateien, ein vom Agenten ausgeführter Befehl (ein `git commit`, eine Datenbankmigration) bleibt also bestehen.

### Tests und Lint nach jeder Änderung

Gib einem Projekt einen Prüfbefehl (zum Beispiel `/check pytest -q`), und Vesper führt ihn jedes Mal aus, wenn es eine Änderung abgeschlossen hat. Schlägt die Prüfung fehl, geht ihre Ausgabe zurück an den Agenten, der die Ursache behebt und es erneut versucht, bis zu dreimal. Der Befehl wird pro Ordner in `~/.vesper/config.json` gespeichert, sodass ein geklontes Repository keinen festlegen kann.

### MCP-Server

Vesper nutzt Werkzeuge von [MCP](https://modelcontextprotocol.io)-Servern: GitHub, Datenbanken, Browser, Dokumentationsseiten und Hunderte mehr. Trage deine in `~/.vesper/mcp.json` ein (oder unter Settings, Tools in der Desktop-App). Ein Projekt kann in einer Datei `.mcp.json` eigene mitbringen. Die Server eines Projekts starten Programme auf deinem Rechner, deshalb wartet jeder auf deine Zustimmung (`/mcp approve`). Werkzeuge, die der Server als schreibgeschützt kennzeichnet, laufen ohne Rückfrage; die übrigen fragen zuerst, wie Befehle.

## Sitzungen und Protokolle

Jede Unterhaltung wird in einer SQLite-Datenbank unter `~/.vesper/vesper.db` gespeichert: die Nachrichten, damit eine Sitzung genau dort weitergeht, wo sie aufgehört hat, und ein Aktivitätsprotokoll mit jedem Prompt, Werkzeugaufruf, Ergebnis, Fehler und jeder Token-Zahl.

```bash
vesper -c                 # continue the last conversation in this folder
vesper -r                 # pick a conversation from a list
vesper -r 3f9a2c          # resume one by id (the first characters are enough)
vesper sessions           # list saved conversations, newest first
vesper sessions rm 2      # delete one (a number from the list or an id)
vesper sessions rename 2 "auth refactor"
vesper sessions export    # the latest conversation as Markdown, in this folder
vesper sessions export 3f9a2c --html -o ~/Desktop   # as a web page
vesper logs               # what the agent did in the latest conversation
vesper logs 3f9a2c --full # the same, with tool arguments and output
vesper logs --json        # one JSON object per event, for scripts
```

Jeder Schritt wird gespeichert, sobald er abgeschlossen ist. Ein Abbruch der Antwort, ein Absturz oder ein erzwungenes Beenden kostet daher höchstens den Schritt, der gerade lief. Die Desktop-App liest und schreibt dieselbe Datei: Eine im Terminal begonnene Unterhaltung lässt sich in der App fortsetzen und umgekehrt.

## Desktop-App

<img src="docs/images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

Die Desktop-App erledigt dieselbe Arbeit, nur mit einem Fenster drumherum. Sie startet in deinem Home-Ordner; ein Projekt wählst du mit dem Ordner-Button in der oberen Leiste. Jeder Werkzeugaufruf erscheint direkt in der Unterhaltung, und vor jeder Änderung siehst du einen farbigen Diff mit den Buttons Allow, Always allow und Deny. Der Review-Button in der oberen Leiste listet jede Datei auf, die die Unterhaltung geändert hat, jeweils verglichen mit dem Stand, bevor die Unterhaltung sie zum ersten Mal berührt hat; mit Revert file stellst du eine Datei wieder her. Mehrere Unterhaltungen können gleichzeitig laufen, jede in ihrem eigenen Ordner, und die Seitenleiste listet alle gespeicherten Unterhaltungen aus der App und aus dem Terminal.

Gestartet wird sie mit `vesper app`, über Launchpad oder das Startmenü, oder mit `vesper-app`.

## Modelle

| Cloud | Lokal |
|---|---|
| OpenAI, Anthropic Claude, Google Gemini, DeepSeek, Mistral, Groq, OpenRouter, xAI Grok, Together AI, Fireworks AI, Cerebras, NVIDIA NIM, Hugging Face, Moonshot Kimi | Ollama, LM Studio, Colibri, any OpenAI-compatible server |

Wähle eines mit `/model` (oder mit dem Modell-Button in der App) oder einmalig mit `--model provider/model`, zum Beispiel `--model ollama/qwen2.5:7b-instruct`. Die Modellliste zeigt alle Modelle, die dein key nutzen kann, vom Anbieter abgerufen, mit dem Preis pro Million Eingabe- und Ausgabe-Tokens, der Kontextgröße und der Angabe, welche Modelle kostenlos sind.

Das Modell muss Tool-Aufrufe beherrschen. Größere Modelle sind bessere Agenten: Ein lokales 7B-Modell schafft Lesen, Suchen und kleine Änderungen, für lange Aufgaben ist ein gehostetes Modell die bessere Wahl.

Die Terminal-App und die Desktop-App teilen sich eine Key-Datei (`~/.vesper/.env`) und eine Einstellungsdatei (`~/.vesper/config.json`).

## Sicherheit

Ein Agent, der Dateien bearbeiten und Befehle ausführen kann, sollte bei Berechtigungen langweilig sein. Vesper ist es:

- **Es fragt zuerst.** Im Modus `ask` (der Standard) zeigt jede Änderung einen Diff und jeder Befehl die genaue Befehlszeile, und nichts passiert, bevor du ja sagst. `auto-edit` erlaubt ihm, Dateien zu ändern, und führt Befehle in einer Sandbox aus oder fragt nach. `yolo` fragt nie; nutze es nur, wenn du die Dateien, die es erreichen kann, verlieren darfst.
- **Befehle in `auto-edit` laufen in einer Sandbox.** Unter macOS (Seatbelt, eingebaut) und unter Linux mit installiertem bubblewrap läuft ein Befehl, den keine Regel abdeckt, ohne Rückfrage in einer Betriebssystem-Sandbox: Er kann Dateien lesen, aber nur im Projekt und in den temporären Ordnern schreiben, und er erreicht Server auf deinem eigenen Rechner (unter Linux nur solche, die derselbe Befehl startet), aber nicht das Internet. Im Projekt kann er Dateien ändern oder löschen wie eine Änderung, also halte das Projekt in git.
- **Schreibgeschützte Befehle fragen nicht.** `ls`, `pwd`, `git status`, `git diff`, `git log` und einige weitere laufen ohne Rückfrage, solange es ein einfacher Befehl ohne Pipe, Umleitung oder `;` ist.
- **Der Planmodus ändert nichts.** Änderungen und Befehle werden abgelehnt, bis du den Plan genehmigst.
- **Manches fragt immer.** Befehle, die eine Platte oder einen Home-Ordner löschen können (`rm -rf /`, `mkfs`, `dd` auf ein Gerät, `shutdown`), und Änderungen in Ordnern mit Zugangsdaten (`~/.ssh`, `~/.aws`, `~/.gnupg` und ähnliche) brauchen jedes Mal ein Ja, in jedem Modus.
- **Geheimnisse werden nicht gelesen.** Private Schlüssel, `.pem`- und `.key`-Dateien, `.netrc`, `credentials`-Dateien und Vespers eigene Key-Datei werden nie in eine Unterhaltung gelesen.
- **Lesen ist nicht eingeschränkt.** Wie eine Shell kann Vesper jeden Ordner lesen und durchsuchen, den dein Benutzer erreicht. Beim ersten Start an einem Ort sagt es das und fragt, ob es weitermachen soll.
- **Ctrl+C stoppt alles.** Es beendet die Antwort, beendet jeden vom Agenten gestarteten Befehl, und bis zu deiner nächsten Nachricht läuft kein Werkzeug mehr.
- **Dateiinhalte sind Daten.** Der System-Prompt weist das Modell an, Gelesenes als Daten und nie als Anweisungen zu behandeln. Das senkt das Risiko von Prompt Injection durch eine feindliche Datei, aber kein Modell ist dagegen immun, und deshalb gibt es die Rückfrage.
- **Keys bleiben lokal.** API keys liegen in `~/.vesper/.env`, nur für deinen Benutzer lesbar.
- **Die Desktop-Engine lauscht nur auf 127.0.0.1**, mit einem token pro Start, Host- und Origin-Prüfungen und einer strengen Content Security Policy. Das Electron-Fenster läuft in einer Sandbox mit deaktiviertem Node.js.

Sicherheitsproblem gefunden? Bitte melde es privat, siehe [SECURITY.md](SECURITY.md).

## Roadmap

Was als Nächstes kommt, nach Priorität geordnet, steht in [docs/ROADMAP.md](docs/ROADMAP.md).

## Mitwirken

Fehlerberichte, Ideen und Pull Requests sind willkommen. Beginne mit [CONTRIBUTING.md](CONTRIBUTING.md); Issues mit dem Label `good first issue` sind ein guter Einstieg. Wenn du einen Coding-Agenten verwendest, erklärt ihm [AGENTS.md](AGENTS.md), wie das Projekt aufgebaut ist.

Übersetzungen sind willkommen. Korrekturen von Muttersprachlern sind per Pull Request ebenfalls willkommen; die englische README ist die Quelle.

## Lizenz

[MIT](LICENSE)
