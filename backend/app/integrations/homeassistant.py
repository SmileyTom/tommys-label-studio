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
