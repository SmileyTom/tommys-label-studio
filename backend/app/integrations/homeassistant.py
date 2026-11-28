"""Home Assistant integration (read-only).

Reads the device, area, floor and entity registries plus device-tracker states over the
HA WebSocket API and turns them into label variables (name, room, type, IP, MAC, link …).

Design notes (based on a real installation with Shelly + UniFi):
* The UniFi integration creates a *second* device entry for every client it tracks
  (e.g. a Shelly appears once from the Shelly integration and once from UniFi). Devices
  sharing a MAC address are therefore merged; the entry with integration identifiers wins.
* The most reliable IP is the `ip` attribute of a router-based device_tracker; otherwise
  the host of `configuration_url` is used – unless that host is shared by many devices
  (UniFi network devices all point to the controller URL).
* Nothing is guessed: unknown values stay empty.
"""
from __future__ import annotations

import ipaddress
import itertools
import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from urllib.parse import urlparse


class HAError(Exception):
    pass


@dataclass
class HASettings:
    url: str                    # e.g. http://homeassistant.local:8123 (used for the API)
    token: str                  # long-lived access token
    public_url: str | None = None   # base for links on labels, defaults to url


@dataclass
class HADevice:
    id: str
    name: str
    area: str = ""
    floor: str = ""
    manufacturer: str = ""
    model: str = ""
    model_id: str = ""
    firmware: str = ""
    serial: str = ""
    mac: str = ""
    ip: str = ""
    hostname: str = ""
    config_url: str = ""
    ha_url: str = ""
    integrations: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    merged_ids: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return self.config_url or self.ha_url

    def variables(self) -> dict[str, str]:
        """Placeholder values for label templates."""
        return {
            "name": self.name, "raum": self.area, "etage": self.floor, "typ": self.model or self.manufacturer,
            "hersteller": self.manufacturer, "modell": self.model, "modell_id": self.model_id,
            "ip": self.ip, "mac": self.mac.upper(), "hostname": self.hostname, "url": self.url,
            "ha_url": self.ha_url, "firmware": self.firmware, "seriennummer": self.serial,
            "geraete_id": self.id,
        }

    def to_dict(self) -> dict:
        d = asdict(self)
        d["url"] = self.url
        d["variables"] = self.variables()
        return d


# =========================================================================== normalisation (pure)

def _host_ip(url: str | None) -> str:
    if not url:
        return ""
    try:
        host = urlparse(url).hostname or ""
        ipaddress.ip_address(host)
        return host
    except ValueError:
        return ""


