"""Built-in template library. Seeded once into SQLite; afterwards fully editable/duplicable/deletable.

Geometry cheat sheet (printable band across the tape, mm from the upper tape edge):
  6 mm: 0.71–5.23 · 9 mm: 0.78–8.26 · 12 mm: 0.71–11.29 · 18 mm: 0.78–17.29
  24 mm: 0.71–23.29 · 36 mm: 2.05–34.08
"""
from __future__ import annotations

import itertools

_ids = itertools.count(1)


def _id() -> str:
    return f"e{next(_ids)}"


def T(text, x, y, w, h, size=10, font="Inter", weight=400, align="left", **kw):
    return {"type": "text", "id": _id(), "text": text, "x": x, "y": y, "w": w, "h": h, "size_pt": size,
            "font": font, "weight": weight, "align": align, **kw}


def R(x, y, w, h, **kw):
    return {"type": "rect", "id": _id(), "x": x, "y": y, "w": w, "h": h, **kw}


def L(x, y, x2, y2, **kw):
    return {"type": "line", "id": _id(), "x": x, "y": y, "x2": x2, "y2": y2, **kw}


def I(icon, x, y, s, **kw):
    return {"type": "icon", "id": _id(), "icon": icon, "x": x, "y": y, "w": s, "h": s, **kw}


def Q(data, x, y, s, **kw):
    return {"type": "qr", "id": _id(), "data": data, "x": x, "y": y, "w": s, "h": s, **kw}


def B(data, x, y, w, h, **kw):
    return {"type": "barcode", "id": _id(), "data": data, "x": x, "y": y, "w": w, "h": h, **kw}


def doc(tape, elements, variables=None, length=None, margin=2.0):
    return {"version": 1, "tape": tape, "length_mm": length, "margin_mm": margin, "elements": elements,
            "variables": variables or {}}


def tpl(key, name, category, description, document, tags=()):
    return {"id": f"builtin-{key}", "name": name, "category": category, "description": description,
            "tags": list(tags), "document": document}


