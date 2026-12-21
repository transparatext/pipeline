"""pipeline.ocr_lines (D60): line boxes from ALTO and hOCR, texts joined as the page text is."""
import shutil

import pytest

from pipeline import ocr_lines
from resolver.mdz_pages import hocr_lines
from resolver.survey import ocr_text

ALTO = """<alto xmlns="http://www.loc.gov/standards/alto/ns-v2#"><Description><MeasurementUnit>pixel</MeasurementUnit>
</Description><Layout><Page ID="p1" WIDTH="1200" HEIGHT="1800"><PrintSpace>
<TextLine ID="l1" HPOS="400" VPOS="120" WIDTH="300" HEIGHT="40"><String CONTENT="Vorrede" HPOS="400"/></TextLine>
<TextLine VPOS="200" HPOS="100" HEIGHT="38" WIDTH="900" ID="l2"><String CONTENT="Ich"/><SP/><String CONTENT="habe&amp;"/>
</TextLine></PrintSpace></Page></Layout></alto>"""


def test_alto_lines_match_the_page_text():
    p = ocr_lines.alto(ALTO)
    assert p["unit"] == "pixel" and (p["w"], p["h"]) == (1200, 1800)
    assert p["lines"] == [[400, 120, 300, 40, "Vorrede"], [100, 200, 900, 38, "Ich habe&"]]
    assert [ln[4] for ln in p["lines"]] == ocr_text("", "alto", ALTO).split("\n")


HOCR = ("<html><body><div class='ocr_page' title='image \"p.png\"; bbox 0 0 1000 1500; ppageno 0'>"
        "<span class='ocr_line' title='bbox 100 50 400 90; baseline 0 -5'><span class='ocrx_word' "
        "title='bbox 100 50 250 90; x_wconf 90'>Vorrede</span> <span class='ocrx_word' title='bbox 260 50 280 90'>.</span>"
        "</span><span class='ocr_line' title='bbox 80 120 900 160'><span class='ocrx_word' title='bbox 80 120 200 160'>"
        "Ich</span><span class='ocrx_word' title='bbox 210 120 300 160'><strong>habe</strong></span></span></div></body></html>")


def test_hocr_lines_with_boxes():
    p = ocr_lines.hocr(HOCR)
    assert (p["w"], p["h"]) == (1000, 1500)
    assert p["lines"] == [[100, 50, 300, 40, "Vorrede ."], [80, 120, 820, 40, "Ich habe"]]
    assert [ln[4] for ln in p["lines"]][:1] == hocr_lines(HOCR)[:1]


def test_save_and_load(tmp_path):
    ocr_lines.save(tmp_path, 7, ocr_lines.hocr(HOCR))
    assert (tmp_path / "0007.lines.json").exists() and ocr_lines.load(tmp_path, 7)["lines"][0][4] == "Vorrede ."
    ocr_lines.save(tmp_path, 8, None)
    assert not (tmp_path / "0008.lines.json").exists() and ocr_lines.load(tmp_path, 8) is None


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract not installed")
def test_tesseract_text_unchanged_and_lines_kept(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    from pipeline.ocr_pages import _tess, _tess_hocr
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 40)
    except OSError:
        pytest.skip("no TrueType font")
    im = Image.new("L", (1200, 1600), 255)
    d = ImageDraw.Draw(im)
    d.text((420, 300), "Vorrede", font=font, fill=0)
    d.text((150, 500), "Wer dieses Buch liest, der wird finden", font=font, fill=0)
    f = tmp_path / "p.png"
    im.save(f)
    text, hocr = _tess_hocr(f, "eng", 3)
    assert text == _tess(f, "eng", 3)                      # the detection caches stay valid (D60)
    p = ocr_lines.hocr(hocr, src="tesseract")
    assert (p["w"], p["h"]) == (1200, 1600) and any("Vorrede" in ln[4] for ln in p["lines"])
