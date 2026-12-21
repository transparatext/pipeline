"""M2: score model outputs against David's labels (data/gold/mk_labels_v1.csv).

    uv run python -m pipeline.mk_score data/interim/mk_entries_v2_<model>.csv [...]

Per model: kind accuracy and translation yes/no accuracy on the labelled signal lines (David's `unclear`
excluded), and the share of lines where the model's own range was judged on David's range verdict
(only meaningful for items whose shown range was the model's).
`bilingual` counts as translation for the yes/no score.
"""
from __future__ import annotations

import json
import sys

import pandas as pd

from pipeline.mk_compare import per_signal_line
from pipeline.paths import DATA
from pipeline.mk_segment import OUT as WINDOWS

GOLD = str(DATA / "data/gold/mk_labels_v1.csv")
YES = {"translation", "bilingual"}


def score(path: str, gold: pd.DataFrame, windows: dict) -> dict:
    df = pd.read_csv(path, dtype=str).fillna("")
    p = per_signal_line(df[df.window.isin(set(gold.window))], windows)
    p["signal_line"] = p.signal_line.astype(int)
    m = gold.merge(p, on=["window", "signal_line"], how="left")
    m = m[m.label_kind != "unclear"]
    m["kind"] = m.kind.fillna("missing")
    return {"model": path.split("mk_entries_")[-1].removesuffix(".csv"), "n": len(m),
            "kind_acc": round((m.kind == m.label_kind).mean(), 3),
            "yesno_acc": round((m.kind.isin(YES) == m.label_kind.isin(YES)).mean(), 3),
            "false_yes": int((m.kind.isin(YES) & ~m.label_kind.isin(YES)).sum()),
            "false_no": int((~m.kind.isin(YES) & m.label_kind.isin(YES)).sum())}


ADJ = str(DATA / "data/gold/mk_label_adjudications.csv")


def load_gold(path: str = GOLD) -> pd.DataFrame:
    """David's labels with later adjudications applied (labels file itself is never edited)."""
    gold = pd.read_csv(path, dtype=str).fillna("")
    gold["signal_line"] = gold.signal_line.astype(int)
    adj = pd.read_csv(ADJ, dtype=str)
    for a in adj.itertuples():
        if a.window in set(gold.window):
            gold.loc[(gold["item"] == a.item) & (gold.window == a.window), a.field] = a.new_value
    return gold


def main() -> None:
    args = sys.argv[1:]
    path = GOLD
    if args and args[0].startswith("--gold="):
        path, args = args[0].split("=", 1)[1], args[1:]
    gold = load_gold(path)
    windows = {w["window_id"]: w for w in map(json.loads, WINDOWS.open(encoding="utf-8"))}
    print(pd.DataFrame([score(p, gold, windows) for p in args]).to_string(index=False))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
