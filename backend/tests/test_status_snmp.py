import pytest

from app.printer import snmp
from app.printer.status import parse_status

REAL = bytes.fromhex("8020 4230 6f30 0400 0000 0c14 0000 0000 0000 0000 0000 0000 9008 0000 0000 0000")


def test_parse_real_status_from_device():
    s = parse_status(REAL)
    assert s.model == "PT-P900W"
    assert s.power == "Netzteil"
    assert s.errors == []
    assert s.media_width_mm == 12
    assert s.media_type == "Flexibles ID-Band"
    assert s.tape_color == "Weiß (Flex. ID)"
    assert s.text_color == "Schwarz"
    assert not s.printing


def test_parse_error_bits_and_unknowns():
    raw = bytearray(REAL)
    raw[8] = 0x01           # no media
    raw[9] = 0x10           # cover open
    raw[7] = 0x21           # incompatible media
    raw[24] = raw[25] = 0x00
    s = parse_status(bytes(raw))
    assert [e.code for e in s.errors] == ["no_media", "cover_open", "incompatible_media"]
    assert s.tape_color is None and s.text_color is None      # unknown -> None, never invented


def test_parse_rejects_garbage():
    with pytest.raises(ValueError):
        parse_status(b"\x00" * 32)


def _response(rid, varbinds):
    vb = b"".join(snmp._tlv(0x30, snmp._oid(o) + v) for o, v in varbinds)
    pdu = snmp._tlv(0xA2, snmp._int(rid) + snmp._int(0) + snmp._int(0) + snmp._tlv(0x30, vb))
    return snmp._tlv(0x30, snmp._int(1) + snmp._tlv(0x04, b"public") + pdu)


def test_snmp_roundtrip():
    rid = 4242
    resp = _response(rid, [(snmp.OID_BROTHER_STATUS, snmp._tlv(0x04, REAL)),
                           (snmp.OID_HR_PRINTER_STATUS, snmp._int(3)),
                           (snmp.OID_SERIAL, b"\x81\x00")])
    out = snmp.parse_response(resp, rid)
    assert out[snmp.OID_BROTHER_STATUS] == REAL
    assert out[snmp.OID_HR_PRINTER_STATUS] == 3
    assert out[snmp.OID_SERIAL] is None


def test_snmp_request_encoding():
    req = snmp.build_get([snmp.OID_BROTHER_STATUS], "public", 7)
    assert req[0] == 0x30 and b"public" in req and snmp._oid(snmp.OID_BROTHER_STATUS) in req
    assert snmp._decode_oid(snmp._oid(snmp.OID_BROTHER_STATUS)[2:]) == snmp.OID_BROTHER_STATUS


def test_snmp_mismatched_request_id():
    with pytest.raises(snmp.SnmpError):
        snmp.parse_response(_response(1, []), 2)


def test_no_printer_query_while_printing(monkeypatch):
    """During a print job the service must not send SNMP/TCP probes (they cause re-prints on the device)."""
    from app.printer import service as svc_mod
    calls = []
    monkeypatch.setattr(svc_mod.snmp, "snmp_get", lambda *a, **k: calls.append("snmp") or {})
    monkeypatch.setattr(svc_mod.transport, "check_port", lambda *a, **k: calls.append("tcp") or True)
    s = svc_mod.PrinterService(svc_mod.PrinterSettings(host="192.0.2.1"))
    s.set_quiet(True)
    snap = s.snapshot(max_age=0, check_port=True)
    assert calls == [] and snap.busy and snap.hr_status == "printing"
    s.set_quiet(False)
    s.snapshot(max_age=0)
    assert calls                                   # normal operation queries again


def test_communication_flag_is_a_notice_not_an_error():
    raw = bytearray(REAL)
    raw[9] = 0x04            # "communication error" – set by the device after half-cut jobs
    s = parse_status(bytes(raw))
    assert s.errors == [] and [n.code for n in s.notices] == ["communication_error"]
    raw[9] = 0x04 | 0x10     # + cover open: still blocks
    assert [e.code for e in parse_status(bytes(raw)).errors] == ["cover_open"]
