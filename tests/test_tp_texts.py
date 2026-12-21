"""Stage 4b rules (pipeline.tp_texts): where a paratext block ends, and how a set is assembled."""
import pandas as pd

from pipeline import tp_texts as tt

PAGE = "wort " * 200          # a full page
SHORT = "Der Uebersetzer. " * 10   # a signature page (≈ 20 words)


def test_stops():
    assert tt.stops("", {"vorrede"})
    assert tt.stops("Erstes Capitel.\nVon der Natur", {"vorrede"})
    assert not tt.stops("Vorrede.\n" + PAGE, {"vorrede"})            # a running head continues the block
    assert tt.stops("Zueignung.\n" + PAGE, {"vorrede"})             # another paratext starts
    assert not tt.stops(PAGE, {"vorrede"})


def test_extend_ends_on_short_page():
    texts = {11: PAGE, 12: PAGE, 13: SHORT, 14: PAGE}
    added, end = tt.extend(10, 100, 5, texts.get, {"vorrede"}, 200)
    assert added == [11, 12, 13] and end == "short_page"


def test_extend_stops_at_chapter_and_book_end_and_cap():
    texts = {11: PAGE, 12: "Erstes Buch.\n" + PAGE}
    assert tt.extend(10, 100, 5, texts.get, {"vorrede"}, 200) == ([11], "stop_page")
    assert tt.extend(10, 12, 5, {11: PAGE}.get, {"vorrede"}, 200) == ([11], "book_end")
    added, end = tt.extend(10, 100, 5, lambda p: "Vorrede.\n" + PAGE, {"vorrede"}, 200)
    assert len(added) == tt.EXTEND_MAX and end == "cap"
    added, end = tt.extend(10, 100, 5, lambda p: PAGE, {"vorrede"}, 200)   # no running head: a few pages only
    assert len(added) == tt.EXTEND_PLAIN and end == "cap"
    added, end = tt.extend(10, 100, tt.MAX_BLOCK - 2, lambda p: PAGE, {"vorrede"}, 200)
    assert len(added) == 2 and end == "cap"
    assert tt.extend(10, 100, 5, {}.get, {"vorrede"}, 200) == ([], "fetch_failed")


def test_short_needs_a_real_median():
    assert tt.is_short(20, 200) and not tt.is_short(150, 200)
    assert not tt.is_short(5, 40)       # a block of short pages (verse, a title-like dedication): no short-page rule


def test_trim():
    nw = {p: 200 for p in range(1, 31)} | {6: 30}
    assert tt.trim(list(range(1, 31)), nw) == ([1, 2, 3, 4, 5, 6], "short_page")
    assert tt.trim(list(range(1, 31)), {p: 200 for p in range(1, 31)}) == (list(range(1, 31)), "kept")
    assert tt.trim([1, 2], {1: 10, 2: 200})[1] == "kept"           # the first page never ends it


def test_choose_copy():
    b = pd.DataFrame({"manifest": ["a", "b", "a"], "first_page": [5, 5, 20], "last_page": [6, 12, 21]})
    assert tt.choose_copy(b) == "b"


def test_overlap():
    v1 = "Geneigter Leser, hier übergebe ich dir die Uebersetzung eines Werkes"
    cov, exc = tt.overlap(v1.replace("ü", "ue").replace("s", "ſ"), v1)
    assert cov == 1.0 and exc == 0.0


class FakeCopy:
    def __init__(self, texts):
        self.texts, self.manifest = texts, "m"

    def get(self, p):
        return self.texts.get(p)


def _blocks(rows):
    return pd.DataFrame(rows, columns=["first_page", "last_page", "trigger", "paratext_type", "writer_role",
                                       "tp_proper", "continues_main_text"])


