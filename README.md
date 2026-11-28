# Label Studio

**Etiketten gestalten und direkt aus dem Browser drucken, ohne Hersteller-App, Treiber oder Cloud.**

Label Studio ist eine selbst gehostete Web-App für Beschriftungsgeräte der Reihe Brother P-touch PT-P900W / PT-P900Wc
(und baugleiche PT-P900 / PT-P950NW). Gedruckt wird direkt über das native Brother-Rasterprotokoll (TCP 9100), den
Druckerstatus liefert SNMP. Die App läuft komplett im eigenen Netz und funktioniert auf Mac, PC, iPad und iPhone.

![Editor](docs/screenshots/editor.png)

> Hinweis: Unabhängiges Hobbyprojekt, nicht mit Brother Industries verbunden oder von Brother unterstützt.
> „Brother“ und „P-touch“ sind Marken der Brother Industries, Ltd. und werden hier nur zur Beschreibung der
> unterstützten Geräte genannt.

## Funktionen

- **Editor mit pixelgenauer Vorschau:** Die Vorschau entsteht serverseitig aus genau den Punkten, die gedruckt werden
  (WYSIWYG im Wortsinn). Nicht bedruckbare Ränder und Vorschubbereiche sind sichtbar.
- **Elemente:** Text in 8 Open-Source-Schriften, über 3.000 Symbole (Material Symbols), QR-Codes, Barcodes
  (Code 128/39, EAN-13/8, UPC-A, ITF), eigene Grafiken und Logos (auch SVG), Rahmen, Rechtecke, Ellipsen, Linien,
  Aussparungen (weiß auf schwarz)
- **Bedienung:** Drag & Drop, magnetische Hilfslinien, Raster, Zoom (auch Pinch), Rückgängig/Wiederholen,
  Mehrfachauswahl, Ausrichten/Verteilen, Tastaturkürzel
- **Bänder:** 3,5 bis 36 mm TZe sowie Schrumpfschläuche. Das eingelegte Band, die Bandfarbe und die Schriftfarbe werden
  automatisch erkannt. Etiketten lassen sich auf eine andere Bandbreite skalieren.
- **Druckoptionen:** Schnittart (einzeln, mit Abziehlasche, als Streifen, ohne), Bandsparmodus (Kettendruck),
  hohe Auflösung (360 × 720 dpi, nur laminiertes Band),
  mehrere Exemplare
- **31 Vorlagen** in 14 Kategorien (Küche, Gewürze, Garten, Werkstatt, Elektrik, Sicherungskasten, Netzwerk, Smart Home,
  Kabel, Ordner, Haushalt, Inventar, QR-Codes …). Alle sind bearbeitbar, duplizierbar und haben Platzhalter.
- **Seriendruck** aus CSV oder einer eingefügten Excel-/Numbers-Tabelle: Spalten werden automatisch zugeordnet,
  jedes Etikett erscheint in der Vorschau, alles geht als ein Druckauftrag raus.
- **Home Assistant:** Geräte (Shelly, UniFi …) mit Name, Raum, Typ, IP, MAC und QR-Link zur Geräteverwaltung
  direkt beschriften, in Label Studio oder per Skript aus Home Assistant. Siehe [docs/HOME_ASSISTANT.md](docs/HOME_ASSISTANT.md).
- **KI-Etiketten:** Beschreibung eingeben, etwa „zehn einheitliche Gewürzetiketten, minimalistisch“, und ein
  **bearbeitbares** Etikett zurückbekommen (kein Bild), bei Serien mit Datensätzen. Label Studio prüft das Ergebnis
  (Ränder, Überlappungen, Platzhalter) und lässt die KI bei Bedarf selbst korrigieren. Die KI läuft über
  Home Assistant (`ai_task`), also mit dem dort eingerichteten Dienst.
- **Drucker-Dashboard:** Status, Band, Farben, Fehler, Warteschlange, Verlauf, erneut drucken. Was der Drucker nicht
  meldet, steht dort als „unbekannt“; nichts wird geschätzt.
- **REST-API** mit OpenAPI-Dokumentation, z. B. für Home Assistant. Direktlink zu einer Vorlage: `#/editor?vorlage=<id>`
- **Schutz vor Fehldrucken:** Bandprüfung vor dem Senden, Idempotenz (`request_id`) gegen Doppeldrucke, Validierung
  jedes Etiketts

| Vorlagenbibliothek | iPhone |
|---|---|
| <img src="docs/screenshots/templates.png" alt="Vorlagen" width="560"> | <img src="docs/screenshots/mobile.jpg" alt="iPhone" width="220"> |

## Voraussetzungen

