"""REST API (mounted under /api). OpenAPI docs: /api/docs."""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from ..config import FONT_DIR
from ..db import now
from ..jobs import JobError, PrintOptions, job_to_dict
from ..printer import protocol
from ..render import engine, fonts
from ..render.model import LabelDocument
from ..state import AppState

router = APIRouter()


def state(request: Request) -> AppState:
    return request.app.state.ls


def require_token(request: Request) -> None:
    token = request.app.state.ls.config.api_token
    if not token:
        return
    supplied = request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")
    if supplied != token:
        raise HTTPException(401, "API-Token fehlt oder ist falsch")


write = [Depends(require_token)]


def http_error(e: Exception, status: int = 422) -> HTTPException:
    detail: dict[str, Any] = {"message": str(e)}
    if isinstance(e, engine.RenderError) and e.element_id:
        detail["element_id"] = e.element_id
    if isinstance(e, JobError):
        detail["code"] = e.code
    return HTTPException(status, detail)


# =========================================================================== meta

@router.get("/health", tags=["meta"])
def health():
    return {"ok": True}


@router.get("/app", tags=["meta"], summary="Anzeigename und Version der Instanz (per LS_APP_NAME konfigurierbar)")
def app_info(s: AppState = Depends(state)):
    return {"name": s.config.app_name, "version": "1.1.0"}


@router.get("/tapes", tags=["meta"], summary="Unterstützte Bänder und ihre Druckgeometrie")
def tapes():
    return [{"key": t.key, "label": t.label, "width_mm": t.width_mm, "family": t.family,
             "width_dots": t.width_dots, "print_dots": t.print_dots, "offset_dots": t.offset_dots,
             "print_mm": round(t.print_mm, 2), "offset_mm": round(t.offset_dots / protocol.DPI * 25.4, 3),
             "physical_mm": round(t.width_dots / protocol.DPI * 25.4, 3)} for t in protocol.TAPES.values()]


@router.get("/fonts", tags=["meta"])
def font_catalog():
    return fonts.catalog()


@router.get("/fonts/file/{name}", tags=["meta"], include_in_schema=False)
def font_file(name: str):
    allowed = {f.file for f in fonts.FAMILIES.values()} | {f.italic_file for f in fonts.FAMILIES.values()} | {fonts.ICON_FONT}
    if name not in allowed:
        raise HTTPException(404)
    return FileResponse(FONT_DIR / name, media_type="font/ttf", headers={"Cache-Control": "public, max-age=604800"})


@router.get("/icons", tags=["meta"], summary="Material-Symbols-Namen durchsuchen")
def icons(q: str = "", limit: int = Query(120, le=500)):
    names = fonts.icon_codepoints()
    q = q.strip().lower().replace(" ", "_")
    hits = [n for n in names if q in n] if q else list(names)
    hits.sort(key=lambda n: (not n.startswith(q), len(n), n))
    return [{"name": n, "codepoint": names[n]} for n in hits[:limit]]


