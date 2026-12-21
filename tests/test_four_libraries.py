"""D85: routes for WLB Stuttgart, LB Oldenburg, the Deutsches Museum and UB Tübingen. Each must reach a book's METS or
manifest without the address a generic resolution would open (Oldenburg's walled pages; http redirects), keep one
page-text folder per book, and read the METS forms these libraries write (no `.xml`, OAI envelopes, volumes, GBS)."""
import pytest

from pipeline import ocr_pages
from pipeline.detect import ocr_key
from resolver import oldenburg_oai as ol
from resolver import survey

OAI_DC = """<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
 xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" xmlns:dc="http://purl.org/dc/elements/1.1/"><ListRecords>
<record><header><identifier>oai:digital.lb-oldenburg.de/vd18:436104</identifier><setSpec>lbolvd18</setSpec>
<setSpec>fulltome</setSpec></header><metadata><oai_dc:dc><dc:title>Catalogus / Tomus 1</dc:title><dc:date>1744</dc:date>
<dc:identifier>gbv:162240147</dc:identifier><dc:identifier>urn:nbn:de:gbv:45:1-7983</dc:identifier>
<dc:relation>vignette : https://digital.lb-oldenburg.de/titlepage/urn/urn:nbn:de:gbv:45:1-7983/128</dc:relation>
<dc:relation>10871187</dc:relation></oai_dc:dc></metadata></record>
<record><header><identifier>oai:digital.lb-oldenburg.de/vd18:437472</identifier><setSpec>lbolvd18</setSpec>
<setSpec>multivolumework</setSpec></header><metadata><oai_dc:dc><dc:title>Catalogus</dc:title>
<dc:identifier>vd18:10871187</dc:identifier><dc:identifier>urn:nbn:de:gbv:45:1-8006</dc:identifier></oai_dc:dc>
</metadata></record>
<resumptionToken completeListSize="973">0xabc-cursor%3D10</resumptionToken></ListRecords></OAI-PMH>"""

PARENT = """<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record><metadata>
<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:xlink="http://www.w3.org/1999/xlink">
<mets:structMap TYPE="LOGICAL"><mets:div TYPE="multivolume_work" ID="log1">
 <mets:div TYPE="volume" ORDER="2" ID="log3"><mets:mptr LOCTYPE="URL"
  xlink:href="https://digital.lb-oldenburg.de/oai/?verb=GetRecord&amp;metadataPrefix=mets&amp;identifier=436814"/></mets:div>
 <mets:div TYPE="volume" ORDER="1" ID="log2"><mets:mptr LOCTYPE="URL"
  xlink:href="https://digital.lb-oldenburg.de/oai/?verb=GetRecord&amp;metadataPrefix=mets&amp;identifier=436104"/></mets:div>
</mets:div></mets:structMap></mets:mets></metadata></record></GetRecord></OAI-PMH>"""

VOLUME = """<mets:mets xmlns:mets="http://www.loc.gov/METS/" xmlns:xlink="http://www.w3.org/1999/xlink">
<mets:fileSec><mets:fileGrp USE="DEFAULT"><mets:file ID="IMG1"><mets:FLocat
 xlink:href="https://digital.wlb-stuttgart.de/content/urn/jpg/default/00000001.jpg"/></mets:file></mets:fileGrp></mets:fileSec>
<mets:structMap TYPE="LOGICAL"><mets:div TYPE="multivolume_work" ID="log0"><mets:mptr
 xlink:href="https://digital.wlb-stuttgart.de/mets/urn:nbn:de:bsz:24-digibib-parent1"/>
 <mets:div TYPE="volume" ID="log1"/></mets:div></mets:structMap>
<mets:structMap TYPE="PHYSICAL"><mets:div TYPE="physSequence"><mets:div TYPE="page" ID="p1">
 <mets:fptr FILEID="IMG1"/></mets:div></mets:div></mets:structMap></mets:mets>"""

GBS = """<METS:mets xmlns:METS="http://www.loc.gov/METS/" xmlns:xlink="http://www.w3.org/1999/xlink" PROFILE="gbs">
<METS:fileSec><METS:fileGrp USE="MAX">
 <METS:file ID="I1"><METS:FLocat xlink:href="https://media.deutsches-museum.de/id/057002468050_00000001"/></METS:file>
 <METS:file ID="I2"><METS:FLocat xlink:href="https://media.deutsches-museum.de/id/057002468050_00000002"/></METS:file>
</METS:fileGrp><METS:fileGrp USE="OCR">
 <METS:file ID="T1"><METS:FLocat xlink:href="00000001.txt"/></METS:file>
 <METS:file ID="T2"><METS:FLocat xlink:href="00000002.txt"/></METS:file></METS:fileGrp></METS:fileSec>
<METS:structMap TYPE="PHYSICAL"><METS:div TYPE="physSequence">
 <METS:div TYPE="page" ORDER="1" ADMID="FRONT_COVER IMAGE_ON_PAGE" ID="phys_1"><METS:fptr FILEID="I1"/>
  <METS:fptr FILEID="T1"/></METS:div>
 <METS:div TYPE="page" ORDER="2" ADMID="TITLE IMAGE_ON_PAGE" ID="phys_2"><METS:fptr FILEID="I2"/>
  <METS:fptr FILEID="T2"/></METS:div>
</METS:div></METS:structMap></METS:mets>"""


def test_oldenburg_oai_dc_page():
    rows, token, size, err = ol.parse_page(OAI_DC, "vd18")
    assert (token, size, err) == ("0xabc-cursor%3D10", 973, "")
    vol, work = rows
    assert (vol["id"], vol["urn"], vol["ppn"], vol["kind"], vol["parent_vd18"]) == (
        "436104", "urn:nbn:de:gbv:45:1-7983", "162240147", "fulltome", "10871187")
    assert (work["vd18"], work["kind"], work["parent_vd18"]) == ("10871187", "multivolumework", "")


