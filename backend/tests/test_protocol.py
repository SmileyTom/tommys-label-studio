import os
import random

import pytest
from PIL import Image, ImageDraw

from app.printer import protocol as p


# --- command bytes exactly as given in the Brother manual (section 2.1 examples)

def test_commands_match_manual_examples():
    assert p.cmd_initialize() == bytes.fromhex("1b40")
    assert p.cmd_raster_mode() == bytes.fromhex("1b696101")
    assert p.cmd_various_mode(auto_cut=True) == bytes.fromhex("1b694d40")
    assert p.cmd_cut_each(1) == bytes.fromhex("1b694101")
    assert p.cmd_advanced_mode(half_cut=True, chain=False) == bytes.fromhex("1b694b0c")  # half cut + no chain
    assert p.cmd_margin(14) == bytes.fromhex("1b69640e00")                               # 1 mm @ 360 dpi
    assert p.cmd_compression(True) == bytes.fromhex("4d02")
    assert p.cmd_invalidate() == b"\x00" * 200


def test_advanced_mode_bits():
    assert p.cmd_advanced_mode(chain=True)[-1] == 0x00
    assert p.cmd_advanced_mode(high_res=True)[-1] == 0x48
    assert p.cmd_various_mode(auto_cut=False, mirror=True)[-1] == 0x80


def test_print_information_layout():
    cmd = p.cmd_print_information(343, p.TAPES["12"], page=2)
    assert cmd == bytes.fromhex("1b697a84000c0057010000" "0200")
    hs = p.cmd_print_information(100, p.TAPES["hs-11.7"], page=0)
    assert hs[3] == 0x86 and hs[4] == 0x11  # PI_KIND set for heat-shrink tubes


def test_packbits_manual_example():
    data = bytes(20) + bytes.fromhex("2222 23babfa2222b")
    enc = p.packbits(data)
    assert enc[:2] == bytes.fromhex("ed00")      # 20× 00 -> ED 00
    assert enc[2:4] == bytes.fromhex("ff22")     # 2× 22 -> FF 22
    assert p.unpackbits(enc) == data


@pytest.mark.parametrize("seed", range(30))
def test_packbits_roundtrip(seed):
    rnd = random.Random(seed)
    data = bytes(rnd.choice([0, 0, 0, 255, rnd.randrange(256)]) for _ in range(70))
    assert p.unpackbits(p.packbits(data)) == data
    assert len(p.packbits(data)) <= 71


@pytest.mark.parametrize("key", list(p.TAPES))
def test_tape_tables_consistent(key):
    t = p.TAPES[key]
    assert t.left_pins + t.print_dots + t.right_pins == p.TOTAL_PINS
    assert t.offset_dots * 2 + t.print_dots <= t.width_dots + 1


@pytest.mark.parametrize("key", ["3.5", "6", "9", "12", "18", "24", "36"])
def test_raster_pin_mapping(key):
    t = p.TAPES[key]
    img = Image.new("1", (3, t.print_dots), 1)
    img.putpixel((0, 0), 0)                      # first printable pin
    img.putpixel((1, t.print_dots - 1), 0)       # last printable pin
    lines = p.bitmap_to_raster_lines(img, t)
    v0 = int.from_bytes(lines[0], "big")
    v1 = int.from_bytes(lines[1], "big")
    assert v0 == 1 << (p.TOTAL_PINS - 1 - t.left_pins)
    assert v1 == 1 << (p.TOTAL_PINS - 1 - (t.left_pins + t.print_dots - 1))
    assert lines[2] == bytes(70)


def test_raster_rejects_wrong_height():
    with pytest.raises(ValueError):
        p.bitmap_to_raster_lines(Image.new("1", (10, 100), 1), p.TAPES["12"])


def _page(t, n=200):
    img = Image.new("1", (n, t.print_dots), 1)
    ImageDraw.Draw(img).rectangle([10, 10, n - 10, t.print_dots - 10], fill=0)
    return p.bitmap_to_raster_lines(img, t)


def test_build_single_page_job_structure():
    t = p.TAPES["12"]
    job = p.build_job([_page(t)], t, p.JobOptions())
    assert job.startswith(b"\x00" * 200 + b"\x1b@\x1bia\x01\x1biz")
    assert job.endswith(b"\x1a") and job.count(b"\x1biz") == 1
    assert job[job.index(b"\x1biz") + 3 + 8] == 2          # single page => "last page"


def test_build_multi_page_job_page_kinds():
    t = p.TAPES["12"]
    job = p.build_job([_page(t), _page(t), _page(t)], t, p.JobOptions())
    kinds = []
    i = 0
    while (i := job.find(b"\x1biz", i)) >= 0:
        kinds.append(job[i + 3 + 8])
        i += 1
    assert kinds == [0, 1, 2]
    assert job.count(b"\x0c") >= 2 and job.endswith(b"\x1a")


def test_compressed_and_raw_jobs_decode_to_same_lines():
    t = p.TAPES["24"]
    lines = _page(t, 120)
    comp = p.build_job([lines], t, p.JobOptions(compress=True))
    raw = p.build_job([lines], t, p.JobOptions(compress=False))
    assert len(comp) < len(raw)

    def decode(job):
        i = job.index(b"\x1bid") + 5 + 2
        out = []
        while job[i] != 0x1A:
            if job[i] == ord("Z"):
                out.append(bytes(70)); i += 1
            else:
                n = job[i + 1] | job[i + 2] << 8
                d = job[i + 3:i + 3 + n]
                out.append(p.unpackbits(d) if job[job.index(b"\x1bid") + 6] == 2 else d)
                i += 3 + n
        return out
    assert decode(comp) == lines
    assert decode(raw) == lines


def test_validation_rejects_bad_input():
    t = p.TAPES["12"]
    with pytest.raises(p.JobValidationError):
        p.build_job([_page(t, 30)], t, p.JobOptions())              # < 4 mm
    with pytest.raises(p.JobValidationError):
        p.build_job([_page(t)], t, p.JobOptions(margin_dots=5))     # < 1 mm margin
    bad = [b"\xff" * 70] * 100                                     # dots outside the print area
    with pytest.raises(p.JobValidationError):
        p.build_job([bad], t, p.JobOptions())
    with pytest.raises(p.JobValidationError):
        p.build_job([_page(p.TAPES["hs-11.7"])], p.TAPES["hs-11.7"], p.JobOptions(high_res=True))


def test_phase1_job_is_reproduced_byte_for_byte():
    """The physically confirmed Phase-1 test label must still produce the identical job."""
    here = os.path.dirname(__file__)
    png = os.path.join(here, "..", "..", "phase1", "out", "test001.png")
    binf = os.path.join(here, "..", "..", "phase1", "out", "test001.bin")
    if not os.path.exists(png):
        pytest.skip("phase-1 artefacts not present")
    t = p.TAPES["12"]
    lines = p.bitmap_to_raster_lines(Image.open(png).convert("1"), t)
    assert p.build_job([lines], t, p.JobOptions(margin_dots=14)) == open(binf, "rb").read()
