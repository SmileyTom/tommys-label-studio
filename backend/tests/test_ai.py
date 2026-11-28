"""AI label generation: parsing, sanitising, self-correction and the HA-backed API (fake model)."""
import json
import threading

import pytest
from fastapi.testclient import TestClient

from app.ai.generator import AIError, build_instructions, extract_json, generate, sanitize
from app.printer import protocol

TAPE = protocol.TAPES["12"]

GOOD = {"name": "Gewürze", "document": {"tape": "12", "length_mm": None, "margin_mm": 2, "elements": [
    {"type": "text", "id": "x", "text": "{{name}}", "x": 2.5, "y": 1.5, "w": 30, "h": 8, "size_pt": 12,
     "font": "Montserrat", "weight": 600}], "variables": {"name": "Basilikum"}},
    "rows": [{"name": "Basilikum"}, {"name": "Thymian"}, {"name": "Oregano"}]}


def test_extract_json_tolerates_fences_and_prose():
    assert extract_json('Hier:\n```json\n{"a": 1}\n```')["a"] == 1
    assert extract_json('blah {"a": {"b": 2}} blah')["a"]["b"] == 2
    with pytest.raises(AIError):
        extract_json("keine Ahnung")


def test_sanitize_fixes_fonts_icons_and_geometry():
    raw = {"document": {"elements": [
        {"type": "text", "text": "Hallo", "font": "Comic Sans", "x": 3, "y": -2, "w": 20, "h": 30},
        {"type": "icon", "icon": "potted plant", "x": 25, "y": 1, "w": 8, "h": 8},
        {"type": "icon", "icon": "gibtsnicht_xyz", "x": 35, "y": 1, "w": 8, "h": 8}]}}
    doc, rows, name, fixes = sanitize(raw, TAPE)
    t, i1, i2 = doc.elements
    top = TAPE.offset_dots / protocol.DPI * 25.4
    assert t.font == "Inter" and t.y >= top - 1e-6 and t.y + t.h <= top + TAPE.print_mm + 1e-6
    assert i1.icon == "potted_plant" and i2.icon == "label"
    assert doc.tape == "12" and not doc.high_res and rows == [] and name == "KI-Etikett"
    assert any("Comic" in f for f in fixes)


def test_generate_self_corrects_once():
    calls = []

    def model(instructions):
        calls.append(instructions)
        if len(calls) == 1:   # first draft: two elements overlap
            bad = json.loads(json.dumps(GOOD))
            bad["document"]["elements"] += [{"type": "icon", "icon": "eco", "x": 40, "y": 2, "w": 7, "h": 7},
                                            {"type": "icon", "icon": "spa", "x": 43, "y": 2, "w": 7, "h": 7}]
            return json.dumps(bad)
        return json.dumps(GOOD)

    res = generate("zehn Gewürzetiketten", TAPE, model)
    assert res.attempts == 2 and not res.warnings
    assert "KORREKTUR" in calls[1] and "überlappen" in calls[1]
    assert [r["name"] for r in res.rows] == ["Basilikum", "Thymian", "Oregano"]


def test_instructions_contain_geometry_and_prompt():
    text = build_instructions("Etikett für Basilikum", TAPE)
    assert "Basilikum" in text and "bedruckbar" in text.lower() and "Material Symbols" in text
    assert '"tape": "12"' in text


# --------------------------------------------------------------------------- API via fake HA

@pytest.fixture()
def fake_ha_ai():
    from websockets.sync.server import serve
    seen = []

    def handler(ws):
        ws.send(json.dumps({"type": "auth_required"}))
        json.loads(ws.recv())
        ws.send(json.dumps({"type": "auth_ok", "ha_version": "2026.11.3"}))
        for raw in ws:
            m = json.loads(raw)
            if m["type"] == "get_states":
                ws.send(json.dumps({"id": m["id"], "type": "result", "success": True, "result": [
                    {"entity_id": "ai_task.test", "state": "x", "attributes": {"supported_features": 7}},
                    {"entity_id": "light.x", "state": "on", "attributes": {}}]}))
            elif m["type"] == "call_service":
                seen.append(m)
                ws.send(json.dumps({"id": m["id"], "type": "result", "success": True,
                                    "result": {"response": {"data": {"result": json.dumps(GOOD)}}}}))
            elif m["type"] == "subscribe_entities":
                ws.send(json.dumps({"id": m["id"], "type": "result", "success": True, "result": None}))
            else:
                ws.send(json.dumps({"id": m["id"], "type": "result", "success": True, "result": []}))

    server = serve(handler, "127.0.0.1", 0)
    port = server.socket.getsockname()[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}", seen
    server.shutdown()


