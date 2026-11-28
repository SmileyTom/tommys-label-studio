"""Label document model – the contract between editor, API, templates, batch and (later) AI.

Units: millimetres. Origin: top-left corner of the *physical* label, i.e. x = 0 is the leading
cut edge (the feed margin is part of the label), y = 0 is the upper tape edge. Rotation in
degrees clockwise around the element centre (same convention as CSS/SVG).
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    name: str | None = None
    x: float = 0
    y: float = 0
    w: float = Field(10, ge=0)
    h: float = Field(5, ge=0)
    rotation: float = 0
    locked: bool = False
    hidden: bool = False
    color: Literal["ink", "paper"] = "ink"   # paper = knock-out (white on a filled area)


class TextElement(_Base):
    type: Literal["text"] = "text"
    text: str = ""
    font: str = "Inter"
    weight: int = Field(400, ge=100, le=900)
    italic: bool = False
    size_pt: float = Field(10, gt=0, le=400)
    align: Literal["left", "center", "right"] = "left"
    valign: Literal["top", "middle", "bottom"] = "middle"
    line_height: float = Field(1.15, gt=0.5, le=3)
    letter_spacing: float = Field(0, ge=-0.2, le=1)   # in em
    fit: Literal["none", "shrink", "fill"] = "shrink"
    uppercase: bool = False


class RectElement(_Base):
    type: Literal["rect"] = "rect"
    stroke_mm: float = Field(0.3, ge=0, le=20)
    fill: bool = False
    radius_mm: float = Field(0, ge=0)
    style: Literal["solid", "dashed", "dotted", "double"] = "solid"


class EllipseElement(_Base):
    type: Literal["ellipse"] = "ellipse"
    stroke_mm: float = Field(0.3, ge=0, le=20)
    fill: bool = False


class LineElement(BaseModel):
    """A straight line from (x, y) to (x2, y2)."""
    model_config = ConfigDict(extra="ignore")
    type: Literal["line"] = "line"
    id: str
    name: str | None = None
    x: float = 0
    y: float = 0
    x2: float = 10
    y2: float = 0
    stroke_mm: float = Field(0.3, gt=0, le=20)
    style: Literal["solid", "dashed", "dotted"] = "solid"
    locked: bool = False
    hidden: bool = False
    color: Literal["ink", "paper"] = "ink"


class QrElement(_Base):
    type: Literal["qr"] = "qr"
    data: str = ""
    ecc: Literal["L", "M", "Q", "H"] = "M"


class BarcodeElement(_Base):
    type: Literal["barcode"] = "barcode"
    data: str = ""
    symbology: Literal["code128", "code39", "ean13", "ean8", "upca", "itf"] = "code128"
    show_text: bool = True


class ImageElement(_Base):
    type: Literal["image"] = "image"
    asset_id: str
    mode: Literal["threshold", "dither"] = "threshold"
    threshold: int = Field(128, ge=1, le=254)
    invert: bool = False
    fit: Literal["contain", "cover", "stretch"] = "contain"


class IconElement(_Base):
    type: Literal["icon"] = "icon"
    icon: str = "star"            # Material Symbols name
    filled: bool = False
    weight: int = Field(400, ge=100, le=700)


Element = Annotated[
    Union[TextElement, RectElement, EllipseElement, LineElement, QrElement, BarcodeElement, ImageElement, IconElement],
    Field(discriminator="type"),
]


class LabelDocument(BaseModel):
    model_config = ConfigDict(extra="ignore")
    version: int = 1
    tape: str = "12"                       # key into printer.protocol.TAPES
    length_mm: float | None = Field(None, gt=0, le=1000)   # None = automatic length
    margin_mm: float = Field(2.0, ge=1, le=127)            # blank feed before/after the print area
    high_res: bool = False
    elements: list[Element] = Field(default_factory=list)
    # default / sample values for {{placeholders}}; batch rows and API variables override them
    variables: dict[str, str] = Field(default_factory=dict)
