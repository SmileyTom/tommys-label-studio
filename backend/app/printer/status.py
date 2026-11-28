"""Decoding of the 32-byte status block (section 4, 'ESC i S Status information request')."""
from __future__ import annotations

from dataclasses import asdict, dataclass

MODEL_CODES = {0x71: "PT-P900", 0x6F: "PT-P900W", 0x70: "PT-P950NW", 0x78: "PT-P910BT"}
# The manual prints PT-P900W as '"o" (69h)'; ASCII "o" is 6Fh, which the real device reports.

ERR1 = {
    0x01: ("no_media", "Kein Schriftband eingelegt"),
    0x02: ("end_of_media", "Schriftband ist zu Ende"),
    0x04: ("cutter_jam", "Schneidwerk blockiert"),
    0x08: ("weak_battery", "Akku schwach"),
    0x40: ("high_voltage_adapter", "Falsches Netzteil (Hochspannung)"),
}
ERR2 = {
    0x01: ("wrong_media", "Falsches Schriftband – Breite/Typ passt nicht zum Auftrag"),
    0x02: ("expansion_buffer_full", "Druckpuffer voll"),
    0x04: ("communication_error", "Kommunikationsfehler"),
    0x08: ("communication_buffer_full", "Kommunikationspuffer voll"),
    0x10: ("cover_open", "Abdeckung ist offen"),
    0x20: ("overheating", "Druckkopf überhitzt – bitte abkühlen lassen"),
    0x40: ("black_mark_not_detected", "Schwarzmarkierung nicht erkannt"),
    0x80: ("system_error", "Systemfehler des Druckers"),
}
EXT_ERR = {
    0x10: ("fle_tape_end", "FLe-Band zu Ende"),
    0x1D: ("high_res_error", "Hohe Auflösung/Entwurfsdruck mit diesem Band nicht möglich – zum Quittieren "
                             "die Ein/Aus-Taste am Drucker kurz drücken (LED blinkt orange)"),
    0x1E: ("adapter_error", "Netzteil wurde während des Drucks getrennt/verbunden"),
    0x21: ("incompatible_media", "Inkompatibles Schriftband"),
}
MEDIA_TYPE = {0x00: "Kein Band", 0x01: "Laminiertes Band", 0x03: "Nicht laminiertes Band",
              0x04: "Textilband", 0x11: "Schrumpfschlauch (2:1)", 0x13: "FLe-Band",
              0x14: "Flexibles ID-Band", 0x15: "Satinband", 0x17: "Schrumpfschlauch (3:1)",
              0xFF: "Inkompatibles Band"}
STATUS_TYPE = {0x00: "status_reply", 0x01: "printing_completed", 0x02: "error", 0x04: "turned_off",
               0x05: "notification", 0x06: "phase_change"}
# name, display hex (approximation for on-screen preview only)
TAPE_COLOR = {
    0x01: ("Weiß", "#ffffff"), 0x02: ("Andere", None), 0x03: ("Transparent", "#eef2f5"),
    0x04: ("Rot", "#d0312d"), 0x05: ("Blau", "#2f6fd6"), 0x06: ("Gelb", "#f8d548"),
    0x07: ("Grün", "#3faa5a"), 0x08: ("Schwarz", "#1c1c1e"), 0x09: ("Transparent (weiße Schrift)", "#eef2f5"),
    0x20: ("Matt weiß", "#f7f7f4"), 0x21: ("Matt transparent", "#eef2f5"), 0x22: ("Matt silber", "#c9ccd1"),
    0x23: ("Satin gold", "#d8b65e"), 0x24: ("Satin silber", "#cfd3d8"), 0x30: ("Blau (D)", "#2f6fd6"),
    0x31: ("Rot (D)", "#d0312d"), 0x40: ("Neon-Orange", "#ff8a1f"), 0x41: ("Neon-Gelb", "#e9ff3b"),
    0x50: ("Beerenpink (S)", "#d94f8a"), 0x51: ("Hellgrau (S)", "#c8c8c8"), 0x52: ("Limettengrün (S)", "#a6d45a"),
    0x60: ("Gelb (F)", "#f8d548"), 0x61: ("Pink (F)", "#f29bc0"), 0x62: ("Blau (F)", "#6aa7e8"),
    0x70: ("Weiß (Schrumpfschlauch)", "#ffffff"), 0x90: ("Weiß (Flex. ID)", "#ffffff"),
    0x91: ("Gelb (Flex. ID)", "#f8d548"), 0xF0: ("Reinigungsband", "#dddddd"), 0xF1: ("Schablone", "#dddddd"),
    0xFF: ("Inkompatibel", None),
}
TEXT_COLOR = {
    0x01: ("Weiß", "#ffffff"), 0x02: ("Andere", None), 0x04: ("Rot", "#c4161c"), 0x05: ("Blau", "#1f4fb8"),
    0x08: ("Schwarz", "#111111"), 0x0A: ("Gold", "#b8902f"), 0x62: ("Blau (F)", "#1f4fb8"),
    0xF0: ("Reinigung", None), 0xF1: ("Schablone", None), 0xFF: ("Inkompatibel", None),
}
NON_BLOCKING = {"communication_error"}

BATTERY = {0x00: "Voll", 0x01: "Halb", 0x02: "Niedrig", 0x03: "Muss geladen werden", 0x04: "Netzteil"}


@dataclass
class PrinterError:
    code: str
    message: str


@dataclass
class RasterStatus:
    raw_hex: str
    notices: list[PrinterError]
    model: str | None
    power: str | None
    errors: list[PrinterError]
    media_width_mm: int | None
    media_type: str | None
    media_type_code: int
    tape_color: str | None
    tape_color_hex: str | None
    text_color: str | None
    text_color_hex: str | None
    status_type: str
    printing: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _flags(value: int, table: dict) -> list[PrinterError]:
    return [PrinterError(*table[m]) for m in table if value & m]


def parse_status(raw: bytes) -> RasterStatus:
    if len(raw) != 32 or raw[0] != 0x80 or raw[1] != 0x20 or raw[2] != 0x42:
        raise ValueError("Kein gültiger Brother-Statusblock")
    errors = _flags(raw[8], ERR1) + _flags(raw[9], ERR2)
    # Hardware finding: after jobs with half cut the printer sets "communication error" although
    # everything printed correctly (LED stays green). It does not block printing -> notice only.
    notices = [e for e in errors if e.code in NON_BLOCKING]
    errors = [e for e in errors if e.code not in NON_BLOCKING]
    if raw[7]:
        errors.append(PrinterError(*EXT_ERR.get(raw[7], (f"ext_0x{raw[7]:02x}", f"Erweiterter Fehler 0x{raw[7]:02X}"))))
    tape = TAPE_COLOR.get(raw[24])
    text = TEXT_COLOR.get(raw[25])
    return RasterStatus(
        raw_hex=raw.hex(" "),
        notices=notices,
        model=MODEL_CODES.get(raw[4]),
        power=BATTERY.get(raw[6]),
        errors=errors,
        media_width_mm=raw[10] or None,
        media_type=MEDIA_TYPE.get(raw[11]),
        media_type_code=raw[11],
        tape_color=tape[0] if tape and raw[24] else None,
        tape_color_hex=tape[1] if tape else None,
        text_color=text[0] if text and raw[25] else None,
        text_color_hex=text[1] if text else None,
        status_type=STATUS_TYPE.get(raw[18], f"0x{raw[18]:02x}"),
        printing=raw[19] == 0x01,
    )
