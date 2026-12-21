"""Stage 2 for the Messkataloge (D42, D45): MK edition without a VD link -> K10plus record -> digitized copies.

    uv run python -m resolver.mk_k10_search --pilot 50            # random sample of pass 1, outputs *_pilot.csv
    caffeinate -i uv run python -m resolver.mk_k10_search          # pass 1, 1750-1830 (David's laptop, D13; ~1 day)
    caffeinate -i uv run python -m resolver.mk_k10_search --pass 2 # pass 2: the other editions
    uv run python -m resolver.mk_k10_search --from 1700 --to 1749  # another period

Unit (D45: count translations, search every edition): an **edition cluster** of `pipeline.mk_dedupe`. Records are
searched by catalogue year 1750-1830 first (`--from/--to`); clusters with a record already linked to VD17/VD18
(`pipeline.mk_link_vd`) are skipped: their copies come by the VD route.
- **pass 1**: the earliest edition of each translation that has no VD link at all, entries mentioning a preface
  ("mit einer Vorrede", pass B's `preface_mentioned`) first, then by year;
- **pass 2**: the other editions not linked to VD (later editions may carry new prefaces: D21 / D45).

Per edition, up to two of its records (the fullest title first; a second only when the first finds nothing) are
searched in K10plus over SRU with the original author's surname, the translator's surname and title words, year
from three before to one after the catalogue (books dated forward, announced late). Candidates are scored as
`pipeline.mk_link_vd` scores MK records against VD (catalogues shorten titles: the share of the MK title's word stems
counts as well as the string), checked on author, translator, place and year:
- **probable**: title >= 0.85 and no conflicting author or translator, year in the window; or title >= 0.70 with the
  author or translator confirmed; a short title (< 3 word stems) whose translator the record does not confirm is
  at most possible (Voss's "Tragoedien" vs a Greek Aeschylus);
- **possible**: title >= 0.70 without a confirmed name, or a year just outside the window;
- **none**: no candidate.
Copies come from the best record, equally good records of the same edition, every record sharing their VD18 number
(`k10plus.resolve`) and, for a multi-part parent, its first volume (`k10plus_search.copies_for`, D21).

Resumable and robust to re-clustering: rows are appended per edition and keyed by the records searched; an edition
holding a record searched before is skipped (re-run after a new dedupe: only new clusters are searched, and SRU
answers are cached in cache/k10plus/, so repeated queries cost nothing). Polite: 1 request/s (resolver.net, D26).

Outputs (data/interim/): mk_k10_search_v1.csv (one row per edition searched), mk_k10_copies_v1.csv (one row per copy);
runs/<ts>_mk_k10_search/meta.json. Known gap: BSB copies (MDZ) are in B3Kat, not K10plus, except where a VD18 record
carries them: after 1800 an MDZ fallback is still to do.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import title_key
from pipeline.llm import log
from pipeline.mk_dedupe import name_key, names_compatible, stems, title_sim
from pipeline.mk_link_vd import place_key, places_conflict
from resolver.k10plus import parse, sru
from resolver.k10plus_search import NOISE, STOP, author_match, copies_for, surname

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
DEDUPE = ROOT / "data/interim/mk_dedupe_v1.csv"
LINKS = ROOT / "data/interim/mk_vd_links_v1.csv"
OUT = ROOT / "data/interim/mk_k10_search_v1.csv"
OUT_COPIES = ROOT / "data/interim/mk_k10_copies_v1.csv"
BEFORE, AFTER = 3, 1           # K10plus year in [catalogue year - 3, catalogue year + 1]
SEED = 1750
# genre words that catalogue and library title often word differently ("Ein Lustspiel" / "Eine Comödie")
GENRE = frozenset({"lustsp", "trauer", "schaus", "comodi", "komodi", "comedi", "tragod", "tragoe", "drama", "roman",
                   "gedich", "erzahl", "novell", "singsp", "opera", "operet", "posse", "nachsp", "vorspi", "ballet"})
TRANSL = re.compile(r"[üu]e?bers|verdeutsch|deutsch\s+(?:von|durch|mit)|aus\s+dem\s+\w+\s+(?:von|durch)", re.IGNORECASE)


def year_of(rec: dict) -> int | None:
    y = rec.get("orig_year") or ""
    m = re.search(r"1[4-9]\d\d", y or rec.get("year", ""))
    return int(m.group(0)) if m else None


def query_words(title: str, skip: str = "", n: int = 3) -> list[str]:
    """The n longest content words among the first 10 of the MK title (as k10plus_search.title_words)."""
    t = re.sub(r"['’]s\b", "", str(title or ""))
    words = [w for w in re.findall(r"[^\W\d_]{4,}", t) if w.lower() not in STOP and w.lower() not in NOISE
             and w.lower() != skip.lower() and not re.fullmatch(r"[IVXLC]+", w)]
    return sorted(dict.fromkeys(words[:10]), key=len, reverse=True)[:n]


def trunc(w: str) -> str:
    """Right truncation for inflected and abbreviated words ('Paradiese' -> 'Paradie*', 'vollständ' -> 'vollstä*'; K10plus: '?' masks one letter)."""
    return w[:-2] + "*" if len(w) >= 7 else w


def queries(m: dict) -> list[str]:
    y = m["year"]
    yq = " and (" + " or ".join(f"pica.jah={k}" for k in range(y - BEFORE, y + AFTER + 1)) + ")"
    asn, tsn = surname(m["author"]), surname(m["translator"])
    tw = query_words(m["title"], asn)
    if not tw:
        return []
    qs = []
    if asn:
        qs.append(f'pica.per="{asn}"' + "".join(f' and pica.tit="{trunc(w)}"' for w in tw[:2]) + yq)
    if tsn and tsn != asn:
        qs.append(f'pica.per="{tsn}"' + "".join(f' and pica.tit="{trunc(w)}"' for w in tw[:2]) + yq)
    if len(tw) >= 2 or not (asn or tsn):
        qs.append(" and ".join(f'pica.tit="{trunc(w)}"' for w in tw) + yq)
    if asn:
        qs.append(f'pica.per="{asn}" and pica.tit="{trunc(tw[0])}"' + yq)       # short or variant titles
    return list(dict.fromkeys(qs))


def judge(m: dict, rec: dict) -> dict | None:
    """Score a K10plus record against an MK record (rules of pipeline.mk_link_vd); None when it cannot be the book."""
    rt = rec["title"]
    rs = stems(rt)
    ts = title_sim(m["title"], rt, m["stems"], rs)
    mkey = title_key(m["title"])
    if len(mkey) >= 15 and mkey[:20] in title_key(rt + " " + rec["vol_n"]):
        ts = max(ts, 0.92)
    core = m["stems"] - GENRE or m["stems"]
    if len(m["stems"]) >= 3:
        t = max(ts, len(m["stems"] & rs) / len(m["stems"]))
    elif core and core <= rs:
        t = ts
    else:
        t = 0.0
    asn, tsn = surname(m["author"]), surname(m["translator"])
    a_ok = None
    if asn:
        if author_match(asn, rec):
            a_ok = True
        elif rec["author"]:
            a_ok = names_compatible(name_key(m["author"]), name_key(rec["author"]))
    tr_ok = bool(tsn) and author_match(tsn, {"author": "", "resp": rec["resp"], "title": rt})
    # a translator named in the record and not ours: another translation of the same work
    tr_conflict = bool(tsn) and not tr_ok and bool(TRANSL.search(rec["resp"] + " " + rt))
    if a_ok is True and len(m["stems"]) < 3 and core and core <= rs:
        t = max(t, 0.85)
    if t < 0.7 or (a_ok is False and not tr_ok):
        return None
    name_ok = a_ok is True or tr_ok
    p_conf = places_conflict(place_key(m["place"]), place_key(rec["place"]))
    ry = year_of(rec)
    dy = None if ry is None else ry - m["year"]
    in_window = dy is None or -BEFORE <= dy <= AFTER
    s = round(t + 0.1 * (a_ok is True) + 0.1 * tr_ok - 0.1 * tr_conflict - 0.05 * p_conf
              - 0.02 * min(abs(dy or 0), 5) - 0.2 * (not in_window), 3)
    # a short title ("Tragoedien") with our translator unconfirmed may be the original or another version
    short_unconfirmed = bool(tsn) and not tr_ok and len(m["stems"]) < 3
    probable = (in_window and not tr_conflict and not short_unconfirmed and not (p_conf and not name_ok)
                and ((t >= 0.85 and a_ok is not False) or name_ok))
    return {"score": s, "status": "probable" if probable else "possible", "title_sim": round(t, 3),
            "author_ok": a_ok, "translator_ok": tr_ok, "translator_conflict": tr_conflict, "place_conflict": p_conf,
            "year_diff": dy}


def rank(j: dict) -> tuple:
    return (j["status"] != "probable", -j["score"])


def search(m: dict) -> tuple[list[tuple[dict, dict]], str, int]:
    """Judged candidates (best first), the query of the best, and the number of queries sent."""
    seen, cands, n = set(), [], 0
    best_q = ""
    for q in queries(m):
        n += 1
        for r in parse(sru(q, max_records=50)):
            if r["ppn"] in seen or r["level"] in ("AR", "AS") or r["title"].startswith("[Rezension"):
                continue
            seen.add(r["ppn"])
            j = judge(m, r)
            if j:
                cands.append((j, r, q))
        cands.sort(key=lambda c: (*rank(c[0]), c[1]["ppn"]))
        if cands and cands[0][0]["status"] == "probable" and cands[0][0]["score"] >= 0.95:
            break
    if cands:
        best_q = cands[0][2]
    return [(j, r) for j, r, _ in cands], best_q, n


# ------------------------------------------------------------------ units

def mk_records() -> pd.DataFrame:
    """MK records with the fields the search needs: clusters (mk_dedupe) + names, title, place (pass B)."""
    from pipeline.mk_dedupe import author_best, load
    d = load()
    c = pd.read_csv(DEDUPE, dtype=str, keep_default_na=False)
    d = d.merge(c[["rec_id", "edition_cluster", "translation_cluster", "work_cluster"]], on="rec_id")
    d["author_full"] = [author_best(a, b, x) for a, b, x in zip(d.author_norm, d.author_inferred, d.author)]
    d["translator_full"] = [a or b for a, b in zip(d.translator_norm, d.translator)]
    d["preface"] = d.preface_mentioned.astype(str).str.lower().isin(["true", "yes", "1"]) | \
        d.preface_by.astype(str).str.strip().ne("")
    return d


def units(d: pd.DataFrame, lo: int, hi: int, pass_no: int) -> pd.DataFrame:
    """One row per edition cluster to search: its records (fullest title first), year, translation, preface flag."""
    linked = set(pd.read_csv(LINKS, dtype=str).rec_id)
    d = d.assign(linked=d.rec_id.isin(linked), n_stems=d.stems.map(len), has_author=d.akey != "")
    ed = d.groupby("edition_cluster").agg(year=("cat_year", "min"), translation=("translation_cluster", "first"),
                                          linked=("linked", "any"), preface=("preface", "any")).reset_index()
    tr_linked = set(d[d.linked].translation_cluster)
    first = ed.sort_values(["year", "edition_cluster"]).drop_duplicates("translation").edition_cluster
    ed["first_edition"] = ed.edition_cluster.isin(set(first))
    ed = ed[(ed.year >= lo) & (ed.year <= hi) & ~ed.linked]
    if pass_no == 1:
        ed = ed[ed.first_edition & ~ed.translation.isin(tr_linked)]
    else:
        ed = ed[~(ed.first_edition & ~ed.translation.isin(tr_linked))]
    recs = (d.sort_values(["has_author", "n_stems", "cat_order", "rec_id"], ascending=[False, False, True, True])
            .groupby("edition_cluster").rec_id.agg(list))
    ed["records"] = ed.edition_cluster.map(recs)
    return ed.sort_values(["preface", "year", "edition_cluster"], ascending=[False, True, True]).reset_index(drop=True)


def as_query(r, rid: str) -> dict:
    m = re.search(r"1[4-9]\d\d", str(r.year))
    y = int(m.group(0)) if m and abs(int(m.group(0)) - int(r.cat_year)) <= 2 else int(r.cat_year)   # imprint year if plausible
    t = r.t or r.title or r.original_title
    return {"rec_id": rid, "author": r.author_full, "translator": r.translator_full, "title": t,
            "stems": stems(t), "place": r.place_norm or r.place, "year": y}


def search_unit(u, by: pd.DataFrame) -> tuple[dict, list[dict], int]:
    row = {"edition_cluster": u.edition_cluster, "translation_cluster": u.translation, "cat_year": u.year,
           "preface_mentioned": u.preface, "first_edition": u.first_edition, "status": "none", "n_queries": 0}
    tried, distinct = [], set()
    best = None
    for rid in u.records:
        r = by.loc[rid]
        key = title_key(r.t or r.title or r.original_title)[:40]
        if key in distinct or not key:
            continue
        distinct.add(key)
        m = as_query(r, rid)
        cands, q, n = search(m)
        tried.append(rid)
        row["n_queries"] += n
        if cands and (best is None or rank(cands[0][0]) < rank(best[0][0][0])):
            best = (cands, q, m)
        if (best and best[0][0][0]["status"] == "probable") or len(tried) >= 2:
            break
    row["records_searched"] = " ".join(tried)
    row["records"] = " ".join(u.records)
    if not best:
        return row, [], row["n_queries"]
    cands, q, m = best
    j, rec = cands[0]
    row.update({"rec_id": m["rec_id"], "mk_author": m["author"][:60], "mk_translator": m["translator"][:60],
                "mk_title": m["title"][:120], "mk_place": m["place"], "query": q, "n_candidates": len(cands),
                **j, "k10plus_ppn": rec["ppn"], "k10plus_title": rec["title"][:150], "k10plus_resp": rec["resp"][:100],
                "k10plus_year": rec["orig_year"] or rec["year"], "k10plus_place": rec["place"][:40],
                "k10plus_level": rec["level"]})
    same = [r for jj, r in cands[1:] if jj["status"] == j["status"] and jj["score"] >= j["score"] - 0.05
            and year_of(r) == year_of(rec)]
    copies, info = copies_for(rec, same)
    row.update({"vd18": info["vd18"], "first_volume_ppn": info["first_volume_ppn"], "n_copies": len(copies),
                "n_free_copies": sum(c["free"] for c in copies),
                "free_providers": " | ".join(sorted({c["provider"] for c in copies if c["free"]}))})
    return row, [{"edition_cluster": u.edition_cluster, "rec_id": m["rec_id"], "match_status": j["status"], **c}
                 for c in copies], row["n_queries"]


def append(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    new = not path.exists() or path.stat().st_size == 0
    df = pd.DataFrame(rows)
    if not new:                                     # keep the file's columns in the file's order
        df = df.reindex(columns=pd.read_csv(path, nrows=0).columns.tolist())
    df.to_csv(path, mode="a", header=new, index=False, lineterminator="\n")


COLS = ["edition_cluster", "translation_cluster", "cat_year", "preface_mentioned", "first_edition", "status",
        "n_queries", "records_searched", "records", "rec_id", "mk_author", "mk_translator", "mk_title", "mk_place",
        "query", "n_candidates", "score", "title_sim", "author_ok", "translator_ok", "translator_conflict",
        "place_conflict", "year_diff", "k10plus_ppn", "k10plus_title", "k10plus_resp", "k10plus_year",
        "k10plus_place", "k10plus_level", "vd18", "first_volume_ppn", "n_copies", "n_free_copies", "free_providers"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pass", dest="pass_no", type=int, default=1, choices=(1, 2))
    ap.add_argument("--from", dest="lo", type=int, default=1750)
    ap.add_argument("--to", dest="hi", type=int, default=1830)
    ap.add_argument("--pilot", type=int, help="random sample of N editions; outputs *_pilot.csv")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    out, out_c = OUT, OUT_COPIES
    if a.pilot:
        out, out_c = (p.with_name(p.stem + "_pilot.csv") for p in (OUT, OUT_COPIES))
    d = mk_records()
    by = d.set_index("rec_id")
    u = units(d, a.lo, a.hi, a.pass_no)
    if a.pilot:
        u = u.sample(min(a.pilot, len(u)), random_state=SEED).reset_index(drop=True)
    done: set[str] = set()
    if out.exists() and out.stat().st_size:
        done = set(" ".join(pd.read_csv(out, dtype=str, keep_default_na=False).records_searched).split())
    todo = u[[not (set(r) & done) for r in u.records]]
    if a.limit:
        todo = todo.head(a.limit)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = ROOT / "runs" / f"{ts}_mk_k10_search{'_pilot' if a.pilot else ''}"
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {"stage": "2 resolve (MK -> K10plus)", "pass": a.pass_no, "years": [a.lo, a.hi], "pilot": a.pilot,
            "editions": len(u), "done_before": len(u) - len(todo), "todo": len(todo), "dedupe": DEDUPE.name,
            "started": ts, "requests": 0, "status": {}}
    log(f"pass {a.pass_no}, {a.lo}-{a.hi}: {len(u)} editions, {len(u) - len(todo)} searched before, {len(todo)} to do "
        f"(≈ {len(todo) * 4.5 / 3600:.1f} h at 1 request/s)")
    rows, copies, t0, nreq = [], [], time.time(), 0
    for i, x in enumerate(todo.itertuples(), 1):
        try:
            row, c, n = search_unit(x, by)
        except Exception as exc:  # noqa: BLE001 - a network failure leaves the edition for the next run
            log(f"  {x.edition_cluster}: {exc}")
            continue
        nreq += n
        rows.append({k: row.get(k, "") for k in COLS})
        copies += c
        meta["status"][row["status"]] = meta["status"].get(row["status"], 0) + 1
        if i % 20 == 0 or i == len(todo):
            append(out, rows)
            append(out_c, copies)
            rows, copies = [], []
            el = time.time() - t0
            meta.update(requests=nreq, elapsed_s=round(el))
            (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
            log(f"{i}/{len(todo)} ({i / max(el, 1) * 3600:.0f}/h, ETA {(len(todo) - i) / max(i / max(el, 1), 1e-9) / 3600:.1f} h) "
                f"{meta['status']}")
    append(out, rows)
    append(out_c, copies)
    meta["finished"] = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    log(f"done: {meta['status']}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
