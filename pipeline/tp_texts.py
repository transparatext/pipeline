"""Stage 4b (D57): the text of every detected translator's paratext-set, ready for coding (stage 5 codes raw OCR,
D53 addendum 3).

    caffeinate -i uv run python -m pipeline.tp_texts --corpus vd18          # David's laptop: reads cache/ocr
    caffeinate -i uv run python -m pipeline.tp_texts --corpus vd18 --redo --bounds deepseek/deepseek-v4-flash
                                         # v2 with the model's end pages (D58; ≈ $0.0002 a block; pages are cached)
    uv run python -m pipeline.tp_texts --corpus vd18 --retry-failed --bounds deepseek/deepseek-v4-flash
                                         # only the sets with a page that failed (e.g. Jena off the VPN): redone
    uv run python -m pipeline.tp_texts --corpus mk --limit 20               # a test
    uv run python -m pipeline.tp_texts --corpus tpdp --redo --bounds deepseek/deepseek-v4-flash   # the check (D8)

Detection (`pipeline.detect`) marks blocks of pages; their text is in cache/ocr (library OCR, the Internet Archive's,
or our Tesseract). A block is not yet the translator's text (D57, measured 2026-12-09): it may run on past it
(detection merges the translator's "Vorrede" with the author's that follows, or runs into letters, notes, the main
text), or stop short (at MDZ the page after ≈ 40% of tp blocks was never read), or have pages without OCR (SBB).
**Which blocks (D70, v6):** every detected paratext that reflects on the translation, whoever wrote it (detection's
`tp_proper`, or `pipeline.reflects`: the translator's verified "yes", anyone else's quote naming the translation), and
the translator's prefaces and dedications, reflecting or not; never title pages, main text, contents, approbations,
privileges. A block the reflects run has not read yet keeps the old rule (`tp_broad`, `d70` = unasked). Records that
had a set before and have none now: <corpus>_out_of_scope.csv. Each block carries `d70`, `kind`, `writer`,
`position` (front / back); each set its `scope` (reflects / translator_no_reflection / unasked).
Per block, in this order:
1. **cut at signatures** (`signed`: a short dated line or "Der Uebersetzer." among a page's last 8 lines); of the
   parts keep the first, later ones only if they hold the detector's evidence quote or are headed as the
   translator's, never if headed as the author's (`pick_segments`);
2. **cut at a chapter heading** inside the block (`chapter`, line by line);
3. **cut after a short page** (`trim`: < SHORT of the block's median words);
4. **extend** a block whose next page was never read (`extend`: cache, else MDZ hOCR / IA, else IIIF + Tesseract)
   until an empty page, a chapter or another paratext's heading, a signature or a short page; at most EXTEND_MAX
   pages, EXTEND_PLAIN of them without the block's running head;
5. OCR empty pages inside the block (Tesseract `frk+deu`, as `pipeline.ocr_pages`);
6. with `--bounds MODEL` (D58 fix 4): a model reads the block's pages, two after and (v3, D64) two before
   (`prompts/tp_bounds_v2.md`; two more before each time it says the text began earlier, up to BOUNDS_BACK_MAX) and names the first and last page of the translator's text; applied only if its quote
   is in the text (`apply_bounds`), else the rules' cut stands. A start before the block needs its own quote (the
   heading) on that page, else the block's first page stands (`start`: detected / earlier / later). Logged as a
   model run (runs/, reports/costs.csv).
7. **boundary fixes** (D69, `pipeline.tp_refine`, $0): look back while the page before continues into the block
   (catchword); cut at approbation / privilege / index / contents headings and at the main text's running head; fill
   gaps of up to four pages and run on past an uncertain end while the text continues; join the translator's
   dedication that ends just before the first block (its last lines name the translator). `refine` counts the pages.

**One set per scan (D63):** where several records lead to the same scan (MK: a work announced volume by volume, or a
doubtful copy match), the set is assembled once, under the earliest fair's record; the others are in `also_records`,
and `<corpus>_shared_scans.csv` lists those scans with their titles' overlap (low = check the copy match).

A paratext-set = the translator's blocks of one copy (D19) in page order, plus the title page where it can be told
(the M1 texts include it; `title_page` says how it was found: label, profile (D76: the front page that best fits a
title page's profile and the record's catalogue data, with its `score`; `imprint` before v5), or — where no page is
found — the catalogue record's title statement, `found_by: catalogue`, `page: null`; fix 1, 2026-12-09). Every set carries a
volume check (`volume_check`, fix 2): the copy's volume and year from its IIIF manifest against the record's year
(single / first / year_match / other_volume / unknown; resolver.volumes). A record detected on several copies keeps the copy
with the most tp pages; two detections of one scan, the first block per page range.

**Line positions (D71):** for a set whose pages came from the Internet Archive (an IA item, or MDZ's mirror), each
page's hOCR is fetched by byte range (one IA request a page without positions; `--no-lines` skips it).

Every block carries `end`: signature, closed (the page after it was read and stopped it), short_page, stop_page,
book_end, cap (EXTEND_MAX / EXTEND_PLAIN / MAX_BLOCK reached: uncertain), kept (capped or `continues_main_text`
with nothing to cut at: uncertain), fetch_failed.

Outputs (data/interim/tp_texts/, committed; resumable — records already in the texts file are skipped):
    <corpus>_texts.jsonl.gz   one line per paratext-set: record_id, manifest, title page, blocks with their pages' text
    <corpus>_sets.csv         the same without text: pages, words, ends, what was fetched
    (a run stopped between the two writes leaves a record in the texts file only: readers keep its last line)
    reports/tp_texts_<corpus>.md   counts; for --corpus tpdp also the check against the dissertation's own
                              transcriptions (v1 raw OCR) on the **tuning** items only (D8): how much of v1 our text
                              covers, how much of ours v1 lacks.
No model calls without --bounds ($0). Network: MDZ / IA / IIIF image servers, paced as resolver.net (D26).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import itertools
import json
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from pipeline import pilot
from pipeline.detect import (
    CACHE_OCR,
    CHAPTER_HEAD,
    MAX_BLOCK,
    START_KW,
    is_true,
    ocr_key,
)
from pipeline.llm import ROOT, progress

INTERIM = ROOT / "data" / "interim"
OUT_DIR = INTERIM / "tp_texts"
REPORTS = ROOT / "reports"
VERSION = "v6"   # v6 (2026-12-16, D70): which blocks make a set: every paratext that reflects (any writer; others' must
# name the translation), the translator's prefaces and dedications, not yet asked ones by the old rule; `d70` per block,
# `position` (front / back), `scope` per set, <corpus>_out_of_scope.csv (`pipeline.reflects.d70_select`)
# v5 (2026-12-14, D69): boundary fixes after the model (`pipeline.tp_refine`: look back on a
# catchword, stop headings, gaps and run-ons, the translator's dedication); model inputs unchanged (cached answers hold);
# and D76: the title page by profile and catalogue match (`pipeline.title_pages`), the front pages read for it
# v4 (2026-12-10, #62): an imprint title page must look like one (`title_like`)
# v3 (2026-12-10, D64): the model may move a block's start back (two pages before it shown)
# v2 (2026-12-09): catalogue title page, volume check, end page from detection v3
SHORT = 0.45        # a page with fewer words than this share of the block's median ends the block (signature page)
SHORT_MIN_MEDIAN = 80   # ... only when the block's median page has at least this many words
EXTEND_MAX = 15     # pages read at most after a block that may be cut off ...
EXTEND_PLAIN = 4    # ... of which at most this many without the block's running head (2026-12-09: a block extended
                    # 15 pages into the main text, Greek, of 1793_002)
TITLE_WINDOW = 15   # a library's title-page label is looked for among the first pages
SEED = 1750

# corpus -> (detect prefix, pages file, books file with n_pages); files not there yet are skipped
SOURCES = {
    "vd18": [("vd18_detect", "vd18_mdz_pages", "vd18_mdz_pages_books"),
             ("vd18_sbb_detect", "vd18_survey_pages", "vd18_survey_books"),
             ("vd18_ocr_detect", "vd18_ocr_pages", "vd18_ocr_books"),
             ("vd18_ocr_libs_detect", "vd18_ocr_libs_pages", "vd18_ocr_libs_books"),
             ("vd18_ocr_halle_detect", "vd18_ocr_halle_pages", "vd18_ocr_halle_books")],   # D83: Halle, no ALTO
    "vd17": [("vd17_detect", "vd17_mdz_pages", "vd17_mdz_pages_books"),
             ("vd17_sbb_detect", "vd17_survey_pages", "vd17_survey_books"),
             ("vd17_ocr_detect", "vd17_ocr_pages", "vd17_ocr_books"),
             ("vd17_ocr_libs_detect", "vd17_ocr_libs_pages", "vd17_ocr_libs_books"),
             ("vd17_ocr_halle_detect", "vd17_ocr_halle_pages", "vd17_ocr_halle_books")],
    "mk": [("mk_sbb_detect", "mk_survey_pages", "mk_survey_books"),
           ("mk_mdz_detect", "mk_mdz_pages", "mk_mdz_pages_books"),
           ("mk_onb_ocr_detect", "mk_onb_ocr_pages", "mk_onb_ocr_books"),
           ("mk_ocr_detect", "mk_ocr_pages", "mk_ocr_books"),
           ("mk_ia_items_detect", "mk_ia_items_pages", "mk_ia_items_books")],
    "tpdp": [("tpdp_mdz_detect", "tpdp_mdz_pages", "tpdp_mdz_pages_books"),
             ("tpdp_detect", "tpdp_survey_pages", "tpdp_survey_books")],
}
TITLE_LABEL = re.compile(r"(?i)titel|title")
# Libraries whose own ALTO is read for a page the survey did not read, before our Tesseract (D83): ULB Halle's OCR-D
# text. Elsewhere such a page is still OCR'd by us (unchanged; whether to widen this is open, TODO.md).
LIBRARY_TEXT_FIRST = re.compile(r"opendata2?\.uni-halle\.de")
YEAR = re.compile(r"1[5-8]\d\d")
# ---------------------------------------------------------------- pure rules (tests/test_tp_texts.py)

MONTH = (r"jan(?:uar|uarii|vier)?|febr?(?:uar|uarii)?|m[äa]e?r[tz]z?|mertz|april(?:is)?|apr|ma[iy]|maji|jun[iy]?|junii|"
         r"jul[iy]?|julii|aug(?:ust|usti)?|sept?(?:ember|embris|br)?|o[ck]t(?:ober|obris|br)?|nov(?:ember|embris|br)?|"
         r"de[cz](?:ember|embris|br)?|janvier|février|mars|avril|mai|juin|juillet|août|octobre|novembre|décembre")
SIGNATURE = re.compile(
    r"(?i)(?:\b(?:den|am|im|d\.|le|ce)\s*\d{1,2}\s*\.?\s*(?:s?ten|ter|st|e)?\.?\s*(?:" + MONTH + r")\b"  # den 28sten Oct.
    r"|\bim\s+(?:" + MONTH + r")\b"                                                          # im Oktober
    r"|\b(?:" + MONTH + r")\.?\s+1[5-8]\d\d"                                                # Sept. 1769
    r"|(?:oster|michaelis|jubilate|neujahrs?)[- ]?(?:messe|tag)?\s*1[5-8]\d\d"
    r"|^\W*der\s+[üu]e?ber[sſf]e[tzſ]+er\W*$|^\W*d\.\s*[üu]e?\.\W*$)")                       # Der Uebersetzer.
SIGN_LINES, SIGN_MAX_WORDS = 8, 12   # 8: catchword, signature mark and the title lines follow the date


def signed(text: str) -> bool:
    """The page ends with a signature: one of its last SIGN_LINES lines is short and carries a date or "Der
    Uebersetzer" (a translator's preface ends so: "Stuttgart, im Oktober 1833. Carl Heinrich Diffelbarth.")."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()][-SIGN_LINES:]
    return any(len(ln.split()) <= SIGN_MAX_WORDS and SIGNATURE.search(ln) for ln in lines)


