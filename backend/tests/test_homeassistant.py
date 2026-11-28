"""Home Assistant integration: normalisation of registry data and the WebSocket client.

Fixtures mirror the shape of a real installation (Shelly + UniFi), with neutral values.
"""
import json
import threading

import pytest
from fastapi.testclient import TestClient

from app.integrations.homeassistant import HAClient, HAError, HASettings, normalize

AREAS = [{"area_id": "hof", "name": "Hof", "floor_id": "eg"}, {"area_id": "buero", "name": "Büro", "floor_id": None}]
FLOORS = [{"floor_id": "eg", "name": "Erdgeschoss"}]
ENTRIES = [{"entry_id": "E_SHELLY", "domain": "shelly"}, {"entry_id": "E_UNIFI", "domain": "unifi"}]

SHELLY = {"id": "dev_shelly", "name": "shellyplus1-08b61fd1499c", "name_by_user": "Toröffner", "area_id": "hof",
          "configuration_url": "http://192.168.1.170:80", "connections": [["mac", "08:b6:1f:d1:49:9c"]],
          "identifiers": [["shelly", "08B61FD1499C"]], "manufacturer": "Shelly", "model": "Shelly Plus 1",
          "model_id": "SNSW-001X16EU", "sw_version": "1.7.6", "serial_number": None, "config_entries": ["E_SHELLY"],
          "labels": ["tor"], "disabled_by": None, "entry_type": None}
# UniFi creates a second entry for the same MAC (tracked client), with an OUI manufacturer
SHELLY_VIA_UNIFI = {"id": "dev_shelly_unifi", "name": "shellyplus1-08b61fd1499c", "name_by_user": "Toröffner",
                    "area_id": "hof", "configuration_url": "http://192.168.1.170:80",
                    "connections": [["mac", "08:b6:1f:d1:49:9c"]], "identifiers": [], "manufacturer": "Espressif Inc.",
                    "model": "Shelly Plus 1", "config_entries": ["E_UNIFI"], "disabled_by": None, "entry_type": None}
CONTROLLER = "https://192.168.1.1"
UDM = {"id": "dev_udm", "name": "Dream Machine Pro", "name_by_user": None, "area_id": "buero",
       "configuration_url": CONTROLLER, "connections": [["mac", "6c:63:f8:00:00:01"]], "identifiers": [],
       "manufacturer": "Ubiquiti Networks", "model": "UDMPRO", "sw_version": "6.0.17", "config_entries": ["E_UNIFI"],
       "disabled_by": None, "entry_type": None}
AP = {**UDM, "id": "dev_ap", "name": "AP Wohnzimmer", "connections": [["mac", "6c:63:f8:00:00:02"]], "model": "U7PRO"}
SWITCH = {**UDM, "id": "dev_sw", "name": "Switch Keller", "connections": [["mac", "6c:63:f8:00:00:03"]], "model": "USW"}
SERVICE = {"id": "dev_service", "name": "UniFi Network", "entry_type": "service", "connections": [], "identifiers": [],
           "disabled_by": None}
DISABLED = {**SHELLY, "id": "dev_off", "name_by_user": "Alt", "connections": [], "disabled_by": "user"}
NOMAC = {"id": "dev_hue", "name": "Hue Bridge", "name_by_user": None, "area_id": None, "connections": [],
         "identifiers": [["hue", "x"]], "manufacturer": "Signify", "model": "BSB002", "configuration_url": None,
         "disabled_by": None, "entry_type": None}

DEVICES = [SHELLY, SHELLY_VIA_UNIFI, UDM, AP, SWITCH, SERVICE, DISABLED, NOMAC]
ENTITIES = [
    {"entity_id": "device_tracker.unifi_08_b6", "device_id": "dev_shelly_unifi"},
    {"entity_id": "device_tracker.ap_wohnzimmer", "device_id": "dev_ap"},
    {"entity_id": "switch.toroeffner", "device_id": "dev_shelly"},
]
STATES = [
    {"entity_id": "device_tracker.unifi_08_b6", "state": "home",
     "attributes": {"ip": "192.168.1.170", "host_name": "shellyplus1-08b61fd1499c", "mac": "08:b6:1f:d1:49:9c"}},
    {"entity_id": "device_tracker.ap_wohnzimmer", "state": "home", "attributes": {"ip": "192.168.1.21"}},
]


