"""Sheet 11: the launch check (David, 2026-12-21: "Rule plus a blind check"; D80). A blind random sample of 73 of the
paratext-sets the site would publish (rule "confident v1", `public/export.py`), for a person to check against the scans.

    uv run python -m scripts.launch_check            # → data/gold/todo/launch_check.csv + data/interim/launch_check_key.csv
    uv run python -m scripts.launch_check --score    # once the sheet is filled: the share built right, Wilson 95% interval

Decision rule, fixed before anyone reads a set: the published pool goes up if **70 or more of the 73** are built right
(≥ 95%; n = 73 gives about ±5 points at 95% confidence, D80). Fewer: read the error kinds, tighten the rule, draw anew.

A set is **built right** when: the copy is the book (or a fitting edition); the title page we show is the title page;
every part we keep belongs to the set (D70: it reflects on the translation, or it is the translator's); no such part in
the book's front or back matter is missing; and every part starts and ends on the right image (a page of main text,
contents, approbation or another preface counts as wrong; a stray running head or catchword does not).

The draw: proportional to the catalogues in the pool, with one `random.Random(SEED)`; left out are records matched to
a held-out TPDP item (D8, never read) and the sets already read for sheet 10 and the boundary audit (so the check is
independent of the tuning). Images are numbered from 1, as in the libraries' viewers (page index + 1). $0.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import quote

import pandas as pd

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)

SHEET = ROOT / "data" / "gold" / "todo" / "launch_check.csv"
KEY = ROOT / "data" / "interim" / "launch_check_key.csv"
EXPORT = ROOT / "public" / "export_build"
SEED, N, PASS = 20261221, 73, 70
FILL = ["built_right", "title_page_ok", "start_ok", "end_ok", "set_texts", "wrongly_in", "missing", "wrong_book", "note"]


def already_read() -> set[str]:
    out = set()
    for f, col in (("data/interim/tp_bounds_check_key.csv", "record_id"),
                   ("data/interim/tp_bounds_audit_claude_v1.csv", "record_id")):
        p = ROOT / f
        if p.exists():
            out |= set(pd.read_csv(p, dtype=str)[col].dropna())
    sys.path.insert(0, str(CODE))
    from scripts.tp_bounds_audit import test_records
    return out | test_records()


def viewer(manifest: str, image: int) -> str:
    """A link that opens the scan at an image (1-based): MDZ's own viewer, else the Universal Viewer on the manifest."""
    m = re.search(r"bsb\d{8}", manifest)
    if m:
        return f"https://www.digitale-sammlungen.de/en/view/{m.group(0)}?page={image}"
    return f"https://uv-v4.netlify.app/#?manifest={quote(manifest, safe='')}&cv={image - 1}"


def words(t: str) -> list[str]:
    return (t or "").split()


def draw() -> pd.DataFrame:
    import random
    idx = json.loads((EXPORT / "sets" / "index.json").read_text(encoding="utf-8"))
    rel = json.loads((EXPORT / "release.json").read_text(encoding="utf-8"))
    if rel.get("publish") != "confident":
        raise SystemExit("the export was not built with --publish confident: run `uv run python -m public.export`")
    sets = {}
    for f in sorted((EXPORT / "sets").glob("[0-9][0-9][0-9].json")):
        for e in json.loads(f.read_text(encoding="utf-8")):
            sets[e["id"]] = e
    texts = {}
    for f in sorted((EXPORT / "texts").glob("[0-9][0-9][0-9].json")):
        texts.update(json.loads(f.read_text(encoding="utf-8")))
    skip = already_read()
    pool = sorted((r["id"] for r in idx if sets[r["id"]]["anchor"] not in skip))
    by_cat: dict[str, list[str]] = {}
    for i in pool:
        by_cat.setdefault(sets[i]["catalogue"], []).append(i)
    quota = {c: round(N * len(v) / len(pool)) for c, v in by_cat.items()}
    quota[max(quota, key=quota.get)] += N - sum(quota.values())
    rng = random.Random(SEED)
    picks = [i for c in sorted(by_cat) for i in rng.sample(by_cat[c], quota[c])]
    rng.shuffle(picks)
    rows = []
    for n, i in enumerate(picks, 1):
        s, t = sets[i], texts[i]
        bl = t["blocks"]
        tp = t["title_page"]
        first = bl[0]["pages"][0]["page"]
        rows.append({
            "n": n, "set_id": i, "catalogue": s["catalogue"], "year": s["year"], "title": (s["title"] or "")[:120],
            "link": viewer(s["copy"]["manifest"], first + 1), "library": s["copy"]["library"],
            "manifest": s["copy"]["manifest"],
            "title_page_image": "" if tp.get("page") is None else tp["page"] + 1,
            "our_images": " ".join(f"{b['pages'][0]['page'] + 1}-{b['pages'][-1]['page'] + 1}" for b in bl),
            "our_parts": " ".join(f"{p['type']}/{p['writer_role'] or '?'}" for p in s["parts"]),
            "our_start": " ".join(words(bl[0]["pages"][0]["text"])[:20]),
            "our_end": " ".join(words(bl[-1]["pages"][-1]["text"])[-20:]),
            **{k: "" for k in FILL}, "_record_id": s["anchor"]})
    return pd.DataFrame(rows), {k: len(v) for k, v in by_cat.items()}, quota


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def score() -> None:
    d = pd.read_csv(SHEET, dtype=str, keep_default_na=False)
    done = d[d.built_right.str.strip() != ""]
    k = done.built_right.str.lower().str.startswith("y").sum()
    n = len(done)
    lo, hi = wilson(k, n) if n else (0, 0)
    print(f"{n} of {len(d)} read; built right {k} ({k / max(n, 1):.0%}), Wilson 95% {lo:.0%}–{hi:.0%}")
    if n == len(d):
        print("PASS: publish the pool" if k >= PASS else f"FAIL: {k} < {PASS}; read the error kinds and tighten the rule")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--score", action="store_true")
    a = ap.parse_args()
    if a.score:
        score()
        return
    if SHEET.exists():
        raise SystemExit(f"{SHEET} exists: a sheet is never overwritten")
    d, pool, quota = draw()
    d[["n", "set_id", "_record_id"]].rename(columns={"_record_id": "record_id"}).to_csv(KEY, index=False,
                                                                                         lineterminator="\n")
    d.drop(columns="_record_id").to_csv(SHEET, index=False, lineterminator="\n")
    print(f"pool {pool}; drawn {quota}; → {SHEET.relative_to(ROOT)}, {KEY.relative_to(ROOT)} ($0)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