def segments(pages: list[int], texts: dict[int, str]) -> list[list[int]]:
    """A block cut after every signed page: a block that runs from the translator's preface into the author's (both
    headed "Vorrede", D57 check) becomes two segments."""
    out, cur = [], []
    for p in pages:
        cur.append(p)
        if signed(texts.get(p) or ""):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


TRANSLATOR_HEAD = re.compile(r"(?i)[üu]e?ber[sſf]e[tzkh]|verdeutsch|verteut|dolmetsch|traduct|translat")
AUTHOR_HEAD = re.compile(r"(?i)verfasser|autors?\b|auteur|author|originals")


def heading(text: str) -> str:
    return " ".join([ln for ln in (text or "").strip().splitlines() if ln.strip()][:3])[:120]


def pick_segments(segs: list[list[int]], texts: dict[int, str], evidence: str) -> list[int]:
    """The translator's segments of a block cut at signatures: the first; after it, only the one holding the
    detector's evidence quote and those headed as the translator's (not the author's). Checked on the tuning items,
    2026-12-09: a dedication signed "Der Uebersetzer" before the preface (the evidence is in the preface); prefaces of
    the translator to the 1st and 2nd edition, then the author's; a translator's preface, then a "Litterarische Notiz"
    the dissertation leaves out."""
    from pipeline import quote
    keep = {0}
    for k in range(1, len(segs)):
        h = " ".join(heading(texts.get(p) or "") for p in segs[k][:2])   # the 2nd page's running head counts too
        if AUTHOR_HEAD.search(h):
            continue
        if TRANSLATOR_HEAD.search(h) or (evidence and quote.check(
                evidence, "\n".join(texts.get(p) or "" for p in segs[k]))[0] != "unverified"):
            keep.add(k)
    return sorted(keep)


def words(text: str) -> int:
    return len(text.split())


def head_kws(text: str) -> set[str]:
    """Detection's start keywords in a page's first lines (resolver.survey.KW, as the page survey reads them)."""
    from resolver.survey import KW
    head = text[:300]
    return {k for k, rx in KW.items() if rx.search(head)} & START_KW


def chapter(text: str) -> bool:
    """A chapter-like heading in one of the page's first three lines (line by line: a stray OCR character above the
    heading, "Sh | Erster Brief .", hid it from detection)."""
    return any(CHAPTER_HEAD.search(ln.strip()[:60]) for ln in [x for x in text.strip().splitlines() if x.strip()][:3])


def stops(text: str, block_kw: set[str]) -> bool:
    """A page that does not belong to the block before it: empty, a chapter-like heading, or another paratext's
    heading (a running head with the block's own keyword continues it)."""
    if not text.strip():
        return True
    if chapter(text):
        return True
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    # a heading is in the first two lines; the translator word is no heading ("Der Uebersetzer." signs a preface)
    kw = head_kws("\n".join(lines[:2])) - {"uebersetzer"}
    return bool(kw and not kw & block_kw)


def is_short(n: int, median: float) -> bool:
    return median >= SHORT_MIN_MEDIAN and n < SHORT * median


def extend(last: int, n_pages: int, length: int, get, block_kw: set[str], median: float) -> tuple[list[int], str]:
    """Pages after `last` that still belong to the block, and why it ends. `get(p)` -> page text or None (failed)."""
    added: list[int] = []
    q, plain = last + 1, 0
    while True:
        if q >= n_pages:
            return added, "book_end"
        if len(added) >= EXTEND_MAX or length + len(added) >= MAX_BLOCK:
            return added, "cap"
        text = get(q)
        if text is None:
            return added, "fetch_failed"
        if stops(text, block_kw):
            return added, "stop_page"
        if not head_kws("\n".join(text.strip().splitlines()[:2])) & block_kw:
            plain += 1
            if plain > EXTEND_PLAIN:
                return added, "cap"
        added.append(q)
        if signed(text):
            return added, "signature"
        if is_short(words(text), median):
            return added, "short_page"
        q += 1


def trim(pages: list[int], n_words: dict[int, int]) -> tuple[list[int], str]:
    """A block that may run into the main text: cut after its first short page (not the first page)."""
    med = statistics.median([n_words[p] for p in pages if n_words.get(p)] or [0])
    for k, p in enumerate(pages[1:], start=1):
        if is_short(n_words.get(p, 0), med):
            return pages[:k + 1], "short_page"
    return pages, "kept"


def title_page(rows: pd.DataFrame, first_block: int, text_of, cat: dict | str = "") -> dict | None:
    """The title page of the copy, before its first block: a page labelled as such by the library (METS / TOC), else
    the front page that best fits the title page's profile and the record's catalogue data (`pipeline.title_pages`,
    D76; `cat` = the Catalogue row, or just the title). The front pages are read through `text_of` (the Copy:
    cache, else MDZ hOCR / IA / Tesseract), so a run fetches the ones never read before (D33 read only the pages
    around preface hits). None if no page scores MIN_SCORE: the catalogue title stands in (`build_set`)."""
    from pipeline import title_pages
    cat = {"title": cat} if isinstance(cat, str) else (cat or {})
    before = rows[(rows.page < min(first_block, TITLE_WINDOW))].sort_values("page")
    for r in before.itertuples():
        lab = f"{r.label or ''} {r.toc_section or ''} {r.mets_type or ''}"
        if TITLE_LABEL.search(lab) and words(text_of(int(r.page)) or "") >= 5:
            return {"page": int(r.page), "found_by": "label", "text": text_of(int(r.page)) or ""}
    if not FRONT:                                  # --no-front: only the pages read before (no fetch)
        have = set(rows.page.astype(int))
        texts = {p: text_of(p) or "" for p in title_pages.front_pages(first_block) if p in have}
        p, sc, why = title_pages.choose(texts, cat)
    else:
        p, sc, why, _ = title_pages.read_front(text_of, first_block, cat, stop_early=False)
    if p is None:
        return None
    return {"page": p, "found_by": "profile", "score": round(sc, 1), "why": " ".join(why), "text": text_of(p) or ""}


