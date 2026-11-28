import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

DOC = {"tape": "12", "elements": [{"type": "text", "id": "t", "text": "Test {{n}}", "x": 2, "y": 1, "w": 30,
                                   "h": 10, "size_pt": 12}], "variables": {"n": "1"}}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LS_DRY_RUN", "1")
    monkeypatch.setenv("LS_PRINTER_HOST", "127.0.0.1")
    from app.main import create_app
    with TestClient(create_app()) as c:
        yield c


def wait_job(c, jid, timeout=10):
    t = time.time()
    while time.time() - t < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] not in ("queued", "printing"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_meta_endpoints(client):
    assert client.get("/api/health").json() == {"ok": True}
    assert client.get("/api/app").json()["name"] == "Label Studio"
    tapes = client.get("/api/tapes").json()
    assert {t["key"] for t in tapes} >= {"3.5", "6", "9", "12", "18", "24", "36"}
    assert any(f["name"] == "Inter" for f in client.get("/api/fonts").json())
    assert client.get("/api/icons?q=router").json()[0]["name"] == "router"
    assert client.get("/api/fonts/file/Inter.ttf").status_code == 200
    assert client.get("/api/fonts/file/..%2Fetc").status_code == 404


def test_preview(client):
    r = client.post("/api/render/preview", json={"document": DOC, "scale": 1})
    assert r.status_code == 200
    body = r.json()
    assert body["image"].startswith("data:image/png;base64,")
    assert body["placeholders"] == ["n"]
    bad = {**DOC, "elements": [{"type": "barcode", "id": "b", "data": "x", "symbology": "ean13", "w": 20, "h": 8}]}
    err = client.post("/api/render/preview", json={"document": bad})
    assert err.status_code == 422 and err.json()["detail"]["element_id"] == "b"


def test_print_job_dry_run_and_duplicates(client, tmp_path):
    r = client.post("/api/print", json={"document": DOC, "request_id": "abc"})
    assert r.status_code == 202
    job = r.json()["job"]
    assert wait_job(client, job["id"])["status"] == "done"
    assert (tmp_path / "dryrun" / f"{job['id']}.bin").read_bytes().endswith(b"\x1a")

    again = client.post("/api/print", json={"document": DOC, "request_id": "abc"}).json()
    assert again["duplicate"] and again["job"]["id"] == job["id"]
    same = client.post("/api/print", json={"document": DOC}).json()
    assert same["duplicate"]                                   # identical payload within 10 s
    forced = client.post("/api/print", json={"document": DOC, "force": True}).json()
    assert not forced["duplicate"]


def test_batch_print_and_missing_placeholder(client):
    rows = [{"n": str(i)} for i in range(3)]
    r = client.post("/api/print", json={"document": DOC, "rows": rows, "copies": 2})
    job = wait_job(client, r.json()["job"]["id"])
    assert job["label_count"] == 6 and job["status"] == "done"
    nodefault = {**DOC, "variables": {}}
    err = client.post("/api/print", json={"document": nodefault, "rows": [{"x": "1"}]})
    assert err.status_code == 422 and "Platzhalter" in err.json()["detail"]["message"]


def test_print_by_template_and_reprint(client):
    tpls = client.get("/api/templates").json()
    assert len(tpls) >= 20
    tid = next(t["id"] for t in tpls if t["id"] == "builtin-smarthome")
    r = client.post("/api/print", json={"template_id": tid, "variables": {"name": "Shelly Küche"}})
    job = wait_job(client, r.json()["job"]["id"])
    assert job["title"] == "Smart-Home-Gerät"
    rp = client.post(f"/api/jobs/{job['id']}/reprint").json()
    assert rp["job"]["reprint_of"] == job["id"]
    assert client.get("/api/jobs").json()["total"] >= 2


def test_template_crud(client):
    t = client.post("/api/templates", json={"name": "Mein", "document": DOC}).json()
    assert t["builtin"] == 0
    upd = client.put(f"/api/templates/{t['id']}", json={"name": "Neu", "category": "X", "document": DOC}).json()
    assert upd["name"] == "Neu"
    dup = client.post(f"/api/templates/{t['id']}/duplicate").json()
    assert dup["name"] == "Neu (Kopie)"
    assert client.delete(f"/api/templates/{t['id']}").status_code == 204
    assert client.get(f"/api/templates/{t['id']}").status_code == 404
    # deleting a built-in survives restart-seeding, restore brings it back
    assert client.delete("/api/templates/builtin-name").status_code == 204
    client.post("/api/templates/restore-builtin")
    assert client.get("/api/templates/builtin-name").status_code == 200


def test_adapt_to_other_tape(client):
    out = client.post("/api/render/adapt", json={"document": DOC, "tape": "24"}).json()
    assert out["tape"] == "24" and out["elements"][0]["size_pt"] > 12


def test_csv_parse(client):
    csv = "name;ip\nAP Büro;10.0.0.1\nAP Küche;10.0.0.2\n".encode("utf-8-sig")
    r = client.post("/api/batch/parse-csv", files={"file": ("x.csv", csv, "text/csv")}).json()
    assert r["columns"] == ["name", "ip"] and r["rows"][1]["name"] == "AP Küche"


def test_asset_upload_and_render(client):
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "black").save(buf, "PNG")
    a = client.post("/api/assets", files={"file": ("logo.png", buf.getvalue(), "image/png")}).json()
    d = {**DOC, "elements": [{"type": "image", "id": "i", "asset_id": a["id"], "x": 3, "y": 2, "w": 8, "h": 8}]}
    assert client.post("/api/render/preview", json={"document": d}).status_code == 200
    assert client.delete(f"/api/assets/{a['id']}").status_code == 204
    assert client.post("/api/render/preview", json={"document": d}).status_code == 422


