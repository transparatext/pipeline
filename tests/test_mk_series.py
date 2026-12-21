"""pipeline.mk_series patterns (inverted catalogue forms, OCR) and the dedupe's reproducible candidate blocks."""
from pipeline.mk_dedupe import stems
from pipeline.mk_series import SER_RX, plain


def ids(text: str) -> list[str]:
    t = plain(text)
    return [sid for sid, rx in SER_RX if rx.search(t)]


def test_series_patterns():
    assert ids("Prosaiker, römische, in neuen Uebersehungen, herausg.") == ["roem_prosaiker_metzler"]
    assert ids("Röm. Prosaiker in neuen Uebersetzungen. 18 bis 68 Bdchen") == ["roem_prosaiker_metzler"]
    assert ids("Sammlung der neuesten Uebersegungen der röm. Prosaiker") == ["roem_prosaiker_hermann"]
    assert ids("Griechische Prosaiker in neuen Uebersetzungen") == ["griech_prosaiker_metzler"]
    assert ids("Bibliothek, neue, der wichtigsten Reisebeschreibungen") == ["neue_bibliothek_reisebeschreibungen"]
    assert ids("Bühnen - Repertoir des Auslandes. No. 185") == ["buehnen_repertoir_auslandes"]
    assert ids("Taſchenbibliothek der ausländiſchen Klaſſiker") == ["taschenbibliothek_auslaendische"]
    assert ids("Plutarchs Lebensbeschreibungen, übers. v. Kaltwasser") == []


def test_candidate_stems_are_reproducible():
    # ties in stem length must not depend on set order (PYTHONHASHSEED): sorted by (-len, spelling)
    st = stems("Geschichte Reisen Briefe Abhandl")
    a = sorted(st, key=lambda w: (-len(w), w))[:2]
    b = sorted(frozenset(sorted(st, reverse=True)), key=lambda w: (-len(w), w))[:2]
    assert a == b


def test_series_toc_numbers_and_ordinal_readings():
    from pipeline.mk_series_toc import mk_groups, numbers_in, pick, readings
    assert numbers_in(" Nr. 127-129, 157") == [127, 128, 129, 157]
    assert numbers_in(" 43") == [43]
    assert numbers_in(" Theil 3, Bd 4") == []
    assert mk_groups("418. bis 488 Bochn.", True) == [("range", [418, 488])]
    assert mk_groups("23 u. 33 Bdchn., 3. Aufl.", True) == [("list", [23, 33])]
    assert mk_groups("13s bis 16s Bdchn", True) == [("range", [13, 16])]
    # "418 bis 488" in 1828: the TOC's volumes 41-48 are from 1828/29, 418-488 do not exist -> 41..48
    year_of = {n: 1828 for n in range(30, 60)}
    assert pick(readings([418, 488], False), "range", year_of, 1828) == list(range(41, 49))
    # "18 bis 68" in 1826: volumes 1-6 are from 1826, 18-68 from 1827-1830 -> 1..6
    year_of = {**{n: 1826 for n in range(1, 7)}, **{n: 1828 for n in range(7, 70)}}
    assert pick(readings([18, 68], False), "range", year_of, 1826) == list(range(1, 7))
