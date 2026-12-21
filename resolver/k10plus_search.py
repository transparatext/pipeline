"""Stage 2 (resolve) by title: catalogue entry without a VD number -> K10plus records -> digitized copies.

For the TPDP items that matched no record of the VD18 *translations* export (pre-1800: other VD18 records;
post-1800: no VD at all), and later for Messkatalog entries. K10plus is searched over SRU with author surname,
title words and year (+-1); candidates are scored on title similarity, author and year; for the best match,
copies come from the record's own links, from every K10plus record carrying the same VD18 number (online
reproductions, other holdings: `k10plus.resolve`), and for a multi-part parent from its first volume (D21).

    uv run python -m resolver.k10plus_search --tpdp                 # TPDP items without a VD18 match
    uv run python -m resolver.k10plus_search --tpdp --all-tpdp      # all 473 (cross-check of the VD18 route)

Outputs (data/interim/): tpdp_k10_search.csv (one row per item), tpdp_k10_copies.csv (one row per copy).
Polite and cached like `k10plus` (1 request/s, cache/k10plus/); a re-run costs nothing.
"""
from __future__ import annotations

import argparse
import difflib
import re
import time
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import title_key
from pipeline.llm import log, progress
from resolver.k10plus import copy_key, first_volume, is_free, parse, provider, resolve, sru, vd18_base

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
OUT_ITEMS = ROOT / "data" / "interim" / "tpdp_k10_search.csv"
OUT_COPIES = ROOT / "data" / "interim" / "tpdp_k10_copies.csv"

STOP = {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "ein", "eine",
        "einer", "eines", "zu", "zur", "zum", "in", "im", "auf", "über", "ueber", "für", "fuer", "nach", "durch",
        "vom", "bey", "bei", "sich", "welche", "welcher", "seine", "seiner", "ihre", "ihren", "nebst", "sammt"}
# Words that open 18th-c. titles but say little about the work (honorifics, offices, translation formulas).
NOISE = {"herrn", "herr", "frau", "sir", "esq", "abts", "abt", "doktors", "doctors", "professors", "professor",
         "mitglied", "mitgliedes", "mitglieds", "königl", "königlichen", "kaiserl", "hofrath", "hofraths",
         "weiland", "berühmten", "ehemaligen", "baronets", "übersetzt", "uebersetzt", "übersezt", "übersetzung",
         "uebersetzung", "französischen", "franzoesischen", "englischen", "lateinischen", "italiänischen",
         "italienischen", "griechischen", "theil", "teil", "theile", "band", "bände", "erster", "zweyter",
         "auflage", "ausgabe", "neue", "neuen", "aufs", "anmerkungen", "herausgegeben", "deutsch", "deutschen"}


def surname(author: str) -> str:
    """'Consett, Matthew' -> 'Consett'; 'von Tréogate, Joseph' -> 'Tréogate'; 'Anonymous' -> ''."""
    a = str(author or "").split(";")[0].split("/")[0].split(",")[0].strip()
    a = re.sub(r"\s*\(.*?\)\s*", " ", a).strip()          # "Anonymous (Paulet, J. J.)" -> "Anonymous"
    a = re.split(r"\s+(?:of|von|aus|de)\s+(?=[A-ZÄÖÜ])", a)[0] if " " in a and "," not in str(author) else a
    if not a or a.lower() in ("anonymous", "anonym", "?", "nan", "various", "unknown"):
        return ""
    w = re.findall(r"[^\W\d_]{3,}", a)
    return w[-1] if w else ""


def title_words(title: str, sn: str = "", n: int = 3) -> list[str]:
    """The n longest content words among the first 10 of the title (main title first)."""
    t = re.sub(r"['’]s\b", "", str(title or ""))
    words = [w for w in re.findall(r"[^\W\d_]{4,}", t)
             if w.lower() not in STOP and w.lower() not in NOISE and w.lower() != sn.lower()]
    return sorted(dict.fromkeys(words[:10]), key=len, reverse=True)[:n]


