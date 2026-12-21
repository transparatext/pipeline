"""Series tables of contents (D31, David 2026-11-30): which work is in which numbered volume of a series, and
which works an MK batch announcement ("41s bis 48s Bdchn.") covers.

    uv run python -m pipeline.mk_series_toc       # after pipeline.mk_series --harvest

1. **TOC** from the K10plus volume records (`series_volumes_v1.csv`): the series statement's numbering
   ("Römische Prosaiker in neuen Uebersetzungen ; 43", "Taschenbibliothek … ; Nr. 127-134, 157") gives the
   number(s) of each volume record; the record gives work, author, translators, year. Hierarchical numberings
   ("Theil 3, Bd 4", "7,3") are left out for now. Output: data/interim/series_toc_v1.csv (series, number → record).
2. **Batch announcements**: the numbers in an MK series record (pass-B `volumes`, else the entry text): ranges
   ("41 bis 48", "65-72"), lists ("143 u. 144", "79. 80"). OCR turns the ordinal ending (41s, 41ſ, 41r) into a
   digit — "418 bis 488" is 41s bis 48s — so when both ends of a range (or all numbers of a list) end in 8 or 3
   and stripping that digit gives numbers the TOC knows while the raw ones are beyond the series' highest number,
   the digit is stripped. Each number is resolved against the TOC. Output: data/interim/mk_series_batch_works_v1.csv
   (MK record → number → K10plus record), reports/mk_series_toc.md (coverage per series).
This is David's dissertation method (series tables of contents × volume numbers), with K10plus as the table.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from pipeline.mk_series import SERIES
from pipeline.mk_variant import pass_b_frame

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
VOL = ROOT / "data/interim/series_volumes_v1.csv"
TAGS = ROOT / "data/interim/mk_series_tags_v1.csv"
OUT_TOC = ROOT / "data/interim/series_toc_v1.csv"
OUT_BATCH = ROOT / "data/interim/mk_series_batch_works_v1.csv"
REPORT = ROOT / "reports/mk_series_toc.md"
NAMES = {sid: [s.lower() for s in sers] for sid, _, _, _, sers, *_ in SERIES}


def numbers_in(spec: str) -> list[int]:
    """'Nr. 127-134, 157, 158' -> [127..134, 157, 158]; '43' -> [43]; hierarchical ('Theil 3, Bd 4', '7,3') -> []."""
    s = spec.strip()
    m = re.search(r"(?i)\b(?:no|nr|nro)\.?\s*([\d\s,\-–]+)", s)
    if m:
        s = m.group(1)
    elif re.search(r"(?i)theil|th\.|bd|band|abth|,\s*\d", s) or not re.fullmatch(r"\s*\d{1,4}\s*", s):
        return []
    out = []
    for part in re.split(r"\s*,\s*", s):
        r = re.fullmatch(r"\s*(\d{1,4})\s*[-–]\s*(\d{1,4})\s*", part)
        if r and int(r.group(1)) <= int(r.group(2)) <= int(r.group(1)) + 60:
            out += list(range(int(r.group(1)), int(r.group(2)) + 1))
        elif re.fullmatch(r"\s*\d{1,4}\s*", part):
            out.append(int(part))
    return out


def build_toc(v: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for r in v.itertuples(index=False):
        for part in str(r.series_statement).split(" || "):
            name, _, spec = part.partition(";")
            if not spec or not any(n[:20] in name.lower().replace("ü", "ue") or n[:20] in name.lower()
                                   for n in NAMES[r.series_id]):
                continue
            for n in numbers_in(spec):
                rows.append({"series_id": r.series_id, "number": n, "ppn": r.ppn, "title": r.title,
                             "author": r.author, "contributors": r.contributors, "year": r.year})
    return pd.DataFrame(rows).drop_duplicates(["series_id", "number", "ppn"])


def mk_groups(text: str, volumes_field: bool) -> list[list[int]]:
    """Groups of raw numbers announced in an MK series record: each range ("41 bis 48", "65-72") is one group, the
    remaining numbers another. In the pass-B `volumes` field every number counts except edition numbers
    ("3. Aufl."); in the entry text only ranges and "No./Nr." numbers count."""
    t = re.sub(r"\d+\s*[.)]?\s*(?:te|ter|tes)?\s*(?:aufl|ausg|ed\b)", " ", text, flags=re.I)
    t = re.sub(r"(?<=\d)[rtsſ]\b", "", t)            # 41r, 41s, 41ſ -> 41 (when the OCR kept the letter)
    groups = [[int(a), int(b)] for a, b in re.findall(r"(\d{1,4})\.?\s*(?:bis|-|–)\s*(\d{1,4})", t)]
    rest = re.sub(r"(\d{1,4})\.?\s*(?:bis|-|–)\s*(\d{1,4})", " ", t)
    if volumes_field:
        singles = [int(x) for x in re.findall(r"\b(\d{1,4})\b", rest)]
    else:
        singles = [int(x) for x in re.findall(r"(?i)\b(?:no|nr)\.?\s*(\d{1,4})", rest)]
    return [("range", g) for g in groups] + ([("list", singles)] if singles else [])


def explicit_ordinal(text: str) -> bool:
    """The record writes ordinals with their letter somewhere ("30s", "41r", "13s"): its numbers are ordinals."""
    return bool(re.search(r"\d[rsſ]\b", text))


def readings(nums: list[int], ordinal_hint: bool) -> list[list[int]]:
    """The raw numbers, and — when all end in 8 or 3 (OCR of the ordinal s/ſ) — the numbers without that digit."""
    out = [nums]
    if nums and all(n % 10 in (3, 8) and n >= 10 for n in nums):
        out.append([n // 10 for n in nums])
        if ordinal_hint:
            out.reverse()
    return out


def pick(cands: list[list[int]], kind: str, year_of: dict[int, int], cat_year: int) -> list[int]:
    """The reading whose TOC volumes were printed closest to the catalogue year (unknown numbers cost 15 years)."""
    best, cost_best = [], None
    for c in cands:
        nums = list(range(c[0], c[1] + 1)) if kind == "range" and c[0] <= c[1] <= c[0] + 120 else (
            [] if kind == "range" else c)
        if not nums:
            continue
        cost = sum(abs(year_of[n] - cat_year) if n in year_of else 15 for n in nums) / len(nums)
        if cost_best is None or cost < cost_best - 0.5:
            best, cost_best = nums, cost
    return best


def main() -> None:
    v = pd.read_csv(VOL, dtype=str, keep_default_na=False)
    v = v[(v.in_period == "True") & (v.in_series_years == "True") & (v.statement_match == "True")]
    toc = build_toc(v)
    toc.to_csv(OUT_TOC, index=False, lineterminator="\n")
    tags = pd.read_csv(TAGS, dtype=str, keep_default_na=False)
    f = pass_b_frame()
    f["rec_id"] = f.entry_id + "#" + f.book_no.str.replace(r"\.0$", "", regex=True)
    b = tags.merge(f[["rec_id", "volumes", "entry_text"]], on="rec_id", how="left").fillna("")
    rows, summary = [], []
    for sid, g in b.groupby("series_id"):
        t = toc[toc.series_id == sid]
        known = set(t.number)
        top = max(known) if known else 0
        by_n = t.groupby("number")
        n_rec = n_with = n_res = 0
        year_of = {}
        for n, yy in zip(t.number, pd.to_numeric(t.year, errors="coerce")):
            if pd.notna(yy):
                year_of[n] = min(year_of.get(n, 9999), int(yy))
        for r in g.itertuples(index=False):
            cat_year = int(r.catalogue[:4])
            src, is_vol = (r.volumes, True) if re.search(r"\d", r.volumes) else (r.entry_text[:400], False)
            hint = explicit_ordinal(src)
            nums = []
            for kind, raw in mk_groups(src, is_vol):
                nums += pick(readings(raw, hint), kind, year_of, cat_year)
            nums = sorted(set(n for n in nums if 0 < n <= max(top, 1) * 1.2 + 5))
            n_rec += 1
            n_with += bool(nums)
            for n in nums:
                hit = by_n.get_group(n) if n in known else None
                n_res += hit is not None
                rows.append({"rec_id": r.rec_id, "catalogue": r.catalogue, "series_id": sid, "batch": r.batch,
                             "number": n, "resolved": hit is not None,
                             "ppn": hit.ppn.iloc[0] if hit is not None else "",
                             "work": hit.title.iloc[0][:150] if hit is not None else "",
                             "author": hit.author.iloc[0] if hit is not None else "",
                             "translators": hit.contributors.iloc[0][:150] if hit is not None else ""})
        summary.append({"series_id": sid, "toc_numbers": len(known), "highest": top, "mk_records": n_rec,
                        "with_numbers": n_with, "numbers_announced": sum(1 for x in rows if x["series_id"] == sid),
                        "resolved_to_a_work": n_res})
    out = pd.DataFrame(rows)
    out.to_csv(OUT_BATCH, index=False, lineterminator="\n")
    S = pd.DataFrame(summary)
    toc_tab = toc.groupby("series_id").agg(numbers=("number", "nunique"), records=("ppn", "nunique"),
                                           highest=("number", "max")).reset_index()

    def md(df):
        lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
        return "\n".join(lines + ["| " + " | ".join(str(x) for x in r) + " |" for r in df.itertuples(index=False)])

    ex = out[out.resolved].drop_duplicates("rec_id").head(12)
    REPORT.write_text("\n".join([
        "# Series tables of contents × MK volume numbers (`pipeline/mk_series_toc.py`, D31)", "",
        "TOC = K10plus volume records with a series number (hierarchical numberings left out).", "",
        md(toc_tab), "",
        "## MK series records: numbers announced and resolved to a work", "", md(S), "",
        "## Examples", "", md(ex[["catalogue", "series_id", "number", "work", "author", "translators"]]), "",
        "_Caveats:_ a number resolves to the first K10plus record with that number (later reprints of a number"
        " can carry another work in a re-numbered series); OCR ordinal fix is a heuristic (see docstring).",
    ]) + "\n", encoding="utf-8")
    print(S.to_string(index=False))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
