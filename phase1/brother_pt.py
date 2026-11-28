"""Minimal, dependency-light driver for Brother PT-P900 series (PT-P900/P900W/P950NW).

Source of truth: Brother "Software Developer's Manual - Raster Command Reference
PT-P900/P900W/P950NW/P910BT", Version 1.02 (cv_ptp900_eng_raster_102.pdf).

Phase-1 proof of concept. Will be moved into the backend's `printer` package in Phase 2.
"""
from __future__ import annotations

import socket
import struct
import subprocess
from dataclasses import dataclass, field

TOTAL_PINS = 560
BYTES_PER_LINE = 70
DPI = 360

# Section 2.3.5 "Raster line" (TZe tape): width_mm -> (left margin pins, print area pins, right margin pins)
TZE_PINS: dict[float, tuple[int, int, int]] = {
    3.5: (248, 48, 264),
    6: (240, 64, 256),
    9: (219, 106, 235),
    12: (197, 150, 213),
    18: (155, 234, 171),
    24: (112, 320, 128),
    36: (45, 454, 61),
}
# Status byte 10 (media width in mm) -> nominal tape width. 3.5 mm is reported as 04h.
STATUS_WIDTH_TO_TAPE = {4: 3.5, 6: 6, 9: 9, 12: 12, 18: 18, 24: 24, 36: 36}

MIN_MARGIN_DOTS = 14      # 1 mm @ 360 dpi (2.3.3)
MAX_MARGIN_DOTS = 1800    # 127 mm
MIN_LENGTH_DOTS = 57      # 4 mm (2.3.4)
MAX_LENGTH_DOTS = 14173   # 1000 mm

MODEL_CODES = {0x71: "PT-P900", 0x6F: "PT-P900W", 0x70: "PT-P950NW", 0x78: "PT-P910BT"}
# NOTE: manual lists PT-P900W as '"o" (69h)', but ASCII "o" is 6Fh. Real device reports 6Fh.

ERR1 = {0x01: "No media", 0x02: "End of media", 0x04: "Cutter jam", 0x08: "Weak batteries",
        0x10: "Printer in use", 0x40: "High-voltage adapter"}
ERR2 = {0x01: "Replace media / wrong media", 0x02: "Expansion buffer full", 0x04: "Communication error",
        0x08: "Communication buffer full", 0x10: "Cover open", 0x20: "Overheating",
        0x40: "Black marking not detected", 0x80: "System error"}
EXT_ERR = {0x10: "FLe tape end", 0x1D: "High-resolution/draft printing error",
           0x1E: "Adapter pull/insert error", 0x21: "Incompatible media"}
MEDIA_TYPE = {0x00: "No media", 0x01: "Laminated tape", 0x03: "Non-laminated tape", 0x04: "Fabric tape",
              0x11: "Heat-shrink tube (HS 2:1)", 0x13: "FLe tape", 0x14: "Flexible ID tape",
              0x15: "Satin tape", 0x17: "Heat-shrink tube (HS 3:1)", 0xFF: "Incompatible tape"}
STATUS_TYPE = {0x00: "Reply to status request", 0x01: "Printing completed", 0x02: "Error occurred",
               0x04: "Turned off", 0x05: "Notification", 0x06: "Phase change"}
TAPE_COLOR = {0x01: "White", 0x02: "Other", 0x03: "Clear", 0x04: "Red", 0x05: "Blue", 0x06: "Yellow",
              0x07: "Green", 0x08: "Black", 0x09: "Clear (white text)", 0x20: "Matte White",
              0x21: "Matte Clear", 0x22: "Matte Silver", 0x23: "Satin Gold", 0x24: "Satin Silver",
              0x30: "Blue (D)", 0x31: "Red (D)", 0x40: "Fluorescent Orange", 0x41: "Fluorescent Yellow",
              0x50: "Berry Pink (S)", 0x51: "Light Gray (S)", 0x52: "Lime Green (S)", 0x60: "Yellow (F)",
              0x61: "Pink (F)", 0x62: "Blue (F)", 0x70: "White (Heat-shrink tube)", 0x90: "White (Flex. ID)",
              0x91: "Yellow (Flex. ID)", 0xF0: "Cleaning", 0xF1: "Stencil", 0xFF: "Incompatible"}
TEXT_COLOR = {0x01: "White", 0x02: "Other", 0x04: "Red", 0x05: "Blue", 0x08: "Black", 0x0A: "Gold",
              0x62: "Blue (F)", 0xF0: "Cleaning", 0xF1: "Stencil", 0xFF: "Incompatible"}
