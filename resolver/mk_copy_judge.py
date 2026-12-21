"""Model check of copy candidates for Messkatalog-only titles (D51, 2026-12-07; David: a cheap model check, $5).

`resolver.mk_copy_routes --sheet <route> [--all]` lists every candidate a route found (judge hits and near misses
with a digitized copy) beside the MK announcement. This script asks a model, per candidate, whether it is the
announced book (`same_edition`), the same translation in another edition (`other_edition`), another translation or
the original (`other_translation`), another book (`other_work`) or `unsure` (prompt `prompts/mk_copy_judge_v1.md`).
Usable copies: same_edition and other_edition.

    uv run python -m resolver.mk_copy_judge --route mdz --model openai/gpt-5.6-luna            # the sample (calibration)
    uv run python -m resolver.mk_copy_judge --score --model openai/gpt-5.6-luna                # vs the hand check
    caffeinate -i uv run python -m resolver.mk_copy_judge --route mdz --all --model openai/gpt-5.6-luna --budget 3
    uv run python -m resolver.mk_copy_judge --accept --model openai/gpt-5.6-luna   # copies + the to-read sheet

Calibration (reports/mk_copy_judge_v1_gpt-5.6-luna.md): the model's `same_edition` is usable 40 of 41 times, its
`other_edition` 9 of 16; it missed none of the hand check's usable copies. So `same_edition` is accepted as it is,
`other_edition` and `unsure` go to a to-read sheet (≈ 10% of the candidates).

Output: data/interim/mk_copy_routes_<route>[_all]_judged_<model>.csv (the review sheet's rows + `model_verdict`,
`model_reason`, run id). Resumable: candidates already judged are skipped; calls are cached (pipeline.llm). Every run
is logged in runs/ and its cost appended to reports/costs.csv. Stops at --budget (default $1).
"""
from __future__ import annotations

import argparse
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from pipeline.llm import FatalAPIError, Run, call, check_key, load_prompt, log, sha256
from resolver.mk_copy_routes import HANDCHECK, ROUTES, YES, D

PROMPT = "mk_copy_judge"
PER_CALL = 10
VERDICTS = ["same_edition", "other_edition", "other_translation", "other_work", "unsure"]
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["items"],
    "properties": {"items": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["item", "verdict", "reason"],
        "properties": {"item": {"type": "integer"}, "verdict": {"type": "string", "enum": VERDICTS},
                       "reason": {"type": "string"}}}}}}
KEY = ["edition_cluster", "candidate", "url"]
_lock = threading.Lock()


def sheet_path(route: str, everything: bool) -> Path:
    return D / f"mk_copy_routes_{route}{'_all' if everything else ''}_review.csv"


def out_path(route: str, everything: bool, model: str, version: str) -> Path:
    return D / f"mk_copy_routes_{route}{'_all' if everything else ''}_judged_{version}_{model.split('/')[-1]}.csv"


def render(k: int, r) -> str:
    v = lambda x: x or "-"
    return (f"### item {k}\n"
            f"ANNOUNCED ({r.catalogue.replace('_', ' ')} fair catalogue): {r.entry_text}\n"
            f"   parsed: author {v(r.mk_author)} | translator {v(r.mk_translator)} | title {v(r.mk_title)} | "
            f"place {v(r.mk_place)} | publisher {v(r.mk_publisher)}\n"
            f"CANDIDATE ({r.provider}): title {v(r.cand_title)} | author {v(r.cand_author)} | year {v(r.cand_year)} "
            f"| place {v(r.cand_place)} | publisher {v(r.cand_publisher)}")


