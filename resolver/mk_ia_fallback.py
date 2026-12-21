"""Stage 2 fallback for the Messkataloge (D25): editions without a free copy -> Internet Archive -> MDZ / IA copy.

    uv run python -m resolver.mk_ia_fallback --pilot 60       # pilot: the K10plus pilot's editions, *_pilot.csv
    caffeinate -i uv run python -m resolver.mk_ia_fallback     # every edition mk_k10_search has finished so far
    caffeinate -i uv run python -m resolver.mk_ia_fallback --follow   # alongside mk_k10_search: keeps picking up
                                                                      # new editions until that run has finished

Input: data/interim/mk_k10_search_v1.csv (resolver.mk_k10_search). Editions searched here: matched in K10plus
(probable / possible) without a free copy, and not found in K10plus at all (`none`): BSB holdings are in B3Kat, not
K10plus, and the Internet Archive mirrors many BSB scans as `<8-digit BSB number>bsb` (with whole-book OCR), which is
MDZ's `bsb<number>` (resolver.ia_text). Runs alongside mk_k10_search (other host) and can be re-run as that grows:
editions done here are skipped. With `--follow` it does that itself: after each batch it waits (`--every`, default
5 min), re-reads mk_k10_search's output and searches what is new; it stops once the newest mk_k10_search run has
`finished` in its meta.json and nothing is left, or after `--idle-hours` (default 2) with nothing new (that run
crashed or was stopped). Ctrl-C is safe at any point: rows are flushed every 20 editions and on exit.

Query: title words (the K10plus title where the match is probable, it is cleaner; else the MK title) + year from three before to
one after the catalogue (+ the author's surname as `creator` in a second query); `mediatype:texts`. Hits are judged
with `mk_k10_search.judge` (same rules: stem share, author, translator, year window), IA creator as author.
Polite: 1 request/s, cached in cache/ia/ (a re-run costs nothing).

Outputs (data/interim/): mk_ia_search_v1.csv (one row per edition), mk_ia_copies_v1.csv (one row per copy: MDZ URL
for BSB mirror items, else the IA item).
"""
from __future__ import annotations

import argparse
import functools
import io
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from pipeline.llm import log, progress
from pipeline.mk_dedupe import stems
from resolver.fallback_ia import search as ia_search
from resolver.k10plus_search import surname
from resolver.mk_k10_search import AFTER, BEFORE, judge, query_words, rank
from resolver.mk_k10_search import OUT as K10

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
OUT = ROOT / "data/interim/mk_ia_search_v1.csv"
OUT_COPIES = ROOT / "data/interim/mk_ia_copies_v1.csv"
COLS = ["edition_cluster", "translation_cluster", "cat_year", "k10_status", "title_used", "query", "n_hits", "status",
        "score", "title_sim", "author_ok", "translator_ok", "year_diff", "ia_identifier", "ia_title", "ia_year",
        "ia_creator", "bsb", "copy_url", "provider"]


def ia_lucene(words: list[str]) -> str:
    return " AND ".join(f'title:({w})' for w in words)


def as_rec(doc: dict) -> dict:
    def first(v):
        return (v[0] if isinstance(v, list) and v else v) or ""
    y = str(first(doc.get("year")) or first(doc.get("date")))[:4]
    return {"ppn": doc.get("identifier", ""), "title": str(first(doc.get("title"))), "author": str(first(doc.get("creator"))),
            "resp": "", "year": y, "orig_year": y if re.fullmatch(r"1[4-9]\d\d", y) else "", "place": "",
            "vol_n": "", "level": ""}


def bsb_of(identifier: str) -> str:
    m = re.fullmatch(r"(\d{8})bsb", identifier)
    return "bsb" + m.group(1) if m else ""


