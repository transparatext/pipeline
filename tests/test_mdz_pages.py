"""resolver.mdz_pages: hit words -> start keywords, hOCR lines, start pages (front/back range, top of page)."""
import pandas as pd

from pipeline.detect import START_KW
from resolver.mdz_pages import hit_kw, hocr_lines, starts_for


def test_hit_kw_maps_ocr_forms_to_start_keywords():
    assert hit_kw("Vorred") == {"vorrede"}
    assert hit_kw("1.Vorrede") == {"vorrede"}
    assert hit_kw("Leſer") == {"an_den_leser"}
    assert hit_kw("Zuschrifft") == {"zueignung"}
    assert hit_kw("Præfatio") == {"praefatio"}
    assert hit_kw("Ueberſetzer") == {"uebersetzer"}
    assert hit_kw("Tabelle") == set()
    for w in ("Vorbericht", "Vorerinnerung", "Vorwort", "Nachrede", "Dolmetscher"):
        assert hit_kw(w) <= START_KW and hit_kw(w)


def test_hocr_lines():
    raw = ('<body><span class="ocr_line" title="x"><span class="ocrx_word">Vorrede</span> '
           '<span class="ocrx_word">.</span></span><span class="ocr_line"><span class="ocrx_word">Ich</span>'
           '<span class="ocrx_word">habe</span></span></body>')
    assert hocr_lines(raw) == ["Vorrede .", "Ich habe"]


def test_starts_for_front_back_and_top():
    hits = pd.DataFrame([
        {"query": "head", "page": "8", "y_rel": "0.05", "match": "Vorrede"},     # start
        {"query": "head", "page": "9", "y_rel": "0.70", "match": "Leser"},       # body text: no start
        {"query": "head", "page": "120", "y_rel": "0.05", "match": "Vorrede"},   # main text: out of range
        {"query": "trans", "page": "30", "y_rel": "0.80", "match": "Uebersetzer"},  # any position, no kw
        {"query": "head", "page": "195", "y_rel": "0.10", "match": "Nachrede"},  # back matter (last 10)
    ])
    s = starts_for(hits, 200)
    assert s == {8: {"vorrede"}, 30: set(), 195: {"nachrede"}}


def test_every_search_word_maps_to_a_start_keyword():
    # review F3: the MDZ query vocabulary and the start keywords drifted apart once ("Lefer"); never again
    from resolver.mdz_pages import EXTRA_HEAD, EXTRA_TRANS, TRANS_WORD
    from resolver.survey_all import HEAD, TRANS
    for w in (HEAD + " " + TRANS + " " + EXTRA_HEAD + " " + EXTRA_TRANS).split():
        kw = hit_kw(w)
        assert kw and kw <= START_KW, w
    for w in (TRANS + " " + EXTRA_TRANS).split():
        assert TRANS_WORD.search(w), w            # translator words count anywhere on the page
    assert hit_kw("Lefer") == hit_kw("Leſer") == hit_kw("Leser") == {"an_den_leser"}
    assert hit_kw("Interpretis") == hit_kw("Verteutschung") == {"uebersetzer"}


def test_second_tier_outside_the_front_back_range():
    hits = pd.DataFrame([
        {"query": "head", "page": "120", "y_rel": "0.05", "match": "Vorrede"},    # strong heading: tier 2
        {"query": "head", "page": "130", "y_rel": "0.05", "match": "Leser"},      # "Leser" alone: not strong
        {"query": "head2", "page": "140", "y_rel": "0.60", "match": "Lectori"},   # low on the page: no
        {"query": "trans2", "page": "150", "y_rel": "0.10", "match": "Interpretis"},  # translator word at top
        {"query": "trans2", "page": "12", "y_rel": "", "match": "Uebersetzers"},  # in range, any position
    ])
    assert starts_for(hits, 400) == {12: set()}
    assert starts_for(hits, 400, tier2=True) == {12: set(), 120: {"vorrede"}, 150: {"uebersetzer"}}


def test_extra_search_marker_and_resume(tmp_path, monkeypatch):
    # a book whose extra search found nothing is marked "none" and is not searched again
    import resolver.mdz_pages as mp
    calls = []
    monkeypatch.setattr(mp, "search_raw", lambda bsb, q: calls.append(bsb) or [])
    info, rows, extra = mp.fetch_book({"record_id": "vd18:x", "manifest": "https://x/bsb12345678/manifest",
                                       "n_pages": "100"}, pd.DataFrame(columns=mp.HIT_COLS))
    assert calls == ["bsb12345678"] and extra == [] and rows == []
    assert info["version"] == mp.VERSION and info["n_starts"] == 0
    info, _, _ = mp.fetch_book({"record_id": "vd18:x", "manifest": "https://x/bsb12345678/manifest", "n_pages": "100"},
                               pd.DataFrame(columns=mp.HIT_COLS), extra=[])
    assert calls == ["bsb12345678"]                # extra=[] means: searched before, nothing found