def test_assemble_closed_extended_and_title():
    texts = {2: "Werk\naus dem Französischen\nübersetzt.\nLeipzig 1780\nbey Weidmann",
             5: "Vorrede.\n" + PAGE, 6: PAGE, 7: "Erstes Capitel.\n" + PAGE,         # closed at 7
             20: "Zueignung.\n" + PAGE, 21: PAGE, 22: SHORT, 23: PAGE}               # open: extended to 22
    rows = pd.DataFrame({"page": [2, 5, 6, 7, 20, 21], "label": "", "toc_section": "", "mets_type": ""})
    b = _blocks([(5, 6, "vorrede", "preface", "translator", True, False),
                 (20, 21, "zueignung", "dedication", "translator", False, False)])
    s = tt.assemble("r", b, rows, 100, FakeCopy(texts))
    assert [(x["first_page"], x["last_page"], x["end"]) for x in s["blocks"]] == [(5, 6, "closed"),
                                                                                   (20, 22, "short_page")]
    assert s["title_page"]["page"] == 2 and s["title_page"]["found_by"] == "profile"


def test_signed():
    assert tt.signed(PAGE + "\nStuttgart, im Oktober 1833.\nCarl Heinrich Diffelbarth.")
    assert tt.signed(PAGE + "\nLondon den 23 Sept. 1769 .")
    assert tt.signed(PAGE + "\nLeipzig, den 4ten May 1780.\nDer Ueberſetzer.")
    assert tt.signed(PAGE + "\nDer Uebersetzer.")
    assert not tt.signed(PAGE)
    assert not tt.signed("Im Jahr 1750 im October kam der König, wie man aus allen Nachrichten weiß, nach der Stadt "
                         "und blieb dort bis zum Frühjahr des folgenden Jahres, " + PAGE)   # a long line: no signature


def test_assemble_cuts_at_signature_and_keeps_the_evidence_part():
    texts = {5: "Vorrede des Uebersetzers.\nIch habe dieses Werk übersetzt " + PAGE,
             6: PAGE + "\nLeipzig, den 4. May 1780.\nJ. G. Müller.",
             7: "Vorrede des Verfassers.\n" + PAGE, 8: PAGE, 9: "Erstes Capitel.\n" + PAGE}
    rows = pd.DataFrame({"page": [5, 6, 7, 8, 9], "label": "", "toc_section": "", "mets_type": ""})
    b = _blocks([(5, 8, "vorrede", "preface", "translator", True, False)]).assign(
        evidence="Ich habe dieses Werk übersetzt")
    s = tt.assemble("r", b, rows, 100, FakeCopy(texts))
    assert [(x["first_page"], x["last_page"], x["end"]) for x in s["blocks"]] == [(5, 6, "signature")]


def test_signed_ordinal_far_from_the_foot():
    t = PAGE + "\nRegenspurg\nDen 28sten October\n1783-\nOstertag .\nRector der Philosophie und\nMathematik Professor .\nLitte"
    assert tt.signed(t)


def test_pick_segments():
    texts = {7: "WIDMET\nDIESE ÜBERSETZUNG\nDER ÜBERSETZER .", 8: "Vorrede .\n" + PAGE,
             9: "Vorrede des Verfassers .\n" + PAGE, 10: "Vorrede des Uebersetzers zur 2. Auflage\n" + PAGE}
    assert tt.pick_segments([[7], [8]], texts, "wort wort wort wort") == [0, 1]   # dedication + preface (evidence)
    assert tt.pick_segments([[7], [8]], texts, "") == [0]                    # an unsigned-off tail without evidence
    assert tt.pick_segments([[7], [8], [9], [10]], texts, "") == [0, 3]      # the author's dropped, the 2nd kept
    texts |= {11: "Vorrede .\n" + PAGE, 12: "VI Vorrede des Uebersekers zur 2. Auflage .\n" + PAGE}
    assert tt.pick_segments([[7], [11, 12]], texts, "") == [0, 1]            # the running head on its 2nd page


