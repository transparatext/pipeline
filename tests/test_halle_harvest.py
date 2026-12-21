"""resolver.halle_harvest (D83): Halle's OAI METS parsed (VD numbers, the host work's, translators, structure types,
IIIF manifest), matched to our records, and reached without ever opening Halle's walled web pages."""
import pandas as pd
import pytest

from pipeline.detect import ocr_key
from resolver import halle_harvest as hh
from resolver import net, survey

HEAD = ('<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><ListRecords>')
METS = """<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:mods="http://www.loc.gov/mods/v3"
 xmlns:dv="http://dfg-viewer.de/" xmlns:xlink="http://www.w3.org/1999/xlink">
 <mets:dmdSec ID="md1"><mets:mdWrap MDTYPE="MODS"><mets:xmlData><mods:mods>
  <mods:name type="personal" valueURI="http://d-nb.info/gnd/118613723"><mods:role>
   <mods:roleTerm type="code" authority="marcrelator">aut</mods:roleTerm></mods:role>
   <mods:displayForm>Shakespeare, William</mods:displayForm></mods:name>
  <mods:name type="personal" valueURI="http://d-nb.info/gnd/118610813"><mods:role>
   <mods:roleTerm type="code" authority="marcrelator">trl</mods:roleTerm></mods:role>
   <mods:namePart type="family">Eschenburg</mods:namePart><mods:namePart type="given">Johann Joachim</mods:namePart>
  </mods:name>
  <mods:originInfo eventType="publication"><mods:place><mods:placeTerm type="text">Zürich</mods:placeTerm></mods:place>
   <mods:publisher>Orell</mods:publisher><mods:dateIssued keyDate="yes">1775</mods:dateIssued></mods:originInfo>
  <mods:originInfo eventType="digitization"><mods:dateCaptured>2019</mods:dateCaptured></mods:originInfo>
  <mods:language><mods:languageTerm type="code">ger</mods:languageTerm></mods:language>
  <mods:identifier type="vd18">9046513x</mods:identifier>
  <mods:identifier type="urn">urn:nbn:de:gbv:3:1-1</mods:identifier>
  <mods:relatedItem type="host"><mods:identifier type="vd18">11047569</mods:identifier>
   <mods:recordInfo><mods:recordIdentifier source="gvk-ppn">135841909</mods:recordIdentifier></mods:recordInfo>
  </mods:relatedItem>
  <mods:part type="host" order="2"><mods:detail type="volume"><mods:number>T. 2</mods:number></mods:detail></mods:part>
  <mods:recordInfo><mods:recordIdentifier source="gvk-ppn">163994811</mods:recordIdentifier></mods:recordInfo>
  <mods:titleInfo><mods:title>Schauspiele</mods:title></mods:titleInfo>
 </mods:mods></mets:xmlData></mets:mdWrap></mets:dmdSec>
 <mets:amdSec><mets:rightsMD><mets:mdWrap><mets:xmlData><dv:rights>
  <dv:license>https://creativecommons.org/publicdomain/mark/1.0/</dv:license></dv:rights></mets:xmlData></mets:mdWrap>
  </mets:rightsMD><mets:digiprovMD><mets:mdWrap><mets:xmlData><dv:links>
  <dv:iiif>https://opendata.uni-halle.de//json/iiif/1981185920/86744/abc/manifest</dv:iiif>
 </dv:links></mets:xmlData></mets:mdWrap></mets:digiprovMD></mets:amdSec>
 <mets:fileSec><mets:fileGrp USE="FULLTEXT"><mets:file ID="F2"><mets:FLocat xlink:href="https://x/2.xml"/></mets:file>
 </mets:fileGrp></mets:fileSec>
 <mets:structMap TYPE="PHYSICAL"><mets:div TYPE="physSequence"><mets:div ID="p1" TYPE="page"/>
  <mets:div ID="p2" TYPE="page"><mets:fptr FILEID="F2"/></mets:div></mets:div></mets:structMap>
 <mets:structMap TYPE="LOGICAL"><mets:div TYPE="multivolume_work">
  <mets:mptr xlink:href="https://opendata.uni-halle.de/oai/dd?verb=GetRecord&amp;metadataPrefix=mets&amp;identifier=oai:opendata.uni-halle.de:1981185920/86743"/>
  <mets:div ID="log1" DMDID="md1" TYPE="volume" LABEL="T. 2"><mets:div TYPE="title_page"/><mets:div TYPE="preface"/>
   <mets:div TYPE="section"/></mets:div></mets:div></mets:structMap>
</mets:mets>"""
PARENT = """<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:mods="http://www.loc.gov/mods/v3"
 xmlns:xlink="http://www.w3.org/1999/xlink"><mets:dmdSec ID="md0"><mets:mdWrap><mets:xmlData><mods:mods>
 <mods:identifier type="vd18">11047569</mods:identifier></mods:mods></mets:xmlData></mets:mdWrap></mets:dmdSec>
 <mets:structMap TYPE="LOGICAL"><mets:div DMDID="md0" TYPE="multivolume_work">
  <mets:div TYPE="volume"><mets:mptr xlink:href="https://opendata.uni-halle.de/oai/dd?verb=GetRecord&amp;metadataPrefix=mets&amp;identifier=oai:opendata.uni-halle.de:1981185920/86744"/></mets:div>
 </mets:div></mets:structMap></mets:mets>"""


