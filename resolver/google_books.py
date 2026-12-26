"""Fallback (D25): Google Books API — does a full-view scan of this edition exist, and where?
Finding copies only; pages are not fetched automatically (D10).

    uv run python -m resolver.google_books --record-ids FILE --out data/interim/tpdp_gbooks.csv [--country DE]
    uv run python -m resolver.google_books --tpdp-ids FILE --out data/interim/tpdp_gbooks_tp.csv --country DE

Key: GOOGLE_BOOKS_API_KEY from .env (laptop) or the environment (cloud); sent in the X-Goog-Api-Key header,
never in URLs or logs. Efficiency per Google's guidance: gzip responses and partial responses (`fields`).
Robust like the other long jobs (D26): network loss waited out, results cached, resumable. The free quota is
limited per day: --max-requests guards it, and a 429 "quota exceeded" stops the run cleanly (resume tomorrow).
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import time
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

from pipeline.ingest_vd import title_key
from pipeline.llm import log
from resolver.tpdp import tpdp_records

from pipeline.paths import CODE, DATA as ROOT  # the data folder (pipeline.paths)
CACHE = ROOT / "cache" / "gbooks"
API = "https://www.googleapis.com/books/v1/volumes"
UA = "transparatext/0.1 research client (gzip)"
FIELDS = ("totalItems,items(id,volumeInfo(title,subtitle,authors,publisher,publishedDate,language,"
          "canonicalVolumeLink),accessInfo(viewability,publicDomain,pdf/isAvailable,pdf/downloadLink))")
PAUSE = 1.0
STOP = {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "ein", "eine",
        "zu", "zur", "zum", "in", "im", "auf", "über", "für", "nach", "durch"}

load_dotenv(CODE / ".env")


class QuotaExceeded(RuntimeError):
    pass


COUNTRY = [os.environ.get("GOOGLE_BOOKS_COUNTRY", "")]


def search(q: str, full: bool = False, fields: str | None = None) -> dict:
    """One cached volumes.list call with a partial response. `country` (ISO code) is sent only when set:
    Google refuses requests whose location it cannot determine (cloud machines: 403 unknownLocation), and
    full-view availability depends on the country."""
    params = {"q": q, "maxResults": 10, "printType": "books", "fields": fields or FIELDS}
    if COUNTRY[0]:
        params["country"] = COUNTRY[0]
    if full:
        params["filter"] = "full"   # full-view volumes only
    key = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:24]
    path = CACHE / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    headers = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    if os.environ.get("GOOGLE_BOOKS_API_KEY"):
        headers["X-Goog-Api-Key"] = os.environ["GOOGLE_BOOKS_API_KEY"]
    offline = 0
    while True:
        time.sleep(PAUSE)
        try:
            r = requests.get(API, params=params, headers=headers, timeout=60)
        except (requests.ConnectionError, requests.Timeout) as exc:
            offline += 1
            wait = min(300, 5 * 2 ** min(offline, 6))
            log(f"network problem ({type(exc).__name__}); retry in {wait}s")
            time.sleep(wait)
            continue
        if r.status_code == 429 or (r.status_code == 403 and "quota" in r.text.lower()):
            raise QuotaExceeded(r.text[:200])
        if r.status_code in (400, 401, 403):
            raise SystemExit(f"Google Books API refused the request ({r.status_code}): {r.text[:300]}")
        if r.status_code >= 500:
            time.sleep(30)
            continue
        r.raise_for_status()
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(r.text, encoding="utf-8")
        tmp.replace(path)
        return r.json()


# Words that open VD18 titles but rarely occur in Google's short titles: honorifics, offices, first names.
NOISE = {"herrn", "herr", "frau", "sir", "esq", "abts", "abt", "doktors", "doctors", "professors",
         "professor", "mitglied", "mitgliedes", "mitglieds", "königl", "königlichen", "kaiserl", "hofrath",
         "hofraths", "weiland", "berühmten", "ehemaligen", "baronets", "johann", "jacob", "joseph", "heinrich",
         "friedrich", "christian", "georg", "wilhelm", "karl", "carl", "eduard", "william", "james", "jean",
         "leonhard", "maria", "beyden", "akademien", "akademie", "academie", "gesellschaft", "wissenschaften",
         "übersetzt", "uebersetzt", "aus", "dem", "französischen", "englischen", "lateinischen", "teil", "theil",
         "erster", "band", "vom", "zur", "bey", "bei", "seiner", "ihren", "ihre", "einer", "eines", "nebst"}


def surname(author: str) -> str:
    a = author.split(";")[0].split("|")[0].split(",")[0].strip()
    return a.split()[-1] if a else ""


def queries_for(title: str, author: str) -> list[str]:
    """Tiered queries, most specific first. VD18 records carry no author field, so a possessive name in the
    title ("Cicero's Paradoxa", "Eduard Gibbon's, Esq. Geschichte") stands in for it. Title words come from
    the main title (first ~10 content words), longest first."""
    sn = surname(author)
    poss = re.findall(r"([A-ZÄÖÜ][a-zäöüß]{2,})['’]s\b", title)
    if not sn and poss:
        sn = poss[0]
    clean = re.sub(r"['’]s\b", "", title)
    words = [w for w in re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", clean)
             if w.lower() not in STOP and w.lower() not in NOISE and w.lower() != sn.lower()]
    top = sorted(dict.fromkeys(words[:10]), key=len, reverse=True)[:3]
    if not top:
        return []
    qs = []
    if sn:
        qs.append(f"inauthor:{sn} " + " ".join(f"intitle:{w}" for w in top[:2]))
    qs.append(" ".join(f"intitle:{w}" for w in top))
    plain = " ".join(([sn] if sn else []) + top)
    qs.append(plain)                       # plain keywords: tolerant of Google's OCR'd titles
    if "ß" in plain:
        qs.append(plain.replace("ß", "ss"))
    return list(dict.fromkeys(qs))


def _words_found(short: str, long: str) -> float:
    """Share of the Google title's words (>= 4 letters) that occur, fuzzily, in the VD title."""
    sw = [w for w in re.findall(r"\w{4,}", short.lower()) if w not in STOP]
    lw = re.findall(r"\w{4,}", long.lower())
    if len(sw) < 2:
        return 0.0
    hit = sum(any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.8 for x in lw) for w in sw)
    return hit / len(sw)


