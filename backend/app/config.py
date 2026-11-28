"""Static configuration from environment variables. Runtime-editable settings live in SQLite."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ASSET_DIR = APP_DIR / "assets"
FONT_DIR = ASSET_DIR / "fonts"


@dataclass(frozen=True)
class Config:
    data_dir: Path
    api_token: str | None        # optional bearer token for write endpoints (HA / scripts)
    dry_run: bool                # write print jobs to data/dryrun/ instead of the printer
    static_dir: Path | None      # built frontend (standalone mode); Apache serves it in production
    default_printer_host: str
    app_name: str = "Label Studio"   # shown in the UI; set by the operator, not editable in the UI
    ha_url: str = ""                  # Home Assistant base URL for the API
    ha_token: str = ""                # long-lived access token (config only, never exposed)
    ha_public_url: str = ""           # base URL for device links printed on labels

    @property
    def db_path(self) -> Path:
        return self.data_dir / "labelstudio.sqlite3"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "assets"


def _secret(name: str) -> str:
    """Value from NAME or from the file named in NAME_FILE (Docker secrets)."""
    path = os.environ.get(f"{name}_FILE")
    if path:
        try:
            return Path(path).read_text().strip()
        except OSError:
            return ""
    return os.environ.get(name, "").strip()


def load_config() -> Config:
    data = Path(os.environ.get("LS_DATA_DIR", Path.cwd() / "data")).resolve()
    static = os.environ.get("LS_STATIC_DIR")
    return Config(
        data_dir=data,
        api_token=os.environ.get("LS_API_TOKEN") or None,
        dry_run=os.environ.get("LS_DRY_RUN", "").lower() in ("1", "true", "yes"),
        static_dir=Path(static).resolve() if static else None,
        default_printer_host=os.environ.get("LS_PRINTER_HOST", ""),
        app_name=(os.environ.get("LS_APP_NAME") or "Label Studio").strip()[:60] or "Label Studio",
        ha_url=os.environ.get("LS_HA_URL", "").strip().rstrip("/"),
        ha_token=_secret("LS_HA_TOKEN"),
        ha_public_url=os.environ.get("LS_HA_PUBLIC_URL", "").strip().rstrip("/"),
    )
