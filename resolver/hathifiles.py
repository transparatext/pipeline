"""HathiTrust as an offline catalogue (D54 idea 3, 2026-12-08).

HathiTrust holds the Google scans of the US libraries that own many of the MK translations we miss (Harvard,
Columbia, Chicago, California: owner IDs in Google Books). Its search pages and catalogue sit behind a Cloudflare
challenge, which we do not solve (D40). HathiTrust publishes its whole catalogue as one tab-separated file, the
**HathiFiles** (`hathi_full_YYYYMMDD.txt.gz`, ≈ 1 GB, one row per volume), from
https://www.hathitrust.org/member-libraries/resources-for-librarians/data-resources/hathifiles/
— David downloads it once in the browser (any folder; `cache/hathifiles/` is git-ignored). The column order below was
checked against HathiTrust's header file `hathi_field_list.txt` on 2026-12-08 (same 26 names, same order); a copy of
that file beside the data file is checked again.

    uv run python -m resolver.hathifiles cache/hathifiles/hathi_full_20261201.txt.gz

writes `data/interim/hathi_ger_1690_1870.csv.gz` (German-language books dated 1690–1870 since 2026-12-09; 1740–1840 before, with a full-view flag);
`resolver.mk_find --hathi` then searches it offline (a route of its own beside ÖNB and swisscovery). Rows are read with the column order of
the HathiFiles description (26 columns, no header); a file with another column count stops the run.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import re
import sys
from pathlib import Path

import pandas as pd

from pipeline.llm import log

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
YEARS = (1690, 1870)   # 2026-12-09: wider, for the copy search before 1750 and after 1830 (was 1740–1840)
OUT = ROOT / "data" / "interim" / f"hathi_ger_{YEARS[0]}_{YEARS[1]}.csv.gz"   # gzipped: tens of MB as plain text
OLD = ROOT / "data" / "interim" / "hathi_ger_1740_1840.csv.gz"     # the first extract (2026-12-08): used until then


def extract_path() -> Path:
    """The extract to search: the wide one once written, else the first (1740–1840)."""
    return OUT if OUT.exists() else OLD
COLS = ["htid", "access", "rights", "ht_bib_key", "description", "source", "source_bib_num", "oclc_num", "isbn",
        "issn", "lccn", "title", "imprint", "rights_reason_code", "rights_timestamp", "us_gov_doc_flag",
        "rights_date_used", "pub_place", "lang", "bib_fmt", "collection_code", "content_provider_code",
        "responsible_entity_code", "digitization_agent_code", "access_profile_code", "author"]
KEEP = ["htid", "access", "rights", "ht_bib_key", "description", "source", "oclc_num", "title", "imprint",
        "rights_date_used", "author", "digitization_agent_code"]
FULL_VIEW = {"pd", "pdus", "cc-zero", "cc-by-4.0", "cc-by-3.0"}   # pdus: full view in the US only


def year(row: dict) -> int | None:
    y = row["rights_date_used"]
    if y.isdigit() and y != "9999":
        return int(y)
    m = re.search(r"1[5-9]\d\d", row["imprint"])
    return int(m.group(0)) if m else None


def check_header(path: Path) -> None:
    """If HathiTrust's header file (`hathi_field_list.txt`) lies beside the data file, the columns must match COLS."""
    h = path.parent / "hathi_field_list.txt"
    if h.exists():
        got = h.read_text(encoding="utf-8").strip().split("\t")
        if got != COLS:
            raise SystemExit(f"{h.name} lists other columns than expected:\n{got}\nexpected:\n{COLS}")
        log(f"{h.name}: column order confirmed")
    else:
        log(f"no {h.name} beside the file: column order as checked on 2026-12-08 (the first rows are checked too)")


def extract(path: Path) -> pd.DataFrame:
    check_header(path)
    csv.field_size_limit(sys.maxsize)
    rows, n = [], 0
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f:
        for n, r in enumerate(csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE), 1):
            if len(r) != len(COLS):
                if n <= 5:
                    raise SystemExit(f"{path.name}: row {n} has {len(r)} columns, expected {len(COLS)}: {r[:4]}")
                continue
            d = dict(zip(COLS, r))
            if d["lang"] != "ger" or d["bib_fmt"] != "BK":
                continue
            y = year(d)
            if y is None or not YEARS[0] <= y <= YEARS[1]:
                continue
            rows.append({k: d[k] for k in KEEP} | {"year": y, "full_view": d["rights"] in FULL_VIEW})
            if n % 2_000_000 == 0:
                log(f"  {n:,} rows read, {len(rows):,} kept | $0 (no model calls)")
    out = pd.DataFrame(rows)
    log(f"{path.name}: {n:,} rows, {len(out):,} German books {YEARS[0]}–{YEARS[1]} "
        f"({out.full_view.sum():,} full view, {out.ht_bib_key.nunique():,} records)")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", type=Path)
    a = ap.parse_args()
    out = extract(a.file)
    out.to_csv(OUT, index=False, lineterminator="\n")
    log(f"written {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
