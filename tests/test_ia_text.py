"""resolver.ia_text (D36): IA page texts, page alignment, local search, and their use in resolver.mdz_pages —
without network: a book on IA must cost no MDZ request, and its pages must land where pipeline.detect reads them."""
import json

import pandas as pd
import pytest

from resolver import ia_text, mdz_pages


def _book_pages(n: int = 60) -> list[str]:
    """MDZ pages of a synthetic book: title, a preface with running heads on pages 6-11, then chapters."""
    pages = [f"Seite {p} gewöhnlicher Text über die Sache Nummer {p} und noch mehr Worte\nzweite Zeile {p}"
             for p in range(n)]
    pages[2] = "Des Herrn Verfassers Werk\naus dem Englischen übersetzt"
    for p in range(6, 12):
        pages[p] = (f"Vorrede.\nDer Leser wird hier auf Seite {p} finden, was die Absicht des Ueberſetzers ist, "
                    f"weil die Sache {p} es verlangt und manches mehr gesagt werden muss")
    pages[12] = "Erstes Capitel.\nVon der Sache selbst, die nun beginnt und lange dauert"
    return pages


def _ia(pages: list[str], lead: int = 1) -> list[str]:
    """IA leaves: `lead` extra leaves (a colour card) before the book."""
    return ["Farbkarte"] * lead + pages


def test_split_pages_characters_and_bytes():
    pages = ["Vorrede über\nÜbersetzung\n", "Zweyte Seite\n"]
    text = "".join(pages)
    ci, c = 0, []
    for p in pages:
        c.append([ci, ci + len(p), 0, 0])
        ci += len(p)
    assert ia_text.split_pages(text, c) == (pages, "chars")
    bi, b = 0, []
    for p in pages:
        k = len(p.encode("utf-8"))
        b.append([bi, bi + k, 0, 0])
        bi += k
    assert ia_text.split_pages(text, b) == (pages, "bytes")
    assert ia_text.page_lines(pages[0]) == ["Vorrede über", "Übersetzung"]


def test_align_hits_running_heads_and_leading_leaf():
    ia = _ia(_book_pages())
    hits = [(p, "Vorrede") for p in range(6, 12)] + [(2, "überſetzt"), (12, "Capitel")]
    off, best, second, k = ia_text.align_hits(hits, ia)
    assert (off, best, k) == (1, 8, 8) and best - second >= 2


def test_align_hits_refuses_when_unclear():
    ia = _ia(_book_pages())
    assert ia_text.align_hits([(6, "Vorrede"), (7, "Vorrede")], ia)[0] is None     # too few pages
    assert ia_text.align_hits([], ia)[0] is None


def test_align_text_on_one_page_and_f_for_long_s():
    pages = _book_pages()
    ia = _ia([p.replace("ſ", "f") for p in pages], lead=2)
    mdz = pages[30] + " " + "lange Zeile mit Text " * 10
    ia[32] = ia[32] + " " + "lange Zeile mit Text " * 10
    assert ia_text.align_text(mdz, 30, ia)[0] == 2
    assert ia_text.align_text("kurz", 30, ia)[0] is None                            # too little text to tell


def test_local_extra_hits_in_mdz_page_numbers():
    ia = _ia(_book_pages())
    hits = mdz_pages.local_extra_hits("r1", ia, 1, 60)
    pages = {h["page"] for h in hits}
    assert {6, 7, 8, 9, 10, 11} <= pages                       # Ueberſetzer: translator word, in the front range
    assert all(h["query"] == "trans2" for h in hits if "berſetzers" in h["match"])
    assert all(isinstance(h["y_rel"], float) for h in hits)