- Brother PT-P900W / PT-P900Wc / PT-P950NW im Netzwerk (WLAN oder LAN), erreichbar auf TCP 9100
- SNMP v2c mit Community `public` (Standard ab Werk) für Status und Banderkennung. Ohne SNMP wird trotzdem gedruckt,
  die Bandinformationen stehen dann auf „unbekannt“.
- Docker (oder Python 3.10+ und Node 20+ für die Entwicklung)

## Schnellstart mit Docker

```bash
git clone https://github.com/SmileyTom/tommys-label-studio.git
cd tommys-label-studio
cp .env.example .env          # LS_PRINTER_HOST und LS_BIND_ADDR anpassen
docker compose up -d --build
```

Danach ist die App unter `http://<LS_BIND_ADDR>:8090/` erreichbar. Die Drucker-IP lässt sich auch später in der App
unter **Drucker** ändern. Daten (SQLite, hochgeladene Grafiken) liegen in `./data`.

> **Nur im lokalen Netz betreiben.** Die App hat standardmäßig keine Benutzerkonten. `LS_BIND_ADDR` auf eine private
> Adresse setzen und den Port am Router nicht freigeben. Optional schützt `LS_API_TOKEN` alle schreibenden Zugriffe.

## Betrieb hinter einem vorhandenen Apache

Wer schon einen Apache (z. B. in Docker) betreibt, braucht keinen zweiten Webserver. Apache liefert die gebaute
Oberfläche (`frontend/dist`) statisch aus und leitet `/labels/api/` an den API-Container weiter, der dafür keinen
veröffentlichten Port braucht. Beispielkonfiguration:
[`deploy/apache/labelstudio.conf`](deploy/apache/labelstudio.conf) und
[`deploy/apache/docker-compose.example.yml`](deploy/apache/docker-compose.example.yml).

```bash
cd frontend && npm ci && npm run build        # -> frontend/dist
docker build -t labelstudio:latest .          # API-Image
```

## Konfiguration

| Variable | Standard | Bedeutung |
|---|---|---|
| `LS_APP_NAME` | `Label Studio` | Anzeigename der Instanz (Seitenleiste, Browser-Titel, Name auf dem Home-Bildschirm). Nur per Konfiguration änderbar, nicht in der App |
| `LS_PRINTER_HOST` | leer | IP/Hostname des Druckers (auch in der App einstellbar) |
| `LS_HA_URL` / `LS_HA_TOKEN` (`_FILE`) / `LS_HA_PUBLIC_URL` | leer | Optionale Home-Assistant-Anbindung, siehe [docs/HOME_ASSISTANT.md](docs/HOME_ASSISTANT.md) |
| `LS_DATA_DIR` | `./data` | SQLite-Datenbank und Grafiken |
| `LS_API_TOKEN` | leer | Wenn gesetzt, brauchen schreibende Endpunkte `Authorization: Bearer <token>` oder `X-API-Key`. Die Web-UI fragt einmal danach. |
| `LS_AI_ENTITY` | automatisch | KI-Entität in Home Assistant (z. B. `ai_task.openai_ai_task`); ohne Angabe wird die erste passende genommen |
| `LS_ROOT_PATH` | leer | z. B. `/labels` hinter einem Reverse Proxy (für `/labels/api/docs`) |
| `LS_BIND_ADDR` / `LS_PORT` | `127.0.0.1` / `8090` | Nur docker-compose: Adresse und Port der Weboberfläche |
| `LS_DRY_RUN` | – | `1`: nicht drucken, Druckdaten nach `data/dryrun/` schreiben |

## Tastaturkürzel

| Kürzel | Aktion |
|---|---|
| `T` `I` `Q` `B` `R` `L` | Text, Symbol, QR-Code, Barcode, Rechteck, Linie einfügen |
| ⌘Z / ⇧⌘Z | Rückgängig / Wiederholen |
| ⌘C ⌘X ⌘V ⌘D | Kopieren, Ausschneiden, Einfügen, Duplizieren |
| ⌫ | Löschen |
| Pfeiltasten | 0,1 mm verschieben (mit ⇧: 1 mm) |
| ⌘+ / ⌘− / ⌘0 | Zoom / Einpassen |
| ⌘P / ⌘S | Drucken / Als Vorlage speichern |
| `K` | Etikett mit KI erstellen |
| Doppelklick auf Text | Text bearbeiten |
| ⇧ beim Ziehen | Seitenverhältnis halten, Linien waagerecht/senkrecht |
| Alt beim Ziehen | Hilfslinien kurz ausschalten |

## REST-API

Die interaktive Dokumentation liegt unter `/api/docs`.