def test_apply_bounds_cuts_extends_and_checks_the_quote():
    from pipeline.tp_texts import apply_bounds
    shown = {10: "Vorrede des Uebersetzers. Ich habe dieses Werk übersetzt.",
             11: "und so empfehle ich es dem Leser. Der Uebersetzer.",
             12: "Vorrede des Verfassers. Mein Werk ist dieses.",
             13: "Erstes Capitel."}
    ok = {"start_page": 10, "end_page": 11, "ends": "signed", "next_is": "author_preface",
          "evidence": "so empfehle ich es dem Leser"}
    assert apply_bounds([10, 11, 12], shown, ok) == ([10, 11], "applied")
    longer = ok | {"end_page": 12, "evidence": "Mein Werk ist dieses"}
    assert apply_bounds([10, 11], shown, longer) == ([10, 11, 12], "applied")      # extends into a shown page
    assert apply_bounds([10, 11, 12], shown, ok | {"evidence": "ganz erfundene Worte hier"})[1] == "unverified"
    assert apply_bounds([10, 11, 12], shown, ok | {"start_page": 0})[1] == "no_text"
    assert apply_bounds([10, 11, 12], shown, ok | {"end_page": 40})[1] == "pages_out_of_range"


def test_apply_bounds_moves_the_start_back_only_with_its_own_quote():
    """D64: detection started a page late; the model's earlier start counts only if its quote is on that page."""
    from pipeline.tp_texts import apply_bounds
    shown = {9: "Vorrede des Uebersetzers. Als ich dieses Werk zuerst las,",
             10: "Vorrede des Uebersetzers. gefiel es mir so sehr, dass ich es übersetzte.",
             11: "und so empfehle ich es dem Leser. Der Uebersetzer.",
             12: "Erstes Capitel."}
    ans = {"start_page": 9, "starts": "heading", "start_evidence": "Als ich dieses Werk zuerst las",
           "end_page": 11, "ends": "signed", "next_is": "main_text", "evidence": "Der Uebersetzer"}
    assert apply_bounds([10, 11], shown, ans) == ([9, 10, 11], "applied")
    assert apply_bounds([10, 11], shown, ans | {"start_evidence": "Erstes Capitel"}) == ([10, 11], "applied")
    assert apply_bounds([10, 11], shown, ans | {"start_evidence": ""}) == ([10, 11], "applied")
    assert apply_bounds([10, 11], shown, ans | {"start_page": 11}) == ([11], "applied")   # a later start: no quote needed


def test_volume_check_and_imprint():
    from pipeline.tp_texts import imprint, volume_check
    assert volume_check("", None, 1772) == "single"
    assert volume_check("10,1", 1771, 1772) == "other_volume"
    assert volume_check("7,1", 1772, 1772) == "year_match"
    assert volume_check("1", 1790, 1772) == "first"
    assert imprint("Leipzig | Berlin", "", "1772") == "Leipzig; Berlin, 1772"


def test_one_set_per_scan_keeps_every_record():
    """D63: records that lead to the same scan get one paratext-set, under the earliest fair; the rest are listed."""
    import pandas as pd

    from pipeline.tp_texts import one_per_scan, record_year
    B = pd.DataFrame({"record_id": ["mk:1765_Oster:1-2#1", "mk:1764_Michaelis:5-6#1", "mk:s2:1764_Oster:9-9#1",
                                    "vd18:123"],
                      "manifest": ["m1", "m1", "m1", "m2"], "first_page": [5, 5, 5, 3], "last_page": [9, 9, 9, 4]})
    out = one_per_scan(B)
    assert record_year("mk:s2:1764_Oster:9-9#1") == 1764 and record_year("vd18:123") == 9999
    assert list(out.record_id) == ["mk:1764_Michaelis:5-6#1", "vd18:123"]
    assert out.set_index("record_id").also_records.to_dict() == {
        "mk:1764_Michaelis:5-6#1": "mk:1765_Oster:1-2#1 mk:s2:1764_Oster:9-9#1", "vd18:123": ""}


