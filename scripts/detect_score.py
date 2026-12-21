"""Score the VD detection against David's two sheets (review F4; D41).

    uv run python -m scripts.detect_score          # -> reports/detect_score.md

1. Check sheet (`data/gold/todo/vd_detect_check.csv`, drawn by `scripts/detect_check_sheet.py`): per copy set (VD18 MDZ,
   VD17 MDZ, VD18 SBB) a fixed number of books from three pools — books the model flagged (tp_broad), books with
   paratext but no flag, books without any block. The pools differ in size, so every answered book stands for
   pool size / answered books of its pool (`data/gold/vd_detect_check_design.csv`, the pools as drawn). With
   those weights: precision and recall of the detector (Horvitz–Thompson), 95% intervals by a stratified
   bootstrap (fixed seed). David's answers are facts about the books, so they score any detector version: the
   version the sheet was drawn from (`model_says`) and the current detection files (after a re-run, e.g. the
   SBB block fix of D41) are scored side by side. `?` answers are left out and counted.
2. Recall sheet (`data/gold/todo/vd_detect_recall.csv`, `scripts/detect_recall_sheet.py`): MDZ books the v1 funnel
   never saw (no survey hit / hit but no start page / start page but no block). Per stratum the share of books
   with a translator's preface (and with any preface), times the stratum size = prefaces the v1 funnel missed;
   and how many of David's finds the current detection (v2 fetch) now flags.
Answers: yes / no / ? (also y, n, ja, nein, 1, 0). Unanswered rows are ignored: the report can be run at any time.
"""
from __future__ import annotations

import random

import pandas as pd

from pipeline.llm import ROOT

GOLD, INTERIM = ROOT / "data" / "gold", ROOT / "data" / "interim"
CHECK, DESIGN, RECALL = GOLD / "todo" / "vd_detect_check.csv", GOLD / "vd_detect_check_design.csv", GOLD / "todo" / "vd_detect_recall.csv"
REPORT = ROOT / "reports" / "detect_score.md"
CURRENT = {"vd18 MDZ": "vd18_detect_blocks.csv", "vd17 MDZ": "vd17_detect_blocks.csv",
           "vd18 SBB": "vd18_sbb_detect_blocks.csv", "vd17 SBB": "vd17_sbb_detect_blocks.csv"}
SEED = 1750
BOOT = 2000
YES = {"yes", "y", "ja", "j", "1", "true", "x"}
NO = {"no", "n", "nein", "0", "false"}


def answer(v) -> str:
    v = str(v or "").strip().lower()
    return "yes" if v in YES else "no" if v in NO else "?" if v else ""


def wilson(k: int, n: int) -> str:
    if not n:
        return "–"
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return f"{p:.0%} ({max(0, c - h):.0%}–{min(1, c + h):.0%})"


def weighted(rows: pd.DataFrame, pools: dict[str, int], pred: str) -> dict[str, float]:
    """rows: answered books (truth 'yes'/'no', model_says = sampling pool, `pred` bool column). Each book stands for
    pool size / answered books of its pool. -> weighted TP, FP, FN, precision, recall."""
    w = rows.model_says.map(lambda s: pools.get(s, 0)) / rows.groupby("model_says").model_says.transform("size")
    y, p = rows.truth == "yes", rows[pred].astype(bool)
    tp, fp, fn = (w * (y & p)).sum(), (w * (~y & p)).sum(), (w * (y & ~p)).sum()
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else float("nan"),
            "recall": tp / (tp + fn) if tp + fn else float("nan")}


def boot(rows: pd.DataFrame, pools: dict[str, int], pred: str, key: str) -> str:
    est = weighted(rows, pools, pred)[key]
    if est != est:
        return "–"
    rng, vals = random.Random(f"{SEED} {pred} {key}"), []
    groups = [g for _, g in rows.groupby("model_says")]
    for _ in range(BOOT):
        b = pd.concat([g.iloc[[rng.randrange(len(g)) for _ in range(len(g))]] for g in groups])
        v = weighted(b, pools, pred)[key]
        if v == v:
            vals.append(v)
    vals.sort()
    lo, hi = vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]
    return f"{est:.0%} ({lo:.0%}–{hi:.0%})"


def current_flags(source: str) -> set[str] | None:
    f = INTERIM / CURRENT.get(source, "")
    if not f.is_file():
        return None
    b = pd.read_csv(f, dtype=str, usecols=lambda c: c in ("record_id", "tp_broad")).fillna("")
    return set(b[b.tp_broad == "True"].record_id) if "tp_broad" in b else None


