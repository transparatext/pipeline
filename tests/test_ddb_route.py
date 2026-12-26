"""The generic survey's repairs (2026-12-14): the DDB's copy of a walled library's METS (survey.ddb_mets), and a host
that stays unreachable while others answer is skipped instead of retried every 5 minutes (net.HOST_DOWN_AFTER)."""
import time

import pytest
import requests

from resolver import net, survey

METS = """<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:mods="http://www.loc.gov/mods/v3">
<mods:identifier type="vd18">{vd}</mods:identifier><mods:identifier type="urn">{urn}</mods:identifier>
<mets:structMap TYPE="PHYSICAL"><mets:div TYPE="physSequence">{pages}</mets:div></mets:structMap></mets:mets>"""
PAGE = '<mets:div ID="phys{i}" TYPE="page" ORDER="{i}"/>'


def fake_ddb(monkeypatch, docs: dict[str, str]):
    """DDB index answering `docs` (id -> METS text) for any query."""
    import json
    def get(url, kind, cache=True):
        if url.startswith(survey.DDB_SEARCH):
            return json.dumps({"response": {"docs": [{"id": i} for i in docs]}})
        return next((x for i, x in docs.items() if i in url), None)
    monkeypatch.setattr(survey, "get", get)


def mets(vd, urn, n=3):
    return METS.format(vd=vd, urn=urn, pages="".join(PAGE.format(i=i) for i in range(n)))


def test_ddb_mets_needs_the_same_vd_number_and_the_same_copy(monkeypatch):
    copy = {"vd": "12070467", "url": "https://nbn-resolving.de/urn:nbn:de:hbz:061:1-560634"}
    fake_ddb(monkeypatch, {"BSB": mets("12070467", "urn:nbn:de:bvb:12-bsb10000001-1"),     # another library's copy
                           "OTHER": mets("12070468", "urn:nbn:de:hbz:061:1-560634"),       # another book
                           "HHU": mets("VD18 12070467", "urn:nbn:de:hbz:061:1-560634")})
    assert survey.ddb_mets(copy) == survey.DDB_RECORD.format(id="HHU")
    assert survey.is_mets(survey.ddb_mets(copy))
    fake_ddb(monkeypatch, {"BSB": mets("12070467", "urn:nbn:de:bvb:12-bsb10000001-1")})
    assert survey.ddb_mets(copy) is None
    assert survey.ddb_mets({**copy, "vd": ""}) is None


def test_ddb_mets_matches_a_ppn_with_its_check_digit_and_skips_a_parent_without_pages(monkeypatch):
    copy = {"vd": "13331396", "url": "https://resolver.sub.uni-hamburg.de/goobi/PPN1024708543"}
    fake_ddb(monkeypatch, {"PARENT": mets("13331396", "urn:nbn:de:gbv:18-5-PPN10247085439", n=0),
                           "HH": mets("VD18 13331396", "urn:nbn:de:gbv:18-5-PPN10247085439")})
    assert survey.ddb_mets(copy) == survey.DDB_RECORD.format(id="HH")
    fake_ddb(monkeypatch, {"HH": mets("13331396", "urn:nbn:de:gbv:18-5-PPN102470854399")})  # a longer PPN: not it
    assert survey.ddb_mets(copy) is None


def test_walled_libraries_go_to_the_ddb_first_and_never_open_their_pages(monkeypatch):
    copy = {"record_id": "vd18:x", "provider": "NRW (hbz)", "vd": "12070467",
            "url": "https://nbn-resolving.de/urn:nbn:de:hbz:061:1-560634"}
    fake_ddb(monkeypatch, {"HHU": mets("12070467", "urn:nbn:de:hbz:061:1-560634", n=5)})
    monkeypatch.setattr(survey, "manifest_url", lambda u: pytest.fail("the walled library was asked"))
    info, rows = survey.survey(copy)
    assert info["status"] == "ok" and info["n_pages"] == 5 and info["manifest"].startswith(survey.DDB_RECORD[:40])
    assert survey.survey({**copy, "url": ""})[0]["status"] == "no_url"


