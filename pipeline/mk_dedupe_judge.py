"""M2 dedupe: a model judges record pairs the rules could not decide (prompt `mk_dedupe_v1` / `v2` / `v3`).

    # the 60-pair label sheet (comparison with David's verdicts; scripts/mk_dedupe_score.py scores them)
    uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v2
    # all uncertain pairs of mk_dedupe_pairs_v1.csv (D35; David's laptop: many calls, D13)
    caffeinate -i uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v2 --uncertain
    uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v2 --uncertain --sample 50
    # after the full run: a fresh blind 40-pair sheet to check v2 (pairs not among the 60)
    uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v2 --check-sheet
    # v3 (D44/D45): the same pairs v2 judged (≈ 400, ≈ $0.10), the 60-pair sheet, then a blind sheet of the pairs
    # where v3 and v2 disagree (data/gold/mk_dedupe_check_v3.csv; scored by scripts/mk_dedupe_score.py)
    uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v3 --uncertain --same-pairs-as v2
    uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v3
    uv run python -m pipeline.mk_dedupe_judge --model openai/gpt-5.6-luna --version v3 --diff-sheet

Records are shown with their parsed fields (pass B, original + supplement), the place and publisher resolved from
the catalogue order where the entry says "Ebend." (`mk_imprint`), and the verbatim entry text. 10 pairs per call.
Label sheet → data/interim/mk_dedupe_judge_<version>_<model>.csv (never into the sheet: David labels blind).
Uncertain pairs → data/interim/mk_dedupe_judge_<version>_<model>_uncertain.csv (a, b, verdict, reason), appended
after every call, so a re-run continues where it stopped (D26); parallel workers; status line every minute;
hard budget stop. Every run is logged (runs/, reports/costs.csv); calls are cached.
"""
from __future__ import annotations

import argparse
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from pipeline.llm import (
    ROOT,
    FatalAPIError,
    Run,
    call,
    check_key,
    load_prompt,
    log,
    sha256,
)
from pipeline.mk_dedupe import author_shown
from pipeline.mk_variant import pass_b_frame

PROMPT = "mk_dedupe"
TODO = ROOT / "data/gold/mk_dedupe_todo.csv"
PAIRS = ROOT / "data/interim/mk_dedupe_pairs_v1.csv"
IMPRINT = ROOT / "data/interim/mk_imprint_v1.csv"
CHECK = ROOT / "data/gold/mk_dedupe_check_v2.csv"
CHECK_KEY = ROOT / "data/interim/mk_dedupe_check_v2_key.csv"
CHECK3 = ROOT / "data/gold/mk_dedupe_check_v3.csv"
CHECK3_KEY = ROOT / "data/interim/mk_dedupe_check_v3_key.csv"
DIFF_MAX = 40
PER_CALL = 10
SEED = 1750
VERDICTS = ["same_edition", "same_translation", "same_work", "different", "unclear"]
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["pairs"],
    "properties": {"pairs": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["pair", "verdict", "reason"],
        "properties": {"pair": {"type": "integer"}, "verdict": {"type": "string", "enum": VERDICTS},
                       "reason": {"type": "string"}}}}}}
# v3 (D44/D45): two flags per pair, for counting (serial records; records naming several works)
SCHEMA_V3 = {
    "type": "object", "additionalProperties": False, "required": ["pairs"],
    "properties": {"pairs": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["pair", "verdict", "reason", "serial", "aggregate"],
        "properties": {"pair": {"type": "integer"}, "verdict": {"type": "string", "enum": VERDICTS},
                       "reason": {"type": "string"}, "serial": {"type": "boolean"},
                       "aggregate": {"type": "boolean"}}}}}}


def schema(version: str) -> dict:
    return SCHEMA_V3 if version >= "v3" else SCHEMA


def flags(q: dict) -> dict:
    return {k: q[k] for k in ("serial", "aggregate") if k in q}


# label-sheet proposals and David's answers mapped to the same scale
PROPOSED = {"edition": "same_edition", "translation": "same_translation", "work": "same_work", "near": "unclear"}
_lock = threading.Lock()


def out_path(model: str, version: str = "v1", uncertain: bool = False) -> Path:
    return ROOT / "data/interim" / (f"mk_dedupe_judge_{version}_{model.split('/')[-1]}"
                                    f"{'_uncertain' if uncertain else ''}.csv")


