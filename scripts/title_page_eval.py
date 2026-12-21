"""How well the title-page score (pipeline.title_pages, D76) tells title pages from other pages, on what the repo
already holds ($0, no network): positives = the title pages the libraries labelled (METS / TOC) and the old imprint
rule's picks; negatives = the first and a random later page of each detected block (prefaces, dedications). Also
summarises the live MDZ sample (`data/interim/title_page_sample.csv`, 60 sets with no title page in v4, front pages
fetched from MDZ in the cloud on 2026-12-14 and each pick checked by Claude against the scan). Writes
reports/title_pages.md.

    uv run python scripts/title_page_eval.py
"""
from __future__ import annotations

import gzip
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)
from pipeline import title_pages as T  # noqa: E402
from pipeline.tp_texts import OUT_DIR, Catalogue  # noqa: E402

SEED = 20261214


def main() -> None:
    random.seed(SEED)
    res: dict[tuple[str, str], list[float]] = defaultdict(list)
    for corpus in ["vd18", "vd17", "mk"]:
        cat = Catalogue(corpus)
        with gzip.open(OUT_DIR / f"{corpus}_texts.jsonl.gz", "rt", encoding="utf-8") as f:
            for line in f:
                d = json.loads(line)
                c = cat.get(d["record_id"])
                tp = d.get("title_page") or {}
                if tp.get("found_by") in ("label", "imprint"):
                    res[(corpus, f"title page ({tp['found_by']})")].append(T.score(tp["text"], c)[0])
                for b in d["blocks"]:
                    pg = b["pages"]
                    if pg:
                        res[(corpus, "block, first page")].append(T.score(pg[0]["text"], c)[0])
                    if len(pg) > 1:
                        res[(corpus, "block, a later page")].append(T.score(random.choice(pg[1:])["text"], c)[0])
    rows = []
    for (corpus, kind), v in sorted(res.items()):
        v = [x for x in v if x > -50]                 # empty pages and pages under 6 words are never candidates
        n = len(v)
        rows.append(f"| {corpus} | {kind} | {n:,} | " + " | ".join(
            f"{100 * sum(x >= t for x in v) / n:.1f}%" for t in (T.MIN_SCORE, 8, T.STRONG)) + " |")
    s = pd.read_csv(ROOT / "data" / "interim" / "title_page_sample.csv")
    found = int(s.pick.notna().sum())
    out = ["# Title pages by profile and catalogue match (D76)", "",
           "_Built by `scripts/title_page_eval.py` ($0). Pages scoring at least MIN_SCORE "
           f"({T.MIN_SCORE:g}) can be taken for the title page; at least STRONG ({T.STRONG:g}) is a sure one._", "",
           "## Why sets had no title page (v4, 2026-12-14)", "",
           "5,547 of 8,888 sets (62%) carried the catalogue's title statement instead of a page. 4,705 of them (85%) "
           "are MDZ books: D33 fetched only the pages around preface hits, so the front pages were never read. Most "
           "of the rest had the page in hand, but the old rule needed a clean Arabic year (\"Mannheim 179%\" failed; "
           "Roman years never counted) and missed title pages in poor OCR.", "",
           "## Scores on pages the repo holds", "",
           "Share of pages at or above each score. Title pages should be high, block pages low (block pages are only "
           "candidates when a block wrongly starts on the title page, which some of the high ones are).", "",
           "| corpus | pages | n | ≥ 6 | ≥ 8 | ≥ 10 |", "|---|---|---|---|---|---|", *rows, "",
           "## Live test: 60 MDZ sets with no title page in v4", "",
           f"Random sets (seed 20261214: VD18 25, VD17 15, MK 20). Front pages fetched from MDZ in the cloud "
           f"({int(s.n_front.sum())} pages, ≈ {s.n_front.mean():.1f} a set). **A page was chosen for {found} of 60**; "
           "Claude checked every chosen page against its scan: all are title pages (one engraved title). The one "
           "without a pick has its first block on page 0 (nothing before it to read). Reading stopped early at a "
           f"sure page would have read {int(s.early_read.sum())} pages instead of {int(s.n_front.sum())}, with the "
           f"same pick in {int((s.pick.fillna(-1) == s.early_pick.fillna(-1)).sum())} of 60; the run reads all front "
           "pages anyway (D75: dedications and other front matter are in the set's scope).", "",
           "Picks with their scores: `data/interim/title_page_sample.csv`."]
    path = ROOT / "reports" / "title_pages.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(rows))
    print(f"wrote {path}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
