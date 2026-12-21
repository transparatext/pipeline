"""The mechanical dedupe's parsing must not fail silently: volume schemes, title conflicts, and the gate order on
hand-made field sets (pipeline/mk_dedupe_gates.py)."""
from pipeline.mk_dedupe_gates import decide, part_of_whole, title_conflict, volumes


def test_volumes():
    assert volumes("VIII. Bd., 3. Hft.")[:2] == ("band", {8})
    assert volumes("6ten Theiles 2 Band")[:2] == ("band", {6})
    assert volumes("IIIn Bds. 2e Lief.")[:2] == ("band", {3})
    assert volumes("6-14. Liefg.")[:2] == ("lief", set(range(6, 15)))
    assert volumes("5. 6. Thl.")[:2] == ("band", {5, 6})
    assert volumes("Tom. XXVI")[:2] == ("band", {26})
    assert volumes("2 Bde.") == ("band", {1, 2}, True)
    assert volumes("I. Lief. mit 21 Taf. col. Abbild.")[:2] == ("lief", {1})
    assert volumes("") == ("", set(), False)


def test_title_conflict():
    assert title_conflict("Naturgeschichte der Vögel", "Naturgeschichte des Menschen") == "high"
    assert title_conflict("jüdischer Briefe", "chinesische Briefe") == "medium"
    assert title_conflict("Geschichte Frankreichs", "Geschichte Englands") == "high"
    assert title_conflict("Reisebilder aus Sicilien", "Reiseskizzen aus Sicilien") == ""          # compound head
    assert title_conflict("Wissenschaft der Gesetzgebung", "System der Gesetzgebung") == ""       # framing words
    assert title_conflict("Philothea oder Einleitung zum andächtigen Leben",
                          "Philothea, oder: Anleitung zu einem frommen Leben") == ""             # re-worded
    assert title_conflict("Memoiren", "Meine Memoiren") == ""                                     # extension


def test_part_of_whole():
    assert part_of_whole("die heiligen Schriften des Alten und Neuen Testaments", "die heiligen, des Neuen Testaments")
    assert not part_of_whole("die Bibel, oder die ganze heil. Schrift", "die ganze Heilige Schrift des alten u. neuen T.")


BASE = dict(title="same", title_conflict="", part_of_whole=False, author=True, translator=None, publisher=True,
            place=True, years=1, same_fair=False, edition_differs=False, same_edition_stmt=False, volumes="none",
            pace=None, collected=False, same_content=False, count=False, serial=False, long_form=False,
            generic=False, luther=False, lang_differs=False)


def lv(**kw):
    return decide({**BASE, **kw})[0]


def test_gate_order():
    assert lv(translator=False) == "W"                                 # B1 translators differ
    assert lv(luther=True, publisher=False) == "T"                     # C1
    assert lv(lang_differs=True, translator=True) == "W"               # B0 other target language (D48)
    assert lv(serial=True, years=2) == "D"                             # A3
    assert lv(volumes="continue", years=2) == "E"                      # D2
    assert lv(volumes="continue", years=14, pace=3.5) == "T"           # D4 (Bancroft)
    assert lv(volumes="continue", years=14, pace=3.5, long_form=True) == "E"   # D3b, low confidence
    assert lv(translator=True, publisher=False, years=4) == "T"        # C2
    assert lv(publisher=True, years=30) == "W"                         # B3 (Goldsmith)
    assert lv(publisher=True, years=20) == "?"                         # B3b (Q2: unclear 15-25)
    assert lv(publisher=None, years=5) == "W"                          # B2 nothing ties the translation


def test_link_basis():
    """D49: a same-translation link records what it rests on; only translator / edition statement are evidence."""
    import pandas as pd

    from pipeline.mk_dedupe import WEAK_BASIS, link_basis
    p = pd.DataFrame({"level": ["translation", "translation", "translation", "translation", "edition", "work"],
                      "translator": [True, None, None, None, None, False],
                      "publisher": [None, True, True, None, True, True],
                      "place": [None, True, True, True, True, True],
                      "same_edition_statement": [True, True, False, True, True, True]})
    assert list(link_basis(p)) == ["translator", "publisher_only", "edition_statement", "place_only", "edition", ""]
    assert "publisher_only" in WEAK_BASIS and "translator" not in WEAK_BASIS
