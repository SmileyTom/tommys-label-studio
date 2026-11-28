# Home Assistant

Label Studio kann Etiketten für Geräte aus Home Assistant erstellen: Name, Raum, Typ, IP-Adresse, MAC-Adresse und ein
QR-Code zur Geräteverwaltung. Es gibt zwei Wege:

1. **In Label Studio:** Seite **Geräte**. Geräte suchen, filtern, auswählen, Vorschau prüfen, drucken.
2. **Aus Home Assistant heraus:** Ein Skript oder eine Automation ruft `POST /api/ha/print` mit der Geräte-ID auf.

Label Studio greift dabei **nur lesend** auf Home Assistant zu (Geräte-, Raum-, Etagen- und Entitätsregister sowie Zustände).

## Einrichtung

1. In Home Assistant ein langlebiges Zugriffstoken erstellen: **Profil → Sicherheit → Langlebige Zugangstoken**.
   Empfehlung: einen eigenen Benutzer „Label Studio“ **ohne** Administratorrechte anlegen und dessen Token verwenden.
2. Label Studio konfigurieren (Umgebungsvariablen) und neu starten:

| Variable | Beispiel | Bedeutung |
|---|---|---|
| `LS_HA_URL` | `http://homeassistant.local:8123` | Adresse, unter der Label Studio Home Assistant erreicht |
| `LS_HA_TOKEN` oder `LS_HA_TOKEN_FILE` | `/run/secrets/ha_token` | Token direkt oder als Datei (empfohlen, z. B. Docker-Secret oder Bind-Mount) |
| `LS_HA_PUBLIC_URL` | `https://ha.example.org` | optional: Basis-URL für Links zur HA-Geräteseite auf Etiketten |

Das Token wird nie an die Weboberfläche ausgeliefert und lässt sich dort nicht ändern.

## Woher die Werte kommen

| Platzhalter | Quelle |
|---|---|
| `{{name}}` | Eigener Gerätename aus HA, sonst der Name der Integration |
| `{{raum}}` / `{{etage}}` | Bereich bzw. Etage des Geräts |
| `{{typ}}`, `{{modell}}`, `{{hersteller}}`, `{{modell_id}}` | Geräteregister |
| `{{mac}}` | Verbindungen des Geräts |
| `{{ip}}`, `{{hostname}}` | Router-basierter `device_tracker` (z. B. UniFi), sonst die Adresse der Konfigurations-URL |
| `{{url}}` | Eigene Weboberfläche des Geräts (Konfigurations-URL), sonst die HA-Geräteseite |
| `{{ha_url}}` | HA-Geräteseite (`/config/devices/device/<id>`) |
| `{{firmware}}`, `{{seriennummer}}`, `{{geraete_id}}` | Geräteregister |

Besonderheiten:
- Die UniFi-Integration legt für jeden verfolgten Client einen **zweiten Geräteeintrag** an (z. B. einen Shelly doppelt).
  Einträge mit derselben MAC-Adresse werden zusammengeführt; der Eintrag der eigentlichen Geräte-Integration hat Vorrang.
- Zeigt eine Konfigurations-URL auf eine Adresse, die mehrere Geräte teilen (etwa den UniFi-Controller), wird sie
  weder als IP noch als Link verwendet.
- Unbekannte Werte bleiben leer, es wird nichts geschätzt.

Passende Vorlagen: **Home-Assistant-Gerät** (12 mm, mit QR-Code), **Smart-Home-Gerät** (24 mm),
**Smart-Home kompakt** (12 mm). Eigene Vorlagen funktionieren genauso, solange sie die Platzhalter oben verwenden.

## Drucken aus Home Assistant

`rest_command` ist eine reine YAML-Integration. Den Eintrag in `configuration.yaml` aufnehmen (vorher sichern),
danach unter **Entwicklerwerkzeuge/Tools → YAML** die Konfiguration prüfen und Home Assistant neu starten:

```yaml
rest_command:
  label_studio_print_device:
    url: "http://LABEL-STUDIO-HOST:8090/api/ha/print"
    method: POST
    content_type: "application/json"
    timeout: 20
    payload: >
      {"device_ids": {{ device_ids | to_json }},
       "template_id": "{{ template_id | default('builtin-ha-device') }}",
       "copies": {{ copies | default(1) | int }},
       "request_id": "{{ request_id }}"}
```

Ein Skript mit Geräteauswahl (in **Einstellungen → Automationen & Szenen → Skripte**, „In YAML bearbeiten“):

```yaml
alias: Etikett für Gerät drucken
description: Druckt ein Geräteetikett über Label Studio
icon: mdi:label-outline
mode: queued
fields:
  device:
    name: Gerät
    required: true
    selector:
      device: {}
  copies:
    name: Exemplare
    default: 1
    selector:
      number: {min: 1, max: 10, mode: box}
sequence:
  - action: rest_command.label_studio_print_device
    data:
      device_ids: ["{{ device }}"]
      copies: "{{ copies }}"
      request_id: "ha-{{ device }}-{{ now().timestamp() | int }}"
    response_variable: result
  - if:
      - condition: template
        value_template: "{{ result.status != 202 }}"
    then:
      - action: persistent_notification.create
        data:
          title: Etikettendruck fehlgeschlagen
          message: "{{ result.content.detail.message | default(result.content) }}"
```

Das Skript erscheint als Aktion „Etikett für Gerät drucken“. Ein Gerät auswählen, ausführen, und das Etikett kommt
aus dem Drucker. Die `request_id` sorgt dafür, dass ein versehentlich doppelt ausgelöster Aufruf nicht zweimal druckt.

Ist in Label Studio `LS_API_TOKEN` gesetzt, im `rest_command` zusätzlich den Header ergänzen:

```yaml
    headers:
      Authorization: !secret label_studio_token
```

(mit `label_studio_token: "Bearer <token>"` in `secrets.yaml`).

## API

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/api/ha/status` | Eingerichtet? Verbunden? HA-Version, Anzahl Geräte |
| GET | `/api/ha/devices[?refresh=true]` | Alle Geräte mit Etikettenfeldern (`variables`); 60 s zwischengespeichert |
| GET | `/api/ha/devices/{id}` | Ein Gerät (auch über die ID eines zusammengeführten Duplikats) |
| POST | `/api/ha/print` | `{"device_ids": [...], "template_id": "...", "copies": 1, "overrides": {}, "request_id": "..."}` |
