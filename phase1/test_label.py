"""Phase 1: render + validate + (optionally) print the first test label.

    LS_PRINTER_HOST=<ip> python phase1/test_label.py status            # read status only
    python phase1/test_label.py preview           # render + validate, write PNG + .bin, no printing
    python phase1/test_label.py print             # status check, then real print
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
import brother_pt as bp  # noqa: E402

import os
HOST = os.environ.get("LS_PRINTER_HOST", "")  # printer IP, e.g. 192.168.1.50
IFACE, CLIENTADDR = None, None  # optional: interface / source address for multi-homed hosts
OUT = Path(__file__).parent / "out"
SAFE = 16  # dots kept blank at both edges of the print area (pin-offset uncertainty between libraries)
PAD_X = 10  # dots blank before/after text along the tape (margins come on top)

FONT = "/System/Library/Fonts/HelveticaNeue.ttc"


def font(size, index):
    return ImageFont.truetype(FONT, size, index=index)


def render(tape_mm: float) -> Image.Image:
    _, area, _ = bp.TZE_PINS[tape_mm]
    usable = area - 2 * SAFE
    lines = [("LABEL STUDIO", font(44, 1)), ("Direct Network Printing", font(30, 0)), ("Test #001", font(30, 0))]
    probe = ImageDraw.Draw(Image.new("1", (1, 1)))
    boxes = [probe.textbbox((0, 0), t, font=f) for t, f in lines]
    heights = [b[3] - b[1] for b in boxes]
    widths = [b[2] - b[0] for b in boxes]
    gap = (usable - sum(heights)) // (len(lines) - 1)
    if gap < 3:
        raise ValueError(f"text does not fit: needs {sum(heights)} dots, usable {usable}")
    length = max(widths) + 2 * PAD_X
    img = Image.new("1", (length, area), 1)
    d = ImageDraw.Draw(img)
    y = SAFE
    for (t, f), b, h, w in zip(lines, boxes, heights, widths):
        d.text(((length - w) // 2 - b[0], y - b[1]), t, font=f, fill=0)
        y += h + gap
    return img


def status():
    st = bp.read_status_snmp(HOST, clientaddr=CLIENTADDR)
    print(f"Model:      {st.model}\nBattery:    {st.battery}\nErrors:     {st.errors or 'none'}\n"
          f"Tape width: {st.tape_width} mm (raw {st.media_width_mm})\nMedia type: {st.media_type}\n"
          f"Tape color: {st.tape_color}\nText color: {st.text_color}\nStatus:     {st.status_type}, {st.phase}\n"
          f"Raw:        {st.raw.hex(' ')}")
    return st


def main(mode: str):
    st = status()
    if mode == "status":
        return
    if st.errors:
        sys.exit(f"Printer reports errors, aborting: {st.errors}")
    if st.tape_width is None:
        sys.exit("Tape width unknown/none, aborting")
    tape = st.tape_width
    img = render(tape)
    OUT.mkdir(exist_ok=True)
    img.save(OUT / "test001.png")
    # preview with physical tape: 10-dot unprintable border top/bottom (12 mm tape = 170 dots)
    lines = bp.image_to_raster_lines(img, tape)
    # validation: no dot outside print area, round-trip compression
    left, area, _ = bp.TZE_PINS[tape]
    mask_ok = ((1 << area) - 1) << (bp.TOTAL_PINS - left - area)
    assert all(int.from_bytes(l, "big") & ~mask_ok == 0 for l in lines), "dots outside print area"
    assert all(bp.unpackbits(bp.packbits(l)) == l for l in lines), "packbits round-trip failed"
    opts = bp.JobOptions(tape_mm=tape, auto_cut=True, margin_dots=bp.MIN_MARGIN_DOTS, compress=True)
    job = bp.build_job([lines], opts)
    (OUT / "test001.bin").write_bytes(job)
    mm = len(lines) / bp.DPI * 25.4
    print(f"\nLabel: {img.width} x {img.height} dots = {mm:.1f} mm print length (+2x{opts.margin_dots} dots margin "
          f"= {mm + 2 * opts.margin_dots / bp.DPI * 25.4:.1f} mm), job {len(job)} bytes")
    if mode != "print":
        return
    back = bp.send_raw(HOST, job, iface=IFACE, read_back=5)
    print("bytes returned on 9100:", back.hex(" ") or "(none)")
    import time
    for _ in range(10):
        time.sleep(2)
        try:
            st = bp.read_status_snmp(HOST, clientaddr=CLIENTADDR)
            print("post status:", st.status_type, st.phase, st.errors or "no errors")
            if st.phase.startswith("Editing"):
                break
        except Exception as e:  # printer busy
            print("status poll:", e)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "preview")
