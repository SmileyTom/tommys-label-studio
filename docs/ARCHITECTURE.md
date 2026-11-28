# Architektur

```
 Browser (Mac/iPad/iPhone)                     Docker
┌───────────────────────────┐   HTTPS   ┌──────────────────────────────┐
│ React + TypeScript (Vite) │──────────▶│ Apache (vorhanden)        │
│  Editor · Vorlagen ·      │  /labels/ │  statische UI  /labels/      │
│  Seriendruck · Drucker    │           │  ProxyPass     /labels/api/ ─┼──┐
└───────────────────────────┘           └──────────────────────────────┘  │
                                        ┌──────────────────────────────┐  │
                                        │ labelstudio-api (FastAPI)    │◀─┘
                                        │  api/routes   REST + OpenAPI │
                                        │  render/      Engine (Pillow)│
                                        │  jobs         Warteschlange  │
                                        │  printer/     Protokoll, SNMP│── TCP 9100 / UDP 161 ──▶ PT-P900W
                                        │  db           SQLite (WAL)   │
                                        └──────────────────────────────┘
```

## Module und Verantwortlichkeiten

| Modul | Aufgabe | Abhängigkeiten |
|---|---|---|
| `printer/protocol.py` | Brother-Rasterbefehle, Bandtabellen, PackBits, Bitmap → Rasterzeilen, Jobaufbau und Validierung. **Ohne I/O**, Byte für Byte getestet | keine (Pillow nur für Bitmaps) |
| `printer/status.py` | 32-Byte-Statusblock dekodieren, mit deutschen Fehlermeldungen. Unbekannte Werte → `None` | – |
| `printer/snmp.py` | Minimaler SNMP-v2c-GET-Client (BER) | stdlib |
| `printer/transport.py` | TCP-RAW-Versand mit Timeouts und verständlichen Fehlern, optionale Interface-Bindung | stdlib |
| `printer/service.py` | Fasst Status (SNMP + Port) zusammen und cacht ihn kurz, versendet Jobs (oder Dry-Run) | – |
| `render/model.py` | **Dokumentmodell** (Pydantic): Vertrag zwischen Editor, API, Vorlagen, Seriendruck und künftiger KI | – |
| `render/engine.py` | Deterministischer Renderer: Dokument → 1-Bit-Druckbitmap und Vorschau | Pillow, qrcode, python-barcode |
| `render/fonts.py` | Gebündelte Schriften (Variable Fonts), Icon-Font, Metriken | – |
| `jobs.py` | Persistente Druckwarteschlange, Idempotenz, Vorabprüfung, Abschlussbeobachtung | – |
| `integrations/homeassistant.py` | HA-WebSocket-Client (nur lesend), Zusammenführen doppelter Geräte über die MAC, Ableitung von IP/Link, Etikettenvariablen | websockets |
| `api/routes.py` | REST-Endpunkte, OpenAPI | FastAPI |
| `frontend/` | Editor (SVG-Interaktionsebene über der Server-Vorschau), Seiten, Zustand (zustand) | React, lucide-react |

Editor, Rendering-Engine und Druckeranbindung sind strikt getrennt. Der Editor kennt nur das Dokumentmodell,
die Engine kennt keinen Drucker, und das Protokollmodul kennt keine Etiketten, sondern nur Bitmaps.

## Wichtige Entscheidungen

**Eigene Protokollimplementierung statt Bibliothek.** Grundlage ist die Brother-Raster-Referenz v1.02 für die
P900-Serie, geprüft am echten Gerät. `nbuchwitz/ptouch` (LGPL) und `py-brotherlabel` (GPL-3) dienten als Gegenprobe.
Gründe: keine GPL-Abhängigkeit, volle Kontrolle über Validierung und Warteschlange, und `py-brotherlabel` setzt das
Bild 16 Pins anders. Ein Kalibrierdruck hat gezeigt, dass `py-brotherlabel` richtig liegt: Das Bild beginnt an dem Rand, den die Brother-Tabelle „right margin“ nennt (siehe HARDWARE_NOTES).

