"""Persistent print queue.

* One worker thread – the printer handles one job at a time.
* Duplicate protection: a client `request_id` is unique; identical payloads within
  DUPLICATE_WINDOW seconds are returned as the existing job unless `force` is set.
* Jobs interrupted by a restart while being sent are *not* resent automatically
  (status `interrupted`) – avoiding accidental double prints; queued jobs are resumed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable

from PIL import Image

from .db import Database, now
from .printer import protocol
from .printer.service import PrinterService
from .render import engine
from .render.model import LabelDocument

log = logging.getLogger("labelstudio.jobs")

DUPLICATE_WINDOW = 10.0
MAX_LABELS_PER_JOB = 500


class JobError(Exception):
    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


@dataclass
class PrintOptions:
    copies: int = 1
    auto_cut: bool = True
    half_cut: bool = False
    chain: bool = False
    mirror: bool = False

    @classmethod
    def from_dict(cls, d: dict) -> "PrintOptions":
        return cls(**{k: d[k] for k in ("copies", "auto_cut", "half_cut", "chain", "mirror") if k in d})


def payload_hash(document: dict, rows: list[dict], options: dict) -> str:
    blob = json.dumps({"d": document, "r": rows, "o": options}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def job_to_dict(row: dict, full: bool = False) -> dict:
    out = {k: row[k] for k in ("id", "request_id", "created_at", "updated_at", "status", "source", "title",
                               "template_id", "label_count", "tape_mm", "total_length_mm", "error", "error_code",
                               "finished_at", "reprint_of")}
    out["options"] = json.loads(row["options"])
    if full:
        out["document"] = json.loads(row["document"])
        out["rows"] = json.loads(row["rows"])
    return out


class PrintQueue:
    def __init__(self, db: Database, printer: PrinterService,
                 asset_loader: Callable[[str], Image.Image], on_change: Callable[[], None] | None = None):
        self.db = db
        self.printer = printer
        self.asset_loader = asset_loader
        self.on_change = on_change or (lambda: None)
        self._q: queue.Queue[str] = queue.Queue()
        self._submit_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.current: str | None = None
        self.pin_shift = 0          # calibration offset across the tape (dots), from settings

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        t = now()
        self.db.execute("UPDATE jobs SET status='interrupted', error=?, error_code='interrupted', updated_at=? "
                        "WHERE status='printing'",
                        ("Server wurde während des Druckens neu gestartet – bitte Etikett prüfen und ggf. erneut drucken", t))
        for row in self.db.all("SELECT id FROM jobs WHERE status='queued' ORDER BY created_at"):
            self._q.put(row["id"])
        self._thread = threading.Thread(target=self._run, name="print-queue", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._q.put("")
        if self._thread:
            self._thread.join(timeout=30)

    # ------------------------------------------------------------------ submission
    def submit(self, *, document: LabelDocument, rows: list[dict], options: PrintOptions, source: str,
               title: str, template_id: str | None = None, request_id: str | None = None,
               force: bool = False, reprint_of: str | None = None) -> tuple[dict, bool]:
        """Validate, render-check and enqueue. Returns (job, duplicate)."""
        if not 1 <= options.copies <= 99:
            raise JobError("Anzahl Exemplare muss zwischen 1 und 99 liegen", "invalid_copies")
        rows = rows or [{}]
        if len(rows) * options.copies > MAX_LABELS_PER_JOB:
            raise JobError(f"Maximal {MAX_LABELS_PER_JOB} Etiketten pro Auftrag", "too_many_labels")
        if options.mirror:
            raise JobError("Spiegeldruck ist nur für Spezialbänder gedacht und hier deaktiviert", "invalid_options")
        doc_dict = document.model_dump(mode="json")
        opt_dict = options.__dict__.copy()
        h = payload_hash(doc_dict, rows, opt_dict)

        # validate every label before accepting the job (fails fast with a clear message)
        total = 0.0
        for i, row in enumerate(rows):
            try:
                res = engine.render(document, row, self.asset_loader, strict=True)
            except engine.RenderError as e:
                prefix = f"Etikett {i + 1}: " if len(rows) > 1 else ""
                raise JobError(prefix + str(e), "render_error")
            total += res.total_length_mm
        total *= options.copies

        with self._submit_lock:
            if request_id:
                existing = self.db.one("SELECT * FROM jobs WHERE request_id=?", (request_id,))
                if existing:
                    return job_to_dict(existing), True
            if not force:
                dup = self.db.one("SELECT * FROM jobs WHERE payload_hash=? AND created_at>? AND status IN "
                                  "('queued','printing','done','sent') ORDER BY created_at DESC LIMIT 1",
                                  (h, now() - DUPLICATE_WINDOW))
                if dup:
                    return job_to_dict(dup), True
            job_id = uuid.uuid4().hex[:12]
            t = now()
            self.db.execute(
                "INSERT INTO jobs(id,request_id,created_at,updated_at,status,source,title,document,rows,options,"
                "template_id,payload_hash,label_count,tape_mm,total_length_mm,reprint_of) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, request_id, t, t, "queued", source, title[:200], json.dumps(doc_dict), json.dumps(rows),
                 json.dumps(opt_dict), template_id, h, len(rows) * options.copies, document.tape, round(total, 1),
                 reprint_of))
        self._q.put(job_id)
        self.on_change()
        return job_to_dict(self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))), False

    def cancel(self, job_id: str) -> bool:
        cur = self.db.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE id=? AND status='queued'",
                              (now(), job_id))
        self.on_change()
        return cur.rowcount > 0

    # ------------------------------------------------------------------ worker
    def _set(self, job_id: str, status: str, error: str | None = None, code: str | None = None) -> None:
        fin = now() if status in ("done", "failed", "sent") else None
        self.db.execute("UPDATE jobs SET status=?, error=?, error_code=?, updated_at=?, finished_at=? WHERE id=?",
                        (status, error, code, now(), fin, job_id))
        self.on_change()

    def _run(self) -> None:
        while not self._stop.is_set():
            job_id = self._q.get()
            if not job_id:
                continue
            row = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
            if not row or row["status"] != "queued":
                continue
            self.current = job_id
            try:
                final = self._process(row)
                self._set(job_id, final)
            except JobError as e:
                log.warning("job %s failed: %s", job_id, e)
                self._set(job_id, "failed", str(e), e.code)
            except Exception as e:  # pragma: no cover - safety net
                log.exception("job %s crashed", job_id)
                self._set(job_id, "failed", f"Interner Fehler: {e}", "internal")
            finally:
                self.current = None

    def _wait_ready(self, timeout: float) -> "PrinterSnapshot":  # noqa: F821
        deadline = time.time() + timeout
        while True:
            snap = self.printer.snapshot(max_age=0)
            if not snap.busy or time.time() > deadline:
                return snap
            time.sleep(1.0)

    def _preflight(self, document: LabelDocument):
        if self.printer.dry_run_dir is not None:
            return None
        snap = self._wait_ready(60)
        if not snap.online:
            raise JobError(snap.message or "Drucker nicht erreichbar", "offline")
        if snap.busy:
            raise JobError("Drucker ist seit über 60 s beschäftigt", "busy")
        if snap.raster:
            if snap.raster.errors:
                raise JobError("Drucker meldet: " + "; ".join(e.message for e in snap.raster.errors),
                               snap.raster.errors[0].code)
            want = protocol.TAPES[document.tape]
            have = snap.raster.media_width_mm
            if want.family == "tze" and have != want.status_width:
                raise JobError(f"Eingelegtes Band ({have or 'keins'} mm) passt nicht zum Etikett ({want.label}). "
                               "Bitte Kassette wechseln oder Etikett anpassen.", "tape_mismatch")
            if document.high_res and snap.raster.media_type_code != 0x01:
                # Manual (ESC i z): high-resolution printing is supported for laminated tape only. Verified on
                # hardware: a tape reporting "Flexible ID" is rejected with extended error 1Dh, which then
                # blocks the printer until it is acknowledged on the device.
                raise JobError(f"Hohe Auflösung geht nur mit laminiertem TZe-Band – eingelegt ist "
                               f"„{snap.raster.media_type or 'unbekannt'}“. Bitte in normaler Auflösung drucken.",
                               "high_res_unsupported")
        return snap

    def _process(self, row: dict) -> str:
        document = LabelDocument.model_validate(json.loads(row["document"]))
        rows = json.loads(row["rows"]) or [{}]
        opts = PrintOptions.from_dict(json.loads(row["options"]))
        tape = protocol.TAPES[document.tape]

        snap = self._preflight(document)
        self._set(row["id"], "printing")

        pages: list[list[bytes]] = []
        margin = None
        for r in rows:
            try:
                res = engine.render(document, r, self.asset_loader, strict=True)
            except engine.RenderError as e:
                raise JobError(str(e), "render_error")
            lines = protocol.bitmap_to_raster_lines(res.bitmap, tape, self.pin_shift)
            margin = res.margin_dots
            pages.extend([lines] * opts.copies)
        try:
            data = protocol.build_job(pages, tape, protocol.JobOptions(
                auto_cut=opts.auto_cut, half_cut=opts.half_cut, chain=opts.chain, high_res=document.high_res,
                margin_dots=margin or protocol.MIN_MARGIN_DOTS, compress=True, pin_shift=self.pin_shift))
        except protocol.JobValidationError as e:
            raise JobError(str(e), "validation")

        from .printer.transport import TransportError

        def await_completion(drain) -> str:
            # Network printing is one-way (manual 5.6). The printer must not receive status requests
            # while it prints, so wait the estimated print time in silence (connection open, output
            # drained), then poll sparsely until it is idle.
            factor = 2 if document.high_res else 1
            length_mm = sum(len(p) for p in pages) / factor / protocol.DPI * 25.4
            estimate = 3.0 + 3.5 * len(pages) + length_mm / 25.0
            self.printer.set_quiet(True)
            try:
                end = time.time() + estimate
                while time.time() < end:
                    drain()
                    time.sleep(0.5)
            finally:
                self.printer.set_quiet(False)
            if snap is None or not snap.snmp_ok:
                return "sent"
            deadline = time.time() + max(30.0, estimate)
            while time.time() < deadline:
                drain()
                s = self.printer.snapshot(max_age=0, force=True)
                if s.raster and s.raster.errors:
                    raise JobError("Drucker meldet: " + "; ".join(e.message for e in s.raster.errors),
                                   s.raster.errors[0].code)
                if s.snmp_ok and not s.busy:
                    return "done"
                time.sleep(3.0)
            return "sent"

        try:
            result = self.printer.send(data, row["id"], hold=await_completion)
        except TransportError as e:
            raise JobError(str(e), "transport")
        return "done" if self.printer.dry_run_dir is not None else result
