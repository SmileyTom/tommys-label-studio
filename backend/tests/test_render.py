import hashlib

import pytest
from PIL import Image

from app.printer import protocol as p
from app.render import engine
from app.render.model import LabelDocument
from app.templates_seed import TEMPLATES


def doc(**kw):
    base = {"tape": "12", "elements": [
        {"type": "text", "id": "t", "text": "Hallo {{name}}", "x": 2, "y": 1, "w": 30, "h": 10, "size_pt": 12}]}
    base.update(kw)
    return LabelDocument.model_validate(base)


def digest(img: Image.Image) -> str:
    return hashlib.sha256(img.tobytes()).hexdigest()


def test_render_is_deterministic():
    a = engine.render(doc(), {"name": "Welt"})
    b = engine.render(doc(), {"name": "Welt"})
    assert digest(a.bitmap) == digest(b.bitmap)
    assert a.bitmap.mode == "1"


@pytest.mark.parametrize("key", ["3.5", "6", "9", "12", "18", "24", "36"])
def test_bitmap_height_matches_print_area(key):
    d = doc(tape=key, elements=[{"type": "rect", "id": "r", "x": 2, "y": 0, "w": 10, "h": 40, "fill": True}])
    r = engine.render(d)
    assert r.bitmap.height == p.TAPES[key].print_dots
    # rasterises without dots outside the printable area
    lines = p.bitmap_to_raster_lines(r.bitmap, r.tape)
    p.validate_page(lines, r.tape, False)


def test_auto_length_and_manual_length():
    r = engine.render(doc())
    assert r.total_length_mm == pytest.approx(32 + 2, abs=0.01)
    assert r.bitmap.width == p.mm_to_dots(34) - 2 * p.mm_to_dots(2)
    r2 = engine.render(doc(length_mm=50))
    assert r2.total_length_mm == 50


def test_high_res_doubles_raster_lines():
    a = engine.render(doc())
    b = engine.render(doc(high_res=True))
    assert b.bitmap.width == 2 * a.bitmap.width


def test_placeholders():
    d = doc()
    assert engine.placeholders_in(d) == ["name"]
    r = engine.render(d)
    assert any("name" in w for w in r.warnings)
    with pytest.raises(engine.RenderError):
        engine.render(d, strict=True)
    engine.render(d, {"name": "x"}, strict=True)
    d2 = doc(variables={"name": "Default"})
    engine.render(d2, strict=True)
    assert engine.substitute("{{ datum }}", engine.builtin_vars()).count(".") == 2


def test_text_changes_bitmap():
    a = engine.render(doc(), {"name": "A"})
    b = engine.render(doc(), {"name": "B"})
    assert digest(a.bitmap) != digest(b.bitmap)


def test_knockout_paper_color():
    d = doc(elements=[
        {"type": "rect", "id": "r", "x": 2, "y": 1, "w": 20, "h": 10, "fill": True},
        {"type": "rect", "id": "k", "x": 6, "y": 4, "w": 5, "h": 4, "fill": True, "color": "paper"}])
    bm = engine.render(d).bitmap
    cx = p.mm_to_dots(8.5 - 2)          # inside knock-out (x relative to print start)
    cy = p.mm_to_dots(6) - p.TAPES["12"].offset_dots
    assert bm.getpixel((cx, cy)) == 255             # white = no dot
    assert bm.getpixel((p.mm_to_dots(3 - 2), cy)) == 0


def test_qr_modules_are_whole_dots():
    d = doc(elements=[{"type": "qr", "id": "q", "data": "https://example.com", "x": 3, "y": 1, "w": 9, "h": 9}])
    bm = engine.render(d).bitmap
    box = Image.eval(bm.convert("L"), lambda v: 255 - v).getbbox()
    w = box[2] - box[0]
    assert w % 25 == 0  # 25×25 modules, integer dots per module


def test_barcode_validation():
    bad = doc(elements=[{"type": "barcode", "id": "b", "data": "12AB", "symbology": "ean13",
                         "x": 3, "y": 1, "w": 30, "h": 10}])
    with pytest.raises(engine.RenderError) as e:
        engine.render(bad)
    assert e.value.element_id == "b"
    ok = doc(elements=[{"type": "barcode", "id": "b", "data": "400638133393", "symbology": "ean13",
                        "x": 3, "y": 1, "w": 30, "h": 10}])
    engine.render(ok)


def test_too_small_barcode_is_reported():
    d = doc(elements=[{"type": "barcode", "id": "b", "data": "A" * 40, "x": 3, "y": 1, "w": 5, "h": 10}])
    with pytest.raises(engine.RenderError):
        engine.render(d)


def test_warning_for_content_in_margin_and_edges():
    d = doc(elements=[{"type": "rect", "id": "r", "x": 0, "y": 0, "w": 10, "h": 12, "fill": True}])
    w = " ".join(engine.render(d).warnings)
    assert "Vorschubrand" in w and "Randbereich" in w


def test_unknown_font_and_icon():
    with pytest.raises(Exception):
        engine.render(doc(elements=[{"type": "text", "id": "t", "text": "x", "font": "Comic", "w": 5, "h": 5}]))
    with pytest.raises(engine.RenderError):
        engine.render(doc(elements=[{"type": "icon", "id": "i", "icon": "nope_nope", "w": 5, "h": 5}]))


def test_preview_uses_print_bitmap():
    r = engine.render(doc(), {"name": "x"})
    img = engine.preview_image(r, "#ff0000", "#0000ff", scale=1)
    assert img.size == (p.mm_to_dots(r.total_length_mm), r.tape.width_dots)
    colors = {c for _, c in img.getcolors(10_000)}
    assert colors == {(255, 0, 0), (0, 0, 255)}


@pytest.mark.parametrize("tpl", TEMPLATES, ids=lambda t: t["id"])
def test_all_builtin_templates_render_and_rasterise(tpl):
    d = LabelDocument.model_validate(tpl["document"])
    r = engine.render(d, strict=True)
    assert not any("Randbereich" in w or "Vorschubrand" in w for w in r.warnings), r.warnings
    p.build_job([p.bitmap_to_raster_lines(r.bitmap, r.tape)], r.tape, p.JobOptions(margin_dots=r.margin_dots))
