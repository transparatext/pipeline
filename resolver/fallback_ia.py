"""Fallback source: Internet Archive. Search by title words + year (±1) for records without a reachable copy.

    uv run python -m resolver.fallback_ia --record-ids FILE --out data/interim/tpdp_ia.csv
    uv run python -m resolver.fallback_ia --tpdp-ids FILE --out data/interim/tpdp_ia_tp.csv   # by TPDP title
A hit counts as `probable` when the title similarity (same title_key logic as the VD ingest) is >= 0.85.
"""
import argparse
import difflib
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from pipeline.ingest_vd import title_key
from resolver import net
from resolver.tpdp import tpdp_records

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
CACHE = ROOT / "cache" / "ia"
UA = "transparatext/0.1 (research project; polite client)"
STOP = {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "ein", "eine",
        "einer", "eines", "zu", "zur", "zum", "in", "im", "auf", "über", "ueber", "für", "fuer", "nach", "durch"}


def search(q: str) -> list[dict]:
    url = ("https://archive.org/advancedsearch.php?q=" + quote(q) +
           "&fl[]=identifier&fl[]=title&fl[]=year&fl[]=date&fl[]=language&fl[]=creator&rows=20&output=json")
    path = CACHE / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
    if not path.exists():
        # resolver.net: 1 request/s per host; waits out a lost network (back-off up to 5 min, no limit) and 429/5xx
        r = net.fetch(url)
        if r is None:
            return []
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(r.text, encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))["response"]["docs"]


def words(title: str, n: int = 5) -> list[str]:
    w = [x for x in re.findall(r"[A-Za-zÄÖÜäöüß]{3,}", title) if x.lower() not in STOP]
    return w[:n]


def main() -> None:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--record-ids", help="file of records_vd record_ids")
    src.add_argument("--tpdp-ids", help="file of TPDP ids: title, author, year from TPDP.xlsx")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.record_ids:
        ids = set(Path(a.record_ids).read_text(encoding="utf-8").split())
        recs = pd.read_csv(ROOT / "data/interim/records_vd.csv", dtype=str, low_memory=False).fillna("")
        recs = recs[recs.record_id.isin(ids)]
    else:
        recs = tpdp_records(set(Path(a.tpdp_ids).read_text(encoding="utf-8").split()))
    rows = []
    for r in recs.itertuples():
        w = words(r.title)
        y = int(r.year) if r.year.isdigit() else None
        if not w or not y:
            rows.append({"record_id": r.record_id, "status": "no_query"})
            continue
        q = " AND ".join(f'title:("{x}")' for x in w[:4]) + f" AND year:[{y - 1} TO {y + 1}] AND mediatype:texts"
        docs = search(q)
        best = (0.0, None)
        for d in docs:
            s = difflib.SequenceMatcher(None, title_key(r.title)[:80], title_key(str(d.get("title")))[:80]).ratio()
            s = max(s, 0.9 if title_key(str(d.get("title")))[:25] in title_key(r.title) else 0)
            if s > best[0]:
                best = (s, d)
        d = best[1] or {}
        rows.append({"record_id": r.record_id, "title": r.title[:120], "year": y, "n_hits": len(docs),
                     "score": round(best[0], 2), "ia_identifier": d.get("identifier", ""),
                     "ia_title": str(d.get("title", ""))[:120], "ia_year": d.get("year", ""),
                     "status": "probable" if best[0] >= 0.85 else "possible" if best[0] >= 0.7
                     else "none"})
    out = pd.DataFrame(rows)
    out.to_csv(a.out, index=False, lineterminator="\n")
    print(out.status.value_counts().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
