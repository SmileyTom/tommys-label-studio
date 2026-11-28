# Home Assistant

Label Studio kann Etiketten für Geräte aus Home Assistant erstellen: Name, Raum, Typ, IP-Adresse, MAC-Adresse und ein
QR-Code zur Geräteverwaltung. Es gibt zwei Wege:

1. **In Label Studio:** Seite **Geräte**. Geräte suchen, filtern, auswählen, Vorschau prüfen, drucken.
2. **Aus Home Assistant heraus:** Ein Skript mit Geräteauswahl übergibt den Auftrag über einen Text-Helfer (siehe unten).

Label Studio liest dabei nur aus Home Assistant (Geräte-, Raum-, Etagen- und Entitätsregister sowie Zustände). Die einzige
Schreibaktion ist eine Benachrichtigung, wenn ein aus HA angestoßener Druck fehlschlägt.

## Einrichtung

1. In Home Assistant ein langlebiges Zugriffstoken erstellen: **Profil → Sicherheit → Langlebige Zugangstoken**.
   Empfehlung: einen eigenen Benutzer „Label Studio“ **ohne** Administratorrechte anlegen und dessen Token verwenden.
2. Label Studio konfigurieren (Umgebungsvariablen) und neu starten:

| Variable | Beispiel | Bedeutung |
|---|---|---|
| `LS_HA_TRIGGER_ENTITY` | `input_text.label_studio_druckauftrag` | optional: Helfer, über den HA-Skripte Druckaufträge übergeben (`LS_HA_LISTEN=0` schaltet das ab) |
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

Label Studio hält eine WebSocket-Verbindung zu Home Assistant und beobachtet einen **Text-Helfer**
(Standard: `input_text.label_studio_druckauftrag`). Ein Skript schreibt den Druckauftrag hinein, Label Studio
druckt. Das hat mehrere Vorteile:

- Es funktioniert mit einem Token **ohne Administratorrechte**, denn das Beobachten einer Entität ist auch normalen
  Benutzern erlaubt. Eigene Ereignisse abonnieren dürfen dagegen nur Administratoren.
- Keine YAML-Änderung und kein Neustart von Home Assistant nötig.
- Home Assistant muss Label Studio nicht erreichen können. Die Verbindung geht von Label Studio aus.
- Jede Änderung trägt eine eindeutige Kontext-ID. Sie dient als Idempotenzschlüssel, ein Auftrag wird also nie
  doppelt gedruckt. Der beim Start vorhandene Wert löst nie einen Druck aus.
- Fehler (Gerät unbekannt, falsches Band, Drucker aus …) erscheinen als HA-Benachrichtigung
  „Etikettendruck fehlgeschlagen“.

### 1. Helfer anlegen

**Einstellungen → Geräte & Dienste → Helfer → Helfer erstellen → Text**: Name `Label Studio Druckauftrag`,
maximale Länge **255**. Ein anderer Entitätsname ist über `LS_HA_TRIGGER_ENTITY` einstellbar.

### 2. Skript anlegen

In **Einstellungen → Automationen & Szenen → Skripte**, „In YAML bearbeiten“:

```yaml
alias: Etikett für Gerät drucken
description: Druckt über Label Studio ein Geräteetikett. Bis zu 4 Geräte pro Aufruf.
icon: mdi:label-outline
mode: queued
fields:
  geraete:
    name: Gerät(e)
    description: Ein oder mehrere Geräte (max. 4)
    required: true
    selector:
      device:
        multiple: true
  vorlage:
    name: Vorlage
    default: builtin-ha-device
    selector:
      select:
        mode: dropdown
        options:
          - {label: "Home-Assistant-Gerät (12 mm, mit QR)", value: builtin-ha-device}
          - {label: "Smart-Home kompakt (12 mm)", value: builtin-smarthome-mini}
          - {label: "Netzwerkgerät mit QR (12 mm)", value: builtin-netdev}
          - {label: "Smart-Home-Gerät (24 mm)", value: builtin-smarthome}
  exemplare:
    name: Exemplare
    default: 1
    selector:
      number: {min: 1, max: 10, mode: box}
sequence:
  - alias: Druckauftrag an Label Studio übergeben
    action: input_text.set_value
    target:
      entity_id: input_text.label_studio_druckauftrag
    data:
      value: >-
        {{ {'device_ids': ([geraete] if geraete is string else geraete)[:4],
            'template_id': vorlage | default('builtin-ha-device'),
            'copies': exemplare | default(1) | int,
            't': now().timestamp() | round(3) | string} | to_json }}
```

Der Zeitstempel `t` sorgt dafür, dass sich der Wert bei jedem Lauf ändert. Mit 4 Geräten bleibt der Auftrag unter
der Grenze von 255 Zeichen, die ein Text-Helfer hat. Für mehr Geräte die Seite **Geräte** in Label Studio
oder die REST-API verwenden.

Format des Helferwerts: JSON mit `device_ids` (Liste), optional `template_id`, `copies`, `overrides` und `request_id`.
Eine einzelne Geräte-ID ohne JSON funktioniert auch.

### Alternative: REST

Wer lieber per HTTP auslöst (z. B. aus anderen Systemen), nutzt `POST /api/ha/print`. In Home Assistant geht das per
`rest_command` (YAML-Integration in `configuration.yaml`, danach `rest_command.reload`):

```yaml
rest_command:
  label_studio_print_device:
    url: "http://LABEL-STUDIO-HOST:8090/api/ha/print"
    method: POST
    content_type: "application/json"
    payload: '{"device_ids": {{ device_ids | to_json }}, "request_id": "{{ request_id }}"}'
```

## Label Studio als Dashboard in Home Assistant

**Einstellungen → Dashboards → Dashboard hinzufügen → Webseite** und die Adresse von Label Studio eintragen. Die ganze
App läuft dann im HA-Menü, auch in der Companion-App auf iPhone und iPad.

Voraussetzung: Label Studio muss die Einbettung erlauben. Läuft es hinter einem Webserver, der global
`X-Frame-Options: SAMEORIGIN` setzt, für den Pfad von Label Studio eine Ausnahme einrichten, die nur die HA-Adressen
zulässt (`Content-Security-Policy: frame-ancestors …`, Vorlage in `deploy/apache/labelstudio.conf`). Ohne diese
Ausnahme meldet der Browser „… hat die Verbindung abgelehnt“.

Hinweis: Das Dashboard zeigt Label Studio nur, wenn das Gerät Label Studio selbst erreicht. Liegt Label Studio nur im
lokalen Netz, funktioniert es unterwegs auch dann nicht, wenn Home Assistant von außen erreichbar ist.

## API

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/api/ha/status` | Eingerichtet? Verbunden? HA-Version, Anzahl Geräte |
| GET | `/api/ha/devices[?refresh=true]` | Alle Geräte mit Etikettenfeldern (`variables`); 60 s zwischengespeichert |
| GET | `/api/ha/devices/{id}` | Ein Gerät (auch über die ID eines zusammengeführten Duplikats) |
| POST | `/api/ha/print` | `{"device_ids": [...], "template_id": "...", "copies": 1, "overrides": {}, "request_id": "..."}` |
