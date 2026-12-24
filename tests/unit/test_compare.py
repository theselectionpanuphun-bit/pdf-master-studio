"""Comparing two documents: every change is found at the right place, and nothing else."""
import random
import time

import pymupdf
import pytest

from ocr_engine.recognition import recognize
from pdf_core.compare import compare, matches
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from pdf_core.text import native_spans, search
from tests.fixtures.make import LINES, scan_doc, text_doc


def edited(**swap):
    return text_doc([swap.get(str(i), l) if swap.get(str(i), l) is not None else "" for i, l in enumerate(LINES)] and
                    [x for i, l in enumerate(LINES) if (x := swap.get(f"l{i}", l)) is not None], repeat=1)


def brief(r): return [(d["kind"], d["a"]["text"], d["b"]["text"]) for d in r["differences"]]


def over(doc, rect, text, upright=0):
    """The marked box lies on the word itself."""
    p = doc[rect["page"] - 1]; hit = next(h for h in search(doc, text) if h["page"] == rect["page"]); a, b = pymupdf.Rect(rect["bbox"]), pymupdf.Rect(hit["bbox"])
    if upright: return abs(a.y0 - b.y0) < 3 and abs(a.y1 - b.y1) < 3 and abs(a & b) > .8 * abs(a) and a in p.rect
    return abs(a.x0 - b.x0) < 3 and abs(a.x1 - b.x1) < 3 and abs(a & b) > .8 * abs(a) and a in p.rect


def test_same_document_has_no_differences():
    r = compare(text_doc(), text_doc()); assert r["total"] == 0 and r["same"] == 100 and r["words"][0] == r["words"][1] > 50


def test_changed_number_word_and_line():
    a, b = edited(), edited(l3=LINES[3].replace("125,000", "152,000"), l1=LINES[1].replace("มอบหมาย", "อนุญาต"), l4=None)
    r = compare(a, b); got = brief(r); print(got)
    assert ("changed", "125,000", "152,000") in got and ("changed", "ได้รับมอบหมาย", "ได้รับอนุญาต") in got and ("deleted", LINES[4], "") in got and len(got) == 3
    d = next(x for x in r["differences"] if x["a"]["text"] == "125,000"); assert over(a, d["a"]["rects"][0], "125,000") and over(b, d["b"]["rects"][0], "152,000")
    back = brief(compare(b, a)); assert ("added", "", LINES[4]) in back and len(back) == 3


def test_edit_made_in_this_program():
    a = text_doc(repeat=1); b = pymupdf.open("pdf", a.tobytes()); s = next(s for s in native_spans(b[0]) if "Purchase" in s.text)
    run(b, "edit_text", {"page": 1, "edits": {s.id: s.text.replace("0158", "0999")}}, Context())
    assert brief(compare(a, pymupdf.open("pdf", b.tobytes()))) == [("changed", "2024-0158", "2024-0999")]


@pytest.mark.parametrize("rot", [90, 180, 270])
def test_rotated_page_marks_right_place(rot):
    a, b = edited(), edited(l2=LINES[2].replace("March", "April"))
    plain = compare(a, b)["words"]; b[0].set_rotation(rot); assert brief(compare(a, b)) == [("changed", "March", "April")]  # one of them turned
    a[0].set_rotation(rot); r = compare(a, b); assert brief(r) == [("changed", "March", "April")] and r["words"] == plain and over(b, r["differences"][0]["b"]["rects"][0], "April", rot % 180)