def record_year(rid: str) -> int:
    """The year in a record id (MK: `mk:[s2:]1765_Oster:…`); 9999 where there is none."""
    m = re.search(r"(1[5-9]\d\d)_", rid)
    return int(m.group(1)) if m else 9999


def one_per_scan(B: pd.DataFrame) -> pd.DataFrame:
    """One paratext-set per scan (D63, 2026-12-10). Several catalogue records can lead to the same scan: an MK work
    announced volume by volume at successive fairs, or a doubtful copy match (≈ 280 MK records, 2026-12-10). The
    preface is printed once, so it is assembled once: under the record of the earliest fair (then the lowest id), with
    the others in `also_records` (space-separated). Nothing is dropped; which record it belongs to is decided later."""
    first = (B.drop_duplicates("record_id")[["record_id", "manifest"]]
             .assign(_y=lambda d: d.record_id.map(record_year)).sort_values(["manifest", "_y", "record_id"]))
    primary = first.groupby("manifest").record_id.first()
    also = first.groupby("manifest").record_id.apply(lambda x: " ".join(sorted(x.iloc[1:])))
    B = B[B.record_id == B.manifest.map(primary)]
    return B.assign(also_records=B.manifest.map(also).fillna(""))


def shared_scans(B: pd.DataFrame, cat: Catalogue) -> pd.DataFrame:
    """Scans that several records lead to, with their catalogue titles and the lowest title overlap between any two
    (low = a doubtful copy match to check, not another volume of one work)."""
    def toks(t: str) -> set:
        return set(re.findall(r"[a-zäöüß]{4,}", str(t).lower()))
    rows = []
    for r in B.drop_duplicates("record_id").itertuples():
        if not r.also_records:
            continue
        ids = [r.record_id, *r.also_records.split()]
        titles = [cat.get(i)["title"] for i in ids]
        ts = [toks(t) for t in titles]
        sim = min((len(a & b) / max(1, min(len(a), len(b))) for a, b in itertools.combinations(ts, 2)), default=1.0)
        rows.append({"manifest": r.manifest, "record_id": r.record_id, "also_records": r.also_records,
                     "n_records": len(ids), "title_overlap": round(sim, 2), "titles": " || ".join(titles)})
    return pd.DataFrame(rows, columns=["manifest", "record_id", "also_records", "n_records", "title_overlap", "titles"])


def choose_copy(blocks: pd.DataFrame) -> str:
    """The manifest with the most tp pages (ties: the source listed first)."""
    s = blocks.assign(n=blocks.last_page - blocks.first_page + 1).groupby("manifest", sort=False).n.sum()
    return s.idxmax()


# ---------------------------------------------------------------- page text

class Copy:
    """Page texts of one copy: cache/ocr first, then the copy's own source (MDZ hOCR or IA; else IIIF + Tesseract).
    New pages are written to cache/ocr, where detection reads them too."""

    def __init__(self, manifest: str, ia: tuple[str, int] | None = None, n_pages: int | None = None):
        self.manifest, self.ia, self.n_pages = manifest, ia, n_pages
        self.dir = CACHE_OCR / ocr_key(manifest)
        self.mdz = "digitale-sammlungen.de" in manifest
        self.fetched = {"cache": 0, "mdz": 0, "ia": 0, "library": 0, "tesseract": 0, "failed": 0}
        self._pages = None
        self._ia_pages = None

    def cached(self, p: int) -> str | None:
        f = self.dir / f"{p:04d}.txt"
        if not f.exists():
            return None
        t = f.read_text(encoding="utf-8")
        # an empty library page (SBB without OCR) is OCR'd by us; our own empty page (a .head.txt beside it) is empty
        if not t.strip() and not self.mdz and not (self.dir / f"{p:04d}.head.txt").exists():
            return None
        return t

    def get(self, p: int) -> str | None:
        # a page outside the scan does not exist: no page, but not a failed fetch either (2026-12-14: the bounds
        # model's two pages after a block that ends on the last page were counted as failed in ≈ 40 sets)
        if p < 0 or (self.n_pages is not None and p >= self.n_pages):
            return None
        t = self.cached(p)
        if t is not None:
            self.fetched["cache"] += 1
            return t
        try:
            t = self._fetch(p)
        except Exception as exc:  # noqa: BLE001 — one failed page ends its block (marked fetch_failed), not the run
            log(f"{self.manifest} page {p}: {exc}")
            t = None
        if t is None:
            self.fetched["failed"] += 1
        return t

    def _write(self, p: int, text: str, head: str | None = None, mark: str | None = None) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{p:04d}.txt").write_text(text, encoding="utf-8")
        if head is not None:
            (self.dir / f"{p:04d}.head.txt").write_text(head, encoding="utf-8")
        if mark:
            (self.dir / f"{p:04d}{mark}").write_text("", encoding="utf-8")

    def _fetch(self, p: int) -> str | None:
        from resolver import ia_text, net
        if self.mdz:
            if self.ia:
                if self._ia_pages is None:
                    self._ia_pages = ia_text.load_pages(self.ia[0])[0]
                leaf = p + self.ia[1]
                if 0 <= leaf < len(self._ia_pages):
                    text = "\n".join(ia_text.page_lines(self._ia_pages[leaf]))
                    self._write(p, text, mark=ia_text.SRC_MARK)
                    self.fetched["ia"] += 1
                    return text
            from resolver.mdz_pages import OCR, hocr_lines
            bsb = re.search(r"(bsb\d{8})", self.manifest).group(1)
            raw = net.get_raw(OCR.format(bsb=bsb, n=p + 1), "ocr_raw")      # kept raw (D75)
            if raw is not None:
                text = "\n".join(hocr_lines(raw))
                self._write(p, text)
                from pipeline import ocr_lines
                ocr_lines.save(self.dir, p, ocr_lines.hocr(raw))       # line positions (D60)
                self.fetched["mdz"] += 1
                return text
            # no hOCR for this page at MDZ (2026-12-14: some books lack it on single pages): IIIF + Tesseract below
        if "archive.org/details/" in self.manifest:      # IA items (resolver.ia_items): every leaf is cached
            return None
        from pipeline.ocr_pages import image_url, manifest_pages, ocr_image_lines
        if self._pages is None:
            self._pages = manifest_pages(self.manifest)
        if p < len(self._pages) and self._pages[p].get("ocr_url") and LIBRARY_TEXT_FIRST.search(self.manifest):
            from pipeline import ocr_lines
            from resolver.survey import ocr_page                        # the library's ALTO, kept raw (D75)
            text, boxes = ocr_page(self._pages[p]["ocr_url"], self._pages[p]["ocr_format"])
            if text.strip():
                self._write(p, text)
                ocr_lines.save(self.dir, p, boxes)                     # line positions (D60, D71)
                self.fetched["library"] += 1
                return text
        if p >= len(self._pages) or not (url := image_url(self.manifest, self._pages[p])):
            return None
        data = net.get_bytes(url)                                       # the image kept (D75)
        if not data:
            return None
        text, head, boxes = ocr_image_lines(data)
        self._write(p, text, head)
        from pipeline import ocr_lines
        ocr_lines.save(self.dir, p, boxes)                             # line positions (D60)
        self.fetched["tesseract"] += 1
        return text


# ---------------------------------------------------------------- catalogue title, volume (fixes 1 and 2)

