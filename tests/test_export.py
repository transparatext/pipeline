"""The site export's rules that must not drift silently: the preferred value (D78) and the emic-term pass."""
import pytest
from public.export import _emic_search, field, preferred, value


def test_preferred_sign_order_then_newest():
    vals = [value("a", "○", "rule", "2026-12-15"), value("b", "◇", "VD18", "2026-01-01"),
            value("c", "◇", "GND", "2026-06-01")]
    assert preferred(vals) == "c"                       # ◇ beats ○; of the ◇, the newer
    assert preferred(vals + [value("d", "●", "David")]) == "d"
    assert preferred([]) is None
    assert preferred([value("", "●", "x"), value("e", "○", "y")]) == "e"   # empty values never win


def test_field_keeps_all_values():
    f = field(value("x", "○", "rule"), value(None, "◇", "VD18"), value("y", "◇", "VD18"))
    assert f["preferred"] == "y" and [v["value"] for v in f["values"]] == ["x", "y"]


def test_emic_terms():
    assert _emic_search("Aus dem Französischen, Leipzig 1790") == "Aus dem Französischen"
    assert _emic_search("aus der englischen in die deutsche Sprache übersetzet") == "aus der englischen"
    assert _emic_search("Aus dem Sranzöfischen") == "Aus dem Sranzöfischen"     # OCR slips still count
    assert _emic_search("Aus der römischen Historie gezogen") is None            # not a language
    assert _emic_search("verteutscht durch M. Hafenmüller") == "verteutscht"
    assert _emic_search("latine redditus a Joanne") == "latine redditus"
    assert _emic_search("Neue Gedichte. Leipzig 1760") is None


@pytest.mark.needs_data('public/sample_export/release.json')
def test_site_builds_from_the_committed_sample(tmp_path):
    """The site build runs on the committed sample (as cloud sessions use it) and keeps its stable addresses."""
    import json
    import sys
    from pathlib import Path

    from public.site import build
    sys.argv = ["build", "--export", "public/sample_export", "--out", str(tmp_path / "dist")]
    build.main()
    d = tmp_path / "dist"
    ids = [r["id"] for r in json.loads((Path("public/sample_export") / "sets" / "index.json").read_text(encoding="utf-8"))]
    assert ids and all((d / "set" / i / "index.html").exists() for i in ids)
    assert "/set/:id/:page /read/ 200" in (d / "_redirects").read_text(encoding="utf-8")
    assert (d / "m" / "de" / "index.html").exists() and (d / "read" / "index.html").exists()
    page = (d / "set" / ids[0] / "index.html").read_text(encoding="utf-8")
    assert 'class="wdw"' in page and 'class="pstrip"' in page          # who did what, page strip (2026-12-21)
    assert 'id="de-map"' in (d / "m" / "de" / "index.html").read_text(encoding="utf-8")
    assert (d / "data" / "places.json").exists() and (d / "static" / "map.js").exists()


@pytest.mark.needs_data('public/sample_export/sets/index.json')
def test_sample_rows_carry_place_and_who_did_what():
    """Every set in the sample says who did each step, with a sign, and whose OCR its text is; places for the map."""
    import json
    from pathlib import Path

    X = Path("public/sample_export")
    rows = json.loads((X / "sets" / "index.json").read_text(encoding="utf-8"))
    assert all({"place", "pl", "pl_how", "publisher", "mv"} <= set(r) for r in rows)
    places = json.loads((X / "places.json").read_text(encoding="utf-8"))
    assert any(r["pl"] and r["pl"][0] in places for r in rows)
    for f in sorted(X.glob("sets/[0-9][0-9][0-9].json")):
        for e in json.loads(f.read_text(encoding="utf-8")):
            steps = e["who_did_what"]
            assert [s["step"] for s in steps][:4] == ["The record", "The copy", "The scan", "The text of the pages"]
            assert steps[3]["what"] and steps[3]["sign"] in ("○", "◇")
            assert all(s["sign"] in ("○", "◇", "●", "") for s in steps)
            assert not any("_ocr" in s for s in steps)


@pytest.mark.needs_data('data/places.csv')
def test_place_ids_read_the_catalogue_place():
    from public.export import place_ids
    assert place_ids("Leipzig", "◇", "VD18")["place_ids"] == ["leipzig"]
    assert place_ids("Frankfurt und Leipzig", "◇", "VD18")["place_how"] == "frankfurt_leipzig"
    assert place_ids("", "◇", "VD18")["place_how"] == "none"


def test_build_refuses_hosted_images(tmp_path):
    """The site links the libraries' scans and never serves copies (David, 2026-12-21)."""
    import pytest
    from public.site.build import no_hosted_images
    (tmp_path / "ok.svg").write_text("<svg/>", encoding="utf-8")
    no_hosted_images(tmp_path)
    (tmp_path / "scan.jpg").write_bytes(b"x")
    with pytest.raises(SystemExit):
        no_hosted_images(tmp_path)