def run():
    return {d.id: d for d in normalize(DEVICES, AREAS, FLOORS, ENTITIES, STATES, ENTRIES, "https://ha.example")}


def test_duplicates_merged_by_mac_and_primary_wins():
    devs = run()
    assert "dev_shelly" in devs and "dev_shelly_unifi" not in devs
    t = devs["dev_shelly"]
    assert t.merged_ids == ["dev_shelly_unifi"]
    assert t.name == "Toröffner"                     # user-given name
    assert t.manufacturer == "Shelly"                # not the OUI vendor of the UniFi entry
    assert t.integrations == ["shelly", "unifi"]
    assert t.area == "Hof" and t.floor == "Erdgeschoss"


def test_ip_from_tracker_and_config_url():
    devs = run()
    assert devs["dev_shelly"].ip == "192.168.1.170"
    assert devs["dev_shelly"].hostname == "shellyplus1-08b61fd1499c"
    assert devs["dev_shelly"].url == "http://192.168.1.170:80"
    assert devs["dev_ap"].ip == "192.168.1.21"       # tracker beats the controller URL


def test_controller_url_is_not_treated_as_device_ip_or_link():
    devs = run()
    udm = devs["dev_udm"]
    assert udm.ip == ""                              # unknown stays unknown
    assert udm.config_url == ""
    assert udm.url == "https://ha.example/config/devices/device/dev_udm"   # falls back to HA device page


def test_service_disabled_and_mac_less_devices():
    devs = run()
    assert "dev_service" not in devs and "dev_off" not in devs
    assert devs["dev_hue"].mac == "" and devs["dev_hue"].area == ""


def test_label_variables():
    v = run()["dev_shelly"].variables()
    assert v["name"] == "Toröffner" and v["raum"] == "Hof" and v["typ"] == "Shelly Plus 1"
    assert v["mac"] == "08:B6:1F:D1:49:9C" and v["ip"] == "192.168.1.170"
    assert v["ha_url"].endswith("/config/devices/device/dev_shelly")


def test_ha_template_renders_with_device_variables():
    from app.render import engine
    from app.render.model import LabelDocument
    from app.templates_seed import TEMPLATES
    tpl = next(t for t in TEMPLATES if t["id"] == "builtin-ha-device")
    for dev in run().values():
        res = engine.render(LabelDocument.model_validate(tpl["document"]), dev.variables(), strict=True)
        assert not [w for w in res.warnings if "Rand" in w or "Vorschub" in w]


# --------------------------------------------------------------------------- WebSocket client vs. fake HA