@router.get("/icons/{name}.png", tags=["meta"], include_in_schema=False)
def icon_png(name: str, size: int = Query(48, ge=12, le=256), filled: bool = False):
    from PIL import ImageDraw
    cp = fonts.icon_codepoints().get(name)
    if cp is None:
        raise HTTPException(404)
    img = Image.new("LA", (size, size), (0, 0))
    ImageDraw.Draw(img).text((size / 2, size / 2), chr(cp), font=fonts.get_icon_font(size, filled, 400),
                             fill=(0, 255), anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


# =========================================================================== printer

@router.get("/printer/status", tags=["printer"], summary="Live-Status des Druckers (unbekannte Werte = null)")
def printer_status(s: AppState = Depends(state), refresh: bool = False):
    snap = s.printer.snapshot(max_age=0 if refresh else 3, check_port=refresh)
    d = snap.to_dict()
    d["queue"] = {"current": s.queue.current,
                  "queued": s.db.one("SELECT COUNT(*) n FROM jobs WHERE status='queued'")["n"]}
    return d


class CalibrateIn(BaseModel):
    shifts: list[int] | None = Field(None, max_length=9, description="Zu testende Versätze in Punkten; "
                                     "Standard: aktueller Wert -8 … +16 in 4er-Schritten")


@router.post("/printer/calibrate", tags=["printer"], dependencies=write,
             summary="Kalibrierstreifen drucken (vertikale Lage des Druckbilds auf dem Band)")
def calibrate(body: CalibrateIn, s: AppState = Depends(state)):
    from ..printer.transport import TransportError
    current = int(s.settings()["printer"].get("vertical_offset") or 0)
    shifts = body.shifts or [current + d for d in (-8, -4, 0, 4, 8, 12, 16)]
    if any(abs(x) > protocol.MAX_PIN_SHIFT for x in shifts):
        raise HTTPException(422, {"message": f"Versätze müssen zwischen ±{protocol.MAX_PIN_SHIFT} liegen"})
    if s.queue.current:
        raise HTTPException(409, {"message": "Es wird gerade gedruckt – bitte kurz warten"})
    dry = s.printer.dry_run_dir is not None
    snap = s.printer.snapshot(max_age=0)
    if not snap.online and not dry:
        raise HTTPException(503, {"message": snap.message or "Drucker nicht erreichbar"})
    if snap.busy:
        raise HTTPException(409, {"message": "Drucker ist beschäftigt"})
    if snap.raster and snap.raster.errors:
        raise HTTPException(409, {"message": "Drucker meldet: " + "; ".join(e.message for e in snap.raster.errors)})
    tape = protocol.TAPES[snap.tape_key or s.settings()["defaults"]["tape"]]
    lines = protocol.calibration_lines(tape, shifts)
    data = _calibration_job(lines, tape)
    try:
        s.printer.send(data, "calibration")
    except TransportError as e:
        raise HTTPException(502, {"message": str(e)})
    return {"shifts": shifts, "current": current, "tape": tape.key,
            "length_mm": round(len(lines) / protocol.DPI * 25.4 + 4, 1)}


def _calibration_job(lines: list[bytes], tape) -> bytes:
    """Like build_job, but without the print-area check – the strip deliberately prints shifted bands."""
    out = bytearray(protocol.cmd_invalidate() + protocol.cmd_initialize() + protocol.cmd_raster_mode())
    out += protocol.cmd_print_information(len(lines), tape, 2)
    out += protocol.cmd_various_mode(True) + protocol.cmd_cut_each(1) + protocol.cmd_advanced_mode()
    out += protocol.cmd_margin(protocol.mm_to_dots(2)) + protocol.cmd_compression(True)
    for line in lines:
        if not any(line):
            out += b"Z"
        else:
            c = protocol.packbits(line)
            out += b"G" + len(c).to_bytes(2, "little") + c
    return bytes(out + protocol.PRINT_FEED)


# =========================================================================== settings

class SettingsIn(BaseModel):
    printer: dict | None = None
    defaults: dict | None = None


@router.get("/settings", tags=["settings"])
def get_settings(s: AppState = Depends(state)):
    return s.settings()


@router.put("/settings", tags=["settings"], dependencies=write)
def put_settings(body: SettingsIn, s: AppState = Depends(state)):
    if body.printer is not None:
        p = {k: body.printer[k] for k in ("host", "port", "snmp_community", "bind_interface", "vertical_offset")
             if k in body.printer}
        if "vertical_offset" in p:
            try:
                p["vertical_offset"] = int(p["vertical_offset"])
            except (TypeError, ValueError):
                raise HTTPException(422, {"message": "Versatz muss eine ganze Zahl sein"})
            if abs(p["vertical_offset"]) > protocol.MAX_PIN_SHIFT:
                raise HTTPException(422, {"message": f"Versatz muss zwischen -{protocol.MAX_PIN_SHIFT} und {protocol.MAX_PIN_SHIFT} liegen"})
        if "host" in p and not str(p["host"]).strip():
            raise HTTPException(422, {"message": "Drucker-Adresse darf nicht leer sein"})
        if "port" in p and not 1 <= int(p["port"]) <= 65535:
            raise HTTPException(422, {"message": "Ungültiger Port"})
        s.db.set_setting("printer", {**(s.db.get_setting("printer") or {}), **p})
        s.apply_printer_settings()
    if body.defaults is not None:
        if "tape" in body.defaults and body.defaults["tape"] not in protocol.TAPES:
            raise HTTPException(422, {"message": "Unbekannte Bandbreite"})
        s.db.set_setting("defaults", {**(s.db.get_setting("defaults") or {}), **body.defaults})
    return s.settings()


# =========================================================================== rendering

class PreviewIn(BaseModel):
    document: LabelDocument
    variables: dict[str, Any] = Field(default_factory=dict)
    scale: int = Field(3, ge=1, le=8)
    tape_color: str | None = None
    text_color: str | None = None


def _colors(s: AppState, tape_key: str, tape_color: str | None, text_color: str | None) -> tuple[str, str]:
    if tape_color and text_color:
        return tape_color, text_color
    snap = s.printer._cache  # don't block a preview on the network – use the last known status
    if snap and snap.raster and snap.tape_key == tape_key:
        return (tape_color or snap.raster.tape_color_hex or "#ffffff",
                text_color or snap.raster.text_color_hex or "#111111")
    return tape_color or "#ffffff", text_color or "#111111"


@router.post("/render/preview", tags=["render"], summary="Exakte Druckvorschau (aus den echten Druckpunkten)")
def render_preview(body: PreviewIn, s: AppState = Depends(state)):
    try:
        res = engine.render(body.document, {k: str(v) for k, v in body.variables.items()},
                            s.queue.asset_loader)
    except (engine.RenderError, fonts.FontError) as e:
        raise http_error(e)
    tape_hex, ink_hex = _colors(s, body.document.tape, body.tape_color, body.text_color)
    img = engine.preview_image(res, tape_hex, ink_hex, scale=body.scale)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=3)
    return {
        "image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
        "width_px": img.width, "height_px": img.height,
        "total_length_mm": res.total_length_mm,
        "print_length_mm": round(res.bitmap.width / (protocol.DPI_HIGH if res.high_res else protocol.DPI) * 25.4, 2),
        "raster_lines": res.bitmap.width, "warnings": res.warnings,
        "placeholders": engine.placeholders_in(body.document),
        "tape_color": tape_hex, "text_color": ink_hex,
    }