@pytest.fixture
def down(monkeypatch):
    monkeypatch.setattr(net, "HOST_DOWN_AFTER", 3)
    monkeypatch.setattr(net, "_log", lambda *_: None)
    for d in (net._net_fail, net._down_until):
        d.clear()
    net._last_answer[0] = 0.0
    yield
    for d in (net._net_fail, net._down_until):
        d.clear()


def test_a_dead_host_is_skipped_once_others_answer(down, monkeypatch):
    err = requests.ConnectionError("x")
    monkeypatch.setattr(net, "_sess", lambda: pytest.fail("no canary while others answer"))
    assert not net._host_down("dead.test", err)
    net._last_answer[0] = time.time() + 1          # another host answered after the first failure
    assert not net._host_down("dead.test", err)
    assert net._host_down("dead.test", err)
    assert net._down_until["dead.test"] > time.time() + net.HOST_DOWN_FOR - 5
    with pytest.raises(net.Busy):
        net.fetch("https://dead.test/a")


def test_without_other_answers_the_canary_decides_and_a_lost_network_keeps_waiting(down, monkeypatch):
    class S:
        def __init__(self, ok):
            self.ok = ok
        def head(self, url, timeout):
            if not self.ok:
                raise requests.ConnectionError("offline")
            return type("R", (), {"status_code": 200})()
    err = requests.ConnectionError("x")
    monkeypatch.setattr(net, "_sess", lambda: S(False))
    for _ in range(5):
        assert not net._host_down("h.test", err)      # the network itself is gone: wait, as before
    monkeypatch.setattr(net, "_sess", lambda: S(True))
    assert net._host_down("h.test", err)


def test_off_by_default(monkeypatch):
    monkeypatch.setattr(net, "HOST_DOWN_AFTER", None)
    assert not any(net._host_down("x.test", requests.ConnectionError()) for _ in range(10))


def test_generic_rule_reads_a_mets_link_off_the_page_and_bavarian_viewer_addresses(monkeypatch):
    wlb = ('<a href="https://digital.wlb-stuttgart.de/index.php?id=6&amp;tx_dlf%5Bid%5D=19244">x</a>'
           '<link href="https://digital.wlb-stuttgart.de/mets/urn:nbn:de:bsz:24-digibib-kxp17481518781.xml">')
    m = survey.generic_manifest("https://digital.wlb-stuttgart.de/index.php?id=6", lambda: wlb)
    assert m == "https://digital.wlb-stuttgart.de/mets/urn:nbn:de:bsz:24-digibib-kxp17481518781.xml"
    assert survey.is_mets(m)
    bvb = ("http://digital.bib-bvb.de:80/view/bvb_mets/viewer.0.6.5.jsp?folder_id=0&dvs=1~136&pid=4108629"
           "&locale=en&usePid1=true")
    page = ('return "http://digipool.bib-bvb.de/bvb/delivery/metadata/dtlmets?pid=4108629&mid="+desc_mid;\n'
            'case \'DFG\' : return "http://digipool.bib-bvb.de/bvb/DFGViewer/service.pl?svc=dfgviewer&partitiona=DE-824'
            '&pid=4108629";')
    monkeypatch.setattr(survey, "redirect_location", lambda u: pytest.fail(u))
    asked = []
    monkeypatch.setattr(survey, "get", lambda url, kind, cache=True: asked.append(url) or page)
    m = survey.generic_manifest(bvb, lambda: pytest.fail("never the viewer address: its dvs session expires"))
    assert asked == ["http://digital.bib-bvb.de/webclient/DeliveryManager?custom_att_2=simple_viewer&pid=4108629"]
    assert m == "http://digipool.bib-bvb.de/bvb/DFGViewer/dfgmets.pl?partitiona=DE-824&pid=4108629" and survey.is_mets(m)
    dfg = ('<a href="/show?set%5Bmets%5D=http%3A%2F%2Fdigipool.bib-bvb.de%2Fbvb%2FDFGViewer%2Fdfgmets.pl%3Fpartitiona'
           '%3DDE-824%26pid%3D4108629&amp;cHash=5" ')
    assert survey.DFG_VIEWER.search("https://dfg-viewer.de" + dfg[9:]) is not None
    monkeypatch.setattr(survey, "get", lambda url, kind, cache=True: "<html>no service</html>")
    assert survey.generic_manifest(bvb, lambda: "") is None    # never the dtlmets snippet
    assert not survey.is_mets("https://example.org/iiif/manifest.json")


