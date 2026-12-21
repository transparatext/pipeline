"""Which volume of a multi-volume work is the right copy (rebuilder fix 2, 2026-12-09; D58).

    uv run python -m resolver.volumes --years      # K10plus year of every volume record we may choose between

A K10plus match to a multi-volume work lists copies of several volumes (volume records, level MV). Until now the copy
step took the first in file order (`survey_all.pick`) or in set order (`scripts/tpdp_funnel.py`): an arbitrary volume.
On the 26 checked tuning sets, 2 were the wrong volume (1772_002: volume 10,1 taken, David transcribed 7,1 of 1772;
1833_003: volume 3 taken). The rule now (`rank`), per record:
1. a volume printed in the record's year (the translation's year in TPDP, the catalogue year in the MK);
2. else the first volume;
3. else a volume printed within a year of it;
4. else the lowest volume number; copies without a volume label last; ties in input order.

Volume number and year come from the copy's volume label ("7,1", "3.1781", "Fünfter Theil", "Tome sixième", "VII.
Band", an MDZ manifest label ending ". 10,1") and, where the label has no year, from the volume's K10plus record
(`--years` → data/interim/k10_volume_years.csv; ~760 records, 1 request/s, cached in cache/k10plus).
"""
from __future__ import annotations

import argparse
import re
import time

import pandas as pd

from pipeline.llm import ROOT, progress

INTERIM = ROOT / "data" / "interim"
YEARS = INTERIM / "k10_volume_years.csv"
YEAR = re.compile(r"(?<!\d)(1[5-8]\d\d)(?!\d)")
ORDINALS = {
    1: r"erste?[rns]?|premier|premiere|première|primus|prima|first|i\b",
    2: r"zwey?te?[rns]?|andere?[rns]?|second|seconde|deuxi[eè]me|secundus|secunda|alter",
    3: r"dritte?[rns]?|troisi[eè]me|tertius|tertia|third",
    4: r"vierte?[rns]?|quatri[eè]me|quartus|quarta|fourth",
    5: r"f[üu]e?nfte?[rns]?|cinqui[eè]me|quintus|quinta|fifth",
    6: r"sechste?[rns]?|sixi[eè]me|sextus|sexta|sixth",
    7: r"siebe?n?te?[rns]?|septi[eè]me|septimus|seventh",
    8: r"achte?[rns]?|huiti[eè]me|octavus|eighth",
    9: r"neunte?[rns]?|neuvi[eè]me|nonus|ninth",
    10: r"zehnte?[rns]?|dixi[eè]me|decimus|tenth",
}
ROMAN = re.compile(r"(?<![A-Za-z])([IVXL]{1,6})(?![A-Za-z])")
ROMAN_V = {"I": 1, "V": 5, "X": 10, "L": 50}


def roman(s: str) -> int | None:
    n, prev = 0, 0
    for ch in reversed(s):
        v = ROMAN_V[ch]
        n, prev = (n - v, prev) if v < prev else (n + v, v)
    return n or None


def parse_volume(label: str) -> tuple[tuple[int, ...] | None, int | None]:
    """(volume number as a tuple, e.g. (7, 1); year printed in the label) from a volume label. None where unknown."""
    s = str(label or "").strip()
    year = int(m.group(1)) if (m := YEAR.search(s)) else None
    if m := re.fullmatch(r"\[?(\d{1,3})\]?\.(1[5-8]\d\d)", s):              # K10plus sort key "3.1781"
        return (int(m.group(1)),), int(m.group(2))
    s_noyear = YEAR.sub(" ", s)
    if m := re.search(r"(?<!\d)(\d{1,3})(?:\s*,\s*(\d{1,3}))?(?!\d)", s_noyear):
        return tuple(int(x) for x in m.groups() if x), year
    low = s_noyear.lower()
    if re.search(r"dix-|vingt|zwanzig|zehnte[rns]?\s*und", low):    # compound ordinals (19th, 21st): unknown, not wrong
        return None, year
    for n, pat in ORDINALS.items():
        if re.search(rf"(?<![a-zäöü])(?:{pat})", low):
            return (n,), year
    if (m := ROMAN.search(s_noyear)) and (r := roman(m.group(1))) is not None:
        return (r,), year
    return None, year