BATTERY = {0x00: "Full", 0x01: "Half", 0x02: "Low", 0x03: "Needs charging", 0x04: "AC adapter", 0xFF: "Unknown"}


def _bits(value: int, table: dict[int, str]) -> list[str]:
    return [name for mask, name in table.items() if value & mask]


@dataclass
class Status:
    raw: bytes
    model: str
    battery: str
    errors: list[str]
    media_width_mm: int
    tape_width: float | None
    media_type: str
    status_type: str
    phase: str
    tape_color: str
    text_color: str
    mode: int

    @property
    def ok(self) -> bool:
        return not self.errors

    @classmethod
    def parse(cls, raw: bytes) -> "Status":
        if len(raw) != 32 or raw[0] != 0x80 or raw[1] != 0x20 or raw[2] != 0x42:
            raise ValueError(f"Not a Brother 32-byte status block: {raw.hex(' ')}")
        errors = _bits(raw[8], ERR1) + _bits(raw[9], ERR2)
        if raw[7]:
            errors.append(EXT_ERR.get(raw[7], f"Extended error 0x{raw[7]:02X}"))
        return cls(
            raw=raw,
            model=MODEL_CODES.get(raw[4], f"unknown (0x{raw[4]:02X})"),
            battery=BATTERY.get(raw[6], f"unknown (0x{raw[6]:02X})"),
            errors=errors,
            media_width_mm=raw[10],
            tape_width=STATUS_WIDTH_TO_TAPE.get(raw[10]),
            media_type=MEDIA_TYPE.get(raw[11], f"unknown (0x{raw[11]:02X})"),
            status_type=STATUS_TYPE.get(raw[18], f"unknown (0x{raw[18]:02X})"),
            phase="Printing" if raw[19] == 1 else "Editing / ready",
            tape_color=TAPE_COLOR.get(raw[24], f"unknown (0x{raw[24]:02X})"),
            text_color=TEXT_COLOR.get(raw[25], f"unknown (0x{raw[25]:02X})"),
            mode=raw[15],
        )


# --------------------------------------------------------------------------- status transport

BROTHER_STATUS_OID = "1.3.6.1.4.1.2435.3.3.9.1.6.1.0"


def read_status_snmp(host: str, community: str = "public", clientaddr: str | None = None,
                     timeout: int = 3) -> Status:
    """Read the 32-byte raster status block via SNMP.

    Over TCP/9100 the PT-P900W does not answer ESC i S (verified on real hardware),
    but it exposes the identical block in its private MIB.
    """
    cmd = ["snmpget", "-v2c", "-c", community, "-t", str(timeout), "-r", "1", "-Oqv", "-Ox"]
    if clientaddr:
        cmd.append(f"--clientaddr={clientaddr}")
    cmd += [host, BROTHER_STATUS_OID]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout * 3 + 2)
    if out.returncode != 0:
        raise ConnectionError(out.stderr.strip() or "SNMP request failed")
    hexstr = out.stdout.replace('"', "").split()
    return Status.parse(bytes(int(h, 16) for h in hexstr))


# --------------------------------------------------------------------------- command builders

def cmd_invalidate(n: int = 200) -> bytes:
    return b"\x00" * n


def cmd_initialize() -> bytes:
    return b"\x1b@"


def cmd_raster_mode() -> bytes:
    return b"\x1bia\x01"


def cmd_print_information(raster_lines: int, width_mm: int, page: int = 2,
                          check_width: bool = True, recover: bool = True) -> bytes:
    PI_WIDTH, PI_RECOVER = 0x04, 0x80
    n1 = (PI_WIDTH if check_width else 0) | (PI_RECOVER if recover else 0)
    return b"\x1biz" + struct.pack("<BBBBIBB", n1, 0x00, width_mm, 0x00, raster_lines, page, 0)


def cmd_various_mode(auto_cut: bool = True, mirror: bool = False) -> bytes:
    return b"\x1biM" + bytes([(0x40 if auto_cut else 0) | (0x80 if mirror else 0)])


def cmd_cut_each(n: int = 1) -> bytes:
    if not 0 <= n <= 255:
        raise ValueError("cut each must be 0..255")
    return b"\x1biA" + bytes([n])


def cmd_advanced_mode(half_cut: bool = False, chain: bool = False, high_res: bool = False,
                      draft: bool = False, special_tape: bool = False) -> bytes:
    n = ((0x01 if draft else 0) | (0x04 if half_cut else 0) | (0x00 if chain else 0x08)
         | (0x10 if special_tape else 0) | (0x40 if high_res else 0))
    return b"\x1biK" + bytes([n])


