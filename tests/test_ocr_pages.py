"""Stage 3b (pipeline.ocr_pages, D43): which pages get OCR'd, and the keyword rules on Tesseract's text."""
import shutil

import pytest

from pipeline.ocr_pages import follow, image_url, is_para, is_skip, page_kws, plan


def rows(spec):
    """spec: list of (toc_section, mets_type) for pages 0, 1, 2 …"""
    return [{"page": i, "toc_section": t, "mets_type": m} for i, (t, m) in enumerate(spec)]


def test_binding_and_title_pages_are_skipped():
    assert is_skip({"toc_section": "Vorderdeckel", "mets_type": ""})
    assert is_skip({"toc_section": "Titelblatt", "mets_type": ""})
    assert is_skip({"toc_section": "", "mets_type": "- cover_front"})
    assert is_skip({"toc_section": "", "mets_type": "endsheet+paste_down"})
    assert not is_skip({"toc_section": "", "mets_type": "title_page+preface"})   # a preface on the title page's leaf
    assert not is_skip({"toc_section": "Vorrede", "mets_type": ""})


def test_paratext_sections_by_label_or_type():
    assert is_para({"toc_section": "Avertissement Du Traducteur", "mets_type": ""})
    assert is_para({"toc_section": "Vorbericht des Uebersetzers", "mets_type": ""})
    assert is_para({"toc_section": "Praefatio", "mets_type": ""})
    assert is_para({"toc_section": "", "mets_type": "dedication"})
    assert not is_para({"toc_section": "Erster Aufzug", "mets_type": "chapter"})


def test_plan_with_sections():
    spec = ([("Vorderdeckel", ""), ("Spiegel", ""), ("Vorsatz", ""), ("Titelblatt", ""), ("Titelblatt", "")]
            + [("Avertissement Du Traducteur", "")] * 4 + [("Préface De Lauteur", "")] * 3
            + [("Section Premiere", "")] * 28)                                   # pages 0–39
    p = plan(rows(spec), n_pages=400)
    assert p == set(range(5, 12)) | {12}            # both paratext sections whole; a probe of the named section


def test_plan_generic_labels_count_as_unlabelled():
    spec = [("Titelblatt", "")] + [("Text", "")] * 10 + [("Erster Theil", "")] * 10 + [("Zweyter Theil", "")] * 5
    p = plan(rows(spec), n_pages=26)
    assert p == set(range(1, 9)) | {11, 21}                                      # first 8 of "Text"; two probes


def test_paratext_section_capped():
    spec = [("Vorrede", "")] * 40
    assert len(plan(rows(spec), n_pages=200) & set(range(40))) == 30             # MAX_BLOCK


def test_plan_without_toc_front_and_back():
    r = [{"page": i, "toc_section": "", "mets_type": ""} for i in list(range(40)) + list(range(190, 200))]
    p = plan(r, n_pages=200)
    assert p == set(range(8)) | set(range(195, 200))


def ocrd(r, texts):
    """rows as Book.page_rows gives them: OCR'd pages with text, head and keywords."""
    out = []
    for x in r:
        x = dict(x)
        t = texts.get(x["page"])
        kh, _ = page_kws(t or "")
        x.update(n_words=len((t or "").split()), head=(t or "")[:120], kw_head=" ".join(sorted(kh)))
        out.append(x)
    return out


def test_front_steps_until_main_text():
    r = [{"page": i, "toc_section": "", "mets_type": ""} for i in range(40)]
    texts = {i: "Ein Titel und etwas Text hier" for i in range(8)}
    assert follow(ocrd(r, texts), set(range(8)), texts) == set(range(8, 13))     # the preface may start later
    texts = {i: "Ein Titel und etwas Text hier" for i in range(25)}
    assert follow(ocrd(r, texts), set(range(25)), texts) == set()                # FRONT_STEP_MAX
    texts = {i: "Text und so weiter" for i in range(8)} | {5: "Erstes Capitel. Von der Welt"}
    assert follow(ocrd(r, texts), set(range(8)), texts) == set()                 # main text has begun


def test_front_steps_stop_at_a_named_section():
    r = rows([("Titelblatt", "")] + [("Vorrede", "")] * 3 + [("Erster Theil", "")] * 30)
    texts = {1: "Vorrede. Wer dieses", 2: "Text", 3: "Text", 4: "Erster Theil. Text"}
    assert follow(ocrd(r, texts), {1, 2, 3, 4}, texts) == set()


def test_follow_continues_a_block_as_detection_would():
    r = [{"page": i, "toc_section": "", "mets_type": ""} for i in range(40)]
    texts = {i: "Text " * 50 for i in range(25)} | {20: "Vorrede.\nWer die Schriften " + "Text " * 50}
    assert follow(ocrd(r, texts), set(range(25)), texts) == set(range(25, 30))   # the block runs on: 5 more
    texts[22] = "Erstes Capitel. Von der Welt"
    assert follow(ocrd(r, texts), set(range(25)), texts) == set()                # it ended at a chapter heading