def best_match(title: str, year: int | None, items: list[dict]) -> tuple[float, dict]:
    best, best_rank = (0.0, {}), 0.0
    for it in items:
        vi = it.get("volumeInfo", {})
        t = " ".join(x for x in (vi.get("title"), vi.get("subtitle")) if x)
        s = difflib.SequenceMatcher(None, title_key(title)[:80], title_key(t)[:80]).ratio()
        if title_key(t)[:25] and title_key(t)[:25] in title_key(title):
            s = max(s, 0.9)
        if _words_found(t, title) >= 0.8:   # short Google title, long VD title, OCR typos ("Paradora")
            s = max(s, 0.88)
        y = re.match(r"\d{4}", vi.get("publishedDate", "") or "")
        if year and y and abs(int(y.group()) - year) > 1:
            s -= 0.3  # different edition / reprint
        # Google often has a metadata-only record (NO_PAGES) and a scanned one for the same edition:
        # among near-equal title matches prefer the full view.
        rank = s + (0.05 if it.get("accessInfo", {}).get("viewability") == "ALL_PAGES" else 0)
        if rank > best_rank:
            best, best_rank = (s, it), rank
    return best


def main() -> None:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--record-ids", help="file of records_vd record_ids")
    src.add_argument("--tpdp-ids", help="file of TPDP ids (TP ID (new)): title, author, year from TPDP.xlsx")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-requests", type=int, default=800, help="guard for the daily free quota")
    ap.add_argument("--country", help="ISO country code sent to the API (needed from cloud machines, e.g. DE)")
    a = ap.parse_args()
    if a.country:
        COUNTRY[0] = a.country.upper()
    if a.record_ids:
        ids = set(Path(a.record_ids).read_text(encoding="utf-8").split())
        recs = pd.read_csv(ROOT / "data/interim/records_vd.csv", dtype=str, low_memory=False).fillna("")
        recs = recs[recs.record_id.isin(ids)]
    else:
        recs = tpdp_records(set(Path(a.tpdp_ids).read_text(encoding="utf-8").split()))
    rows, n = [], 0
    try:
        for r in recs.itertuples():
            y = int(r.year) if r.year.isdigit() else None
            qs = queries_for(r.title, r.authors)
            if not qs:
                continue
            best, used, hits = (0.0, {}), "", 0
            # pass 1: plain queries; pass 2 (only if no probable full view yet): the same, full view only —
            # Google often lists a metadata-only record first and the scan of the same edition far down.
            done = False
            for full in (False, True):
                for q in qs:
                    n += 1
                    if n > a.max_requests:
                        raise QuotaExceeded(f"--max-requests {a.max_requests} reached; re-run tomorrow (cached)")
                    res = search(q, full=full)
                    cand = best_match(r.title, y, res.get("items", []))
                    c_full = cand[1].get("accessInfo", {}).get("viewability") == "ALL_PAGES"
                    b_full = best[1].get("accessInfo", {}).get("viewability") == "ALL_PAGES"
                    if (not used or cand[0] > best[0] + 0.05
                            or (c_full and not b_full and cand[0] >= 0.85)):
                        best, used, hits = cand, q + (" [full]" if full else ""), res.get("totalItems", 0)
                    if best[0] >= 0.85 and best[1].get("accessInfo", {}).get("viewability") == "ALL_PAGES":
                        done = True
                        break
                if done:
                    break
            s, it = best
            vi, ai = it.get("volumeInfo", {}), it.get("accessInfo", {})
            rows.append({"record_id": r.record_id, "title": r.title[:120], "year": y, "query": used,
                         "n_hits": hits, "score": round(s, 2),
                         "gb_id": it.get("id", ""), "gb_title": (vi.get("title") or "")[:120],
                         "gb_date": vi.get("publishedDate", ""), "viewability": ai.get("viewability", ""),
                         "public_domain": ai.get("publicDomain", ""), "link": vi.get("canonicalVolumeLink", ""),
                         "status": "probable" if s >= 0.85 else "possible" if s >= 0.7 else "none"})
    except QuotaExceeded as exc:
        log(f"daily quota exceeded — stopping; re-run tomorrow (finished lookups are cached): {exc}")
    out = pd.DataFrame(rows)
    out.to_csv(a.out, index=False, lineterminator="\n")
    if len(out):
        log(f"{out.status.value_counts().to_dict()}; full view among probable: "
            f"{((out.status == 'probable') & (out.viewability == 'ALL_PAGES')).sum()}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
