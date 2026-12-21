"""Second reading of paratext blocks (D70, 2026-12-14): does this paratext say anything about the translation (the
dissertation's low bar: the action, the translator, the original or the product), whoever wrote it?

    uv run python -m pipeline.reflects --corpus tpdp                       # the check first (≈ $0.06)
    caffeinate -i uv run python -m pipeline.reflects --corpus vd18 --budget 2
    caffeinate -i uv run python -m pipeline.reflects --corpus vd17 --budget 1.5
    caffeinate -i uv run python -m pipeline.reflects --corpus mk --budget 1.5

Why: detection (`detect_paratext_v2`) asked "reflects?" (`tp_proper`) only of paratexts by the translator or an
editor presenting the translation, and at a higher bar ("as a translation": method, choice, difficulty). D70 sets
the dissertation's bar (Appendix 3) for every writer: an author's preface written for the German edition, a
publisher's note that speaks of the translation, a dedication that does, all count; a translator's preface or
dedication that does not reflect still makes a set, marked.

Items: every detected paratext block (`is_paratext`) of the corpus not already `tp_proper` (those reflect at the
higher bar), title pages left out. `--corpus tpdp`: every block of the dissertation's **tuning** items and of the
items it found without a preface (`Preface` = 0, in no split); the held-out test items are not read (D8). Its report
compares "any block reflects" with TPDP `Preface` item by item.

Text: the block's pages from cache/ocr (as detection read them, `pipeline.detect.block_text`). Prompt
`detect_reflects_v2`; the evidence quote is checked against the text (D41), and `reflects` counts only with a
verified quote (`reflects_ok`). Items go in a fixed random order; the pilot (D66) judges the first 10%.
Resumable: blocks already answered are skipped (and the model's answers are cached).

Output: data/interim/reflects/<corpus>_reflects_v2.csv (one row per block: record_id, manifest, first_page,
last_page, the detection labels, the answers, evidence status); reports/reflects_<corpus>.md.
"""
from __future__ import annotations

import argparse
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

from pipeline.llm import (
    ROOT,
    FatalAPIError,
    Run,
    call,
    load_prompt,
    log,
    progress,
    sha256,
)

INTERIM = ROOT / "data" / "interim"
OUT = INTERIM / "reflects"
REPORTS = ROOT / "reports"
PROMPT, VERSION = "detect_reflects", "v3"
PREV = "v2"     # answers kept from v2 unless v3 re-asks them (reflects with a quote not found in the text, D70)
SEED = 1750
KINDS = ["title_page", "preface", "dedication", "note_to_reader", "introduction", "postface", "notes", "approbation",
         "privilege", "contents", "main_text", "other"]
SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["reflects", "kind", "writer_role", "for_translation", "primary_purpose", "evidence",
                       "certainty"],
          "properties": {
              "reflects": {"type": "boolean"},
              "kind": {"type": "string", "enum": KINDS},
              "writer_role": {"type": "string",
                              "enum": ["translator", "editor", "publisher", "author", "censor", "other", "unknown"]},
              "for_translation": {"type": "boolean"},
              "primary_purpose": {"type": "boolean"},
              "evidence": {"type": "string"},
              "certainty": {"type": "string", "enum": ["certain", "likely", "unsure"]}}}
FILES = {"vd17": ["vd17_detect", "vd17_sbb_detect", "vd17_ocr_detect", "vd17_ocr_libs_detect", "vd17_ocr_halle_detect"],
         "vd18": ["vd18_detect", "vd18_sbb_detect", "vd18_ocr_detect", "vd18_ocr_libs_detect", "vd18_ocr_halle_detect"],
         "mk": ["mk_mdz_detect", "mk_sbb_detect", "mk_onb_ocr_detect", "mk_ocr_detect", "mk_ia_items_detect"],
         "tpdp": ["tpdp_mdz_detect"]}
