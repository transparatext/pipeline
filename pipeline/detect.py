"""Stage 4 (detect): candidate paratext blocks from the survey (existing OCR, METS types, TOC), then a cheap
model classifies each block: paratext? type? written by whom? translator's preface (broad, D19) and proper?

    uv run python -m pipeline.detect --pages data/interim/tpdp_survey_pages.csv \
        --model deepseek/deepseek-v4-flash --out-prefix tpdp_detect

Step A (rules, free): a block starts on a page whose first lines carry a paratext keyword (Vorrede, Vorbericht,
Zueignung, An den Leser, Uebersetzer …), a METS type (preface, dedication …) or a TOC label like that; it
continues over the following pages while their running head repeats the block's keyword or they carry the
same METS type, and stops at the next block start, at a page whose head looks like a chapter heading, or
after MAX_BLOCK pages. Front matter (first 40 pages) and back matter (last 10) only (D18).
Step B (LLM): prompt `detect_paratext_v2`; evidence quote checked against the block text (pipeline.quote, D41:
exact / ocr_variant / label / unverified).

Outputs: data/interim/<prefix>_blocks.csv (one row per block, with the model's answers)
         data/interim/<prefix>_books.csv  (one row per book: tp_broad / tp_proper any block, pages)
"""
from __future__ import annotations

import argparse
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from pipeline import quote
from pipeline.llm import ROOT, FatalAPIError, Run, call, load_prompt, log, sha256

CACHE_OCR = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache")) / "ocr"
RECORDS = ROOT / "data" / "interim" / "records_vd.csv"
PROMPT, PROMPT_VERSION = "detect_paratext", "v2"
MAX_BLOCK = 30
MAX_WORDS = 1800   # per block sent to the model: first 1500 + last 300 words
SEED = 1750

START_KW = {"vorrede", "vorbericht", "vorerinnerung", "vorwort", "zueignung", "an_den_leser", "nachrede",
            "praefatio", "einleitung", "uebersetzer", "nachricht", "erinnerung"}
METS_START = {"preface", "dedication", "foreword", "introduction", "postface", "epilogue", "address",
              "privileges", "imprimatur"}
CHAPTER_HEAD = re.compile(r"(?i)^\W*(?:erste[srn]?|i\.|1\.)\s+(?:capitel|kapitel|cap\.|abschnitt|buch|theil|"
                          r"brief|gesang|aufzug|predigt|abhandlung|hauptst)|^\W*(?:capitel|kapitel|caput|"
                          r"cap\.)\s*(?:i\b|1\b)|^\W*(?:inhalt|register|verzeichni)")

SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["is_paratext", "paratext_type", "writer_role", "tp_broad", "tp_proper", "evidence",
                       "starts_mid_block", "continues_main_text", "certainty", "note"],
          "properties": {
              "is_paratext": {"type": "boolean"},
              "paratext_type": {"type": "string", "enum": ["preface", "dedication", "introduction", "postface",
                                                           "note_to_reader", "title_page", "other", "none"]},
              "writer_role": {"type": "string", "enum": ["translator", "editor", "author", "publisher",
                                                         "other", "unknown"]},
              "tp_broad": {"type": "boolean"}, "tp_proper": {"type": "boolean"},
              "evidence": {"type": "string"},
              "starts_mid_block": {"type": "boolean"}, "continues_main_text": {"type": "boolean"},
              "certainty": {"type": "string", "enum": ["certain", "likely", "unsure"]},
              "note": {"type": "string"}}}


def tpdp_records() -> pd.DataFrame:
    """Context for the dissertation's items (record_id tpdp:<TP ID>): bibliographic fields only — never the
    Preface / TPP labels, which are what the M1 test scores against."""
    t = pd.read_excel(ROOT / "data" / "raw" / "TPDP.xlsx", sheet_name=0, dtype=str).fillna("")
    t = t[t["TP ID (new)"] != ""]
    return pd.DataFrame({"title": t.Title, "year": t["Year (of translation)"].str.replace(r"\.0$", "", regex=True),
                         "place": t.Place, "orig_lang": t.Language}).set_axis("tpdp:" + t["TP ID (new)"].values)


def ocr_key(manifest: str) -> str:
    return re.sub(r"\W+", "_", manifest.split("//")[1])[:80]


def page_text(manifest: str, page: int) -> str:
    f = CACHE_OCR / ocr_key(manifest) / f"{int(page):04d}.txt"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def head_kw(row) -> set[str]:
    return set(str(row.kw_head or "").split()) & START_KW


def is_start(row) -> bool:
    mt = set(str(row.mets_type or "").split("+"))
    toc = str(row.toc_section or "").lower()
    return bool(head_kw(row) or (mt & METS_START)
                or re.search(r"vorrede|vorbericht|zueignung|widmung|leser|vorwort|einleitung|nachrede|nachricht|"
                         r"erinnerung", toc))


