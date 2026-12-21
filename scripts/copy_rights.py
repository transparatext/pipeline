"""Rights and attribution of every surveyed copy, from the manifests already in the cache (D60, 2026-12-10).

    uv run python -m scripts.copy_rights                     # cache only: $0, no network
    uv run python -m scripts.copy_rights --fetch --providers "BSB München (MDZ)"   # fetch manifests not cached (polite)

Reads every `data/interim/*survey_books.csv` / `*survey_copies.csv` (one row per surveyed copy), finds each copy's
manifest (or METS / HAB facsimile list) in the cache where the survey left it (`cache/iiif/`, gzipped or plain; MDZ
also `cache/manifests/<bsb>.json`; SBB's METS in `cache/mets/`), and reads the library's rights statement with
`resolver.rights`. Rows the surveys wrote themselves since 2026-12-10 (`*_survey_rights.csv`) are taken as they are.

Output: `data/interim/copy_rights.csv` (one row per manifest) and `reports/copy_rights.md` (classes per library).
`status`: ok / not_cached (run with --fetch) / unreadable. The survey of MDZ copies never cached its manifests, so MDZ
needs `--fetch` (≈ 1 s per manifest at MDZ's pace).
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import re
import time
from datetime import date
from pathlib import Path

import pandas as pd

from pipeline.llm import progress
from resolver import net, rights
from resolver.survey import CACHE, get

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
OUT = INTERIM / "copy_rights.csv"
REPORT = ROOT / "reports" / "copy_rights.md"
COLS = ["manifest", "provider", "n_records", "status", *rights.FIELDS, "read_on"]


def cache_path(url: str, kind: str) -> Path:
    return CACHE / kind / hashlib.sha256(url.encode()).hexdigest()[:24]


def cached(url: str) -> str | None:
    """The cached manifest / METS text of `url`, wherever the pipeline put it; None if it was never fetched."""
    for p in (cache_path(url, "iiif"),
              *([CACHE / "manifests" / f"{m.group(1)}.json"] if (m := re.search(r"(bsb\d{8})", url)) else [])):
        t = net.read_cached(p)
        if t is not None and t != "\0404":
            return t
    return None


def sbb_mets(manifest: str) -> str | None:
    """SBB's METS (logical types, rights) beside its IIIF manifest, from the cache."""
    if m := re.search(r"content\.staatsbibliothek-berlin\.de/dc/(PPN[\dX]+)", manifest):
        t = net.read_cached(cache_path(f"https://content.staatsbibliothek-berlin.de/dc/{m.group(1)}.mets.xml", "mets"))
        return t if t and t != "\0404" else None
    return None


def copies() -> pd.DataFrame:
    frames = []
    for f in sorted(glob.glob(str(INTERIM / "*survey_books.csv")) + glob.glob(str(INTERIM / "*survey_copies.csv"))):
        d = pd.read_csv(f, dtype=str, usecols=lambda c: c in ("record_id", "provider", "manifest")).fillna("")
        frames.append(d[d.manifest != ""])
    d = pd.concat(frames, ignore_index=True)
    return (d.groupby("manifest").agg(provider=("provider", "first"), n_records=("record_id", "nunique"))
            .reset_index())


def read_one(manifest: str, fetch: bool) -> dict:
    raw = cached(manifest)
    if raw is None and fetch:
        raw = get(manifest, "iiif")                     # cached for next time, gzipped (resolver.net.COMPRESSED)
    if raw is None:
        return {"status": "not_cached"}
    try:
        row = rights.from_raw(raw, manifest)
    except Exception:  # noqa: BLE001 - one odd file is one row, not a failed run
        return {"status": "unreadable"}
    if mets := sbb_mets(manifest):
        row = rights.merge(row, rights.from_mets(mets))
    return {"status": "ok" if row.get("rights_from") != "unreadable" else "unreadable", **row}


def report(df: pd.DataFrame) -> str:
    t = (df.assign(cls=df.rights_class.where(df.status == "ok", df.status))
         .pivot_table(index="provider", columns="cls", values="manifest", aggfunc="count", fill_value=0))
    lines = [f"# Rights of the surveyed copies ({date.today().isoformat()}; `scripts/copy_rights.py`, D60)", "",
             "Manifests per library and rights class as the library states it (`rights_class` is our reading; the raw",
             "statement is in `data/interim/copy_rights.csv`). `not_cached`: the manifest was never cached (MDZ: run",
             "with `--fetch`). Classes: cc0, pdm (public domain mark), cc-by…, rs-<rightsstatements.org>, stated (text",
             "only), unknown (nothing stated).", "",
             "| Library | " + " | ".join(t.columns) + " |", "|---|" + "---:|" * len(t.columns)]
    lines += [f"| {lib} | " + " | ".join(str(v) for v in row) + " |" for lib, row in t.iterrows()]
    top = (df[df.status == "ok"].groupby(["provider", "rights_class", "rights_uri"]).size().rename("n").reset_index()
           .sort_values(["provider", "n"], ascending=[True, False]).groupby("provider").head(3))
    lines += ["", "## Most common statement per library", "", "| Library | Class | URI | Manifests |", "|---|---|---|---:|"]
    lines += [f"| {r.provider} | {r.rights_class} | {r.rights_uri} | {r.n} |" for r in top.itertuples()]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fetch", action="store_true", help="fetch manifests that are not cached (network, polite)")
    ap.add_argument("--providers", help="with --fetch: only these libraries (comma-separated)")
    a = ap.parse_args()
    c = copies()
    old = pd.read_csv(OUT, dtype=str).fillna("") if OUT.exists() else pd.DataFrame(columns=COLS)
    known = dict(zip(old.manifest, old.to_dict("records")))
    surveyed = {}                                       # rows the surveys wrote themselves (survey_all, D60)
    for f in sorted(glob.glob(str(INTERIM / "*survey_rights.csv"))):
        for r in pd.read_csv(f, dtype=str).fillna("").to_dict("records"):
            surveyed[r["manifest"]] = r
    want = set(a.providers.split(",")) if a.providers else None
    rows, t0, n = [], time.time(), len(c)
    print(f"copy_rights: {n} manifests; fetch {'on' if a.fetch else 'off'}", flush=True)
    for i, r in enumerate(c.to_dict("records"), 1):
        m = r["manifest"]
        prev = known.get(m)
        if m in surveyed:
            res = {"status": "ok", **{k: surveyed[m].get(k, "") for k in rights.FIELDS}}
        elif prev and prev.get("status") == "ok":
            res = {k: prev.get(k, "") for k in ("status", *rights.FIELDS)}
        else:
            res = read_one(m, a.fetch and (want is None or r["provider"] in want))
        stamp = prev.get("read_on") if prev and prev.get("status") == res["status"] == "ok" else date.today().isoformat()
        rows.append({**r, **{k: "" for k in rights.FIELDS}, **res, "read_on": stamp})
        if i % 2000 == 0 or i == n:
            print("  " + progress(i, n, t0), flush=True)
    df = pd.DataFrame(rows).reindex(columns=COLS).fillna("")
    df.to_csv(OUT, index=False, lineterminator="\n")
    REPORT.write_text(report(df), encoding="utf-8")
    print(df.status.value_counts().to_string())
    print(f"→ {OUT.relative_to(ROOT)}, {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
