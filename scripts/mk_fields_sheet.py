"""Check sheet for M2 pass B: 40 random pilot entries (one row per extracted book) for David to check.
Each checked field has an ok_ column (y / n / partly) and a fix_ column for the right value.

    uv run python -m scripts.mk_fields_sheet data/interim/mk_fields_v5_deepseek-v4-flash.csv --out data/gold/mk_fields_check_v2_todo.csv
"""
import argparse
from pathlib import Path

import pandas as pd

from pipeline.mk_fields import load_entries, render

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
SEED = 1830
CHECK = ["author", "author_inferred", "title", "translator", "translation_statement", "source_language",
         "source_language_inferred", "target_language", "place", "publisher", "volumes"]
SHOW = ["author_norm", "title_norm", "translator_norm", "author_basis", "source_language_basis",
        "editor_or_reviser", "role_uncertain", "original_title", "format", "edition", "preface_mentioned"]

ap = argparse.ArgumentParser()
ap.add_argument("fields")
ap.add_argument("--out", default=str(ROOT / "data" / "gold" / "mk_fields_check_todo.csv"))
ap.add_argument("--exclude", default=str(ROOT / "data" / "gold" / "mk_fields_check_v1.csv"))
a = ap.parse_args()
f = pd.read_csv(a.fields, dtype=str).fillna("")
if Path(a.exclude).exists():
    f = f[~f.entry_id.isin(set(pd.read_csv(a.exclude, dtype=str).entry_id))]
ents = {e["entry_id"]: e for e in load_entries()}
pick = f[f.entry_id.isin(pd.Series(f.entry_id.unique()).sample(40, random_state=SEED))]
rows = []
for r in pick.itertuples():
    row = {"item": len(rows) + 1, "entry_id": r.entry_id, "book_no": r.book_no, "text": render(ents[r.entry_id]),
           "model_range": f"{r.start_line}-{r.end_line}", "ok_range": "", "fix_range": ""}
    for c in CHECK:
        row[c], row[f"ok_{c}"], row[f"fix_{c}"] = getattr(r, c), "", ""
    for c in SHOW:
        row[c] = getattr(r, c)
    row["note"] = ""
    rows.append(row)
pd.DataFrame(rows).to_csv(a.out, index=False, lineterminator="\n")
print(f"{len(rows)} rows ({pick.entry_id.nunique()} entries) -> {a.out}")