KEY = ["record_id", "manifest", "first_page", "last_page"]
# D70 "the paratext itself has to prove it": a paratext not shown to be the translator's counts only when its quote
# names the translation (2026-12-15, after two TPDP checks in which the model wavered on authors' own prefaces).
TRANSLATION_WORD = re.compile(   # German (with OCR and 17th-c. forms), Latin, French, Italian, English; languages
    r"[uüvmöp]e?ber-?\s?[sf]([eä][tzßsʒkhfg]|\b)|[uüv]e?bertrag|verdeut|verteut|verdolmetsch|dol+metsch|"
    r"in(s|\s+das|\s+die)\s+[dt]eut|translat|transf|tradu[ci]|tradot|traduz|o-?\s?riginal|urschrift|urtext|grundtext|"
    r"sprache|(deutsch|teutsch|latein|\w+ische)\s+sprach|lingua|idiom|interpre|convers(us|a|um)\b|"
    r"convert(end|ere|it)|vers(io|ion)|\bverti(t|mus)?\b|"
    r"\b(franz|frantz|fran[cç]ois|engl|latein|latin|itali|spanisch|span(ien|ier)|holl[aä]nd|nie?derl[aä]nd|griech|"
    r"graec|hebr[aä]|schwed|d[aä]nisch|russisch|polnisch|b[oö]e?hm)|deutsche[nr]?\s+(ausgabe|leser)", re.IGNORECASE)


NOT_PARATEXT = {"title_page", "main_text", "contents"}   # read but never counted: the title page's "übersetzt" is no
                                                        # reflection (D70), main text and contents are not paratext


def shown(row: dict) -> bool:
    """Does this block count as reflecting under D70? The translator's (as the model read the writer, D70: only when
    the text shows it) with a verified quote; anyone else's only if the verified quote also names the translation."""
    if str(row.get("reflects_ok")) != "True" or str(row.get("kind")) in NOT_PARATEXT:
        return False
    if str(row.get("writer_role")) == "translator":
        return True
    return bool(TRANSLATION_WORD.search(str(row.get("evidence") or "").replace("ſ", "s")))


def tpdp_scope() -> tuple[set[str], dict[str, str]]:
    """The TPDP items that may be read (tuning + `Preface` = 0, never test, D8) and each one's `Preface`."""
    d = pd.read_excel(ROOT / "data" / "raw" / "TPDP.xlsx", sheet_name="Translations database")
    pref = dict(zip("tpdp:" + d["TP ID (new)"].astype(str), d["Preface"].astype(str)))
    s = pd.read_csv(ROOT / "data" / "gold" / "split_v0.csv", dtype=str)
    test = set("tpdp:" + s[s.set == "test"].item_id)
    tune = set("tpdp:" + s[s.set == "tune"].item_id)
    ok = {k for k, v in pref.items() if k not in test and (k in tune or v == "0")}
    return ok, pref


def items(corpus: str) -> pd.DataFrame:
    from pipeline.detect import is_true
    parts = [pd.read_csv(f, dtype=str, low_memory=False).assign(source=f.stem.removesuffix("_blocks"))
             for n in FILES[corpus] if (f := INTERIM / f"{n}_blocks.csv").exists()]
    B = pd.concat(parts, ignore_index=True)
    B = B[B.is_paratext.map(is_true) & (B.paratext_type != "title_page")]
    if corpus == "tpdp":
        ok, _ = tpdp_scope()
        B = B[B.record_id.isin(ok)]               # every block, tp_proper too: the check is per item
    else:
        B = B[~B.tp_proper.map(is_true)]
    B = B.drop_duplicates(KEY)
    order = list(range(len(B)))
    random.Random(SEED).shuffle(order)               # D66: a fixed random order, so the first 10% is a fair sample
    return B.iloc[order].reset_index(drop=True)


def context(cat, rid: str) -> str:
    c = cat.get(rid)
    return ("Catalogue record (for orientation only; not part of the paratext, never evidence):\n"
            f"Title: {c['title']}\nTranslation note: {c['resp']}\nImprint: {c['imprint']}\n")


def _key(df: pd.DataFrame) -> set[tuple]:
    return set(map(tuple, df[KEY].astype(str).values))


def _read(corpus: str, version: str) -> pd.DataFrame:
    f = OUT / f"{corpus}_reflects_{version}.csv"
    return pd.read_csv(f, dtype=str) if f.exists() else pd.DataFrame(columns=KEY)


def kept_from_prev(corpus: str) -> set[tuple]:
    """Blocks whose v2 answer stands: answered with text, and not "reflects" on a quote missing from the text (those
    quoted the catalogue record: v3 asks them again)."""
    P = _read(corpus, PREV)
    if P.empty:
        return set()
    redo = P.get("no_text", pd.Series("", index=P.index)).astype(str).eq("True") | (
        P.reflects.astype(str).eq("True") & P.evidence_status.astype(str).eq("unverified"))
    return _key(P[~redo])


