"""Parse the `Not found` sheet of data/raw/TPDP.xlsx into one row per sheet row, and mark
probable duplicates, for David to review.

Output: data/interim/not_found_review.csv (regenerable; David's verdicts go in a separate file).

    uv run python scripts/not_found_review.py

Sheet layout (as found 2026-11-27): col 0 = Messkatalog ID (`M17xxxx`, only in the first block
of each decade), col 1 = decade, col 2 = author, col 3 = title. A second, ID-less block per decade
partly repeats the first. Below "Others, to note" are side notes, and one stray row at the end.
"""
import csv
import difflib
import re
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
SRC = ROOT / "data" / "raw" / "TPDP.xlsx"
OUT = ROOT / "data" / "interim" / "not_found_review.csv"
THRESHOLD = 0.9  # title similarity for "probable duplicate"


def cell(v) -> str:
    return "" if pd.isna(v) else str(v).strip()


def key(title: str) -> str:
    t = title.lower().replace("ß", "ss")
    return re.sub(r"[^a-zäöü]", "", t)[:45]


def main() -> None:
    sheet = pd.read_excel(SRC, sheet_name="Not found", header=None)
    recs, section = [], "main"
    for i, r in sheet.iterrows():
        v = [cell(x) for x in r]
        if i == 0 or not any(v):
            continue
        if any(x.startswith("Others, to note") for x in v):
            section = "others_to_note"
            continue
        author, title = (v[2], v[3]) if v[3] else ("", v[2])
        if not v[2] and v[3] and len(v[4]) > len(v[3]) and len(v[4]) > 12:
            author, title = v[3], v[4]  # row shifted one column right (e.g. M175014)
        rec = {"sheet_row": i + 1, "msk_id": v[0] if v[0].startswith("M1") else "",
               "decade": v[1], "author": author, "title": title,
               "section": section, "duplicate_of_row": "", "similarity": "", "flag": "",
               "main_sheet_same_title": ""}
        if re.fullmatch(r"\d{4}_\d{3}", rec["title"]):
            rec["section"], rec["flag"] = "stray", f"points to main-sheet item {rec['title']}"
        recs.append(rec)

    main_recs = [r for r in recs if r["section"] == "main"]
    for j, b in enumerate(main_recs):
        for a in main_recs[:j]:
            if a["duplicate_of_row"] or not key(b["title"]) or b["title"] == "?":
                continue
            sim = difflib.SequenceMatcher(None, key(a["title"]), key(b["title"])).ratio()
            if sim >= THRESHOLD:
                same_dec = a["decade"] == b["decade"]
                b["duplicate_of_row"], b["similarity"] = a["sheet_row"], round(sim, 2)
                b["flag"] = ("probable duplicate" if same_dec else
                             "same title, different decade: re-announcement / other volume / edition?")
                break

    # Same title in the main sheet (another edition/volume found and used instead?).
    db = pd.read_excel(SRC, sheet_name="Translations database")
    main_titles = [(key(cell(t)), cell(i)) for i, t in zip(db["TP ID (new)"], db["Title"]) if cell(i)]
    for r in recs:
        k = key(r["title"])
        if len(k) < 15:  # too generic ("Predigten", "Sämtliche Werke")
            continue
        hits = [i for mk, i in main_titles
                if mk and difflib.SequenceMatcher(None, k, mk).ratio() >= THRESHOLD]
        r["main_sheet_same_title"] = ";".join(hits)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(recs[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(recs)

    main_n = len(main_recs)
    dups = sum(r["flag"] == "probable duplicate" for r in main_recs)
    xdec = sum(r["flag"].startswith("same title") for r in main_recs)
    print(f"{len(recs)} rows: {main_n} main, "
          f"{sum(r['section'] == 'others_to_note' for r in recs)} others-to-note, "
          f"{sum(r['section'] == 'stray' for r in recs)} stray")
    print(f"{sum(bool(r['main_sheet_same_title']) for r in main_recs)} main rows share a title "
          "with a main-sheet item")
    print(f"main: {dups} probable duplicates, {xdec} cross-decade same-title -> "
          f"{main_n - dups} distinct ({main_n - dups - xdec} if cross-decade ones are duplicates too)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
