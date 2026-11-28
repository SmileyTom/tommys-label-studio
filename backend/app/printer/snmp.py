"""Minimal SNMP v2c GET client (pure Python, UDP).

Over TCP/9100 the PT-P900W does not answer the raster status request; it exposes the identical
32-byte block in Brother's private MIB instead. A tiny BER codec avoids a heavy SNMP dependency.
"""
from __future__ import annotations

import os
import socket

OID_BROTHER_STATUS = "1.3.6.1.4.1.2435.3.3.9.1.6.1.0"
OID_SYS_DESCR = "1.3.6.1.2.1.1.1.0"
OID_HR_DEVICE_DESCR = "1.3.6.1.2.1.25.3.2.1.3.1"
OID_HR_PRINTER_STATUS = "1.3.6.1.2.1.25.3.5.1.1.1"   # 1 other 2 unknown 3 idle 4 printing 5 warmup
OID_MEDIA_NAME = "1.3.6.1.2.1.43.8.2.1.12.1.1"
OID_SERIAL = "1.3.6.1.4.1.2435.2.3.9.4.2.1.5.5.1.0"
OID_FIRMWARE = "1.3.6.1.4.1.2435.2.4.3.99.3.1.6.1.2.5"


class SnmpError(Exception):
    pass


# --------------------------------------------------------------------------- BER encoding

def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _len(len(value)) + value


def _int(v: int) -> bytes:
    return _tlv(0x02, v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big", signed=True))


def _oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.strip(".").split(".")]
    body = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        body += bytes(reversed(chunk))
    return _tlv(0x06, bytes(body))


def build_get(oids: list[str], community: str, request_id: int) -> bytes:
    varbinds = b"".join(_tlv(0x30, _oid(o) + b"\x05\x00") for o in oids)
    pdu = _tlv(0xA0, _int(request_id) + _int(0) + _int(0) + _tlv(0x30, varbinds))
    return _tlv(0x30, _int(1) + _tlv(0x04, community.encode()) + pdu)


# --------------------------------------------------------------------------- BER decoding

def _read(data: bytes, i: int) -> tuple[int, bytes, int]:
    tag = data[i]
    n = data[i + 1]
    i += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(data[i:i + k], "big")
        i += k
    return tag, data[i:i + n], i + n


def _decode_oid(b: bytes) -> str:
    parts = [b[0] // 40, b[0] % 40]
    v = 0
    for byte in b[1:]:
        v = (v << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(v)
            v = 0
    return ".".join(map(str, parts))


def parse_response(data: bytes, request_id: int) -> dict[str, object]:
    _, msg, _ = _read(data, 0)
    i = 0
    _, _version, i = _read(msg, i)
    _, _community, i = _read(msg, i)
    tag, pdu, _ = _read(msg, i)
    if tag != 0xA2:
        raise SnmpError(f"Unerwarteter PDU-Typ 0x{tag:02x}")
    j = 0
    _, rid, j = _read(pdu, j)
    if int.from_bytes(rid, "big", signed=True) != request_id:
        raise SnmpError("Antwort passt nicht zur Anfrage")
    _, err, j = _read(pdu, j)
    _, _idx, j = _read(pdu, j)
    if int.from_bytes(err, "big"):
        raise SnmpError(f"SNMP-Fehlerstatus {int.from_bytes(err, 'big')}")
    _, vbl, _ = _read(pdu, j)
    out: dict[str, object] = {}
    k = 0
    while k < len(vbl):
        _, vb, k = _read(vbl, k)
        _, oid_b, m = _read(vb, 0)
        vtag, val, _ = _read(vb, m)
        oid = _decode_oid(oid_b)
        if vtag == 0x04:
            out[oid] = val
        elif vtag in (0x02, 0x41, 0x42, 0x43):
            out[oid] = int.from_bytes(val, "big", signed=vtag == 0x02)
        elif vtag == 0x06:
            out[oid] = _decode_oid(val)
        else:  # NULL, noSuchObject (0x80), noSuchInstance (0x81), endOfMibView (0x82)
            out[oid] = None
    return out


def snmp_get(host: str, oids: list[str], community: str = "public", timeout: float = 2.0,
             retries: int = 1, port: int = 161) -> dict[str, object]:
    last: Exception | None = None
    for _ in range(retries + 1):
        rid = int.from_bytes(os.urandom(3), "big")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        try:
            sock.sendto(build_get(oids, community, rid), (host, port))
            while True:
                data, _ = sock.recvfrom(65535)
                try:
                    return parse_response(data, rid)
                except SnmpError as e:
                    if "passt nicht" in str(e):
                        continue
                    raise
        except (socket.timeout, OSError) as e:
            last = e
        finally:
            sock.close()
    raise SnmpError(f"Keine SNMP-Antwort von {host} ({last})")
