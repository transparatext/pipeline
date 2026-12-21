"""Review probe (2026-11-30): which preface / translator words does the MDZ survey vocabulary miss?

    uv run python -m scripts.mdz_vocab_probe            # ≈ 450 MDZ requests (≈ 15 min); then the analysis
    uv run python -m scripts.mdz_vocab_probe --analyse  # analysis only, from the saved hits

A fixed random sample of MDZ books (VD18 50, VD17 40; seed 1750) is searched with three extra OR-queries (words
not in `resolver.survey_all` HEAD/TRANS). A hit counts as a new start page under the D33 rule (front 40 / back 10;
heading words in the top 35% of the page, translator words anywhere) when it is not already a start page from the
survey's own hits. Output: data/interim/mdz_vocab_probe_hits.csv; the findings are in
reports/pipeline_review_2026-11-30.md (F3), with the pages read by eye.
"""
from __future__ import annotations

import json
import random
import re
import sys

import pandas as pd

from resolver import net
from resolver.mdz_pages import in_range, starts_for
from resolver.survey import parse_manifest
from resolver.survey_all import INTERIM, TOP, _canvas_height, mdz_search

OUT = INTERIM / "mdz_vocab_probe_hits.csv"
EXTRA = {
    "nachricht": "Nachricht Erinnerung Einleitung Vorbereitung Avertissement Préface Preface Avis Anrede Vorläufige",
    "latin_ocr": "Lefer Lectori Lectorem Lectoris Benevolo Vorrcde Vorꝛede Monitum Prolegomena Dedicatio Epistola",
    "trans_forms": ("Uebersetzers Übersetzers Ueberſetzers Überſetzers Uebersezers Ueberſezers übersetzt überſetzt "
                    "uebersetzt übersezt verdeutscht verteutscht verdeutſcht verteutſcht Verteutschung Verdolmetschung "
                    "Interpres Interpretis Translator Traducteur Uebersetzern Dolmetschers"),
}
SAMPLE = (("vd18", 50), ("vd17", 40))


def probe() -> None:
    rng, rows = random.Random(1750), []
    for src, k in SAMPLE:
        b = pd.read_csv(INTERIM / f"{src}_survey_books.csv", dtype=str).fillna("")
        b = b[b.provider.str.contains("MDZ") & (b.status == "ok")]
        for r in rng.sample(list(b.itertuples()), k):
            bsb = re.search(r"bsb\d{8}", r.manifest).group(0)
            m = json.loads(net.get_text(r.manifest))
            pages, _ = parse_manifest(m)
            index, height, n = {p["canvas"]: p["i"] for p in pages}, _canvas_height(m), len(pages)
            rows.append({"source": src, "record_id": r.record_id, "n": n, "query": "", "page": "", "y_rel": "",
                         "match": "", "in_range": ""})              # one row per sampled book, even without hits
            for name, q in EXTRA.items():
                hits, _ = mdz_search(bsb, q, index, height)
                rows += [{"source": src, "record_id": r.record_id, "n": n, "query": name, **h,
                          "in_range": in_range(h["page"], n)} for h in hits]
            print(src, r.record_id, flush=True)
    pd.DataFrame(rows).to_csv(OUT, index=False, lineterminator="\n")


def analyse() -> None:
    p = pd.read_csv(OUT, dtype=str).fillna("")
    sampled = p.groupby("source").record_id.unique()
    p = p[(p["query"] != "") & (p.in_range == "True")].copy()
    p["pg"], p["y"] = p.page.astype(int), pd.to_numeric(p.y_rel, errors="coerce")
    p["w"] = p.match.str.lower().str.replace(r"[^a-zäöüæœſßéꝛ]", "", regex=True)
    new = p[((p["query"] != "trans_forms") & (p.y < TOP)) | (p["query"] == "trans_forms")]
    for src, _ in SAMPLE:
        h = pd.read_csv(INTERIM / f"{src}_survey_hits.csv", dtype=str).fillna("")
        b = pd.read_csv(INTERIM / f"{src}_survey_books.csv", dtype=str).fillna("").set_index("record_id")
        books = list(sampled.get(src, []))
        old = {r: set(starts_for(h[h.record_id == r], int(float(b.loc[r].n_pages)))) for r in books}
        nb = new[new.source == src]
        gain = nb[[pg not in old[r] for r, pg in zip(nb.record_id, nb.pg)]]
        print(f"\n{src}: {len(books)} books sampled; with a start page from the survey {sum(1 for r in books if old[r])}")
        for q, g in gain.groupby("query"):
            none = g[[not old[r] for r in g.record_id]].record_id.nunique()
            print(f"  {q}: new start pages {g[['record_id', 'pg']].drop_duplicates().shape[0]} in "
                  f"{g.record_id.nunique()} books (in books with no start page before: {none})")
            print("     words:", g.w.value_counts().head(12).to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        if "--analyse" not in sys.argv:
            probe()
        analyse()