def test_ai_api(tmp_path, monkeypatch, fake_ha_ai):
    url, seen = fake_ha_ai
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LS_HA_URL", url)
    monkeypatch.setenv("LS_HA_TOKEN", "t")
    monkeypatch.setenv("LS_HA_LISTEN", "0")
    monkeypatch.delenv("LS_AI_ENTITY", raising=False)
    from app.api import routes
    routes._ai_entity_cache.clear()
    from app.main import create_app
    with TestClient(create_app()) as c:
        st = c.get("/api/ai/status").json()
        assert st["available"] and st["entity_id"] == "ai_task.test"
        r = c.post("/api/ai/generate", json={"prompt": "drei Gewürzetiketten minimalistisch", "tape": "12"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["name"] == "Gewürze" and len(body["rows"]) == 3 and body["attempts"] == 1
        call = seen[0]
        assert call["domain"] == "ai_task" and call["service"] == "generate_data" and call["return_response"]
        assert call["service_data"]["entity_id"] == "ai_task.test"
        assert "Gewürzetiketten" in call["service_data"]["instructions"]


def test_ai_not_available_without_ha(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("LS_HA_URL", raising=False)
    monkeypatch.delenv("LS_HA_TOKEN", raising=False)
    from app.main import create_app
    with TestClient(create_app()) as c:
        assert c.get("/api/ai/status").json()["available"] is False


def test_rows_are_found_in_other_places_and_aligned():
    base = {"document": {"elements": [{"type": "text", "text": "{{name}}", "x": 3, "y": 1, "w": 20, "h": 8}]}}
    doc, rows, *_ = sanitize({**base, "labels": ["Zimt", "Anis"]}, TAPE)
    assert rows == [{"name": "Zimt"}, {"name": "Anis"}]
    inner = {"document": {**base["document"], "rows": [{"gewuerz": "Zimt"}, {"gewuerz": "Anis"}]}}
    doc, rows, *_ = sanitize(inner, TAPE)
    assert rows == [{"name": "Zimt"}, {"name": "Anis"}]      # unambiguous key mapped to the placeholder


def test_overlaps_are_detected_and_margin_shifted():
    from app.ai.generator import overlaps
    raw = {"document": {"elements": [
        {"type": "text", "text": "Lang", "x": 0.5, "y": 1, "w": 40, "h": 5},
        {"type": "qr", "data": "x", "x": 36, "y": 1, "w": 9, "h": 9},
        {"type": "rect", "x": 0.5, "y": 0.8, "w": 46, "h": 10.3, "stroke_mm": 0.3}]}}   # frame: allowed
    doc, _, _, fixes = sanitize(raw, TAPE)
    assert doc.elements[0].x >= doc.margin_mm + 0.3 and any("Vorschubrand" in f for f in fixes)
    found = overlaps(doc)
    assert len(found) == 1 and "QR-Code" in found[0] and "Text" in found[0]


def test_text_overlaps_are_resolved_deterministically_and_lines_ok():
    from app.ai.generator import overlaps, resolve_text_overlaps
    raw = {"document": {"elements": [
        {"type": "text", "text": "Name", "x": 3, "y": 1, "w": 36, "h": 5.5},
        {"type": "text", "text": "Info", "x": 3, "y": 6, "w": 36, "h": 4},             # 0.5 mm stacked overlap
        {"type": "qr", "data": "x", "x": 36, "y": 1.2, "w": 9.5, "h": 9.5},             # text runs into the QR
        {"type": "line", "x": 3, "y": 11, "x2": 20, "y2": 11, "stroke_mm": 0.2}]}}     # lines have no rotation
    doc, *_ = sanitize(raw, TAPE)
    assert overlaps(doc)                       # detected before …
    fixes = resolve_text_overlaps(doc)
    assert fixes and not overlaps(doc)         # … and gone afterwards
    name, info, qr = doc.elements[:3]
    assert name.y + name.h <= info.y and name.x + name.w <= qr.x and qr.w == 9.5


def test_frame_cutting_through_text_is_reported():
    from app.ai.generator import overlaps
    raw = {"document": {"elements": [
        {"type": "text", "text": "Honig", "x": 3, "y": 1, "w": 30, "h": 5},
        {"type": "text", "text": "vom Imker", "x": 3, "y": 6.5, "w": 30, "h": 4},
        {"type": "rect", "x": 2.8, "y": 7.5, "w": 31, "h": 2, "stroke_mm": 0.3},          # cuts through line 2
        {"type": "rect", "x": 2.5, "y": 0.8, "w": 31, "h": 10.3, "stroke_mm": 0.3}]}}     # encloses all: fine
    doc, *_ = sanitize(raw, TAPE)
    found = overlaps(doc)
    assert len(found) == 1 and "vom Imker" in found[0] and "schneidet" in found[0]