def test_follow_reads_the_rest_of_a_probed_section():
    r = rows([("Titelblatt", "")] + [("Etwas für das Publicum", "")] * 6 + [("Erster Theil", "")] * 10)
    # "Etwas für das Publicum" is no paratext label; its probe page opens with "Vorbericht" (as Tesseract reads it)
    assert not is_para(r[1])
    texts = {1: "Borbericht.\nDa ich dieses Buch übersetzt habe"}
    assert follow(ocrd(r, texts), {1}, texts) == {2, 3, 4, 5, 6}


def test_keywords_tolerate_tesseract_fraktur_v_as_b():
    kh, _ = page_kws("Borbericht.\nfüchte; nachdem er, als ein groſſer Dichter")
    assert "vorbericht" in kh
    kh, _ = page_kws("M0. x x e-diie,\nObſchon wir Jahrtauſende", head_lines="Vorrede,")
    assert kh == {"vorrede"}                                                     # the heading pass counts as head
    kh, ka = page_kws("wie schon in der " + "Text " * 80 + "Vorrede gesagt")
    assert "vorrede" not in kh and "vorrede" in ka


def test_image_url():
    m = "https://content.staatsbibliothek-berlin.de/dc/PPN1/manifest"
    assert image_url(m, {"image": "https://content.staatsbibliothek-berlin.de/dc/PPN1-00000005"}) == \
        "https://content.staatsbibliothek-berlin.de/dc/PPN1-00000005/full/full/0/default.jpg"   # SBB: no resizing
    md = "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb1/manifest"
    svc = "https://api.digitale-sammlungen.de/iiif/image/v2/bsb1_00005"
    assert image_url(md, {"image": svc, "width": 2400}) == svc + "/full/1200,/0/default.jpg"
    assert image_url(md, {"image": svc, "width": 1500}) == svc + "/full/full/0/default.jpg"    # small anyway
    j = "https://collections.thulb.uni-jena.de/servlets/MCRMETSServlet/HisBest_derivate_1?XSL.Style=dfg"
    assert image_url(j, {"image": "https://x/y/00000005.jpg"}) == "https://x/y/00000005.jpg"
    assert image_url(m, {"image": ""}) == ""
    h = "https://digi.ub.uni-heidelberg.de/diglit/iiif/marechal1791/manifest.json"   # an IIIF id ending in .jpg
    hs = "https://digi.ub.uni-heidelberg.de/iiif/2/marechal1791%3A000f.jpg"
    assert image_url(h, {"image": hs, "width": 2400}) == hs + "/full/full/0/default.jpg"   # no resizing there
    g = "https://gdz.p.sub.uni-goettingen.de/iiif/image/gdz:PPN849496144:00000004"           # placeholder 300 px
    assert image_url("https://manifests.sub.uni-goettingen.de/iiif/presentation/PPN849496144/manifest",
                     {"image": g, "width": 300}) == g + "/full/1200,/0/default.jpg"
    gw = "https://www.digitale-bibliothek-mv.de/viewer/api/v1/records/PPN1019405678/files/images/00000006.tif"
    assert image_url("https://www.digitale-bibliothek-mv.de/viewer/api/v1/records/PPN1019405678/manifest/",
                     {"image": gw, "width": 1779}) == gw + "/full/1200,/0/default.jpg"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract not installed")
def test_ocr_image_reads_a_rendered_heading():
    from PIL import Image, ImageDraw, ImageFont

    from pipeline.ocr_pages import ocr_image
    im = Image.new("L", (1200, 1600), 255)
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 48)
    except OSError:
        pytest.skip("no TrueType font")
    d.text((420, 300), "Vorrede", font=font, fill=0)
    d.text((150, 500), "Wer dieses Buch liest, der wird finden", font=font, fill=0)
    import io
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    text, head = ocr_image(buf.getvalue(), lang="deu")
    assert "orrede" in text + head


def test_follow_takes_pages_as_text():
    """The survey CSV is read with dtype=str (books_todo): pages arrive as '7', n_words as '0'."""
    r = [{"page": str(i), "toc_section": "", "mets_type": "", "n_words": "0", "head": "", "kw_head": ""}
         for i in range(40)]
    r[3].update(n_words=60, head="Vorrede. Wer dieses Buch", kw_head="vorrede")
    texts = {3: "Vorrede. Wer dieses Buch " + "Text " * 50}
    assert follow(r, {3}, texts) >= {4, 5, 6, 7, 8}