def year_range(s: str) -> tuple[int, int] | None:
    """'1788' -> (1788, 1788); '1786-1788' -> (1786, 1788); '[1790]' -> (1790, 1790); '17XX-' -> None."""
    ys = [int(y) for y in re.findall(r"(?<!\d)(1[4-9]\d\d|20\d\d)(?!\d)", str(s or ""))]
    return (min(ys), max(ys)) if ys else None


def year_ok(rec_year: str, y: int | None, tol: int = 1) -> bool:
    r = year_range(rec_year)
    return y is None or r is None or (r[0] - tol <= y <= r[1] + tol)


def title_sim(a: str, b: str) -> float:
    """Like scripts/match_tpdp_vd18.sim: difflib ratio on the first 80 key letters, or 0.95 when the shorter
    title (>= 15 key letters) opens or occurs in the longer one (catalogue titles often lead with the author)."""
    ka, kb = title_key(a), title_key(b)
    if not ka or not kb:
        return 0.0
    s, l = sorted((ka, kb), key=len)
    if len(s) >= 15 and s[:25] in l:
        return 0.95
    return difflib.SequenceMatcher(None, ka[:80], kb[:80]).ratio()


def author_match(sn: str, rec: dict) -> bool:
    """Surname found, fuzzily (Gibbson/Gibson, Malcom/Malcolm, Ephraim/Ephräm), in author, statement of
    responsibility or title of the record."""
    k = title_key(sn)
    words = {title_key(w) for w in re.findall(r"[^\W\d_]{3,}", " ".join((rec["author"], rec["resp"], rec["title"])))}
    return any(k == w or (len(k) >= 4 and (w.startswith(k[:5]) or difflib.SequenceMatcher(None, k, w).ratio() >= 0.8))
               for w in words)


def score(rec: dict, title: str, sn: str, y: int | None) -> float:
    s = title_sim(title, rec["title"])
    if sn:
        if author_match(sn, rec):
            s += 0.03
        elif rec["author"]:
            s -= 0.15          # the record names another author: a title-only hit is at most "possible"
        else:
            s -= 0.03          # no author in the record (anonymous, classical texts): weak evidence either way
    if not year_ok(rec["year"], y):
        s -= 0.3
    return round(min(s, 1.0), 3)


def cql_queries(title: str, author: str, y: int | None) -> list[str]:
    sn = surname(author)
    tw = title_words(title, sn)
    if not tw:
        return []
    yq = f" and (pica.jah={y - 1} or pica.jah={y} or pica.jah={y + 1})" if y else ""
    per = f'pica.per="{sn}"' if sn else ""
    qs = []
    if per:
        qs.append(per + "".join(f' and pica.tit="{w}"' for w in tw[:2]) + yq)
    qs.append(" and ".join(f'pica.tit="{w}"' for w in tw) + yq)
    if per:
        qs.append(per + f' and pica.tit="{tw[0]}"' + yq)       # short or variant titles
    return list(dict.fromkeys(qs))


def search(title: str, author: str, y: int | None) -> tuple[list[tuple[float, dict]], str]:
    """Scored candidates (best first) and the query that produced the best one. Stops at a probable match."""
    sn = surname(author)
    best_q, seen, cands = "", set(), []
    for q in cql_queries(title, author, y):
        for r in parse(sru(q, max_records=50)):
            if r["ppn"] in seen or r["level"] in ("AR", "AS") or r["title"].startswith("[Rezension"):
                continue   # articles and reviews of the book are not the book
            seen.add(r["ppn"])
            cands.append((score(r, title, sn, y), r, q))
        cands.sort(key=lambda c: -c[0])
        if cands and cands[0][0] >= 0.85:
            break
    best_q = cands[0][2] if cands else ""
    return [(s, r) for s, r, _ in cands], best_q


