"""Brother PT-P900 series raster protocol (PT-P900 / PT-P900W / PT-P950NW).

Single source of truth: Brother "Software Developer's Manual – Raster Command Reference
PT-P900/P900W/P950NW/P910BT", Version 1.02. Section numbers below refer to that document.
Verified on real hardware (PT-P900Wc, firmware V0213) on 2026-11-28.

This module is pure (no I/O) so it can be unit-tested byte-for-byte.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

TOTAL_PINS = 560
BYTES_PER_LINE = 70
DPI = 360            # across the tape and (normal mode) along the tape
DPI_HIGH = 720       # along the tape in high-resolution mode (360 x 720 dpi, 2.3.1)


@dataclass(frozen=True)
class TapeSpec:
    """Physical/print geometry of one tape width (2.3.2 page size + 2.3.5 raster line)."""
    key: str                 # stable identifier, e.g. "12" or "hs-11.7"
    label: str
    width_mm: float          # nominal width
    status_width: int        # value reported in status byte 10
    width_dots: int          # physical tape width in dots
    print_dots: int          # printable dots across the tape
    offset_dots: int         # unprintable dots from the tape edge to the print area
    left_pins: int           # head pins before the print area (pin 0 = MSB of byte 0)
    right_pins: int
    media_type: int = 0x00   # ESC i z n2
    family: str = "tze"

    @property
    def print_mm(self) -> float:
        return self.print_dots / DPI * 25.4


TAPES: dict[str, TapeSpec] = {t.key: t for t in [
    TapeSpec("3.5", "3,5 mm", 3.5, 4, 48, 48, 0, 248, 264),
    TapeSpec("6", "6 mm", 6, 6, 84, 64, 10, 240, 256),
    TapeSpec("9", "9 mm", 9, 9, 128, 106, 11, 219, 235),
    TapeSpec("12", "12 mm", 12, 12, 170, 150, 10, 197, 213),
    TapeSpec("18", "18 mm", 18, 18, 256, 234, 11, 155, 171),
    TapeSpec("24", "24 mm", 24, 24, 340, 320, 10, 112, 128),
    TapeSpec("36", "36 mm", 36, 36, 512, 454, 29, 45, 61),
    # Heat-shrink tubes (2.3.2 / 2.3.5). Status width byte is the nominal mm (table 3).
    TapeSpec("hs-5.8", "Schrumpfschlauch 5,8 mm (2:1)", 5.8, 6, 80, 56, 12, 244, 260, 0x11, "hs21"),
    TapeSpec("hs-8.8", "Schrumpfschlauch 8,8 mm (2:1)", 8.8, 9, 124, 96, 14, 224, 240, 0x11, "hs21"),
    TapeSpec("hs-11.7", "Schrumpfschlauch 11,7 mm (2:1)", 11.7, 12, 164, 132, 16, 206, 222, 0x11, "hs21"),
    TapeSpec("hs-17.7", "Schrumpfschlauch 17,7 mm (2:1)", 17.7, 18, 252, 212, 20, 166, 182, 0x11, "hs21"),
    TapeSpec("hs-23.6", "Schrumpfschlauch 23,6 mm (2:1)", 23.6, 24, 336, 256, 40, 144, 160, 0x11, "hs21"),
]}

TZE_BY_STATUS_WIDTH = {t.status_width: t for t in TAPES.values() if t.family == "tze"}

# 2.3.3 feed amount (margins), 2.3.4 min/max lengths – values in 360-dpi dots
MIN_MARGIN_DOTS = 14         # 1 mm
MAX_MARGIN_DOTS = 1800       # 127 mm
MIN_LENGTH_DOTS = 57         # 4 mm
MAX_LENGTH_DOTS = 14173      # 1000 mm
MIN_FEED_OUT_MM = 27.0       # mechanical minimum of fed-out tape stated in 2.3.4


def mm_to_dots(mm: float, dpi: int = DPI) -> int:
    return round(mm / 25.4 * dpi)


def dots_to_mm(dots: int, dpi: int = DPI) -> float:
    return dots / dpi * 25.4


# --------------------------------------------------------------------------- commands (section 4)

def cmd_invalidate(n: int = 200) -> bytes:
    return b"\x00" * n


def cmd_initialize() -> bytes:
    return b"\x1b\x40"


def cmd_raster_mode() -> bytes:
    return b"\x1b\x69\x61\x01"


PI_KIND, PI_WIDTH, PI_LENGTH, PI_QUALITY, PI_RECOVER = 0x02, 0x04, 0x08, 0x40, 0x80


def cmd_print_information(raster_lines: int, tape: TapeSpec, page: int, recover: bool = False) -> bytes:
    """ESC i z. PI_WIDTH makes the printer reject a mismatching cassette instead of wasting tape.

    PI_RECOVER is off by default: with it the printer re-prints a job after it believes the
    communication failed – observed on hardware as duplicated labels.
    """
    if page not in (0, 1, 2):
        raise ValueError("page must be 0 (first), 1 (other) or 2 (last)")
    n1 = PI_WIDTH | (PI_RECOVER if recover else 0)
    if tape.family != "tze":
        n1 |= PI_KIND
    return b"\x1b\x69\x7a" + struct.pack("<BBBBIBB", n1, tape.media_type, tape.status_width, 0,
                                         raster_lines, page, 0)


def cmd_various_mode(auto_cut: bool, mirror: bool = False) -> bytes:
    return b"\x1b\x69\x4d" + bytes([(0x40 if auto_cut else 0) | (0x80 if mirror else 0)])


def cmd_cut_each(n: int) -> bytes:
    if not 1 <= n <= 255:
        raise ValueError("cut-each must be 1..255")
    return b"\x1b\x69\x41" + bytes([n])


def cmd_advanced_mode(*, draft: bool = False, half_cut: bool = False, chain: bool = False,
                      special_tape: bool = False, high_res: bool = False) -> bytes:
    n = ((0x01 if draft else 0) | (0x04 if half_cut else 0) | (0 if chain else 0x08)
         | (0x10 if special_tape else 0) | (0x40 if high_res else 0))
    return b"\x1b\x69\x4b" + bytes([n])


def cmd_margin(dots: int) -> bytes:
    return b"\x1b\x69\x64" + struct.pack("<H", dots)


def cmd_compression(tiff: bool) -> bytes:
    return b"\x4d" + bytes([2 if tiff else 0])


PRINT = b"\x0c"
PRINT_FEED = b"\x1a"


# --------------------------------------------------------------------------- PackBits

def packbits(data: bytes) -> bytes:
    """TIFF PackBits encoder as described under 'M Select compression mode'."""
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        run = 1
        while i + run < n and run < 128 and data[i + run] == data[i]:
            run += 1
        if run > 1:
            out += bytes([(257 - run) & 0xFF, data[i]])
            i += run
            continue
        start = i
        i += 1
        while i < n and i - start < 128 and not (i + 1 < n and data[i] == data[i + 1]):
            i += 1
        out += bytes([i - start - 1]) + data[start:i]
    # Manual: "If the above process results in more than 70 bytes of compressed data, the data is
    # treated as being all different" -> one literal run (length byte + raw data).
    if len(out) > len(data) and len(data) <= 128:
        return bytes([len(data) - 1]) + data
    return bytes(out)


def unpackbits(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        h = data[i]
        i += 1
        if h < 128:
            out += data[i:i + h + 1]
            i += h + 1
        elif h > 128:
            out += bytes([data[i]]) * (257 - h)
            i += 1
    return bytes(out)


# --------------------------------------------------------------------------- raster conversion

MAX_PIN_SHIFT = 40   # dots; fine adjustment across the tape (calibration)


def _lead(tape: TapeSpec, shift: int) -> int:
    if abs(shift) > MAX_PIN_SHIFT:
        raise ValueError(f"Versatz {shift} außerhalb ±{MAX_PIN_SHIFT} Punkte")
    # Hardware finding (calibration print, 2026-11-28): the band starts at the pin count the manual's
    # table calls "right margin" – the image is centred only with that offset (16 dots more than the
    # "left margin" for every tape width). py-brotherlabel uses the same mapping.
    lead = tape.right_pins + shift
    if lead < 0 or lead + tape.print_dots > TOTAL_PINS:
        raise ValueError("Versatz schiebt den Druckbereich aus dem Druckkopf")
    return lead


def bitmap_to_raster_lines(img, tape: TapeSpec, shift: int = 0) -> list[bytes]:
    """Convert a 1-bit PIL image (x = along tape, y = across tape) into 70-byte raster lines.

    The image height must equal the tape's printable dots. Image row 0 maps to pin `right_pins + shift`
    (MSB of byte 0 is pin 0). `shift` is a per-installation calibration: a positive value moves the
    print image towards the lower tape edge (as seen in the editor), a negative value upwards.
    """
    if img.mode != "1":
        raise ValueError("bitmap must be mode '1'")
    if img.height != tape.print_dots:
        raise ValueError(f"bitmap height {img.height} != {tape.print_dots} printable dots of {tape.label}")
    # Transpose so each raster line (one column of the label) becomes one row of bytes.
    from PIL import Image
    col = img.transpose(Image.Transpose.TRANSPOSE)  # (x, y) -> (y, x)
    # In mode "1" PIL stores 1 = white; printer wants 1 = dot.
    raw = bytes(255 - b for b in col.tobytes())  # rows are padded to whole bytes, MSB first
    row_bytes = (col.width + 7) // 8
    lines = []
    lead_bits = _lead(tape, shift)
    for r in range(col.height):
        row = int.from_bytes(raw[r * row_bytes:(r + 1) * row_bytes], "big")
        row >>= row_bytes * 8 - col.width          # drop padding bits
        val = row << (TOTAL_PINS - lead_bits - col.width)
        lines.append(val.to_bytes(BYTES_PER_LINE, "big"))
    return lines


# --------------------------------------------------------------------------- job building

@dataclass
class JobOptions:
    auto_cut: bool = True
    half_cut: bool = False
    chain: bool = False            # True = do not feed+cut after the last label (tape saving)
    mirror: bool = False
    high_res: bool = False
    margin_dots: int = MIN_MARGIN_DOTS   # always in 360-dpi dots
    compress: bool = True
    cut_each: int = 1
    pin_shift: int = 0                   # calibration offset across the tape, in dots
    recover: bool = False                # PI_RECOVER – off: avoids printer-side re-prints


@dataclass
class Page:
    lines: list[bytes]
    meta: dict = field(default_factory=dict)


class JobValidationError(ValueError):
    pass


def validate_page(lines: list[bytes], tape: TapeSpec, high_res: bool, shift: int = 0) -> None:
    factor = 2 if high_res else 1
    if not MIN_LENGTH_DOTS * factor <= len(lines) <= MAX_LENGTH_DOTS * factor:
        raise JobValidationError(
            f"Etikettlänge {dots_to_mm(len(lines) // factor):.1f} mm liegt außerhalb 4–1000 mm")
    mask = ((1 << tape.print_dots) - 1) << (TOTAL_PINS - _lead(tape, shift) - tape.print_dots)
    for i, line in enumerate(lines):
        if len(line) != BYTES_PER_LINE:
            raise JobValidationError(f"Rasterzeile {i} hat {len(line)} statt 70 Bytes")
        if int.from_bytes(line, "big") & ~mask:
            raise JobValidationError(f"Rasterzeile {i} enthält Punkte außerhalb des Druckbereichs")


def build_job(pages: list[list[bytes]], tape: TapeSpec, opts: JobOptions) -> bytes:
    """Assemble a complete print job (2.1). Raises JobValidationError on invalid input."""
    if not pages:
        raise JobValidationError("Keine Seiten im Druckauftrag")
    if not MIN_MARGIN_DOTS <= opts.margin_dots <= MAX_MARGIN_DOTS:
        raise JobValidationError("Rand muss zwischen 1 und 127 mm liegen")
    if opts.high_res and tape.family != "tze":
        raise JobValidationError("Hohe Auflösung ist nur für laminierte TZe-Bänder möglich")
    margin = opts.margin_dots * (2 if opts.high_res else 1)
    out = bytearray(cmd_invalidate() + cmd_initialize())
    last_index = len(pages) - 1
    for i, lines in enumerate(pages):
        validate_page(lines, tape, opts.high_res, opts.pin_shift)
        page_kind = 2 if i == last_index else (0 if i == 0 else 1)
        out += cmd_raster_mode()
        out += cmd_print_information(len(lines), tape, page_kind, opts.recover)
        out += cmd_various_mode(opts.auto_cut, opts.mirror)
        if opts.auto_cut:
            out += cmd_cut_each(opts.cut_each)
        out += cmd_advanced_mode(half_cut=opts.half_cut, chain=opts.chain, high_res=opts.high_res)
        out += cmd_margin(margin)
        out += cmd_compression(opts.compress)
        for line in lines:
            if opts.compress:
                if not any(line):
                    out += b"Z"
                else:
                    c = packbits(line)
                    out += b"G" + struct.pack("<H", len(c)) + c
            else:
                out += b"G" + struct.pack("<H", BYTES_PER_LINE) + line
        out += PRINT_FEED if i == last_index else PRINT
    return bytes(out)


# --------------------------------------------------------------------------- calibration

def calibration_lines(tape: TapeSpec, shifts: list[int], segment_mm: float = 5.0, gap_mm: float = 2.0) -> list[bytes]:
    """One strip with a solid block per candidate shift, each exactly as tall as the printable band and
    labelled (knocked out) with its shift value. The block with equal blank tape above and below is the
    correct calibration."""
    from PIL import Image, ImageDraw
    from ..render import fonts
    seg, gap = mm_to_dots(segment_mm), mm_to_dots(gap_mm)
    lines: list[bytes] = []
    for i, shift in enumerate(shifts):
        img = Image.new("1", (seg, tape.print_dots), 0)          # 0 = black = dot
        size = max(10, min(seg * 0.42, tape.print_dots * 0.45))
        font = fonts.get_font("Inter", 700, False, size)
        ImageDraw.Draw(img).text((seg / 2, tape.print_dots / 2), f"{shift:+d}" if shift else "0", font=font,
                                 fill=1, anchor="mm")
        lines += bitmap_to_raster_lines(img, tape, shift)
        if i < len(shifts) - 1:
            lines += [bytes(BYTES_PER_LINE)] * gap
    return lines
