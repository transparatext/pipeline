"""D71: line positions for every set page: IA hOCR by byte range, djvu.xml boxes, the match check, the routes."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from pipeline import line_positions as lp
from pipeline import ocr_lines
from resolver import ia_items, ia_text

DJVU = """<DjVuXML><BODY>
<OBJECT data="file://x/a.djvu" height="3000" type="image/x.djvu" width="2000">
<HIDDENTEXT><PAGECOLUMN><REGION><PARAGRAPH>
<LINE><WORD coords="100,200,300,150">Vorrede</WORD> <WORD coords="320,205,500,148">des</WORD></LINE>
<LINE><WORD coords="100,300,400,250">Ueber&amp;ſetzers.</WORD></LINE>
</PARAGRAPH></REGION></PAGECOLUMN></HIDDENTEXT></OBJECT>
<OBJECT data="file://x/b.djvu" height="3000" type="image/x.djvu" width="2000"><HIDDENTEXT></HIDDENTEXT></OBJECT>
</BODY></DjVuXML>"""

PAGE = ("<div class='ocr_page' id='page_000002' title='image \"x.jp2\"; bbox 0 0 2400 3600; ppageno 1'>"
        "<span class='ocr_line' title='bbox 100 150 500 205'><span class='ocrx_word' title='bbox 100 150 300 200'>"
        "Vorrede</span> <span class='ocrx_word' title='bbox 320 148 500 205'>des</span></span>"
        "<span class='ocr_line' title='bbox 100 250 400 300'><span class='ocrx_word' title='bbox 100 250 400 300'>"
        "Uebersetzers.</span></span></div>")


def test_djvu_boxes_and_texts_as_the_page_text():
    pages = ocr_lines.djvu_pages(DJVU)
    assert len(pages) == 2 and pages[1] is None
    p = pages[0]
    assert (p["src"], p["w"], p["h"]) == ("djvu", 2000, 3000)
    assert p["lines"][0] == [100, 148, 400, 57, "Vorrede des"]          # union of the words; top < bottom
    texts = ia_items.djvu_xml_pages(DJVU)
    assert [ln[4] for ln in p["lines"]] == texts[0].split("\n")


def test_match_ignores_line_breaks_and_punctuation():
    p = {"lines": [[0, 0, 1, 1, "Vorrede des"], [0, 0, 1, 1, "Ueberſetzers."]]}
    assert ocr_lines.match("Vorrede des Ueberſetzers", p) == 1.0
    assert ocr_lines.match("Vorrede\ndes Uebersetzers", p) == 1.0
    assert ocr_lines.match("Erstes Capitel. Von den Pflanzen", p) < 0.3
    assert ocr_lines.match("", p) == 0.0 and ocr_lines.match("x", None) == 0.0


def test_keep_thresholds():
    assert lp.keep("ia_item", 0.9) and not lp.keep("ia_item", 0.89)
    assert lp.keep("tesseract", 0.8) and not lp.keep("tesseract", 0.79)


def test_set_pages():
    s = {"title_page": {"page": 0}, "blocks": [{"pages": [{"page": 3}, {"page": 4}]}, {"pages": [{"page": 4}]}]}
    assert lp.set_pages(s) == [0, 3, 4]
    assert lp.set_pages({"title_page": {"page": None}, "blocks": []}) == []


def test_route(tmp_path):
    (tmp_path / "0001.ia").write_text("", encoding="utf-8")
    (tmp_path / "0002.head.txt").write_text("", encoding="utf-8")
    mdz = "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10292792/manifest"
    assert lp.route("https://archive.org/details/abc", tmp_path, 0) == "ia_item"
    assert lp.route(mdz, tmp_path, 1) == "ia_mirror"
    assert lp.route(mdz, tmp_path, 2) == "tesseract"
    assert lp.route(mdz, tmp_path, 3) == "mdz"
    assert lp.route("https://iiif.slub-dresden.de/x/manifest.json", tmp_path, 2) == "tesseract"
    assert lp.route("https://iiif.slub-dresden.de/x/manifest.json", tmp_path, 3) == "library"


def _fake_fetch(whole: bytes, honour_range: bool, seen: list):
    def fetch(url, **kw):
        seen.append((url, kw.get("headers")))
        if honour_range:
            a, b = (int(x) for x in kw["headers"]["Range"].split("=")[1].split("-"))
            return SimpleNamespace(status_code=206, content=whole[a:b + 1])
        return SimpleNamespace(status_code=200, content=whole)
    return fetch


def test_leaf_lines_by_byte_range(monkeypatch):
    before = "<html><body><div class='ocr_page' id='page_000001' title='bbox 0 0 10 10'></div>".encode()
    whole = before + PAGE.encode() + b"</body></html>"
    index = [[0, 10, 0, len(before)], [10, 30, len(before), len(before) + len(PAGE.encode())]]
    for honour in (True, False):                    # a server that ignores the range sends the file: cut it
        seen: list = []
        monkeypatch.setattr(ia_text.net, "fetch", _fake_fetch(whole, honour, seen))
        p = ia_text.leaf_lines("12345678bsb", 1, index)
        assert seen[0][0].endswith("/12345678bsb/12345678bsb_hocr.html")
        assert seen[0][1]["Range"] == f"bytes={len(before)}-{len(before) + len(PAGE.encode()) - 1}"
        assert (p["from"], p["w"], p["h"]) == ("ia", 2400, 3600)
        assert [ln[4] for ln in p["lines"]] == ["Vorrede des", "Uebersetzers."]
    assert ia_text.leaf_hocr("x", 5, index) is None


def test_do_book_keeps_only_matching_positions(tmp_path, monkeypatch):
    man = "https://archive.org/details/abc"
    monkeypatch.setattr(lp, "CACHE_OCR", tmp_path)
    d = tmp_path / lp.ocr_key(man)
    d.mkdir()
    (d / "0000.txt").write_text("Vorrede des Uebersetzers", encoding="utf-8")
    (d / "0001.txt").write_text("Ganz etwas anderes steht hier auf der Seite", encoding="utf-8")
    (d / "0002.txt").write_text("", encoding="utf-8")
    good = {"v": 1, "src": "hocr", "unit": "pixel", "w": 10, "h": 10,
            "lines": [[0, 0, 5, 1, "Vorrede des"], [0, 2, 5, 1, "Uebersetzers."]]}
    monkeypatch.setattr(lp.Book, "fetch", lambda self, rt, page: (rt, good))
    rows = lp.do_book(man, [(0, "mk", "r"), (1, "mk", "r"), (2, "mk", "r"), (3, "mk", "r")], {"ia_item"})
    st = {r["page"]: r["status"] for r in rows}
    assert st == {0: "saved", 1: "mismatch", 2: "empty", 3: "no_text"}
    saved = json.loads((d / "0000.lines.json").read_text(encoding="utf-8"))
    assert saved["match"] == 1.0 and not (d / "0001.lines.json").exists()
    assert lp.do_book(man, [(0, "mk", "r")], {"ia_item"}) == []          # has positions: skipped
    assert lp.do_book(man, [(1, "mk", "r")], {"tesseract"}) == []        # route not asked for: no row


def test_ia_items_write_cache_saves_djvu_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(ia_items, "OCR_CACHE", tmp_path)
    man = "https://archive.org/details/abc"
    pages = ia_items.djvu_xml_pages(DJVU)
    ia_items.write_cache(man, pages, ocr_lines.djvu_pages(DJVU))
    d = tmp_path / ia_items.ocr_key(man)
    assert json.loads((d / "0000.lines.json").read_text(encoding="utf-8"))["from"] == "ia"
    assert not (d / "0001.lines.json").exists() and (d / "0001.head.txt").exists()


MDZ = "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10292792/manifest"


def test_no_text_is_not_final():
    """A page without cached text is looked at again next run (a dropped drive marked 19,477 so, 2026-12-21)."""
    assert "no_text" not in lp.FINAL and {"saved", "mismatch", "no_source"} <= lp.FINAL


def test_do_book_stops_when_the_cache_is_gone(tmp_path, monkeypatch):
    gone = tmp_path / "drive" / "ocr"                      # never made: the drive is not mounted
    monkeypatch.setattr(lp, "CACHE_OCR", gone)
    with pytest.raises(lp.CacheGone):                     # stops the run; records no no_text, fetches nothing
        lp.do_book(MDZ, [(3, "vd18", "r")], {"mdz"})


def test_do_book_no_text_while_the_cache_is_there(tmp_path, monkeypatch):
    monkeypatch.setattr(lp, "CACHE_OCR", tmp_path)
    (tmp_path / lp.ocr_key(MDZ)).mkdir()
    rows = lp.do_book(MDZ, [(3, "vd18", "r")], {"mdz"})
    assert [r["status"] for r in rows] == ["no_text"]


def test_plan_work_keeps_only_books_on_the_runs_routes(tmp_path, monkeypatch):
    """The 2026-12-21 pilot judged 67 books whose pages were all on other routes (0 rows, 'median 0.000')."""
    monkeypatch.setattr(lp, "CACHE_OCR", tmp_path)
    other = "https://iiif.slub-dresden.de/x/manifest.json"
    for m in (MDZ, other):
        (tmp_path / lp.ocr_key(m)).mkdir()
    d = tmp_path / lp.ocr_key(MDZ)
    (d / "0001.lines.json").write_text("{}", encoding="utf-8")
    (d / "0002.head.txt").write_text("", encoding="utf-8")                   # tesseract route
    (tmp_path / lp.ocr_key(other) / "0000.head.txt").write_text("", encoding="utf-8")
    items = {MDZ: [(1, "vd18", "a"), (2, "vd18", "a"), (3, "vd18", "a"), (4, "vd18", "a")],
             other: [(0, "vd18", "b")]}
    plan, work = lp.plan_work(items, {(MDZ, 4)}, {"mdz"})
    assert plan == {"have": 1, "final": 1, "tesseract": 2, "mdz": 1}
    assert work == [(MDZ, [(3, "vd18", "a")])]


def test_pilot_with_nothing_tried_says_so():
    checks = lp.pilot_checks([{"status": "no_text", "route": "mdz"}])
    assert len(checks) == 1 and not checks[0].ok and "tried" in checks[0].name


def test_set_items_stops_plainly_on_a_texts_file_being_written(tmp_path, monkeypatch):
    """tp_texts appends a gzip member while it runs; a reader then hits EOFError (2026-12-21 22:20 CET)."""
    import gzip
    monkeypatch.setattr(lp, "INTERIM", tmp_path)
    (tmp_path / "tp_texts").mkdir()
    whole = gzip.compress(b'{"record_id": "r", "manifest": "m", "blocks": []}\n')
    (tmp_path / "tp_texts" / "mk_texts.jsonl.gz").write_bytes(whole[:-6])
    with pytest.raises(SystemExit, match="tp_texts --corpus mk running"):
        lp.set_items(["mk"])