def test_fetch_book_from_ia_costs_no_mdz_request(tmp_path, monkeypatch):
    monkeypatch.setattr(mdz_pages, "CACHE", tmp_path)
    monkeypatch.setattr(mdz_pages.net, "get_text", lambda *a, **k: pytest.fail("MDZ asked"))
    pages = _book_pages()
    hits = pd.DataFrame([{"record_id": "r1", "query": "head", "page": p, "label": "", "y_rel": 0.05,
                          "match": "Vorrede"} for p in range(6, 12)])
    book = {"record_id": "r1", "manifest": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10000001/"
            "manifest", "n_pages": "60"}
    info, rows, extra = mdz_pages.fetch_book(book, hits, None, {"pages": _ia(pages), "offset": 1})
    assert info["text_source"] == "ia (offset 1)" and info["n_mdz_requests"] == 0
    got = {r["page"]: r for r in rows}
    assert 6 in got and "vorrede" in got[6]["kw_head"]
    key = mdz_pages.ocr_key(book["manifest"])
    assert (tmp_path / "ocr" / key / "0006.txt").read_text(encoding="utf-8").startswith("Vorrede.")
    assert (tmp_path / "ocr" / key / "0006.ia").exists()        # marked as IA text for --check
    assert extra                                                # the extra search ran locally


def test_fetch_book_unaligned_spends_one_mdz_page(tmp_path, monkeypatch):
    monkeypatch.setattr(mdz_pages, "CACHE", tmp_path)
    pages = _book_pages()
    pages[6] = pages[6] + " " + "und so weiter im Text der Vorrede " * 8
    calls = []

    def fake(url, cache=None, **k):
        calls.append(url)
        p = int(url.rsplit("/", 1)[1]) - 1
        return ('<body><span class="ocr_line"><span class="ocrx_word">'
                + '</span> <span class="ocrx_word">'.join(pages[p].split()) + "</span></span></body>")
    monkeypatch.setattr(mdz_pages.net, "get_text", fake)
    hits = pd.DataFrame([{"record_id": "r1", "query": "head", "page": 6, "label": "", "y_rel": 0.05,
                          "match": "Vorrede"}])
    book = {"record_id": "r1", "manifest": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10000002/"
            "manifest", "n_pages": "60"}
    info, _, _ = mdz_pages.fetch_book(book, hits, None, {"pages": _ia(pages, lead=1), "offset": None})
    assert info["text_source"] == "ia (offset 1)" and info["n_mdz_requests"] == 1 and len(calls) == 1


def test_check_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(ia_text, "INTERIM", tmp_path)
    assert not ia_text.check_passed("vd18")
    (tmp_path / "vd18_ia_check.json").write_text(json.dumps({"n_pages": 500, "passed": True}), encoding="utf-8")
    assert ia_text.check_passed("vd18") and ia_text.check_passed("vd17")          # VD17 without its own check
    (tmp_path / "vd17_ia_check.json").write_text(json.dumps({"n_pages": 500, "passed": False}), encoding="utf-8")
    assert not ia_text.check_passed("vd17")
    (tmp_path / "vd17_ia_check.json").write_text(json.dumps({"n_pages": 10, "passed": False}), encoding="utf-8")
    assert ia_text.check_passed("vd17")                                            # too few pages: VD18 decides


def test_align_leaf_prior_and_looser_hit_rule():
    pages = _book_pages()
    tail = pages + ["Rückendeckel"]                       # IA's extra leaf at the end: offset 0
    assert ia_text.align([], tail, 60)[:2] == (0, "leaf+1")                       # no hits: the leaf rule
    assert ia_text.align([(6, "Vorrede"), (7, "Vorrede")], tail, 60)[:2] == (0, "leaf+1")
    assert ia_text.align([], tail, 59)[0] is None                                 # same leaf count: no rule
    lead = _ia(pages)                                     # extra leaf in front, hits clear: offset 1 by the hits
    hits = [(p, "Vorrede") for p in range(6, 12)] + [(2, "überſetzt"), (12, "Capitel")]
    assert ia_text.align(hits, lead, 60)[:2] == (1, "hits")
    # hits that favour offset 1, though not clearly: the leaf rule must not override them
    assert ia_text.align([(6, "Vorrede"), (2, "überſetzt")], lead, 60)[0] is None
    # IA's OCR misses words: 4 of 9 hit pages explained, 2 ahead of the next offset -> still clear (≥ 40%)
    noisy = list(lead)
    for p in (7, 9, 11):
        noisy[p + 1] = "unleserlich"
    h = [(p, "Vorrede") for p in range(6, 12)] + [(2, "überſetzt"), (12, "Capitel"), (40, "Vorrede")]
    off, best, _, k = ia_text.align_hits(h, noisy)
    assert off == 1 and best < 0.7 * k