class Catalogue:
    """Title statement and year of a record from the catalogue data already in data/interim (no network): VD18 the
    K10plus record (title, responsibility: "Aus dem Englischen übersetzt von …"), VD17 the VD17 export, MK the
    matched K10plus record (probable) else the catalogue entry, TPDP items the matched VD18 / K10plus record (never
    the dissertation's own title transcription, so the check against v1 stays fair)."""

    def __init__(self, corpus: str):
        self.corpus, self.rows = corpus, {}
        rd = lambda n, **kw: pd.read_csv(INTERIM / f"{n}.csv", dtype=str, keep_default_na=False, low_memory=False,
                                         **kw)
        vd = rd("records_vd", usecols=["record_id", "title", "authors", "contributors", "place", "publisher",
                                       "year"]).set_index("record_id")
        k10 = rd("vd18_resolve", usecols=["record_id", "k10plus_title", "k10plus_resp"]).set_index("record_id")

        def vd_row(rid: str) -> dict | None:
            if rid not in vd.index:
                return None
            v = vd.loc[rid]
            k = k10.loc[rid] if rid in k10.index else None
            title = (k is not None and k.k10plus_title) or v.title
            resp = (k.k10plus_resp if k is not None else "") or " ; ".join(x for x in (v.authors, v.contributors) if x)
            return {"title": title, "resp": resp, "imprint": imprint(v.place, v.publisher, v.year),
                    "year": year_int(v.year), "names": " | ".join(x for x in (v.authors, v.contributors) if x),
                    "source": "k10plus" if k is not None and k.k10plus_title else "vd"}
        self.vd_row = vd_row
        if corpus == "mk":
            dd = rd("mk_dedupe_v1", usecols=["rec_id", "cat_year", "title", "author_key", "translator_key",
                                             "place_norm", "edition_cluster"])
            ks = rd("mk_k10_search_v1").drop_duplicates("edition_cluster").set_index("edition_cluster")
            for r in dd.itertuples():
                k = ks.loc[r.edition_cluster] if r.edition_cluster in ks.index else None
                if k is not None and k.status == "probable" and k.k10plus_title:
                    row = {"title": k.k10plus_title, "resp": k.k10plus_resp,
                           "imprint": imprint(k.k10plus_place, "", k.k10plus_year), "source": "k10plus"}
                else:
                    row = {"title": r.title, "resp": " ; ".join(x for x in (r.author_key, r.translator_key) if x),
                           "imprint": imprint(r.place_norm, "", r.cat_year), "source": "messkatalog"}
                self.rows["mk:" + r.rec_id] = row | {"year": year_int(r.cat_year),
                                                     "names": " | ".join(x for x in (r.author_key, r.translator_key) if x)}
        if corpus == "tpdp":
            m = rd("tpdp_vd18_match")
            ks = rd("tpdp_k10_search").set_index("tp_id")
            for r in m.itertuples():
                row = self.vd_row(r.vd18_record) if r.match in ("probable", "possible") else None
                if row is None and r.tp_id in ks.index and ks.loc[r.tp_id].status in ("probable", "possible"):
                    k = ks.loc[r.tp_id]
                    row = {"title": k.k10plus_title, "resp": k.k10plus_resp, "imprint": imprint("", "", k.k10plus_year),
                           "source": "k10plus"}
                self.rows["tpdp:" + r.tp_id] = (row or {"title": "", "resp": "", "imprint": "", "source": ""}) | {
                    "year": year_int(r.year)}

    def get(self, rid: str) -> dict:
        return self.rows.get(rid) or self.vd_row(rid) or {"title": "", "resp": "", "imprint": "", "year": None,
                                                           "source": ""}

    def text(self, rid: str) -> str:
        c = self.get(rid)
        if not c["title"]:
            return ""
        return c["title"].strip() + (f" / {c['resp'].strip()}" if c["resp"].strip() else "") + (
            f". – {c['imprint']}" if c["imprint"] else "")


def year_int(s) -> int | None:
    m = YEAR.search(str(s or ""))
    return int(m.group(0)) if m else None


def imprint(place: str, publisher: str, year: str) -> str:
    place, publisher = str(place or "").strip(" |;"), str(publisher or "").strip(" |;")
    y = year_int(year)
    head = ": ".join(x for x in (place.replace(" | ", "; "), publisher.replace(" | ", "; ")) if x)
    return ", ".join(x for x in (head, str(y) if y else "") if x)


def manifest_volume_info(manifest: str) -> tuple[str, int | None]:
    """(volume, year) of a copy from its IIIF manifest (label, metadata Date); ('', None) for METS / facsimile /
    unreadable manifests. The survey cached the manifests (cache/iiif): normally no request."""
    from resolver.survey import get, is_mets
    from resolver.volumes import manifest_volume
    if is_mets(manifest) or manifest.endswith("facsimile.xml"):
        return "", None
    try:
        raw = get(manifest, "iiif")
        m = json.loads(raw) if raw else {}
    except Exception:  # noqa: BLE001 — a missing manifest only leaves the volume unknown
        return "", None
    val = lambda v: v if isinstance(v, str) else " ".join(x.get("@value", "") for x in v if isinstance(x, dict)) \
        if isinstance(v, list) else str(v or "")
    label = val(m.get("label"))
    date = next((val(d.get("value")) for d in m.get("metadata", []) if
                 re.search(r"(?i)^(date|zeit)$", val(d.get("label")).split()[0] if val(d.get("label")) else "")), "")
    return manifest_volume(label), year_int(date)


def volume_check(volume: str, vol_year: int | None, record_year: int | None) -> str:
    """single (no volume in the copy's label) / year_match / first / other_volume (resolver.volumes rules)."""
    from resolver.volumes import parse_volume
    if not volume:
        return "single"
    num, _ = parse_volume(volume)
    if record_year and vol_year == record_year:
        return "year_match"
    if num and num[0] == 1:
        return "first"
    return "other_volume" if num else "single"


# ---------------------------------------------------------------- end page by a model (fix 4)

BOUNDS_PROMPT, BOUNDS_VERSION = "tp_bounds", "v2"
BOUNDS_AFTER = 2          # pages shown after the block
BOUNDS_BEFORE = 2         # pages shown before it (v2, D64): detection often starts late; two more each time the
BOUNDS_BACK_MAX = 8       # model says the text began earlier, up to this many before the block
BOUNDS_HEAD, BOUNDS_TAIL = 80, 50   # words kept at a page's start and end (headings, signatures)
BOUNDS_SCHEMA = {"type": "object", "additionalProperties": False,
                 "required": ["start_page", "starts", "start_evidence", "end_page", "ends", "next_is", "evidence",
                              "note"],
                 "properties": {
                     "start_page": {"type": "integer"}, "end_page": {"type": "integer"},
                     "starts": {"type": "string", "enum": ["heading", "after_other", "continues", "unclear"]},
                     "start_evidence": {"type": "string"},
                     "ends": {"type": "string", "enum": ["signed", "closing", "next_heading", "runs_on", "unclear"]},
                     "next_is": {"type": "string", "enum": ["author_preface", "other_paratext", "contents",
                                                            "main_text", "nothing_shown", "unclear"]},
                     "evidence": {"type": "string"}, "note": {"type": "string"}}}


def short_page(text: str) -> str:
    w = text.split()
    if len(w) <= BOUNDS_HEAD + BOUNDS_TAIL + 20:
        return text.strip()
    head = " ".join(w[:BOUNDS_HEAD])
    return f"{head} […] " + " ".join(w[-BOUNDS_TAIL:])


def bounds_text(shown: dict[int, str]) -> str:
    return "\n\n".join(f"[page {p}]\n{short_page(t or '')}" for p, t in sorted(shown.items()))


TOP_WORDS = 40   # a text in these books starts at the top of a page: its start quote must be among the first words


def at_top(q: str, text: str) -> bool:
    """D64: the start quote (heading or first words) is among the page's first TOP_WORDS words."""
    from pipeline import quote
    return quote.check(q, " ".join((text or "").split()[:TOP_WORDS]))[0] != "unverified"


def apply_bounds(block_pages: list[int], shown: dict[int, str], ans: dict) -> tuple[list[int] | None, str]:
    """The block's pages after the model's answer, or None (keep the rules' cut) with the reason. The answer counts
    only if its pages lie among those shown, start <= end, and its evidence quote is in the shown text (D41).
    A start before the block (D64) also needs `start_evidence` on the start page itself, else the block's first
    page stands."""
    from pipeline import quote
    st, en = int(ans.get("start_page") or 0), int(ans.get("end_page") or 0)
    if not st:
        return None, "no_text"
    if st not in shown or en not in shown or en < st:
        return None, "pages_out_of_range"
    status, _ = quote.check(ans.get("evidence", ""), "\n".join(shown.values()))
    if status == "unverified":
        return None, "unverified"
    if st < block_pages[0] and not at_top(ans.get("start_evidence", ""), shown[st]):
        st = block_pages[0]
    if en < st:
        return None, "pages_out_of_range"
    return [p for p in sorted(shown) if st <= p <= en], "applied"


def pages_before(copy: Copy, lo: int, k: int, barred: set[int], tp: int | None) -> dict[int, str]:
    """Up to k pages just before page lo, back to the title page or another block's page (D64)."""
    got = {}
    for p in range(lo - 1, max(lo - 1 - k, -1), -1):
        if p in barred or (tp is not None and p <= tp) or (t := copy.get(p)) is None:
            break
        got[p] = t
    return got