def blocks_for_book(pages: pd.DataFrame) -> list[dict]:
    """Candidate blocks of one copy. A table-of-contents section (METS logical structure: SBB, Jena, some MDZ) is a
    unit (D41): a block continues while the page's section is the block's section, and ends where the section
    changes — before D41 every page of an SBB section started a block of its own, and the last one ran on into the
    main text (SBB pages rarely carry a running head that would stop it). Without a section, running heads and
    METS types decide, as before."""
    pages = pages.sort_values("page")
    rows = list(pages.itertuples())
    out, cur = [], None
    for k, r in enumerate(rows):
        head = str(r.head or "")
        toc = str(r.toc_section or "")
        contiguous = cur is not None and r.page == cur["pages"][-1] + 1
        same_toc = bool(contiguous and toc and toc == cur["toc"])
        toc_ended = bool(contiguous and toc and cur["toc"] and toc != cur["toc"])
        same_kw = cur is not None and (head_kw(r) & cur["kw"] or (r.mets_type and r.mets_type == cur["mets"]))
        if is_start(r) and not (contiguous and same_kw) and not same_toc:
            if cur:
                out.append(cur)
            cur = {"pages": [r.page], "kw": head_kw(r) or {"mets"}, "mets": r.mets_type or "", "toc": toc}
        elif cur is not None and contiguous and len(cur["pages"]) < MAX_BLOCK and not toc_ended \
                and (same_toc or (not CHAPTER_HEAD.search(head[:60]) and str(r.n_words) != "0")):
            cur["pages"].append(r.page)
        elif cur is not None:
            out.append(cur)
            cur = None
    if cur:
        out.append(cur)
    return out


def quote_check(q: str, text: str, labels: tuple[str, ...] = ()) -> tuple[str, int, float]:
    """Evidence quote vs block text (pipeline.quote, D41) -> (status, verified 0/1, score). Verified = exact,
    ocr_variant (OCR silently corrected) or label (the block's TOC / METS label the model was shown)."""
    status, score = quote.check(q, text, labels)
    return status, int(status != "unverified"), score


def block_text(manifest: str, pages: list[int]) -> str:
    words = " ".join(page_text(manifest, p) for p in pages).split()
    if len(words) > MAX_WORDS:
        words = words[:1500] + ["[…]"] + words[-300:]
    return " ".join(words)


def is_true(x) -> bool:
    """A model's boolean answer as read back: True, numpy.bool_ True or the string "True" (a CSV); NaN/None -> False.
    (Before 2026-12-09 `x is True` was used, which numpy's bools fail: every books file had an empty tp_pages.)"""
    return str(x).strip().lower() == "true"


