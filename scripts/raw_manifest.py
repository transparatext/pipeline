"""Write data/raw/MANIFEST.csv: path, bytes, sha256 for every raw input file.

Run after adding files to data/raw/ (never after editing them: raw files are read-only).
`tests/test_raw_inputs.py` fails if a raw file no longer matches its manifest entry.

    uv run python scripts/raw_manifest.py
"""
import csv
import hashlib
from pathlib import Path

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "MANIFEST.csv"


def is_input(p: Path) -> bool:
    """Raw input files: everything except the docs/manifest that describe them."""
    return (p.is_file() and not p.name.startswith(".") and p.suffix != ".md"
            and p != MANIFEST and not p.name.startswith("~$"))


def raw_inputs() -> list[Path]:
    return sorted(p for p in RAW.rglob("*") if is_input(p))


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_manifest() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    with MANIFEST.open(newline="", encoding="utf-8") as f:
        return {r["path"]: r for r in csv.DictReader(f)}


def main() -> None:
    old = read_manifest()
    rows = []
    for p in raw_inputs():
        rel = p.relative_to(RAW).as_posix()
        digest = sha256(p)
        if rel in old and old[rel]["sha256"] != digest:
            raise SystemExit(f"{rel} changed since it was registered. Raw files are read-only: "
                             "restore the original, or add the new version under a new name.")
        rows.append({"path": rel, "bytes": p.stat().st_size, "sha256": digest})
    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["path", "bytes", "sha256"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    added = sorted(set(r["path"] for r in rows) - set(old))
    print(f"{len(rows)} files in manifest; {len(added)} new" + (f": {added}" if added else ""))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
