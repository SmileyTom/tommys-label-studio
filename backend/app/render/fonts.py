"""Bundled, open-licensed fonts. The same TTF files are served to the browser so editor and
printer use identical outlines and metrics."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from PIL import ImageFont

from ..config import FONT_DIR


@dataclass(frozen=True)
class FontFamily:
    name: str
    file: str
    italic_file: str | None
    category: str
    weights: tuple[int, int]          # supported weight range
    license: str = "OFL-1.1"
    opsz: float | None = None         # fixed optical size (same value is sent to the browser)


FAMILIES: dict[str, FontFamily] = {f.name: f for f in [
    FontFamily("Inter", "Inter.ttf", "Inter-Italic.ttf", "Sans Serif", (100, 900), opsz=14),
    FontFamily("Montserrat", "Montserrat.ttf", "Montserrat-Italic.ttf", "Sans Serif", (100, 900)),
    FontFamily("Oswald", "Oswald.ttf", None, "Schmal", (200, 700)),
    FontFamily("Bebas Neue", "BebasNeue.ttf", None, "Display", (400, 400)),
    FontFamily("Playfair Display", "PlayfairDisplay.ttf", "PlayfairDisplay-Italic.ttf", "Serif", (400, 900)),
    FontFamily("Lora", "Lora.ttf", "Lora-Italic.ttf", "Serif", (400, 700)),
    FontFamily("Caveat", "Caveat.ttf", None, "Handschrift", (400, 700)),
    FontFamily("JetBrains Mono", "JetBrainsMono.ttf", None, "Monospace", (100, 800)),
]}

ICON_FONT = "MaterialSymbolsRounded.ttf"


class FontError(ValueError):
    pass


def family(name: str) -> FontFamily:
    try:
        return FAMILIES[name]
    except KeyError:
        raise FontError(f"Unbekannte Schriftart „{name}“")


@lru_cache(maxsize=512)
def get_font(name: str, weight: int, italic: bool, size_px: float) -> ImageFont.FreeTypeFont:
    fam = family(name)
    file = fam.italic_file if italic and fam.italic_file else fam.file
    font = ImageFont.truetype(str(FONT_DIR / file), max(1.0, size_px))
    try:
        axes = font.get_variation_axes()
    except OSError:
        return font  # static font
    values = []
    for ax in axes:
        tag = ax["name"].lower() if isinstance(ax["name"], str) else ax["name"].decode().lower()
        if tag == "weight":
            values.append(min(max(weight, ax["minimum"]), ax["maximum"]))
        elif tag.startswith("optical"):
            values.append(min(max(fam.opsz or ax.get("default", ax["minimum"]), ax["minimum"]), ax["maximum"]))
        else:
            values.append(ax.get("default", ax["minimum"]))
    font.set_variation_by_axes(values)
    return font


@lru_cache(maxsize=1)
def icon_codepoints() -> dict[str, int]:
    out = {}
    for line in (FONT_DIR / "MaterialSymbolsRounded.codepoints").read_text().splitlines():
        if " " in line:
            name, cp = line.split(" ", 1)
            out[name] = int(cp, 16)
    return out


@lru_cache(maxsize=256)
def get_icon_font(size_px: float, filled: bool, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT_DIR / ICON_FONT), max(1.0, size_px))
    # axes: Fill, Grade, Optical Size, Weight
    font.set_variation_by_axes([1 if filled else 0, 0, 24, min(max(weight, 100), 700)])
    return font


@lru_cache(maxsize=64)
def metrics(name: str, italic: bool = False) -> dict:
    """Ascent/descent as a fraction of the font size (used identically by the browser editor)."""
    f = get_font(name, 400, italic, 1000)
    asc, desc = f.getmetrics()
    return {"ascent": asc / 1000, "descent": desc / 1000}


def catalog() -> list[dict]:
    return [{"name": f.name, "category": f.category, "weights": list(f.weights), "italic": bool(f.italic_file),
             "file": f.file, "italic_file": f.italic_file, "opsz": f.opsz, "license": f.license,
             **metrics(f.name)} for f in FAMILIES.values()]
