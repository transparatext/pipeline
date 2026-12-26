"""M2: compare two models' pass-A outputs, signal line by signal line.

For every marked line of every window both models saw, find the entry each model assigned it to and
compare kind, line range and languages. Agreement -> accepted; disagreement or `unsure` -> review queue.

    uv run python -m pipeline.mk_compare A.csv B.csv  [--out data/interim/mk_review_queue.csv]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from pipeline.mk_variant import windows_path

WINDOWS = windows_path()

TRANSLATIONISH = {"translation", "bilingual"}
START_TOL, END_TOL = 3, 2   # ranges this close count as agreeing; the union is taken


def per_signal_line(df: pd.DataFrame, windows: dict) -> pd.DataFrame:
    rows = []
    df = df[df.kind != "none_returned"].copy()
    for c in ("start_line", "end_line"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for wid, g in df.groupby("window"):
        w = windows.get(wid)
        if not w:
            continue
        for s in w["signal_lines"]:
            hit = g[(g.start_line <= s) & (g.end_line >= s)]
            r = hit.iloc[0] if len(hit) else None
            rows.append({"window": wid, "signal_line": s,
                         **({k: r[k] for k in ("start_line", "end_line", "kind", "certainty",
                                               "target_language", "source_language_stated",
                                               "source_language_inferred", "entry_text", "problems")}
                            if r is not None else {"kind": "unassigned"})})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--out")
    ap.add_argument("--reask", help="prefix for files listing windows a model skipped (for mk_entries --redo)")
    x = ap.parse_args()
    windows = {w["window_id"]: w for w in map(json.loads, WINDOWS.open(encoding="utf-8"))}
    A, B = (pd.read_csv(p, dtype=str).fillna("") for p in (x.a, x.b))
    common = set(A.window) & set(B.window)
    pa = per_signal_line(A[A.window.isin(common)], windows)
    pb = per_signal_line(B[B.window.isin(common)], windows)
    m = pa.merge(pb, on=["window", "signal_line"], how="outer", suffixes=("_a", "_b"))
    m = m.astype(object).where(m.notna(), "")
    # D23: a bilingual edition is a translation (flagged), so kinds are compared with bilingual = translation
    norm = lambda k: k.replace({"bilingual": "translation"})  # noqa: E731
    m["same_kind"] = norm(m.kind_a) == norm(m.kind_b)
    m["same_binary"] = m.kind_a.isin(TRANSLATIONISH) == m.kind_b.isin(TRANSLATIONISH)
    num = lambda c: pd.to_numeric(m[c], errors="coerce")  # noqa: E731
    m["same_range"] = ((num("start_line_a") - num("start_line_b")).abs() <= START_TOL) & \
                      ((num("end_line_a") - num("end_line_b")).abs() <= END_TOL)
    m["start_line"] = pd.concat([num("start_line_a"), num("start_line_b")], axis=1).min(axis=1)
    m["end_line"] = pd.concat([num("end_line_a"), num("end_line_b")], axis=1).max(axis=1)
    m["same_source"] = m.source_language_inferred_a == m.source_language_inferred_b
    m["unsure"] = (m.certainty_a == "unsure") | (m.certainty_b == "unsure")
    missing = lambda k: k.isin(["", "unassigned"])  # noqa: E731
    m["skipped"] = missing(m.kind_a) | missing(m.kind_b)
    # Translation status is decided by the kind alone; range disagreements go to the boundary rules (not review).
    m["review"] = (~m.same_kind | m.unsure) & ~m.skipped
    m["range_disputed"] = m.same_kind & ~m.same_range
    m["decision"] = m.kind_a.where(m.same_kind & ~m.unsure, "REVIEW").where(~m.skipped, "SKIPPED")
    print(f"windows compared: {len(common)}; signal lines: {len(m)}")
    for c in ("same_kind", "same_binary", "same_range", "same_source", "unsure", "skipped", "range_disputed",
              "review"):
        print(f"  {c:12s} {m[c].mean():.1%}")
    print("kind pairs where they differ:")
    print(m[~m.same_kind].groupby(["kind_a", "kind_b"]).size().sort_values(ascending=False).head(10))
    print(f"decided automatically: {(~m.review & ~m.skipped).mean():.1%}  (skipped lines are re-asked: "
          f"see --reask)")
    if x.out:
        m.to_csv(x.out, index=False, lineterminator="\n")
    if x.reask:
        for col, path in (("kind_a", x.a), ("kind_b", x.b)):
            ids = sorted(set(m[missing(m[col])].window))
            f = f"{x.reask}_{Path(path).stem}.txt"
            Path(f).write_text("\n".join(ids) + "\n", encoding="utf-8")
            print(f"{len(ids)} windows to re-ask for {Path(path).stem} -> {f}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
