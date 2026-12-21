"""Line positions of OCR text on the page image (D60, 2026-12-10): kept so that a public reading view can link a text
line to its place on the scan and highlight an evidence quote on the page. Costs nothing to keep at OCR time; lost for
good once only the plain text is cached (PUBLIC.md §3).

One small JSON file per page, beside the page text in the OCR cache:

    cache/ocr/<copy key>/<page>.txt         the page text (as before)
    cache/ocr/<copy key>/<page>.lines.json  {"v": 1, "src": "alto" | "hocr" | "tesseract" | "djvu", "unit": "pixel" |
                                             "mm10" | "inch1200", "w": page width, "h": page height,
                                             "lines": [[x, y, width, height, "text"], ...]}
                                             optional: "from": "ia" (the Internet Archive's hOCR / djvu.xml),
                                             "match": how closely the line texts match the cached page text, where
                                             they were fetched or OCR'd after the text (`pipeline.line_positions`)

Coordinates are in the source's own units and frame: ALTO's MeasurementUnit, an hOCR page's bbox, or (Tesseract) the
image we OCR'd, which may be a scaled copy of the canvas (`ocr_pages.WIDTH`); `w`/`h` give that frame, so a viewer
scales to the IIIF canvas with canvas_width / w. Line texts are joined from the words as the page text is (one line
per ALTO TextLine / hOCR ocr_line), so they match the cached text line for line (Tesseract: up to blank lines), except
where the cached text was split otherwise: the Internet Archive's search text has one line per paragraph, and a
library's hOCR page text is one run of words. The words are the same; a viewer should show the line files' own texts.
"""
from __future__ import annotations

import difflib
import html
import json
import re
from pathlib import Path

SUFFIX = ".lines.json"
_ATTR = re.compile(r'([\w:]+)\s*=\s*"([^"]*)"')
_BBOX = re.compile(r"bbox\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)")


def _num(x: str) -> float | int:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return 0
    return int(f) if f.is_integer() else round(f, 2)


def alto(raw: str) -> dict | None:
    """Line boxes of an ALTO page (any version; namespace prefixes and attribute order do not matter)."""
    unit = re.search(r"<(?:\w+:)?MeasurementUnit>\s*([^<\s]+)", raw)
    page = re.search(r"<(?:\w+:)?Page\b([^>]*)>", raw)
    pa = dict(_ATTR.findall(page.group(1))) if page else {}
    lines = []
    for m in re.finditer(r"<(?:\w+:)?TextLine\b([^>]*)>(.*?)</(?:\w+:)?TextLine>", raw, re.DOTALL):
        a = dict(_ATTR.findall(m.group(1)))
        words = [html.unescape(w) for w in re.findall(r'CONTENT="([^"]*)"', m.group(2))]
        if words:
            lines.append([_num(a.get("HPOS")), _num(a.get("VPOS")), _num(a.get("WIDTH")), _num(a.get("HEIGHT")),
                          " ".join(words)])
    if not lines:
        return None
    return {"v": 1, "src": "alto", "unit": unit.group(1) if unit else "pixel",
            "w": _num(pa.get("WIDTH")), "h": _num(pa.get("HEIGHT")), "lines": lines}


