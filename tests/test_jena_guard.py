"""ThULB Jena (resolver.net GUARDED, resolver.survey METS rule): the librarian's rules must hold without a network —
a proof-of-work challenge is never parsed as content, a negative reputation pauses the host, a book ends with a rest,
and the METS reader finds pages, ALTO links and sections."""
import time

import pytest

from resolver import net, survey

JENA = "collections.thulb.uni-jena.de"


class Resp:
    def __init__(self, url, status=200, headers=None, history=(), text="ok"):
        self.url, self.status_code, self.headers = url, status, headers or {}
        self.history, self.content = list(history), text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture
def quiet(monkeypatch):
    logs = []
    monkeypatch.setattr(net, "_log", logs.append)
    monkeypatch.setattr(net, "_pace", lambda url: None)
    for d in (net._blocked_until, net._count, net._challenges, net._reputation):
        d.pop(JENA, None)
    net._closed.discard(JENA)
    if hasattr(net._session, "guarded"):
        net._session.guarded.clear()
    return logs


def _serve(monkeypatch, answers):
    calls = []

    class S:
        def get(self, url, **kw):
            calls.append(url)
            return answers.pop(0)
    monkeypatch.setattr(net, "_sess", lambda: S())
    return calls


def test_challenge_pauses_and_retries_never_returns_the_challenge(quiet, monkeypatch):
    url = f"https://{JENA}/resolve/urn/urn:nbn:de:urmel-x"
    redirect = Resp(url, 302, {"X-Reputation": "WARN (-200.21)", "Location": "/rep-pow-challenge?redirect_uri=x"})
    challenge = Resp(f"https://{JENA}/rep-pow-challenge?redirect_uri=x", 200, history=[redirect], text="<html>pow")
    good = Resp(f"https://{JENA}/receive/obj?&derivate=HisBest_derivate_1", 200, {"X-Reputation": "OK (3.5)"})
    calls = _serve(monkeypatch, [challenge, good])
    r = net.fetch(url)
    assert r is good and len(calls) == 2
    assert any("proof-of-work challenge (1 in a row)" in m for m in quiet)
    assert net._blocked_until[JENA] > time.time() + 100          # paused ≥ 2 min before the retry
    assert net.reputation(JENA) == ("OK", 3.5) and JENA not in net._challenges


def test_too_many_challenges_raise_busy(quiet, monkeypatch):
    url = f"https://{JENA}/x"
    ch = [Resp(f"https://{JENA}/rep-pow-challenge?r=x", 200) for _ in range(net.MAX_CHALLENGES + 1)]
    _serve(monkeypatch, ch)
    with pytest.raises(net.Busy):
        net.fetch(url)
    calls = _serve(monkeypatch, [Resp(f"https://{JENA}/y", 200)])
    with pytest.raises(net.Busy, match="closed for this run"):        # no more knocking in this run
        net.fetch(f"https://{JENA}/y")
    assert calls == []
    net._closed.discard(JENA)


def test_negative_reputation_pauses_and_count_triggers_rest(quiet, monkeypatch):
    _serve(monkeypatch, [Resp(f"https://{JENA}/a", 200, {"X-Reputation": "OK (-0.5)"})])
    net.fetch(f"https://{JENA}/a")
    assert net._blocked_until[JENA] > time.time() + 100 and any("reputation OK (-0.5)" in m for m in quiet)
    net._blocked_until.pop(JENA)
    monkeypatch.setitem(net.GUARDED, JENA, {**net.GUARDED[JENA], "rest_every": 3})
    _serve(monkeypatch, [Resp(f"https://{JENA}/b{i}", 200, {"X-Reputation": "OK (1)"}) for i in range(3)])
    for i in range(3):
        net.fetch(f"https://{JENA}/b{i}")
    assert net._blocked_until[JENA] > time.time() + 100 and net._count[JENA] == 0


def test_rest_after_work_only_for_guarded_hosts_used(quiet, monkeypatch):
    _serve(monkeypatch, [Resp("https://example.org/x", 200)])
    net.fetch("https://example.org/x")
    net.rest_after_work()
    assert JENA not in net._blocked_until and "example.org" not in net._blocked_until
    _serve(monkeypatch, [Resp(f"https://{JENA}/y", 200, {"X-Reputation": "OK (2)"})])
    net.fetch(f"https://{JENA}/y")
    net.rest_after_work()
    assert net._blocked_until[JENA] - time.time() > 100