def books_from_blocks(B: pd.DataFrame) -> pd.DataFrame:
    """One row per book from the blocks: any tp_broad / tp_proper block, and the tp_broad blocks' page ranges."""
    B = B.assign(_b=B.tp_broad.map(is_true), _p=B.tp_proper.map(is_true))
    B["_r"] = B.first_page.astype(int).astype(str) + "-" + B.last_page.astype(int).astype(str)
    return B.groupby("record_id").agg(n_blocks=("first_page", "size"), tp_broad=("_b", "any"), tp_proper=("_p", "any"),
                                      tp_pages=("_r", lambda s: " ".join(s[B.loc[s.index, "_b"]])))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", help="the page survey / fetch file (required unless --rebook)")
    ap.add_argument("--model", default="deepseek/deepseek-v4-flash")
    ap.add_argument("--out-prefix", default="detect")
    ap.add_argument("--budget", type=float, default=1.0)
    ap.add_argument("--no-llm", action="store_true", help="step A only")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--sample", type=int, help="only the blocks of N random books (a check)")
    ap.add_argument("--rebook", action="store_true", help="only rewrite <prefix>_books.csv from <prefix>_blocks.csv "
                    "(no model calls; --pages is then not read)")
    a = ap.parse_args()
    out = ROOT / "data" / "interim"
    if a.rebook:
        bk = books_from_blocks(pd.read_csv(out / f"{a.out_prefix}_blocks.csv"))
        bk.to_csv(out / f"{a.out_prefix}_books.csv", lineterminator="\n")
        print(f"{a.out_prefix}_books.csv rewritten: {len(bk)} books, {int(bk.tp_broad.sum())} tp_broad ($0, no model calls)")
        return
    if not a.pages:
        ap.error("--pages is required")

    pages = pd.read_csv(a.pages, dtype={"page": int})
    pages = pages.drop_duplicates(["record_id", "page"], keep="last")   # mdz_pages v2 re-writes a v1 book's pages
    pages = pages.astype(object).where(pages.notna(), "")
    recs = pd.read_csv(RECORDS, dtype=str, low_memory=False).fillna("").set_index("record_id")
    if pages.record_id.astype(str).str.startswith("tpdp:").any():
        recs = pd.concat([recs, tpdp_records()])
    blocks = []
    for (rid, manifest), g in pages.groupby(["record_id", "manifest"]):
        for b in blocks_for_book(g):
            blocks.append({"record_id": rid, "manifest": manifest, "first_page": b["pages"][0],
                           "last_page": b["pages"][-1], "n_pages": len(b["pages"]),
                           "trigger": " ".join(sorted(b["kw"])), "mets_type": b["mets"], "toc": b["toc"],
                           "text": block_text(manifest, b["pages"])})
    B = pd.DataFrame(blocks)
    B = B[B.text.str.split().str.len() >= 30].reset_index(drop=True)
    print(f"{B.record_id.nunique()} books, {len(B)} candidate blocks "
          f"(of {pages.record_id.nunique()} surveyed books)")
    if a.sample:
        ids = pd.Series(sorted(B.record_id.unique())).sample(min(a.sample, B.record_id.nunique()), random_state=SEED)
        B = B[B.record_id.isin(set(ids))].reset_index(drop=True)
        print(f"sample: {B.record_id.nunique()} books, {len(B)} blocks")

    if not a.no_llm and len(B):
        system, _ = load_prompt(PROMPT, PROMPT_VERSION)
        run = Run("detect", a.model, PROMPT, PROMPT_VERSION,
                  budget=getattr(a, "budget", None), planned=len(B), input_checksum=sha256(B.text.str.cat()),
                  notes=f"{len(B)} blocks from {a.pages}")
        answers: dict[int, dict] = {}
        stop, over = threading.Event(), threading.Event()
        t0 = time.time()

        def ask(k: int, b) -> None:
            if over.is_set():
                return
            r = recs.loc[b.record_id] if b.record_id in recs.index else None
            ctx = (f"Title: {r.title if r is not None else ''}\nYear: {r.year if r is not None else ''}\n"
                   f"Place: {r.place if r is not None else ''}\nLanguage of original: "
                   f"{r.orig_lang if r is not None else ''}\n")
            user = (f"{ctx}\nCandidate block: pages {b.first_page}–{b.last_page} of the scan "
                    f"(trigger: {b.trigger}; METS: {b.mets_type or '-'}; TOC: {b.toc or '-'})\n\n{b.text}")
            try:
                res = call(a.model, system, user, SCHEMA, seed=SEED, extra={"reasoning": {"enabled": False}})
            except FatalAPIError:
                over.set()
                raise
            except Exception as exc:  # noqa: BLE001 - left unanswered; a re-run asks again (cached ones are free)
                log(f"  call failed ({b.record_id} p. {b.first_page}): {exc}")
                return
            ans = res["content"]
            ans["evidence_status"], ans["evidence_verified"], ans["evidence_score"] = quote_check(
                ans["evidence"], b.text, (b.toc, b.mets_type))
            run.record(res, [{"record_id": b.record_id, "first_page": b.first_page, **ans}])
            answers[k] = ans
            if run.over(a.budget):
                over.set()

        def status(final: bool = False) -> None:
            el = time.time() - t0
            n = len(answers)
            rate = n / max(el, 1) * 60
            log(f"{'DONE ' if final else ''}{n}/{len(B)} blocks ({n / len(B):.0%}) | {rate:.0f}/min | "
                f"ETA {(len(B) - n) / max(rate, 1e-9):.0f} min | ${run.meta['cost_usd']:.3f} | "
                f"cached {run.meta['n_cached']}")

        def ticker() -> None:
            while not stop.wait(60):
                status()

        threading.Thread(target=ticker, daemon=True).start()
        try:
            with ThreadPoolExecutor(max_workers=a.workers) as ex:
                for f in [ex.submit(ask, k, b) for k, b in enumerate(B.itertuples())]:
                    f.result()
        finally:
            stop.set()
            status(final=True)
            run.close()
        A = pd.DataFrame([answers.get(k, {}) for k in range(len(B))], index=B.index)
        B = pd.concat([B, A], axis=1)
        B["model"], B["prompt_version"], B["run_id"] = a.model, PROMPT_VERSION, run.id
        missing = len(B) - len(answers)
        if missing:
            log(f"{missing} blocks without an answer (failed calls or budget): re-run the same command")

    out = ROOT / "data" / "interim"
    B.drop(columns=["text"]).to_csv(out / f"{a.out_prefix}_blocks.csv", index=False, lineterminator="\n")
    if "tp_broad" in B:
        bk = books_from_blocks(B)
        bk.to_csv(out / f"{a.out_prefix}_books.csv", lineterminator="\n")
        print(bk[["tp_broad", "tp_proper"]].sum().to_dict(), "of", len(bk), "books with candidate blocks")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