def judge(a) -> None:
    if getattr(a, "sheet", None):   # any review sheet in the same columns (e.g. resolver.mk_find's Google candidates)
        src = Path(a.sheet)
        sheet = pd.read_csv(src, dtype=str, keep_default_na=False)
        out = src.with_name(src.stem.removesuffix("_review") + f"_judged_{a.version}_{a.model.split('/')[-1]}.csv")
        a.route = a.route or src.stem
    else:
        sheet = pd.read_csv(sheet_path(a.route, a.all), dtype=str, keep_default_na=False)
        out = out_path(a.route, a.all, a.model, a.version)
    system, _meta = load_prompt(PROMPT, a.version)
    done: set[tuple] = set()
    if out.exists() and out.stat().st_size:
        d = pd.read_csv(out, dtype=str, keep_default_na=False)
        done = set(zip(*(d[c] for c in KEY)))
    todo = sheet[[t not in done for t in zip(*(sheet[c] for c in KEY))]].reset_index(drop=True)
    batches = [todo.iloc[k:k + PER_CALL] for k in range(0, len(todo), PER_CALL)]
    log(f"{len(sheet)} candidates, {len(done)} judged before, {len(todo)} to do in {len(batches)} calls; "
        f"{a.model}, prompt {PROMPT}_{a.version}, budget ${a.budget}")
    if not batches:
        return
    check_key()
    run = Run("mk_copy_judge", a.model, PROMPT, a.version,
              budget=getattr(a, "budget", None), planned=len(todo), input_checksum=sha256(todo.to_csv(index=False)),
              notes=f"{a.route}{' all' if a.all else ' sample'}: {len(todo)} of {len(sheet)} candidates")
    over, stop = threading.Event(), threading.Event()
    stats = {"n": 0, "failed": 0}
    t0 = time.time()

    def one(b: pd.DataFrame) -> None:
        if over.is_set():
            return
        blocks = [render(k + 1, r) for k, r in enumerate(b.itertuples())]
        try:
            res = call(a.model, system, "\n\n".join(blocks), SCHEMA)
        except FatalAPIError:
            over.set()
            raise
        except Exception as exc:  # noqa: BLE001 - left for the next run (cached calls are free)
            log(f"  call failed ({b.iloc[0].edition_cluster} …): {exc}")
            with _lock:
                stats["failed"] += 1
            return
        got = {int(q["item"]): q for q in res["content"]["items"]}
        rows = [r._asdict() | {"model_verdict": got[k + 1]["verdict"], "model_reason": got[k + 1]["reason"],
                               "model": a.model, "model_served": res.get("model_served", ""),
                               "prompt_version": a.version, "run_id": run.id}
                for k, r in enumerate(b.itertuples(index=False)) if k + 1 in got]
        run.record(res, rows)
        with _lock:
            pd.DataFrame(rows).to_csv(out, mode="a", header=not out.exists() or out.stat().st_size == 0,
                                      index=False, lineterminator="\n")
            stats["n"] += len(rows)
        if run.over(a.budget) and not over.is_set():
            over.set()

    def status(final: bool = False) -> None:
        n, el = stats["n"], time.time() - t0
        rate = n / max(el, 1) * 60
        log(f"{'DONE ' if final else ''}{n}/{len(todo)} ({n / len(todo):.0%}) | {rate:.0f}/min | ETA "
            f"{(len(todo) - n) / max(rate, 1e-9):.0f} min | ${run.meta['cost_usd']:.3f} | failed calls "
            f"{stats['failed']}")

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


def reference() -> pd.DataFrame:
    """Claude's hand check as the reference: a candidate not in it was read and found wrong (`other_work`)."""
    h = pd.read_csv(HANDCHECK, dtype=str, keep_default_na=False)
    return h[h.route.isin(ROUTES)][["edition_cluster", "route", "cand_title", "verdict"]]