@pytest.fixture()
def fake_ha():
    from websockets.sync.server import serve
    responses = {"config/device_registry/list": DEVICES, "config/area_registry/list": AREAS,
                 "config/floor_registry/list": FLOORS, "config/entity_registry/list": ENTITIES,
                 "get_states": STATES, "config_entries/get": ENTRIES}

    def handler(ws):
        ws.send(json.dumps({"type": "auth_required", "ha_version": "2026.11.3"}))
        auth = json.loads(ws.recv())
        if auth.get("access_token") != "good-token":
            ws.send(json.dumps({"type": "auth_invalid", "message": "Invalid access token"}))
            return
        ws.send(json.dumps({"type": "auth_ok", "ha_version": "2026.11.3"}))
        for raw in ws:
            msg = json.loads(raw)
            ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True,
                                "result": responses[msg["type"]]}))

    server = serve(handler, "127.0.0.1", 0)
    port = server.socket.getsockname()[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def test_client_fetches_and_normalises(fake_ha):
    client = HAClient(HASettings(fake_ha, "good-token", "https://ha.example"))
    devs, meta = client.devices()
    assert meta["version"] == "2026.11.3"
    assert {d.id for d in devs} == {"dev_shelly", "dev_udm", "dev_ap", "dev_sw", "dev_hue"}
    assert client.device("dev_shelly_unifi").id == "dev_shelly"   # merged ids resolve too


def test_client_rejected_token(fake_ha):
    with pytest.raises(HAError, match="Zugriffstoken"):
        HAClient(HASettings(fake_ha, "bad")).devices()


def test_client_unreachable():
    with pytest.raises(HAError, match="nicht erreichbar"):
        HAClient(HASettings("http://127.0.0.1:9", "x")).devices()


# --------------------------------------------------------------------------- REST endpoints

@pytest.fixture()
def api(tmp_path, monkeypatch, fake_ha):
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LS_DRY_RUN", "1")
    monkeypatch.setenv("LS_HA_URL", fake_ha)
    monkeypatch.setenv("LS_HA_TOKEN", "good-token")
    monkeypatch.setenv("LS_HA_PUBLIC_URL", "https://ha.example")
    from app.main import create_app
    with TestClient(create_app()) as c:
        yield c


def test_api_devices_and_status(api):
    st = api.get("/api/ha/status").json()
    assert st["configured"] and st["connected"] and st["url"] == "https://ha.example"
    assert "token" not in json.dumps(st).lower()     # the token is never exposed
    items = api.get("/api/ha/devices").json()["items"]
    assert any(d["name"] == "Toröffner" and d["variables"]["raum"] == "Hof" for d in items)


def test_api_print_for_devices(api):
    r = api.post("/api/ha/print", json={"device_ids": ["dev_shelly", "dev_ap"], "request_id": "ha-1"})
    assert r.status_code == 202, r.text
    job = r.json()["job"]
    assert job["label_count"] == 2 and job["source"] == "homeassistant" and "Toröffner" in job["title"]
    full = api.get(f"/api/jobs/{job['id']}").json()
    assert full["rows"][0]["ip"] == "192.168.1.170"
    assert api.post("/api/ha/print", json={"device_ids": ["nope"]}).status_code == 404


def test_api_not_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("LS_HA_URL", raising=False)
    monkeypatch.delenv("LS_HA_TOKEN", raising=False)
    from app.main import create_app
    with TestClient(create_app()) as c:
        assert c.get("/api/ha/status").json()["configured"] is False
        assert c.get("/api/ha/devices").status_code == 503


def test_bluetooth_twin_is_merged_and_private_ip_preferred():
    twin = {"id": "dev_ble", "name": "shellyplus1-08b61fd1499c (08:B6:1F:D1:49:9E)", "name_by_user": None,
            "connections": [["bluetooth", "08:b6:1f:d1:49:9e"]], "identifiers": [["bluetooth", "x"]],
            "disabled_by": None, "entry_type": None}
    gw = {"id": "dev_gw", "name": "Gateway", "connections": [["mac", "aa:bb:cc:00:00:09"]], "identifiers": [],
          "configuration_url": "http://192.168.1.254", "disabled_by": None, "entry_type": None, "config_entries": []}
    ents = ENTITIES + [{"entity_id": "device_tracker.gw", "device_id": "dev_gw"}]
    sts = STATES + [{"entity_id": "device_tracker.gw", "state": "home", "attributes": {"ip": "9.9.9.9"}}]
    devs = {d.id: d for d in normalize(DEVICES + [twin, gw], AREAS, FLOORS, ents, sts, ENTRIES)}
    assert "dev_ble" not in devs and "dev_ble" in devs["dev_shelly"].merged_ids
    assert devs["dev_gw"].ip == "192.168.1.254"      # private LAN address beats the public WAN address


# --------------------------------------------------------------------------- printing triggered from HA

ENTITY = "input_text.label_studio_druckauftrag"
REQUEST = json.dumps({"device_ids": ["dev_shelly_unifi"], "copies": 2, "t": "1"})


@pytest.fixture()
def fake_ha_entities():
    """Fake HA: answers subscribe_entities with an initial snapshot (old value, must NOT print) and then
    the same change twice (same context – must print once)."""
    from websockets.sync.server import serve
    received: list[dict] = []
    opts = {"entity_exists": True}
    responses = {"config/device_registry/list": DEVICES, "config/area_registry/list": AREAS,
                 "config/floor_registry/list": FLOORS, "config/entity_registry/list": ENTITIES,
                 "get_states": STATES, "config_entries/get": ENTRIES}

    def handler(ws):
        ws.send(json.dumps({"type": "auth_required"}))
        json.loads(ws.recv())
        ws.send(json.dumps({"type": "auth_ok", "ha_version": "2026.11.3"}))
        for raw in ws:
            msg = json.loads(raw)
            if msg["type"] == "subscribe_entities":
                assert msg["entity_ids"] == [ENTITY]
                ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": None}))
                snap = {ENTITY: {"s": json.dumps({"device_ids": ["dev_ap"], "t": "old"}), "c": "OLD"}} \
                    if opts["entity_exists"] else {}
                ws.send(json.dumps({"id": msg["id"], "type": "event", "event": {"a": snap}}))
                if opts["entity_exists"]:
                    change = {"id": msg["id"], "type": "event",
                              "event": {"c": {ENTITY: {"+": {"s": REQUEST, "c": "01CTX", "lc": 1.0}}}}}
                    ws.send(json.dumps(change))
                    ws.send(json.dumps(change))
                    bad = {"id": msg["id"], "type": "event",
                           "event": {"c": {ENTITY: {"+": {"s": "{kaputt", "c": "02CTX"}}}}}
                    ws.send(json.dumps(bad))
            elif msg["type"] == "call_service":
                received.append(msg)
                ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": None}))
            else:
                ws.send(json.dumps({"id": msg["id"], "type": "result", "success": True,
                                    "result": responses[msg["type"]]}))

    server = serve(handler, "127.0.0.1", 0)
    port = server.socket.getsockname()[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}", received, opts
    server.shutdown()


def _wait(cond, timeout=8):
    import time
    t = time.time()
    while time.time() - t < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


def _app(tmp_path, monkeypatch, url):
    monkeypatch.setenv("LS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LS_DRY_RUN", "1")
    monkeypatch.setenv("LS_HA_URL", url)
    monkeypatch.setenv("LS_HA_TOKEN", "t")
    from app.main import create_app
    return TestClient(create_app())


def test_helper_change_prints_once_and_reports_errors(tmp_path, monkeypatch, fake_ha_entities):
    url, received, _ = fake_ha_entities
    with _app(tmp_path, monkeypatch, url) as c:
        assert _wait(lambda: len(received) >= 1)                 # the broken request was reported
        jobs = c.get("/api/jobs").json()
        assert jobs["total"] == 1                                 # old value ignored, duplicate change ignored
        job = jobs["items"][0]
        assert job["source"] == "homeassistant" and job["request_id"] == "ha-01CTX"
        assert job["label_count"] == 2 and "Toröffner" in job["title"]
        assert received[0]["domain"] == "persistent_notification"
        assert "JSON" in received[0]["service_data"]["message"]
        assert c.get("/api/ha/status").json()["events"]["state"] == "listening"


def test_missing_helper_is_reported(tmp_path, monkeypatch, fake_ha_entities):
    url, _, opts = fake_ha_entities
    opts["entity_exists"] = False
    with _app(tmp_path, monkeypatch, url) as c:
        assert _wait(lambda: c.get("/api/ha/status").json()["events"]["state"] == "error")
        assert "existiert" in c.get("/api/ha/status").json()["events"]["error"]


def test_parse_request_formats():
    from app.integrations.homeassistant import parse_request
    assert parse_request("abc123") == {"device_ids": ["abc123"]}
    assert parse_request('{"device_ids": ["x"], "copies": 3}')["copies"] == 3
    assert parse_request("unknown") == {} and parse_request("") == {}
    with pytest.raises(HAError):
        parse_request("{nope")


def test_request_without_device_is_rejected():
    from app.api.routes import ha_print_from_event
    from app.jobs import JobError
    with pytest.raises(JobError):
        ha_print_from_event(None, {}, "x")  # type: ignore[arg-type]