```bash
# Status (unbekannte Werte sind null)
curl http://HOST:8090/api/printer/status

# Vorlage mit Werten drucken – die request_id verhindert Doppeldrucke
curl -X POST http://HOST:8090/api/print -H 'Content-Type: application/json' -d '{
  "template_id": "builtin-smarthome",
  "variables": {"name": "Shelly Plus 1PM", "raum": "Küche", "typ": "Schaltaktor",
                "ip": "192.168.1.151", "mac": "C4:5B:BE:12:34:56", "url": "http://192.168.1.151"},
  "request_id": "shelly-kueche-001"}'

# Seriendruck: ein Etikett pro Zeile
curl -X POST http://HOST:8090/api/print -H 'Content-Type: application/json' -d '{
  "template_id": "builtin-spice-minimal", "rows": [{"name": "Kurkuma"}, {"name": "Zimt"}]}'
```

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/api/printer/status[?refresh=true]` | Live-Status, Band, Farben, Fehler |
| POST | `/api/render/preview` · `/api/render/png` | Exakte Vorschau / 1-Bit-Druckbitmap |
| POST | `/api/render/adapt` | Etikett auf andere Bandbreite skalieren |
| POST | `/api/print` | Auftrag einreihen (`document` oder `template_id`, `variables` oder `rows`, `copies`, Schnittoptionen) |
| GET | `/api/jobs` · `/api/jobs/{id}` | Warteschlange und Verlauf |
| POST / DELETE | `/api/jobs/{id}/reprint` · `/api/jobs/{id}` | Erneut drucken / wartenden Auftrag abbrechen |
| GET POST PUT DELETE | `/api/templates[/{id}]` · `/api/templates/{id}/duplicate` | Vorlagen |
| POST | `/api/batch/parse-csv` | CSV einlesen (Trennzeichen und Kodierung automatisch) |
| GET POST DELETE | `/api/assets[/{id}]` | Grafiken und Logos |
| GET PUT | `/api/settings` | Drucker-Adresse, Standardoptionen |
| GET / POST | `/api/ha/devices` · `/api/ha/print` | Home-Assistant-Geräte lesen / Geräteetiketten drucken |
| GET / POST | `/api/ai/status` · `/api/ai/generate` | KI-Etikett aus Beschreibung (`{"prompt": "...", "tape": "12"}`) |

### Beispiel: Home Assistant

Ein HA-Skript mit Geräteauswahl übergibt den Druckauftrag über einen Text-Helfer, den Label Studio beobachtet. Das
funktioniert ohne YAML-Änderung, ohne HA-Neustart und mit einem Token ohne Adminrechte. Name, Raum, IP, MAC usw. holt
Label Studio selbst aus HA. Anleitung: [docs/HOME_ASSISTANT.md](docs/HOME_ASSISTANT.md).

## Druckverhalten

- **Vor dem Senden** wird jedes Etikett gerendert und geprüft: Länge 4 bis 1000 mm, Ränder, keine Punkte außerhalb des
  Druckbereichs, gültige Barcodes, keine fehlenden Platzhalter.
- **Bandprüfung:** Bei falscher Bandbreite wird nicht gesendet. Zusätzlich setzt der Auftrag das Brother-Flag
  `PI_WIDTH`, sodass auch der Drucker selbst eine falsche Kassette ablehnt.
- **Doppeldruckschutz:** Eine `request_id` druckt nie zweimal. Identische Aufträge innerhalb von 10 s werden
  zusammengeführt. Bricht ein Auftrag durch einen Neustart ab, wird er nicht automatisch wiederholt, sondern als
  „Unterbrochen“ markiert.
- **Warteschlange:** Es läuft immer nur ein Auftrag. Wartende Aufträge überstehen einen Neustart. Den Abschluss beobachtet
  die App per SNMP.
- Laut Brother-Doku gibt das Gerät mechanisch mindestens ca. 27 mm Band aus. Kürzere Etiketten werden in der App
  markiert.

## Entwicklung

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
LS_PRINTER_HOST=192.168.1.50 LS_DATA_DIR=../data .venv/bin/uvicorn app.main:app --port 8765
cd frontend && npm install && npm run dev        # http://localhost:5173, Proxy /api -> :8765
cd backend && .venv/bin/python -m pytest -q      # 125 Tests
```

Aufbau und Entscheidungen: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Protokoll- und Geräteerkenntnisse: [docs/HARDWARE_NOTES.md](docs/HARDWARE_NOTES.md).

## Lizenz

[MIT](LICENSE). Mitgelieferte Schriften stehen unter der SIL Open Font License, Material Symbols unter Apache 2.0.
Siehe [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