**Status per SNMP.** Über TCP 9100 beantwortet der PT-P900W `ESC i S` nicht, das Netzwerkdrucken ist einseitig
(Doku 5.6). Denselben 32-Byte-Block liefert die Brother-MIB unter `1.3.6.1.4.1.2435.3.3.9.1.6.1.0`.

**Eine Rendering-Engine, serverseitig.** Der Editor zeigt als Hintergrund die Vorschau, die das Backend aus den
tatsächlichen Druckpunkten erzeugt (ca. 20 ms pro Etikett). Darüber liegt eine SVG-Ebene nur für Auswahl, Ziehen und
Hilfslinien. So gibt es keine zweite Rendering-Engine im Browser, die abweichen könnte. Die Vorschau ist WYSIWYG im
Wortsinn, einschließlich Schwellwert, Rasterung und Beschnitt. Die Schriftdateien liegen im Repository und sind
dadurch reproduzierbar.

**Rendering mit 2× Supersampling.** Gezeichnet wird mit 720 dpi, danach Box-Downsampling auf 360 dpi (oder 360 × 720 im
Hochauflösungsmodus) und Schwellwert 50 %. QR-Codes, Barcodes und Grafiken werden am Ausgaberaster ausgerichtet,
damit Modulbreiten ganzzahlige Druckpunkte bleiben, was für die Scanbarkeit wichtig ist.

**Koordinatensystem in Millimetern** relativ zum physischen Etikett (inklusive Vorschubrand und nicht bedruckbarer
Bandkanten). Dadurch sind Dokumente unabhängig von der Auflösung, und die Vorschau zeigt die echte Geometrie.

**SQLite ohne ORM, Warteschlange als Thread.** Ein Drucker, ein Auftrag zur Zeit. Die einfache, persistente Lösung
ist robuster als ein externer Broker.

**Integration in den vorhandenen Apache.** Kein zweiter öffentlich erreichbarer Webserver: Apache liefert die
statische Oberfläche aus und leitet `/labels/api/` an den internen API-Container weiter (ohne Port-Mapping).

## Erweiterbarkeit (Phase 4)

**Home Assistant (umgesetzt).** `integrations/homeassistant.py` liest die Register per WebSocket und bildet Geräte auf
Platzhalter ab. Engine und Protokoll mussten dafür nicht geändert werden, ein Geräteetikett ist ein normaler
Seriendruck mit `rows`. Details: [HOME_ASSISTANT.md](HOME_ASSISTANT.md).

**KI-gestützte Etiketten.** Das Dokumentmodell ist ein kleines, validiertes JSON-Schema (Pydantic → JSON Schema).
Ein LLM kann daraus **editierbare Elemente** erzeugen statt Bilder. Geplanter Ablauf:
Prompt + Bandgeometrie (`/api/tapes`) + Schriften/Symbole (`/api/fonts`, `/api/icons`) + Beispielvorlagen →
`LabelDocument` → Validierung → Rendering mit `strict` + Warnungen (Überlauf, Randbereich) → Selbstkorrektur → Editor.
Mehrere einheitliche Etiketten ergeben sich als ein Dokument mit Platzhaltern plus `rows`.

## Tests

`backend/tests` (125 Tests):
- Protokoll: Befehlsbytes wie in den Beispielen der Doku, PackBits (Doku-Beispiel, Roundtrip, 71-Byte-Regel),
  Pin-Zuordnung je Bandbreite, Jobstruktur, Seitentypen, Validierung, **byte-identische Reproduktion des physisch
  bestätigten Phase-1-Jobs**
- Status/SNMP: echter Statusblock des Geräts, Fehlerbits, BER-Kodierung
- Rendering: Determinismus, Höhen je Band, Auto-Länge, Hochauflösung, Platzhalter, Aussparung, ganzzahlige QR-Module,
  Barcode-Validierung, Warnungen, alle 31 Vorlagen ohne Randverletzung
- API: Vorschau, Druck (Dry-Run), Duplikatschutz, Seriendruck, Vorlagen-CRUD, CSV, Grafiken, Token