METS = """<?xml version="1.0" encoding="UTF-8"?>
<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:xlink="http://www.w3.org/1999/xlink">
 <mets:fileSec>
  <mets:fileGrp USE="DEFAULT">
   <mets:file ID="img1"><mets:FLocat xlink:href="https://j/img/1.jpg"/></mets:file>
   <mets:file ID="img2"><mets:FLocat xlink:href="https://j/img/2.jpg"/></mets:file>
   <mets:file ID="img3"><mets:FLocat xlink:href="https://j/img/3.jpg"/></mets:file>
  </mets:fileGrp>
  <mets:fileGrp USE="FULLTEXT">
   <mets:file ID="alto2"><mets:FLocat xlink:href="https://j/alto/2.xml"/></mets:file>
   <mets:file ID="alto3"><mets:FLocat xlink:href="https://j/alto/3.xml"/></mets:file>
  </mets:fileGrp>
 </mets:fileSec>
 <mets:structMap TYPE="LOGICAL">
  <mets:div ID="log0" TYPE="monograph" LABEL="Das Werk">
   <mets:div ID="log1" TYPE="title_page" LABEL="Titelblatt"/>
   <mets:div ID="log2" TYPE="preface" LABEL="Vorrede des Uebersetzers"/>
  </mets:div>
 </mets:structMap>
 <mets:structMap TYPE="PHYSICAL">
  <mets:div ID="phys0" TYPE="physSequence">
   <mets:div ID="p1" TYPE="page" ORDER="1" ORDERLABEL="[I]"><mets:fptr FILEID="img1"/></mets:div>
   <mets:div ID="p2" TYPE="page" ORDER="2" ORDERLABEL="[II]"><mets:fptr FILEID="img2"/><mets:fptr FILEID="alto2"/></mets:div>
   <mets:div ID="p3" TYPE="page" ORDER="3" ORDERLABEL="[III]"><mets:fptr FILEID="img3"/><mets:fptr FILEID="alto3"/></mets:div>
  </mets:div>
 </mets:structMap>
 <mets:structLink>
  <mets:smLink xlink:from="log0" xlink:to="p1"/>
  <mets:smLink xlink:from="log1" xlink:to="p1"/>
  <mets:smLink xlink:from="log2" xlink:to="p2"/>
  <mets:smLink xlink:from="log2" xlink:to="p3"/>
 </mets:structLink>
</mets:mets>"""


def test_parse_mets_pages_ocr_and_sections():
    pages, toc = survey.parse_mets_pages(METS)
    assert [p["label"] for p in pages] == ["[I]", "[II]", "[III]"]
    assert [p["ocr_url"] for p in pages] == ["", "https://j/alto/2.xml", "https://j/alto/3.xml"]
    assert pages[0]["image"] == "https://j/img/1.jpg" and pages[1]["ocr_format"] == "alto"
    assert toc == [{"label": "Titelblatt", "pages": [0]}, {"label": "Vorrede des Uebersetzers", "pages": [1, 2]}]
    assert survey.mets_types(METS) == {0: "title_page", 1: "preface", 2: "preface"}
    swapped = METS.replace('ID="log2" TYPE="preface"', 'TYPE="preface" ID="log2"').replace(
        'ID="p2" TYPE="page"', 'TYPE="page" ID="p2"')                     # attribute order as some libraries write it
    assert survey.mets_types(swapped) == {0: "title_page", 1: "preface", 2: "preface"}


def test_jena_rule_resolves_via_nbn_and_takes_the_derivates_mets(monkeypatch):
    seen = []
    monkeypatch.setattr(survey, "final_url", lambda u: seen.append(u) or
                        f"https://{JENA}/receive/HisBest_cbu_00033435?derivate=HisBest_derivate_00019264")
    u = survey.manifest_url("https://nbn-resolving.org/urn:nbn:de:urmel-3574b1e6-4fee-4b98-89a6-e57d9fbfc5891")
    assert seen == ["https://nbn-resolving.org/urn:nbn:de:urmel-3574b1e6-4fee-4b98-89a6-e57d9fbfc5891"]
    assert u == f"https://{JENA}/servlets/MCRMETSServlet/HisBest_derivate_00019264?XSL.Style=dfg"


def test_final_url_ignores_and_never_caches_a_challenge(tmp_path, monkeypatch):
    monkeypatch.setattr(survey, "CACHE", tmp_path)
    url = "https://nbn-resolving.org/urn:nbn:de:urmel-x"
    import hashlib
    path = tmp_path / "redirects" / hashlib.sha256(url.encode()).hexdigest()[:24]
    path.parent.mkdir(parents=True)
    path.write_text(f"https://{JENA}/rep-pow-challenge?redirect_uri=%2freceive%2fx", encoding="utf-8")     # left by a pre-D40 run
    good = f"https://{JENA}/receive/obj?derivate=HisBest_derivate_1"
    monkeypatch.setattr(survey.net, "fetch", lambda u: Resp(good))
    assert survey.final_url(url) == good and path.read_text(encoding="utf-8") == good