def bounds_for_set(s: dict, copy: Copy, ctx: str, model: str, system: str, run) -> None:
    """Ask the model for each block's limits and cut / extend the block (in place). Each block gets `bounds`
    (applied / unverified / no_text / pages_out_of_range / failed) and `rule_end` (the rules' end label)."""
    from pipeline.llm import call
    used: set[int] = set()
    others = {x["page"] for b in s["blocks"] for x in b["pages"]}
    tp = (s.get("title_page") or {}).get("page") if (s.get("title_page") or {}).get("found_by") == "label" else None
    for b in s["blocks"]:                    # (the imprint rule's title page is often a preface page: #62, D64)
        pages = [x["page"] for x in b["pages"]]
        mine = set(pages)
        barred = used | (others - mine)
        shown = pages_before(copy, pages[0], BOUNDS_BEFORE, barred, tp) | {x["page"]: x["text"] for x in b["pages"]}
        for p in range(pages[-1] + 1, pages[-1] + 1 + BOUNDS_AFTER):
            if (t := copy.get(p)) is not None:
                shown[p] = t
        res = None
        while True:
            user = (f"{ctx}\nBlock: pages {pages[0]}–{pages[-1]}; shown: {min(shown)}–{max(shown)}\n\n"
                    f"{bounds_text(dict(sorted(shown.items())))}")
            try:
                res = call(model, system, user, BOUNDS_SCHEMA, seed=SEED, extra={"reasoning": {"enabled": False}})
            except Exception as exc:  # noqa: BLE001 — the rules' cut stands; a re-run asks again (cached: free)
                log(f"{s['record_id']} p. {pages[0]}: bounds call failed: {exc}")
                res = None
                break
            ans = res["content"]
            lo, sp = min(shown), int(ans.get("start_page") or 0)
            began_earlier = 0 < sp <= pages[0] and ans.get("starts") == "continues"
            more = pages_before(copy, lo, BOUNDS_BEFORE, barred, tp) \
                if began_earlier and pages[0] - lo < BOUNDS_BACK_MAX else {}
            if not more:                     # D64: the model says it began earlier: show two more pages, ask again
                break
            run.record(res, [{"record_id": s["record_id"], "first_page": pages[0], **ans, "bounds": "looked_back"}])
            shown |= more
        if res is None:
            b["bounds"], new = "failed", None
        else:
            new, why = apply_bounds(pages, shown, ans)
            if new and new[0] > pages[0] and pages[0] - 1 in used:   # D64: it continues the block before: no
                new = [p for p in sorted(shown) if pages[0] <= p <= new[-1]]   # later start (pages would be lost)
            if new and used & set(new):                  # never reach into an earlier block
                new = [p for p in new if p not in used] or None
                why = why if new else "overlap"
            run.record(res, [{"record_id": s["record_id"], "first_page": pages[0], **ans, "bounds": why}])
            b |= {"bounds": why, "rule_end": b["end"], "model_end": ans.get("ends"),
                  "model_next": ans.get("next_is"), "model_start": ans.get("starts")}
        if new:
            b["start"] = "earlier" if new[0] < pages[0] else "later" if new[0] > pages[0] else "detected"
            b["pages"] = [{"page": p, "text": shown[p] or ""} for p in new]
            b["first_page"], b["last_page"] = new[0], new[-1]
            b["end"] = "model_runs_on" if ans.get("ends") == "runs_on" and new[-1] == max(shown) else "model"
        elif used & mine:                                # the rules' cut stands, less what an earlier block took
            b["pages"] = [x for x in b["pages"] if x["page"] not in used]
            if b["pages"]:
                b["first_page"], b["last_page"] = b["pages"][0]["page"], b["pages"][-1]["page"]
        used |= {x["page"] for x in b["pages"]}
    s["blocks"] = [b for b in s["blocks"] if b["pages"]]   # a block an earlier one took whole: no page twice


# ---------------------------------------------------------------- one record

def assemble(record_id: str, blocks: pd.DataFrame, rows: pd.DataFrame, n_pages: int, copy: Copy,
             title: str = "", cat: dict | None = None) -> dict:
    """The paratext-set of one copy: its tp blocks completed (gaps filled, extended or trimmed) and the title page."""
    have = set(rows.page.astype(int))
    out_blocks, used = [], set()
    seen: set[int] = set()
    blocks = blocks.assign(_n=blocks.last_page - blocks.first_page).sort_values(["first_page", "_n"],
                                                                                ascending=[True, False])
    for b in blocks.itertuples():
        pages = list(range(int(b.first_page), int(b.last_page) + 1))
        if seen & set(pages):           # two detections of one scan (e.g. tpdp_mdz_detect and tpdp_detect): the first
            continue
        seen |= set(pages)
        pages = [p for p in pages if p not in used]    # an earlier block's extension reached into this one
        if not pages:
            continue
        texts = {p: copy.get(p) for p in pages}
        nw = {p: words(t or "") for p, t in texts.items()}
        first_text = texts[pages[0]] or ""
        block_kw = head_kws(first_text) or set(str(getattr(b, "trigger", "") or "").split()) & START_KW
        med = statistics.median([v for v in nw.values() if v] or [0])
        segs = segments(pages, texts)
        if len(segs) > 1:                          # several signed parts: keep the translator's (D57 check)
            pages = [p for k in pick_segments(segs, texts, str(getattr(b, "evidence", "") or "")) for p in segs[k]]
        stop = next((k for k, p in enumerate(pages) if k and chapter(texts.get(p) or "")), None)
        if stop is not None:                       # a chapter heading inside the block (missed by detection)
            pages = pages[:stop]
        pages, short = trim(pages, nw)             # a short page inside the block ends it (the signature page)
        if signed(texts.get(pages[-1]) or ""):
            end = "signature"
        elif short == "short_page":
            end = "short_page"
        elif stop is not None:
            end = "stop_page"
        elif len(pages) >= MAX_BLOCK or is_true(getattr(b, "continues_main_text", False)):
            end = "kept"
        elif pages[-1] + 1 in have and pages[-1] + 1 not in used:
            end = "closed"
        else:
            added, end = extend(pages[-1], n_pages, len(pages), copy.get, block_kw, med)
            for p in added:
                texts[p] = copy.get(p)
            pages += added
        used |= set(pages)
        out_blocks.append({
            "first_page": pages[0], "last_page": pages[-1], "detected": f"{int(b.first_page)}-{int(b.last_page)}",
            "paratext_type": b.paratext_type, "writer_role": b.writer_role, "tp_proper": is_true(b.tp_proper),
            "d70": getattr(b, "d70", ""), "kind": _s(getattr(b, "d70_kind", "")) or b.paratext_type,
            "writer": _s(getattr(b, "d70_writer", "")) or b.writer_role,
            "position": "back" if n_pages and pages[0] > n_pages / 2 else "front",
            "end": end, "pages": [{"page": p, "text": texts.get(p) or ""} for p in pages]})
    tp = title_page(rows, min(b["first_page"] for b in out_blocks), copy.get, cat or title) if out_blocks else None
    return {"record_id": record_id, "manifest": copy.manifest, "version": VERSION, "title_page": tp,
            "blocks": out_blocks}


def _s(v) -> str:
    return v if isinstance(v, str) else ""


def scope(bl: list[dict]) -> str:
    """D70: why the set exists: reflects (a paratext reflects on the translation), translator_no_reflection (only the
    translator's paratexts, none reflecting), unasked (only blocks the reflects run has not read: old rule)."""
    r = {b.get("d70", "") for b in bl}
    return ("reflects" if r & {"reflects", "reflects_detection"} else "translator_no_reflection" if "translator" in r
            else "unasked" if "unasked" in r else "")


def set_row(s: dict, source: str, copy: Copy) -> dict:
    bl = s["blocks"]
    ends = [b["end"] for b in bl]
    return {"record_id": s["record_id"], "manifest": s["manifest"], "source": source, "n_blocks": len(bl),
            "types": " ".join(b["paratext_type"] for b in bl), "tp_proper": any(b["tp_proper"] for b in bl),
            "scope": scope(bl), "d70": " ".join(b.get("d70", "") or "-" for b in bl),
            "kinds": " ".join(b.get("kind", "") or "-" for b in bl),
            "writers": " ".join(b.get("writer", "") or "-" for b in bl),
            "positions": " ".join(b.get("position", "") for b in bl),
            "pages": " ".join(f"{b['first_page']}-{b['last_page']}" for b in bl),
            "detected": " ".join(b["detected"] for b in bl),
            "n_pages": sum(len(b["pages"]) for b in bl),
            "words": sum(words(p["text"]) for b in bl for p in b["pages"]),
            "title_page": (s["title_page"] or {}).get("found_by", "none"),
            "title_score": (s["title_page"] or {}).get("score", ""),
            "volume": s.get("volume", ""), "volume_year": s.get("volume_year") or "",
            "volume_check": s.get("volume_check", "unknown"),
            "ends": " ".join(ends),
            "uncertain_end": any(e in ("cap", "kept", "fetch_failed", "model_runs_on") for e in ends),
            "bounds": " ".join(b.get("bounds", "") for b in bl).strip(),
            "starts": " ".join(b.get("start", "detected") for b in bl),
            "refine": " ".join(f"{k}:{v}" for k, v in (s.get("refine") or {}).items()),
            **{f"n_{k}": v for k, v in copy.fetched.items()},
            "also_records": " ".join(s.get("also_records") or [])}


