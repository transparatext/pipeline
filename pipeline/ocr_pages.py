"""Stage 3b (own OCR, D24/D43): Tesseract on the front (and back) pages of copies whose library gives no OCR, so that
stage 4 (pipeline.detect) runs on them unchanged.

    uv run python -m pipeline.ocr_pages --source vd18 --providers "SBB Berlin" --limit 3 --out-prefix ocr_probe
    caffeinate -i uv run python -m pipeline.ocr_pages --source vd18 --providers "SBB Berlin"
    caffeinate -i uv run python -m pipeline.ocr_pages --source vd18 --providers "ThULB Jena"   # Yale VPN on (D40)
    uv run python -m pipeline.detect --pages data/interim/vd18_ocr_pages.csv --out-prefix vd18_ocr_detect

Input: the survey (stage 3) of the source: <source>_survey_books.csv (copies: status ok, no OCR, pages > 0) and
<source>_survey_pages.csv (the front FRONT_MAX and last BACK_N pages of each, with the table-of-contents section and
METS type of every page). The manifest / METS is read from the survey's cache (cache/iiif/): no new request for it.

Which pages (D24 made concrete, D43; `plan`, then `follow` round by round):
1. never binding, endpapers, colour charts, title pages, illustrations (by TOC label or METS type);
2. every page of a paratext section (TOC label Vorrede / Widmung / Avertissement … or METS type preface, dedication
   …), at most MAX_BLOCK pages per section;
3. the first page of every other named section in the front and back windows (a probe: a section may open with
   "Vorrede" under another label); without any TOC also the last BACK_PROBE pages of the back window;
4. front matter without a named section (no TOC, or a generic label: "Text", "Abschnitt"): the first FIRST_N pages,
   then STEP more at a time while the main text has not started — no chapter heading OCR'd yet, no named
   non-paratext section reached — up to page FRONT_STEP_MAX. Why: in the MDZ books (library OCR) only 43–47% of
   translators' prefaces start before page 8, 91% before page 20, 94% before page 25 (VD18 / VD17 detection blocks);
5. a block as stage 4 builds it (pipeline.detect.blocks_for_book, on the pages OCR'd so far) that runs to a page not
   yet OCR'd gets STEP more pages, up to MAX_BLOCK: OCR follows a preface exactly as far as detection would read it.

OCR (calibrated 2026-12-06 on 12 MDZ preface pages against MDZ's own OCR, `reports/ocr_calibration.md`): page image
WIDTH px wide (1200 beat 2000: 0.916 vs 0.902 letter accuracy, and faster), Tesseract `frk+deu`, default layout
analysis. Tesseract loses large or letter-spaced headings under ornaments ("V o r r e d e"), the one word stage 4
looks for first: a *heading pass* reads the top HEAD_FRAC of the page again at small scales (sparse-text mode) and
keeps only short lines (≤ HEAD_MAX_WORDS words). Headings found: 9 of 12 by the page text alone, 12 of 12 with the
heading pass. The heading pass feeds only the page's keywords (kw_head / kw_any), never the text the model reads.
Images are kept as fetched in cache/images/ (D75, 2026-12-14; before that D24 deleted them after OCR).

Outputs (resumable: finished books are skipped, OCR'd pages are cached):
    cache/ocr/<copy_key>/<page>.txt       the page text, where stage 4 reads library OCR (pipeline.detect.page_text)
    cache/ocr/<copy_key>/<page>.head.txt  the heading pass (short lines only)
    data/interim/<prefix>_pages.csv       the survey's rows of these books, keywords recomputed, column `ocr`
    data/interim/<prefix>_books.csv       one row per book: pages OCR'd, failed, seconds, status
    runs/<time>_ocr_<prefix>/             log.txt, meta.json (Tesseract version, language, settings)
Requests: resolver.net (1 req/s per host; ThULB Jena under its librarian's rules, D40: one thread, 1.5 s, a 2-minute
rest after every book — the Jena run is mostly rests). One fetch thread per host; OCR in a pool of threads, one Tesseract process each.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from pipeline import ocr_lines
from pipeline.detect import CACHE_OCR, CHAPTER_HEAD, MAX_BLOCK, METS_START, blocks_for_book, ocr_key
from resolver import net
from resolver.survey import (BACK_N, FRONT_MAX, KW, get, is_mets, parse_facsimile, parse_manifest,
                             parse_mets_pages)

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"

LANG = "frk+deu"
WIDTH = 1200
HEAD_FRAC, HEAD_SCALES, HEAD_MAX_WORDS = 0.4, (0.5, 0.35), 5
FIRST_N, STEP, BACK_PROBE, FRONT_STEP_MAX = 8, 5, 5, 25
SEED = 1750

SKIP_TOC = re.compile(r"(?i)^\W*(?:vorderdeckel|vordeckel|r[üu]ckdeckel|hinterdeckel|deckel|spiegel|vorsatz|nachsatz|buchr[üu]cken|buchschnitt|"
                      r"schnitt|einband|farbinformation|farbkarte|farbkeil|besitznachweis|titelblatt|kupfertitel|"
                      r"titelseite|illustration(?:en)?|frontispiz|tafel|karte|leerseite)\b")
SKIP_METS = {"cover_front", "cover_back", "cover", "binding", "endsheet", "paste_down", "spine", "colour_checker",
             "title_page", "engraved_titlepage", "illustration", "plate", "map", "paper", "fragment"}
PARA_TOC = re.compile(r"(?i)vorrede|vorbericht|vorerinnerung|vorwort|widmung|zueignung|zuschrift|dedica|leser|lecteur|"
                      r"lector|avertissement|\bavis\b|pr[ée]face|preface|pr(?:ae|æ)fatio|einleitung|nachrede|nachwort|"
                      r"nachschrift|nachbericht|nachricht|erinnerung|[üu]e?bersetz|traducteur|translator")
GENERIC_TOC = re.compile(r"(?i)^\W*(?:text|abschnitt|kapitel|chapter|section|teil|band|bd)\W*$")  # says nothing about the page
# (ÖNB / Google scans: every book's ranges are only Vordeckel, Titelseite, Kapitel …, Inhaltsverzeichnis, Register,
# Hinterdeckel: Google's page classes, not the book's own sections)


# ---------------------------------------------------------------- page choice (pure; tests/test_ocr_pages.py)

def _types(r: dict) -> set[str]:
    return {t.strip(" -") for t in str(r.get("mets_type") or "").split("+") if t.strip(" -")}


def is_skip(r: dict) -> bool:
    t = _types(r)
    return bool(SKIP_TOC.search(str(r.get("toc_section") or "")) or (t and t <= SKIP_METS))


def is_para(r: dict) -> bool:
    return bool(PARA_TOC.search(str(r.get("toc_section") or "")) or _types(r) & METS_START)


def is_named(r: dict) -> bool:
    """A page in a named section that is not a paratext section: main text (or contents, index …)."""
    toc = str(r.get("toc_section") or "")
    return bool(toc and not GENERIC_TOC.search(toc) and not is_para(r) and not is_skip(r))


WHOLE_SHARE = 0.5       # a section label on at least half the pages, from the first pages on: the book's own title


def whole_work(rows: list[dict]) -> str:
    """The label of a section that wraps the whole book (SLUB, some Heidelberg/Greifswald: the work's title as the
    top range over every page that has no deeper section), else "". Such a label says nothing about the page; taken
    as a named section, it hid the front matter (2026-12-09: 125 VD17 and 70 VD18 books read on 1–2 pages)."""
    labels = [str(r.get("toc_section") or "") for r in sorted(rows, key=lambda r: int(r["page"]))]
    named = [x for x in labels if x]
    if not named:
        return ""
    top = max(set(named), key=named.count)
    front = [x for r, x in zip(sorted(rows, key=lambda r: int(r["page"])), labels) if not is_skip(r)][:4]
    if labels.count(top) >= WHOLE_SHARE * len(labels) and top in front and not PARA_TOC.search(top):
        return top
    return ""


def unwrap(rows: list[dict]) -> list[dict]:
    """`rows` with a whole-work section label blanked (see whole_work)."""
    top = whole_work(rows)
    return [{**r, "toc_section": ""} if top and str(r.get("toc_section") or "") == top else r for r in rows] \
        if top else rows


def plan(rows: list[dict], n_pages: int) -> set[int]:
    """The first round of pages to OCR for one copy. `rows`: the survey's rows (page, toc_section, mets_type)."""
    rows = sorted(unwrap(rows), key=lambda r: int(r["page"]))
    out: set[int] = set()
    run_toc, run_len, first_n, prev_page = None, 0, 0, None
    for r in rows:
        p, toc = int(r["page"]), str(r.get("toc_section") or "")
        new_run = toc != run_toc or prev_page is None or p != prev_page + 1
        run_len = 1 if new_run else run_len + 1
        run_toc, prev_page = toc, p
        if is_skip(r):
            continue
        if is_para(r):
            if run_len <= MAX_BLOCK:
                out.add(p)
        elif is_named(r):
            if new_run:                                # probe: the first page of a named section
                out.add(p)
        elif p < FRONT_MAX and first_n < FIRST_N:      # front matter without a named section
            out.add(p)
            first_n += 1
    if not any(str(r.get("toc_section") or "") for r in rows):
        back = [int(r["page"]) for r in rows if int(r["page"]) >= max(FRONT_MAX, n_pages - BACK_N) and not is_skip(r)]
        out |= set(back[-BACK_PROBE:])
    return out