def _write_ia(cache, ident, pages):
    import gzip
    d = cache / "ia" / ident
    d.mkdir(parents=True)
    text, idx, i = "", [], 0
    for p in pages:
        t = p + "\n"
        idx.append([i, i + len(t), 0, 0])
        text += t
        i += len(t)
    (d / f"{ident}_hocr_searchtext.txt.gz").write_bytes(gzip.compress(text.encode("utf-8")))
    (d / f"{ident}_hocr_pageindex.json.gz").write_bytes(gzip.compress(json.dumps(idx).encode()))


def test_realign_and_check_end_to_end(tmp_path, monkeypatch):
    interim, cache = tmp_path / "interim", tmp_path / "cache"
    (tmp_path / "reports").mkdir()
    interim.mkdir()
    for mod, name, val in [(ia_text, "INTERIM", interim), (ia_text, "CACHE", cache),
                           (ia_text, "IA_CACHE", cache / "ia"), (ia_text, "ROOT", tmp_path)]:
        monkeypatch.setattr(mod, name, val)
    monkeypatch.setattr(ia_text, "MIN_PAGES", 20)
    monkeypatch.setattr(ia_text, "MIN_ALIGN_PAGES", 5)
    def letters(k: int) -> str:                 # page-specific words: the comparison ignores digits
        return "".join("bcdghklmnr"[int(d)] for d in f"{k:03d}")

    pages = []
    for p in range(60):       # every page distinct and long enough for text alignment
        words = " ".join(f"{letters(p)}{letters(j)}" for j in range(40))
        pages.append(f"Vorrede.\n{words}" if 6 <= p < 12 else words)
    books, hits, rows = [], [], []
    for b in range(6):
        bsb = f"1000000{b}"
        man = f"https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb{bsb}/manifest"
        books.append({"record_id": f"r{b}", "provider": "BSB München (MDZ)", "status": "ok", "has_ocr": "True",
                      "manifest": man, "n_pages": "60"})
        _write_ia(cache, f"{bsb}bsb", pages + ["Rückendeckel"])
        if b < 3:            # books with hits: aligned by the hits; the others only by the leaf rule (realign)
            hits += [{"record_id": f"r{b}", "query": "head", "page": p, "label": "", "y_rel": 0.05,
                      "match": f"{letters(p)}{letters(0)}"} for p in range(6, 12)]       # a word only on page p
        rows.append({"record_id": f"r{b}", "manifest": man, "bsb": bsb, "ia_id": f"{bsb}bsb", "n_mdz": 60,
                     "n_ia": 61, "status": "unaligned"})
        d = cache / "ocr" / mdz_pages.ocr_key(man)
        d.mkdir(parents=True)
        for p in range(4, 16):                     # pages MDZ gave before
            (d / f"{p:04d}.txt").write_text(pages[p], encoding="utf-8")
    pd.DataFrame(books).to_csv(interim / "vd18_survey_books.csv", index=False)
    pd.DataFrame(hits).to_csv(interim / "vd18_survey_hits.csv", index=False)
    pd.DataFrame(rows).reindex(columns=ia_text.COLS).to_csv(interim / "vd18_ia_copies.csv", index=False)
    res = ia_text.run_check("vd18")
    c = ia_text.copies("vd18")
    assert set(c.status) == {"ok"} and set(c["align"]) == {"hits", "leaf+1"}
    assert res["passed"] and res["sim_median"] > 0.99 and res["kw_same"] == 1.0
    assert set(res["align_methods_ok"]) == {"hits", "leaf+1"}
    assert ia_text.methods_ok("vd18") == {"hits", "leaf+1"}
    assert (tmp_path / "reports" / "ia_text_check_vd18.md").exists()