def score_check() -> list[str]:
    out = ["## 1. Check sheet (`data/gold/todo/vd_detect_check.csv`): is the model right where it speaks?", ""]
    if not CHECK.exists():
        return out + ["No sheet.", ""]
    s = pd.read_csv(CHECK, dtype=str).fillna("")
    s["truth"], s["proper"] = s.david_tp_broad.map(answer), s.david_tp_proper.map(answer)
    design = pd.read_csv(DESIGN, dtype={"pool_size": int}) if DESIGN.exists() else pd.DataFrame()
    n_ans = (s.truth != "").sum()
    out += [f"{n_ans} of {len(s)} books answered ({(s.truth == '?').sum()} `?`, left out).", ""]
    if not n_ans:
        return out + ["Nothing to score yet.", ""]
    out += ["Per pool: share of books with a translator's preface (broad), Wilson 95% interval.", "",
            "| copy set | pool (model says) | pool size | answered yes/no | David: TP | share TP |", "|---|---|---|---|---|---|"]
    summary = ["", "Weighted by pool size (each answered book stands for its pool); 95% bootstrap intervals.", "",
               "| copy set | detector version | precision | recall within the set (the funnel's blind spots: recall sheet) | est. TP books in set |",
               "|---|---|---|---|---|"]
    for src, g in s.groupby("source", sort=False):
        pools = dict(zip(design[design.source == src].model_says, design[design.source == src].pool_size)) \
            if len(design) else {}
        a = g[g.truth.isin(["yes", "no"])].copy()
        for pool in ("tp_broad", "paratext_only", "no_block"):
            p = a[a.model_says == pool]
            k = int((p.truth == "yes").sum())
            out.append(f"| {src} | {pool} | {pools.get(pool, '?')} | {len(p)} | {k} | {wilson(k, len(p))} |")
        if not pools or a.empty:
            continue
        a["sheet"] = a.model_says == "tp_broad"
        versions = [("as drawn (" + str(design[design.source == src].detect_run.iloc[0])[:16] + ")", "sheet")]
        cur = current_flags(src)
        if cur is not None:
            a["current"] = a.record_id.isin(cur)
            changed = int((a.current != a.sheet).sum())
            versions.append((f"current files ({changed} answered books changed verdict)", "current"))
        for name, col in versions:
            e = weighted(a, pools, col)
            summary.append(f"| {src} | {name} | {boot(a, pools, col, 'precision')} | {boot(a, pools, col, 'recall')} "
                           f"| {e['tp'] + e['fn']:.0f} |")
    prop = s[(s.model_says == "tp_broad") & s.truth.eq("yes") & s.proper.isin(["yes", "no"])]
    out += summary + ["", f"Translator's preface proper (D19) among David's TP books flagged by the model: "
                          f"{wilson(int((prop.proper == 'yes').sum()), len(prop))} of {len(prop)} answered.", ""]
    notes = s[s.note.str.strip() != ""]
    if len(notes):
        out += ["David's notes:", ""] + [f"- {r.record_id} ({r.source}, model: {r.model_says}, David: {r.truth or '–'}):"
                                          f" {r.note}" for r in notes.itertuples()] + [""]
    return out


def score_recall() -> list[str]:
    out = ["## 2. Recall sheet (`data/gold/todo/vd_detect_recall.csv`): what the v1 funnel never saw", ""]
    if not RECALL.exists():
        return out + ["No sheet.", ""]
    r = pd.read_csv(RECALL, dtype=str).fillna("")
    r["tp"], r["anyp"] = r.david_tp_broad.map(answer), r.david_any_preface.map(answer)
    n_ans = ((r.tp != "") | (r.anyp != "")).sum()
    out += [f"{n_ans} of {len(r)} books answered.", ""]
    if not n_ans:
        return out + ["Nothing to score yet.", ""]
    out += ["| source | stratum | stratum size | answered | any preface | translator's preface | est. TP books missed |",
            "|---|---|---|---|---|---|---|"]
    for src, g in r.groupby("source"):
        total = 0.0
        for st, h in g.groupby("stratum"):
            t = h[h.tp.isin(["yes", "no"])]
            an = h[h.anyp.isin(["yes", "no"])]
            k = int((t.tp == "yes").sum())
            size = int(h.stratum_size.iloc[0])
            est = size * k / len(t) if len(t) else float("nan")
            total += est if est == est else 0
            out.append(f"| {src} | {st} | {size} | {len(t)} | {wilson(int((an.anyp == "yes").sum()), len(an))} | "
                       f"{wilson(k, len(t))} | {est:.0f} |" if est == est else
                       f"| {src} | {st} | {size} | 0 | – | – | – |")
        out.append(f"| {src} | **all** | | | | | **{total:.0f}** |")
    found = r[r.tp == "yes"]
    if len(found):
        now = set().union(*[current_flags(f"{s} MDZ") or set() for s in ("vd17", "vd18")])
        k = found.record_id.isin(now).sum()
        out += ["", f"Of David's {len(found)} translator's prefaces here, the current detection (v2 fetch) flags {k}: "
                    + ", ".join(f"{x.record_id}{' ✓' if x.record_id in now else ''}" for x in found.itertuples()), ""]
    return out


def main() -> None:
    lines = ["# Detection scored against David's sheets (`scripts/detect_score.py`)", "",
             "TP = translator's preface in the broad sense (D19). Generated; re-run after each batch of answers.", ""]
    lines += score_check() + score_recall()
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