@router.post("/render/png", tags=["render"], summary="Druckbitmap (1 Bit) als PNG", response_class=Response)
def render_png(body: PreviewIn, s: AppState = Depends(state)):
    try:
        res = engine.render(body.document, {k: str(v) for k, v in body.variables.items()}, s.queue.asset_loader)
    except (engine.RenderError, fonts.FontError) as e:
        raise http_error(e)
    buf = io.BytesIO()
    res.bitmap.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


class AdaptIn(BaseModel):
    document: LabelDocument
    tape: str


@router.post("/render/adapt", tags=["render"], summary="Etikett proportional auf eine andere Bandbreite skalieren")
def adapt(body: AdaptIn):
    old = protocol.TAPES.get(body.document.tape)
    new = protocol.TAPES.get(body.tape)
    if not old or not new:
        raise HTTPException(422, {"message": "Unbekannte Bandbreite"})
    o_off, n_off = old.offset_dots / protocol.DPI * 25.4, new.offset_dots / protocol.DPI * 25.4
    f = new.print_mm / old.print_mm
    d = body.document.model_dump(mode="json")
    for el in d["elements"]:
        el["x"] = d["margin_mm"] + (el["x"] - d["margin_mm"]) * f
        el["y"] = n_off + (el["y"] - o_off) * f
        if el["type"] == "line":
            el["x2"] = d["margin_mm"] + (el["x2"] - d["margin_mm"]) * f
            el["y2"] = n_off + (el["y2"] - o_off) * f
            el["stroke_mm"] = max(0.1, el["stroke_mm"] * f)
            continue
        el["w"] *= f
        el["h"] *= f
        for k in ("size_pt", "stroke_mm", "radius_mm"):
            if k in el and el[k]:
                el[k] = el[k] * f
    if d["length_mm"]:
        d["length_mm"] = round(2 * d["margin_mm"] + (d["length_mm"] - 2 * d["margin_mm"]) * f, 2)
    d["tape"] = new.key
    return LabelDocument.model_validate(d)