def page_kws(text: str, head_lines: str = "") -> tuple[set[str], set[str]]:
    """(kw_head, kw_any) as the survey computes them (resolver.survey.KW), the heading pass's short lines counting
    as head."""
    head = text[:300] + "\n" + head_lines
    return ({k for k, rx in KW.items() if rx.search(head)},
            {k for k, rx in KW.items() if rx.search(text + "\n" + head_lines)})


def front_step(rows: list[dict], done: set[int], texts: dict[int, str]) -> set[int]:
    """Front matter without a named section: the next STEP pages while the main text has not started (step 4)."""
    out: set[int] = set()
    for r in sorted(rows, key=lambda r: int(r["page"])):
        p = int(r["page"])
        if p >= min(FRONT_STEP_MAX, FRONT_MAX) or is_named(r):
            break                                      # the window's end, or main text by its TOC label
        if is_skip(r) or is_para(r):
            continue
        if p in done:
            if p in texts and CHAPTER_HEAD.search(texts[p].lstrip()[:60]):
                break                                  # main text by its heading
            continue
        out.add(p)
        if len(out) == STEP:
            break
    return out


def follow(rows: list[dict], done: set[int], texts: dict[int, str]) -> set[int]:
    """Pages to add after a round: step 5 (blocks that run to a page not yet OCR'd) and step 4 (front matter).
    `rows`: the survey's rows with keywords and heads of the pages OCR'd so far (Book.page_rows)."""
    rows = unwrap([{**r, "page": int(r["page"])} for r in rows])
    by = {r["page"]: r for r in rows}
    out: set[int] = set()
    df = pd.DataFrame(rows)
    for c in ("head", "toc_section", "mets_type", "kw_head", "n_words"):
        if c not in df:
            df[c] = ""
    df["n_words"] = df.n_words.replace("", 0).fillna(0).astype(int)
    df = df.astype(object).where(df.notna(), "")
    for b in blocks_for_book(df):
        pages = b["pages"]
        if len(pages) >= MAX_BLOCK:
            continue
        todo = [q for q in pages if q not in done]
        nxt = todo[0] if todo else pages[-1] + 1
        if not todo and (nxt in done or nxt not in by or str(by[nxt].get("toc_section") or "") != b["toc"]):
            continue                    # the block ended at a page already read, or where its section / window ends
        for q in range(nxt, min(nxt + STEP, pages[0] + MAX_BLOCK)):
            r = by.get(q)
            if r is None or str(r.get("toc_section") or "") != b["toc"]:
                break
            if not is_skip(r) and q not in done:
                out.add(q)
    return out | front_step(rows, done, texts)