FRONT = True          # D76: read the front pages for the title page (off: --no-front, only pages read before)
LINES = True          # D71: fetch the IA's line positions of new set pages (off: --no-lines)


def build_set(rid: str, g: pd.DataFrame, rows: dict, npages: dict, ia: dict, cat: Catalogue,
              bounds: tuple | None = None) -> tuple[dict, dict]:
    """One record's paratext-set (rules, then the model's limits if `bounds` = (model, system, run, budget), then
    the catalogue title page and the volume check) and its row for the sets file."""
    man = g.manifest.iloc[0]
    r = rows.get(man, pd.DataFrame(columns=["page", "label", "toc_section", "mets_type"]))
    n = npages.get(man) or (int(r.page.max()) + 1 if len(r) else int(g.last_page.max()) + 1)
    copy = Copy(man, ia.get(man), npages.get(man))
    title = cat.get(rid)["title"]
    s = assemble(rid, g, r, n, copy, title, cat.get(rid))
    if bounds is not None and s["blocks"] and not bounds[2].over(bounds[3]):
        c = cat.get(rid)
        ctx = f"Title: {c['title']}\nTranslation note: {c['resp']}\nImprint: {c['imprint']}\n"
        bounds_for_set(s, copy, ctx, bounds[0], bounds[1], bounds[2])
    if s["blocks"]:                                                 # D69: $0 fixes the model leaves (tp_refine)
        from pipeline import tp_refine
        s["refine"] = {k: v for k, v in tp_refine.refine(
            s, copy.get, title, tp_refine.names_for(cat.corpus, rid, cat.get(rid)["resp"])).items() if v}
    if s["blocks"]:
        first = min((b["first_page"] for b in s["blocks"]), default=None)
        if first is not None and (s["title_page"] or {}).get("page") is not None and s["title_page"]["page"] >= first:
            s["title_page"] = title_page(r, first, copy.get, cat.get(rid))   # D64, D69: the preface now starts at or before it
    if s["title_page"] is None and (t := cat.text(rid)):          # fix 1: no title page found
        s["title_page"] = {"page": None, "found_by": "catalogue", "source": cat.get(rid)["source"], "text": t}
    vol, vy = manifest_volume_info(man)                            # fix 2: which volume we read
    s |= {"volume": vol, "volume_year": vy, "volume_check": volume_check(vol, vy, cat.get(rid)["year"])}
    s["also_records"] = str(g.also_records.iloc[0]).split() if "also_records" in g else []   # D63
    if LINES and (copy.ia or "archive.org/details/" in man):      # D71: line positions of the IA's pages (hOCR range)
        from pipeline import line_positions
        line_positions.for_set(man, s, copy.ia)
    return s, set_row(s, g.source.iloc[0], copy)


# ---------------------------------------------------------------- inputs

OUT_OF_SCOPE: dict[str, pd.DataFrame] = {}   # D70: records with a set before and none now (written by main)


def check_answered(corpus: str) -> None:
    """Stop before anything is moved or built when a detection file of the corpus has blocks without an answer.
    2026-12-16: mk_mdz_detect stopped at its budget with 20,937 of 21,370 blocks unanswered; an MK rebuild from it
    would have dropped thousands of sets without a word."""
    for det, _, _ in SOURCES[corpus]:
        bf = INTERIM / f"{det}_blocks.csv"
        if not bf.exists():
            continue
        b = pd.read_csv(bf, usecols=["is_paratext"], low_memory=False)
        n = int(b.is_paratext.isna().sum())
        if n > max(5, 0.01 * len(b)):
            raise SystemExit(f"{bf.name}: {n} of {len(b)} blocks have no detection answer yet (a stopped detect "
                             f"run). Finish it first (the same detect command with a higher --budget), or pass "
                             f"--allow-unanswered to build without them.")


def load_inputs(corpus: str) -> tuple[pd.DataFrame, dict, dict, dict]:
    """tp blocks of every detection of the corpus (one copy per record), page rows per manifest, n_pages, IA
    offsets of MDZ books (resolver.mdz_pages books file: text_source "ia (offset N)")."""
    blocks, rows, npages, ia = [], [], {}, {}
    for det, pages_f, books_f in SOURCES[corpus]:
        bf, pf = INTERIM / f"{det}_blocks.csv", INTERIM / f"{pages_f}.csv"
        if not (bf.exists() and pf.exists()):
            continue
        b = pd.read_csv(bf, low_memory=False)
        b = b[b.is_paratext.map(is_true) & b.paratext_type.ne("title_page")].assign(source=det)   # D70: below
        blocks.append(b)
        p = pd.read_csv(pf, dtype=str, low_memory=False).fillna("")
        p = p[p.manifest.isin(set(b.manifest))].assign(page=lambda d: d.page.astype(int))
        rows.append(p.drop_duplicates(["manifest", "page"], keep="last"))
        bk = INTERIM / f"{books_f}.csv"
        if bk.exists():
            k = pd.read_csv(bk, dtype=str, low_memory=False).fillna("")
            for r in k.itertuples():
                n = pd.to_numeric(getattr(r, "n_pages", ""), errors="coerce")
                if pd.notna(n) and n > 0:
                    npages[r.manifest] = int(n)
                m = re.match(r"ia \(offset (-?\d+)\)", str(getattr(r, "text_source", "")))
                bsb = re.search(r"bsb(\d{8})", r.manifest)
                if m and bsb:
                    ia[r.manifest] = (f"{bsb.group(1)}bsb", int(m.group(1)))
    if not blocks:
        raise SystemExit(f"no detection output for {corpus} yet ({', '.join(d for d, _, _ in SOURCES[corpus])})")
    B = pd.concat(blocks, ignore_index=True)
    from pipeline.reflects import d70_select
    B, OUT_OF_SCOPE[corpus] = d70_select(B, corpus)       # D70: the blocks that belong in a set
    for c in ("first_page", "last_page"):
        B[c] = B[c].astype(int)
    R = pd.concat(rows, ignore_index=True)
    if corpus == "tpdp":
        B = tpdp_items(B)
    keep = {rid: choose_copy(g) for rid, g in B.groupby("record_id", sort=False)}
    B = one_per_scan(B[B.manifest == B.record_id.map(keep)])
    return B, {m: g for m, g in R.groupby("manifest")}, npages, ia


# ---------------------------------------------------------------- check against the dissertation (tuning only)

def tpdp_items(B: pd.DataFrame) -> pd.DataFrame:
    """The dissertation's items under their own ids (tpdp:<TP ID>): `tpdp_detect` ran on matched VD18 records
    (tpdp_vd18_match, probable / possible). Only **tuning** items are kept: the held-out test set is not read (D8)."""
    m = pd.read_csv(INTERIM / "tpdp_vd18_match.csv", dtype=str)
    m = m[m.match.isin(["probable", "possible"])]
    to_item = dict(zip(m.vd18_record, "tpdp:" + m.tp_id))
    B = B.assign(record_id=B.record_id.map(lambda r: to_item.get(r, r)))
    split = pd.read_csv(ROOT / "data" / "gold" / "split_v0.csv", dtype=str)
    tune = set("tpdp:" + split[split.set == "tune"].item_id)
    return B[B.record_id.isin(tune)]


def fold(t: str) -> list[str]:
    t = t.replace("ſ", "s").replace("ß", "ss").lower()
    t = re.sub(r"-\s*\n\s*", "", t)
    t = t.replace("ue", "ü").replace("oe", "ö").replace("ae", "ä")
    return re.findall(r"[^\W\d_]{3,}", t)


def overlap(ours: str, v1: str) -> tuple[float, float]:
    """(share of v1's word bigrams in ours, share of ours not in v1): coverage and excess, OCR-robust enough to
    compare two OCRs of one text (different engines: Cloud Vision vs MDZ/Tesseract)."""
    def bigrams(t):
        w = fold(t)
        return set(itertools.pairwise(w))
    a, b = bigrams(ours), bigrams(v1)
    if not a or not b:
        return 0.0, 1.0
    return len(a & b) / len(b), len(a - b) / len(a)


