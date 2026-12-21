"""Resolver/survey parsing: VD18 numbers, IIIF manifests, preface keywords (no network)."""
from resolver.k10plus import parse, provider, vd18_base
from resolver.survey import KW, parse_manifest

MARC = """<r xmlns:m="http://www.loc.gov/MARC21/slim"><record xmlns="http://www.loc.gov/MARC21/slim">
<controlfield tag="001">774189770</controlfield><controlfield tag="007">cr uuu</controlfield>
<datafield tag="024"><subfield code="a">VD18 10571795</subfield><subfield code="2">vd18</subfield></datafield>
<datafield tag="245"><subfield code="a">Geschichte der Königin von Schweden</subfield></datafield>
<datafield tag="856"><subfield code="u">http://mdz-nbn-resolving.de/urn:nbn:de:bvb:12-bsb10451984-5</subfield>
<subfield code="z">kostenfrei</subfield></datafield></record></r>"""


def test_vd18_base():
    assert vd18_base("VD18 10571795-003") == "10571795"
    assert vd18_base("VD18 1113836X") == "1113836X"


def test_parse_marc_and_provider():
    [r] = parse(MARC)
    assert r["ppn"] == "774189770" and r["online"] and r["vd18"] == ["VD18 10571795"]
    assert r["links"][0]["note"] == "kostenfrei"
    assert provider(r["links"][0]["url"]) == "BSB München (MDZ)"


def test_parse_manifest_v2():
    m = {"sequences": [{"canvases": [
        {"@id": "c1", "label": "1", "seeAlso": {"@id": "o1", "format": "application/alto+xml"}},
        {"@id": "c2", "label": "2"}]}],
        "structures": [{"label": "Vorrede", "canvases": ["c2"]}]}
    pages, toc = parse_manifest(m)
    assert pages[0]["ocr_format"] == "alto" and pages[1]["ocr_url"] == ""
    assert toc == [{"label": "Vorrede", "pages": [1]}]


def test_preface_keywords_ocr_tolerant():
    assert KW["uebersetzer"].search("Vorred Deß Uberſeßers an dem Geneigten Leser")
    assert KW["vorrede"].search("Vorrede an den geneigten Leser")
    assert KW["an_den_leser"].search("Günstiger Leser")


# --- multi-part records, title search, Google Books queries (2026-11-29, session 6) ---

from resolver import google_books as gb
from resolver import k10plus
from resolver.k10plus import copy_key
from resolver.k10plus_search import score, surname, title_sim, title_words, year_ok, year_range

VOLUME = """<r xmlns:m="http://www.loc.gov/MARC21/slim"><record xmlns="http://www.loc.gov/MARC21/slim">
<controlfield tag="001">147658233</controlfield><controlfield tag="007">tu</controlfield>
<datafield tag="024"><subfield code="a">VD18 9079219X-ddd</subfield><subfield code="2">vd18</subfield></datafield>
<datafield tag="245"><subfield code="a">Brandenburgische Briefe</subfield></datafield>
<datafield tag="773"><subfield code="w">(DE-627)147658225</subfield><subfield code="w">(DE-576)9147658223</subfield>
<subfield code="g">H. 1</subfield><subfield code="q">1.1786</subfield></datafield>
<datafield tag="951"><subfield code="a">MV</subfield></datafield></record></r>"""


def test_parse_volume_link():
    [r] = parse(VOLUME)
    assert r["level"] == "MV" and r["parent_ppn"] == "147658225"
    assert r["vol_label"] == "H. 1" and r["vol_sort"] == "1.1786"
    assert vd18_base(r["vd18"][0]) == "9079219X"


def test_first_volume_picks_lowest_volume_of_this_parent(monkeypatch):
    def rec(ppn, parent, q):
        return {"ppn": ppn, "parent_ppn": parent, "vol_sort": q, "vol_label": "", "vol_n": "", "title": "x"}
    found = [rec("3", "P", "2.1787"), rec("2", "P", "1.1786"), rec("9", "OTHER", "0"), rec("4", "P", "10")]
    monkeypatch.setattr(k10plus, "sru", lambda q, max_records=25: "")
    monkeypatch.setattr(k10plus, "parse", lambda xml: found)
    parent = {"ppn": "P", "title": "Brandenburgische Briefe welche der Geschichte"}
    assert k10plus.first_volume(parent)["ppn"] == "2"


def test_copy_key_unifies_urn_resolvers():
    a = "https://nbn-resolving.org/urn:nbn:de:bvb:12-bsb10460453-0"
    b = "https://mdz-nbn-resolving.de/urn:nbn:de:bvb:12-bsb10460453-0"
    assert copy_key(a) == copy_key(b)


def test_surname_and_title_words():
    assert surname("Consett, Matthew") == "Consett"
    assert surname("von Tréogate, Joseph Marie Loaisel") == "Tréogate"
    assert surname("Anonymous") == ""
    tw = title_words("Des Herrn Abts Nollet Vorlesungen über die Experimental-Naturlehre", "Nollet")
    assert "Herrn" not in tw and "Nollet" not in tw and "Vorlesungen" in tw


