"""AI-assisted label design: natural-language description -> editable LabelDocument (+ batch rows).

The model never produces pixels. It returns the same JSON document the editor uses, which is then
sanitised (fonts, icons, geometry), test-rendered and – if it violates the printable area – sent back
once with the concrete error for self-correction.

Backend: Home Assistant `ai_task.generate_data` (uses whatever AI integration the user configured in HA).
"""
from __future__ import annotations

import difflib
import logging
import math
import json
import re
from dataclasses import dataclass, field

from ..printer import protocol
from ..render import engine, fonts
from ..render.model import LabelDocument
from ..templates_seed import TEMPLATES

ICON_HINTS = [
    "router", "wifi", "lan", "dns", "storage", "memory", "devices", "smartphone", "computer", "tv", "speaker",
    "home_iot_device", "lightbulb", "power", "bolt", "electrical_services", "outlet", "thermostat", "sensors",
    "videocam", "lock", "key", "home", "garage", "meeting_room", "bed", "bathtub", "kitchen", "coffee", "restaurant",
    "grocery", "egg", "nutrition", "spa", "eco", "potted_plant", "yard", "water_drop", "local_florist", "grass",
    "sunny", "ac_unit", "local_fire_department", "build", "handyman", "hardware", "construction", "plumbing",
    "settings", "inventory_2", "folder", "description", "receipt_long", "savings", "event", "schedule", "star",
    "favorite", "warning", "info", "check_circle", "recycling", "delete", "pets", "medication", "cable", "usb",
    "settings_ethernet", "qr_code_2", "label", "bookmark", "location_on", "mail", "call", "liquor", "cookie",
    "bakery_dining", "rice_bowl", "local_cafe", "emoji_food_beverage", "soup_kitchen", "skillet", "blender",
]


log = logging.getLogger("labelstudio.ai")


class AIError(Exception):
    pass


@dataclass
class AIResult:
    name: str
    document: LabelDocument
    rows: list[dict[str, str]]
    warnings: list[str] = field(default_factory=list)
    attempts: int = 1
    fixes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- prompt

def _examples(tape_key: str) -> list[dict]:
    same = [t for t in TEMPLATES if t["document"]["tape"] == tape_key]
    pick = (same or TEMPLATES)[:2]
    return [{"name": t["name"], "document": t["document"]} for t in pick]