# =========================================================================== templates

class TemplateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    category: str = "Eigene"
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    document: LabelDocument
    favorite: bool = False


def _tpl(row: dict) -> dict:
    return {**{k: row[k] for k in ("id", "name", "category", "description", "builtin", "created_at", "updated_at")},
            "favorite": bool(row["favorite"]), "tags": json.loads(row["tags"]),
            # normalised: every element carries all fields with defaults (editor relies on it)
            "document": LabelDocument.model_validate(json.loads(row["document"])).model_dump(mode="json")}


@router.get("/templates", tags=["templates"])
def list_templates(s: AppState = Depends(state), category: str | None = None):
    sql, args = "SELECT * FROM templates", ()
    if category:
        sql, args = sql + " WHERE category=?", (category,)
    return [_tpl(r) for r in s.db.all(sql + " ORDER BY favorite DESC, category, name", args)]


@router.get("/templates/{tid}", tags=["templates"])
def get_template(tid: str, s: AppState = Depends(state)):
    row = s.db.one("SELECT * FROM templates WHERE id=?", (tid,))
    if not row:
        raise HTTPException(404, {"message": "Vorlage nicht gefunden"})
    return _tpl(row)


@router.post("/templates", tags=["templates"], dependencies=write, status_code=201)
def create_template(body: TemplateIn, s: AppState = Depends(state)):
    tid, t = uuid.uuid4().hex[:12], now()
    s.db.execute("INSERT INTO templates(id,name,category,description,tags,document,builtin,favorite,created_at,"
                 "updated_at) VALUES(?,?,?,?,?,?,0,?,?,?)",
                 (tid, body.name, body.category or "Eigene", body.description, json.dumps(body.tags),
                  body.document.model_dump_json(), int(body.favorite), t, t))
    return get_template(tid, s)


@router.put("/templates/{tid}", tags=["templates"], dependencies=write)
def update_template(tid: str, body: TemplateIn, s: AppState = Depends(state)):
    cur = s.db.execute("UPDATE templates SET name=?,category=?,description=?,tags=?,document=?,favorite=?,"
                       "updated_at=? WHERE id=?",
                       (body.name, body.category or "Eigene", body.description, json.dumps(body.tags),
                        body.document.model_dump_json(), int(body.favorite), now(), tid))
    if not cur.rowcount:
        raise HTTPException(404, {"message": "Vorlage nicht gefunden"})
    return get_template(tid, s)


@router.post("/templates/{tid}/duplicate", tags=["templates"], dependencies=write, status_code=201)
def duplicate_template(tid: str, s: AppState = Depends(state)):
    src = get_template(tid, s)
    return create_template(TemplateIn(name=f"{src['name']} (Kopie)", category=src["category"],
                                      description=src["description"], tags=src["tags"],
                                      document=LabelDocument.model_validate(src["document"])), s)


@router.delete("/templates/{tid}", tags=["templates"], dependencies=write, status_code=204)
def delete_template(tid: str, s: AppState = Depends(state)):
    if not s.db.execute("DELETE FROM templates WHERE id=?", (tid,)).rowcount:
        raise HTTPException(404, {"message": "Vorlage nicht gefunden"})