def test_bounds_no_page_twice_and_none_lost(monkeypatch):
    """D64: an earlier block may take a later block's first pages; the later one keeps the rest (v2 counted page 50
    of 1749_004 twice, a first v3 clamp lost it)."""
    import pipeline.llm
    from pipeline.tp_texts import bounds_for_set
    text = {p: f"Seite {p} mit einigen Worten des Uebersetzers hier." for p in range(5, 20)}
    answers = {10: {"start_page": 10, "starts": "heading", "start_evidence": "Seite 10 mit einigen Worten",
                    "end_page": 12, "ends": "signed", "next_is": "main_text", "evidence": "Seite 12 mit einigen Worten",
                    "note": ""},
               12: {"start_page": 0, "starts": "unclear", "start_evidence": "", "end_page": 0, "ends": "unclear",
                    "next_is": "unclear", "evidence": "", "note": ""}}

    def fake_call(model, system, user, schema, **kw):
        first = int(user.split("Block: pages ")[1].split("–")[0])
        return {"content": answers[first]}

    monkeypatch.setattr(pipeline.llm, "call", fake_call)

    class Copy:
        def get(self, p):
            return text.get(p)

    class Run:
        def record(self, *a):
            pass

    blk = lambda ps: {"first_page": ps[0], "last_page": ps[-1], "end": "closed",
                      "pages": [{"page": p, "text": text[p]} for p in ps]}
    s = {"record_id": "x", "title_page": {"page": 7}, "blocks": [blk([10, 11]), blk([12, 13, 14])]}
    bounds_for_set(s, Copy(), "", "m", "", Run())
    pages = [[x["page"] for x in b["pages"]] for b in s["blocks"]]
    assert pages == [[10, 11, 12], [13, 14]]
    s = {"record_id": "x", "title_page": None, "blocks": [blk([10, 11]), blk([12])]}
    bounds_for_set(s, Copy(), "", "m", "", Run())
    assert [[x["page"] for x in b["pages"]] for b in s["blocks"]] == [[10, 11, 12]]   # taken whole: dropped
    answers[12] = answers[12] | {"start_page": 14, "starts": "heading", "start_evidence": "Seite 14 mit einigen",
                                 "end_page": 14, "evidence": "Seite 14 mit einigen Worten"}
    answers[10] = answers[10] | {"end_page": 11, "evidence": "Seite 11 mit einigen Worten"}
    s = {"record_id": "x", "title_page": None, "blocks": [blk([10, 11]), blk([12, 13, 14])]}
    bounds_for_set(s, Copy(), "", "m", "", Run())                  # continues block 10-11: start 12 stands
    assert [[x["page"] for x in b["pages"]] for b in s["blocks"]] == [[10, 11], [12, 13, 14]]



def test_bounds_looks_back_while_the_text_began_earlier(monkeypatch):
    """D64: vd18:023067608 — detection started on p. 10, the preface on p. 6 after the title page (p. 5)."""
    import pipeline.llm
    from pipeline.tp_texts import bounds_for_set
    text = {p: f"Seite {p} mit einigen Worten des Uebersetzers hier." for p in range(20)}
    asked = []

    def fake_call(model, system, user, schema, **kw):
        lo = int(user.split("shown: ")[1].split("–")[0])
        asked.append(lo)
        start = {"start_page": lo, "starts": "continues", "start_evidence": ""} if lo > 6 else \
            {"start_page": 6, "starts": "heading", "start_evidence": "Seite 6 mit einigen Worten"}
        return {"content": start | {"end_page": 11, "ends": "signed", "next_is": "main_text",
                                    "evidence": "Seite 11 mit einigen Worten", "note": ""}}

    monkeypatch.setattr(pipeline.llm, "call", fake_call)

    class Copy:
        def get(self, p):
            return text.get(p)

    class Run:
        def record(self, *a):
            pass

    s = {"record_id": "x", "title_page": {"page": 5},
         "blocks": [{"first_page": 10, "last_page": 11, "end": "closed",
                     "pages": [{"page": p, "text": text[p]} for p in (10, 11)]}]}
    bounds_for_set(s, Copy(), "", "m", "", Run())
    assert asked == [8, 6]                                     # two more pages, then the title page stops it
    assert [x["page"] for x in s["blocks"][0]["pages"]] == [6, 7, 8, 9, 10, 11]
    assert s["blocks"][0]["start"] == "earlier"