def build_instructions(prompt: str, tape: protocol.TapeSpec, correction: str | None = None) -> str:
    top = round(tape.offset_dots / protocol.DPI * 25.4, 2)
    bottom = round(top + tape.print_mm, 2)
    phys = round(tape.width_dots / protocol.DPI * 25.4, 2)
    font_lines = "\n".join(f"- {f.name} ({f.category}, Stärke {f.weights[0]}–{f.weights[1]}"
                           f"{', kursiv möglich' if f.italic_file else ''})" for f in fonts.FAMILIES.values())
    examples = json.dumps(_examples(tape.key), ensure_ascii=False)
    max_lines = 1 if tape.print_mm < 5 else 2 if tape.print_mm < 8 else 3 if tape.print_mm < 15 else 4 if tape.print_mm < 20 else 5
    text = f"""Du bist Gestalter für Etiketten auf einem Brother-P-touch-Beschriftungsband ({tape.label}).
Erzeuge ein schönes, gut lesbares, druckbares Etikett als JSON-Dokument (keine Bilder, nur Elemente).

AUFGABE DES NUTZERS:
\"\"\"{prompt.strip()}\"\"\"

GEOMETRIE (alle Maße in mm):
- Band {tape.label}: physisch {phys} mm breit. Bedruckbar ist nur y = {top} bis {bottom} (Höhe {round(tape.print_mm, 2)} mm).
  Jedes Element muss vollständig in diesem Bereich liegen.
- x = 0 ist die Schnittkante links. Der unbedruckte Vorschubrand margin_mm (Standard 2) liegt links und rechts;
  das erste Element beginnt bei x ≥ margin_mm + 0.5.
- length_mm = null (automatische Länge = rechtes Ende des Inhalts + Rand). Etiketten kompakt halten, Band sparen.
- Drehung "rotation" in Grad (meist 0).

ELEMENTE (Feld "type"; alle haben id, x, y, w, h – außer line):
- text: text, font, weight (100–900), italic, size_pt, align (left|center|right), valign (top|middle|bottom),
  line_height, letter_spacing (em, z. B. 0.15 für gesperrte Großbuchstaben), fit ("shrink" empfohlen | "none" | "fill"),
  uppercase. Faustregel Schrifthöhe: Großbuchstaben ≈ size_pt × 0.25 mm; h etwas größer als die Zeilenhöhe wählen.
- rect: stroke_mm (0.2–0.5), fill (bool), radius_mm, style (solid|double|dashed|dotted) – für Rahmen/Flächen.
- ellipse: stroke_mm, fill.
- line: x, y, x2, y2, stroke_mm, style (solid|dashed|dotted).
- icon: icon (Name aus Material Symbols), filled (bool), weight (200|400|700). Quadratisch (w = h).
- qr: data (Text/URL), ecc (L|M|Q|H). Quadratisch, auf {tape.label} höchstens {round(tape.print_mm, 1)} mm.
- barcode: data, symbology (code128|code39|ean13|ean8|upca|itf), show_text.
- Optional "color": "paper" = ausgespart (weiß auf einer gefüllten Fläche darunter).

SCHRIFTEN:
{font_lines}

SYMBOLE (Material Symbols, bevorzugt diese Namen): {", ".join(ICON_HINTS)}

GESTALTUNG – gestalte bewusst, nicht nur Text untereinander:
- Höchstens {max_lines} Textzeilen übereinander auf diesem Band (sonst unleserlich). Weitere Angaben NEBENEINANDER
  in eine Zeile setzen (z. B. „{{{{ip}}}} · {{{{mac}}}}“) oder weglassen. Textfelder übereinander dürfen sich nicht
  überlappen: y des unteren Felds ≥ y + h des oberen Felds.
- Klare Hierarchie: Hauptbegriff groß und kräftig, Zusatzinfo deutlich kleiner. Nutze die Bandhöhe gut aus,
  Abstand zu den Rändern des bedruckbaren Bereichs ≥ 0.3 mm. Elemente überlappen nicht (außer Rahmen/Flächen dahinter).
- Stil-Rezepte (passend zur Beschreibung wählen und konsequent umsetzen):
  • elegant: Playfair Display kursiv (weight 500) oder Lora für den Namen; Zusatzzeile in Montserrat 500, Großbuchstaben,
    letter_spacing 0.15–0.25; dazwischen eine feine Linie (stroke_mm 0.2) oder ein Doppelrahmen (style double,
    radius_mm 1–2) um alles; zentriert (align center).
  • minimalistisch: Montserrat 500–600, uppercase, letter_spacing 0.2–0.3, viel Weißraum; feine kurze Linien links und
    rechts vom Wort oder gar keine Deko; zentriert; keine Symbole.
  • technisch: Inter 700 für den Namen, JetBrains Mono für IP/MAC/Details, passendes Symbol (filled) links,
    QR-Code rechts; linksbündig; optional dünne Trennlinie vor dem QR-Code.
  • verspielt/handgemacht: Caveat 600 groß, kleines Symbol, abgerundeter Rahmen.
  • Küche/Vorrat: Name groß, darunter z. B. „abgefüllt {{{{datum}}}}“ klein.
- Texte auf Deutsch, außer der Nutzer wünscht etwas anderes.

GERÄTE UND NETZWERK: Erfinde keine IP-Adressen, MAC-Adressen oder URLs. Verwende Platzhalter mit genau diesen Namen
(sie werden später automatisch aus Home Assistant befüllt): {{{{name}}}}, {{{{raum}}}}, {{{{typ}}}}, {{{{hersteller}}}},
{{{{ip}}}}, {{{{mac}}}}, {{{{url}}}} (Link zur Geräteverwaltung, für QR-Codes), {{{{firmware}}}}. Setze in "variables"
erkennbare Beispielwerte (z. B. "ip": "192.168.1.20", "url": "http://192.168.1.20") und übernimm bekannte Angaben aus
der Beschreibung (Gerätename, Raum). Immer verfügbar: {{{{datum}}}}, {{{{jahr}}}}.

MEHRERE ETIKETTEN: Werden mehrere gleichartige Etiketten gewünscht (z. B. „zehn Etiketten für Gewürzgläser“),
gestalte EIN Dokument mit Platzhaltern wie {{{{name}}}} in Texten/Daten, setze Beispielwerte in "variables" und
liefere in "rows" eine Liste mit einem Objekt pro Etikett (z. B. [{{"name": "Basilikum"}}, ...]). Bei einem
einzelnen Etikett ist "rows" leer und Texte stehen direkt im Dokument.

AUSGABEFORMAT – nur dieses JSON, ohne Erklärung:
{{"name": "kurzer Titel", "document": {{"version": 1, "tape": "{tape.key}", "length_mm": null, "margin_mm": 2,
  "high_res": false, "elements": [...], "variables": {{}}}}, "rows": []}}

BEISPIELE gelungener Etiketten für dieses Band:
{examples}
"""
    if correction:
        text += f"\nKORREKTUR: Dein letzter Entwurf hatte folgendes Problem – bitte beheben und vollständig neu ausgeben:\n{correction}\n"
    return text


