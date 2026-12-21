"""Where the laptop's disk space went: the project's caches, data and runs, uv's cache, leftover OCR temp folders, the
biggest user caches, and the free space, each with what is safe to do about it. Reads only; $0 (no model calls).

    uv run python -m scripts.disk_usage          # prints the table (≈ 1–3 min on a big cache)

Why (2026-12-11): the laptop filled up week after week; runs stuck. The pipeline keeps text caches (catalogue
answers, IIIF manifests, page texts, model answers) on purpose: they make re-runs free. Moving `cache/` to an external
drive (`TRANSPARATEXT_CACHE` in `.env`, or a symlink) frees the most without losing anything.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)

# what each place is, and what may be done about it
ADVICE = {
    "cache/k10plus": "catalogue answers (gzipped); re-fetchable. Move with the cache, or compress (scripts.cache_compress)",
    "cache/iiif": "IIIF manifests from the surveys; re-fetchable. Move or compress",
    "cache/manifests": "MDZ manifests; re-fetchable. Move or compress",
    "cache/ocr": "page texts (our OCR, MDZ, IA): KEEP — re-making them takes days. Move with the cache",
    "cache/llm": "model answers: KEEP — they cost money. Move with the cache",
    "cache/ia": "Internet Archive downloads, kept gzipped (D75, 2026-12-14): do not delete",
    "cache/pdf": "PDFs (Halle); re-fetchable",
    ".git": "the repository's history (data/interim CSVs are committed); `git gc` may shrink it a little",
    ".venv": "the Python environment; `uv sync` rebuilds it",
    "data": "the data files the pipeline writes; keep",
    "runs": "run logs; small, keep",
}


def size(p: Path) -> int:
    """Bytes under p (du is far faster than walking in Python on a big cache)."""
    if not p.exists():
        return 0
    try:
        out = subprocess.run(["du", "-sk", str(p)], capture_output=True, text=True, timeout=900, check=False).stdout
        return int(out.split()[0]) * 1024 if out else 0
    except (subprocess.SubprocessError, ValueError, IndexError):
        return 0


def gb(n: int) -> str:
    return f"{n / 1e9:,.1f} GB" if n >= 1e8 else f"{n / 1e6:,.0f} MB"


def main() -> None:
    cache = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache"))
    rows = []
    if cache.exists():
        for d in sorted(p for p in cache.iterdir() if p.is_dir()):
            key = f"cache/{d.name}"
            rows.append((key, size(d), ADVICE.get(key, "")))
    for name in (".git", ".venv", "data", "runs"):
        rows.append((name, size(ROOT / name), ADVICE.get(name, "")))
    uv_dir = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=False).stdout.strip()
    if uv_dir:
        rows.append(("uv cache (" + uv_dir + ")", size(Path(uv_dir)), "safe: `uv cache prune` (or `uv cache clean`)"))
    tmp = Path(tempfile.gettempdir())
    left = [p for p in tmp.glob("tt_ocr_*") if p.is_dir()]
    if left:
        rows.append((f"OCR temp folders left by stopped runs ({len(left)})", sum(size(p) for p in left),
                     f"safe to delete: rm -rf {tmp}/tt_ocr_*"))
    lib = Path.home() / "Library" / "Caches"
    if lib.exists():
        big = sorted(((size(p), p.name) for p in lib.iterdir() if p.is_dir()), reverse=True)[:5]
        for n, name in big:
            rows.append((f"~/Library/Caches/{name}", n, "app cache; usually safe to delete (the app rebuilds it)"))
    trash = Path.home() / ".Trash"
    rows.append(("Trash", size(trash), "empty it (Finder: Empty Trash)"))
    rows.sort(key=lambda r: -r[1])
    total, _used, free = shutil.disk_usage(Path.home())
    print(f"\nDisk: {gb(free)} free of {gb(total)}; project cache at {cache}\n")
    print(f"{'where':58} {'size':>10}  what to do")
    for k, n, adv in rows:
        if n >= 5e7:
            print(f"{k[:58]:58} {gb(n):>10}  {adv}")
    print("\nNot measured here: Time Machine local snapshots (`tmutil listlocalsnapshots /`) and the mail archive.")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
