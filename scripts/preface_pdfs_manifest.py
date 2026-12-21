"""Manifest of the preface PDFs David coded the dissertation from (D46), kept out of git (≈ 1.24 GB).

    uv run python -m scripts.preface_pdfs_manifest                 # reads cache/preface_pdfs/
    uv run python -m scripts.preface_pdfs_manifest --dir <folder>  # or another folder

The PDFs live in `cache/preface_pdfs/` on David's laptop (git-ignored, backed up separately). This writes
`data/interim/preface_pdfs_manifest.csv`, which is committed: one row per PDF with `file`, `item_id` (the first
`YYYY_NNN` in the file name, blank if none), `pages`, `bytes`, `sha256`, `in_v0` (item in data/gold/v0_codes.csv),
`set` (tune / test). Uses: condition D of the M1 text test (D53: transcription from the page images), reference pages
for the transcription error rate, and the page count per preface for cost estimates. ($0, no model calls.)
"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
DEFAULT_DIR = ROOT / "cache/preface_pdfs"
OUT = ROOT / "data/interim/preface_pdfs_manifest.csv"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pages(p: Path) -> int | None:
    try:
        return len(PdfReader(p).pages)
    except Exception:          # a damaged PDF still gets its checksum
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    a = ap.parse_args()
    files = sorted(a.dir.rglob("*.pdf"), key=lambda p: str(p).lower())
    if not files:
        raise SystemExit(f"no PDFs under {a.dir}")
    v0 = pd.read_csv(ROOT / "data/gold/v0_codes.csv", dtype=str)
    split = dict(pd.read_csv(ROOT / "data/gold/split_v0.csv", dtype=str)[["item_id", "set"]].values)
    rows = []
    for n, p in enumerate(files, 1):
        m = re.search(r"(1[78]\d\d)[_-](\d{3})", p.name)
        item = f"{m.group(1)}_{m.group(2)}" if m else ""
        rows.append({"file": str(p.relative_to(a.dir)), "item_id": item, "pages": pages(p),
                     "bytes": p.stat().st_size, "sha256": sha256(p),
                     "in_v0": item in set(v0.item_id), "set": split.get(item, "")})
        if n % 25 == 0 or n == len(files):
            print(f"{n}/{len(files)} PDFs  ($0, no model calls)")
    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False, lineterminator="\n")
    found = set(df.item_id) - {""}
    print(f"wrote {OUT.relative_to(ROOT)}: {len(df)} PDFs, {int(df.pages.fillna(0).sum()):,} pages, "
          f"{df.bytes.sum() / 1e9:.2f} GB; v0 items covered {len(found & set(v0.item_id))} / {len(v0)}; "
          f"no item id in the name: {(df.item_id == '').sum()}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