def test_walled_hosts_found_by_the_laptop_probe_go_to_the_ddb_first():
    for u in ("https://digital.blb-karlsruhe.de/id/4527451", "https://nbn-resolving.de/urn:nbn:de:hbz:6:1-31763",
              "https://digital.dombibliothek-koeln.de/ddbkhd/content/titleinfo/722818",
              "https://nbn-resolving.de/urn:nbn:de:hbz:061:1-17010"):
        assert survey.DDB_FIRST.search(u), u
    assert not survey.DDB_FIRST.search("https://nbn-resolving.de/urn:nbn:de:hbz:62:1-1")   # not Münster's hbz:6


def test_the_survey_pilot_stops_when_most_books_fail(tmp_path, monkeypatch):
    from resolver import survey_all
    monkeypatch.setattr(survey_all, "log", lambda *_: None)
    gate = survey_all.Pilot(10, tmp_path, False)
    gate.total = 100
    for i in range(10):
        gate.add({"record_id": f"r{i}", "provider": "other", "status": "error: Busy" if i < 7 else "ok"})
    assert gate.stop.is_set() and "FAIL" in (tmp_path / "pilot.md").read_text(encoding="utf-8")
    ok = survey_all.Pilot(10, tmp_path / "b", False)
    for i in range(12):
        ok.add({"record_id": f"r{i}", "provider": "other", "status": "ok" if i % 2 else "no_manifest_rule"})
    assert not ok.stop.is_set()
    retry = survey_all.Pilot(10, tmp_path / "c", False, retry=True)     # a retry pass: errors expected, only warn
    for i in range(10):
        retry.add({"record_id": f"r{i}", "provider": "other", "status": "error: HTTPError 403" if i < 7 else "ok"})
    assert not retry.stop.is_set()


def test_images_and_raw_ocr_are_kept_and_read_back(monkeypatch):
    """D75 (David, 2026-12-14, "Go maximalist"): a page image and an ALTO/hOCR answer are fetched once, then read
    from the cache; an error page served with 200 is never kept as an image."""
    calls = []

    class R:
        def __init__(self, content, ctype):
            self.content, self.headers = content, {"Content-Type": ctype}
    answers = {"https://x/img": R(b"\xff\xd8\xffjpeg", "image/jpeg"), "https://x/err": R(b"<html>oops", "text/html")}
    monkeypatch.setattr(net, "fetch", lambda url, **kw: calls.append(url) or answers.get(url))
    assert net.get_bytes("https://x/img") == b"\xff\xd8\xffjpeg"
    assert net.get_bytes("https://x/img") == b"\xff\xd8\xffjpeg" and calls.count("https://x/img") == 1
    net.get_bytes("https://x/err")
    net.get_bytes("https://x/err")
    assert calls.count("https://x/err") == 2                     # not kept: asked again
    monkeypatch.setattr(net, "fetch", lambda url, **kw: calls.append(url) or type(
        "T", (), {"content": "<alto>Vorrede</alto>".encode(), "headers": {}})())
    assert net.get_raw("https://x/alto", "ocr_raw") == "<alto>Vorrede</alto>"
    assert net.get_raw("https://x/alto", "ocr_raw") == "<alto>Vorrede</alto>" and calls.count("https://x/alto") == 1
    assert net.raw_path("https://x/alto", "ocr_raw").with_name(
        net.raw_path("https://x/alto", "ocr_raw").name + ".gz").exists()                       # gzipped