@router.post("/templates/restore-builtin", tags=["templates"], dependencies=write,
             summary="Gelöschte Standardvorlagen wiederherstellen")
def restore_builtin(s: AppState = Depends(state)):
    from ..state import seed_templates
    s.db.set_setting("seeded_templates", [r["id"] for r in s.db.all("SELECT id FROM templates WHERE builtin=1")])
    seed_templates(s.db)
    return {"ok": True}


# =========================================================================== printing & jobs

class PrintIn(BaseModel):
    """Either `document` or `template_id`. `variables` fill placeholders of a single label;
    `rows` (list of variable sets) create one label per row (batch printing)."""
    document: LabelDocument | None = None
    template_id: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    rows: list[dict[str, Any]] | None = None
    copies: int = Field(1, ge=1, le=99)
    auto_cut: bool | None = None
    half_cut: bool | None = None
    chain: bool | None = None
    title: str | None = None
    request_id: str | None = Field(None, max_length=80,
                                   description="Idempotenzschlüssel: gleiche ID → kein zweiter Druck")
    force: bool = Field(False, description="Duplikatschutz (gleicher Inhalt innerhalb 10 s) übergehen")
    source: str = "api"


@router.post("/print", tags=["print"], dependencies=write, status_code=202,
             summary="Druckauftrag in die Warteschlange stellen")
def print_label(body: PrintIn, s: AppState = Depends(state)):
    doc, tid, title = body.document, body.template_id, body.title
    if doc is None:
        if not tid:
            raise HTTPException(422, {"message": "document oder template_id angeben"})
        tpl = get_template(tid, s)
        doc = LabelDocument.model_validate(tpl["document"])
        title = title or tpl["name"]
    if body.rows is not None and not body.rows:
        raise HTTPException(422, {"message": "Keine Datensätze für den Seriendruck"})
    rows = [{k: str(v) for k, v in r.items()} for r in (body.rows or [body.variables])]
    defaults = s.settings()["defaults"]
    opts = PrintOptions(copies=body.copies,
                        auto_cut=defaults["auto_cut"] if body.auto_cut is None else body.auto_cut,
                        half_cut=defaults["half_cut"] if body.half_cut is None else body.half_cut,
                        chain=defaults["chain"] if body.chain is None else body.chain)
    if not title:
        first = next((e for e in doc.elements if getattr(e, "type", "") == "text"), None)
        title = engine.substitute(first.text, {**doc.variables, **rows[0]}).replace("\n", " ") if first else "Etikett"
    try:
        job, dup = s.queue.submit(document=doc, rows=rows, options=opts, source=body.source[:20], title=title,
                                  template_id=tid, request_id=body.request_id, force=body.force)
    except JobError as e:
        raise http_error(e)
    return {"job": job, "duplicate": dup}


@router.get("/jobs", tags=["print"], summary="Warteschlange und Druckhistorie")
def list_jobs(s: AppState = Depends(state), limit: int = Query(50, le=500), offset: int = 0,
              status: str | None = None):
    sql, args = "SELECT * FROM jobs", []
    if status:
        sql += " WHERE status=?"
        args.append(status)
    rows = s.db.all(sql + " ORDER BY created_at DESC LIMIT ? OFFSET ?", (*args, limit, offset))
    total = s.db.one("SELECT COUNT(*) n FROM jobs" + (" WHERE status=?" if status else ""), tuple(args))["n"]
    return {"items": [job_to_dict(r) for r in rows], "total": total}


@router.get("/jobs/{jid}", tags=["print"])
def get_job(jid: str, s: AppState = Depends(state)):
    row = s.db.one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not row:
        raise HTTPException(404, {"message": "Auftrag nicht gefunden"})
    return job_to_dict(row, full=True)


