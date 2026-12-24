import pymupdf
import pytest

from pdf_core.objects import list_objects
from pdf_core.operations import Context, run
from pdf_core.text import search
from shared.exceptions import OperationError


def mk(n=5, text="Page"):
    d = pymupdf.open()
    for i in range(n):
        d.new_page().insert_text((72, 100), f"{text}{i + 1}", fontsize=14)
    return pymupdf.open("pdf", d.tobytes())


def ap(d, op, **p):
    c = Context(title="T"); run(d, op, p, c)
    return pymupdf.open("pdf", d.tobytes(garbage=3)), c


def order(d):
    return [p.get_text().split()[0] if p.get_text().split() else "-" for p in d]


def test_page_management():
    assert order(ap(mk(), "move_pages", pages=[4, 5], before=2)[0]) == ["Page1", "Page4", "Page5", "Page2", "Page3"]
    assert order(ap(mk(), "move_pages", pages=[1], before=6)[0])[-1] == "Page1"
    assert order(ap(mk(), "delete_pages", pages=[1, 3])[0]) == ["Page2", "Page4", "Page5"]
    assert order(ap(mk(3), "duplicate_pages", pages=[1, 3])[0]) == ["Page1", "Page1", "Page2", "Page3", "Page3"]
    assert order(ap(mk(), "extract_pages", pages=[2, 4])[0]) == ["Page2", "Page4"]
    assert order(ap(mk(2), "insert_blank", before=2, count=2, size="A3")[0]) == ["Page1", "-", "-", "Page2"]
    assert ap(mk(1), "rotate_pages", angle=90)[0][0].rotation == 90
    with pytest.raises(OperationError):
        ap(mk(2), "delete_pages")
    with pytest.raises(OperationError):
        ap(mk(2), "delete_pages", pages=[9])


def test_merge_and_replace(tmp_path):
    f = tmp_path / "b.pdf"; mk(3, "Other").save(f)
    c = Context(load_asset=lambda _: str(f)); d = mk(2)
    run(d, "insert_document", {"asset_id": "x", "before": 2}, c)
    assert order(d) == ["Page1", "Other1", "Other2", "Other3", "Page2"]
    run(d, "replace_page", {"asset_id": "x", "page": 1, "source_page": 3}, c)
    assert order(d)[0] == "Other3"


@pytest.mark.parametrize("rot", [0, 90])
def test_resize_keeps_objects_aligned(rot):
    d = mk(1); d[0].set_rotation(rot)
    d, _ = ap(d, "add_text", page=1, text="OBJ", box={"x": 100, "y": 100, "w": 80, "h": 25}, style={"family": "Sarabun"})
    a = search(d, "OBJ")[0]["bbox"]; w0 = d[0].rect.width
    d, _ = ap(d, "resize_pages", size="A3", orientation="landscape" if rot else "portrait")
    b = search(d, "OBJ")[0]["bbox"]; k = d[0].rect.width / w0
    assert k == pytest.approx(1.414, abs=0.01)
    assert b[0] == pytest.approx(a[0] * k, abs=2) and list_objects(d[0])[0]["style"]["size"] == pytest.approx(16 * k, rel=.01)


@pytest.mark.parametrize("rot", [0, 90, 270])
def test_crop_box_vs_permanent(rot):
    d = pymupdf.open(); p = d.new_page()
    p.insert_text((72, 60), "SECRET", fontsize=14); p.insert_text((200, 400), "KEEP", fontsize=14); p.set_rotation(rot)
    d = pymupdf.open("pdf", d.tobytes())
    s = pymupdf.Rect(search(d, "SECRET")[0]["bbox"]); r = d[0].rect
    m = dict(zip(("left", "top", "right", "bottom"), (s.x0, s.y0, r.width - s.x1, r.height - s.y1)))
    side = min(m, key=m.get); mm = {side: {"left": s.x1, "top": s.y1, "right": r.width - s.x0, "bottom": r.height - s.y0}[side] + 5}
    box, _ = ap(pymupdf.open("pdf", d.tobytes()), "crop", **mm)
    assert b"SECRET" not in box[0].get_text().encode()
    assert "SECRET" in ap(box, "reset_crop")[0][0].get_text()
    hard, _ = ap(d, "crop", permanent=True, **mm)
    assert "KEEP" in hard[0].get_text() and "SECRET" not in ap(hard, "reset_crop")[0][0].get_text()


def test_fine_rotation_is_lossless_and_accurate():
    d = mk(1); d, _ = ap(d, "rotate_fine", angle=3.7)
    import math
    l = d[0].get_text("dict")["blocks"][0]["lines"][0]["dir"]
    assert math.degrees(math.atan2(l[1], l[0])) == pytest.approx(3.7, abs=0.02)


def test_numbers_header_watermark_replace_and_remove():
    d, _ = ap(mk(3), "page_numbers", format="หน้า {n} / {total}", position="bottom-right")
    d, _ = ap(d, "page_numbers", format="หน้า {n} / {total}", start=5)
    assert len(search(d, "หน้า 6 / 7")) == 1 and all(len(list_objects(p)) == 1 for p in d)
    d, _ = ap(d, "header_footer", header_left="{title}", footer_right="{date_th}")
    d, _ = ap(d, "watermark", text="ร่าง")
    assert len(list_objects(d[0])) == 4
    d, _ = ap(d, "remove_group", group="watermark")
    assert len(list_objects(d[0])) == 3


def test_paste_reorder_delete():
    d, c = ap(mk(2), "add_text", page=1, text="A", box={"x": 10, "y": 10, "w": 50, "h": 20}); a = c.result["object_id"]
    d, c = ap(d, "paste_object", page=1, id=a, to_page=1); b = c.result["object_id"]
    d, _ = ap(d, "reorder_object", page=1, id=b, to="back"); assert [o["id"] for o in list_objects(d[0])] == [b, a]
    d, _ = ap(d, "delete_object", page=1, id=a); assert len(list_objects(d[0])) == 1


def test_bad_params():
    for op, p in [("nope", {}), ("rotate_fine", {"angle": 400}), ("add_text", {"page": 1})]:
        with pytest.raises(OperationError):
            run(mk(1), op, p, Context())