def hocr(raw: str, src: str = "hocr") -> dict | None:
    """Line boxes of an hOCR page (MDZ, Tesseract). Words are joined as `resolver.mdz_pages.hocr_lines` joins them."""
    page = re.search(r"class=['\"]ocr_page['\"][^>]*?title=(['\"])(.*?)\1", raw)   # title may quote the image path
    pb = _BBOX.search(page.group(2)) if page else None
    lines = []
    for ln in re.findall(r"(class=['\"]ocr_(?:line|caption|header|textfloat)['\"].*?)"
                         r"(?=class=['\"]ocr_(?:line|caption|header|textfloat)['\"]|</body>|$)", raw, re.DOTALL):
        title = re.match(r"class=['\"][^'\"]*['\"][^>]*?title=(['\"])(.*?)\1", ln)
        b = _BBOX.search(title.group(2)) if title else None
        words = [re.sub(r"<[^>]+>", "", w).strip()
                 for w in re.findall(r"class=['\"]ocrx_word['\"][^>]*>(.*?)</span>", ln, re.DOTALL)]
        words = [html.unescape(w) for w in words if w]
        if words:
            x0, y0, x1, y1 = (int(v) for v in b.groups()) if b else (0, 0, 0, 0)
            lines.append([x0, y0, x1 - x0, y1 - y0, " ".join(words)])
    if not lines:
        return None
    w, h = (int(pb.group(3)) - int(pb.group(1)), int(pb.group(4)) - int(pb.group(2))) if pb else (0, 0)
    return {"v": 1, "src": src, "unit": "pixel", "w": w, "h": h, "lines": lines}


_COORDS = re.compile(r'coords="([^"]+)"')


def djvu(obj: str) -> dict | None:
    """Line boxes of one OBJECT (leaf) of an Internet Archive `_djvu.xml` (from `<OBJECT` to its end): each LINE's
    WORDs, coords "left,bottom,right,top[,…]" in image pixels from the top left. Texts are joined as
    `resolver.ia_items.djvu_xml_pages` joins them."""
    head = dict(_ATTR.findall(obj[:obj.find(">") + 1])) if ">" in obj else {}
    lines = []
    for ln in re.findall(r"<LINE\b.*?</LINE>", obj, flags=re.DOTALL):
        words, boxes = [], []
        for attrs, w in re.findall(r"<WORD\b([^>]*)>(.*?)</WORD>", ln, flags=re.DOTALL):
            w = html.unescape(w).strip()
            if not w:
                continue
            words.append(w)
            c = _COORDS.search(attrs)
            v = [int(float(x)) for x in c.group(1).split(",")[:4]] if c else []
            if len(v) == 4:
                boxes.append((min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]), max(v[1], v[3])))
        if words:
            x0, y0, x1, y1 = ((min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                               max(b[3] for b in boxes)) if boxes else (0, 0, 0, 0))
            lines.append([x0, y0, x1 - x0, y1 - y0, " ".join(words)])
    if not lines:
        return None
    return {"v": 1, "src": "djvu", "unit": "pixel", "w": _num(head.get("width")), "h": _num(head.get("height")),
            "lines": lines}


def djvu_pages(xml: str) -> list[dict | None]:
    """One payload (or None) per OBJECT of a `_djvu.xml`, in leaf order (as `ia_items.djvu_xml_pages`)."""
    return [djvu("<OBJECT" + part) for part in re.split(r"<OBJECT\b", xml)[1:]]


_WORD = re.compile(r"[^\W_]+")


def words(text: str) -> list[str]:
    """Words for comparing two readings of a page: lower case, long s as s, punctuation dropped."""
    return _WORD.findall(text.lower().replace("ſ", "s"))


def match(text: str, payload: dict | None, n: int = 600) -> float:
    """How closely a payload's line texts match a page text (word sequence, 0–1; the first `n` words): a check that
    positions fetched or OCR'd later belong to the cached text (same page, same reading)."""
    a, b = words(text)[:n], words(" ".join(ln[4] for ln in (payload or {}).get("lines", [])))[:n]
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def parse(raw: str, fmt: str) -> dict | None:
    return hocr(raw) if fmt == "hocr" else alto(raw)


def path(page_dir: Path, page: int) -> Path:
    return page_dir / f"{page:04d}{SUFFIX}"


def save(page_dir: Path, page: int, payload: dict | None) -> None:
    """Write the line file (nothing if there are no lines). Never raises: losing coordinates must not lose a page."""
    if not payload:
        return
    try:
        page_dir.mkdir(parents=True, exist_ok=True)
        path(page_dir, page).write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                                        encoding="utf-8")
    except OSError:
        pass


def load(page_dir: Path, page: int) -> dict | None:
    p = path(page_dir, page)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