def records() -> pd.DataFrame:
    f = pass_b_frame()
    f["rec_id"] = f.entry_id + "#" + f.book_no.str.replace(r"\.0$", "", regex=True)
    if IMPRINT.exists():
        im = pd.read_csv(IMPRINT, dtype=str, keep_default_na=False)
        im["rec_id"] = im.entry_id + "#" + im.book_no.str.replace(r"\.0$", "", regex=True)
        f = f.merge(im[["rec_id", "place_resolved", "publisher_resolved"]], on="rec_id", how="left")
    return f.fillna("").set_index("rec_id")


def _au(r: pd.Series) -> str:
    return author_shown(r.author_norm, r.author, r.get("author_inferred", ""), r.get("author_basis", ""))


def render(pair: int, a: pd.Series, b: pd.Series, resolved: bool = False) -> str:
    def rec(label: str, r: pd.Series) -> str:
        place, pub = r.place or "-", r.publisher or "-"
        if resolved:   # v2: the imprint as resolved from the catalogue order ("Ebend." -> the place named before)
            place = r.get("place_resolved") or place
            pub = r.get("publisher_resolved") or pub
        return (f"{label}: catalogue {r.catalogue.replace('_', ' ')} | author: {_au(r) or '-'} | "
                f"title: {r.title_norm or r.title} | translator: {r.translator_norm or '-'} | place: {place}"
                f" | publisher: {pub} | edition: {r.edition or '-'} | volumes: {r.volumes or '-'}\n"
                f"   text: {r.entry_text[:500]}")
    return f"### pair {pair}\n{rec('A', a)}\n{rec('B', b)}"


def ask(model: str, system: str, blocks: list[str], version: str = "v2") -> dict:
    return call(model, system, "\n\n".join(blocks), schema(version),
                extra={"provider": {"require_parameters": True}} if model.startswith("deepseek/") else None)


def label_sheet_run(a, system: str, by: pd.DataFrame) -> None:
    todo = pd.read_csv(TODO, dtype=str, keep_default_na=False)
    blocks = [render(int(r.pair), by.loc[r.a], by.loc[r.b], a.version != "v1") for r in todo.itertuples()]
    run = Run("mk_dedupe_judge", a.model, PROMPT, a.version,
              budget=getattr(a, "budget", None), input_checksum=sha256("\n".join(blocks)),
              notes=f"{len(todo)} label-sheet pairs")
    rows = []
    try:
        for k in range(0, len(blocks), PER_CALL):
            if run.over(a.budget):
                break
            res = ask(a.model, system, blocks[k:k + PER_CALL], a.version)
            items = [{"pair": p["pair"], "verdict": p["verdict"], "reason": p["reason"], **flags(p), "model": a.model,
                      "model_served": res.get("model_served", ""), "prompt_version": a.version, "run_id": run.id}
                     for p in res["content"]["pairs"]]
            run.record(res, items)
            rows += items
    finally:
        run.close()
    pd.DataFrame(rows).to_csv(out_path(a.model, a.version), index=False, lineterminator="\n")
    log(f"{len(rows)} verdicts -> {out_path(a.model, a.version).name}; ${run.meta['cost_usd']:.4f}")


def uncertain_pairs() -> pd.DataFrame:
    p = pd.read_csv(PAIRS, dtype=str, keep_default_na=False)
    p = p[p.uncertain == "True"][["a", "b", "level", "why"]]
    return p.sort_values(["a", "b"]).reset_index(drop=True)