# ---------------------------------------------------------------- OCR

def tesseract_info(lang: str) -> dict:
    exe = shutil.which("tesseract")
    if not exe:
        raise SystemExit("tesseract not found (Mac: brew install tesseract tesseract-lang)")
    ver = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    langs = set(subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stdout.split()[1:])
    langs |= {x.split("/")[-1] for x in langs}
    missing = [x for x in lang.split("+") if x not in langs]
    if missing:
        raise SystemExit(f"tesseract has no model for {missing} (Mac: brew install tesseract-lang)")
    return {"exe": exe, "version": ver, "lang": lang}


def _tess(path: Path, lang: str, psm: int) -> str:
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    r = subprocess.run(["tesseract", str(path), "-", "-l", lang, "--psm", str(psm)], capture_output=True,
                       text=True, env=env, timeout=300)
    return r.stdout


def _tess_hocr(path: Path, lang: str, psm: int) -> tuple[str, str]:
    """(text, hOCR) from one Tesseract run: the `txt` and `hocr` renderers share the recognition, so the text is the
    one `_tess` gives (checked in tests) and the line positions cost no extra OCR (D60)."""
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    base = path.with_name(path.stem + "_out")
    subprocess.run(["tesseract", str(path), str(base), "-l", lang, "--psm", str(psm), "txt", "hocr"],
                   capture_output=True, text=True, env=env, timeout=300)
    txt, hocr = base.with_suffix(".txt"), base.with_suffix(".hocr")
    return (txt.read_text(encoding="utf-8") if txt.exists() else "",
            hocr.read_text(encoding="utf-8") if hocr.exists() else "")