def tpdp_check(sets: list[dict]) -> list[str]:
    split = pd.read_csv(ROOT / "data" / "gold" / "split_v0.csv", dtype=str)
    tune = set(split[split.set == "tune"].item_id)
    v1 = ROOT / "data" / "raw" / "dissertation_texts" / "v1_raw_ocr"
    rows = []
    for s in sets:
        item = s["record_id"].split(":", 1)[1]
        if item not in tune or not (v1 / f"{item}.txt").exists():
            continue
        ours = "\n".join(p["text"] for b in s["blocks"] for p in b["pages"])
        ours_t = ((s["title_page"] or {}).get("text") or "") + "\n" + ours
        cov, exc = overlap(ours_t, (v1 / f"{item}.txt").read_text(encoding="utf-8"))
        rows.append({"item": item, "coverage": cov, "excess": exc, "ends": " ".join(b["end"] for b in s["blocks"]),
                     "title": (s["title_page"] or {}).get("found_by", "none"), "volume": s.get("volume_check", ""),
                     "bounds": " ".join(b.get("bounds", "-") for b in s["blocks"])})
    if not rows:
        return ["No tuning item with a paratext-set here."]
    d = pd.DataFrame(rows)
    q = lambda c: f"median {d[c].median():.0%}, quartiles {d[c].quantile(.25):.0%}–{d[c].quantile(.75):.0%}"
    return [f"Tuning items with a paratext-set and a v1 text: {len(d)} (test items not read, D8).", "",
            (f"- **Coverage** (share of v1's word pairs in our text): {q('coverage')}; under 50%: "
             f"{(d.coverage < .5).sum()}."),
            (f"- **Excess** (share of our word pairs not in v1: main text, other paratexts, OCR differences): "
             f"{q('excess')}; over 50%: {(d.excess > .5).sum()}."), "",
            ("A complete match reads below 100%: two OCR engines never agree word for word (how far below is not "
             "measured yet; the low-coverage items at the top of the table are the ones to look at)."),
            "", "| item | coverage | excess | ends | title page | volume | bounds |", "|---|---|---|---|---|---|---|"] + \
        [f"| {r.item} | {r.coverage:.0%} | {r.excess:.0%} | {r.ends} | {r.title} | {r.volume} | {r.bounds} |"
         for r in d.sort_values("coverage").itertuples()]


# ---------------------------------------------------------------- run

_log_file: list[Path] = []
_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in _log_file:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def report(corpus: str, sets_csv: Path, texts: Path) -> None:
    d = pd.read_csv(sets_csv)
    ends = pd.Series(" ".join(d.ends.astype(str)).split()).value_counts()
    lines = [f"# Paratext-set texts — {corpus} ({time.strftime('%Y-%m-%d')}, `pipeline.tp_texts` {VERSION})", "",
             (f"{len(d)} paratext-sets ({int(d.tp_proper.sum())} with a preface proper); {int(d.n_blocks.sum())} "
              f"blocks; {int(d.n_pages.sum())} pages; {int(d.words.sum()):,} words (median {d.words.median():.0f} "
              "per set)."), "",
             "**How blocks end:** " + ", ".join(f"{k} {v}" for k, v in ends.items()) +
             f". Sets with an uncertain end (cap / kept / fetch_failed): {int(d.uncertain_end.sum())}.", "",
             "**By source:** " + ", ".join(f"{k} {v}" for k, v in d.source.value_counts().items()) + ".", "",
             "**Title page:** " + ", ".join(f"{k} {v}" for k, v in d.title_page.value_counts().items()) +
             " (catalogue = the catalogue record's title statement, no page found).", "",
             "**Volume check:** " + (", ".join(f"{k} {v}" for k, v in d.volume_check.value_counts().items())
                                     if "volume_check" in d else "not run (sets from before fix 2)") +
             " (other_volume = the copy is a later volume not printed in the record's year: check before coding).", "",
             "**Pages read:** " + ", ".join(f"{k} {int(d[f'n_{k}'].sum())}" for k in
                                             ("cache", "mdz", "ia", "tesseract", "failed")) + ".", ""]
    if corpus == "tpdp":
        with gzip.open(texts, "rt", encoding="utf-8") as f:
            lines += ["## Check against the dissertation's transcriptions", ""] + tpdp_check(
                [json.loads(x) for x in f])
    (REPORTS / f"tp_texts_{corpus}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"report: reports/tp_texts_{corpus}.md")


def retry_failed(texts: Path, sets_csv: Path) -> set[str]:
    """Drop the sets with a failed page from both files (atomically), so the run builds them again."""
    sets = pd.read_csv(sets_csv, dtype=str, keep_default_na=False)
    bad = set(sets[pd.to_numeric(sets.n_failed, errors="coerce").fillna(0) > 0].record_id)
    if not bad:
        log("retry-failed: no set has a failed page")
        return bad
    tmp = texts.with_name(texts.name + ".tmp")
    with gzip.open(texts, "rt", encoding="utf-8") as fi, gzip.open(tmp, "wt", encoding="utf-8") as fo:
        for line in fi:
            if json.loads(line).get("record_id") not in bad:
                fo.write(line)
    tmp.replace(texts)
    sets[~sets.record_id.isin(bad)].to_csv(sets_csv, index=False, lineterminator="\n")
    log(f"retry-failed: {len(bad)} sets with a failed page dropped; built again now (pages in cache are reused)")
    return bad


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=list(SOURCES), required=True)
    ap.add_argument("--limit", type=int, help="at most N records (a test)")
    ap.add_argument("--workers", type=int, default=4, help="records in parallel (hosts are paced anyway)")
    ap.add_argument("--report", action="store_true", help="only rewrite the report from the files")
    ap.add_argument("--bounds", metavar="MODEL", help="fix 4: a model reads each block's limits (e.g. "
                    "deepseek/deepseek-v4-flash, ≈ $0.0002 a block); without it, rules only")
    ap.add_argument("--budget", type=float, default=2.0, help="with --bounds: stop at this cost (D56)")
    ap.add_argument("--redo", action="store_true", help="start the corpus afresh: the old texts/sets files are "
                    "kept as <name>.<old version>.* (pages are cached: no new fetching)")
    ap.add_argument("--retry-failed", action="store_true", help="drop the sets with a page that failed to fetch "
                    "(n_failed > 0) from the texts/sets files and build them again; the rest stay")
    ap.add_argument("--no-pilot", action="store_true", help="skip the 10%% pilot checks (pipeline.pilot)")
    ap.add_argument("--pilot-only", action="store_true", help="stop after the 10%% pilot for a look; the same "
                    "command without this flag goes on from there")
    ap.add_argument("--no-lines", action="store_true", help="do not fetch the IA's line positions of new set pages "
                    "(D71; one IA request a page without them; `pipeline.line_positions` can do it later)")
    ap.add_argument("--allow-unanswered", action="store_true", help="build even if a detection file has blocks "
                    "without an answer (a stopped detect run); they are left out")
    ap.add_argument("--no-front", action="store_true", help="look for the title page only on pages read before "
                    "(D76; without it the front pages before the first block are read: MDZ / IA / Tesseract)")
    a = ap.parse_args()
    global LINES, FRONT
    LINES, FRONT = not a.no_lines, not a.no_front
    if not (a.allow_unanswered or a.report):
        check_answered(a.corpus)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    texts, sets_csv = OUT_DIR / f"{a.corpus}_texts.jsonl.gz", OUT_DIR / f"{a.corpus}_sets.csv"
    if a.redo and texts.exists():
        with gzip.open(texts, "rt", encoding="utf-8") as f:
            old = next((json.loads(x).get("version", "v1") for x in f), "v1")
        for f in (texts, sets_csv):
            if f.exists():
                f.rename(f.with_name(f.name.replace(f"{a.corpus}_", f"{a.corpus}_{old}_", 1)))
    if a.retry_failed and sets_csv.exists():
        retry_failed(texts, sets_csv)
    if a.report:
        report(a.corpus, sets_csv, texts)
        return
    from resolver import net
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_tp_texts_{a.corpus}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)

    B, rows, npages, ia = load_inputs(a.corpus)
    oos = OUT_OF_SCOPE.get(a.corpus)
    if oos is not None:
        oos.to_csv(OUT_DIR / f"{a.corpus}_out_of_scope.csv", index=False, lineterminator="\n")
        log(f"D70: {B.record_id.nunique()} records have a paratext that belongs in a set; {len(oos)} that had one "
            f"before have none now ({a.corpus}_out_of_scope.csv); blocks by reason: {B.d70.value_counts().to_dict()}")
    cat = Catalogue(a.corpus)
    sh = shared_scans(B, cat)                                       # D63: scans several records lead to
    sh.to_csv(OUT_DIR / f"{a.corpus}_shared_scans.csv", index=False, lineterminator="\n")
    if len(sh):
        log(f"{len(sh)} scans are shared by several records ({int(sh.n_records.sum())} records; "
            f"{int((sh.title_overlap < .5).sum())} with little title overlap: check): one set each (D63)")
    # a sets file started before D63 has no also_records column: keep its header (the texts file has the field)
    set_cols = list(pd.read_csv(sets_csv, nrows=0).columns) if sets_csv.exists() else None
    done = set(pd.read_csv(sets_csv, dtype=str).record_id) if sets_csv.exists() else set()
    ids = [r for r in B.record_id.drop_duplicates().sample(frac=1, random_state=SEED) if r not in done]
    if a.limit:
        ids = ids[:a.limit]
    groups = {k: g for k, g in B[B.record_id.isin(set(ids))].groupby("record_id")}
    meta = {"stage": "tp_texts", "version": VERSION, "corpus": a.corpus, "records": len(ids), "done_before": len(done),
            "rules": {"short": SHORT, "short_min_median": SHORT_MIN_MEDIAN, "extend_max": EXTEND_MAX,
                      "max_block": MAX_BLOCK},
            "inputs": [d for d, _, _ in SOURCES[a.corpus] if (INTERIM / f"{d}_blocks.csv").exists()],
            "input_checksum": hashlib.sha256(" ".join(sorted(ids)).encode()).hexdigest()[:16], "cost_usd": 0}
    run = system = None
    if a.bounds:                                  # fix 4: logged as its own model run (runs/, reports/costs.csv)
        from pipeline.llm import Run, load_prompt
        system, _ = load_prompt(BOUNDS_PROMPT, BOUNDS_VERSION)
        run = Run("tp_bounds", a.bounds, BOUNDS_PROMPT, BOUNDS_VERSION, budget=a.budget, planned=None,
                  input_checksum=meta["input_checksum"], notes=f"tp_texts {a.corpus}: {len(ids)} sets")
        meta |= {"bounds_model": a.bounds, "bounds_prompt": f"{BOUNDS_PROMPT}_{BOUNDS_VERSION}", "bounds_run": run.id}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    log(f"tp_texts {a.corpus}: {len(ids)} paratext-sets to assemble ({len(done)} done before) from "
        f"{', '.join(meta['inputs'])}; $0 (no model calls)")

    bounds = None if run is None else (a.bounds, system, run, a.budget)

    def one(rid: str) -> tuple[dict, dict]:
        return build_set(rid, groups[rid], rows, npages, ia, cat, bounds)

    t0, last, n_done = time.time(), 0.0, 0
    n_pilot = 0 if a.no_pilot or len(ids) < 50 else pilot.size(len(ids))
    if n_pilot:
        log(f"pilot: after {n_pilot} sets the run checks them (pipeline.pilot) and "
            f"{'stops for a look' if a.pilot_only else 'goes on if every check passes'}")
    done_rows, done_sets, stopped = [], [], False
    with ThreadPoolExecutor(max_workers=a.workers) as pool, gzip.open(texts, "at", encoding="utf-8") as ft:
        futs = [pool.submit(one, rid) for rid in ids]
        for f in as_completed(futs):
            if stopped:
                continue
            try:
                s, row = f.result()
            except net.Busy as exc:
                log(f"busy, left for the next run: {exc}")
                continue
            with _lock:
                ft.write(json.dumps(s, ensure_ascii=False) + "\n")
                ft.flush()
                pd.DataFrame([row]).reindex(columns=set_cols or list(row)).to_csv(
                    sets_csv, mode="a", header=not sets_csv.exists(), index=False, lineterminator="\n")
                n_done += 1
                if time.time() - last > 60 or n_done == len(ids):
                    last = time.time()
                    log(progress(n_done, len(ids), t0, None if run is None else run.meta["cost_usd"]))
                if n_pilot and n_done <= n_pilot:
                    done_rows.append(row)
                    done_sets.append(s)
                    if n_done == n_pilot and not pilot.judge(
                            pilot_checks(done_rows, a.corpus, bool(a.bounds)), pilot_samples(done_sets), run_dir,
                            n_done, len(ids), a.pilot_only, log):
                        stopped = True
                        for g in futs:
                            g.cancel()
    if run is not None:
        run.close()
    if stopped:
        log(f"stopped after the pilot: {n_done} of {len(ids)} sets kept; the same command goes on from there")
        sys.exit(3)
    report(a.corpus, sets_csv, texts)


