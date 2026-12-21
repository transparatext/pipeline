"""resolver.rights (D60): the shapes libraries actually use (checked on real manifests 2026-12-10)."""
import json

from resolver import rights


def test_iiif2_license_and_attribution_mdz():
    m = {"@context": "http://iiif.io/api/presentation/2/context.json", "sequences": [],
         "license": "https://rightsstatements.org/vocab/NoC-NC/1.0/",
         "attribution": [{"@value": "München, Bayerische Staatsbibliothek"}]}
    r = rights.from_raw(json.dumps(m))
    assert r["rights_class"] == "rs-NoC-NC" and "Staatsbibliothek" in r["attribution"] and r["rights_from"] == "iiif2"


def test_metadata_label_greifswald_and_unknown_sbb():
    g = {"sequences": [], "metadata": [{"label": "MD_USEANDREPRODUCTIONLICENSE", "value": "Public Domain Mark 1.0"}]}
    assert rights.from_iiif(g)["rights_class"] == "pdm"
    s = {"sequences": [], "metadata": [{"label": "Lizenz", "value": "UNKNOWN"}]}
    assert rights.from_iiif(s)["rights_class"] == "unknown"


def test_slub_trailing_backslash_and_v3():
    s = {"sequences": [], "license": "http://creativecommons.org/publicdomain/mark/1.0/\\"}
    assert rights.from_iiif(s)["rights_uri"] == "http://creativecommons.org/publicdomain/mark/1.0/"
    v3 = {"items": [], "rights": "http://creativecommons.org/licenses/by-sa/4.0/",
          "requiredStatement": {"label": {"en": ["Attribution"]}, "value": {"en": ["Provided by X"]}},
          "provider": [{"id": "https://x.org", "label": {"en": ["Library X"]}}]}
    r = rights.from_iiif(v3)
    assert r["rights_class"] == "cc-by-sa" and r["rights_text"] == "Provided by X" and r["owner"] == "Library X"
    assert r["rights_from"] == "iiif3"


def test_mets_dv_rights_and_access_condition():
    xml = ('<mets:mets xmlns:mets="m" xmlns:mods="o" xmlns:dv="d"><mods:accessCondition type="use and reproduction" '
           'xlink:href="https://creativecommons.org/publicdomain/mark/1.0/">Public Domain Mark 1.0</mods:accessCondition>'
           '<dv:rights><dv:owner>Universitätsbibliothek Freiburg</dv:owner></dv:rights></mets:mets>')
    r = rights.from_raw(xml, "https://dl.ub.uni-freiburg.de/diglit/x/mets")
    assert r["rights_class"] == "pdm" and r["owner"] == "Universitätsbibliothek Freiburg" and r["rights_from"] == "mets"


def test_merge_fills_gaps_from_mets():
    a = rights.from_iiif({"sequences": [], "metadata": [{"label": "Lizenz", "value": "UNKNOWN"}]})
    b = rights.from_mets("<dv:rights><dv:owner>Staatsbibliothek zu Berlin</dv:owner></dv:rights>")
    assert rights.merge(a, b)["owner"] == "Staatsbibliothek zu Berlin"


def test_classes():
    assert rights.classify("https://creativecommons.org/publicdomain/zero/1.0/") == "cc0"
    assert rights.classify("https://creativecommons.org/licenses/by-nc-sa/4.0/") == "cc-by-nc-sa"
    assert rights.classify("", "Nutzung frei") == "stated"
    assert rights.classify("", "") == "unknown"


def test_copy_rights_reads_the_gzipped_cache(tmp_path, monkeypatch):
    import gzip
    from scripts import copy_rights as cr
    monkeypatch.setattr(cr, "CACHE", tmp_path)
    url = "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10417523/manifest"
    p = cr.cache_path(url, "iiif")
    p.parent.mkdir(parents=True)
    p.with_name(p.name + ".gz").write_bytes(gzip.compress(json.dumps(
        {"sequences": [], "license": "https://rightsstatements.org/vocab/NoC-NC/1.0/"}).encode()))
    assert cr.read_one(url, fetch=False)["rights_class"] == "rs-NoC-NC"
    assert cr.read_one(url.replace("10417523", "10000000"), fetch=False) == {"status": "not_cached"}
