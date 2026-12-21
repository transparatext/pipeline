"""Pass B checks (pipeline/mk_fields.py): invented or reordered field values must be flagged."""
from pipeline.mk_fields import validate

LINES = [(10, "Vorschule der Geologie. Nach dem Englischen bearb. von Dr. Dieffen-"),
         (11, "bach. Braunschweig, Vieweg u. Sohn. 8. geh.")]


def rec(**kw):
    base = {"start_line": 10, "end_line": 11, "author": "", "title": "Vorschule der Geologie",
            "translator": "Dr. Dieffenbach", "publisher": "Vieweg u. Sohn",
            "translation_statement": "Nach dem Englischen bearb. von Dr. Dieffenbach"}
    return {**base, **kw}


def test_verbatim_fields_pass():
    assert validate(rec(), LINES) == []  # hyphenated "Dieffen-/bach" is joined


def test_invented_author_flagged():
    assert "author_not_verbatim" in validate(rec(author="Beche, de la, Baronet Heinrich"), LINES)


def test_corrected_name_snapped_back_to_print():
    lines = [(1, "Roungs, Dr. Eduard, Klagen oder Nachtgedanken. A. d. Engl. 8. Leipzig, Weidmann.")]
    r = rec(start_line=1, end_line=1, author="Young, Dr. Eduard", title="Klagen oder Nachtgedanken",
            translator="", publisher="Weidmann", translation_statement="A. d. Engl.")
    assert validate(r, lines) == ["author_snapped"] and r["author"] == "Roungs, Dr. Eduard"


def test_range_outside_shown_lines_flagged():
    assert "line_range_invalid" in validate(rec(start_line=5), LINES)


def test_tidy_moves_basis_out_of_code_field_and_strips_bey():
    from pipeline.mk_fields import tidy
    r = {"publisher": "bey Chr. Fr. Voß", "commission": "", "source_language": "fre",
         "source_language_inferred": "printed", "source_language_basis": "printed", "target_language": "ger",
         "title": "Kurz"}
    assert tidy(r) == [] and r["publisher"] == "Chr. Fr. Voß" and r["source_language_inferred"] == "fre"