DFG = ("https://dfg-viewer.de/show/?tx_dlf[id]=https%3A%2F%2Fcollections.thulb.uni-jena.de%2Fservlets%2FMCRMETSServlet"
       "%2FHisBest_derivate_00022897%3FXSL.Style%3Ddfg&set[image]=1")


def test_dfg_urn_names_the_mets_without_asking_jena(monkeypatch):
    seen = []
    monkeypatch.setattr(survey, "redirect_location", lambda u: seen.append(u) or DFG)
    monkeypatch.setattr(survey, "final_url", lambda u: pytest.fail("no request needed"))
    u = survey.manifest_url("https://nbn-resolving.org/urn:nbn:de:urmel-dfg-32781f1a-be12-4cd6-a045-0aed27f02b1a58")
    assert seen == ["https://nbn-resolving.org/urn:nbn:de:urmel-dfg-32781f1a-be12-4cd6-a045-0aed27f02b1a58"]
    assert u == f"https://{JENA}/servlets/MCRMETSServlet/HisBest_derivate_00022897?XSL.Style=dfg"
    monkeypatch.setattr(survey, "redirect_location", lambda u: "")               # unknown at nbn-resolving
    assert survey.manifest_url("https://nbn-resolving.org/urn:nbn:de:urmel-dfg-x1") is None


def test_plain_urn_keeps_the_host_dhb_and_unknown_urns_cost_nothing_more(monkeypatch):
    monkeypatch.setattr(survey, "final_url", lambda u:
                        "https://dhb.thulb.uni-jena.de/receive/ufb_cbu_00008616?&derivate=ufb_derivate_00007866")
    assert survey.manifest_url("https://nbn-resolving.org/urn:nbn:de:urmel-abc1") == \
        "https://dhb.thulb.uni-jena.de/servlets/MCRMETSServlet/ufb_derivate_00007866?XSL.Style=dfg"
    monkeypatch.setattr(survey, "final_url", lambda u: u)                        # nbn-resolving: 404
    monkeypatch.setattr(survey, "get", lambda *a, **k: pytest.fail("nothing to ask"))
    assert survey.manifest_url("https://nbn-resolving.org/urn:nbn:de:urmel-abc1") is None
    assert "dhb.thulb.uni-jena.de" in net.GUARDED


def test_pick_prefers_the_dfg_urn_and_keeps_the_other_link():
    from resolver.survey_all import pick
    import pandas as pd
    c = pd.DataFrame([{"record_id": "r1", "provider": "ThULB Jena", "url": "https://nbn-resolving.org/urn:nbn:de:urmel-a1"},
                      {"record_id": "r1", "provider": "ThULB Jena",
                       "url": "https://nbn-resolving.org/urn:nbn:de:urmel-dfg-a12"},
                      {"record_id": "r2", "provider": "ThULB Jena", "url": "https://nbn-resolving.org/urn:nbn:de:urmel-b2"}])
    got = pick(c, ["ThULB Jena"]).set_index("record_id")
    assert got.loc["r1", "url"].endswith("urmel-dfg-a12") and got.loc["r1", "alt"] == [c.url[0]]
    assert got.loc["r2", "alt"] == []


def test_survey_falls_back_to_the_other_link(monkeypatch):
    rules = {"u1": None, "u2": "https://j/servlets/MCRMETSServlet/d?XSL.Style=dfg"}
    monkeypatch.setattr(survey, "manifest_url", lambda u: rules[u])
    monkeypatch.setattr(survey, "get", lambda url, kind, cache=True: METS if kind == "iiif" else None)
    info, rows = survey.survey({"record_id": "r", "url": "u1", "alt": ["u2"], "provider": "ThULB Jena"})
    assert info["status"] == "ok" and info["manifest"] == rules["u2"] and info["n_pages"] == 3


def test_fetch_without_following_returns_the_redirect(quiet, monkeypatch):
    calls = _serve(monkeypatch, [Resp("https://nbn-resolving.org/x", 307, {"Location": DFG})])
    r = net.fetch("https://nbn-resolving.org/x", follow=False)
    assert r.status_code == 307 and r.headers["Location"] == DFG and len(calls) == 1
