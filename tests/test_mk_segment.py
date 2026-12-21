"""M2 signal detection: must catch OCR variants and line-split signals, and not common false positives."""
from pipeline.mk_segment import joined, signal_line_indices, signals


def test_ocr_variants_are_signals():
    for s in ("aus dem Engliſchen überſeßt", "Ueberfeßung des Homer", "a. d. Franz. v. K. Müller",
              "verteutſcht durch Conradum", "ins Hochteutsche gebracht", "Nach d. Engl.",
              "traduit de l'anglais", "ex Italico Idiomate Latinitati donati", "Bibelüberſetzung",
              "aus dem Syrischen"):
        assert signals(s), s


def test_false_positives_are_not_signals():
    for s in ("Fertig gewordene Schriften in deutscher und lateinischer Sprache",
              "Erzählungen aus dem Leben eines Landpredigers", "Sammlung, von Actis publicis"):
        assert not signals(s), s


def test_signal_split_over_line_break():
    lines = [(0, 1, "Lambert, Gedanken über die Erziehung der Töchter. Aus dem"),
             (1, 1, "Franzöſiſchen. 8. Hamburg, bey Buchenrödern."),
             (2, 1, "Der Landjunker, ein Lustspiel.")]
    assert signal_line_indices(lines) == [0, 1]


def test_joined_rejoins_hyphenation():
    assert joined("aus dem Englischen über-", "setzt von") == "aus dem Englischen übersetzt von"


def test_supplement_catches_abbreviations_v1_misses():
    from pipeline.mk_segment import signals, supp_signals
    for t in ["Livius, Tit., Römische Geschichte, übers. v. C. F. Klai-",
              "Augusti, Dr. J. C. W. die katholischen Briefe, neu überf.",
              "gen. Aus dem Wälschen überf. von Jof. Stark."]:
        assert supp_signals(t), t
    assert not signals("Livius, Tit., Römische Geschichte, übers. v. C. F. Klai-")   # v1 unchanged
    assert not supp_signals("Ueber die Natur der Dinge. 8. Leipzig, Brockhaus.")
