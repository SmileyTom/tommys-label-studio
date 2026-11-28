"""Deterministic label renderer: LabelDocument -> 1-bit print bitmap (+ colour preview).

Pipeline
  1. Draw every element as an 8-bit coverage mask on a canvas at 2× supersampling
     (720 dpi), covering the full physical label (incl. feed margins and unprintable tape edges).
  2. Box-downsample to the printer grid (360×360 dpi, or 720 along the tape in high-res mode)
     and threshold at 50 % → 1-bit.
  3. Crop to the printable area (tape table 2.3.2) and cut off the feed margins, which the printer
     adds itself (ESC i d).
QR codes, barcodes and images are drawn on the output dot grid so module widths stay exact.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import barcode as pybarcode
import qrcode
from PIL import Image, ImageChops, ImageDraw, ImageOps

from ..printer import protocol
from ..printer.protocol import TapeSpec
from . import fonts
from .model import (BarcodeElement, EllipseElement, IconElement, ImageElement, LabelDocument, LineElement,
                    QrElement, RectElement, TextElement)

SS = 2  # supersampling factor relative to 360 dpi
PX_PER_MM = protocol.DPI * SS / 25.4
PLACEHOLDER = re.compile(r"\{\{\s*([\w.\- äöüÄÖÜß]+?)\s*\}\}")


class RenderError(ValueError):
    def __init__(self, message: str, element_id: str | None = None):
        super().__init__(message)
        self.element_id = element_id


@dataclass
class RenderResult:
    bitmap: Image.Image            # mode "1", height = printable dots, width = raster lines
    tape: TapeSpec
    total_length_mm: float
    margin_dots: int               # 360-dpi dots
    high_res: bool
    warnings: list[str] = field(default_factory=list)
    coverage: Image.Image | None = None   # full physical label at 360 dpi, mode "L", 255 = ink


# --------------------------------------------------------------------------- placeholders

def builtin_vars(now: datetime | None = None) -> dict[str, str]:
    now = now or datetime.now()
    return {"datum": now.strftime("%d.%m.%Y"), "date": now.strftime("%Y-%m-%d"),
            "uhrzeit": now.strftime("%H:%M"), "jahr": now.strftime("%Y"),
            "monat": now.strftime("%m.%Y")}


def placeholders_in(doc: LabelDocument) -> list[str]:
    found: list[str] = []
    for el in doc.elements:
        for attr in ("text", "data"):
            for m in PLACEHOLDER.finditer(getattr(el, attr, "") or ""):
                if m.group(1) not in found:
                    found.append(m.group(1))
    return found


def substitute(text: str, variables: dict[str, str], missing: set[str] | None = None) -> str:
    def rep(m: re.Match) -> str:
        key = m.group(1)
        if key in variables:
            return str(variables[key])
        if missing is not None:
            missing.add(key)
        return m.group(0)
    return PLACEHOLDER.sub(rep, text)


# --------------------------------------------------------------------------- helpers

def px(mm: float) -> int:
    return round(mm * PX_PER_MM)


def _grid(v: float) -> int:
    """mm -> canvas px snapped to the 360-dpi output grid."""
    return round(v * PX_PER_MM / SS) * SS


def _composite(canvas: Image.Image, mask: Image.Image, x: int, y: int, ink: bool) -> None:
    box = (x, y, x + mask.width, y + mask.height)
    cx0, cy0 = max(0, x), max(0, y)
    cx1, cy1 = min(canvas.width, box[2]), min(canvas.height, box[3])
    if cx0 >= cx1 or cy0 >= cy1:
        return
    region = canvas.crop((cx0, cy0, cx1, cy1))
    m = mask.crop((cx0 - x, cy0 - y, cx1 - x, cy1 - y))
    region = ImageChops.lighter(region, m) if ink else ImageChops.darker(region, ImageOps.invert(m))
    canvas.paste(region, (cx0, cy0))


def _place(canvas: Image.Image, layer: Image.Image, el, ink: bool) -> None:
    """Rotate a w×h layer around its centre and composite it at the element position."""
    if el.rotation % 360:
        layer = layer.rotate(-el.rotation, resample=Image.Resampling.BICUBIC, expand=True)
    cx = px(el.x + el.w / 2)
    cy = px(el.y + el.h / 2)
    _composite(canvas, layer, cx - layer.width // 2, cy - layer.height // 2, ink)


def _dash_line(draw: ImageDraw.ImageDraw, p0, p1, width: int, style: str) -> None:
    if style == "solid":
        draw.line([p0, p1], fill=255, width=width)
        return
    length = math.dist(p0, p1)
    if length == 0:
        return
    ux, uy = (p1[0] - p0[0]) / length, (p1[1] - p0[1]) / length
    if style == "dotted":
        step = max(width * 2, 2)
        t = 0.0
        while t <= length:
            cx, cy = p0[0] + ux * t, p0[1] + uy * t
            r = width / 2
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
            t += step
        return
    dash, gap = max(width * 4, 6), max(width * 2.5, 4)
    t = 0.0
    while t < length:
        e = min(t + dash, length)
        draw.line([(p0[0] + ux * t, p0[1] + uy * t), (p0[0] + ux * e, p0[1] + uy * e)], fill=255, width=width)
        t = e + gap


# --------------------------------------------------------------------------- element renderers

def _layout_text(el: TextElement, text: str, size_px: float):
    font = fonts.get_font(el.font, el.weight, el.italic, size_px)
    lines = text.split("\n")
    spacing = el.letter_spacing * size_px

    def width(line: str) -> float:
        if not spacing:
            return font.getlength(line)
        return sum(font.getlength(c) for c in line) + spacing * max(0, len(line) - 1)

    widths = [width(l) for l in lines]
    line_h = size_px * el.line_height
    return font, lines, widths, line_h, len(lines) * line_h


def render_text(el: TextElement, text: str) -> Image.Image:
    w, h = max(1, px(el.w)), max(1, px(el.h))
    if el.uppercase:
        text = text.upper()
    size = el.size_pt * 25.4 / 72 * PX_PER_MM
    font, lines, widths, line_h, block_h = _layout_text(el, text, size)
    block_w = max(widths) if widths else 0
    if el.fit != "none" and block_w > 0:
        scale = min(w / block_w, h / block_h)
        if el.fit == "fill" or scale < 1:
            size *= scale
            for _ in range(4):  # converge (glyph metrics are not perfectly linear)
                font, lines, widths, line_h, block_h = _layout_text(el, text, size)
                block_w = max(widths)
                if block_w <= w + 0.5 and block_h <= h + 0.5:
                    break
                size *= min(w / block_w, h / block_h) * 0.995
    m = fonts.metrics(el.font, el.italic)
    asc, desc = m["ascent"] * size, m["descent"] * size
    layer = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(layer)
    if el.valign == "top":
        top = 0.0
    elif el.valign == "bottom":
        top = h - block_h
    else:
        top = (h - block_h) / 2
    spacing = el.letter_spacing * size
    for i, (line, lw) in enumerate(zip(lines, widths)):
        baseline = top + i * line_h + (line_h - (asc + desc)) / 2 + asc
        x = 0.0 if el.align == "left" else (w - lw if el.align == "right" else (w - lw) / 2)
        if spacing:
            for c in line:
                draw.text((x, baseline), c, font=font, fill=255, anchor="ls")
                x += font.getlength(c) + spacing
        else:
            draw.text((x, baseline), line, font=font, fill=255, anchor="ls")
    return layer


def render_rect(el: RectElement) -> Image.Image:
    w, h = max(1, px(el.w)), max(1, px(el.h))
    layer = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(layer)
    sw = max(1, px(el.stroke_mm)) if el.stroke_mm > 0 else 0
    r = px(el.radius_mm)
    if el.fill:
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
        return layer
    if not sw:
        return layer
    if el.style in ("solid", "double"):
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=r, outline=255, width=sw)
        if el.style == "double":
            g = sw * 2
            d.rounded_rectangle([g + sw, g + sw, w - 1 - g - sw, h - 1 - g - sw], radius=max(0, r - g - sw),
                                outline=255, width=sw)
    else:
        o = sw / 2
        corners = [(o, o), (w - o, o), (w - o, h - o), (o, h - o)]
        for i in range(4):
            _dash_line(d, corners[i], corners[(i + 1) % 4], sw, el.style)
    return layer


def render_ellipse(el: EllipseElement) -> Image.Image:
    w, h = max(1, px(el.w)), max(1, px(el.h))
    layer = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(layer)
    if el.fill:
        d.ellipse([0, 0, w - 1, h - 1], fill=255)
    elif el.stroke_mm > 0:
        d.ellipse([0, 0, w - 1, h - 1], outline=255, width=max(1, px(el.stroke_mm)))
    return layer


def render_line(canvas: Image.Image, el: LineElement) -> None:
    sw = max(1, px(el.stroke_mm))
    x0, y0, x1, y1 = px(el.x), px(el.y), px(el.x2), px(el.y2)
    pad = sw
    ox, oy = min(x0, x1) - pad, min(y0, y1) - pad
    layer = Image.new("L", (abs(x1 - x0) + 2 * pad + 1, abs(y1 - y0) + 2 * pad + 1), 0)
    _dash_line(ImageDraw.Draw(layer), (x0 - ox, y0 - oy), (x1 - ox, y1 - oy), sw, el.style)
    _composite(canvas, layer, ox, oy, el.color == "ink")


def _modules_layer(rows: list[list[bool]], box_w: int, box_h: int, el_id: str, what: str,
                   bar_height: int | None = None) -> tuple[Image.Image, int]:
    """Draw a module matrix with an integer number of output dots per module."""
    n_cols, n_rows = len(rows[0]), len(rows)
    out_w, out_h = box_w // SS, box_h // SS
    mod = out_w // n_cols if bar_height is not None else min(out_w // n_cols, out_h // n_rows)
    if mod < 1:
        raise RenderError(f"{what} ist zu klein: mindestens {n_cols * 25.4 / protocol.DPI:.1f} mm Breite nötig", el_id)
    mod_px = mod * SS
    img = Image.new("L", (box_w, box_h), 0)
    d = ImageDraw.Draw(img)
    total_w = n_cols * mod_px
    total_h = bar_height if bar_height is not None else n_rows * mod_px
    x0 = ((box_w - total_w) // 2 // SS) * SS
    y0 = 0 if bar_height is not None else ((box_h - total_h) // 2 // SS) * SS
    for r, row in enumerate(rows):
        for c, on in enumerate(row):
            if on:
                y_top = y0 if bar_height is not None else y0 + r * mod_px
                y_bot = y0 + bar_height - 1 if bar_height is not None else y_top + mod_px - 1
                d.rectangle([x0 + c * mod_px, y_top, x0 + (c + 1) * mod_px - 1, y_bot], fill=255)
    return img, mod


def render_qr(canvas: Image.Image, el: QrElement, data: str) -> None:
    if not data:
        raise RenderError("QR-Code hat keinen Inhalt", el.id)
    level = {"L": qrcode.constants.ERROR_CORRECT_L, "M": qrcode.constants.ERROR_CORRECT_M,
             "Q": qrcode.constants.ERROR_CORRECT_Q, "H": qrcode.constants.ERROR_CORRECT_H}[el.ecc]
    q = qrcode.QRCode(border=0, error_correction=level)
    q.add_data(data)
    try:
        q.make(fit=True)
    except Exception as e:  # data too long
        raise RenderError(f"QR-Code: {e}", el.id)
    w, h = _grid(el.w), _grid(el.h)
    layer, mod = _modules_layer(q.get_matrix(), w, h, el.id, "QR-Code")
    if el.rotation % 360:
        _place(canvas, layer, el, el.color == "ink")
    else:
        _composite(canvas, layer, _grid(el.x), _grid(el.y), el.color == "ink")


BARCODE_RULES = {
    "ean13": (re.compile(r"^\d{12,13}$"), "EAN-13 braucht 12 oder 13 Ziffern"),
    "ean8": (re.compile(r"^\d{7,8}$"), "EAN-8 braucht 7 oder 8 Ziffern"),
    "upca": (re.compile(r"^\d{11,12}$"), "UPC-A braucht 11 oder 12 Ziffern"),
    "itf": (re.compile(r"^(\d\d)+$"), "ITF braucht eine gerade Anzahl Ziffern"),
    "code39": (re.compile(r"^[0-9A-Z\-. $/+%]+$"), "Code 39 erlaubt nur A–Z, 0–9 und - . $ / + % Leerzeichen"),
}


def render_barcode(canvas: Image.Image, el: BarcodeElement, data: str) -> None:
    if not data:
        raise RenderError("Barcode hat keinen Inhalt", el.id)
    rule = BARCODE_RULES.get(el.symbology)
    if rule and not rule[0].match(data):
        raise RenderError(rule[1], el.id)
    try:
        cls = pybarcode.get_barcode_class(el.symbology)
        code = cls(data, add_checksum=False) if el.symbology == "code39" else cls(data)
        pattern = code.build()[0]
        text = code.get_fullcode()
    except Exception as e:
        raise RenderError(f"Barcode: {e}", el.id)
    w, h = _grid(el.w), _grid(el.h)
    text_h = 0
    if el.show_text:
        text_h = min(int(h * 0.3), px(3.2))
    bar_h = max(SS, ((h - text_h) // SS) * SS)
    layer, mod = _modules_layer([[c == "1" for c in pattern]], w, h, el.id, "Barcode", bar_height=bar_h)
    if el.show_text and text_h > 0:
        t = TextElement(id="_", text=text, w=el.w, h=text_h / PX_PER_MM, align="center", fit="shrink",
                        size_pt=100, font="Inter", weight=500, valign="bottom")
        tl = render_text(t, text)
        layer.paste(ImageChops.lighter(layer.crop((0, h - tl.height, tl.width, h)), tl), (0, h - tl.height))
    if el.rotation % 360:
        _place(canvas, layer, el, el.color == "ink")
    else:
        _composite(canvas, layer, _grid(el.x), _grid(el.y), el.color == "ink")


def render_icon(el: IconElement) -> Image.Image:
    cp = fonts.icon_codepoints().get(el.icon)
    if cp is None:
        raise RenderError(f"Unbekanntes Symbol „{el.icon}“", el.id)
    w, h = max(1, px(el.w)), max(1, px(el.h))
    size = min(w, h)
    font = fonts.get_icon_font(size, el.filled, el.weight)
    layer = Image.new("L", (w, h), 0)
    ImageDraw.Draw(layer).text((w / 2, h / 2), chr(cp), font=font, fill=255, anchor="mm")
    return layer


def render_image(el: ImageElement, loader: Callable[[str], Image.Image]) -> Image.Image:
    try:
        src = loader(el.asset_id)
    except FileNotFoundError:
        raise RenderError("Grafik nicht gefunden – wurde sie gelöscht?", el.id)
    if src.mode in ("RGBA", "LA", "P"):
        src = src.convert("RGBA")
        bg = Image.new("RGBA", src.size, (255, 255, 255, 255))
        src = Image.alpha_composite(bg, src)
    src = src.convert("L")
    bw, bh = max(1, round(el.w / 25.4 * protocol.DPI)), max(1, round(el.h / 25.4 * protocol.DPI))
    if el.fit == "stretch":
        img = src.resize((bw, bh), Image.Resampling.LANCZOS)
    elif el.fit == "cover":
        img = ImageOps.fit(src, (bw, bh), Image.Resampling.LANCZOS)
    else:
        img = ImageOps.contain(src, (bw, bh), Image.Resampling.LANCZOS)
        pad = Image.new("L", (bw, bh), 255)
        pad.paste(img, ((bw - img.width) // 2, (bh - img.height) // 2))
        img = pad
    if el.invert:
        img = ImageOps.invert(img)
    if el.mode == "dither":
        bits = img.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    else:
        bits = img.point(lambda v: 255 if v >= el.threshold else 0, mode="1")
    ink = ImageOps.invert(bits.convert("L"))   # dark pixels -> ink
    return ink.resize((bw * SS, bh * SS), Image.Resampling.NEAREST)


# --------------------------------------------------------------------------- document

def content_extent_mm(doc: LabelDocument) -> float:
    right = 0.0
    for el in doc.elements:
        if el.hidden:
            continue
        if isinstance(el, LineElement):
            right = max(right, el.x, el.x2)
        elif el.rotation % 180:
            # bounding box of a rotated rectangle
            a = math.radians(el.rotation)
            bw = abs(el.w * math.cos(a)) + abs(el.h * math.sin(a))
            right = max(right, el.x + el.w / 2 + bw / 2)
        else:
            right = max(right, el.x + el.w)
    return right


def label_length_mm(doc: LabelDocument) -> float:
    if doc.length_mm:
        return doc.length_mm
    min_len = 2 * doc.margin_mm + protocol.MIN_LENGTH_DOTS / protocol.DPI * 25.4
    return round(max(min_len, content_extent_mm(doc) + doc.margin_mm), 2)


def render(doc: LabelDocument, variables: dict[str, str] | None = None,
           asset_loader: Callable[[str], Image.Image] | None = None, strict: bool = False) -> RenderResult:
    tape = protocol.TAPES.get(doc.tape)
    if tape is None:
        raise RenderError(f"Unbekannte Bandbreite „{doc.tape}“")
    vars_ = {**builtin_vars(), **doc.variables, **{k: str(v) for k, v in (variables or {}).items()}}
    missing: set[str] = set()
    total_mm = label_length_mm(doc)
    total_dots = protocol.mm_to_dots(total_mm)
    margin_dots = protocol.mm_to_dots(doc.margin_mm)
    if total_dots - 2 * margin_dots < protocol.MIN_LENGTH_DOTS:
        raise RenderError("Etikett ist zu kurz: der bedruckbare Bereich muss mindestens 4 mm lang sein")
    canvas = Image.new("L", (total_dots * SS, tape.width_dots * SS), 0)
    loader = asset_loader or (lambda _id: (_ for _ in ()).throw(FileNotFoundError(_id)))
    warnings: list[str] = []

    for el in doc.elements:
        if el.hidden:
            continue
        ink = el.color == "ink"
        if isinstance(el, TextElement):
            _place(canvas, render_text(el, substitute(el.text, vars_, missing)), el, ink)
        elif isinstance(el, RectElement):
            _place(canvas, render_rect(el), el, ink)
        elif isinstance(el, EllipseElement):
            _place(canvas, render_ellipse(el), el, ink)
        elif isinstance(el, LineElement):
            render_line(canvas, el)
        elif isinstance(el, QrElement):
            render_qr(canvas, el, substitute(el.data, vars_, missing))
        elif isinstance(el, BarcodeElement):
            render_barcode(canvas, el, substitute(el.data, vars_, missing))
        elif isinstance(el, IconElement):
            _place(canvas, render_icon(el), el, ink)
        elif isinstance(el, ImageElement):
            _place(canvas, render_image(el, loader), el, ink)

    if missing:
        msg = "Fehlende Platzhalter: " + ", ".join(sorted(missing))
        if strict:
            raise RenderError(msg)
        warnings.append(msg)

    # downsample to printer grid; along the tape keep 720 dpi in high-res mode
    out_len = total_dots * (2 if doc.high_res else 1)
    full = canvas.resize((out_len, tape.width_dots), Image.Resampling.BOX)
    coverage = canvas.resize((total_dots, tape.width_dots), Image.Resampling.BOX)
    ink_mask = full.point(lambda v: 255 if v >= 128 else 0)

    # content outside the printable band / in the feed margins is lost – tell the user
    top, bottom = tape.offset_dots, tape.offset_dots + tape.print_dots
    mfac = 2 if doc.high_res else 1
    m0, m1 = margin_dots * mfac, out_len - margin_dots * mfac
    if ink_mask.crop((0, 0, out_len, top)).getbbox() or ink_mask.crop((0, bottom, out_len, tape.width_dots)).getbbox():
        warnings.append("Teile des Inhalts liegen im nicht bedruckbaren Randbereich des Bands und werden abgeschnitten")
    if ink_mask.crop((0, 0, m0, tape.width_dots)).getbbox() or ink_mask.crop((m1, 0, out_len, tape.width_dots)).getbbox():
        warnings.append("Teile des Inhalts liegen im Vorschubrand und werden nicht gedruckt")
    if total_mm < protocol.MIN_FEED_OUT_MM:
        warnings.append(f"Etikett ist kürzer als {protocol.MIN_FEED_OUT_MM:.0f} mm – laut Brother-Doku gibt das "
                        "Gerät mechanisch mindestens etwa so viel Band aus")

    printable = ink_mask.crop((m0, top, m1, bottom))
    bitmap = ImageOps.invert(printable).convert("1", dither=Image.Dither.NONE)
    return RenderResult(bitmap=bitmap, tape=tape, total_length_mm=total_mm, margin_dots=margin_dots,
                        high_res=doc.high_res, warnings=warnings, coverage=coverage)


def preview_image(result: RenderResult, tape_hex: str = "#ffffff", ink_hex: str = "#111111",
                  scale: int = 2) -> Image.Image:
    """Physical label (incl. edges and margins) in tape/ink colours, built from the *print bitmap*
    so it shows exactly the dots that will be printed."""
    tape = result.tape
    total_dots = protocol.mm_to_dots(result.total_length_mm)
    bm = result.bitmap
    if result.high_res:
        bm = bm.resize((bm.width // 2, bm.height), Image.Resampling.NEAREST)
    ink = Image.new("L", (total_dots, tape.width_dots), 0)
    ink.paste(ImageOps.invert(bm.convert("L")), (result.margin_dots, tape.offset_dots))
    bg = Image.new("RGB", ink.size, tape_hex)
    fg = Image.new("RGB", ink.size, ink_hex)
    img = Image.composite(fg, bg, ink)
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale), Image.Resampling.NEAREST)
    return img