@router.post("/jobs/{jid}/reprint", tags=["print"], dependencies=write, status_code=202)
def reprint(jid: str, s: AppState = Depends(state), request_id: str | None = None):
    row = s.db.one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not row:
        raise HTTPException(404, {"message": "Auftrag nicht gefunden"})
    try:
        job, dup = s.queue.submit(document=LabelDocument.model_validate(json.loads(row["document"])),
                                  rows=json.loads(row["rows"]), options=PrintOptions.from_dict(json.loads(row["options"])),
                                  source="reprint", title=row["title"], template_id=row["template_id"],
                                  request_id=request_id, reprint_of=jid, force=True)
    except JobError as e:
        raise http_error(e)
    return {"job": job, "duplicate": dup}


@router.delete("/jobs/{jid}", tags=["print"], dependencies=write, summary="Wartenden Auftrag abbrechen")
def cancel_job(jid: str, s: AppState = Depends(state)):
    if not s.queue.cancel(jid):
        raise HTTPException(409, {"message": "Nur wartende Aufträge können abgebrochen werden"})
    return {"ok": True}


# =========================================================================== batch

@router.post("/batch/parse-csv", tags=["batch"], summary="CSV einlesen (Trennzeichen automatisch)")
async def parse_csv(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(413, {"message": "CSV-Datei ist größer als 2 MB"})
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise HTTPException(422, {"message": "CSV enthält keine Kopfzeile"})
    columns = [c.strip() for c in reader.fieldnames if c and c.strip()]
    rows = []
    for r in reader:
        row = {(k or "").strip(): (v or "").strip() for k, v in r.items() if k and k.strip()}
        if any(row.values()):
            rows.append(row)
    if len(rows) > 500:
        raise HTTPException(422, {"message": "Maximal 500 Zeilen pro Seriendruck"})
    return {"columns": columns, "rows": rows, "delimiter": dialect.delimiter}


# =========================================================================== assets

@router.get("/assets", tags=["assets"])
def list_assets(s: AppState = Depends(state)):
    return s.db.all("SELECT * FROM assets ORDER BY created_at DESC")


@router.post("/assets", tags=["assets"], dependencies=write, status_code=201,
             summary="Grafik/Logo hochladen (PNG, JPG, WebP, GIF)")
async def upload_asset(file: UploadFile = File(...), s: AppState = Depends(state)):
    raw = await file.read()
    if len(raw) > 15_000_000:
        raise HTTPException(413, {"message": "Datei ist größer als 15 MB"})
    try:
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img)
        img.thumbnail((2400, 2400))
        img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("L")
    except Exception:
        raise HTTPException(422, {"message": "Bildformat nicht unterstützt (PNG, JPG, WebP, GIF)"})
    aid = uuid.uuid4().hex[:16]
    s.config.upload_dir.mkdir(parents=True, exist_ok=True)
    img.save(s.config.upload_dir / f"{aid}.png")
    s.db.execute("INSERT INTO assets(id,filename,mime,width,height,created_at) VALUES(?,?,?,?,?,?)",
                 (aid, (file.filename or "grafik")[:120], "image/png", img.width, img.height, now()))
    return s.db.one("SELECT * FROM assets WHERE id=?", (aid,))


@router.get("/assets/{aid}", tags=["assets"])
def get_asset(aid: str, s: AppState = Depends(state)):
    path = s.config.upload_dir / f"{aid}.png"
    if not aid.isalnum() or not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@router.delete("/assets/{aid}", tags=["assets"], dependencies=write, status_code=204)
def delete_asset(aid: str, s: AppState = Depends(state)):
    if not aid.isalnum() or not s.db.execute("DELETE FROM assets WHERE id=?", (aid,)).rowcount:
        raise HTTPException(404)
    (s.config.upload_dir / f"{aid}.png").unlink(missing_ok=True)
    s.queue.asset_loader.cache_clear()