def test_a_mets_with_junk_after_it_is_read_and_an_html_page_is_not_mets(monkeypatch):
    good = mets("12070467", "urn:x", n=4)
    pages, _ = survey.parse_mets_pages('<?xml version="1.0"?>\n' + good + "\n<br/>\n      <junk>")   # digipool
    assert len(pages) == 4
    with pytest.raises(survey.NotMets):
        survey.parse_mets_pages("<!DOCTYPE html>\n<html><body><p>viewer</body></html>")
    with pytest.raises(survey.NotMets):
        survey.parse_mets_pages("<mets><div></mets>")                                  # tudigit: mismatched tag
    assert survey.mets_types("<html>x</html>") == {}
    monkeypatch.setattr(survey, "manifest_url", lambda u: "https://tudigit.example/mets/Gue-662.xml")
    monkeypatch.setattr(survey, "get", lambda url, kind, cache=True: "<!DOCTYPE html><html></html>")
    info, rows = survey.survey({"record_id": "r", "url": "https://tudigit.example/show/Gue-662", "provider": "other"})
    assert info["status"] == "not_mets" and rows == []


def test_a_bar_between_links_is_no_url_and_a_manifest_without_sequence_has_no_pages(monkeypatch):
    seen = []
    monkeypatch.setattr(survey, "manifest_url", lambda u: seen.append(u))
    info, _ = survey.survey({"record_id": "r", "url": "|", "provider": "other", "alt": ["https://a.example/x"]})
    assert seen == ["https://a.example/x"]
    assert survey.survey({"record_id": "r", "url": "|", "provider": "other"})[0]["status"] == "no_url"
    assert survey.parse_manifest({"sequences": []}) == ([], [])


def test_vd17_copies_drop_the_bar(monkeypatch, tmp_path):
    import pandas as pd
    from resolver import survey_all
    pd.DataFrame({"record_id": ["vd17:1:1A"], "source": ["VD17"],
                  "digitized_urls": ["http://a.example/1 | https://b.example/2"]}).to_csv(tmp_path / "records_vd.csv")
    monkeypatch.setattr(survey_all, "INTERIM", tmp_path)
    assert survey_all.copies_vd17().url.tolist() == ["https://a.example/1", "https://b.example/2"]


def test_a_dfg_viewer_link_gives_its_mets_and_a_bavarian_snippet_falls_back_to_the_ddb(monkeypatch):
    page = ('<a href="http://dfg-viewer.de/show/?tx_dlf[id]=https://tudigit.ulb.tu-darmstadt.de/mets/Gue-662.xml">'
            '<a href="https://dfg-viewer.de/show?tx_dlf%5Bid%5D=https%3A%2F%2Fx.example%2Fmets%2F1.xml&amp;p=2">')
    assert survey.generic_manifest("https://tudigit.ulb.tu-darmstadt.de/show/Gue-662", lambda: page) == \
        "https://tudigit.ulb.tu-darmstadt.de/mets/Gue-662.xml"
    assert survey.generic_manifest("https://y.example/z", lambda: page.split("<a", 2)[2]) == \
        "https://x.example/mets/1.xml"
    snippet = '<div class="bibLabel">\n<span lang="de">Titel</span>\n</div><div></div>'
    with pytest.raises(survey.NotMets):
        survey.parse_mets_pages(snippet)
    dtl = "http://digipool.bib-bvb.de/bvb/delivery/metadata/dtlmets?pid=4108629"
    monkeypatch.setattr(survey, "manifest_url", lambda u: dtl)
    ddb = mets("824:724065Y", "urn:nbn:de:bvb:824-dtl-0000145771", n=5)
    monkeypatch.setattr(survey, "_ddb", lambda c: (survey.DDB_RECORD.format(id="E"), ddb))
    monkeypatch.setattr(survey, "get", lambda url, kind, cache=True: snippet if url == dtl else None)
    monkeypatch.setattr(survey, "ocr_page", lambda *a: ("", None))
    copy = {"record_id": "r", "url": "https://nbn-resolving.org/urn:nbn:de:bvb:824-dtl-0000145771",
            "provider": "other", "vd": "824:724065Y"}
    info, _ = survey.survey(copy)
    assert info["status"] == "ok" and info["n_pages"] == 5 and "deutsche-digitale" in info["manifest"]
    monkeypatch.setattr(survey, "_ddb", lambda c: (None, None))
    assert survey.survey(copy)[0]["status"] == "not_mets"
