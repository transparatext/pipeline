"""Blind label sheet for the lines NOT decided by model agreement: a fixed-seed sample of tie-break and
unresolved lines from data/interim/mk_decisions_v4.csv. Measures how good the tie-breaker is and what the
unresolved lines are, before deciding whether to pay for a stronger model.

    uv run python -m scripts.mk_label_sheet_tiebreak --n-tiebreak 50 --n-unresolved 30
Output: data/gold/mk_labels_tiebreak_todo.csv (same columns and values as the earlier sheets).
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from scripts.mk_label_sheet import WINDOWS, context

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
SEED = 1830


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-tiebreak", type=int, default=50)
    ap.add_argument("--n-unresolved", type=int, default=30)
    a = ap.parse_args()
    W = {w["window_id"]: w for w in map(json.loads, WINDOWS.open(encoding="utf-8"))}
    d = pd.read_csv(ROOT / "data/interim/mk_decisions_v4.csv", dtype=str, low_memory=False).fillna("")
    labelled = set()
    for f in ("mk_labels_v1.csv", "mk_labels_heldout_v1.csv"):
        g = pd.read_csv(ROOT / "data/gold" / f, dtype=str)
        labelled |= set(zip(g.window, g.signal_line))
    d = d[[(w, s) not in labelled for w, s in zip(d.window, d.signal_line)]]
    pick = pd.concat([d[d.basis == "tiebreak"].sample(a.n_tiebreak, random_state=SEED),
                      d[d.basis == "unresolved"].sample(a.n_unresolved, random_state=SEED)])
    pick = pick.sample(frac=1, random_state=SEED)  # shuffle: blind to group
    rows = []
    for r in pick.itertuples():
        w, s = W[r.window], int(r.signal_line)
        lo = int(float(r.start_line)) if r.start_line else s
        hi = int(float(r.end_line)) if r.end_line else s
        rows.append({"item": len(rows) + 1, "window": r.window, "signal_line": s, "catalogue": w["catalogue"],
                     # the line to judge is marked "=>", other signal lines ">>", the proposed entry "|"
                     "text": "\n".join("=>" + ln[2:] if ln[2:].split(" ", 1)[0] == str(s) else ln
                                       for ln in context(w, min(lo, s), max(hi, s), pad=3).split("\n")),
                     "label_kind": "", "label_range_ok": "", "note": ""})
    out = ROOT / "data/gold/mk_labels_tiebreak_todo.csv"
    pd.DataFrame(rows).to_csv(out, index=False, lineterminator="\n")
    print(f"{len(rows)} items ({a.n_tiebreak} tie-break, {a.n_unresolved} unresolved, shuffled) -> {out}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