def search_edition(e) -> dict:
    # the K10plus title only where the match is probable (a 'possible' one may be another book: Porson's Aeschylus)
    title = e.k10plus_title if e.k10_status == "probable" and e.k10plus_title else e.mk_title
    y = int(e.cat_year)
    m = {"rec_id": e.rec_id, "author": e.mk_author, "translator": e.mk_translator, "title": title,
         "stems": stems(title), "place": e.mk_place, "year": y}
    row = {"edition_cluster": e.edition_cluster, "translation_cluster": e.translation_cluster, "cat_year": y,
           "k10_status": e.k10_status, "title_used": title[:120], "status": "none", "n_hits": 0}
    tw = query_words(title, surname(e.mk_author), n=4)
    if not tw:
        row["status"] = "no_query"
        return row
    yq = f" AND year:[{y - BEFORE} TO {y + AFTER}] AND mediatype:texts"
    asn = surname(e.mk_author)
    qs = [ia_lucene(tw[:3]) + yq]
    if asn:
        qs.append(f"creator:({asn}) AND " + ia_lucene(tw[:2]) + yq)
    best, seen = None, set()
    for q in qs:
        docs = ia_search(q)
        row["n_hits"] += len(docs)
        for d in docs:
            if d.get("identifier") in seen:
                continue
            seen.add(d.get("identifier"))
            r = as_rec(d)
            j = judge(m, r)
            if j and (best is None or rank(j) < rank(best[0])):
                best = (j, r, q)
        if best and best[0]["status"] == "probable":
            break
    if not best:
        row["query"] = qs[0]
        return row
    j, r, q = best
    bsb = bsb_of(r["ppn"])
    row.update({"query": q, "status": j["status"], "score": j["score"], "title_sim": j["title_sim"],
                "author_ok": j["author_ok"], "translator_ok": j["translator_ok"], "year_diff": j["year_diff"],
                "ia_identifier": r["ppn"], "ia_title": r["title"][:150], "ia_year": r["year"], "ia_creator": r["author"][:60],
                "bsb": bsb,
                "copy_url": f"https://www.digitale-sammlungen.de/view/{bsb}" if bsb else f"https://archive.org/details/{r['ppn']}",
                "provider": "BSB München (MDZ)" if bsb else "Internet Archive"})
    return row


def read_complete(path: Path) -> pd.DataFrame:
    """The CSV up to its last complete line: mk_k10_search may be appending to it while we read."""
    text = path.read_text(encoding="utf-8")
    return pd.read_csv(io.StringIO(text[: text.rfind("\n") + 1]), dtype=str, keep_default_na=False)


@functools.cache
def _mk_records() -> pd.DataFrame:
    from resolver.mk_k10_search import mk_records
    return mk_records().set_index("rec_id")