def answers(corpus: str) -> pd.DataFrame:
    """One answer per block: v3 where asked, else v2 (all later steps read this)."""
    N, P = _read(corpus, VERSION), _read(corpus, PREV)
    if not P.empty and not N.empty:
        P = P[[k not in _key(N) for k in map(tuple, P[KEY].astype(str).values)]]
    P = P.assign(prompt=PREV) if not P.empty else P
    N = N.assign(prompt=VERSION) if not N.empty else N
    return pd.concat([P, N], ignore_index=True)


TRANSLATOR_KINDS = {"preface", "note_to_reader", "introduction", "postface", "notes", "dedication", "other"}
NEVER_IN_SET = NOT_PARATEXT | {"approbation", "privilege"}   # D70: out of the set (approbations recorded apart)


def d70_select(B: pd.DataFrame, corpus: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """D70 (David, 2026-12-14): which detected paratext blocks belong in a set. `B`: every paratext block of the
    corpus (detection's blocks files, title pages left out). A block is in when
    - detection found it reflecting (`tp_proper`): `d70` = reflects_detection;
    - this reading counts it (`shown`: the translator's verified "yes", or anyone else's quote naming the
      translation): reflects;
    - the translator wrote it (as this reading saw the writer; unsigned = not the translator), a preface-type
      paratext or a dedication, reflecting or not: translator;
    - it was never asked (no answer yet, e.g. detected after the reflects run, or no text) and detection had it as
      the translator's or an editor's presentation (`tp_broad`): unasked (the old rule stands until it is asked).
    Never: title pages, main text, contents, approbations and privileges. Returns (blocks in, out-of-scope records):
    the second lists every record that had a `tp_broad` block (a set before D70) and now has none, with the reason."""
    from pipeline.detect import is_true
    A = answers(corpus)
    B = B.copy()
    for k in KEY:
        B[k] = B[k].astype(str)
    if len(A):
        A = A.copy()
        A["shown"] = [shown(r) for r in A.to_dict("records")]
        A = A.drop_duplicates(KEY, keep="last").set_index(KEY)
        cols = {"kind": "d70_kind", "writer_role": "d70_writer", "shown": "d70_shown", "evidence": "d70_evidence",
                "no_text": "d70_no_text", "primary_purpose": "d70_primary"}
        B = B.join(A.reindex(columns=list(cols)).rename(columns=cols), on=KEY)
    else:
        for c in ["d70_kind", "d70_writer", "d70_shown", "d70_evidence", "d70_no_text", "d70_primary"]:
            B[c] = None

    def reason(r) -> str:
        asked = isinstance(r.d70_kind, str) and str(r.d70_no_text) != "True"
        if is_true(r.tp_proper) and not (asked and r.d70_kind in NEVER_IN_SET):
            return "reflects_detection"
        if not asked:
            return "unasked" if is_true(r.tp_broad) else ""
        if r.d70_kind in NEVER_IN_SET:
            return ""
        if is_true(r.d70_shown):
            return "reflects"
        if r.d70_writer == "translator" and r.d70_kind in TRANSLATOR_KINDS:
            return "translator"
        return ""

    B["d70"] = [reason(r) for r in B.itertuples()]
    shown_ev = B.d70.eq("reflects") & B.d70_evidence.notna()
    B.loc[shown_ev, "evidence"] = B.loc[shown_ev, "d70_evidence"]      # the quote that shows it (pick_segments)
    keep = B[B.d70.ne("")]
    before = B[B.tp_broad.map(is_true)]
    gone = sorted(set(before.record_id) - set(keep.record_id))
    out = []
    for rid in gone:
        g = before[before.record_id.eq(rid)]
        parts = [f"{(k if isinstance(k, str) else t)}/{(w if isinstance(w, str) else dw)}"
                 for k, t, w, dw in zip(g.d70_kind, g.paratext_type, g.d70_writer, g.writer_role)]
        out.append({"record_id": rid, "manifest": g.manifest.iloc[0], "blocks": " ".join(parts),
                    "reason": "no paratext reflects and none is the translator's"})
    return keep, pd.DataFrame(out, columns=["record_id", "manifest", "blocks", "reason"])


def pilot_checks(rows: list[dict]) -> list:
    """Rules fixed before the run (2026-12-14): answers come back, quotes check, the share that reflects is
    plausible (most of these blocks are authors' prefaces: few should reflect)."""
    from pipeline.pilot import Check, share
    n = len(rows)
    ans = [r for r in rows if r.get("kind")]
    refl = [r for r in ans if str(r.get("reflects")) == "True"]
    ver = [r for r in refl if r.get("evidence_status") != "unverified"]
    return [Check("blocks answered", share(len(ans), n), len(ans) >= .95 * n, "≥ 95%"),
            Check("blocks without text", share(sum(1 for r in rows if r.get("no_text")), n),
                  sum(1 for r in rows if r.get("no_text")) <= .05 * n, "≤ 5%"),
            Check("quotes verified where it reflects", share(len(ver), len(refl)),
                  not refl or len(ver) >= .7 * len(refl), "≥ 70%"),
            Check("blocks that reflect", share(len(refl), len(ans)), .02 * len(ans) <= len(refl) <= .8 * len(ans),
                  "2–80%", "warn")]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", required=True, choices=sorted(FILES))
    ap.add_argument("--model", default="deepseek/deepseek-v4-flash")
    ap.add_argument("--budget", type=float, default=0.2)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, help="only the first N items (a test)")
    ap.add_argument("--pilot-only", action="store_true")
    ap.add_argument("--no-pilot", action="store_true")
    ap.add_argument("--report-only", action="store_true", help="rewrite the report from the output file; no calls")
    a = ap.parse_args()
    if a.report_only:
        report(a.corpus)
        return
    from pipeline import pilot, quote
    from pipeline.detect import block_text
    from pipeline.tp_texts import Catalogue

    B = items(a.corpus)
    if a.limit:
        B = B.head(a.limit)
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{a.corpus}_reflects_{VERSION}.csv"
    done = pd.read_csv(out, dtype=str) if out.exists() else pd.DataFrame(columns=KEY)
    if "no_text" in done:                            # a block without text is asked again once its pages are there
        done = done[~done.no_text.astype(str).eq("True")]
    have = set(map(tuple, done[KEY].astype(str).values)) | kept_from_prev(a.corpus)
    todo = [b for b in B.itertuples() if (b.record_id, b.manifest, str(b.first_page), str(b.last_page)) not in have]
    log(f"{a.corpus}: {len(B)} paratext blocks to read, {len(B) - len(todo)} done before, {len(todo)} now "
        f"(model {a.model}, prompt {PROMPT}_{VERSION}, budget ${a.budget})")
    if not todo:
        report(a.corpus)
        return
    cat = Catalogue("tpdp" if a.corpus == "tpdp" else a.corpus)
    system, _ = load_prompt(PROMPT, VERSION)
    run = Run("reflects", a.model, PROMPT, VERSION, budget=a.budget, planned=len(todo),
              input_checksum=sha256(" ".join(f"{b.record_id}:{b.first_page}" for b in todo)),
              notes=f"{a.corpus}: {len(todo)} paratext blocks (D70)")
    rows, lock, t0 = [], threading.Lock(), time.time()
    n_pilot = 0 if a.no_pilot or len(todo) < 50 else pilot.size(len(todo))
    stop = threading.Event()

    def one(b) -> dict:
        row = {k: getattr(b, k) for k in KEY} | {"source": b.source, "det_type": b.paratext_type,
                                                  "det_writer": b.writer_role, "det_tp_broad": b.tp_broad,
                                                  "det_tp_proper": b.tp_proper}
        if stop.is_set():
            return row
        pages = list(range(int(b.first_page), int(b.last_page) + 1))
        text = block_text(b.manifest, pages)
        if len(text.split()) < 10:
            return row | {"no_text": True}
        user = (f"{context(cat, b.record_id)}\nParatext text (pages {pages[0]}–{pages[-1]} of the scan; judge and quote only "
                f"this):\n\n{text}")
        try:
            res = call(a.model, system, user, SCHEMA, seed=SEED, extra={"reasoning": {"enabled": False}})
        except FatalAPIError:
            stop.set()
            raise
        except Exception as exc:  # noqa: BLE001 — left unanswered; the same command asks again
            log(f"  call failed ({b.record_id} p. {b.first_page}): {exc}")
            return row
        ans = res["content"]
        status, score = quote.check(ans.get("evidence", ""), text) if ans.get("evidence") else ("none", 0.0)
        row |= ans | {"evidence_status": status, "evidence_score": round(score, 3),
                      "reflects_ok": bool(ans.get("reflects")) and status != "unverified"}
        run.record(res, [row])
        if run.over(a.budget):
            stop.set()
        return row

    def write() -> None:
        cols = KEY + [c for c in ["source", "det_type", "det_writer", "det_tp_broad", "det_tp_proper", "no_text",
                                  "reflects", "reflects_ok", "kind", "writer_role", "for_translation",
                                  "primary_purpose", "certainty", "evidence", "evidence_status", "evidence_score"]]
        new = pd.DataFrame([r for r in rows if r.get("kind") or r.get("no_text")], columns=cols)
        pd.concat([done, new], ignore_index=True).to_csv(out, index=False, lineterminator="\n")

    try:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(one, b) for b in todo]
            for k, f in enumerate(as_completed(futs), 1):
                with lock:
                    rows.append(f.result())
                if k % 100 == 0 or k == len(todo):
                    log(progress(k, len(todo), t0, run.meta["cost_usd"]))
                    write()
                if k == n_pilot and not pilot.judge(pilot_checks(rows), pilot_samples(rows), run.dir, k, len(todo),
                                                     a.pilot_only, log):
                    stop.set()
                    for g in futs:
                        g.cancel()
                    break
                if stop.is_set() and k < len(todo):
                    for g in futs:
                        g.cancel()
                    break
    finally:
        write()
        run.close()
    report(a.corpus)


