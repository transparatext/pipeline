"""The title page by profile and catalogue match (pipeline.title_pages, D76). Fixtures: real MDZ hOCR text from the
2026-12-14 cloud sample (tests/fixtures/title_pages/)."""
from pathlib import Path

from pipeline import title_pages as T

FIX = Path(__file__).parent / "fixtures" / "title_pages"
SALES = {"title": "Lehr- Geist- und Eiffer-volle Send-Schreiben",
         "resp": "vom Francisco von Sales ... aus dem franzsöischen in das Deutsche übersetzet worden",
         "imprint": "Augspurg, 1754", "year": 1754, "names": ""}
WEG = {"title": "Weg", "resp": "Sucquet, Antoine ; Stengel, Carl", "imprint": "München: Heinrich, Nikolaus, 1627",
       "year": 1627, "names": "Sucquet, Antoine | Stengel, Carl"}


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_roman_and_damaged_years():
    assert T.roman("M. DCC. LXXII.") == 1772
    assert T.roman("MDCXXVII") == 1627
    assert T.roman("Mann") is None
    assert T.years("Leipzig, 1772.") == {1772}
    assert T.years("Im Jahr Christi M. DC. LXXVII.") == {1677}
    assert T.years("Seite 12, Nummer 2345") == set()
    assert T.YEAR_OCR.search("Mannheim 179%,")             # vd18:00576906X: the bare year rule missed it


def test_title_page_beats_dedication_preface_and_stamp():
    title, ded, pref = fx("sales_title.txt"), fx("sales_dedication.txt"), fx("demachy_preface.txt")
    assert T.score(title, SALES)[0] >= T.STRONG
    assert T.score(ded, SALES)[0] < T.MIN_SCORE           # "Hochwürdigsten … Gnädigst Hochgebietenden"
    assert T.score(pref, SALES)[0] < T.MIN_SCORE          # running text under "Vorrede des Verfassers"
    assert T.choose({6: title, 8: ded, 10: pref}, SALES)[0] == 6


def test_poor_ocr_title_page_found_by_names_imprint_and_roman_year():
    """vd17:12:104467R: catalogue title "Weg" (too short to match), OCR "getruccht", "vertrutscht", MDCXXVIL."""
    sc, why = T.score(fx("weg_title_1627.txt"), WEG)
    assert sc >= T.MIN_SCORE and "names 1" in why and "imprint_word" in why
    assert T.score(fx("weg_stamp.txt"), WEG)[0] < T.MIN_SCORE
    assert T.choose({1: fx("weg_stamp.txt"), 4: fx("weg_title_1627.txt")}, WEG)[0] == 4


def test_half_title_loses_to_the_full_title_page():
    half = "Send-\nSchreiben\ndes heiligen\nFranciscus\nvon Sales."
    assert T.choose({4: half, 6: fx("sales_title.txt")}, SALES)[0] == 6


def test_nothing_above_the_floor_gives_none():
    assert T.choose({0: "", 1: fx("weg_stamp.txt")}, WEG) == (None, 0.0, [])


def test_front_pages_read_near_the_block_first_then_the_scan_front():
    assert T.front_pages(5) == [0, 1, 2, 3, 4]
    fp = T.front_pages(300)
    assert fp[:T.FRONT_MAX] == list(range(300 - T.FRONT_MAX, 300)) and fp[T.FRONT_MAX:] == list(range(T.FRONT_MAX))
    assert T.front_pages(0) == []


def test_read_front_counts_new_pages_and_can_stop_early():
    texts = {0: "", 1: fx("weg_stamp.txt"), 2: fx("sales_title.txt"), 3: fx("sales_dedication.txt"), 4: "x " * 300}
    asked = []

    def get(p):
        asked.append(p)
        return texts.get(p, "")
    page, sc, why, new = T.read_front(get, 5, SALES, have={0, 1})
    assert page == 2 and new == 3 and asked == [0, 1, 2, 3, 4]
    asked.clear()
    assert T.read_front(get, 5, SALES, stop_early=True)[0] == 2 and asked == [0, 1, 2, 3]
