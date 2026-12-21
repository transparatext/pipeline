"""Calibrate the own-OCR step (pipeline.ocr_pages, D43) on MDZ preface pages: Tesseract vs MDZ's own OCR.

    uv run python -m scripts.ocr_calibrate --n 12          # ≈ 50 requests to MDZ, ≈ 10 min of Tesseract

Sample: N books from data/interim/tpdp_mdz_pages.csv with a page whose head (MDZ OCR) carries Vorrede / Vorbericht /
An den Leser and > 120 words, one page per book (seed 1750). Per page: MDZ's hOCR text (reference: 97–99% letter
match with David's transcriptions in the 2026-11-29 pilot, so a proxy, not ground truth), the page image at the
given widths through IIIF, Tesseract with each model. Score: letter accuracy, 1 − Levenshtein / reference length, on
letters only, f and s merged (long s), line-end hyphens joined. Heading check: does the page's head (first 300
characters, and the heading pass of pipeline.ocr_pages) carry the paratext keyword MDZ's OCR has?

Output: reports/ocr_calibration_<date>.csv (one row per page × width × model) and the heading table, printed.
Images go to cache/ocr_calibration/ (git-ignored).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
import unicodedata
from pathlib import Path

import pandas as pd
from rapidfuzz.distance import Levenshtein

from pipeline.ocr_pages import ocr_image, page_kws
from resolver import net
from resolver.survey import CACHE, ocr_text, parse_manifest

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
D = CACHE / "ocr_calibration"


def letters(t: str) -> str:
    t = unicodedata.normalize("NFC", t).replace("ſ", "s")
    t = re.sub(r"(\w)[-¬⸗]\s*\n\s*(\w)", r"\1\2", t)
    return re.sub(r"[^a-zäöüß]", "", t.lower().replace("f", "s"))


def tess(img: Path, lang: str) -> tuple[str, float]:
    t0 = time.time()
    out = subprocess.run(["tesseract", str(img), "-", "-l", lang], capture_output=True, text=True,
                         env={"OMP_THREAD_LIMIT": "1", "PATH": "/usr/bin:/usr/local/bin:/opt/homebrew/bin"}).stdout
    return out, time.time() - t0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--widths", default="1200,2000")
    ap.add_argument("--langs", default="frk,Fraktur,deu,frk+deu,Fraktur+deu")
    a = ap.parse_args()
    D.mkdir(parents=True, exist_ok=True)
    p = pd.read_csv(ROOT / "data" / "interim" / "tpdp_mdz_pages.csv", dtype=str, low_memory=False).fillna("")
    q = p[p.kw_head.str.contains("vorrede|vorbericht|an_den_leser") & (p.n_words.astype(int) > 120)]
    sample = q.drop_duplicates("record_id").sample(a.n, random_state=1750)
    rows, heads = [], []
    for r in sample.itertuples():
        key = f"{r.record_id.replace(':', '_')}_{r.page}"
        m = json.loads(net.get_text(r.manifest, D / f"{r.record_id.replace(':', '_')}.json"))
        page = parse_manifest(m)[0][int(r.page)]
        ref_f = D / f"{key}.ref.txt"
        if not ref_f.exists():
            ref_f.write_text(ocr_text(page["ocr_url"], page["ocr_format"]), encoding="utf-8")
        ref_text = ref_f.read_text(encoding="utf-8")
        ref = letters(ref_text)
        for w in [int(x) for x in a.widths.split(",")]:
            img = D / f"{key}_{w}.jpg"
            if not img.exists():
                img.write_bytes(net.fetch(f"{page['image']}/full/{w},/0/default.jpg").content)
            for lang in a.langs.split(","):
                out, sec = tess(img, lang)
                acc = 1 - Levenshtein.distance(ref, letters(out)) / max(len(ref), 1)
                rows.append({"record_id": r.record_id, "page": r.page, "width": w, "lang": lang,
                             "letter_acc": round(acc, 3), "seconds": round(sec, 1), "n_ref_letters": len(ref)})
            if w == 1200:
                text, head = ocr_image(img.read_bytes())
                heads.append({"record_id": r.record_id, "page": r.page,
                              "mdz": " ".join(sorted(page_kws(ref_text)[0])),
                              "page_text": " ".join(sorted(page_kws(text)[0])),
                              "with_heading_pass": " ".join(sorted(page_kws(text, head)[0]))})
        print(r.record_id, "done", flush=True)
    df = pd.DataFrame(rows)
    out = ROOT / "reports" / f"ocr_calibration_{time.strftime('%Y-%m-%d')}.csv"
    df.to_csv(out, index=False)
    print(df.groupby(["width", "lang"]).agg(mean=("letter_acc", "mean"), median=("letter_acc", "median"),
                                            min=("letter_acc", "min"), sec=("seconds", "mean")).round(3))
    h = pd.DataFrame(heads)
    print(h.to_string())
    print(f"heading keyword found: page text {(h.page_text != '').sum()}/{len(h)}, with heading pass "
          f"{(h.with_heading_pass != '').sum()}/{len(h)}  -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
