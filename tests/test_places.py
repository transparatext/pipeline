"""pipeline/places.py: catalogue place → place id → territory in the year (reads data/places*.csv)."""
import pytest
from pipeline import places as P

pytestmark = pytest.mark.needs_data('data/places.csv')


def test_spellings_prefixes_and_qualifiers():
    assert P.parse("Franckfurth am Mayn") == (["frankfurt_am_main"], "place")
    assert P.parse("A Berlin") == (["berlin"], "place")
    assert P.parse("Lipsiae") == (["leipzig"], "place")
    assert P.parse("Köthen (Anhalt)") == (["kothen"], "place")
    assert P.parse("Halle, Saale") == (["halle"], "place")


def test_several_places_false_imprints_and_gaps():
    assert P.parse("Liegnitz | Leipzig") == (["liegnitz", "leipzig"], "place")
    assert P.parse("Wien, Prag und Triest")[0][:2] == ["wien", "prag"]
    assert P.parse("London [i.e. Leipzig]") == (["leipzig"], "real_place")
    assert P.parse("fingiert | Amsterdam") == ([], "fictitious")
    assert P.parse("Frankfurt und Leipzig")[1] == "frankfurt_leipzig"
    assert P.parse("[Deutschland?]") == ([], "country")
    assert P.parse("[S.l.]") == ([], "none") and P.parse("") == ([], "none")
    assert P.parse("Cölln") == ([], "unknown")               # Köln or Cölln an der Spree: left open


def test_territory_follows_the_year():
    assert P.territory("breslau", 1741)["territory"].startswith("Habsburg")
    assert P.territory("breslau", 1750)["territory"] == "Brandenburg-Prussia"
    assert P.territory("nurnberg", 1805)["confession"] == "L"
    assert P.territory("nurnberg", 1807)["territory"] == "Bavaria"
    assert P.territory("leipzig", 1750)["ruler_confession"] == "C"
    assert P.territory("leipzig", 1950) == {}


def test_tables_are_consistent():
    _, info, T = P.table()
    assert set(T.place_id) == set(info)                      # every place has a period, every period a place
    assert (T["from"] < T["to"]).all()
    assert set(T.confession) <= set("LRCMAOI") and set(T.ruler_confession) <= set("LRCMAOI")
    for pid, g in T.sort_values("from").groupby("place_id"):  # periods do not overlap
        assert all(a <= b for a, b in zip(g["to"].iloc[:-1], g["from"].iloc[1:])), pid