def _is_private(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


# "<hostname> (AA:BB:CC:DD:EE:FF)": extra entries some integrations (e.g. Bluetooth) create for a device
_TWIN_NAME = re.compile(r"^(?P<host>\S+) \((?P<mac>[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\)$")


def _mac(dev: dict) -> str:
    for kind, value in dev.get("connections") or []:
        if kind == "mac":
            return value.lower()
    return ""


def _rank(dev: dict) -> tuple:
    """Higher is better: entries created by the device's own integration beat tracker-only entries."""
    return (bool(dev.get("identifiers")), bool(dev.get("name_by_user")), bool(dev.get("configuration_url")),
            bool(dev.get("sw_version")))


def normalize(devices: list[dict], areas: list[dict], floors: list[dict], entities: list[dict],
              states: list[dict], config_entries: list[dict] | None = None,
              link_base: str = "") -> list[HADevice]:
    area_by_id = {a["area_id"]: a for a in areas}
    floor_by_id = {f["floor_id"]: f.get("name", "") for f in floors}
    domain_by_entry = {e["entry_id"]: e.get("domain", "") for e in (config_entries or [])}

    # device_id -> tracker attributes (ip, host_name, mac)
    state_by_entity = {s["entity_id"]: s for s in states}
    tracker: dict[str, dict] = {}
    for ent in entities:
        eid, did = ent.get("entity_id", ""), ent.get("device_id")
        if did and eid.startswith("device_tracker."):
            attrs = (state_by_entity.get(eid) or {}).get("attributes") or {}
            if attrs.get("ip") or attrs.get("host_name"):
                tracker[did] = attrs

    usable = [d for d in devices if not d.get("disabled_by") and d.get("entry_type") != "service"]

    # group by MAC (devices without MAC stay alone)
    groups: list[list[dict]] = []
    by_mac: dict[str, list[dict]] = {}
    for d in usable:
        m = _mac(d)
        if m:
            by_mac.setdefault(m, []).append(d)
        else:
            groups.append([d])
    groups.extend(by_mac.values())

    # merge "<hostname> (MAC)" twins into the device whose technical name is that hostname
    by_tech_name: dict[str, list[dict]] = {}
    for g in groups:
        for d in g:
            if d.get("name"):
                by_tech_name.setdefault(d["name"].lower(), g)
    merged: list[list[dict]] = []
    for g in groups:
        m = _TWIN_NAME.match(g[0].get("name_by_user") or g[0].get("name") or "") if len(g) == 1 else None
        target = by_tech_name.get(m.group("host").lower()) if m else None
        if target is not None and target is not g:
            target.extend(g)
        else:
            merged.append(g)
    groups = merged

    # configuration_url hosts shared by several *physical* devices point to a hub/controller
    host_count: dict[str, int] = {}
    for group in groups:
        for h in {_host_ip(g.get("configuration_url")) for g in group} - {""}:
            host_count[h] = host_count.get(h, 0) + 1

    out: list[HADevice] = []
    for group in groups:
        group.sort(key=_rank, reverse=True)
        primary = group[0]
        name = primary.get("name_by_user") or primary.get("name") or ""
        if not name:
            name = next((g.get("name_by_user") or g.get("name") for g in group if g.get("name_by_user") or g.get("name")), "")
        if not name:
            continue
        area_id = next((g.get("area_id") for g in group if g.get("area_id")), None)
        area = area_by_id.get(area_id) or {}
        candidates: list[str] = []
        hostname = ""
        for g in group:
            t = tracker.get(g["id"])
            if t:
                if t.get("ip"):
                    candidates.append(str(t["ip"]))
                hostname = hostname or str(t.get("host_name") or "")
        config_url = next((g.get("configuration_url") for g in group if g.get("configuration_url")), "") or ""
        h = _host_ip(config_url)
        if h and host_count.get(h, 0) == 1:
            candidates.append(h)
        # a label wants the LAN address – e.g. a gateway's tracker reports its public WAN IP
        ip = next((c for c in candidates if _is_private(c)), candidates[0] if candidates else "")
        if config_url and host_count.get(_host_ip(config_url), 0) > 1:
            config_url = ""    # controller URL, not this device's own page

        def first(key: str) -> str:
            return next((str(g.get(key)) for g in group if g.get(key)), "")

        integrations = sorted({domain_by_entry.get(e, "") for g in group for e in g.get("config_entries") or []} - {""})
        out.append(HADevice(
            id=primary["id"], name=name, area=area.get("name", ""),
            floor=floor_by_id.get(area.get("floor_id"), "") if area else "",
            manufacturer=primary.get("manufacturer") or first("manufacturer"),
            model=primary.get("model") or first("model"), model_id=primary.get("model_id") or first("model_id"),
            firmware=primary.get("sw_version") or first("sw_version"), serial=first("serial_number"),
            mac=_mac(primary), ip=ip, hostname=hostname, config_url=config_url,
            ha_url=f"{link_base.rstrip('/')}/config/devices/device/{primary['id']}" if link_base else "",
            integrations=integrations,
            labels=sorted({l for g in group for l in g.get("labels") or []}),
            merged_ids=[g["id"] for g in group[1:]],
        ))
    out.sort(key=lambda d: (d.area.lower() or "~", d.name.lower()))
    return out


# =========================================================================== WebSocket client

class HAClient:
    """Minimal synchronous HA WebSocket client with a short-lived cache."""

    CACHE_SECONDS = 60

    def __init__(self, settings: HASettings | None):
        self.settings = settings
        self._lock = threading.Lock()
        self._cache: tuple[float, list[HADevice], dict] | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings and self.settings.url and self.settings.token)

    def _ws_url(self) -> str:
        u = urlparse(self.settings.url)  # type: ignore[union-attr]
        scheme = "wss" if u.scheme == "https" else "ws"
        return f"{scheme}://{u.netloc}{u.path.rstrip('/')}/api/websocket"

    def _fetch(self) -> tuple[list[HADevice], dict]:
        from websockets.exceptions import InvalidStatus, WebSocketException
        from websockets.sync.client import connect

        if not self.configured:
            raise HAError("Home Assistant ist nicht konfiguriert (LS_HA_URL / LS_HA_TOKEN)")
        s = self.settings
        ids = itertools.count(1)
        try:
            with connect(self._ws_url(), open_timeout=6, close_timeout=2, max_size=64 * 1024 * 1024) as ws:
                hello = json.loads(ws.recv(timeout=6))
                if hello.get("type") != "auth_required":
                    raise HAError("Unerwartete Antwort von Home Assistant")
                ws.send(json.dumps({"type": "auth", "access_token": s.token}))
                auth = json.loads(ws.recv(timeout=6))
                if auth.get("type") != "auth_ok":
                    raise HAError("Home Assistant hat das Zugriffstoken abgelehnt")
                version = auth.get("ha_version", "")

                def call(msg_type: str) -> list:
                    mid = next(ids)
                    ws.send(json.dumps({"id": mid, "type": msg_type}))
                    while True:
                        msg = json.loads(ws.recv(timeout=20))
                        if msg.get("id") == mid:
                            if not msg.get("success"):
                                raise HAError(f"{msg_type}: {(msg.get('error') or {}).get('message', 'Fehler')}")
                            return msg.get("result") or []

                devices = call("config/device_registry/list")
                areas = call("config/area_registry/list")
                try:
                    floors = call("config/floor_registry/list")
                except HAError:
                    floors = []
                entities = call("config/entity_registry/list")
                states = call("get_states")
                try:
                    entries = call("config_entries/get")
                except HAError:
                    entries = []
        except InvalidStatus as e:
            raise HAError(f"Home Assistant lehnt die Verbindung ab (HTTP {e.response.status_code})")
        except (OSError, TimeoutError, WebSocketException) as e:
            raise HAError(f"Home Assistant unter {s.url} nicht erreichbar: {e}")
        result = normalize(devices, areas, floors, entities, states, entries, s.public_url or s.url)
        meta = {"version": version, "device_count": len(devices), "fetched_at": time.time()}
        return result, meta

    def call_service(self, domain: str, service: str, data: dict, timeout: float = 120.0) -> dict:
        """One-shot service call with `return_response` (e.g. ai_task.generate_data)."""
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
        if not self.configured:
            raise HAError("Home Assistant ist nicht konfiguriert (LS_HA_URL / LS_HA_TOKEN)")
        try:
            with connect(self._ws_url(), open_timeout=6, close_timeout=2, max_size=16 * 1024 * 1024) as ws:
                json.loads(ws.recv(timeout=6))
                ws.send(json.dumps({"type": "auth", "access_token": self.settings.token}))
                if json.loads(ws.recv(timeout=6)).get("type") != "auth_ok":
                    raise HAError("Home Assistant hat das Zugriffstoken abgelehnt")
                ws.send(json.dumps({"id": 1, "type": "call_service", "domain": domain, "service": service,
                                    "service_data": data, "return_response": True}))
                while True:
                    msg = json.loads(ws.recv(timeout=timeout))
                    if msg.get("id") == 1:
                        if not msg.get("success"):
                            raise HAError(f"{domain}.{service}: {(msg.get('error') or {}).get('message', 'Fehler')}")
                        return (msg.get("result") or {}).get("response") or {}
        except TimeoutError:
            raise HAError(f"{domain}.{service}: keine Antwort innerhalb von {int(timeout)} s")
        except (OSError, WebSocketException) as e:
            raise HAError(f"Home Assistant nicht erreichbar: {e}")

    def find_entities(self, domain: str) -> list[dict]:
        """Current states of all entities of a domain (one-shot)."""
        from websockets.sync.client import connect
        with connect(self._ws_url(), open_timeout=6, close_timeout=2, max_size=64 * 1024 * 1024) as ws:
            json.loads(ws.recv(timeout=6))
            ws.send(json.dumps({"type": "auth", "access_token": self.settings.token}))
            if json.loads(ws.recv(timeout=6)).get("type") != "auth_ok":
                raise HAError("Home Assistant hat das Zugriffstoken abgelehnt")
            ws.send(json.dumps({"id": 1, "type": "get_states"}))
            while True:
                msg = json.loads(ws.recv(timeout=20))
                if msg.get("id") == 1:
                    return [st for st in msg.get("result") or [] if st["entity_id"].startswith(domain + ".")]

    def devices(self, refresh: bool = False) -> tuple[list[HADevice], dict]:
        with self._lock:
            if self._cache and not refresh and time.time() - self._cache[0] < self.CACHE_SECONDS:
                return self._cache[1], self._cache[2]
            devs, meta = self._fetch()
            self._cache = (time.time(), devs, meta)
            return devs, meta

    def device(self, device_id: str) -> HADevice:
        devs, _ = self.devices()
        for d in devs:
            if d.id == device_id or device_id in d.merged_ids:
                return d
        devs, _ = self.devices(refresh=True)
        for d in devs:
            if d.id == device_id or device_id in d.merged_ids:
                return d
        raise HAError(f"Gerät {device_id} nicht in Home Assistant gefunden")


