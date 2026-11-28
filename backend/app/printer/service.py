"""Printer service: combines SNMP status, TCP reachability and job transmission."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import protocol, snmp, transport
from .status import RasterStatus, parse_status

HR_PRINTER_STATUS = {1: "other", 2: "unknown", 3: "idle", 4: "printing", 5: "warmup"}


@dataclass
class PrinterSettings:
    host: str
    port: int = 9100
    snmp_community: str = "public"
    bind_interface: str | None = None


@dataclass
class PrinterSnapshot:
    """Everything known about the printer at one moment. `None` means unknown – never guessed."""
    host: str
    checked_at: float
    online: bool
    raw_port_open: bool | None = None
    snmp_ok: bool = False
    device: str | None = None
    serial: str | None = None
    firmware: str | None = None
    hr_status: str | None = None
    media_name: str | None = None
    raster: RasterStatus | None = None
    tape_key: str | None = None
    message: str | None = None
    capabilities: dict = field(default_factory=lambda: {
        "dpi": protocol.DPI, "dpi_high_res": protocol.DPI_HIGH, "head_pins": protocol.TOTAL_PINS,
        "auto_cut": True, "half_cut": True, "chain_printing": True, "mirror": True,
        "max_tape_mm": 36, "status_source": "SNMP (Brother private MIB)",
    })

    @property
    def busy(self) -> bool:
        return bool(self.raster and self.raster.printing) or self.hr_status == "printing"

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("host", "checked_at", "online", "raw_port_open", "snmp_ok", "device",
                                           "serial", "firmware", "hr_status", "media_name", "tape_key", "message",
                                           "capabilities")}
        d["busy"] = self.busy
        d["raster"] = self.raster.to_dict() if self.raster else None
        return d


def _text(v) -> str | None:
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace").strip() or None
    return None


class PrinterService:
    def __init__(self, settings: PrinterSettings, dry_run_dir: Path | None = None):
        self.settings = settings
        self.dry_run_dir = dry_run_dir
        self._cache: PrinterSnapshot | None = None
        self._lock = threading.Lock()

    def update_settings(self, settings: PrinterSettings) -> None:
        self.settings = settings
        self._cache = None

    def snapshot(self, max_age: float = 2.0, check_port: bool = False) -> PrinterSnapshot:
        with self._lock:
            if self._cache and time.time() - self._cache.checked_at < max_age and not check_port:
                return self._cache
            snap = self._query(check_port)
            self._cache = snap
            return snap

    def _query(self, check_port: bool) -> PrinterSnapshot:
        s = self.settings
        snap = PrinterSnapshot(host=s.host, checked_at=time.time(), online=False)
        if not s.host:
            snap.message = "Keine Drucker-Adresse eingestellt – bitte unter „Drucker“ die IP eintragen"
            return snap
        try:
            r = snmp.snmp_get(s.host, [snmp.OID_BROTHER_STATUS, snmp.OID_HR_DEVICE_DESCR, snmp.OID_HR_PRINTER_STATUS,
                                       snmp.OID_MEDIA_NAME, snmp.OID_SERIAL, snmp.OID_FIRMWARE],
                              community=s.snmp_community, timeout=1.5, retries=1)
            snap.snmp_ok = snap.online = True
            snap.device = _text(r.get(snmp.OID_HR_DEVICE_DESCR))
            snap.serial = _text(r.get(snmp.OID_SERIAL))
            fw = _text(r.get(snmp.OID_FIRMWARE))
            snap.firmware = fw.split("=", 1)[1].strip('"') if fw and "=" in fw else fw
            hr = r.get(snmp.OID_HR_PRINTER_STATUS)
            snap.hr_status = HR_PRINTER_STATUS.get(hr) if isinstance(hr, int) else None
            snap.media_name = _text(r.get(snmp.OID_MEDIA_NAME))
            raw = r.get(snmp.OID_BROTHER_STATUS)
            if isinstance(raw, bytes) and len(raw) == 32:
                snap.raster = parse_status(raw)
                tape = protocol.TZE_BY_STATUS_WIDTH.get(snap.raster.media_width_mm or -1)
                if tape and snap.raster.media_type_code not in (0x11, 0x17, 0x00, 0xFF):
                    snap.tape_key = tape.key
            else:
                snap.message = "Drucker antwortet, liefert aber keinen Brother-Statusblock"
        except snmp.SnmpError as e:
            snap.message = str(e)
        if check_port or not snap.online:
            snap.raw_port_open = transport.check_port(s.host, s.port, timeout=2.0, bind_interface=s.bind_interface)
            if snap.raw_port_open and not snap.online:
                snap.online = True
                snap.message = "Druckport erreichbar, aber kein Status per SNMP – Bandinformationen unbekannt"
        if not snap.online:
            snap.message = f"Drucker {s.host} ist nicht erreichbar – eingeschaltet und im Netzwerk?"
        return snap

    def send(self, data: bytes, job_id: str) -> None:
        if self.dry_run_dir is not None:
            self.dry_run_dir.mkdir(parents=True, exist_ok=True)
            (self.dry_run_dir / f"{job_id}.bin").write_bytes(data)
            return
        s = self.settings
        transport.send(s.host, data, s.port, timeout=15.0, bind_interface=s.bind_interface)
        self._cache = None