# =========================================================================== Home Assistant

def _ha(s: AppState):
    if not s.ha or not s.ha.configured:
        raise HTTPException(503, {"message": "Home Assistant ist nicht eingerichtet. LS_HA_URL und LS_HA_TOKEN "
                                             "in der Konfiguration setzen.", "code": "ha_not_configured"})
    return s.ha


@router.get("/ha/status", tags=["homeassistant"], summary="Ist Home Assistant eingerichtet und erreichbar?")
def ha_status(s: AppState = Depends(state)):
    if not s.ha or not s.ha.configured:
        return {"configured": False, "connected": False, "message": "Nicht eingerichtet (LS_HA_URL / LS_HA_TOKEN)"}
    from ..integrations.homeassistant import HAError
    events = s.ha_events.status() if s.ha_events else {"state": "disabled"}
    try:
        _, meta = s.ha.devices()
        return {"configured": True, "connected": True, "url": s.config.ha_public_url or s.config.ha_url,
                "events": events, **meta}
    except HAError as e:
        return {"configured": True, "connected": False, "url": s.config.ha_url, "message": str(e), "events": events}


@router.get("/ha/devices", tags=["homeassistant"],
            summary="Geräte aus Home Assistant mit Etikettenfeldern (Name, Raum, Typ, IP, MAC, Link)")
def ha_devices(s: AppState = Depends(state), refresh: bool = False):
    from ..integrations.homeassistant import HAError
    try:
        devs, meta = _ha(s).devices(refresh=refresh)
    except HAError as e:
        raise HTTPException(502, {"message": str(e), "code": "ha_error"})
    return {"items": [d.to_dict() for d in devs], **meta}


@router.get("/ha/devices/{device_id}", tags=["homeassistant"])
def ha_device(device_id: str, s: AppState = Depends(state)):
    from ..integrations.homeassistant import HAError
    try:
        return _ha(s).device(device_id).to_dict()
    except HAError as e:
        raise HTTPException(404, {"message": str(e), "code": "ha_device_not_found"})


class HAPrintIn(BaseModel):
    """Print labels for Home Assistant devices. Values come from HA; `overrides` win per field."""
    device_ids: list[str] = Field(..., min_length=1, max_length=200)
    template_id: str = "builtin-ha-device"
    overrides: dict[str, Any] = Field(default_factory=dict)
    copies: int = Field(1, ge=1, le=99)
    auto_cut: bool | None = None
    half_cut: bool | None = None
    chain: bool | None = None
    request_id: str | None = Field(None, max_length=80)
    force: bool = False


@router.post("/ha/print", tags=["homeassistant"], dependencies=write, status_code=202,
             summary="Etiketten für Home-Assistant-Geräte drucken (z. B. aus einem HA-Skript)")
def ha_print(body: HAPrintIn, s: AppState = Depends(state)):
    from ..integrations.homeassistant import HAError
    client = _ha(s)
    rows = []
    for did in body.device_ids:
        try:
            dev = client.device(did)
        except HAError as e:
            raise HTTPException(404, {"message": str(e), "code": "ha_device_not_found"})
        rows.append({**dev.variables(), **{k: str(v) for k, v in body.overrides.items()}})
    names = ", ".join(r["name"] for r in rows[:3]) + (" …" if len(rows) > 3 else "")
    return print_label(PrintIn(template_id=body.template_id, rows=rows, copies=body.copies,
                               auto_cut=body.auto_cut, half_cut=body.half_cut, chain=body.chain,
                               request_id=body.request_id, force=body.force, source="homeassistant",
                               title=f"HA: {names}"), s)