# --------------------------------------------------------------------------- parsing & sanitising

def extract_json(text: str) -> dict:
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise AIError("Die KI hat kein JSON geliefert")
    try:
        return json.loads(text[start:end + 1])
    except ValueError as e:
        raise AIError(f"Die KI-Antwort ist kein gültiges JSON ({e.msg})")


def _closest_icon(name: str) -> str | None:
    names = fonts.icon_codepoints()
    name = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if name in names:
        return name
    hits = difflib.get_close_matches(name, list(names), n=1, cutoff=0.75)
    return hits[0] if hits else None


ROW_KEYS = ("rows", "labels", "etiketten", "items", "datensaetze", "datensätze", "data", "entries")


def _find_rows(raw: dict) -> list[dict[str, str]]:
    """Batch rows may come at top level, inside the document or under another common name;
    a plain list of strings becomes [{"name": ...}]."""
    for container in (raw, raw.get("document") if isinstance(raw.get("document"), dict) else {}):
        for key in ROW_KEYS:
            val = container.get(key)
            if isinstance(val, list) and val:
                rows = []
                for r in val[:200]:
                    if isinstance(r, dict):
                        rows.append({str(k): str(v) for k, v in r.items()})
                    elif isinstance(r, (str, int, float)):
                        rows.append({"name": str(r)})
                if rows:
                    return rows
    return []


