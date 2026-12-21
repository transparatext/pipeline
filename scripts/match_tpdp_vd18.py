"""Match the 473 TPDP translations to VD18 records (title + year), for the M1 test of the resolver.

    uv run python -m scripts.match_tpdp_vd18
Output: data/interim/tpdp_vd18_match.csv (one row per TPDP item: best VD18 record, score, match class).
Title similarity: max of (a) difflib ratio, (b) 0.95 if the first 25 key letters of the shorter title occur in
the longer one (VD18 titles often start with the author's name), (c) 0.95 if a short TPDP title and the
author's surname both occur in the VD18 title ("Predigten" + "Blair" in "Hugo Blairs Predigten"). Year: ±1.
"""
import difflib
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import title_key

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)


def surname_key(author) -> str:
    """'Blair, Hugo' -> 'blair'; 'Ulloa, Antonio; Jorge, Juan' -> 'ulloa'; '?'/'Anonym' -> ''."""
    a = str(author or "").split(";")[0].split(",")[0].strip()
    k = title_key(a)
    return "" if len(k) < 4 or k in ("anonym", "anonymous", "various", "nan") else k[:8]


def sim(a: str, b: str, surname: str = "") -> float:
    s, l = sorted((a, b), key=len)
    contained = len(s) >= 15 and s[:25] in l
    # short titles ("Predigten"): accept if the TPDP title and the author's surname both occur in the VD18 title
    short_with_author = bool(surname) and len(a) >= 6 and a[:30] in b and surname in b
    return max(0.95 if contained or short_with_author else 0.0,
               difflib.SequenceMatcher(None, a[:80], b[:80]).ratio())


def main() -> None:
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db[db["TP ID (new)"].notna()].copy()
    db["y"] = pd.to_numeric(db["Year (of translation)"], errors="coerce")
    r = pd.read_csv(ROOT / "data/interim/records_vd.csv", dtype={"year": "Int64"}, low_memory=False)
    by_year = {y: g for y, g in r[r.source == "VD18"].groupby("year")}
    rows = []
    for t in db.itertuples():
        k = title_key(t.Title)
        sn = surname_key(t.Author)
        best = (0.0, None, None)
        if not pd.isna(t.y) and k:
            for yy in (t.y, t.y - 1, t.y + 1):
                for c in by_year.get(int(yy), pd.DataFrame()).itertuples():
                    s = sim(k, str(c.title_key), sn)
                    if s > best[0] + 1e-3:
                        best = (s, c, yy)
        c = best[1]
        rows.append({"tp_id": t._3, "tp_preface": t.Preface, "year": t.y, "title": t.Title,
                     "score": round(best[0], 2), "year_diff": (best[2] - t.y) if c is not None else "",
                     "vd18_record": c.record_id if c is not None else "",
                     "vd18_number": c.vd_number if c is not None else "",
                     "vd18_title": c.title if c is not None else ""})
    m = pd.DataFrame(rows)
    m["match"] = pd.cut(m.score, [-1, 0.75, 0.9, 1.01], labels=["none", "possible", "probable"]).astype(str)
    m.loc[m.year > 1800, "match"] = "after_vd18"
    m.to_csv(ROOT / "data/interim/tpdp_vd18_match.csv", index=False, lineterminator="\n")
    print(m.match.value_counts().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