def uncertain_run(a, system: str, by: pd.DataFrame) -> None:
    p = uncertain_pairs()
    if a.same_pairs_as:                         # v3's check: exactly the pairs an earlier version judged (D44)
        prev = pd.read_csv(out_path(a.model, a.same_pairs_as, uncertain=True), dtype=str, keep_default_na=False)
        p = p.merge(prev[["a", "b"]].drop_duplicates(), on=["a", "b"])
    if a.sample:
        p = p.sample(min(a.sample, len(p)), random_state=SEED).sort_values(["a", "b"]).reset_index(drop=True)
    out = out_path(a.model, a.version, uncertain=True)
    done: set[tuple[str, str]] = set()
    if out.exists() and out.stat().st_size:
        d = pd.read_csv(out, dtype=str, keep_default_na=False)
        done = set(zip(d.a, d.b))
    todo = [(r.a, r.b) for r in p.itertuples() if (r.a, r.b) not in done]
    batches = [todo[k:k + PER_CALL] for k in range(0, len(todo), PER_CALL)]
    log(f"{len(p)} uncertain pairs, {len(done)} judged before, {len(todo)} to do in {len(batches)} calls; "
        f"{a.model}, prompt {PROMPT}_{a.version}, budget ${a.budget}")
    if not batches:
        return
    run = Run("mk_dedupe_judge", a.model, PROMPT, a.version,
              budget=getattr(a, "budget", None), input_checksum=sha256("\n".join(f"{x}|{y}" for x, y in todo)),
              notes=f"uncertain pairs: {len(todo)} of {len(p)}")
    over, stop = threading.Event(), threading.Event()
    stats = {"pairs": 0, "failed": 0}
    t0 = time.time()

    def one(batch: list[tuple[str, str]]) -> None:
        if over.is_set():
            return
        blocks = [render(k + 1, by.loc[x], by.loc[y], True) for k, (x, y) in enumerate(batch)]
        try:
            res = ask(a.model, system, blocks, a.version)
        except FatalAPIError:
            over.set()
            raise
        except Exception as exc:  # noqa: BLE001 - left for the next run (cached calls are free)
            log(f"  call failed ({batch[0][0]} …): {exc}")
            with _lock:
                stats["failed"] += 1
            return
        got = {int(q["pair"]): q for q in res["content"]["pairs"]}
        rows = [{"a": x, "b": y, "verdict": got[k + 1]["verdict"], "reason": got[k + 1]["reason"],
                 **flags(got[k + 1]), "model": a.model, "model_served": res.get("model_served", ""), "prompt_version": a.version,
                 "run_id": run.id} for k, (x, y) in enumerate(batch) if k + 1 in got]
        run.record(res, rows)
        with _lock:
            new = not out.exists() or out.stat().st_size == 0
            pd.DataFrame(rows).to_csv(out, mode="a", header=new, index=False, lineterminator="\n")
            stats["pairs"] += len(rows)
        if run.over(a.budget) and not over.is_set():
            over.set()

    def status(final: bool = False) -> None:
        el = time.time() - t0
        n = stats["pairs"]
        rate = n / max(el, 1) * 60
        log(f"{'DONE ' if final else ''}{n}/{len(todo)} pairs ({n / len(todo):.0%}) | {rate:.0f}/min | ETA "
            f"{(len(todo) - n) / max(rate, 1e-9):.0f} min | ${run.meta['cost_usd']:.3f} | failed calls {stats['failed']}")

    def ticker() -> None:
        while not stop.wait(60):
            status()

    threading.Thread(target=ticker, daemon=True).start()
    try:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            for f in [ex.submit(one, b) for b in batches]:
                f.result()
    finally:
        stop.set()
        status(final=True)
        run.close()


def check_sheet(a, by: pd.DataFrame) -> None:
    """40 pairs judged by the model, not among the 60, stratified by verdict; blind (verdict in the key file)."""
    if CHECK.exists() and (pd.read_csv(CHECK, dtype=str, keep_default_na=False).david.str.strip() != "").any():
        raise SystemExit(f"{CHECK.name} already holds verdicts: not overwritten")
    j = pd.read_csv(out_path(a.model, a.version, uncertain=True), dtype=str, keep_default_na=False)
    sheet = pd.read_csv(TODO, dtype=str, keep_default_na=False)
    j = j[~j.apply(lambda r: (r.a, r.b) in set(zip(sheet.a, sheet.b)) or (r.b, r.a) in set(zip(sheet.a, sheet.b)),
                   axis=1)]
    want = {"same_edition": 10, "same_translation": 10, "same_work": 10, "different": 7, "unclear": 3}
    rng = random.Random(SEED)
    picks = []
    for v, n in want.items():
        g = j[j.verdict == v]
        picks.append(g.sample(min(n, len(g)), random_state=rng.randint(0, 10**6)))
    s = pd.concat(picks).sample(frac=1, random_state=SEED).reset_index(drop=True)

    def show(rid: str) -> str:
        r = by.loc[rid]
        return (f"[{r.catalogue}] {_au(r) or '-'} | {(r.title_norm or r.title)[:140]} | transl.: "
                f"{r.translator_norm or '-'} | {r.get('place_resolved') or r.place or '-'}, "
                f"{r.get('publisher_resolved') or r.publisher or '-'} | ed. {r.edition or '-'} | vol. {r.volumes or '-'}")
    out = pd.DataFrame({"pair": range(1, len(s) + 1), "a": s.a, "b": s.b, "a_text": s.a.map(show),
                        "b_text": s.b.map(show), "david": "", "note": ""})
    out.to_csv(CHECK, index=False, lineterminator="\n")
    s.assign(pair=range(1, len(s) + 1))[["pair", "a", "b", "verdict", "reason"]].to_csv(
        CHECK_KEY, index=False, lineterminator="\n")
    log(f"{len(out)} pairs -> {CHECK.relative_to(ROOT)} (blind; key in {CHECK_KEY.name})")