def copies_for(best: dict, others: list[dict]) -> tuple[list[dict], dict]:
    """Copies for the matched edition: links on the best record and on equally good records of the same edition
    (online reproductions, other library records), plus everything sharing their VD18 numbers; for a multi-part
    parent, its first volume. Returns (copies, info)."""
    recs = [best] + others
    info = {"vd18": " ".join(sorted({vd18_base(v) for r in recs for v in r["vd18"] if vd18_base(v)})),
            "level": best["level"], "first_volume_ppn": "", "first_volume": ""}
    if best["level"] == "MC" or any(r["level"] == "MC" for r in recs):
        parent = best if best["level"] == "MC" else next(r for r in recs if r["level"] == "MC")
        vol = first_volume(parent)
        if vol:
            recs.append(vol)
            info["first_volume_ppn"], info["first_volume"] = vol["ppn"], vol["vol_label"] or vol["vol_sort"]
            info["vd18"] = " ".join(sorted(set(info["vd18"].split()) |
                                           {vd18_base(v) for v in vol["vd18"] if vd18_base(v)}))
    out, seen = [], set()

    def add(r: dict, via_vd18: str = ""):
        for l in r["links"]:
            url = l["url"].replace("http://", "https://")
            if copy_key(url) in seen:
                continue
            seen.add(copy_key(url))
            out.append({"k10plus_ppn": r["ppn"], "record_online": r["online"], "level": r["level"],
                        "volume": r["vol_label"] or r["vol_sort"] or r["vol_n"], "url": url, "via": l["via"],
                        "via_vd18": via_vd18, "note": l["note"],
                        "free": is_free(url, l["note"], l["via"]), "provider": provider(url)})

    for r in recs:
        add(r)
    for nr in info["vd18"].split():
        k, _ = resolve(nr)
        for r in k:
            # a multi-part parent sharing the number: its links are for the whole work, keep them;
            # volumes other than the first are skipped (D21: first volume)
            if r["level"] == "MV" and info["first_volume_ppn"] and r["parent_ppn"] and r["ppn"] != info["first_volume_ppn"]:
                continue
            add(r, via_vd18=nr)
    return out, info


def tpdp_items(all_items: bool) -> pd.DataFrame:
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db[db["TP ID (new)"].notna()].copy()
    m = pd.read_csv(ROOT / "data/interim/tpdp_vd18_match.csv", dtype=str)
    db = db.merge(m[["tp_id", "match"]], left_on="TP ID (new)", right_on="tp_id", how="left")
    if not all_items:
        db = db[db.match.isin(["none", "possible", "after_vd18"])]
    return db


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tpdp", action="store_true", required=True)
    ap.add_argument("--all-tpdp", action="store_true", help="also the items already matched to VD18")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    items = tpdp_items(a.all_tpdp)
    if a.limit:
        items = items.head(a.limit)
    rows, copies = [], []
    t0 = time.time()
    for i, t in enumerate(items.itertuples(), 1):
        y = pd.to_numeric(getattr(t, "_4"), errors="coerce")   # "Year (of translation)"
        y = None if pd.isna(y) else int(y)
        title, author = str(t.Title), str(t.Author)
        cands, q = search(title, author, y)
        row = {"tp_id": t.tp_id, "vd18_match": t.match, "year": y, "author": author, "title": title[:120],
               "query": q, "n_candidates": len(cands)}
        if cands:
            s, best = cands[0]
            same = [r for sc, r in cands[1:] if sc >= max(0.85, s - 0.05)]
            st = "probable" if s >= 0.85 else "possible" if s >= 0.7 else "none"
            row.update({"score": s, "status": st, "k10plus_ppn": best["ppn"], "k10plus_title": best["title"][:150],
                        "k10plus_year": best["year"], "k10plus_resp": best["resp"][:100],
                        "n_same_edition": len(same)})
            if st != "none":
                c, info = copies_for(best, same)
                row.update(info)
                row["n_copies"] = len(c)
                row["n_free_copies"] = sum(x["free"] for x in c)
                copies += [{"tp_id": t.tp_id, "match_status": st, **x} for x in c]
        else:
            row["status"] = "none"
        rows.append(row)
        if i % 20 == 0:
            done = pd.DataFrame(rows)
            log(f"{progress(i, len(items), t0)} items; {done.status.value_counts().to_dict()}")
    out = pd.DataFrame(rows)
    out.to_csv(OUT_ITEMS, index=False, lineterminator="\n")
    pd.DataFrame(copies).to_csv(OUT_COPIES, index=False, lineterminator="\n")
    log(f"done: {out.status.value_counts().to_dict()}; items with a free copy: "
        f"{(out.get('n_free_copies', pd.Series(dtype=float)).fillna(0) > 0).sum()}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