def cmd_margin(dots: int) -> bytes:
    return b"\x1bid" + struct.pack("<H", dots)


def cmd_compression(tiff: bool) -> bytes:
    return b"M" + bytes([2 if tiff else 0])


def packbits(data: bytes) -> bytes:
    """TIFF PackBits encoder (section 'M Select compression mode')."""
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
        while i < n and i - start < 128:
            if i + 1 < n and data[i] == data[i + 1]:
                break
            i += 1
        out += bytes([i - start - 1]) + data[start:i]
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


# --------------------------------------------------------------------------- raster

def image_to_raster_lines(img, tape_mm: float, pin_offset: int | None = None) -> list[bytes]:
    """Convert a 1-bit PIL image to raster lines.

    Image orientation: x = along the tape (feed direction, one raster line per column),
    y = across the tape. Image height must equal the print-area pins of the tape.
    Row 0 is mapped to pin (left margin), MSB of byte 0 = pin 0.
    """
    left, area, _right = TZE_PINS[tape_mm]
    if img.height != area:
        raise ValueError(f"Image height {img.height} != printable pins {area} for {tape_mm} mm tape")
    offset = left if pin_offset is None else pin_offset
    img = img.convert("1")
    px = img.load()
    lines = []
    for x in range(img.width):
        bits = 0
        for y in range(img.height):
            if px[x, y] == 0:  # black -> dot on
                bits |= 1 << (TOTAL_PINS - 1 - (offset + y))
        lines.append(bits.to_bytes(BYTES_PER_LINE, "big"))
    return lines


@dataclass
class JobOptions:
    tape_mm: float
    auto_cut: bool = True
    half_cut: bool = False
    chain: bool = False
    mirror: bool = False
    margin_dots: int = MIN_MARGIN_DOTS
    compress: bool = True
    copies: int = 1


def build_job(pages: list[list[bytes]], opts: JobOptions) -> bytes:
    if opts.tape_mm not in TZE_PINS:
        raise ValueError(f"Unsupported tape width {opts.tape_mm}")
    if not MIN_MARGIN_DOTS <= opts.margin_dots <= MAX_MARGIN_DOTS:
        raise ValueError(f"margin must be {MIN_MARGIN_DOTS}..{MAX_MARGIN_DOTS} dots")
    width_byte = 4 if opts.tape_mm == 3.5 else int(opts.tape_mm)
    pages = [p for p in pages for _ in range(opts.copies)]
    out = bytearray(cmd_invalidate() + cmd_initialize())
    for i, lines in enumerate(pages):
        if not MIN_LENGTH_DOTS <= len(lines) <= MAX_LENGTH_DOTS:
            raise ValueError(f"page {i}: length {len(lines)} dots outside {MIN_LENGTH_DOTS}..{MAX_LENGTH_DOTS}")
        if any(len(l) != BYTES_PER_LINE for l in lines):
            raise ValueError("raster lines must be 70 bytes")
        last = i == len(pages) - 1
        page_kind = 2 if last else (0 if i == 0 else 1)
        if len(pages) == 1:
            page_kind = 2
        out += cmd_raster_mode()
        out += cmd_print_information(len(lines), width_byte, page_kind)
        out += cmd_various_mode(opts.auto_cut, opts.mirror)
        if opts.auto_cut:
            out += cmd_cut_each(1)
        out += cmd_advanced_mode(half_cut=opts.half_cut, chain=opts.chain)
        out += cmd_margin(opts.margin_dots)
        out += cmd_compression(opts.compress)
        for l in lines:
            if opts.compress:
                if not any(l):
                    out += b"Z"
                else:
                    c = packbits(l)
                    out += b"G" + struct.pack("<H", len(c)) + c
            else:
                out += b"G" + struct.pack("<H", BYTES_PER_LINE) + l
        out += b"\x1a" if last else b"\x0c"
    return bytes(out)


# --------------------------------------------------------------------------- transport

IP_BOUND_IF = 25  # macOS: bind socket to a specific interface


def send_raw(host: str, data: bytes, port: int = 9100, iface: str | None = None,
             timeout: float = 10.0, read_back: float = 3.0) -> bytes:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if iface:
            s.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, socket.if_nametoindex(iface))
        s.settimeout(timeout)
        s.connect((host, port))
        s.sendall(data)
        s.settimeout(read_back)
        back = b""
        try:
            while True:
                d = s.recv(256)
                if not d:
                    break
                back += d
        except socket.timeout:
            pass
        return back
    finally:
        s.close()