def test_nested_toc_ranges_smallest_wins():
    # SLUB manifests: a 'top' range for the whole book with the sections inside it (2026-12-06)
    from resolver.survey import page_sections
    toc = [{"label": "Über das Leben der Herzogin", "pages": list(range(10))},
           {"label": "Titelblatt", "pages": [1]}, {"label": "Vorrede", "pages": [3, 4]},
           {"label": "Über das Leben der Herzogin", "pages": list(range(5, 10))}]
    s = page_sections(toc)
    assert s[3] == s[4] == "Vorrede" and s[1] == "Titelblatt" and s[0] == "Über das Leben der Herzogin"
    flat = [{"label": "Vorrede", "pages": [2, 3]}, {"label": "Text", "pages": [4, 5]}]
    assert page_sections(flat) == {2: "Vorrede", 3: "Vorrede", 4: "Text", 5: "Text"}


def test_manifest_rules_for_more_libraries(monkeypatch):
    # rules added 2026-12-06 (no network: final_url and the GDZ page are stubbed)
    from resolver import survey
    pages = {"https://gdz.sub.uni-goettingen.de/de/id/PPN1023098601":
             "Mehrbändig <a href='/de/id/PPN1023098644'>Bd. 1</a> <a href='/de/id/PPN1023098695'>Bd. 2</a>",
             "https://gdz.sub.uni-goettingen.de/de/id/PPN584183178": "Einbändig"}
    redirects = {"https://resolver.sub.uni-goettingen.de/purl?PPN1023098601": "https://gdz.sub.uni-goettingen.de/de/id/PPN1023098601",
                 "https://resolver.sub.uni-goettingen.de/purl?PPN584183178": "https://gdz.sub.uni-goettingen.de/de/id/PPN584183178",
                 "https://purl.uni-rostock.de/rosdok/ppn867070617": "https://rosdok.uni-rostock.de/resolve/id/rosdok_document_1"}
    monkeypatch.setattr(survey, "final_url", lambda u: redirects.get(u, u))
    monkeypatch.setattr(survey, "get", lambda u, kind: pages.get(u, ""))
    mu = survey.manifest_url
    assert mu("https://resolver.sub.uni-goettingen.de/purl?PPN584183178").endswith("/PPN584183178/manifest")
    assert mu("https://resolver.sub.uni-goettingen.de/purl?PPN1023098601").endswith("/PPN1023098644/manifest")
    assert mu("https://digital.slub-dresden.de/id37533257X").endswith("/37533257X/manifest.json")
    assert mu("https://digi.ub.uni-heidelberg.de/diglit/kames1763ga").endswith("/iiif/kames1763bd1/manifest.json")
    assert mu("https://dl.ub.uni-freiburg.de/diglit/ballerini1764") == "https://dl.ub.uni-freiburg.de/diglit/ballerini1764/mets"
    assert mu("https://purl.uni-rostock.de/rosdok/ppn867070617").endswith("/rosdok_ppn867070617/manifest")
    assert survey.is_mets("https://dl.ub.uni-freiburg.de/diglit/ballerini1764/mets") and not survey.is_mets(
        "https://digi.ub.uni-heidelberg.de/diglit/iiif/x/manifest.json")


def test_iiif_labels_in_several_languages():
    """ÖNB (v2 list of @value/@language) and Greifswald labels: one German label, not letters joined by spaces."""
    from resolver.survey import _label
    assert _label([{"@value": "Front Cover", "@language": "en"}, {"@value": "Vordeckel", "@language": "ger"}]) == "Vordeckel"
    assert _label([{"@language": "de", "@value": "Einband"}, {"@language": "en", "@value": "Cover"}]) == "Einband"
    assert _label({"@value": "Vorrede"}) == "Vorrede"
    assert _label({"de": ["Vorrede"], "en": ["Preface"]}) == "Vorrede"
    assert _label("Zueignung") == "Zueignung"


def test_google_page_classes_at_onb():
    """ÖNB's Google scans: Hinterdeckel is binding, Kapitel/Chapter says nothing about the page."""
    assert is_skip({"toc_section": "Hinterdeckel", "mets_type": ""})
    assert is_skip({"toc_section": "Titelseite", "mets_type": ""})
    spec = [("Vordeckel", ""), ("Titelseite", "")] + [("Kapitel", "")] * 20
    assert plan(rows(spec), n_pages=22) == set(range(2, 10))                     # unlabelled: the first 8 pages


def test_whole_work_section_is_no_section():
    """SLUB: the work's title as one range over the whole book hid the front matter (2026-12-09)."""
    from pipeline.ocr_pages import whole_work
    spec = [("Einband", ""), ("Arma Suecica", ""), ("Arma Suecica", "")] + [("Arma Suecica", "")] * 60
    assert whole_work(rows(spec)) == "Arma Suecica"
    p = plan(rows(spec), n_pages=63)
    assert set(range(1, 9)) <= p                                                 # the front pages, as if unlabelled
    real = [("Titelblatt", ""), ("Vorrede", "")] * 1 + [("Das erste Capitel", "")] * 30 + [("Das ander Capitel", "")] * 30
    assert whole_work(rows(real)) == ""                                          # a real first chapter stays named