def test_title_page_skips_a_dated_dedication_for_the_real_title_page():
    """D76 (pipeline.title_pages): the front page that fits a title page and the record best."""
    texts = {1: "Ew. Hochwohlgebohrnen\nunterthänigster Diener,\nLeipzig, den 1. May 1730,\n" * 2,
             3: "Gespräche\nvon mehr\nals einer Welt,\naus dem Französischen\nübersetzt.\nLeipzig,\nbey Weidmann,\n1730."}
    rows = pd.DataFrame({"page": [1, 3], "label": "", "toc_section": "", "mets_type": ""})
    cat = {"title": "Gespräche von Mehr als einer Welt", "imprint": "Leipzig: Weidmann, 1730", "year": 1730}
    tp = tt.title_page(rows, 5, texts.get, cat)
    assert tp["page"] == 3 and tp["found_by"] == "profile" and tp["score"] >= 10
    assert tt.title_page(rows, 5, {1: texts[1]}.get, cat) is None
    labelled = rows.assign(label=["", "Titelblatt"])
    assert tt.title_page(labelled, 5, texts.get, cat)["found_by"] == "label"


def test_title_page_reads_front_pages_never_read_before(monkeypatch):
    """D76: MDZ sets had only the pages around preface hits; the front pages are read through the Copy."""
    texts = {2: "Gespräche\nvon mehr\nals einer Welt,\naus dem Französischen\nübersetzt.\nLeipzig,\n1730."}
    rows = pd.DataFrame({"page": [6], "label": "", "toc_section": "", "mets_type": ""})
    asked = []

    def get(p):
        asked.append(p)
        return texts.get(p, "")
    assert tt.title_page(rows, 6, get, "Gespräche von Mehr als einer Welt")["page"] == 2
    assert set(range(6)) <= set(asked)
    monkeypatch.setattr(tt, "FRONT", False)                   # --no-front: only pages read before
    assert tt.title_page(rows, 6, get, "Gespräche von Mehr als einer Welt") is None


def test_copy_pages_outside_the_scan_are_not_failed(tmp_path, monkeypatch):
    """2026-12-14: the bounds model's two pages after a block ending on the last page counted as failed fetches."""
    monkeypatch.setattr(tt, "CACHE_OCR", tmp_path)
    c = tt.Copy("https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10000001/manifest", n_pages=10)
    monkeypatch.setattr(c, "_fetch", lambda p: (_ for _ in ()).throw(AssertionError("no fetch past the end")))
    assert c.get(10) is None and c.get(11) is None and c.get(-1) is None
    assert c.fetched["failed"] == 0


def test_mdz_page_without_hocr_falls_back_to_tesseract(tmp_path, monkeypatch):
    """2026-12-14: a few MDZ books have no hOCR on single pages (404): read the IIIF image instead."""
    from pipeline import ocr_pages
    from resolver import net
    monkeypatch.setattr(tt, "CACHE_OCR", tmp_path)
    monkeypatch.setattr(net, "get_text", lambda url, cache=None, **kw: None)
    monkeypatch.setattr(ocr_pages, "manifest_pages", lambda m: [{"image": "https://x/iiif/p0"}] * 5)
    monkeypatch.setattr(ocr_pages, "image_url", lambda m, page: page["image"] + "/full/1200,/0/default.jpg")
    monkeypatch.setattr(net, "fetch", lambda url, **kw: type("R", (), {"content": b"\xff\xd8\xffimg",
                                                                        "headers": {"Content-Type": "image/jpeg"}})())
    monkeypatch.setattr(ocr_pages, "ocr_image_lines", lambda b: ("Vorrede\nText", "Vorrede", []))
    c = tt.Copy("https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10000001/manifest", n_pages=5)
    assert c.get(3) == "Vorrede\nText"
    assert c.fetched == {"cache": 0, "mdz": 0, "ia": 0, "library": 0, "tesseract": 1, "failed": 0}