def diff_sheet(a, by: pd.DataFrame) -> None:
    """The check of v3 (D44): a blind sheet of the pairs where v3 and v2 disagree, among the pairs both judged —
    not the 60 of the label sheet, not the 38 of v2's check sheet (v3 was written from those). At most DIFF_MAX,
    drawn at random. The key keeps both verdicts; scripts/mk_dedupe_score.py scores which one David agrees with."""
    if CHECK3.exists() and (pd.read_csv(CHECK3, dtype=str, keep_default_na=False).david.str.strip() != "").any():
        raise SystemExit(f"{CHECK3.name} already holds verdicts: not overwritten")
    v3 = pd.read_csv(out_path(a.model, a.version, uncertain=True), dtype=str, keep_default_na=False)
    v2 = pd.read_csv(out_path(a.model, "v2", uncertain=True), dtype=str, keep_default_na=False)
    x = v3.merge(v2[["a", "b", "verdict", "reason"]], on=["a", "b"], suffixes=("_v3", "_v2"))
    seen = set()
    for f in (TODO, CHECK):
        g = pd.read_csv(f, dtype=str, keep_default_na=False)
        seen |= set(zip(g.a, g.b)) | set(zip(g.b, g.a))
    both = x[~x.apply(lambda r: (r.a, r.b) in seen, axis=1)]
    d = both[both.verdict_v3 != both.verdict_v2]
    log(f"{len(x)} pairs judged by both; {len(both)} outside the earlier sheets; v3 differs from v2 on {len(d)} "
        f"({len(d) / max(len(both), 1):.0%}): " + ", ".join(f"{k}: {v}" for k, v in
                                                            (d.verdict_v2 + " -> " + d.verdict_v3).value_counts().items()))
    s = d.sample(min(DIFF_MAX, len(d)), random_state=SEED).reset_index(drop=True)

    def show(rid: str) -> str:
        r = by.loc[rid]
        return (f"[{r.catalogue}] {_au(r) or '-'} | {(r.title_norm or r.title)[:140]} | transl.: "
                f"{r.translator_norm or '-'} | {r.get('place_resolved') or r.place or '-'}, "
                f"{r.get('publisher_resolved') or r.publisher or '-'} | ed. {r.edition or '-'} | vol. {r.volumes or '-'}")
    pd.DataFrame({"pair": range(1, len(s) + 1), "a": s.a, "b": s.b, "a_text": s.a.map(show), "b_text": s.b.map(show),
                  "david": "", "note": ""}).to_csv(CHECK3, index=False, lineterminator="\n")
    s.assign(pair=range(1, len(s) + 1), n_both=len(both), n_diff=len(d))[
        ["pair", "a", "b", "verdict_v2", "verdict_v3", "reason_v2", "reason_v3", "n_both", "n_diff"]].to_csv(
        CHECK3_KEY, index=False, lineterminator="\n")
    log(f"{len(s)} pairs -> {CHECK3.relative_to(ROOT)} (blind; key in {CHECK3_KEY.name})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--version", default="v1", choices=["v1", "v2", "v3"])
    ap.add_argument("--budget", type=float, default=0.5)
    ap.add_argument("--uncertain", action="store_true", help="all uncertain pairs of mk_dedupe_pairs_v1.csv")
    ap.add_argument("--sample", type=int, help="with --uncertain: N random pairs (a test)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--check-sheet", action="store_true", help="fresh blind 40-pair sheet from the uncertain run")
    ap.add_argument("--same-pairs-as", help="with --uncertain: only the pairs this earlier version judged (e.g. v2)")
    ap.add_argument("--diff-sheet", action="store_true", help="v3: blind sheet of pairs where v3 and v2 disagree")
    a = ap.parse_args()
    by = records()
    if a.check_sheet:
        return check_sheet(a, by)
    if a.diff_sheet:
        return diff_sheet(a, by)
    check_key()
    system, _ = load_prompt(PROMPT, a.version)
    if a.uncertain:
        uncertain_run(a, system, by)
    else:
        label_sheet_run(a, system, by)


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