def test_reflow_is_not_a_difference():
    words = "The quick brown fox jumps over the lazy dog while seven grey geese fly south for winter every single year without fail".split()
    def flow(n):
        d = pymupdf.open(); p = d.new_page()
        for i in range(0, len(words), n): p.insert_text((50, 80 + 16 * (i // n)), " ".join(words[i:i + n]))
        return pymupdf.open("pdf", d.tobytes())
    assert compare(flow(5), flow(7))["total"] == 0


def test_case_option():
    a, b = edited(), edited(l4=LINES[4].upper()); assert compare(a, b)["total"] >= 1 and compare(a, b, ignore_case=True)["total"] == 0


def test_two_columns():
    def doc(first):
        d = pymupdf.open(); p = d.new_page()
        for i in range(12): p.insert_text((50, 100 + 15 * i), first if i == 3 else f"left column line number {i} text", fontsize=10); p.insert_text((320, 100 + 15 * i), f"right column line number {i} text", fontsize=10)
        p.insert_text((50, 60), "A headline that runs over the whole width of the page above both columns", fontsize=14)
        return pymupdf.open("pdf", d.tobytes())
    assert brief(compare(doc("left column line number 3 text"), doc("left column line number 3 word"))) == [("changed", "text", "word")]


def test_scan_against_original_needs_ocr():
    a = text_doc(repeat=1); s = scan_doc(page_array(a[0], 200)[:, :, ::-1], 200); r = compare(a, s); assert r["unread"] == {"a": [], "b": [1]} and r["counts"]["deleted"] == 1
    o = recognize(page_array(s[0], 300, gray=True), 300); r = compare(a, s, None, lambda n: o); print(brief(r)); assert r["unread"]["b"] == [] and r["same"] > 95 and r["total"] <= 2


def test_stamped_scan_is_reported():
    s = scan_doc(page_array(text_doc()[0], 100)[:, :, ::-1], 100); s[0].insert_text((50, 30), "Page 1"); s = pymupdf.open("pdf", s.tobytes()); assert compare(s, s)["unread"]["a"] == [1]


def test_form_values():
    from tests.unit.test_forms import form
    a, b = form(), form()
    for d, v in ((a, "สมชาย"), (b, "สมหญิง")): run(d, "fill_form", {"values": {"name": v}}, Context())
    assert brief(compare(pymupdf.open("pdf", a.tobytes()), pymupdf.open("pdf", b.tobytes()))) == [("changed", "ชาย", "หญิง")]
    a, b = form(), form(); run(b, "fill_form", {"values": {"agree": True}}, Context()); assert compare(pymupdf.open("pdf", a.tobytes()), pymupdf.open("pdf", b.tobytes()))["counts"] == {"changed": 0, "added": 1, "deleted": 0}


def test_dotted_lines_are_equal():
    def doc(n, t="Name"): d = pymupdf.open(); p = d.new_page(); p.insert_text((50, 80), t + " " + "." * n); p.insert_text((50, 110), "Date " + "_" * n); return pymupdf.open("pdf", d.tobytes())
    assert compare(doc(30), doc(44))["total"] == 0 and brief(compare(doc(30), doc(44, "Nome"))) == [("changed", "Name", "Nome")]


def test_empty_documents():
    d = pymupdf.open(); d.new_page(); r = compare(d, d); assert r["total"] == 0 and r["words"] == [0, 0]; r = compare(d, text_doc()); assert r["counts"]["added"] == 1


def test_matching_is_right_on_random_texts():
    rnd = random.Random(5)
    for size, vocab in ((30, 5), (400, 20), (3000, 400), (3000, 3)):
        a = [str(rnd.randrange(vocab)) for _ in range(size)]; b = list(a)
        for _ in range(size // 20): b[rnd.randrange(len(b))] = "x"; del b[rnd.randrange(len(b))]; b.insert(rnd.randrange(len(b)), "y")
        pa = pb = same = 0
        for i, j, k in matches(a, b): assert i >= pa and j >= pb and a[i:i + k] == b[j:j + k]; pa, pb, same = i + k, j + k, same + k
        assert same > .7 * size


def test_long_text_is_fast():
    rnd = random.Random(1); a = [f"w{int(rnd.paretovariate(.6)) % 5000}" for _ in range(120_000)]; b = list(a)
    for _ in range(300): b[rnd.randrange(len(b))] = "new"
    t = time.perf_counter(); m = matches(a, b); assert time.perf_counter() - t < 8 and len(b) - sum(k for *_, k in m) <= 300 + 5