def pilot_samples(rows: list[dict], k: int = 8) -> list[str]:
    got = [r for r in rows if r.get("kind")]
    random.Random(SEED).shuffle(got)
    return [f"{r['record_id']} p. {r['first_page']}–{r['last_page']} ({r['det_type']}/{r['det_writer']}): "
            f"reflects {r.get('reflects')} [{r.get('evidence_status')}], {r.get('kind')}/{r.get('writer_role')}, "
            f"“{str(r.get('evidence', ''))[:90]}”" for r in got[:k]]


def report(corpus: str) -> None:
    R = answers(corpus)
    R["shown"] = [shown(r) for r in R.to_dict("records")]
    ok = R.shown
    lines = [f"# Does the paratext reflect on the translation? — {corpus} (D70, `{PROMPT}` {PREV} + {VERSION})", "",
             f"Prompt per block: {R.prompt.value_counts().to_dict() if 'prompt' in R else {}}.", "",
             (f"{len(R)} blocks read; reflect with a verified quote {int(R.reflects_ok.astype(str).eq('True').sum())}; "
             f"of those counted (`shown`: the translator's, or naming the translation) {int(ok.sum())}; "
             f"no text {int(R.no_text.astype(str).eq('True').sum())}."),
             "", "| writer (this reading) | blocks | reflect (verified) | counted |", "|---|---|---|---|"]
    for w, g in R.groupby("writer_role"):
        lines.append(f"| {w} | {len(g)} | {int(g.reflects_ok.astype(str).eq('True').sum())} | {int(g.shown.sum())} |")
    lines += ["", "| kind (this reading) | blocks | reflect (verified) | counted |", "|---|---|---|---|"]
    for w, g in R.groupby("kind"):
        lines.append(f"| {w} | {len(g)} | {int(g.reflects_ok.astype(str).eq('True').sum())} | {int(g.shown.sum())} |")
    if corpus == "tpdp":
        ok_ids, pref = tpdp_scope()
        books = pd.read_csv(INTERIM / "tpdp_mdz_detect_books.csv", dtype=str)
        seen = sorted(set(books.record_id) & ok_ids)       # items detection read; no paratext block = no reflection
        hit = set(R[ok].record_id)
        t = pd.DataFrame({"Preface": [pref[i] for i in seen], "reflects": [i in hit for i in seen]}, index=seen)
        lines += ["", "## Against the dissertation (TPDP `Preface`, tuning items and `Preface` = 0 items; D8)", "",
                  f"{len(seen)} items detection read. Item reflects = any block counted (`shown`).", "",
                  "| TPDP Preface | items | reflects | does not |", "|---|---|---|---|"]
        for v, g in t.groupby("Preface"):
            lines.append(f"| {v} | {len(g)} | {int(g.reflects.sum())} | {int((~g.reflects).sum())} |")
        lines += ["", "Disagreements:", ""]
        for rid, r in t[(t.Preface == "1") != t.reflects].iterrows():
            lines.append(f"- {rid}: Preface {r.Preface}, reflects {r.reflects}")
    (REPORTS / f"reflects_{corpus}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"written reports/reflects_{corpus}.md ({len(R)} blocks, v2 answers kept where v3 did not ask again)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
