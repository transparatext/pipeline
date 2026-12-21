"""M1 check of stage 4: pipeline's book-level decision vs. David's TPDP columns (Preface, TPP), for TPDP items
matched to a VD18 record whose copy has existing OCR.

    uv run python -m pipeline.m1_detect_eval --prefix tpdp_detect
    uv run python -m pipeline.m1_detect_eval --funnel          # the whole MDZ funnel on the 473 (review F5)

Note: TPDP items here are tuning material (used to fix prompt v1 -> v2); the held-out test comes later (D8).

--funnel: the TPDP items whose best copy is at MDZ (154; `resolver.survey_all --source tpdp`, `resolver.mdz_pages
--source tpdp`, `pipeline.detect --pages data/interim/tpdp_mdz_pages.csv --out-prefix tpdp_mdz_detect`). The book
counts as "TP found" when a block has tp_broad. Each miss is assigned to the stage that lost it: no survey or extra
hit at all / hits but no start page / start pages but no candidate block / blocks, none judged a TP. The 30 books
of the prompt tuning are reported apart: only the others are a fresh test. Report: reports/m1_funnel_test.md.
"""
import argparse

import pandas as pd

from pipeline.llm import ROOT


def funnel() -> None:
    d = ROOT / "data" / "interim"
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db.rename(columns={"TP ID (new)": "tp_id", "Preface title": "ptitle"})[["tp_id", "Preface", "TPP", "ptitle"]]
    db["record_id"] = "tpdp:" + db.tp_id.astype(str)
    bk = pd.read_csv(d / "tpdp_mdz_pages_books.csv", dtype=str).fillna("")
    bk = bk[bk.status == "ok"].drop_duplicates("record_id", keep="last")
    hits = pd.read_csv(d / "tpdp_mdz_survey_hits.csv", dtype=str).fillna("")
    extra = pd.read_csv(d / "tpdp_mdz_extra_hits.csv", dtype=str).fillna("")
    blocks_f = d / "tpdp_mdz_detect_blocks.csv"
    bl = pd.read_csv(blocks_f, dtype=str).fillna("") if blocks_f.exists() else pd.DataFrame(columns=["record_id"])
    m = pd.read_csv(d / "tpdp_vd18_match.csv", dtype=str)
    c = pd.read_csv(d / "tpdp_survey_copies.csv", dtype=str)
    tuning = set(m[m.vd18_record.isin(c[c.has_ocr == "True"].record_id)].tp_id)
    x = bk[["record_id", "n_starts", "n_tier2", "n_fetched"]].merge(db, on="record_id")
    x = x[x.Preface.astype(str).isin(["0", "1"])]
    any_hit = set(hits.record_id) | set(extra[extra["query"] != "none"].record_id)
    tp_books = set(bl[bl.get("tp_broad", pd.Series(dtype=str)) == "True"].record_id) if len(bl) else set()
    x["david"] = x.Preface.astype(str) == "1"
    x["pipeline"] = x.record_id.isin(tp_books)
    x["stage"] = [("found" if r.pipeline else "no hit" if r.record_id not in any_hit else "no start page"
                   if r.n_starts in ("", "0") else "no block" if r.record_id not in set(bl.record_id)
                   else "blocks, no TP") for r in x.itertuples()]
    x["set"] = x.tp_id.map(lambda i: "tuning (30)" if i in tuning else "fresh")
    lines = ["# M1 funnel test: the MDZ funnel on the dissertation's items (`pipeline/m1_detect_eval.py --funnel`)", "",
             "TPDP items whose best copy is at MDZ; David's `Preface` (1 / 0) is the truth. *TP found* = a block "
             "judged a translator's preface in the broad sense (D19). Tuning books were used to fix prompt v2.", ""]
    for name, g in [("all", x), *x.groupby("set")]:
        tp, fn = (g.david & g.pipeline).sum(), (g.david & ~g.pipeline).sum()
        fp, tn = (~g.david & g.pipeline).sum(), (~g.david & ~g.pipeline).sum()
        lines.append(f"- **{name}**: {len(g)} books, {g.david.sum()} with a preface | recall {tp}/{tp + fn}"
                     f" = {tp / max(1, tp + fn):.0%} | precision {tp}/{tp + fp} = {tp / max(1, tp + fp):.0%} | "
                     f"true negatives {tn}/{tn + fp}")
    lost = x[x.david & ~x.pipeline]
    lines += ["", "Where the missed prefaces were lost: " + str(lost.stage.value_counts().to_dict()), "",
              "| tp_id | set | stage | TPP | preface title (TPDP) |", "|---|---|---|---|---|"]
    lines += [f"| {r.tp_id} | {r.set} | {r.stage} | {r.TPP} | {str(r.ptitle)[:60]} |" for r in lost.itertuples()]
    fps = x[~x.david & x.pipeline]
    lines += ["", "False positives (TPDP says no preface): " + ", ".join(fps.tp_id) if len(fps) else "", ""]
    (ROOT / "reports" / "m1_funnel_test.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[4:7]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", default="tpdp_detect")
    ap.add_argument("--funnel", action="store_true")
    a = ap.parse_args()
    if a.funnel:
        return funnel()
    d = ROOT / "data" / "interim"
    m = pd.read_csv(d / "tpdp_vd18_match.csv").drop(columns="title")
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db.rename(columns={"TP ID (new)": "tp_id", "Preface title": "ptitle"})[
        ["tp_id", "Preface", "TPP", "ptitle", "Title"]]
    c = pd.read_csv(d / "tpdp_survey_copies.csv")
    bk = pd.read_csv(d / f"{a.prefix}_books.csv")
    x = (m[m.vd18_record.isin(c[c.has_ocr == True].record_id)].merge(db, on="tp_id")  # noqa: E712
         .merge(bk, left_on="vd18_record", right_on="record_id", how="left"))
    x["pipeline"] = x.tp_broad.fillna(False).astype(bool)
    x["david"] = x.Preface.astype(str) == "1"
    tp, fn = (x.david & x.pipeline).sum(), (x.david & ~x.pipeline).sum()
    fp, tn = (~x.david & x.pipeline).sum(), (~x.david & ~x.pipeline).sum()
    print(f"books: {len(x)} | David TP: {x.david.sum()} | recall {tp}/{tp + fn} = {tp / (tp + fn):.0%} | "
          f"precision {tp}/{tp + fp} = {tp / max(1, tp + fp):.0%} | true negatives {tn}/{tn + fp}")
    print(x[x.david != x.pipeline][["tp_id", "Preface", "TPP", "ptitle", "pipeline", "Title"]]
          .to_string(max_colwidth=45))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