def test_years():
    assert year_range("1786-1788") == (1786, 1788)
    assert year_range("17XX-") is None
    assert year_ok("1786-1788", 1787) and year_ok("1789", 1788) and not year_ok("1791", 1788)
    assert not year_ok("2017", 1751)          # modern reprint


def test_title_sim_and_score():
    assert title_sim("Hebräische Grammatik", "Joh. Christian Steinersdorffs Hebräische Grammatik") >= 0.0
    assert title_sim("Der neue Französische Robinson oder", "Der neue Französische Robinson oder Geschichte") == 0.95
    rec = {"title": "Leonhard Eulers Einleitung in die Analysis des Unendlichen", "author": "Euler, Leonhard",
           "resp": "", "year": "1788"}
    assert score(rec, "Einleitung in die Analysis des Unendlichen", "Euler", 1788) >= 0.85
    assert score(rec, "Einleitung in die Analysis des Unendlichen", "Euler", 1800) < 0.85


def test_google_queries_use_possessive_author():
    qs = gb.queries_for("Cicero's Paradoxa und Traum des Scipio", "")
    assert qs[0].startswith("inauthor:Cicero") and "intitle:Paradoxa" in qs[0]
    assert any("intitle" not in q for q in qs)          # a plain-keyword fallback


def test_google_prefers_full_view_among_equal_matches():
    items = [{"id": "meta", "volumeInfo": {"title": "Baudelocque's Anleitung zur Entbindungskunst",
                                           "publishedDate": "1791"}, "accessInfo": {"viewability": "NO_PAGES"}},
             {"id": "scan", "volumeInfo": {"title": "Baudelocque's Anleitung zur Entbindungskunst",
                                           "publishedDate": "1791"}, "accessInfo": {"viewability": "ALL_PAGES"}}]
    s, it = gb.best_match("Baudelocque's Anleitung zur Entbindungskunst", 1791, items)
    assert it["id"] == "scan" and s >= 0.85


def test_parse_hab_facsimile():
    from resolver.survey import manifest_url, parse_facsimile
    assert manifest_url("http://diglib.hab.de/drucke/xb-7107-1s/start.htm?image=01105") == \
        "https://diglib.hab.de/drucke/xb-7107-1s/facsimile.xml"
    xml = ('<facsimile xmlns="http://www.tei-c.org/ns/1.0"><graphic xml:id="a" url="http://diglib.hab.de/drucke/x/00001.jpg"/>'
           '<graphic xml:id="b" url="http://diglib.hab.de/drucke/x/00002.jpg"/></facsimile>')
    pages = parse_facsimile(xml)
    assert [p["label"] for p in pages] == ["00001", "00002"] and pages[1]["image"].startswith("https://")


def test_mdz_search_hits_page_and_position(monkeypatch):
    import json as _json
    from resolver import survey_all
    base = "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb1/canvas/"
    resp = {"within": {"total": 2}, "resources": [
        {"on": base + "1#xywh=10,100,50,20", "resource": {"chars": "Vorrede"}},
        {"on": base + "5#xywh=10,900,50,20", "resource": {"chars": "Leser"}}]}
    monkeypatch.setattr(survey_all.net, "get_text", lambda url, cache=None, **kw: _json.dumps(resp))
    index = {base + "1": 0, base + "5": 4}
    hits, total = survey_all.mdz_search("bsb1", "Vorrede Leser", index, {base + "1": 1000.0, base + "5": 1000.0})
    assert total == 2 and [(h["page"], h["y_rel"], h["match"]) for h in hits] == [(0, 0.1, "Vorrede"), (4, 0.9, "Leser")]


def test_pick_one_copy_per_record_by_library_order():
    import pandas as pd
    from resolver.survey_all import pick
    c = pd.DataFrame({"record_id": ["a", "a", "b"], "url": ["u1", "u2", "u3"],
                      "provider": ["SBB Berlin", "BSB München (MDZ)", "SUB Göttingen"]})
    out = pick(c, ["BSB München (MDZ)", "SBB Berlin"])
    assert out.to_dict("records") == [{"record_id": "a", "url": "u2", "provider": "BSB München (MDZ)", "alt": []}]


def test_pick_takes_the_volume_of_the_records_year_else_the_first():
    import pandas as pd
    from resolver.survey_all import pick
    c = pd.DataFrame({"record_id": ["mk:x", "mk:x", "mk:x", "mk:y", "mk:y"], "url": ["v3", "v1", "v2", "w2", "w1"],
                      "provider": ["SBB Berlin"] * 5, "volume": ["3.1781", "1.1779", "2.1780", "Zweyter Theil",
                                                                "Erster Theil"],
                      "rec_year": ["1781", "1781", "1781", "1790", "1790"]})
    out = pick(c, ["SBB Berlin"]).set_index("record_id").url.to_dict()
    assert out == {"mk:x": "v3", "mk:y": "w1"}