def test_oldenburg_one_text_folder_per_book():
    # 7-digit record numbers (the main collection): the folder name is cut at 80 characters, so the number goes first
    assert ocr_key(ol.record_url("2534876")) != ocr_key(ol.record_url("2534877"))
    child = "https://digital.lb-oldenburg.de/oai/?verb=GetRecord&metadataPrefix=mets&identifier=2534877"
    assert ol.normalize(child) == ol.record_url("2534877")
    assert ol.normalize("https://digital.lb-oldenburg.de/vd18/oai/?verb=GetRecord&metadataPrefix=mets"
                        "&identifier=oai:digital.lb-oldenburg.de/vd18:427856") == ol.record_url("427856")


def test_oldenburg_never_opens_its_pages(monkeypatch):
    monkeypatch.setattr(survey, "final_url", lambda u: pytest.fail(f"Oldenburg page opened: {u}"))
    monkeypatch.setattr(survey, "get", lambda u, k: pytest.fail(f"fetched {u}"))
    monkeypatch.setattr(ol, "_by_urn", lambda: {"urn:nbn:de:gbv:45:1-7675": "427856"})
    m = survey.manifest_url("https://nbn-resolving.de/urn:nbn:de:gbv:45:1-7675")
    assert m == ol.record_url("427856") and survey.is_mets(m)
    assert survey.manifest_url("https://nbn-resolving.de/urn:nbn:de:gbv:45:1-99999") is None   # not harvested
    assert survey.manifest_url("https://digital.lb-oldenburg.de/vd18/content/titleinfo/684902") == ol.record_url("684902")


def test_volumes_of_a_work_in_order_and_not_the_way_up():
    assert survey.mets_children(PARENT) == [ol.record_url("436104"), ol.record_url("436814")]
    assert survey.mets_children(VOLUME) == []           # a volume's pointer up to its work is no volume
    pages, _ = survey.parse_mets_pages(VOLUME)
    assert len(pages) == 1 and survey.parse_mets_pages(PARENT)[0] == []     # the OAI envelope is read through


def test_wlb_mets_link_without_xml(monkeypatch):
    page = '<a href="https://digital.wlb-stuttgart.de/mets/urn:nbn:de:bsz:24-digibib-kxp17864789781">METS</a>'
    seen = []
    monkeypatch.setattr(survey, "final_url", lambda u: seen.append(u) or
                        "https://digital.wlb-stuttgart.de/index.php?id=6&tx_dlf%5Bid%5D=101777")
    monkeypatch.setattr(survey, "get", lambda u, k: page)
    m = survey.manifest_url("https://digital.wlb-stuttgart.de/purl/kxp1786478978")
    assert m == "https://digital.wlb-stuttgart.de/mets/urn:nbn:de:bsz:24-digibib-kxp17864789781"
    assert survey.is_mets(m) and survey.is_mets(m + ".xml")
    assert seen == ["https://digital.wlb-stuttgart.de/resolve?docid=kxp1786478978"]   # https, not the http hop


def test_deutsches_museum_page_names_the_mets(monkeypatch):
    asked = []
    monkeypatch.setattr(survey, "final_url", lambda u: pytest.fail(f"redirect followed: {u}"))
    monkeypatch.setattr(survey, "get", lambda u, k: asked.append(u) or
                        '<a class="x" href="/xml/metsmods/DMM_057002468050.xml">METS</a>')
    m = survey.manifest_url("https://digital.deutsches-museum.de/item/BV009119265/")
    assert m == "https://digital.deutsches-museum.de/xml/metsmods/DMM_057002468050.xml" and survey.is_mets(m)
    assert asked == ["https://digital.deutsches-museum.de/de/digital-catalogue/library-object/BV009119265/"]


def test_gbs_mets_relative_ocr_ignored_title_page_kept():
    pages, _ = survey.parse_mets_pages(GBS)
    assert [p["ocr_url"] for p in pages] == ["", ""]         # `00000001.txt`: not a text we can fetch -> own OCR
    assert pages[1]["image"] == "https://media.deutsches-museum.de/id/057002468050_00000002"
    assert survey.mets_types(GBS) == {1: "title_page"}
    m = "https://digital.deutsches-museum.de/xml/metsmods/DMM_057002468050.xml"
    assert ocr_pages.image_url(m, pages[1]) == pages[1]["image"] + f"/full/{ocr_pages.WIDTH},/0/default.jpg"


def test_tuebingen_manifest_without_opening_a_page(monkeypatch):
    monkeypatch.setattr(survey, "final_url", lambda u: pytest.fail(f"page opened: {u}"))
    assert survey.manifest_url("https://opendigi.ub.uni-tuebingen.de/opendigi/Eg674") == \
        "https://opendigi.ub.uni-tuebingen.de/opendigi/Eg674/manifest"
    assert survey.four_libraries("https://opendigi.ub.uni-tuebingen.de/opendigi/image/Eg674/x.jp2") is None


def test_urn_details_page_names_the_library(monkeypatch):
    monkeypatch.setattr(survey, "final_url", lambda u: pytest.fail(f"redirect followed: {u}"))
    monkeypatch.setattr(survey, "get", lambda u, k: '<a href="https://opendigi.ub.uni-tuebingen.de/opendigi/Ge553_qt-3">')
    assert survey.manifest_url("https://nbn-resolving.org/urn:nbn:de:bsz:21-dt-132113") == \
        "https://opendigi.ub.uni-tuebingen.de/opendigi/Ge553_qt-3/manifest"