def page(*records: str, token: str = "mets///digi_vd18/25") -> str:
    return (HEAD + "".join(records) + f'<resumptionToken completeListSize="48163" cursor="0">{token}'
            "</resumptionToken></ListRecords></OAI-PMH>")


def record(handle: str, mets: str = "", deleted: bool = False) -> str:
    st = ' status="deleted"' if deleted else ""
    return (f"<record><header{st}><identifier>oai:opendata.uni-halle.de:{handle}</identifier>"
            f"<datestamp>2026-03-04</datestamp><setSpec>digi_vd18</setSpec></header>"
            + (f"<metadata>{mets}</metadata>" if mets else "") + "</record>")


def test_parse_page_fields():
    rows, token, size, err = hh.parse_page(page(record("1981185920/86744", METS), record("1981185920/1", deleted=True)))
    assert (token, size, err) == ("mets///digi_vd18/25", 48163, "")
    r, mets = rows[0]
    assert r["status"] == "ok" and r["handle"] == "1981185920/86744" and r["host"] == "opendata.uni-halle.de"
    assert r["type"] == "volume" and r["parent"] == "1981185920/86743" and r["part"] == "T. 2"
    assert r["vd18"] == "9046513X" and r["host_vd"] == "11047569" and r["host_ppn"] == "135841909"
    assert r["ppn"] == "163994811" and r["year"] == "1775" and r["place"] == "Zürich" and r["lang"] == "ger"
    assert r["translators"] == "Eschenburg, Johann Joachim gnd:118610813"
    assert "Shakespeare, William [aut] gnd:118613723" in r["people"]
    assert r["n_pages"] == 2 and r["n_alto"] == 1 and r["log_types"] == "preface section title_page"
    assert r["iiif"] == "https://opendata.uni-halle.de/json/iiif/1981185920/86744/abc/manifest"   # doubled / dropped
    assert "mets" in mets and rows[1][0]["status"] == "deleted"


def test_last_page_and_oai_error():
    assert hh.parse_page(page(token=""))[1] == ""
    err = '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><error code="badResumptionToken"/></OAI-PMH>'
    assert hh.parse_page(err)[3] == "badResumptionToken"


def test_one_text_folder_per_book():
    """Halle's `//json` once put every book's pages into one folder (ocr_key reads the URL after `//`)."""
    a = hh.clean_url("https://opendata.uni-halle.de//json/iiif/1981185920/1/u/manifest")
    b = hh.clean_url("https://opendata.uni-halle.de//json/iiif/1981185920/2/v/manifest")
    assert ocr_key(a) != ocr_key(b) and a.startswith("https://opendata.uni-halle.de/json/")


def _records():
    rows = [hh.parse_page(page(record(h, m)))[0][0][0] for h, m in
            (("1981185920/86744", METS), ("1981185920/86743", PARENT))]
    return pd.DataFrame(rows).astype(str)


def test_match_volume_through_host_and_own_copy_first():
    ours = pd.DataFrame({"record_id": ["vd18:parent", "vd18:vol", "vd18:other"], "vd": ["11047569", "9046513X", "1"],
                         "ppn": ["", "", ""], "known_link": [False, True, False]})
    m = hh.match(_records(), ours, "vd18")
    got = dict(zip(m.record_id, zip(m.handle, m.matched_by)))
    assert got == {"vd18:parent": ("1981185920/86744", "host_vd"), "vd18:vol": ("1981185920/86744", "vd")}
    assert "1981185920/86743" not in set(m.handle)          # the parent has no pages: never a copy