def score(model: str, version: str) -> str:
    """Model vs the hand check on the sample, per route: usable (same/other edition) yes/no."""
    ref = reference()
    lines = [f"Model `{model}`, prompt `{PROMPT}_{version}`, on the sample's candidates; reference: Claude's hand "
             "check (unlisted candidates = other_work). Usable = same_edition or other_edition.", "",
             "| route | candidates | agree (5 verdicts) | usable: both | model only | hand only | model unsure |",
             "|---|---|---|---|---|---|---|"]
    allr = []
    for route in ROUTES:
        f = out_path(route, False, model, version)
        if not f.exists():
            continue
        j = pd.read_csv(f, dtype=str, keep_default_na=False)
        r = ref[ref.route == route].drop_duplicates(["edition_cluster", "cand_title"])
        j = j.merge(r[["edition_cluster", "cand_title", "verdict"]].rename(columns={"verdict": "hand"}),
                    on=["edition_cluster", "cand_title"], how="left")
        j["hand"] = j.hand.fillna("").replace("", "other_work")
        mu, hu = j.model_verdict.isin(YES), j.hand.isin(YES)
        lines.append(f"| {route} | {len(j)} | {(j.model_verdict == j.hand).sum()} | {(mu & hu).sum()} | "
                     f"{(mu & ~hu).sum()} | {(~mu & hu).sum()} | {(j.model_verdict == 'unsure').sum()} |")
        j["route"] = route
        allr.append(j)
    if allr:
        j = pd.concat(allr)
        mu, hu = j.model_verdict.isin(YES), j.hand.isin(YES)
        p = (mu & hu).sum() / max(mu.sum(), 1)
        rc = (mu & hu).sum() / max(hu.sum(), 1)
        ct = pd.crosstab(j.model_verdict, j.hand)
        lines += ["", f"All routes: precision {p:.0%} ({(mu & hu).sum()} of {mu.sum()}), recall {rc:.0%} "
                      f"({(mu & hu).sum()} of {hu.sum()}).", "", "Model (rows) by hand check (columns):", "",
                  "| model \\ hand | " + " | ".join(ct.columns) + " |", "|---" * (len(ct.columns) + 1) + "|"]
        lines += [f"| {i} | " + " | ".join(str(v) for v in row) + " |" for i, row in ct.iterrows()]
        for v in ("same_edition", "other_edition"):
            sub = j[j.model_verdict == v]
            lines.append(f"\nThe model's `{v}`: usable {sub.hand.isin(YES).sum()} of {len(sub)}.")
        lines += ["", "Rule (resolver.mk_copy_judge --accept): `same_edition` accepted as it is; `other_edition` and "
                  "`unsure` read by hand. The reference is Claude's hand check, revised in 7 places after this "
                  "check (column `revised`: 4 copies the hand check had missed, 3 `unsure` / `other_edition` "
                  "decided as other translations); the prompt's examples are made up, not taken from the sample.",
                  "", "Disagreements:", ""]
        for x in j[mu != hu].itertuples():
            lines.append(f"- {x.route} {x.edition_cluster}: hand `{x.hand}`, model `{x.model_verdict}` — "
                         f"MK: {x.entry_text[:110]} | candidate: {x.cand_title[:90]} ({x.cand_year}) — "
                         f"{x.model_reason[:160]}")
    return "\n".join(lines) + "\n"


AUTO = {"same_edition"}                  # accepted without reading (sample: 40 of 41 usable)
READ = {"other_edition", "unsure"}       # to read (sample: 9 of 16 other_edition usable)
COPIES = D / "mk_copy_routes_copies_v1.csv"
FIND_ROUTES = ("libs", "hathi")          # resolver.mk_find --sets missing (D54 addendum)


def provider_of(url: str, prov: str) -> str:
    """The provider name `survey_all` picks copies by (MDZ: every digitale-sammlungen.de copy)."""
    if "digitale-sammlungen.de" in url:
        return "BSB München (MDZ)"
    m = re.match(r"K10plus \((.+)\)$", prov)
    if m:
        return m.group(1)
    if prov.startswith("DDB ("):  # the library from the URN or link, as survey_all names it
        from resolver.k10plus import provider
        return provider(url) or prov
    if prov == "swisscovery":     # the copy's host, not the catalogue
        if "full:google" in url:
            return "UB Bern (Google)"
        if "10.3931/" in url:
            return "e-rara"
        if "books.google" in url:
            return "Google Books"
    return prov