def _align_rows(doc: LabelDocument, rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """If the rows use other keys than the placeholders, map them where it is unambiguous."""
    needed = [p for p in engine.placeholders_in(doc) if p not in engine.builtin_vars()]
    if not rows or not needed:
        return rows
    missing = [p for p in needed if p not in rows[0] and p not in doc.variables]
    extra = [k for k in rows[0] if k not in needed]
    if len(missing) == 1 and len(extra) == 1:
        return [{**{k: v for k, v in r.items() if k != extra[0]}, missing[0]: r.get(extra[0], "")} for r in rows]
    return rows


def sanitize(raw: dict, tape: protocol.TapeSpec) -> tuple[LabelDocument, list[dict], str, list[str]]:
    fixes: list[str] = []
    d = raw.get("document") if isinstance(raw.get("document"), dict) else raw
    d = dict(d)
    d["tape"] = tape.key
    d.setdefault("margin_mm", 2)
    d["high_res"] = False
    if d.get("length_mm") in (0, "", "auto"):
        d["length_mm"] = None
    top = tape.offset_dots / protocol.DPI * 25.4
    bottom = top + tape.print_mm
    elements = []
    for i, el in enumerate(d.get("elements") or []):
        if not isinstance(el, dict) or "type" not in el:
            continue
        el = dict(el)
        el["id"] = f"ai{i + 1}"
        t = el["type"]
        if t == "text":
            if el.get("font") not in fonts.FAMILIES:
                fixes.append(f"Schrift „{el.get('font')}“ → Inter")
                el["font"] = "Inter"
            el.setdefault("fit", "shrink")
        if t == "icon":
            icon = _closest_icon(el.get("icon", ""))
            if not icon:
                fixes.append(f"Symbol „{el.get('icon')}“ unbekannt → label")
                icon = "label"
            elif icon != el.get("icon"):
                fixes.append(f"Symbol „{el.get('icon')}“ → {icon}")
            el["icon"] = icon
        if t == "line":
            for k in ("y", "y2"):
                if k in el:
                    el[k] = min(max(float(el[k]), top + 0.2), bottom - 0.2)
        elif all(k in el for k in ("y", "h")):
            h = min(float(el["h"]), bottom - top)
            y = min(max(float(el["y"]), top), bottom - h)
            if abs(y - float(el["y"])) > 0.05 or abs(h - float(el["h"])) > 0.05:
                fixes.append(f"{t} in den bedruckbaren Bereich verschoben")
            # round inwards so the element never pokes out of the band by a rounding hair
            y2 = math.ceil(y * 100) / 100
            el["y"], el["h"] = y2, math.floor(min(h, bottom - y2) * 100) / 100
            if t in ("qr", "icon"):
                el["w"] = el["h"] = round(min(float(el.get("w", h)), el["h"]), 2)
        elements.append(el)
    if not elements:
        raise AIError("Die KI hat keine Elemente erzeugt")
    # keep the content out of the left feed margin by shifting the whole layout (deterministic fix)
    margin = float(d.get("margin_mm") or 2)
    min_x = min(min(float(e.get("x", 0)), float(e.get("x2", e.get("x", 0)))) if e["type"] == "line"
                else float(e.get("x", 0)) for e in elements)
    if min_x < margin + 0.3:
        shift = round(margin + 0.5 - min_x, 2)
        for e in elements:
            e["x"] = float(e.get("x", 0)) + shift
            if e["type"] == "line" and "x2" in e:
                e["x2"] = float(e["x2"]) + shift
        fixes.append(f"Layout {shift} mm aus dem Vorschubrand nach rechts verschoben")
    d["elements"] = elements
    d["variables"] = {str(k): str(v) for k, v in (d.get("variables") or {}).items()}
    rows = _find_rows(raw)
    try:
        doc = LabelDocument.model_validate(d)
    except Exception as e:
        raise AIError(f"Das KI-Dokument ist ungültig: {str(e)[:300]}")
    rows = _align_rows(doc, rows)
    name = str(raw.get("name") or "KI-Etikett")[:80]
    return doc, rows, name, fixes


CONTENT = ("text", "icon", "qr", "barcode", "image", "line")
LABELS = {"text": "Text", "icon": "Symbol", "qr": "QR-Code", "barcode": "Barcode", "image": "Grafik", "line": "Linie"}


def _box(el) -> tuple[float, float, float, float]:
    if el.type == "line":
        sw = el.stroke_mm / 2
        return min(el.x, el.x2) - sw, min(el.y, el.y2) - sw, max(el.x, el.x2) + sw, max(el.y, el.y2) + sw
    return el.x, el.y, el.x + el.w, el.y + el.h


def overlaps(doc: LabelDocument, tolerance: float = 0.3) -> list[str]:
    """Content elements whose boxes intersect (frames/filled shapes behind content are fine)."""
    items = [e for e in doc.elements if e.type in CONTENT and not e.hidden and not getattr(e, "rotation", 0) % 360]
    out = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            ax0, ay0, ax1, ay1 = _box(a)
            bx0, by0, bx1, by1 = _box(b)
            ox, oy = min(ax1, bx1) - max(ax0, bx0), min(ay1, by1) - max(ay0, by0)
            if ox > tolerance and oy > tolerance:
                def desc(e):
                    t = getattr(e, "text", "") or getattr(e, "data", "") or getattr(e, "icon", "")
                    return f"{LABELS[e.type]}{f' „{t[:20]}“' if t else ''}"
                out.append(f"{desc(a)} und {desc(b)} überlappen sich ({ox:.1f} × {oy:.1f} mm) – "
                           f"Positionen/Größen so ändern, dass sie sich nicht berühren")
    # frames and filled shapes must either enclose a content element completely or stay clear of it;
    # an edge running through text looks like strike-through
    shapes = [e for e in doc.elements if e.type in ("rect", "ellipse") and not e.hidden and not e.rotation % 360]
    for sh in shapes:
        sx0, sy0, sx1, sy1 = sh.x, sh.y, sh.x + sh.w, sh.y + sh.h
        for c in items:
            cx0, cy0, cx1, cy1 = _box(c)
            ox, oy = min(sx1, cx1) - max(sx0, cx0), min(sy1, cy1) - max(sy0, cy0)
            if ox <= tolerance or oy <= tolerance:
                continue                                   # clear of each other
            t = tolerance
            if cx0 >= sx0 - t and cy0 >= sy0 - t and cx1 <= sx1 + t and cy1 <= sy1 + t:
                continue                                   # fully enclosed
            what = {"rect": "Rahmen/Rechteck", "ellipse": "Ellipse"}[sh.type]
            text = getattr(c, "text", "") or getattr(c, "data", "") or getattr(c, "icon", "")
            out.append(f"{what} schneidet {LABELS[c.type]}{f' „{text[:20]}“' if text else ''} nur teilweise – "
                       f"der Rahmen muss das Element ganz umschließen oder es gar nicht berühren")
    return out


def resolve_text_overlaps(doc: LabelDocument, gap: float = 0.25) -> list[str]:
    """Deterministically separate overlapping text boxes (texts shrink to their box, so this is safe).

    * text above/below another element (stacked): the upper box ends `gap` above the lower one
    * text left/right of a QR code, symbol, barcode or image: the text box ends `gap` before it
    QR codes, symbols, barcodes and images are never resized."""
    fixes = []
    for _ in range(3):
        changed = False
        texts = [e for e in doc.elements if e.type == "text" and not e.hidden and not e.rotation % 360]
        others = [e for e in doc.elements if e.type in ("text", "icon", "qr", "barcode", "image")
                  and not e.hidden and not getattr(e, "rotation", 0) % 360]
        for t in texts:
            for o in others:
                if o is t:
                    continue
                ox = min(t.x + t.w, o.x + o.w) - max(t.x, o.x)
                oy = min(t.y + t.h, o.y + o.h) - max(t.y, o.y)
                if ox <= 0.05 or oy <= 0.05:
                    continue
                if o.type != "text" and ox <= oy * 3:            # side by side with a graphic: shorten the text
                    if t.x < o.x:
                        t.w = max(3.0, round(o.x - gap - t.x, 2))
                    else:
                        new_x = o.x + o.w + gap
                        t.w, t.x = max(3.0, round(t.x + t.w - new_x, 2)), round(new_x, 2)
                    changed = True
                    fixes.append("Text neben Grafik gekürzt")
                elif oy < ox:                                    # stacked: split vertically
                    upper, lower = (t, o) if t.y <= o.y else (o, t)
                    if upper.type == "text":
                        upper.h = max(1.5, round(lower.y - gap - upper.y, 2))
                    elif lower.type == "text":
                        new_y = upper.y + upper.h + gap
                        lower.h, lower.y = max(1.5, round(lower.y + lower.h - new_y, 2)), round(new_y, 2)
                    changed = True
                    fixes.append("Übereinanderliegende Texte entzerrt")
        if not changed:
            break
    return sorted(set(fixes))


def check(doc: LabelDocument, rows: list[dict], asset_loader=None) -> list[str]:
    """Render every label strictly; return problems that justify a correction round."""
    problems: list[str] = overlaps(doc)
    for i, row in enumerate(rows or [{}]):
        try:
            res = engine.render(doc, row, asset_loader, strict=True)
        except engine.RenderError as e:
            problems.append(f"Etikett {i + 1}: {e}")
            continue
        for w in res.warnings:
            if "Randbereich" in w or "Vorschubrand" in w:
                problems.append(f"Etikett {i + 1}: {w}")
        if len(problems) >= 3:
            break
    return problems


# --------------------------------------------------------------------------- orchestration

def generate(prompt: str, tape: protocol.TapeSpec, call_model, asset_loader=None, max_attempts: int = 3) -> AIResult:
    """`call_model(instructions) -> str` returns the model's JSON text."""
    if not prompt or len(prompt.strip()) < 3:
        raise AIError("Bitte beschreiben, was auf das Etikett soll")
    correction = None
    last: AIResult | None = None
    last_error: AIError | None = None
    for attempt in range(1, max_attempts + 1):
        text = call_model(build_instructions(prompt, tape, correction))
        try:
            raw = extract_json(text)
            doc, rows, name, fixes = sanitize(raw, tape)
            fixes += resolve_text_overlaps(doc)
        except AIError as e:
            log.warning("AI answer unusable (attempt %d): %s | %s", attempt, e, (text or "")[:600].replace("\n", " "))
            last_error = e
            correction = (f"{e}. Gib ausschließlich gültiges JSON aus (doppelte Anführungszeichen, keine Kommentare, "
                          "keine abschließenden Kommas, Anführungszeichen in Texten mit \\\" maskieren).")
            continue
        problems = check(doc, rows, asset_loader)
        last = AIResult(name=name, document=doc, rows=rows, warnings=problems, attempts=attempt, fixes=fixes)
        if not problems:
            return last
        correction = "\n".join(problems)
        if any("Platzhalter" in pr for pr in problems):
            correction += ("\nWichtig: Für jeden Platzhalter muss ein Wert existieren. Lege die Etiketten als Liste "
                           "\"rows\" auf OBERSTER Ebene ab (neben \"document\"), ein Objekt pro Etikett mit genau den "
                           "Platzhalternamen als Schlüssel, z. B. \"rows\": [{\"name\": \"Basilikum\"}, "
                           "{\"name\": \"Thymian\"}], und setze Beispielwerte in document.variables.")
    if last is None:
        raise last_error or AIError("Die KI hat kein brauchbares Etikett geliefert")
    return last
