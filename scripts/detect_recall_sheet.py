"""Recall sheet for the VD detection (review 2026-11-30, F4): how many prefaces does the funnel never see?

    uv run python -m scripts.detect_recall_sheet

The 40-book check sheet (`scripts/detect_check_sheet.py`) measures whether the model is right where it says
something. It cannot measure what the funnel misses: books without any survey hit are never fetched, and those
are 41% of the VD17 and 24% of the VD18 MDZ books. This sheet samples, per source (fixed seed), MDZ books with OCR
that the v1 funnel could not see:

- `no_hit`   (15): no hit of the survey's two MDZ searches at all;
- `no_start` (10): hits, but none that makes a start page (front 40 / back 10, heading in the top 35%);
- `no_block` (5):  start pages, but detection built no candidate block (only once detection results exist;
                   otherwise these 5 go to `no_hit`).

David opens each `link` (MDZ viewer, page 1), leafs through the front matter up to the main text and the last
pages, and fills `david_any_preface` (yes / no / ?: any preface, address to the reader or dedication, by anyone),
`david_tp_broad` (yes / no / ?: a translator's preface in the dissertation's broad sense, D19), `david_page`
(scan page where it starts) and `note`. About a minute a book.

Scoring (later): the share of TP books per stratum, weighted by `stratum_size`, estimates the prefaces the v1
funnel missed; for each TP book found here, whether the v2 fetch (extra search, second tier) catches it measures
the fix. Won't overwrite a sheet that already holds answers. Output: data/gold/todo/vd_detect_recall.csv
"""
from __future__ import annotations

import random
import re

import pandas as pd

from pipeline.llm import ROOT
from resolver.mdz_pages import starts_for

INTERIM = ROOT / "data" / "interim"
OUT = ROOT / "data" / "gold" / "todo" / "vd_detect_recall.csv"
SEED = 1750
STRATA = {"no_hit": 15, "no_start": 10, "no_block": 5}
VIEW = "https://www.digitale-sammlungen.de/de/view/{bsb}?page=1"
ANSWERS = ["david_any_preface", "david_tp_broad", "david_page", "note"]


def strata(src: str) -> dict[str, list[str]]:
    b = pd.read_csv(INTERIM / f"{src}_survey_books.csv", dtype=str).fillna("")
    b = b[b.provider.str.contains("MDZ") & (b.status == "ok") & (b.has_ocr == "True")].drop_duplicates("record_id")
    h = pd.read_csv(INTERIM / f"{src}_survey_hits.csv", dtype=str).fillna("")
    h = h[h.record_id.isin(b.record_id)]
    n = dict(zip(b.record_id, b.n_pages.astype(float).astype(int)))
    by = dict(tuple(h.groupby("record_id")))
    no_hit = sorted(set(b.record_id) - set(by))
    no_start = sorted(r for r, g in by.items() if not starts_for(g, n[r]))
    out = {"no_hit": no_hit, "no_start": no_start, "no_block": []}
    fb, db = INTERIM / f"{src}_mdz_pages_books.csv", INTERIM / f"{src}_detect_books.csv"
    if fb.exists() and db.exists():
        f = pd.read_csv(fb, dtype=str).fillna("")
        started = set(f[(f.status == "ok") & (f.n_starts.fillna("0") != "0")].record_id)
        out["no_block"] = sorted(started - set(pd.read_csv(db, dtype=str).record_id) - set(no_start))
    return out


def main() -> None:
    if OUT.exists() and (pd.read_csv(OUT, dtype=str).fillna("")[ANSWERS] != "").any().any():
        raise SystemExit(f"{OUT.name} already holds answers: not overwritten")
    recs = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, low_memory=False).fillna("").set_index("record_id")
    rng, rows = random.Random(SEED), []
    for src in ("vd17", "vd18"):
        b = pd.read_csv(INTERIM / f"{src}_survey_books.csv", dtype=str).fillna("").drop_duplicates("record_id")
        man, npg = dict(zip(b.record_id, b.manifest)), dict(zip(b.record_id, b.n_pages))
        st = strata(src)
        want = dict(STRATA)
        if not st["no_block"]:
            want["no_hit"] += want.pop("no_block")
        for name, k in want.items():
            for rid in rng.sample(st[name], min(k, len(st[name]))):
                r = recs.loc[rid] if rid in recs.index else None
                bsb = re.search(r"bsb\d{8}", man[rid]).group(0)
                rows.append({"source": src, "record_id": rid, "stratum": name, "stratum_size": len(st[name]),
                             "title": (r.title if r is not None else "")[:120], "year": r.year if r is not None else "",
                             "n_pages": npg[rid], "link": VIEW.format(bsb=bsb), **{c: "" for c in ANSWERS}})
        print(src, {k: len(v) for k, v in st.items()})
    out = pd.DataFrame(rows).sample(frac=1, random_state=SEED)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False, lineterminator="\n")
    print(f"{len(out)} books -> {OUT.relative_to(ROOT)}", out.groupby(["source", "stratum"]).size().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
