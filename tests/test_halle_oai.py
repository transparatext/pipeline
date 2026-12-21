"""resolver.halle_oai: parse an xoai record (metadata, GND numbers, bundles); VD numbers checked; challenge pages
are never parsed."""
from resolver import halle_oai
from resolver.halle_oai import parse_xoai, vd_matches

XML = """<?xml version="1.0" encoding="UTF-8"?><OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record>
<metadata><metadata xmlns="http://www.lyncode.com/xoai">
<element name="dc">
 <element name="contributor">
  <element name="author"><element name="none"><field name="value">Shakespeare, William</field>
   <field name="authority">gnd/118613723</field><field name="confidence">600</field></element></element>
  <element name="translator"><element name="none"><field name="value">Schröder, Friedrich Ludwig</field>
   <field name="authority">gnd/118610813</field></element></element></element>
 <element name="date"><element name="issued"><element name="none"><field name="value">1777</field></element></element></element>
 <element name="identifier"><element name="vd"><element name="none"><field name="value">vd18 11829389</field></element></element></element>
 <element name="title"><element name="none"><field name="value">Hamlet, Prinz von Dännemark</field></element></element>
</element>
<element name="bundles">
 <element name="bundle"><field name="name">MAX_IMAGE</field><element name="bitstreams">
  <element name="bitstream"><field name="name">0001.jpg</field><field name="url">https://x/1/0001.jpg</field></element>
  <element name="bitstream"><field name="name">0002.jpg</field><field name="url">https://x/2/0002.jpg</field></element>
 </element></element>
 <element name="bundle"><field name="name">TEXT</field><element name="bitstreams">
  <element name="bitstream"><field name="name">1.pdf.txt</field><field name="url">https://x/3/1.pdf.txt</field></element>
 </element></element>
 <element name="bundle"><field name="name">ORIGINAL</field><element name="bitstreams">
  <element name="bitstream"><field name="format">application/pdf</field><field name="size">47606022</field></element>
 </element></element>
</element></metadata></metadata></record></GetRecord></OAI-PMH>"""


def test_parse_xoai():
    r = parse_xoai(XML)
    assert r["status"] == "ok" and r["vd"] == "vd18 11829389" and r["date_issued"] == "1777"
    assert r["translators"] == "Schröder, Friedrich Ludwig [gnd/118610813]"
    assert r["authors"] == "Shakespeare, William [gnd/118613723]"
    assert r["n_images"] == 2 and r["has_text"] and r["text_url"].endswith("1.pdf.txt") and r["pdf_mb"] == 47.6


def test_vd_numbers():
    assert vd_matches("vd17:39:135324A", "vd17 39:135324A") is True
    assert vd_matches("vd17:39:135324A", "vd17 3:315003M") is False
    assert vd_matches("vd17:39:135324A", "") == ""                          # Halle gives none: unknown
    assert vd_matches("vd18:006621457", "vd18 1125694X", "1125694X") is True  # check digit X


def test_volumes_of_a_multi_volume_work():
    xml = XML.replace('<element name="title">', '<element name="relation"><element name="haspart"><element name="none">'
                      '<field name="value">Bd. 1</field><field name="authority">handle/1981185920/83424</field>'
                      '<field name="value">Bd. 2</field><field name="authority">handle/1981185920/83425</field>'
                      '</element></element></element><element name="title">')
    assert parse_xoai(xml)["parts"] == "1981185920/83424 1981185920/83425"


def test_challenge_page_is_not_parsed(monkeypatch, tmp_path):
    monkeypatch.setattr(halle_oai, "OAI_CACHE", tmp_path)
    monkeypatch.setattr(halle_oai, "locate", lambda url: ("opendata.uni-halle.de", "1981185920/1"))
    monkeypatch.setattr(halle_oai.net, "get_text", lambda url, cache: "<html>Making sure you're not a bot!</html>")

    class R:
        record_id, url = "vd18:1", "https://dx.doi.org/10.25673/1"
    assert halle_oai.one(R, {})["status"] == "challenge"