def test_settings_and_token(client, monkeypatch):
    s = client.put("/api/settings", json={"printer": {"host": "10.1.2.3"}}).json()
    assert s["printer"]["host"] == "10.1.2.3"
    client.app.state.ls.config = client.app.state.ls.config.__class__(
        **{**client.app.state.ls.config.__dict__, "api_token": "secret"})
    assert client.post("/api/print", json={"document": DOC, "force": True}).status_code == 401
    assert client.post("/api/print", json={"document": DOC, "force": True},
                       headers={"Authorization": "Bearer secret"}).status_code == 202


def test_app_name_from_config(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LS_APP_NAME", "  Meine Etiketten  ")
    from app.main import create_app
    with TestClient(create_app()) as c:
        assert c.get("/api/app").json()["name"] == "Meine Etiketten"
        # read-only: there is no endpoint to change it
        assert c.put("/api/app", json={"name": "x"}).status_code == 405


def test_vertical_offset_setting_and_calibration(client, tmp_path):
    s = client.put("/api/settings", json={"printer": {"vertical_offset": 8}}).json()
    assert s["printer"]["vertical_offset"] == 8
    assert client.app.state.ls.queue.pin_shift == 8
    assert client.put("/api/settings", json={"printer": {"vertical_offset": 99}}).status_code == 422
    r = client.post("/api/printer/calibrate", json={}).json()
    assert r["shifts"] == [0, 4, 8, 12, 16, 20, 24] and r["current"] == 8
    assert (tmp_path / "dryrun" / "calibration.bin").read_bytes().endswith(b"\x1a")
    # a normal print job now uses the calibrated band
    job = client.post("/api/print", json={"document": DOC, "force": True}).json()["job"]
    assert wait_job(client, job["id"])["status"] == "done"


def test_high_res_rejected_before_sending_on_non_laminated_tape(tmp_path):
    """Hardware finding: Flex-ID tape + high-res -> printer error 1Dh that blocks the device. Catch it first."""
    from app.db import Database
    from app.jobs import JobError, PrintQueue
    from app.printer.service import PrinterSnapshot
    from app.printer.status import parse_status
    from app.render.model import LabelDocument
    raw = bytes.fromhex("80204230 6f300400 00000c14 00000000 00000000 00000000 90080000 00000000".replace(" ", ""))

    class FakePrinter:
        dry_run_dir = None
        def snapshot(self, max_age=0, force=False, check_port=False):
            s = PrinterSnapshot(host="x", checked_at=0, online=True, snmp_ok=True, raster=parse_status(raw))
            s.tape_key = "12"
            return s
        def set_quiet(self, q): pass

    q = PrintQueue(Database(tmp_path / "db.sqlite3"), FakePrinter(), lambda _id: None)
    with pytest.raises(JobError) as e:
        q._preflight(LabelDocument.model_validate({**DOC, "high_res": True}))
    assert e.value.code == "high_res_unsupported" and "Flexibles ID-Band" in str(e.value)
    q._preflight(LabelDocument.model_validate(DOC))       # normal resolution is fine