def ocr_image(data: bytes, lang: str = LANG) -> tuple[str, str]:
    """(page text, heading-pass short lines) of one page image."""
    text, head, _ = ocr_image_lines(data, lang)
    return text, head


def ocr_image_lines(data: bytes, lang: str = LANG) -> tuple[str, str, dict | None]:
    """(page text, heading-pass short lines, line positions) of one page image. Positions are in the frame of the image
    OCR'd (≤ WIDTH px wide; `w`/`h` in the payload), for pipeline.ocr_lines."""
    from pipeline import ocr_lines
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im = im.convert("L") if im.mode not in ("L", "RGB") else im
    if im.width > WIDTH * 1.25:                       # a library's full-size image (METS, HAB): to the calibrated size
        im = im.resize((WIDTH, round(im.height * WIDTH / im.width)))
    with tempfile.TemporaryDirectory(prefix="tt_ocr_") as d:
        full = Path(d) / "p.png"
        im.save(full)
        text, hocr = _tess_hocr(full, lang, 3)
        boxes = ocr_lines.hocr(hocr, src="tesseract") if hocr else None
        top = im.crop((0, 0, im.width, int(im.height * HEAD_FRAC)))
        lines = []
        for s in HEAD_SCALES:
            f = Path(d) / f"h{s}.png"
            top.resize((max(1, int(top.width * s)), max(1, int(top.height * s)))).save(f)
            lines += [ln.strip() for ln in _tess(f, lang, 11).splitlines()
                      if 0 < len(ln.split()) <= HEAD_MAX_WORDS]
    return text, "\n".join(lines), boxes


def ocr_image_boxes(data: bytes, lang: str = LANG) -> tuple[str, dict | None]:
    """(page text, line positions) of one page image: the main pass of `ocr_image_lines` only (same size, same
    settings), for positions of a page OCR'd before they were kept (`pipeline.line_positions`)."""
    from pipeline import ocr_lines
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im = im.convert("L") if im.mode not in ("L", "RGB") else im
    if im.width > WIDTH * 1.25:
        im = im.resize((WIDTH, round(im.height * WIDTH / im.width)))
    with tempfile.TemporaryDirectory(prefix="tt_ocr_") as d:
        full = Path(d) / "p.png"
        im.save(full)
        text, hocr = _tess_hocr(full, lang, 3)
    return text, (ocr_lines.hocr(hocr, src="tesseract") if hocr else None)


# IIIF servers that answer every resize request with 429 (SBB, tested 2026-12-06: `full/1200,` and `full/1000,` 429 at
# the first request, `full/full`, `max` and `pct:50` 200; its images are ≈ 1,150–1,200 px wide anyway)
# Heidelberg (2026-12-07): `full/1200,` 403, `full/full` 200; its images are ≈ 1,100–1,200 px wide.
FULL_ONLY = {"content.staatsbibliothek-berlin.de", "digi.ub.uni-heidelberg.de"}
# always ask these at WIDTH px: Göttingen's manifests state a placeholder size (every canvas 300 × 400); Greifswald
# answers `full/full` with a bot-protection page (Anubis, never solved, D40) but serves `full/1200,` (2026-12-07)
SIZE_UNKNOWN = {"gdz.p.sub.uni-goettingen.de", "www.digitale-bibliothek-mv.de"}
# a METS whose image links are IIIF image *services*, not files (the Deutsches Museum's GBS METS: `media…/id/<n>`
# redirects to its info.json; D85): asked at WIDTH px like a manifest's service
IIIF_IN_METS = {"media.deutsches-museum.de"}


