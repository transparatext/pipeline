"""The Internet Archive items route (resolver.ia_items): page splitting, language, notices, the rows and cache it
writes — what must not fail silently when the laptop runs it on ≈ 1,900 books."""
import gzip
import json

import pytest

from resolver import ia_items as I


def test_ident_and_language():
    assert I.ia_ident("https://archive.org/details/bub_gb_iuE5AAAAcAAJ") == "bub_gb_iuE5AAAAcAAJ"
    assert I.ia_ident("https://www.digitale-sammlungen.de/view/bsb10264548") is None
    assert I.german_ok([]) and I.german_ok(["ger"]) and I.german_ok(["eng", "ger"]) and I.german_ok(["German"])
    assert not I.german_ok(["eng"]) and not I.german_ok(["fre"])


def test_text_choice_prefers_page_indexed_text():
    f = {"x_hocr_searchtext.txt.gz", "x_hocr_pageindex.json.gz", "x_djvu.txt", "x_djvu.xml"}
    assert I.text_choice(f, "x") == "searchtext"
    assert I.text_choice({"x_djvu.txt", "x_djvu.xml"}, "x") == "djvu_txt"     # the small file first
    assert I.text_choice({"x_djvu.xml"}, "x") == "djvu_xml"
    assert I.text_choice({"x.pdf"}, "x") is None
    # an item whose files carry another stem than its id (PhadrusDesFreigelassenen… → Phadrus_des_…, 2026-12-11)
    files = {"Phadrus_des_Freigelassenen_djvu.txt"}
    assert I.file_name(files, "PhadrusDesFreigelassenen", "djvu_txt") == ["Phadrus_des_Freigelassenen_djvu.txt"]


def test_djvu_xml_one_text_per_leaf():
    xml = ('<DjVuXML><BODY><OBJECT data="a.djvu"><HIDDENTEXT><LINE><WORD coords="1">Vorrede</WORD></LINE>'
           '<LINE><WORD>des</WORD> <WORD>&#220;bersetzers.</WORD></LINE></HIDDENTEXT></OBJECT>'
           '<OBJECT data="b.djvu"></OBJECT><OBJECT data="c.djvu"><LINE><WORD>Erstes</WORD></LINE></OBJECT>'
           '</BODY></DjVuXML>')
    assert I.djvu_xml_pages(xml) == ["Vorrede\ndes Übersetzers.", "", "Erstes"]


def test_djvu_txt_split_only_with_page_breaks():
    assert I.djvu_txt_pages("a\x0cb\x0cc", 3) == ["a", "b", "c"]
    assert I.djvu_txt_pages("a\x0cb\x0cc", 10) is None        # far from the leaf count: not page breaks
    assert I.djvu_txt_pages("no breaks at all", 5) is None


def test_google_notice_and_window():
    assert I.is_notice("This is a digital copy of a book that was preserved for generations on library shelves")
    assert I.is_notice("Über dieses Buch\nDies ist ein digitales Exemplar eines Buches, das seit Generationen")
    assert not I.is_notice("Vorrede des Uebersetzers. Der geneigte Leser")
    w = I.window(100)
    assert w[:3] == [0, 1, 2] and 39 in w and 40 not in w and 89 not in w and 90 in w and w[-1] == 99
    assert I.window(12) == list(range(12))


@pytest.fixture
def ia_book(tmp_path, monkeypatch):
    """A fake IA item with page-indexed text: leaf 0 Google's notice, leaf 1 title, leaf 2 a preface."""
    monkeypatch.setattr(I, "IA_CACHE", tmp_path / "ia")
    monkeypatch.setattr(I, "OCR_CACHE", tmp_path / "ocr")
    leaves = ["This is a digital copy of a book that was preserved for generations",
              "Geschichte der Kunst\nLeipzig 1840",
              "Vorrede des Uebersetzers.\nDer Leser findet hier",
              ""]
    text, index, pos = "", [], 0
    for t in leaves:
        index.append([pos, pos + len(t), 0, 0])
        text += t
        pos += len(t)
    ident = "fakebook00goog"
    files = {f"{ident}_hocr_searchtext.txt.gz": gzip.compress(text.encode()),
             f"{ident}_hocr_pageindex.json.gz": gzip.compress(json.dumps(index).encode())}
    meta = {"metadata": {"title": "Geschichte der Kunst", "language": "ger", "imagecount": "4"},
            "files": [{"name": n} for n in files]}
    monkeypatch.setattr(I.net, "get_text", lambda url, cache=None, **kw: json.dumps(meta))
    monkeypatch.setattr(I, "fetch_file", lambda i, n: files.get(n))
    return ident, meta, tmp_path


def test_book_row_writes_pages_and_cache(ia_book):
    ident, _, tmp = ia_book
    row, rows = I.book_row({"record_id": "mk:1840_Oster:1#1", "url": f"https://archive.org/details/{ident}"})
    assert row["status"] == "ok" and row["text_source"] == "searchtext" and row["n_pages"] == 4
    assert row["n_notice"] == 1                                  # Google's notice blanked
    assert [r["page"] for r in rows] == [0, 1, 2, 3]
    pre = rows[2]
    assert "vorrede" in pre["kw_head"] and pre["ocr"] == "ia" and pre["n_words"] == 7
    assert rows[0]["n_words"] == 0 and rows[0]["ocr"] == ""
    d = tmp / "ocr" / I.ocr_key(row["manifest"])
    assert (d / "0002.txt").read_text(encoding="utf-8").startswith("Vorrede")
    assert (d / "0000.head.txt").exists() and (d / "0003.head.txt").exists()   # empty leaves: read, nothing to OCR
    assert not (d / "0002.head.txt").exists()