def test_copies_replace_catalogue_links(tmp_path):
    pd.DataFrame([{"record_id": "vd18:parent", "host": "opendata.uni-halle.de", "handle": "1981185920/86744",
                   "url": "https://opendata.uni-halle.de/handle/1981185920/86744", "matched_by": "host_vd",
                   "part": "T. 2", "year": "1787", "iiif": "https://x/manifest"}]).to_csv(
        tmp_path / "halle_vd18_matches.csv", index=False)
    c = pd.DataFrame({"record_id": ["vd18:parent", "vd18:parent"], "provider": ["ULB Halle", "BSB München (MDZ)"],
                      "url": ["https://doi.org/10.25673/1", "https://mdz/1"], "volume": ["", ""],
                      "k10plus_ppn": ["", ""], "vd": ["11047569", "11047569"]})
    out = hh.with_halle(c, "vd18", tmp_path)
    halle = out[out.provider == "ULB Halle"]
    assert halle.url.tolist() == ["https://opendata.uni-halle.de/handle/1981185920/86744"]
    assert halle.volume.tolist() == ["T. 2 (1787)"] and halle.vd.tolist() == ["11047569"]
    assert len(out) == 2
    assert hh.with_halle(c, "vd18", tmp_path / "none").equals(c)       # no harvest yet: unchanged


def test_never_opens_halle_pages(monkeypatch):
    """A Halle link reaches the manifest through OAI only; a parent leads to its first volume (D21)."""
    asked = []
    oai = {"1981185920/86743": PARENT, "1981185920/86744": METS}

    def get_text(url, cache=None, **kw):
        asked.append(url)
        assert "/oai/dd?verb=GetRecord" in url, url
        return f'<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record><metadata>' \
               f'{oai[url.rsplit(":", 1)[1]]}</metadata></record></GetRecord></OAI-PMH>'

    monkeypatch.setattr(net, "get_text", get_text)
    monkeypatch.setattr(survey, "final_url", lambda u: pytest.fail(f"Halle page opened: {u}"))
    m = survey.manifest_url("https://opendata.uni-halle.de/handle/1981185920/86743")
    assert m == "https://opendata.uni-halle.de/json/iiif/1981185920/86744/abc/manifest"
    assert survey.mets_url("https://opendata.uni-halle.de//handle/1981185920/86744").endswith(
        "identifier=oai:opendata.uni-halle.de:1981185920/86744")
    assert all("/handle/" not in u for u in asked)


def test_bot_page_is_no_mets(monkeypatch, tmp_path):
    monkeypatch.setattr(hh, "CACHE", tmp_path)
    monkeypatch.setattr(net, "get_text", lambda url, cache=None, **kw: "<!doctype html><html>Anubis</html>")
    assert hh.record_mets("opendata.uni-halle.de", "1981185920/1") is None
    assert hh.manifest_for("https://opendata.uni-halle.de/handle/1981185920/1") is None


def test_halle_hosts_are_asked_slowly():
    assert net.base_pace("opendata.uni-halle.de") >= 1.5 and net.base_pace("opendata2.uni-halle.de") >= 1.5
    assert net.base_pace("api.digitale-sammlungen.de") == net.PAUSE


def test_set_pages_read_halle_alto_before_tesseract(tmp_path, monkeypatch):
    """A Halle page the survey did not read comes from Halle's own ALTO (OCR-D), not from our Tesseract (D83)."""
    from pipeline import ocr_pages
    from pipeline import tp_texts as tt
    monkeypatch.setattr(tt, "CACHE_OCR", tmp_path)
    monkeypatch.setattr(ocr_pages, "manifest_pages", lambda m: [{"image": "https://x/iiif/p", "ocr_url":
                                                                 "https://x/alto.xml", "ocr_format": "alto"}] * 5)
    monkeypatch.setattr(survey, "ocr_page", lambda url, fmt: ("Vorrede des Uebersetzers", None))
    monkeypatch.setattr(ocr_pages, "ocr_image_lines", lambda b: pytest.fail("Tesseract used"))
    c = tt.Copy("https://opendata.uni-halle.de/json/iiif/1981185920/1/u/manifest", n_pages=5)
    assert c.get(2) == "Vorrede des Uebersetzers" and c.fetched["library"] == 1
    assert (tmp_path / ocr_key(c.manifest) / "0002.txt").read_text(encoding="utf-8") == "Vorrede des Uebersetzers"