def ha_print_from_event(s: AppState, data: dict, request_id: str) -> dict:
    """Called by the HA listener when a script writes a print request into the helper entity."""
    ids = data.get("device_ids") or ([data["device_id"]] if data.get("device_id") else [])
    if isinstance(ids, str):
        ids = [ids]
    if not ids:
        raise JobError("Ereignis ohne device_id", "invalid_event")
    body = HAPrintIn(device_ids=[str(i) for i in ids][:200],
                     template_id=str(data.get("template_id") or "builtin-ha-device"),
                     copies=max(1, min(99, int(data.get("copies") or 1))),
                     overrides=data.get("overrides") or {}, request_id=request_id)
    try:
        return ha_print(body, s)["job"]
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, dict) else {"message": str(e.detail)}
        raise JobError(detail.get("message", "Fehler"), detail.get("code", "error"))


# =========================================================================== AI label design

_ai_entity_cache: dict[str, str] = {}


def _ai_entity(s: AppState) -> str:
    from ..integrations.homeassistant import HAError
    configured = os.environ.get("LS_AI_ENTITY", "").strip()
    if configured:
        return configured
    if "auto" in _ai_entity_cache:
        return _ai_entity_cache["auto"]
    try:
        ents = _ha(s).find_entities("ai_task")
    except HAError as e:
        raise HTTPException(502, {"message": str(e), "code": "ha_error"})
    usable = [e["entity_id"] for e in ents if int(e.get("attributes", {}).get("supported_features", 0)) & 1
              and e.get("state") != "unavailable"]
    if not usable:
        raise HTTPException(503, {"message": "In Home Assistant ist keine KI-Aufgabe (ai_task) eingerichtet",
                                  "code": "ai_not_available"})
    _ai_entity_cache["auto"] = usable[0]
    return usable[0]


@router.get("/ai/status", tags=["ai"], summary="Ist die KI-Etikettenerstellung verfügbar?")
def ai_status(s: AppState = Depends(state)):
    if not s.ha or not s.ha.configured:
        return {"available": False, "message": "Benötigt die Home-Assistant-Anbindung (LS_HA_URL / LS_HA_TOKEN)"}
    try:
        return {"available": True, "entity_id": _ai_entity(s), "provider": "Home Assistant AI Task"}
    except HTTPException as e:
        return {"available": False, "message": e.detail["message"] if isinstance(e.detail, dict) else str(e.detail)}


class AIGenerateIn(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)
    tape: str | None = Field(None, description="Bandbreite; Standard: eingelegtes Band bzw. Standardband")


@router.post("/ai/generate", tags=["ai"], dependencies=write,
             summary="Etikett aus einer Beschreibung erzeugen (bearbeitbares Dokument, kein Bild)")
def ai_generate(body: AIGenerateIn, s: AppState = Depends(state)):
    from ..ai.generator import AIError, generate
    from ..integrations.homeassistant import HAError
    client = _ha(s)
    entity = _ai_entity(s)
    tape_key = body.tape or (s.printer._cache.tape_key if s.printer._cache else None) or s.settings()["defaults"]["tape"]
    tape = protocol.TAPES.get(tape_key)
    if not tape:
        raise HTTPException(422, {"message": "Unbekannte Bandbreite"})

    def call_model(instructions: str) -> str:
        resp = client.call_service("ai_task", "generate_data", {
            "task_name": "Label Studio Etikett", "entity_id": entity, "instructions": instructions,
            "structure": {"result": {"description": "Das Etikett als JSON-Text im verlangten Format",
                                     "required": True, "selector": {"text": {"multiline": True}}}}})
        data = resp.get("data")
        if isinstance(data, dict):
            return str(data.get("result") or json.dumps(data))
        return str(data or "")

    try:
        res = generate(body.prompt, tape, call_model, s.queue.asset_loader)
    except (AIError, HAError) as e:
        raise HTTPException(502, {"message": str(e), "code": "ai_error"})
    return {"name": res.name, "document": res.document.model_dump(mode="json"), "rows": res.rows,
            "warnings": res.warnings, "fixes": res.fixes, "attempts": res.attempts, "entity_id": entity}