def image_url(manifest: str, page: dict) -> str:
    """IIIF Image API at WIDTH px for IIIF manifests — or the full image where it is small anyway (the manifest's width
    ≤ 1.5 × WIDTH) or the server refuses to resize (FULL_ONLY); ocr_image scales it down locally. The file itself for
    METS (Jena) and HAB's facsimile list."""
    img = page.get("image") or ""
    # an IIIF manifest always gives the image *service* id (resolver.survey.parse_manifest), whatever its ending:
    # Heidelberg's end in ".jpg", Greifswald's in ".tif" (2026-12-07: both were fetched as files and failed)
    if img and img.split("/")[2] in IIIF_IN_METS:
        return f"{img.rstrip('/')}/full/{WIDTH},/0/default.jpg"
    if not img or is_mets(manifest) or manifest.endswith("facsimile.xml"):
        return img
    host = img.split("/")[2]
    if host in FULL_ONLY or (host not in SIZE_UNKNOWN and 0 < int(page.get("width") or 0) <= WIDTH * 1.5):
        return f"{img.rstrip('/')}/full/full/0/default.jpg"
    return f"{img.rstrip('/')}/full/{WIDTH},/0/default.jpg"


def manifest_pages(manifest: str) -> list[dict]:
    raw = get(manifest, "iiif")
    if not raw:
        return []
    if manifest.endswith("facsimile.xml"):
        return parse_facsimile(raw)
    if is_mets(manifest):
        return parse_mets_pages(raw)[0]
    return parse_manifest(json.loads(raw))[0]


# ---------------------------------------------------------------- one book

class Book:
    def __init__(self, b: dict, rows: list[dict], pool: ThreadPoolExecutor, lang: str):
        rows = [{**r, "page": int(r["page"])} for r in rows]          # the survey CSV is read as text
        self.b, self.rows, self.pool, self.lang = b, sorted(rows, key=lambda r: r["page"]), pool, lang
        self.dir = CACHE_OCR / ocr_key(b["manifest"])
        self.text: dict[int, str] = {}
        self.head: dict[int, str] = {}
        self.failed: set[int] = set()
        self.new = 0

    def cached(self, p: int) -> bool:
        h = self.dir / f"{p:04d}.head.txt"
        if h.exists():
            self.text[p] = (self.dir / f"{p:04d}.txt").read_text(encoding="utf-8")
            self.head[p] = h.read_text(encoding="utf-8")
            return True
        return False

    def run(self) -> dict:
        t0 = time.time()
        pages = manifest_pages(self.b["manifest"])
        if not pages:
            return {"status": "no_manifest", "seconds": round(time.time() - t0, 1)}
        todo = plan(self.rows, int(self.b["n_pages"]))
        done: set[int] = set()
        while todo:
            futs = {}
            for p in sorted(todo):
                done.add(p)
                if self.cached(p):
                    continue
                if p >= len(pages) or not (url := image_url(self.b["manifest"], pages[p])):
                    self.failed.add(p)
                    continue
                data = net.get_bytes(url)              # the image is kept (D75; D24 deleted it after OCR)
                if not data:
                    self.failed.add(p)
                    continue
                futs[p] = self.pool.submit(ocr_image_lines, data, self.lang)
            for p, f in futs.items():
                try:
                    text, head, boxes = f.result()
                except Exception as exc:  # noqa: BLE001 — a broken image is one failed page, not a failed book
                    log(f"{self.b['record_id']} page {p}: OCR failed ({exc})")
                    self.failed.add(p)
                    continue
                self.dir.mkdir(parents=True, exist_ok=True)
                (self.dir / f"{p:04d}.txt").write_text(text, encoding="utf-8")
                (self.dir / f"{p:04d}.head.txt").write_text(head, encoding="utf-8")
                ocr_lines.save(self.dir, p, boxes)                     # line positions (D60)
                self.text[p], self.head[p] = text, head
                self.new += 1
            todo = follow(self.page_rows(), done | self.failed, self.text) - done
        return {"status": "ok", "n_ocr": len(self.text), "n_new": self.new, "n_failed": len(self.failed),
                "pages_ocr": " ".join(str(p) for p in sorted(self.text)), "seconds": round(time.time() - t0, 1)}

    def page_rows(self) -> list[dict]:
        out = []
        for r in self.rows:
            r = dict(r)
            p = int(r["page"])
            if p in self.text:
                t, h = self.text[p], self.head[p]
                kh, ka = page_kws(t, h)
                r.update(n_words=len(t.split()), kw_head=" ".join(sorted(kh)), kw_any=" ".join(sorted(ka)),
                         head=re.sub(r"\s+", " ", t[:300])[:120], ocr="tesseract")
            else:
                r["ocr"] = ""
            out.append(r)
        return out


