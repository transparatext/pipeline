"""Reading view for a boundary audit of the paratext-sets: a random sample of sets on MDZ copies, each shown with the
page before its first page and the two pages after its last, so a reader can judge where the translator's text
really starts and ends (2026-12-14, thread "Check paratext set boundaries").

    uv run python -m scripts.tp_bounds_audit --per-corpus 15            # the 45 sets read on 2026-12-14
    uv run python -m scripts.tp_bounds_audit --per-corpus 60 --out ...  # a larger audit
    uv run python -m scripts.tp_bounds_audit --sheet                    # David's blind worksheet 6 (20 of the 45)

Sample: for vd17, vd18, mk in turn, the sets of `data/interim/tp_texts/<corpus>_texts.jsonl.gz` on an MDZ copy, minus
the records matched to a held-out TPDP item (D8: never read), shuffled with one `random.Random(SEED)` and the first
n taken. Pages outside the set come from MDZ's OCR API (free, no model); they are cached under `--cache`.
For each block: page range, detected range, how it ends, the bounds model's answers; the first 30 words of its first
page, the first 10 words of every other page (running heads and section headings show there), the last 30 words of
its last page. Output: a text file for reading; the judgments go in `data/interim/tp_bounds_audit_claude_v1.csv`
(Claude's reading, not gold) or a David worksheet. $0 (no model calls).

`--sheet` writes `data/gold/todo/tp_bounds_check.csv` (never overwritten; its key to the audit numbers goes to
`data/interim/tp_bounds_check_key.csv`, so the sheet does not say which audit set a row is): 20 of the 45 (7 VD17, 7 VD18, 6 MK; seed
SHEET_SEED), blind (no verdicts of Claude's on it), with the MDZ viewer link at the set's first image. David's answers
are facts about the books, so they score every later rebuilder version; the rule fixes are tuned on the other 25.
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import re
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
TEXTS = ROOT / "data" / "interim" / "tp_texts"
SEED = 1830
CORPORA = ["vd17", "vd18", "mk"]
SHEET = ROOT / "data" / "gold" / "todo" / "tp_bounds_check.csv"
SHEET_KEY = ROOT / "data" / "interim" / "tp_bounds_check_key.csv"   # sheet row → audit set (S01…): not on the sheet
SHEET_SEED = 1831
SHEET_N = {"vd17": 7, "vd18": 7, "mk": 6}


def test_records() -> set[str]:
    """VD18 records matched (probable / possible) to a held-out TPDP item: left out (D8)."""
    m = pd.read_csv(ROOT / "data" / "interim" / "tpdp_vd18_match.csv", dtype=str)
    s = pd.read_csv(ROOT / "data" / "gold" / "split_v0.csv", dtype=str)
    test = set(s[s.set == "test"].item_id)
    m = m[m.match.isin(["probable", "possible"]) & m.tp_id.isin(test)]
    return set(m.vd18_record)


def sample(per_corpus: int) -> list[tuple[str, dict]]:
    rng = random.Random(SEED)
    skip = test_records()
    picks = []
    for c in CORPORA:
        rows = [json.loads(line) for line in gzip.open(TEXTS / f"{c}_texts.jsonl.gz", "rt", encoding="utf-8")]
        rows = [x for x in rows if "bsb" in x["manifest"] and x["record_id"] not in skip]
        rng.shuffle(rows)
        picks += [(c, x) for x in rows[:per_corpus]]
    return picks


def page(bsb: str, p: int, cache: Path) -> str:
    """OCR text of MDZ page index p (canvas p + 1), cached; '' where MDZ has none."""
    if p < 0:
        return ""
    f = cache / f"{bsb}_{p}.txt"
    if f.exists():
        return f.read_text(encoding="utf-8")
    from resolver import net
    from resolver.mdz_pages import OCR, hocr_lines
    raw = net.get_text(OCR.format(bsb=bsb, n=p + 1))
    text = "\n".join(hocr_lines(raw)) if raw else ""
    cache.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return text


def words(t: str) -> list[str]:
    return t.split()


def view(picks: list[tuple[str, dict]], cache: Path) -> list[str]:
    out = []
    for k, (c, x) in enumerate(picks, 1):
        bsb = re.search(r"bsb\d{8}", x["manifest"]).group(0)
        tp = x.get("title_page") or {}
        out.append(f"\n######## S{k:02d} {x['record_id']} {bsb}  title_page={tp.get('found_by')}@{tp.get('page')}  "
                   f"vol={x.get('volume_check')}")
        blocks = x["blocks"]
        for i, b in enumerate(blocks):
            ps = b["pages"]
            n = sum(len(words(p["text"])) for p in ps)
            out.append(f"== block {b['first_page']}-{b['last_page']} det={b['detected']} {b['paratext_type']}/"
                       f"{b['writer_role']} end={b['end']} bounds={b.get('bounds')} m_start={b.get('model_start')} "
                       f"m_end={b.get('model_end')} m_next={b.get('model_next')} words={n}")
            if i == 0:
                before = page(bsb, b["first_page"] - 1, cache)
                out.append(f"  [p{b['first_page'] - 1} BEFORE, last] …{' '.join(words(before)[-25:])}")
            for j, p in enumerate(ps):
                w = words(p["text"])
                out.append(f"  [p{p['page']} first] {' '.join(w[:30])}" if j == 0 else
                           f"  [p{p['page']} head] {' '.join(w[:10])}")
            out.append(f"  [p{ps[-1]['page']} last] …{' '.join(words(ps[-1]['text'])[-30:])}")
            if i == len(blocks) - 1:
                for q in (b["last_page"] + 1, b["last_page"] + 2):
                    out.append(f"  [p{q} AFTER] {' '.join(words(page(bsb, q, cache))[:28])}")
    return out


def sheet(picks: list[tuple[str, dict]]) -> pd.DataFrame:
    """20 of the sample for David, blind; images numbered from 1 as in the MDZ viewer (page index + 1)."""
    rng = random.Random(SHEET_SEED)
    chosen = []
    for c in CORPORA:
        ks = [k for k, (cc, _) in enumerate(picks, 1) if cc == c]
        chosen += sorted(rng.sample(ks, SHEET_N[c]))
    rng.shuffle(chosen)
    rows = []
    for n, k in enumerate(chosen, 1):
        c, x = picks[k - 1]
        bsb = re.search(r"bsb\d{8}", x["manifest"]).group(0)
        bl = x["blocks"]
        rows.append({
            "n": n, "audit_n": f"S{k:02d}", "record_id": x["record_id"], "corpus": c,
            "link": f"https://www.digitale-sammlungen.de/en/view/{bsb}?page={bl[0]['first_page'] + 1}",
            "our_images": " ".join(f"{b['first_page'] + 1}-{b['last_page'] + 1}" for b in bl),
            "our_parts": " ".join(f"{b['paratext_type']}/{b['writer_role']}" for b in bl),
            "our_start": " ".join(words(bl[0]["pages"][0]["text"])[:20]),
            "our_end": " ".join(words(bl[-1]["pages"][-1]["text"])[-20:]),
            "translator_texts": "", "start_ok": "", "end_ok": "", "real_first_image": "", "real_last_image": "",
            "wrongly_in": "", "missing": "", "wrong_book": "", "note": ""})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-corpus", type=int, default=15)
    ap.add_argument("--cache", type=Path, default=ROOT / "cache" / "tp_bounds_audit")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "interim" / "tp_bounds_audit_view_v1.txt")
    ap.add_argument("--sheet", action="store_true", help="write David's blind worksheet (20 of the 45) and stop")
    a = ap.parse_args()
    if a.sheet:
        if SHEET.exists():
            raise SystemExit(f"{SHEET} exists: a sheet is never overwritten")
        d = sheet(sample(15))
        d[["n", "audit_n", "record_id"]].to_csv(SHEET_KEY, index=False, lineterminator="\n")
        d.drop(columns="audit_n").to_csv(SHEET, index=False, lineterminator="\n")
        print(f"written {SHEET.relative_to(ROOT)} and {SHEET_KEY.relative_to(ROOT)}  ($0)")
        return
    picks = sample(a.per_corpus)
    a.out.write_text("\n".join(view(picks, a.cache)) + "\n", encoding="utf-8")
    print(f"{len(picks)} sets → {a.out.relative_to(ROOT) if a.out.is_relative_to(ROOT) else a.out}  ($0, no model calls)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
