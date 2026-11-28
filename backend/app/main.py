"""FastAPI entry point.

    uvicorn app.main:app --host 0.0.0.0 --port 8000 [--root-path /labels]
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .config import load_config
from .db import Database
from .jobs import PrintQueue
from .printer.service import PrinterService, PrinterSettings
from .integrations.homeassistant import TRIGGER_ENTITY, HAClient, HAPrintListener, HASettings
from .state import AppState, make_asset_loader, seed_templates

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app() -> FastAPI:
    config = load_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(config.db_path)
        seed_templates(db)
        printer = PrinterService(PrinterSettings(host=config.default_printer_host),
                                 dry_run_dir=config.data_dir / "dryrun" if config.dry_run else None)
        queue = PrintQueue(db, printer, make_asset_loader(config))
        ha = HAClient(HASettings(config.ha_url, config.ha_token, config.ha_public_url or None)
                      if config.ha_url and config.ha_token else None)
        st = AppState(config=config, db=db, printer=printer, queue=queue, ha=ha)
        st.apply_printer_settings()
        app.state.ls = st
        queue.start()
        if ha and os.environ.get("LS_HA_LISTEN", "1") != "0":
            from .api.routes import ha_print_from_event
            st.ha_events = HAPrintListener(ha.settings, lambda data, rid: ha_print_from_event(st, data, rid),
                                           os.environ.get("LS_HA_TRIGGER_ENTITY", TRIGGER_ENTITY))
            st.ha_events.start()
        yield
        if st.ha_events:
            st.ha_events.stop()
        queue.stop()
        db.close()

    app = FastAPI(title="Label Studio API", version="1.0.0", lifespan=lifespan,
                  description="Lokale REST-API für Etikettengestaltung und Direktdruck auf Brother PT-P900W "
                              "(natives Rasterprotokoll über TCP 9100, Status per SNMP).",
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.include_router(router, prefix="/api")

    if config.static_dir and config.static_dir.exists():
        index = config.static_dir / "index.html"
        app.mount("/assets", StaticFiles(directory=config.static_dir / "assets"), name="static-assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (config.static_dir / path).resolve()
            if path and f.is_file() and config.static_dir in f.parents:
                return FileResponse(f)
            return FileResponse(index)

    return app


app = create_app()