# =========================================================================== print-request listener

TRIGGER_ENTITY = "input_text.label_studio_druckauftrag"


def parse_request(value: str) -> dict:
    """The helper holds JSON like {"device_ids": [...], "template_id": "...", "copies": 1, "t": "<nonce>"}.
    A bare device id is accepted as well."""
    value = (value or "").strip()
    if not value or value in ("unknown", "unavailable"):
        return {}
    if value.startswith("{"):
        try:
            data = json.loads(value)
        except ValueError:
            raise HAError("Druckauftrag ist kein gültiges JSON")
        return data if isinstance(data, dict) else {}
    return {"device_ids": [value]}


class HAPrintListener:
    """Watches one helper entity (default `input_text.label_studio_druckauftrag`) and prints when a Home
    Assistant script writes a request into it.

    Uses `subscribe_entities`, which works for non-admin users – so the token can belong to a
    least-privilege account. Only *changes* trigger a print (never the value present at start-up); the
    context id of the change is the idempotency key. Failures are reported as persistent notifications.
    """

    def __init__(self, settings: HASettings, on_print, entity_id: str = TRIGGER_ENTITY, log=None):
        import logging
        self.settings = settings
        self.on_print = on_print           # callable(request: dict, request_id: str) -> job dict
        self.entity_id = entity_id
        self.log = log or logging.getLogger("labelstudio.ha")
        self.state = "starting"
        self.error: str | None = None
        self.last_request_at: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ws = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="ha-print-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            if self._ws:
                self._ws.close()
        except Exception:
            pass
        if self._thread:
            self._thread.join(timeout=5)

    def status(self) -> dict:
        return {"state": self.state, "error": self.error, "entity_id": self.entity_id,
                "last_request_at": self.last_request_at}

    def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                self._session()
                backoff = 2.0
            except HAError as e:
                self.state, self.error = "error", str(e)
            except Exception as e:  # connection drops etc.
                self.state, self.error = "reconnecting", f"Verbindung unterbrochen: {e}"
            if self._stop.wait(backoff):
                break
            backoff = min(backoff * 2, 300.0)

    def _session(self) -> None:
        from websockets.sync.client import connect
        s = self.settings
        u = urlparse(s.url)
        ws_url = f"{'wss' if u.scheme == 'https' else 'ws'}://{u.netloc}{u.path.rstrip('/')}/api/websocket"
        ids = itertools.count(1)
        with connect(ws_url, open_timeout=6, close_timeout=2, ping_interval=30, ping_timeout=20) as ws:
            self._ws = ws
            json.loads(ws.recv(timeout=6))
            ws.send(json.dumps({"type": "auth", "access_token": s.token}))
            if json.loads(ws.recv(timeout=6)).get("type") != "auth_ok":
                raise HAError("Home Assistant hat das Zugriffstoken abgelehnt")
            sub_id = next(ids)
            ws.send(json.dumps({"id": sub_id, "type": "subscribe_entities", "entity_ids": [self.entity_id]}))
            self.state, self.error = "listening", None
            seen_initial = False
            for raw in ws:
                if self._stop.is_set():
                    return
                msg = json.loads(raw)
                if msg.get("id") != sub_id:
                    continue
                if msg.get("type") == "result" and not msg.get("success"):
                    raise HAError(f"Beobachten von {self.entity_id} nicht möglich: "
                                  f"{(msg.get('error') or {}).get('message', 'Fehler')}")
                if msg.get("type") != "event":
                    continue
                ev = msg.get("event") or {}
                if "a" in ev:                               # initial snapshot: never print
                    if self.entity_id not in ev["a"] and not seen_initial:
                        self.state = "error"
                        self.error = f"Helfer {self.entity_id} existiert in Home Assistant nicht"
                    seen_initial = True
                    continue
                change = (ev.get("c") or {}).get(self.entity_id, {}).get("+") or {}
                if "s" not in change:
                    continue
                self.state, self.error = "listening", None
                ctx = change.get("c")
                ctx_id = ctx.get("id") if isinstance(ctx, dict) else (ctx or str(change.get("lc") or time.time()))
                self._handle(ws, ids, str(change["s"]), str(ctx_id))

    def _handle(self, ws, ids, value: str, ctx_id: str) -> None:
        self.last_request_at = time.time()
        try:
            req = parse_request(value)
            if not req:
                return
            request_id = str(req.get("request_id") or f"ha-{ctx_id}")[:80]
            job = self.on_print(req, request_id)
            self.log.info("HA print request -> job %s", job.get("id"))
        except Exception as e:  # report every failure back to HA
            self.log.warning("HA print request failed: %s", e)
            ws.send(json.dumps({"id": next(ids), "type": "call_service", "domain": "persistent_notification",
                                "service": "create", "service_data": {
                                    "title": "Etikettendruck fehlgeschlagen", "message": str(e),
                                    "notification_id": "label_studio_print_error"}}))
