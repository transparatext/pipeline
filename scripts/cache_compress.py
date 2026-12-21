"""Gzip the text caches that are only read through `resolver.net.get_text` (disk space, 2026-12-07).

    uv run python -m scripts.cache_compress --dry-run     # measure on a sample: how much would it save?
    uv run python -m scripts.cache_compress               # convert (resumable; run while no other run is going)

Folders: `resolver.net.COMPRESSED` (k10plus, iiif, manifests, mets, halle_oai) under the cache (`TRANSPARATEXT_CACHE`
or `cache/`). Each plain file becomes `<file>.gz`; the gzipped copy is read back and compared before the original
is deleted, so an interruption never loses an entry (a re-run continues). `get_text` reads both forms and writes
new entries gzipped, so the pipeline works the same before, during and after. Page texts (`cache/ocr/`), the model
cache (`cache/llm/`) and the PDFs are left alone: other code reads them directly. ($0, no network, no model calls.)
"""
from __future__ import annotations

import argparse
import gzip
import os
import random
import time
from pathlib import Path

from pipeline.llm import progress
from resolver.net import COMPRESSED
from resolver.survey import CACHE


def plain_files() -> list:
    out = []
    for kind in sorted(COMPRESSED):
        d = CACHE / kind
        if not d.exists():
            continue
        for root, _, files in os.walk(d):
            out += [os.path.join(root, f) for f in files if not f.endswith((".gz", ".tmp"))]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="compress a sample of 500 in memory and estimate")
    a = ap.parse_args()
    files = plain_files()
    total = sum(os.path.getsize(f) for f in files)
    print(f"{len(files):,} plain files, {total / 1e9:.2f} GB in {', '.join(sorted(COMPRESSED))}")
    if not files:
        return
    if a.dry_run:
        sample = random.Random(1750).sample(files, min(500, len(files)))
        raw = sum(os.path.getsize(f) for f in sample)
        packed = sum(len(gzip.compress(Path(f).read_bytes(), 6)) for f in sample)
        # small files still take a 4 KB block each on APFS: count blocks, not bytes, for the real saving
        def blocks(n: int) -> int:
            return -(-n // 4096) * 4096
        on_disk = sum(blocks(os.path.getsize(f)) for f in sample)
        after = sum(blocks(len(gzip.compress(Path(f).read_bytes(), 6))) for f in sample)
        print(f"sample of {len(sample)}: bytes {raw / packed:.1f}× smaller; on disk ≈ {on_disk / after:.1f}× smaller "
              f"-> ≈ {total * (1 - after / on_disk) / 1e9:.1f} GB saved (estimate)")
        return
    t0, saved = time.time(), 0
    for n, f in enumerate(files, 1):
        data = Path(f).read_bytes()
        gz, tmp = f + ".gz", f + ".gz.tmp"
        packed = gzip.compress(data, 6)
        Path(tmp).write_bytes(packed)
        if gzip.decompress(Path(tmp).read_bytes()) != data:
            os.remove(tmp)
            raise SystemExit(f"check failed for {f}: left as it was")
        os.replace(tmp, gz)
        os.remove(f)
        saved += len(data) - len(packed)
        if n % 5000 == 0 or n == len(files):
            print(f"{progress(n, len(files), t0)} | {saved / 1e9:.2f} GB saved", flush=True)


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
