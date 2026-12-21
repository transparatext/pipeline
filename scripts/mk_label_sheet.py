"""Make David's M2 label sheet: signal lines from the two-model pilot, with the entry text and the
models' answers hidden, so labels are independent. All disputed lines plus a random sample of agreed
ones (fixed seed), so we can measure both the accuracy of agreed decisions and of the review queue.

    uv run python scripts/mk_label_sheet.py COMPARE.csv --n-agreed 150
Output: data/gold/mk_labels_todo.csv (David fills `label_kind`, `label_start_ok`, `note`)
"""
import argparse
import json
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
WINDOWS = ROOT / "cache" / "mk" / "windows.jsonl"
OUT = ROOT / "data" / "gold" / "mk_labels_todo.csv"  # override with --out
SEED = 1750


def context(w: dict, a: int, b: int, pad: int = 2) -> str:
    rows = []
    for l in w["lines"]:
        if a - pad <= l["i"] <= b + pad:
            mark = ">>" if l["i"] in w["signal_lines"] else ("| " if a <= l["i"] <= b else "  ")
            rows.append(f"{mark}{l['i']} {l['text']}")
    return "\n".join(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("compare")
    ap.add_argument("--n-agreed", type=int, default=150)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    W = {w["window_id"]: w for w in map(json.loads, WINDOWS.open(encoding="utf-8"))}
    m = pd.read_csv(a.compare, dtype=str).fillna("")
    disputed = m[m.review == "True"]
    agreed = m[m.review != "True"].sample(min(a.n_agreed, (m.review != "True").sum()), random_state=SEED)
    s = pd.concat([disputed, agreed]).sample(frac=1, random_state=SEED)  # shuffle: blind to group
    rows = []
    for r in s.itertuples():
        w = W[r.window]
        lo = int(float(r.start_line or r.signal_line))
        hi = int(float(r.end_line or r.signal_line))
        rows.append({"item": len(rows) + 1, "window": r.window, "signal_line": r.signal_line,
                     "catalogue": w["catalogue"], "text": context(w, lo, hi),
                     "label_kind": "", "label_range_ok": "", "note": ""})
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out, index=False, lineterminator="\n")
    print(f"{len(rows)} items ({len(disputed)} disputed, {len(agreed)} agreed) -> {out}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