def test_book_row_refuses_other_languages_and_dark_items(ia_book, monkeypatch):
    ident, meta, _ = ia_book
    rec = {"record_id": "mk:x", "url": f"https://archive.org/details/{ident}"}
    meta["metadata"]["language"] = "eng"
    assert I.book_row(rec)[0]["status"] == "not_german"
    meta["metadata"]["language"] = "ger"
    meta["is_dark"] = True
    assert I.book_row(rec)[0]["status"] == "restricted"


def test_set_texts_and_funnel_read_ia_items():
    from pipeline import tp_texts
    assert ("mk_ia_items_detect", "mk_ia_items_pages", "mk_ia_items_books") in tp_texts.SOURCES["mk"]
    assert tp_texts.Copy("https://archive.org/details/fakebook00goog")._fetch(5) is None   # never IIIF + Tesseract


def test_generic_manifest_rules_for_libraries_without_their_own():
    """resolver.survey.generic_manifest (2026-12-11): Goobi viewer, Visual Library, a manifest linked on the page."""
    from resolver.survey import generic_manifest
    never = lambda: (_ for _ in ()).throw(AssertionError("no page request needed"))
    assert generic_manifest("https://haab-digital.klassik-stiftung.de/viewer/image/3595442970/2/", never) == \
        "https://haab-digital.klassik-stiftung.de/viewer/api/v1/records/3595442970/manifest/"
    assert generic_manifest("https://schriftgut.sh/viewer/image/PPN123456789/1/", never) == \
        "https://schriftgut.sh/viewer/api/v1/records/PPN123456789/manifest/"
    assert generic_manifest("https://digital.ulb.hhu.de/content/titleinfo/514147", never) == \
        "https://digital.ulb.hhu.de/i3f/v20/514147/manifest"
    assert generic_manifest("https://digital.wlb-stuttgart.de/sammlungen/content/titleinfo/88", never) == \
        "https://digital.wlb-stuttgart.de/i3f/v20/88/manifest"  # at the host root, as e-rara
    page = '<a href="https://example.org/iiif/presentation/abc/manifest.json">IIIF</a>'
    assert generic_manifest("https://example.org/purl/abc", lambda: page) == \
        "https://example.org/iiif/presentation/abc/manifest.json"
    assert generic_manifest("https://digital.ulb.hhu.de/urn/urn:nbn:de:hbz:061:1-514147",
                            lambda: '<img src="/i3f/v20/514147/full/!200,200/0/default.jpg">') == \
        "https://digital.ulb.hhu.de/i3f/v20/514147/manifest"
    assert generic_manifest("https://example.org/book/1", lambda: "<html>no manifest</html>") is None


def test_plain_text_without_page_breaks_falls_back_to_the_word_file(tmp_path, monkeypatch):
    monkeypatch.setattr(I, "IA_CACHE", tmp_path / "ia")
    monkeypatch.setattr(I, "OCR_CACHE", tmp_path / "ocr")
    ident = "oldbook"
    files = {f"{ident}_djvu.txt": b"Vorrede ohne Seitenwechsel",
             f"{ident}_djvu.xml": b"<OBJECT><LINE><WORD>Titel</WORD></LINE></OBJECT><OBJECT><LINE><WORD>Vorrede</WORD>"
                                  b"</LINE></OBJECT>"}
    meta = {"metadata": {"language": "German", "imagecount": "2"}, "files": [{"name": n} for n in files]}
    monkeypatch.setattr(I.net, "get_text", lambda url, cache=None, **kw: json.dumps(meta))
    monkeypatch.setattr(I, "fetch_file", lambda i, n: files.get(n))
    row, rows = I.book_row({"record_id": "mk:y", "url": f"https://archive.org/details/{ident}"})
    assert row["status"] == "ok" and row["text_source"] == "djvu_xml" and "vorrede" in rows[1]["kw_head"]
    del files[f"{ident}_djvu.xml"]
    meta["files"] = [{"name": n} for n in files]
    assert I.book_row({"record_id": "mk:y", "url": f"https://archive.org/details/{ident}"})[0]["status"] == \
        "no_page_breaks"


def test_ia_downloads_are_kept_gzipped_and_read_from_the_cache(tmp_path, monkeypatch):
    """D75 (2026-12-14): the IA's text files are kept (gzipped); 2026-12-11 to D75 they were read in memory only."""
    monkeypatch.setattr(I, "IA_CACHE", tmp_path / "ia")
    calls = []

    class R:
        content = b"text"
    monkeypatch.setattr(I.net, "fetch", lambda url, timeout=60: calls.append(url) or R())
    assert I.fetch_file("x", "x_djvu.xml") == b"text"
    assert (tmp_path / "ia" / "x" / "x_djvu.xml.gz").exists()
    assert I.fetch_file("x", "x_djvu.xml") == b"text" and len(calls) == 1       # the second read is the cache's
    old = tmp_path / "ia" / "y" / "y_djvu.xml"
    old.write_bytes(b"old") if old.parent.mkdir(parents=True) is None else None
    assert I.fetch_file("y", "y_djvu.xml") == b"old" and old.exists()           # an earlier run's file: read, kept
