"""Application wiring: shared services created once at startup."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image

from .config import Config
from .db import Database, now
from .integrations.homeassistant import HAClient
from .jobs import PrintQueue
from .printer.service import PrinterService, PrinterSettings
from .templates_seed import TEMPLATES

DEFAULT_SETTINGS = {
    "printer": {"host": None, "port": 9100, "snmp_community": "public", "bind_interface": None,
                "vertical_offset": 0},
    "defaults": {"tape": "12", "margin_mm": 2.0, "auto_cut": True, "half_cut": False, "chain": False},
}


@dataclass
class AppState:
    config: Config
    db: Database
    printer: PrinterService
    queue: PrintQueue
    ha: HAClient | None = None
    ha_events: object | None = None   # HAEventListener

    def settings(self) -> dict:
        s = {k: {**v, **(self.db.get_setting(k) or {})} for k, v in DEFAULT_SETTINGS.items()}
        s["printer"]["host"] = s["printer"]["host"] or self.config.default_printer_host
        return s

    def apply_printer_settings(self) -> None:
        p = self.settings()["printer"]
        self.queue.pin_shift = int(p.get("vertical_offset") or 0)
        self.printer.update_settings(PrinterSettings(host=p["host"], port=int(p["port"]),
                                                     snmp_community=p["snmp_community"],
                                                     bind_interface=p["bind_interface"] or None))


def seed_templates(db: Database) -> None:
    """Insert built-ins that were never seeded. Deleted built-ins stay deleted (tracked in settings)."""
    seeded = set(db.get_setting("seeded_templates", []))
    t = now()
    for tpl in TEMPLATES:
        if tpl["id"] in seeded:
            continue
        db.execute("INSERT OR IGNORE INTO templates(id,name,category,description,tags,document,builtin,created_at,"
                   "updated_at) VALUES(?,?,?,?,?,?,1,?,?)",
                   (tpl["id"], tpl["name"], tpl["category"], tpl["description"], json.dumps(tpl["tags"]),
                    json.dumps(tpl["document"]), t, t))
        seeded.add(tpl["id"])
    db.set_setting("seeded_templates", sorted(seeded))


def make_asset_loader(config: Config):
    @lru_cache(maxsize=64)
    def _load(asset_id: str) -> Image.Image:
        if not asset_id.isalnum():
            raise FileNotFoundError(asset_id)
        path = config.upload_dir / f"{asset_id}.png"
        if not path.exists():
            raise FileNotFoundError(asset_id)
        img = Image.open(path)
        img.load()
        return img

    def load(asset_id: str) -> Image.Image:
        return _load(asset_id).copy()

    load.cache_clear = _load.cache_clear  # type: ignore[attr-defined]
    return load