def accept(model: str, version: str) -> None:
    """From the full runs' verdicts: copies to use (model `same_edition`, plus `other_edition` / `unsure` once read
    as usable in the to-read sheet) -> mk_copy_routes_copies_v1.csv, which `survey_all --source mk` reads; and
    the to-read sheet (`mk_copy_routes_toread.csv`, verdict / note to fill, never overwritten once filled)."""
    judged = [pd.read_csv(f, dtype=str, keep_default_na=False).assign(route=route)
              for route in ROUTES if (f := out_path(route, True, model, version)).exists()]
    # resolver.mk_find's full runs (set `missing`): ÖNB / swisscovery (route libs), HathiTrust (route hathi)
    for route in FIND_ROUTES:
        for f in sorted(D.glob(f"mk_find_{route}_all_*_judged_{version}_{model.split('/')[-1]}.csv")):
            judged.append(pd.read_csv(f, dtype=str, keep_default_na=False).assign(route=route))
    if not judged:
        raise SystemExit("no full-run verdicts yet (--route <route> --all)")
    j = pd.concat(judged)
    toread = D / "mk_copy_routes_toread.csv"
    read = pd.read_csv(toread, dtype=str, keep_default_na=False) if toread.exists() else pd.DataFrame(
        columns=KEY + ["verdict"])
    filled = read[read.verdict != ""]
    new = j[j.model_verdict.isin(READ)]
    new = new[~new.set_index(KEY).index.isin(read.set_index(KEY).index)]
    if len(new):
        cols = ["route", "edition_cluster", "candidate", "url", "provider", "catalogue", "entry_text", "cand_title",
                "cand_author", "cand_year", "cand_place", "cand_publisher", "model_verdict", "model_reason"]
        read = pd.concat([read, new[cols].assign(verdict="", note="")])
        read.to_csv(toread, index=False, lineterminator="\n")
    ok = pd.concat([j[j.model_verdict.isin(AUTO)].assign(basis="model"),
                    j.merge(filled[filled.verdict.isin(YES)][KEY], on=KEY).assign(basis="read")])
    out = pd.DataFrame({"record_id": "mk:" + ok.rid, "edition_cluster": ok.edition_cluster, "route": ok.route,
                        "url": ok.url, "provider": [provider_of(u, p) for u, p in zip(ok.url, ok.provider)],
                        "basis": ok.basis, "cand_title": ok.cand_title, "cand_year": ok.cand_year})
    out = out.drop_duplicates(["record_id", "url"])
    out.to_csv(COPIES, index=False, lineterminator="\n")
    log(f"{COPIES.name}: {len(out)} copies for {out.record_id.nunique()} editions "
        f"({(out.basis == 'model').sum()} by the model, {(out.basis == 'read').sum()} read); "
        f"{toread.name}: {(read.verdict == '').sum()} still to read")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--route", choices=ROUTES)
    ap.add_argument("--all", action="store_true", help="the full run's review sheet, not the sample's")
    ap.add_argument("--sheet", help="judge this review sheet (same columns as a route's) instead of a route's")
    ap.add_argument("--model", required=True)
    ap.add_argument("--version", default="v1")
    ap.add_argument("--budget", type=float, default=1.0, help="stop when this run has cost this much (USD)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--score", action="store_true", help="score the sample's verdicts against the hand check")
    ap.add_argument("--accept", action="store_true", help="copies from the full runs' verdicts + the to-read sheet")
    a = ap.parse_args()
    if a.route or a.sheet:
        judge(a)
    if a.accept:
        accept(a.model, a.version)
    if a.score:
        rep = ROOT_REPORTS / f"mk_copy_judge_{a.version}_{a.model.split('/')[-1]}.md"
        rep.write_text(f"# Copy candidates: model check vs hand check\n\n{score(a.model, a.version)}",
                       encoding="utf-8")
        log(f"written {rep}")


ROOT_REPORTS = D.parents[1] / "reports"

if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