# ---------------------------------------------------------------- run

_log_file: list[Path] = []
_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in _log_file:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


PAGE_COLS = ["record_id", "manifest", "page", "label", "toc_section", "mets_type", "n_words", "kw_head", "kw_any",
             "head", "ocr"]
BOOK_COLS = ["record_id", "provider", "manifest", "n_pages", "status", "n_ocr", "n_new", "n_failed", "pages_ocr",
             "seconds"]


def _append(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, mode="a", header=not path.exists() or path.stat().st_size == 0, index=False, lineterminator="\n")


def books_todo(source: str, providers: list[str] | None, survey: str | None = None
               ) -> tuple[pd.DataFrame, pd.DataFrame]:
    survey = survey or f"{source}_survey"
    b = pd.read_csv(INTERIM / f"{survey}_books.csv", dtype=str, low_memory=False).fillna("")
    b = b[(b.status == "ok") & (b.has_ocr != "True") & (pd.to_numeric(b.n_pages, errors="coerce").fillna(0) > 0)]
    if providers:
        b = b[b.provider.isin(providers)]
    p = pd.read_csv(INTERIM / f"{survey}_pages.csv", dtype=str, low_memory=False).fillna("")
    p = p[p.record_id.isin(set(b.record_id))].drop_duplicates(["record_id", "page"], keep="last")
    return b.drop_duplicates("record_id", keep="last"), p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["vd17", "vd18", "mk"], required=True)
    ap.add_argument("--providers", help="comma-separated, e.g. 'SBB Berlin' or 'ThULB Jena' (default: all)")
    ap.add_argument("--limit", type=int, help="at most N books (a probe)")
    ap.add_argument("--only", help="only books whose copy link or manifest matches this regular expression (D85: "
                    "a few libraries' new books, not every 'other' library's)")
    ap.add_argument("--out-prefix", help="default: <source>_ocr")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1), help="Tesseract processes")
    ap.add_argument("--lang", default=LANG)
    ap.add_argument("--survey", help="the survey's file prefix (default: <source>_survey), e.g. mk_onb_survey for a "
                    "survey run beside another one")
    ap.add_argument("--replan", action="store_true", help="redo finished books whose survey has a whole-work section "
                    "(whole_work, 2026-12-09); pages OCR'd before come from cache/ocr")
    a = ap.parse_args()
    prefix = a.out_prefix or f"{a.source}_ocr"
    out_pages, out_books = INTERIM / f"{prefix}_pages.csv", INTERIM / f"{prefix}_books.csv"
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_ocr_{prefix}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)
    tess = tesseract_info(a.lang)

    books, pages = books_todo(a.source, [x.strip() for x in a.providers.split(",")] if a.providers else None,
                              a.survey)
    done: set[str] = set()
    if out_books.exists() and out_books.stat().st_size:                     # resume: keep finished books only
        ob = pd.read_csv(out_books, dtype=str).fillna("")
        ob = ob.drop_duplicates("record_id", keep="last")
        # a book with failed pages is not finished: retried (its OCR'd pages come from cache/ocr, no new work)
        ob = ob[ob.status.isin(["ok", "no_manifest"]) & (pd.to_numeric(ob.n_failed, errors="coerce").fillna(0) == 0)]
        ob.to_csv(out_books, index=False, lineterminator="\n")
        done = set(ob.record_id)
        if a.replan:
            # only books whose first round under the new rule has pages not read yet: a book redone once
            # already holds them, so a second --replan (a restart) does not redo it (Jena rests 2 min a book)
            read = dict(zip(ob.record_id, ob.pages_ocr))
            nps = dict(zip(ob.record_id, pd.to_numeric(ob.n_pages, errors="coerce").fillna(0).astype(int)))
            wrapped = {k for k, g in pages[pages.record_id.isin(done)].groupby("record_id")
                       if whole_work(r := g.to_dict("records"))
                       and plan(r, nps.get(k) or len(r)) - {int(x) for x in str(read.get(k, "")).split() if x.isdigit()}}
            done -= wrapped
            ob[ob.record_id.isin(done)].to_csv(out_books, index=False, lineterminator="\n")
            log(f"replan: {len(wrapped)} finished books have a whole-work section and pages the new rule reads; "
                "read again (cache first)")
        if out_pages.exists():
            op = pd.read_csv(out_pages, dtype=str).fillna("")
            op[op.record_id.isin(done)].to_csv(out_pages, index=False, lineterminator="\n")
    if a.only:
        books = books[books.url.str.contains(a.only, case=False, regex=True)
                      | books.manifest.str.contains(a.only, case=False, regex=True)]
    todo = books[~books.record_id.isin(done)].sample(frac=1, random_state=SEED)
    if a.limit:
        todo = todo.head(a.limit)
    rows_of = {k: g.to_dict("records") for k, g in pages[pages.record_id.isin(set(todo.record_id))].groupby("record_id")}
    meta = {"stage": "ocr_pages", "model": f"tesseract {tess['version']}", "lang": a.lang, "width": WIDTH,
            "head_pass": {"frac": HEAD_FRAC, "scales": HEAD_SCALES, "max_words": HEAD_MAX_WORDS, "psm": 11},
            "selection": {"first_n": FIRST_N, "step": STEP, "front_step_max": FRONT_STEP_MAX, "max_block": MAX_BLOCK,
                          "back_probe": BACK_PROBE},
            "source": a.source, "providers": a.providers or "all", "books": len(todo), "done_before": len(done),
            "input_checksum": hashlib.sha256(" ".join(sorted(todo.record_id)).encode()).hexdigest()[:16],
            "cost_usd": 0.0, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"{a.source}: {len(books)} copies without OCR, {len(done)} done, {len(todo)} to do; {tess['version']} "
        f"{a.lang}, {a.workers} OCR workers -> {out_pages.relative_to(ROOT)}")

    net.HOST_DOWN_AFTER = 3   # a host down while others answer: its books are skipped (busy), not retried every 5 min
    #                           for hours (Leipzig ConnectTimeout, 2026-12-16: the vd17_ocr_libs run waited 6 h on it)
    stats: dict[str, int] = {}
    counter = {"books": 0, "pages": 0}
    t0 = time.time()

    def host_group(group: pd.DataFrame, pool: ThreadPoolExecutor) -> None:
        for b in group.to_dict("records"):
            book = Book(b, rows_of.get(b["record_id"], []), pool, a.lang)
            try:
                info = book.run()
            except net.Busy as exc:
                info = {"status": f"busy: {exc}"[:120]}
            except Exception as exc:  # noqa: BLE001
                info = {"status": f"error: {exc}"[:120]}
            net.rest_after_work()                       # Jena: a 2-minute rest after every book (D40)
            with _lock:
                if info["status"] == "ok":
                    _append(pd.DataFrame(book.page_rows()).reindex(columns=PAGE_COLS), out_pages)
                _append(pd.DataFrame([{**b, **info}]).reindex(columns=BOOK_COLS), out_books)
                stats[info["status"][:12]] = stats.get(info["status"][:12], 0) + 1
                counter["books"] += 1
                counter["pages"] += info.get("n_new", 0)
                k, el = counter["books"], time.time() - t0
                if k % 10 == 0 or k == len(todo):
                    log(f"{k}/{len(todo)} books | {counter['pages']} pages OCR'd ({counter['pages'] / el * 60:.0f}/min)"
                        f" | ETA {(len(todo) - k) / max(k / el, 1e-9) / 60:.0f} min | {stats}")

    hosts = todo.manifest.str.split("/").str[2]
    with ThreadPoolExecutor(a.workers) as pool, ThreadPoolExecutor(max(1, hosts.nunique())) as fetchers:
        for f in [fetchers.submit(host_group, g, pool) for _, g in todo.groupby(hosts)]:
            f.result()
    meta.update(finished=time.strftime("%Y-%m-%dT%H:%M:%S"), stats=stats, pages_ocr=counter["pages"],
                seconds=round(time.time() - t0))
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"done: {stats}, {counter['pages']} pages -> {out_pages.relative_to(ROOT)}, {out_books.relative_to(ROOT)}; "
        f"push them with {run_dir.relative_to(ROOT)}/ (the page texts stay in cache/ocr/)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
