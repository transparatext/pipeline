"""Worksheet for David (rebuilder fix 3, 2026-12-09): does the paratext-set text start and end where the
translator's text does, on copies the tuning check could not test (Berlin library OCR, our own OCR)?

    TRANSPARATEXT_CACHE=... uv run python -m scripts.tp_texts_check_sheet --bounds deepseek/deepseek-v4-flash

30 VD18 records with a translator's paratext, by stratum (fixed seed): SBB with library OCR 10, SBB with our OCR 5,
Göttingen 6, Dresden 4, other libraries (Wolfenbüttel, Freiburg, Heidelberg, Greifswald) 5. Jena is left out (its
bot check, D40). Each set is assembled as `pipeline.tp_texts` does (rules, the model's limits, catalogue title,
volume check); its text goes to data/interim/tp_texts/vd18_check_texts.jsonl.gz.

Output: data/gold/todo/tp_texts_check.csv (written once; never overwritten). David's columns record facts about
the book (where the translator's text starts and ends), so the sheet scores any later rebuilder version.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re

import pandas as pd

from pipeline import tp_texts as T

SHEET = T.ROOT / "data" / "gold" / "todo" / "tp_texts_check.csv"
TEXTS = T.OUT_DIR / "vd18_check_texts.jsonl.gz"
SEED = 1750
STRATA = [  # (name, detection source, host pattern, n)
    ("sbb_library_ocr", "vd18_sbb_detect", r"staatsbibliothek-berlin", 10),
    ("sbb_own_ocr", "vd18_ocr_detect", r"staatsbibliothek-berlin", 5),
    ("goettingen_own_ocr", "vd18_ocr_libs_detect", r"uni-goettingen", 6),
    ("dresden_own_ocr", "vd18_ocr_libs_detect", r"slub-dresden", 4),
    ("other_own_ocr", "vd18_ocr_libs_detect", r"hab\.de|freiburg|heidelberg|digitale-bibliothek-mv", 5),
]


def sample(B: pd.DataFrame) -> list[tuple[str, str]]:
    out = []
    for name, src, host, n in STRATA:
        ids = B[(B.source == src) & B.manifest.str.contains(host)].record_id.drop_duplicates()
        out += [(name, r) for r in ids.sample(min(n, len(ids)), random_state=SEED)]
    # never a dissertation item: David must not see model output on his blind recode items (D53); dropped after
    # sampling so the sample stays as drawn (2026-12-09: none of the 30 was one)
    m = pd.read_csv(T.INTERIM / "tpdp_vd18_match.csv", dtype=str)
    tpdp = set(m[m.match.isin(["probable", "possible"])].vd18_record)
    return [(k, r) for k, r in out if r not in tpdp]


def words(text: str, n: int, end: bool = False) -> str:
    w = str(text or "").split()
    return " ".join(w[-n:] if end else w[:n])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bounds", metavar="MODEL", help="the model that reads each block's limits (as tp_texts)")
    ap.add_argument("--budget", type=float, default=0.2)
    a = ap.parse_args()
    if SHEET.exists():
        raise SystemExit(f"{SHEET} exists: a sheet is never overwritten")
    from resolver import net
    net.set_logger(T.log)
    B, rows, npages, ia = T.load_inputs("vd18")
    cat = T.Catalogue("vd18")
    picks = sample(B)
    bounds = None
    if a.bounds:
        from pipeline.llm import Run, load_prompt
        system, _ = load_prompt(T.BOUNDS_PROMPT, T.BOUNDS_VERSION)
        run = Run("tp_bounds", a.bounds, T.BOUNDS_PROMPT, T.BOUNDS_VERSION, budget=a.budget,
                  input_checksum=T.hashlib.sha256(" ".join(r for _, r in picks).encode()).hexdigest()[:16],
                  notes="tp_texts check sheet (vd18, 30 sets)")
        bounds = (a.bounds, system, run, a.budget)
    links = pd.read_csv(T.INTERIM / "vd18_copies.csv", dtype=str).fillna("")
    link = dict(zip(links.record_id, links.url))
    out, t0 = [], T.time.time()
    with gzip.open(TEXTS, "wt", encoding="utf-8") as ft:
        for k, (stratum, rid) in enumerate(picks, 1):
            g = B[B.record_id == rid]
            try:
                s, row = T.build_set(rid, g, rows, npages, ia, cat, bounds)
            except Exception as exc:  # noqa: BLE001 — a library that fails leaves the record off the sheet
                T.log(f"{rid}: {exc}")
                continue
            ft.write(json.dumps(s, ensure_ascii=False) + "\n")
            bl = s["blocks"]
            if not bl:
                continue
            c = cat.get(rid)
            tp = s["title_page"] or {}
            out.append({
                "n": len(out) + 1, "record_id": rid, "stratum": stratum,
                "library": re.search(r"//([^/]+)", s["manifest"]).group(1), "year": c["year"] or "",
                "title": (c["title"] or "")[:120], "link": link.get(rid, ""), "manifest": s["manifest"],
                "detected_images": " ".join(f"{int(a) + 1}-{int(b) + 1}" for a, b in
                                            (x["detected"].split("-") for x in bl)),
                "our_images": " ".join(f"{x['first_page'] + 1}-{x['last_page'] + 1}" for x in bl),
                "our_start": words(bl[0]["pages"][0]["text"], 20),
                "our_end": words(bl[-1]["pages"][-1]["text"], 20, end=True),
                "our_words": row["words"], "our_end_how": row["ends"],
                "title_page_image": "" if tp.get("page") is None else tp["page"] + 1,
                "title_page_how": tp.get("found_by", "none"), "volume_check": s.get("volume_check", ""),
                "start_ok": "", "end_ok": "", "real_first_image": "", "real_last_image": "",
                "wrong_book": "", "note": ""})
            T.log(T.progress(k, len(picks), t0, None if bounds is None else bounds[2].meta["cost_usd"]))
    if bounds is not None:
        bounds[2].close()
    pd.DataFrame(out).to_csv(SHEET, index=False, lineterminator="\n")
    T.log(f"written {SHEET.relative_to(T.ROOT)} ({len(out)} sets) and {TEXTS.relative_to(T.ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