def k10_finished(runs: Path | None = None) -> bool:
    """Has the newest (non-pilot) mk_k10_search run finished? No run at all counts as finished."""
    dirs = sorted((runs or ROOT / "runs").glob("*_mk_k10_search"))
    if not dirs:
        return True
    try:  # no meta.json yet: just started
        return "finished" in json.loads((dirs[-1] / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing, or being rewritten right now
        return False


def todo(pilot: bool) -> pd.DataFrame:
    src = K10.with_name(K10.stem + "_pilot.csv") if pilot else K10
    if not src.exists() or src.stat().st_size == 0:
        return pd.DataFrame(columns=["edition_cluster"])
    k = read_complete(src)
    k["n_free_copies"] = pd.to_numeric(k.n_free_copies, errors="coerce").fillna(0)
    k = k[(k.status == "none") | (k.n_free_copies == 0)].rename(columns={"status": "k10_status"})
    if k.empty:
        return k
    # 'none' rows carry no MK fields in mk_k10_search's output: take them from the MK records
    need = k.mk_title.eq("")
    if need.any():
        from resolver.mk_k10_search import as_query
        d = _mk_records()
        for i in k.index[need]:
            rid = (k.at[i, "records_searched"] or k.at[i, "records"]).split()[0]
            q = as_query(d.loc[rid], rid)
            k.loc[i, ["rec_id", "mk_author", "mk_translator", "mk_title", "mk_place"]] = [
                rid, q["author"][:60], q["translator"][:60], q["title"][:120], q["place"]]
    return k


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", type=int, help="the K10plus pilot's editions (first N); outputs *_pilot.csv")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--follow", action="store_true",
                    help="keep running alongside mk_k10_search, picking up new editions as they arrive")
    ap.add_argument("--every", type=float, default=300, help="--follow: seconds between looks for new editions")
    ap.add_argument("--idle-hours", type=float, default=2.0,
                    help="--follow: stop after this long with nothing new, even if mk_k10_search has not finished")
    a = ap.parse_args()
    out, out_c = OUT, OUT_COPIES
    if a.pilot:
        out, out_c = (p.with_name(p.stem + "_pilot.csv") for p in (OUT, OUT_COPIES))
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = ROOT / "runs" / f"{ts}_mk_ia_fallback{'_pilot' if a.pilot else ''}"
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {"stage": "2 resolve fallback (MK -> Internet Archive / MDZ)", "input": K10.name, "follow": a.follow,
            "started": ts, "todo": 0, "done": 0, "status": {}}
    rows, t0, n_done = [], time.time(), 0

    def write_meta() -> None:
        (run_dir / "meta.json").write_text(json.dumps({**meta, "done": n_done, "elapsed_s": round(time.time() - t0)},
                                                      indent=1), encoding="utf-8")

    def flush() -> None:
        if rows:
            new = not out.exists() or out.stat().st_size == 0
            df = pd.DataFrame(rows, columns=COLS)
            df.to_csv(out, mode="a", header=new, index=False, lineterminator="\n")
            c = df[df.status.isin(["probable", "possible"])][["edition_cluster", "status", "copy_url", "provider",
                                                             "ia_identifier", "bsb"]]
            if len(c):
                c.to_csv(out_c, mode="a", header=not out_c.exists(), index=False, lineterminator="\n")
            rows.clear()
        write_meta()

    def batch() -> tuple[pd.DataFrame, int]:
        k = todo(bool(a.pilot))
        if a.pilot:
            k = k.head(a.pilot)
        done = set()
        if out.exists() and out.stat().st_size:
            done = set(read_complete(out).edition_cluster)
        return k[~k.edition_cluster.isin(done)], len(done)

    k, n_before = batch()
    meta["done_before"] = n_before
    log(f"{len(k)} editions without a free copy to search on archive.org ({n_before} done before)"
        + (f"; following mk_k10_search (every {a.every:.0f} s)" if a.follow else ""))
    last_new = time.time()
    try:
        while True:
            if a.limit:
                k = k.head(max(a.limit - n_done, 0))
            meta["todo"] += len(k)
            failed = 0
            for e in k.itertuples():
                try:
                    row = search_edition(e)
                except Exception as exc:  # noqa: BLE001 - archive.org failing (5xx): left for the next look
                    log(f"  {e.edition_cluster}: {exc}")
                    failed += 1
                    continue
                rows.append({c: row.get(c, "") for c in COLS})
                meta["status"][row["status"]] = meta["status"].get(row["status"], 0) + 1
                n_done += 1
                if n_done % 20 == 0:
                    flush()
                    log(f"{progress(n_done, meta['todo'], t0)} {meta['status']}"
                        + (" (the total grows while following mk_k10_search)" if a.follow else ""))
            flush()
            if len(k):
                last_new = time.time()
            if not a.follow or (a.limit and n_done >= a.limit):
                break
            finished = k10_finished()  # read before the batch, so editions written just before 'finished' are seen
            if failed:  # don't retry failures at once (they would come back as "new"): wait a round first
                log(f"{failed} editions failed; next look in {a.every:.0f} s")
                time.sleep(a.every)
            k, _ = batch()
            if len(k):
                log(f"{len(k)} new editions from mk_k10_search")
                continue
            if finished:
                log("mk_k10_search has finished and every edition is searched")
                break
            idle = (time.time() - last_new) / 3600
            if idle >= a.idle_hours:
                log(f"nothing new for {idle:.1f} h and mk_k10_search has not finished (crashed or stopped?): stopping;"
                    " start again with --follow once it runs")
                break
            time.sleep(a.every)
            k, _ = batch()
    except KeyboardInterrupt:
        log("interrupted")
    finally:
        flush()
    meta["finished"] = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    write_meta()
    log(f"done: {n_done} searched, {meta['status']}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