def manifest_volume(label: str) -> str:
    """The volume part of an MDZ-style manifest label: 'Title. 10,1, ... subtitle' -> '10,1'; 'Title. 3' -> '3'."""
    s = str(label or "")
    m = None
    for m in re.finditer(r"\.\s+(\d{1,3}(?:\s*,\s*\d{1,3})?)(?=\s*(?:,|$|\.\s))", s):
        pass
    return m.group(1).replace(" ", "") if m else ""


def rank(volume: str, vol_year: int | None, record_year: int | None) -> tuple:
    """Sort key (smaller = better) for one copy of a record (rules 1–4 in the module doc)."""
    num, y = parse_volume(volume)
    y = vol_year or y
    if num is None and y is None:
        return (4, (999,))
    first = num is not None and num[0] == 1
    if record_year and y == record_year:
        tier = 0
    elif first:
        tier = 1
    elif record_year and y and abs(y - record_year) <= 1:
        tier = 2
    else:
        tier = 3
    return (tier, num or (999,))


def year_of(s: str) -> int | None:
    m = YEAR.search(str(s or ""))
    return int(m.group(1)) if m else None


def volume_years() -> dict[str, int]:
    """K10plus PPN -> year of that volume record (from --years)."""
    if not YEARS.exists():
        return {}
    y = pd.read_csv(YEARS, dtype=str).fillna("")
    return {p: int(v) for p, v in zip(y.k10plus_ppn, y.vol_year) if v}


def multi_volume_ppns() -> list[str]:
    """PPNs of the volume records among which a record's copies differ (the MK and TPDP K10plus copy lists)."""
    out = []
    for f, key in (("mk_k10_copies_v1", "rec_id"), ("tpdp_k10_copies", "tp_id")):
        p = INTERIM / f"{f}.csv"
        if not p.exists():
            continue
        c = pd.read_csv(p, dtype=str).fillna("")
        v = c[c.volume != ""]
        n = v.groupby(key).volume.nunique()
        out += v[v[key].isin(n[n > 1].index)].k10plus_ppn.tolist()
    return list(dict.fromkeys(p for p in out if p))


def fetch_years() -> None:
    from resolver import net
    from resolver.k10plus import parse, sru
    ppns = multi_volume_ppns()
    done = set(pd.read_csv(YEARS, dtype=str).k10plus_ppn) if YEARS.exists() else set()
    todo = [p for p in ppns if p not in done]
    print(f"volume years: {len(todo)} K10plus records to read ({len(done)} done before); 1 request/s, cached; "
          "$0 (no model calls)", flush=True)
    t0, last, rows = time.time(), 0.0, []
    for i, p in enumerate(todo, 1):
        try:
            recs = [r for r in parse(sru(f"pica.ppn={p}", max_records=1)) if r["ppn"] == p]
        except (RuntimeError, net.Busy) as exc:
            print(f"{p}: {exc}", flush=True)
            recs = []
        r = recs[0] if recs else {}
        rows.append({"k10plus_ppn": p, "vol_year": r.get("orig_year") or year_of(r.get("year", "")) or "",
                     "vol_label": r.get("vol_label", ""), "vol_sort": r.get("vol_sort", ""),
                     "vol_n": r.get("vol_n", ""), "found": bool(recs)})
        if len(rows) >= 25 or i == len(todo):
            pd.DataFrame(rows).to_csv(YEARS, mode="a", header=not YEARS.exists(), index=False, lineterminator="\n")
            rows = []
        if time.time() - last > 60 or i == len(todo):
            last = time.time()
            print(progress(i, len(todo), t0), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", action="store_true", help="read the K10plus year of each volume record")
    a = ap.parse_args()
    if a.years:
        fetch_years()


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()


def add_rank(c: pd.DataFrame) -> pd.DataFrame:
    """Columns _vt, _vn, _vn2 (sort ascending = better volume) for copies with `volume`, optional `k10plus_ppn`
    (its K10plus year, from --years) and `rec_year` (the record's year)."""
    years = volume_years()
    vt, vn, vn2 = [], [], []
    for r in c.itertuples():
        vy = years.get(str(getattr(r, "k10plus_ppn", "") or ""))
        ry = year_of(getattr(r, "rec_year", ""))
        t, num = rank(str(getattr(r, "volume", "") or ""), vy, ry)
        vt.append(t)
        vn.append(num[0])
        vn2.append(num[1] if len(num) > 1 else 0)
    return c.assign(_vt=vt, _vn=vn, _vn2=vn2)