TEMPLATES = [
    # ---------------------------------------------------------------- Küche & Vorratsgläser
    tpl("jar-elegant", "Vorratsglas elegant", "Küche & Vorratsgläser",
        "Serifenschrift mit Doppelrahmen und Abfülldatum – für große Gläser (24 mm).",
        doc("24", [
            R(3, 1.6, 54, 20.8, style="double", stroke_mm=0.25, radius_mm=1.2),
            T("{{name}}", 6, 4.2, 48, 10, size=26, font="Playfair Display", italic=True, weight=500, align="center"),
            L(20, 15.4, 40, 15.4, stroke_mm=0.2),
            T("abgefüllt {{datum}}", 6, 16.2, 48, 4, size=7.5, font="Montserrat", weight=500, align="center",
              letter_spacing=0.12, uppercase=True),
        ], {"name": "Basilikum"}, length=60)),
    tpl("jar-modern", "Vorratsglas modern", "Küche & Vorratsgläser",
        "Symbol, kräftiger Name und Zusatzzeile – kompakt auf 12 mm.",
        doc("12", [
            I("grocery", 2.6, 2.2, 7.6),
            T("{{name}}", 11.6, 1.2, 34, 5.8, size=13, weight=700),
            T("{{info}}", 11.6, 6.9, 34, 3.6, size=7, weight=400),
        ], {"name": "Haferflocken", "info": "Vollkorn · 1 kg"})),
    tpl("jar-dates", "Haltbarkeit", "Küche & Vorratsgläser",
        "Inhalt mit Einfrier-/Abfülldatum und Haltbarkeit.",
        doc("12", [
            T("{{name}}", 2.5, 1.2, 36, 5.4, size=12, weight=700),
            T("{{datum}}  →  {{haltbar}}", 2.5, 6.8, 36, 3.8, size=7.5, font="JetBrains Mono"),
            I("ac_unit", 40, 2.4, 7.2),
        ], {"name": "Gemüsebrühe", "haltbar": "03/2027"})),

    # ---------------------------------------------------------------- Gewürze
    tpl("spice-minimal", "Gewürz minimalistisch", "Gewürze",
        "Gesperrte Großbuchstaben zwischen feinen Linien – ruhig und einheitlich.",
        doc("12", [
            L(2.5, 6, 7.5, 6, stroke_mm=0.2),
            T("{{name}}", 8.5, 2, 31, 8, size=10, font="Montserrat", weight=500, align="center",
              letter_spacing=0.25, uppercase=True),
            L(40.5, 6, 45.5, 6, stroke_mm=0.2),
        ], {"name": "Kurkuma"}, length=48)),
    tpl("spice-script", "Gewürz handschriftlich", "Gewürze",
        "Handschriftlicher Name mit kleiner Herkunftszeile.",
        doc("12", [
            T("{{name}}", 2.5, 0.9, 30, 7.2, size=20, font="Caveat", weight=600, align="center"),
            T("{{herkunft}}", 2.5, 8, 30, 3, size=5.5, font="Lora", italic=True, align="center"),
        ], {"name": "Paprika edelsüß", "herkunft": "Ungarn"}, length=36)),
    tpl("spice-lid", "Gewürzdeckel rund", "Gewürze",
        "Kurzes Kürzel für Deckel (9 mm).",
        doc("9", [
            T("{{kuerzel}}", 2, 1.1, 14, 6.8, size=14, font="Bebas Neue", align="center", letter_spacing=0.05),
        ], {"kuerzel": "ZIMT"}, length=18)),

    # ---------------------------------------------------------------- Garten & Pflanzen
    tpl("plant", "Pflanzenstecker", "Garten & Pflanzen",
        "Deutscher Name, botanischer Name kursiv, Pflanzensymbol.",
        doc("12", [
            I("potted_plant", 2.4, 2.2, 7.6),
            T("{{name}}", 11.4, 1.1, 38, 5.6, size=12, weight=650),
            T("{{botanisch}}", 11.4, 6.7, 38, 4, size=7.5, font="Lora", italic=True),
        ], {"name": "Rosmarin", "botanisch": "Salvia rosmarinus"})),
    tpl("seed", "Aussaat", "Garten & Pflanzen",
        "Sorte, Aussaatdatum und Hinweis (18 mm).",
        doc("18", [
            I("eco", 2.5, 3.2, 11),
            T("{{sorte}}", 15, 1.6, 40, 7.6, size=16, font="Montserrat", weight=700),
            T("Gesät {{datum}}", 15, 9.4, 40, 3.6, size=7.5, weight=500),
            T("{{hinweis}}", 15, 13, 40, 3.4, size=7, italic=True),
        ], {"sorte": "Tomate Ochsenherz", "hinweis": "sonnig · regelmäßig gießen"})),

    # ---------------------------------------------------------------- Werkstatt
    tpl("drawer", "Schubladen-Etikett", "Werkstatt",
        "Gefüllter Block mit ausgespartem Symbol, kräftige Schmalschrift.",
        doc("12", [
            R(2, 0.71, 10.6, 10.58, fill=True),
            I("hardware", 3.1, 2, 8.4, color="paper", filled=True),
            T("{{inhalt}}", 14, 1, 40, 6.4, size=15, font="Oswald", weight=600, uppercase=True),
            T("{{detail}}", 14, 7.4, 40, 3.4, size=7, font="JetBrains Mono"),
        ], {"inhalt": "Schrauben", "detail": "M4 × 20 · verzinkt"})),
    tpl("parts-bin", "Sortimentskasten", "Werkstatt",
        "Sehr kompakt für kleine Fächer (9 mm).",
        doc("9", [
            T("{{inhalt}}", 2, 0.9, 22, 7.2, size=11, font="Oswald", weight=500, align="center"),
        ], {"inhalt": "M3 Muttern"}, length=26)),

    # ---------------------------------------------------------------- Werkzeug
    tpl("tool-owner", "Werkzeug-Eigentum", "Werkzeug",
        "Eigentumsetikett mit Telefonnummer.",
        doc("9", [
            I("handyman", 2, 1.3, 6.2),
            T("{{name}}", 9.2, 0.85, 30, 4.2, size=9, weight=700),
            T("{{telefon}}", 9.2, 4.9, 30, 3.2, size=6.5, font="JetBrains Mono"),
        ], {"name": "Eigentum M. Muster", "telefon": "0170 1234567"})),
    tpl("tool-size", "Werkzeuggröße", "Werkzeug",
        "Große Größenangabe für Schlüssel, Bits, Bohrer.",
        doc("12", [
            R(2, 1.2, 22, 9.6, radius_mm=4.8, stroke_mm=0.35),
            T("{{groesse}}", 3, 1.6, 20, 8.8, size=18, font="Oswald", weight=600, align="center"),
        ], {"groesse": "13 mm"}, length=26)),

    # ---------------------------------------------------------------- Elektrik
    tpl("circuit", "Stromkreis", "Elektrik",
        "Blitz-Symbol, Stromkreisnummer und Absicherung.",
        doc("12", [
            I("bolt", 2.3, 2.1, 7.8, filled=True),
            T("{{kreis}}", 11, 1.1, 36, 5.6, size=12, weight=700),
            T("{{raum}} · {{absicherung}}", 11, 6.8, 36, 3.8, size=7, weight=500),
        ], {"kreis": "Stromkreis 3", "raum": "Küche", "absicherung": "B16"})),
    tpl("socket", "Steckdose", "Elektrik",
        "Kurzbezeichnung für Steckdosen und Schalter (6 mm).",
        doc("6", [
            T("{{bezeichnung}}", 2, 0.75, 20, 4.4, size=8, weight=600, align="center"),
        ], {"bezeichnung": "F3 · Küche"}, length=24)),

    # ---------------------------------------------------------------- Sicherungskasten
    tpl("fuse", "Sicherung", "Sicherungskasten",
        "Nummer im gefüllten Kästchen, Verbraucher daneben – passt unter Leitungsschutzschalter (9 mm).",
        doc("9", [
            R(2, 0.78, 8, 7.48, fill=True, radius_mm=0.8),
            T("{{nr}}", 2.3, 1, 7.4, 7, size=12, font="Oswald", weight=600, align="center", color="paper"),
            T("{{verbraucher}}", 11.5, 0.9, 30, 7.2, size=9, weight=600),
        ], {"nr": "F3", "verbraucher": "Küche Herd"})),
    tpl("fuse-strip", "Sicherungsleiste (4 Felder)", "Sicherungskasten",
        "Vier gleich breite Felder à 18 mm (Teilungseinheit) für eine Hutschienenreihe.",
        doc("12", [
            T("{{f1}}", 2.5, 1.2, 16, 9.6, size=8, weight=600, align="center"),
            L(19.5, 1.8, 19.5, 10.2, stroke_mm=0.25),
            T("{{f2}}", 20.5, 1.2, 16, 9.6, size=8, weight=600, align="center"),
            L(37.5, 1.8, 37.5, 10.2, stroke_mm=0.25),
            T("{{f3}}", 38.5, 1.2, 16, 9.6, size=8, weight=600, align="center"),
            L(55.5, 1.8, 55.5, 10.2, stroke_mm=0.25),
            T("{{f4}}", 56.5, 1.2, 16, 9.6, size=8, weight=600, align="center"),
        ], {"f1": "FI 1\nBad", "f2": "Licht\nEG", "f3": "Küche\nHerd", "f4": "Garage"}, length=75)),

    # ---------------------------------------------------------------- Netzwerk & IT
    tpl("netdev", "Netzwerkgerät mit QR", "Netzwerk & IT",
        "Gerätename, IP-Adresse und QR-Code zur Verwaltungsoberfläche.",
        doc("12", [
            I("router", 2.4, 2.2, 7.6, filled=True),
            T("{{name}}", 11.2, 1.0, 31, 5.6, size=11, weight=700),
            T("{{ip}}", 11.2, 6.6, 31, 3.9, size=7, font="JetBrains Mono"),
            Q("{{url}}", 44, 1.4, 9.2),
        ], {"name": "Access Point Büro", "ip": "192.168.1.20", "url": "https://192.168.1.20"})),
    tpl("patch", "Patchpanel-Port", "Netzwerk & IT",
        "Port → Ziel, Monospace (9 mm).",
        doc("9", [
            T("{{port}} → {{ziel}}", 2, 0.9, 30, 7.2, size=9, font="JetBrains Mono", weight=600, align="center"),
        ], {"port": "P12", "ziel": "SW1/24"}, length=34)),
    tpl("server", "Server / Rack-Gerät", "Netzwerk & IT",
        "Hostname, IP, MAC und Barcode der Seriennummer (24 mm).",
        doc("24", [
            T("{{hostname}}", 3, 1.4, 44, 7, size=16, weight=700),
            T("IP   {{ip}}\nMAC  {{mac}}", 3, 8.8, 44, 7, size=7.5, font="JetBrains Mono", line_height=1.3,
              valign="top"),
            B("{{seriennummer}}", 3, 16.2, 44, 6.6, show_text=True),
            Q("{{url}}", 50, 3.2, 17),
        ], {"hostname": "nas-01", "ip": "192.168.1.10", "mac": "00:11:32:AA:BB:CC", "seriennummer": "SN2026001",
            "url": "https://192.168.1.10:5001"})),

    # ---------------------------------------------------------------- Smart Home
    tpl("smarthome", "Smart-Home-Gerät", "Smart Home",
        "Name, Raum, Typ, IP, MAC und QR-Link – ideal für Home-Assistant-Automationen (24 mm).",
        doc("24", [
            T("{{name}}", 3, 1.3, 46, 6.6, size=14, weight=700),
            T("{{raum}} · {{typ}}", 3, 8, 46, 4, size=8, weight=500),
            T("IP   {{ip}}\nMAC  {{mac}}", 3, 13, 46, 8.6, size=7, font="JetBrains Mono", line_height=1.35,
              valign="top"),
            Q("{{url}}", 51, 2.6, 18.8),
        ], {"name": "Shelly Plus 1PM", "raum": "Wohnzimmer", "typ": "Schaltaktor", "ip": "192.168.1.151",
            "mac": "C4:5B:BE:12:34:56", "url": "http://192.168.1.151"})),
    tpl("smarthome-mini", "Smart-Home kompakt", "Smart Home",
        "Gerät und Raum auf 12 mm, mit Symbol.",
        doc("12", [
            I("home_iot_device", 2.4, 2.2, 7.6),
            T("{{name}}", 11.2, 1.0, 36, 5.6, size=11, weight=700),
            T("{{raum}} · {{ip}}", 11.2, 6.6, 36, 3.9, size=7, weight=500),
        ], {"name": "Shelly Dimmer 2", "raum": "Flur", "ip": "192.168.1.162"})),

    tpl("ha-device", "Home-Assistant-Gerät", "Smart Home",
        "Für den Gerätedruck aus Home Assistant: Name, Raum · Typ, IP · MAC und QR-Code zur Geräteverwaltung (12 mm).",
        doc("12", [
            T("{{name}}", 2.2, 0.9, 40, 4.6, size=10, weight=700),
            T("{{raum}} · {{typ}}", 2.2, 5.4, 40, 2.9, size=6, weight=500),
            T("{{ip}}  {{mac}}", 2.2, 8.2, 40, 2.8, size=5.5, font="JetBrains Mono"),
            Q("{{url}}", 43.4, 1.25, 9.9, ecc="L"),
        ], {"name": "Shelly Plus 1PM", "raum": "Wohnzimmer", "typ": "Shelly Plus 1PM", "ip": "192.168.1.151",
            "mac": "C4:5B:BE:12:34:56", "url": "http://192.168.1.151"})),

    # ---------------------------------------------------------------- Kabelbeschriftungen
    tpl("cable-flag", "Kabelfahne", "Kabelbeschriftungen",
        "Text an beiden Enden, Mitte wird um das Kabel gelegt (Wickelbereich 20 mm).",
        doc("12", [
            T("{{text}}", 2.5, 1, 24, 10, size=9, weight=700, align="center"),
            L(28, 1.2, 28, 10.8, stroke_mm=0.15, style="dotted"),
            L(48, 1.2, 48, 10.8, stroke_mm=0.15, style="dotted"),
            T("{{text}}", 49.5, 1, 24, 10, size=9, weight=700, align="center"),
        ], {"text": "HDMI\nTV → AVR"}, length=76)),
    tpl("cable-wrap", "Kabel-Wickel", "Kabelbeschriftungen",
        "Wiederholter Text – von jeder Seite lesbar (6 mm).",
        doc("6", [
            T("{{text}}", 2, 0.75, 14, 4.5, size=7, weight=600, align="center"),
            T("{{text}}", 17, 0.75, 14, 4.5, size=7, weight=600, align="center"),
            T("{{text}}", 32, 0.75, 14, 4.5, size=7, weight=600, align="center"),
        ], {"text": "USB-C"}, length=48)),

    # ---------------------------------------------------------------- Ordner & Dokumente
    tpl("binder", "Ordnerrücken", "Ordner & Dokumente",
        "Großer Titel, Jahr und Kategorie (36 mm).",
        doc("36", [
            T("{{kategorie}}", 4, 3, 90, 5, size=9, font="Montserrat", weight=600, letter_spacing=0.2, uppercase=True),
            T("{{titel}}", 4, 8.4, 90, 17, size=40, font="Montserrat", weight=800),
            L(4, 27, 30, 27, stroke_mm=0.5),
            T("{{jahr}}", 4, 28.2, 40, 5.2, size=12, font="Montserrat", weight=500),
        ], {"kategorie": "Finanzen", "titel": "Steuern", "jahr": "2026"}, length=100)),
    tpl("folder", "Dokumentenmappe", "Ordner & Dokumente",
        "Titel mit Untertitel (18 mm).",
        doc("18", [
            T("{{titel}}", 3, 1.6, 60, 9, size=18, font="Lora", weight=600),
            T("{{untertitel}}", 3, 11, 60, 5, size=8.5, font="Lora", italic=True),
        ], {"titel": "Versicherungen", "untertitel": "Haus · Auto · Haftpflicht"})),

    # ---------------------------------------------------------------- Haushalt
    tpl("box", "Aufbewahrungsbox", "Haushalt",
        "Symbol, Name und Inhaltsliste (18 mm).",
        doc("18", [
            I("inventory_2", 2.5, 3.2, 11),
            T("{{name}}", 15.5, 1.4, 50, 8, size=16, weight=700),
            T("{{inhalt}}", 15.5, 9.6, 50, 7, size=7.5, valign="top"),
        ], {"name": "Weihnachtsdeko", "inhalt": "Lichterketten · Kugeln · Sterne"})),
    tpl("name", "Name / Eigentum", "Haushalt",
        "Schlichtes Namensetikett mit abgerundetem Rahmen.",
        doc("12", [
            R(2.2, 1.3, 36, 9.4, radius_mm=4.7, stroke_mm=0.3),
            T("{{name}}", 4, 1.6, 32.4, 8.8, size=12, font="Montserrat", weight=600, align="center"),
        ], {"name": "Familie Muster"}, length=40.5)),

    # ---------------------------------------------------------------- Inventarisierung
    tpl("inventory", "Inventaretikett", "Inventarisierung",
        "Inventarnummer als Barcode (Code 128) mit Klartext.",
        doc("12", [
            T("INVENTAR", 2.5, 1.0, 12, 3, size=5.5, font="Montserrat", weight=700, letter_spacing=0.15,
              align="left", fit="shrink"),
            T("{{nr}}", 2.5, 4.2, 12, 6.8, size=9, font="JetBrains Mono", weight=600),
            B("{{nr}}", 15.5, 1.2, 30, 9.6, show_text=False),
        ], {"nr": "INV-0042"})),
    tpl("asset", "Asset-Tag", "Inventarisierung",
        "Eigentümer, Inventarnummer als Barcode und QR (24 mm).",
        doc("24", [
            T("Eigentum von {{eigentuemer}}", 3, 1.3, 46, 4.6, size=8, weight=600),
            B("{{nr}}", 3, 6.4, 46, 12, show_text=True),
            T("{{beschreibung}}", 3, 18.8, 46, 4, size=6.5),
            Q("{{url}}", 51.5, 3, 18),
        ], {"eigentuemer": "Familie Muster", "nr": "INV-0042", "beschreibung": "MacBook Pro 14\"",
            "url": "https://inventar.local/INV-0042"})),

    # ---------------------------------------------------------------- QR-Code-Etiketten
    tpl("qr-text", "QR mit Text", "QR-Code-Etiketten",
        "QR-Code links, zweizeiliger Text rechts.",
        doc("12", [
            Q("{{url}}", 2.4, 1.4, 9.2),
            T("{{titel}}", 13, 1.0, 34, 5.6, size=10, weight=700),
            T("{{text}}", 13, 6.6, 34, 3.9, size=6.5),
        ], {"url": "https://example.com", "titel": "Anleitung", "text": "Scannen für Details"})),
    tpl("wifi", "WLAN-Gastzugang", "QR-Code-Etiketten",
        "QR-Code verbindet Smartphones direkt mit dem WLAN (24 mm).",
        doc("24", [
            Q("WIFI:T:WPA;S:{{ssid}};P:{{passwort}};;", 3, 2.2, 19.6),
            I("wifi", 25, 2.2, 6.4),
            T("{{ssid}}", 33, 2.0, 36, 6.6, size=12, weight=700),
            T("Passwort", 25, 10, 44, 3.4, size=6.5, font="Montserrat", weight=600, letter_spacing=0.12,
              uppercase=True),
            T("{{passwort}}", 25, 13.6, 44, 7.4, size=10, font="JetBrains Mono", weight=500),
        ], {"ssid": "Gaeste-WLAN", "passwort": "Willkommen2026"})),
]