def pilot_checks(rows: list[dict], corpus: str, bounds: bool) -> list:
    """The pilot's rules (pipeline.pilot), set 2026-12-10 from the finished VD18 v3 and MK runs (failed pages 0.5% /
    0.3%, uncertain ends 7% / 9%, median words 853 / 903, model bounds used in ≈ 75% of sets), with room to spare:
    a check fails only on something clearly broken (a host down, the model not answering, the cut gone wrong)."""
    from pipeline.pilot import Check, share
    d = pd.DataFrame(rows)
    n = len(d)
    num = lambda c: pd.to_numeric(d.get(c, pd.Series(dtype=float)), errors="coerce").fillna(0)
    failed, empty = int((num("n_failed") > 0).sum()), int((num("words") == 0).sum())
    unc = int(d.get("uncertain_end", pd.Series(dtype=str)).astype(str).eq("True").sum())
    med = float(num("words").median()) if n else 0.0
    out = [Check("sets with a page that failed to fetch", share(failed, n), failed <= .05 * n, "≤ 5%"),
           Check("sets with no text", share(empty, n), empty <= .02 * n, "≤ 2%"),
           Check("sets with an uncertain end", share(unc, n), unc <= .15 * n, "≤ 15%"),
           Check("median words a set", f"{med:.0f}", 300 <= med <= 2000, "300–2,000")]
    if bounds:
        used = int(d.get("bounds", pd.Series(dtype=str)).astype(str).str.contains("applied").sum())
        out.append(Check("sets where the model's limits were used", share(used, n), used >= .4 * n, "≥ 40%"))
    refined = int(d.get("refine", pd.Series(dtype=str)).fillna("").astype(str).str.len().gt(0).sum())
    out.append(Check("sets changed by the boundary fixes (D69; 12 of 60 in the 2026-12-14 sample)",   # warn only
                     share(refined, n), refined <= .45 * n, "≤ 45%", "warn"))
    scan_tp = int(d.get("title_page", pd.Series(dtype=str)).astype(str).isin(["label", "profile"]).sum())
    out.append(Check("sets with a title page from the scan (D76; 59 of 60 MDZ sets in the 2026-12-14 cloud test, "   # 2026-12-14
                     "37% of all sets before)", share(scan_tp, n), scan_tp >= .6 * n, "≥ 60%"))
    sc = d.get("scope", pd.Series("", index=d.index)).fillna("").astype(str)          # D70 (2026-12-16)
    out.append(Check("sets without a D70 reason (scope)", share(int(sc.eq("").sum()), n), int(sc.eq("").sum()) == 0,
                     "none"))
    out.append(Check("sets built on blocks not yet asked (scope unasked)", share(int(sc.eq("unasked").sum()), n),
                     int(sc.eq("unasked").sum()) <= .05 * n, "≤ 5%", "warn"))
    other = int(d.get("volume_check", pd.Series(dtype=str)).astype(str).eq("other_volume").sum())
    out.append(Check("copies that are a later volume", share(other, n), other <= .1 * n, "≤ 10%", "warn"))
    old = sorted(OUT_DIR.glob(f"{corpus}_v*_sets.csv"))
    if old and n:
        prev = pd.read_csv(old[-1], dtype=str, usecols=["record_id", "words"]).set_index("record_id").words
        both = d[d.record_id.isin(prev.index)]
        if len(both):
            a_, b_ = pd.to_numeric(prev[both.record_id], errors="coerce").to_numpy(), num("words")[both.index].to_numpy()
            moved = int((abs(b_ - a_) > .5 * pd.Series(a_).clip(lower=1).to_numpy()).sum())
            out.append(Check(f"sets whose length changed by > 50% against {old[-1].name}", share(moved, len(both)),
                             moved <= .25 * len(both), "≤ 25%", "warn"))
    return out


def pilot_samples(sets: list[dict], k: int = 6) -> list[str]:
    """A few sets to eyeball: where the text starts and ends, in its own words."""
    import random
    out = []
    for s in random.Random(SEED).sample(sets, min(k, len(sets))):
        words = " ".join(p.get("text") or "" for b in s.get("blocks", []) for p in b.get("pages", [])).split()
        pages = " ".join(f"{b.get('first_page')}-{b.get('last_page')}" for b in s.get("blocks", []))
        out.append(f"`{s['record_id']}` pages {pages or '–'}, {len(words)} words: starts \"{' '.join(words[:12])}\" … "
                   f"ends \"{' '.join(words[-12:])}\"")
    return out


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
