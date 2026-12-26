"""Score the M2 tie-breaker and candidate keep-rules against David's labels of disputed lines.

    uv run python scripts/mk_score_tiebreak.py

Input: data/gold/mk_labels_tiebreak_v1.csv (converted from the .numbers sheet), data/interim/mk_decisions_v4.csv.
Model A = DeepSeek V4 Flash, B = Claude Haiku 5.5, T = GPT-5.6 Luna (tie-breaker).
Output: reports/mk_tiebreak_score.md
"""
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
g = pd.read_csv(ROOT / "data/gold/mk_labels_tiebreak_v1.csv", dtype=str).fillna("")
g["gold"] = g.label_kind.str.lower().str.strip().replace({"bilingual": "translation"})
g["signal_line"] = g.signal_line.astype(int)
d = pd.read_csv(ROOT / "data/interim/mk_decisions_v4.csv", dtype=str, low_memory=False).fillna("")
d["signal_line"] = d.signal_line.astype(int)
N = d.basis.value_counts()
m = g.merge(d, on=["window", "signal_line"])
n = lambda k: "translation" if k == "bilingual" else k


def rules(x):
    ks = x[["kind_a", "kind_b", "kind_t"]].map(n)
    T, A = ks.eq("translation"), ks.eq("about_translation")
    return {"current: tie-breaker only": x.final_kind.eq("translation"),
            "keep if any model says translation": T.any(axis=1),
            "keep if any says translation or about_translation": (T | A).any(axis=1),
            "DeepSeek alone": ks.kind_a.eq("translation"),
            "Haiku alone": ks.kind_b.eq("translation")}


out = ["# M2: tie-breaker and keep-rules vs David's labels (80 disputed lines)", "",
       f"Population: tiebreak {N.get('tiebreak', 0)}, unresolved {N.get('unresolved', 0)} signal lines.", "",
       "| rule | tiebreak recall | tiebreak false keeps | unresolved recall | unresolved false keeps | est. lines kept |",
       "|---|---|---|---|---|---|"]
for name in rules(m):
    cells, est = [], 0
    for b in ("tiebreak", "unresolved"):
        x = m[m.basis == b]
        k, gt = rules(x)[name], x.gold.eq("translation")
        cells += [f"{(k & gt).sum()}/{gt.sum()}", f"{(k & ~gt).sum()}/{(~gt).sum()}"]
        est += k.mean() * N.get(b, 0)
    out.append(f"| {name} | " + " | ".join(cells) + f" | {est:.0f} |")
t = m[m.basis == "tiebreak"]
out += ["", f"Tie-breaker exact kind accuracy: {(t.gold == t.final_kind).mean():.0%} (n={len(t)}).",
        f"Range: {g.label_range_ok.value_counts().to_dict()}"]
(ROOT / "reports/mk_tiebreak_score.md").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))
