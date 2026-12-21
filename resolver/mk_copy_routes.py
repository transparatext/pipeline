"""Where else are copies of Messkatalog-only titles? Each route measured on one random sample (2026-12-07).

The K10plus search (`resolver.mk_k10_search`) and its IA/MDZ fallback find a free digitized copy for ≈ 31% of the
earliest editions of MK translations without a VD link. This script tries further routes on one fixed random sample
of the editions still without a copy, scored by the same rules (`mk_k10_search.judge`: title stems, author,
translator, place, year window −3/+1), so the gains are comparable and their overlap visible.

    uv run python -m resolver.mk_copy_routes --sample 200            # draw the sample (never redrawn once written)
    uv run python -m resolver.mk_copy_routes --route gbooks           # Google Books, full view only
    uv run python -m resolver.mk_copy_routes --route k10loose         # K10plus again, looser queries (no year, fewer words)
    uv run python -m resolver.mk_copy_routes --route mdz              # MDZ / BSB München (digitale-sammlungen.de API)
    uv run python -m resolver.mk_copy_routes --route ddb              # Deutsche Digitale Bibliothek (public index, no key)
    uv run python -m resolver.mk_copy_routes --report                 # reports/mk_copy_routes.md

Routes write data/interim/mk_copy_routes_<route>.csv (one row per sample edition: status probable / possible / none,
the best hit and its URL). Resumable: editions already in the file are skipped. Requests go through resolver.net
(1 per second per host, network loss waited out) except Google Books (resolver.google_books: cache, quota guard).
Tried and left out (2026-12-07, from the cloud session): HathiTrust's catalogue (403 to scripts), e-rara's and the
DDB website's search (bot-check pages: D40), Europeana, ÖNB, swisscovery and DNB SRU (blocked by the cloud proxy;
untested from the laptop). The DDB's public search index answers without a key (route `ddb`, added the same day). See reports/mk_copy_routes.md.
`--all` runs a route on every edition without a copy instead of the sample (for the laptop; output
`mk_copy_routes_<route>_all.csv`).
"""
from __future__ import annotations

import argparse
import html
import re
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode

import pandas as pd

from pipeline.llm import log, progress
from pipeline.mk_dedupe import stems
from resolver import net
from resolver.k10plus import parse, sru
from resolver.k10plus_search import surname
from resolver.mk_k10_search import BEFORE, AFTER, judge, query_words, rank, trunc

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
D = ROOT / "data" / "interim"
SAMPLE = D / "mk_copy_routes_sample.csv"
REPORT = ROOT / "reports" / "mk_copy_routes.md"
SEED = 1207
ROUTES = ("gbooks", "k10loose", "mdz", "ddb")


# ---------------------------------------------------------------------------------------------------- the population
def editions_with_copy() -> tuple[pd.DataFrame, set[str]]:
    """The K10plus search rows and the set of edition clusters with a free copy (K10plus or the IA/MDZ fallback)."""
    from resolver.k10plus import is_free
    s = pd.read_csv(D / "mk_k10_search_v1.csv", dtype=str, keep_default_na=False)
    c = pd.read_csv(D / "mk_k10_copies_v1.csv", dtype=str, keep_default_na=False)
    ia = pd.read_csv(D / "mk_ia_copies_v1.csv", dtype=str, keep_default_na=False)
    ok = pd.Series([is_free(u, n, v) for u, n, v in zip(c.url, c.note, c.via)], index=c.index)
    free = c[ok & (c.url != "")]
    cop = set(free.edition_cluster) | set(ia[ia.status.isin(["probable", "possible"])].edition_cluster)
    return s, cop


def population() -> pd.DataFrame:
    """Searched editions without a copy whose translation (final dedupe) has no copy either."""
    s, cop = editions_with_copy()
    d = pd.read_csv(D / "mk_dedupe_v1.csv", dtype=str, keep_default_na=False, low_memory=False)
    tr = d.set_index("rec_id").translation_cluster
    s["rid"] = s.records_searched.where(s.records_searched != "", s.records).str.split().str[0]
    s["tcl"] = s.rid.map(tr)
    has = s.edition_cluster.isin(cop)
    return s[~has & ~s.tcl.isin(set(s[has].tcl))].reset_index(drop=True)


def draw(n: int) -> None:
    if SAMPLE.exists():
        log(f"{SAMPLE.name} exists: not redrawn")
        return
    p = population().sample(n, random_state=SEED).reset_index(drop=True)
    cols = ["edition_cluster", "tcl", "rid", "cat_year", "status", "mk_author", "mk_translator", "mk_title", "mk_place",
            "k10plus_title", "k10plus_ppn"]
    p = p[cols].rename(columns={"status": "k10_status"})
    fill_mk(p).to_csv(SAMPLE, index=False, lineterminator="\n")
    log(f"{SAMPLE.name}: {n} of {len(population())} editions without a copy")


def fill_mk(p: pd.DataFrame) -> pd.DataFrame:
    """The search output leaves the MK fields empty where K10plus found nothing: take them from the MK record."""
    from resolver.mk_k10_search import as_query, mk_records
    d = mk_records().set_index("rec_id")
    for i, rid in p.rid.items():
        q = as_query(d.loc[rid], rid)
        for col, key in (("mk_author", "author"), ("mk_translator", "translator"), ("mk_title", "title"),
                         ("mk_place", "place")):
            if not p.at[i, col]:
                p.at[i, col] = q[key]
    return p


_MK: list[pd.DataFrame] = []


def as_m(e) -> dict:
    """The query record: from the MK record itself (as mk_k10_search.as_query; 'none' rows of the search output carry
    no MK fields), with the K10plus title where the match was probable (as mk_ia_fallback)."""
    from resolver.mk_k10_search import as_query, mk_records
    if not _MK:
        _MK.append(mk_records().set_index("rec_id"))
    m = as_query(_MK[0].loc[e.rid], e.rid)
    if e.k10_status == "probable" and e.k10plus_title:
        m["title"], m["stems"] = e.k10plus_title, stems(e.k10plus_title)
    return m


def rec(title: str, author: str = "", year: str = "", place: str = "", resp: str = "", publisher: str = "") -> dict:
    y = (re.search(r"1[5-9]\d\d", year or "") or [""])[0]
    return {"ppn": "", "title": title, "author": author, "resp": resp, "year": y, "orig_year": y, "place": place,
            "publisher": publisher, "vol_n": "", "level": ""}


# ------------------------------------------------------------------------------------------------------------ routes
def r_gbooks(m: dict) -> list[tuple[dict, str, str]]:
    """Google Books, full-view volumes only (filter=full), country DE (as the laptop runs)."""
    from resolver import google_books as gb
    if not gb.COUNTRY[0]:
        gb.COUNTRY[0] = "DE"
    out = []
    for q in gb.queries_for(m["title"], m["author"])[:3]:
        for it in gb.search(q, full=True).get("items", []) or []:
            vi = it.get("volumeInfo", {})
            t = " ".join(x for x in (vi.get("title"), vi.get("subtitle")) if x)
            r = rec(t, ", ".join(vi.get("authors") or []), vi.get("publishedDate", ""), "", "",
                    vi.get("publisher", ""))
            out.append((r, vi.get("canonicalVolumeLink") or f"https://books.google.com/books?id={it.get('id')}",
                        "Google Books"))
    return out


def r_k10loose(m: dict) -> list[tuple[dict, str, str]]:
    """K10plus again with looser queries: no year limit (the judge still checks the year), the author with one
    title word, two title words alone. Only records with a free copy count (copies_for)."""
    from resolver.k10plus_search import copies_for
    asn = surname(m["author"])
    tw = query_words(m["title"], asn, n=3)
    if not tw:
        return []
    qs = []
    if asn:
        qs.append(f'pica.per="{asn}" and pica.tit="{trunc(tw[0])}"')
    qs.append(" and ".join(f'pica.tit="{trunc(w)}"' for w in tw[:2]))
    out = []
    for q in qs:
        for r in parse(sru(q, max_records=50)):
            cs = [c for c in copies_for(r, [])[0] if c["free"]]
            # records without a free copy are kept for the hand check (is the edition in K10plus at all?), marked
            # by an empty URL; run_route counts only hits with a URL as copies
            out.append((r, cs[0]["url"] if cs else "", f"K10plus ({cs[0].get('provider', '')})" if cs else
                        f"K10plus PPN {r['ppn']} (no free copy)"))
    return out


def r_mdz(m: dict) -> list[tuple[dict, str, str]]:
    """MDZ (Bayerische Staatsbibliothek and partners) metadata search, the JSON API behind digitale-sammlungen.de
    (robots.txt allows all). BSB holdings are in B3Kat, not K10plus, and the Internet Archive mirrors only part of
    them, so the IA fallback misses many. Years −5/+3 around the catalogue year (the judge narrows to −3/+1)."""
    asn = surname(m["author"])
    tw = query_words(m["title"], asn, n=3)
    if not tw:
        return []
    qs = ([" ".join([asn] + tw[:2])] if asn else []) + [" ".join(tw)]
    out, seen = [], set()
    for q in qs:
        url = ("https://www.digitale-sammlungen.de/api/search?" + urlencode(
            {"query": q, "handler": "simple-metadata", "ocrContext": "0", "pageSize": "50",
             "filter": f"date_facet:[{m['year'] - 5} TO {m['year'] + 3}]"}))
        r = net.fetch(url)
        if r is None:
            continue
        for d in r.json().get("docs", []):
            if d["id"] in seen:
                continue
            seen.add(d["id"])
            clean = lambda x: html.unescape(re.sub(r"</?em>", "", x or ""))
            au = "; ".join(clean(a) for a in d.get("authors") or [])
            r_ = rec(clean(d.get("title")), au, d.get("publicationDate", ""), "; ".join(d.get("publicationPlaces") or []),
                     au, "; ".join(d.get("publishers") or []))
            out.append((r_, f"https://www.digitale-sammlungen.de/view/{d['id']}",
                         "MDZ (" + (d.get("provenance") or "").split(",")[-1].strip() + ")"))
    return out


DDB_API = "https://api.deutsche-digitale-bibliothek.de/2/search/index/search/select"
# Text records (`type` mediatype_003), less articles (mostly reviews in the Allgemeine Literatur-Zeitung, catalogued
# as "Soave, F.: Moralische Novellen ... Leipzig: Schneider"), newspapers, archival material, maps, music and
# playbills. `objecttype` is no book/non-book flag: BSB fills it with genres ("Kommentar", "Zeitschrift" for the
# St. Petersburg Abhandlungen), so it can only exclude. Tübingen, SLUB and SBB also catalogue a book's sections
# ("Kapitel": "Briefe des Seneka an den Lucil.", the text of Palthen's Seneca 1765): such a record is kept as its
# book (title from `preview`, link from the book's URN in `provider_item_id`).
DDB_NOT_BOOKS = ("Aufsatz", "Artikel (Publikation)", "Zeitungsausgabe", "Zeitung", "Sachakte", "Archivale", "Akte",
                 "Akten", "Verzeichnung", "Urkunde", "Brief", "Handschrift", "Nachlass", "Kirchenbuch", "Dokument",
                 "Karte / Plan", "Noten (Musik)", "Theaterzettel", "Einblattdruck", "Verordnung")
DDB_PART_TYPES = ("Kapitel", "Abschnitt (Publikation)", "Abschnitt", "Vorwort", "Index", "Inhaltsverzeichnis",
                  "Beigefügtes oder enthaltenes Werk", "Beilage")
DDB_TYPES_FQ = "type_fct:mediatype_003 -objecttype_fct:(" + " OR ".join(f'"{t}"' for t in DDB_NOT_BOOKS) + ")"


def ddb_library_link(item_id: str) -> str:
    """The library's own link from DDB's `provider_item_id` (a zvdd object id; for a section, its book):
    DE-7 Göttingen and DE-1 SBB by PPN, DE-14 SLUB by its id. '' for other libraries."""
    if m := re.search(r"/DE-7/(PPN[\dX]+)", item_id):
        return f"https://resolver.sub.uni-goettingen.de/purl?{m.group(1)}"
    if m := re.search(r"/DE-1/(PPN[\dX]+)", item_id):
        return f"https://digital.staatsbibliothek-berlin.de/werkansicht?PPN={m.group(1)}"
    if m := re.search(r"/DE-14/.*slub-dresden:db:id-(\d+X?)", item_id):
        return f"http://digital.slub-dresden.de/id{m.group(1)}"
    return ""


def r_ddb(m: dict) -> list[tuple[dict, str, str]]:
    """Deutsche Digitale Bibliothek, the public search index (no key; the website is behind Anubis, D40): digitized
    books only (`digitalisat:true`, DDB_TYPES_FQ), years −5/+3 around the catalogue year. `begin_time` counts days
    so that year Y starts near (Y − 1) × 365.2425 (Leland 1755: 640637; Sonnerat 1783: 650864). The copy URL: BSB
    records as MDZ links (as the mdz route gives them), else the library's own link (from `view` or
    `provider_item_id`), else the URN via nbn-resolving, else the DDB item page (Anubis: not for the survey)."""
    asn = surname(m["author"])
    tw = query_words(m["title"], asn, n=3)
    if not tw:
        return []
    qs = ([" ".join([asn] + tw[:2])] if asn else []) + [" ".join(tw)]
    days = f"begin_time:[{int((m['year'] - 6) * 365.2425)} TO {int((m['year'] + 3) * 365.2425)}]"
    fq = ["digitalisat:true", DDB_TYPES_FQ, days]
    out, seen = [], set()
    for q in qs:
        fl = "id,label,view,provider,begin_time,objecttype,preview,provider_item_id"
        r = net.fetch(DDB_API + "?" + urlencode({"q": q, "rows": "50", "fl": fl}) + "".join("&fq=" + quote(f) for f in fq))
        if r is None:
            continue
        for d in r.json().get("response", {}).get("docs", []):
            if d["id"] in seen:
                continue
            seen.add(d["id"])
            view = d.get("view") or []
            roles = [(v.rsplit(" (", 1)[0], v.rsplit(" (", 1)[1].lower()) for v in view
                     if re.search(r" \((Verfasser|Autor|Übersetzer|Hrsg|Herausgeber|Bearb)", v)]
            au = "; ".join(n for n, role in roles if role.startswith(("verfasser", "autor")))
            resp = "; ".join(n for n, _ in roles)
            imp = next((v for v in view if re.search(r" : .*\b1[5-8]\d\d\]?\.?\s*$", v)), "")
            yr = re.search(r"\b(1[5-8]\d\d)\]?\.?\s*$", imp)
            yr = yr.group(1) if yr else (str(int(d["begin_time"][0] / 365.2425) + 1) if d.get("begin_time") else "")
            place, _, pub = imp.partition(" : ")
            pub = re.sub(r"\s*,?\s*\[?1[5-8]\d\d\]?\.?\s*$", "", pub)
            link = next((v for v in view if v.startswith("http")), "")
            urn = next((v for v in view if v.startswith("urn:nbn:")), "")
            title = (d.get("label") or [""])[0]
            if set(d.get("objecttype") or []) & set(DDB_PART_TYPES):
                book = (d.get("preview") or [""])[0]
                title = f"{book.split(' - ', 1)[-1]} [section: {title}]" if book else title
                if book and not au:
                    au = book.split(" - ", 1)[0] if " - " in book else ""
                u = re.search(r"urn:nbn:[^/\s]+", d.get("provider_item_id") or "")
                urn, link = (u.group(0), "") if u else (urn, "")
            link = link or ddb_library_link(d.get("provider_item_id") or "")
            bsb = re.search(r"bvb:12-(bsb\d{8})", urn)
            url = ((f"https://www.digitale-sammlungen.de/view/{bsb.group(1)}" if bsb else link)
                   or (f"https://nbn-resolving.org/{urn}" if urn else
                       f"https://www.deutsche-digitale-bibliothek.de/item/{d['id']}"))
            if url in seen:  # several sections of one book
                continue
            seen.add(url)
            out.append((rec(title, au, yr, place, resp, pub), url,
                        "DDB (" + (d.get("provider") or [""])[0] + ")"))
    return out


def near(m: dict, hits: list) -> dict | None:
    """The closest hit the judge may have refused, for the hand check: share of the MK title's stems in the hit
    (the MK title is often a paraphrase of the title page), the author's surname anywhere in the hit, year
    within −5/+3. Shown only when ≥ 40% of the stems are there."""
    from resolver.mk_k10_search import year_of
    asn = (surname(m["author"]) or "").lower()
    best = None
    for r, url, prov in hits:
        ms = m["stems"] - {"uebersetzt", "übersetzt"}
        sh = len(ms & stems(r["title"])) / len(ms) if ms else 0
        ry = year_of(r)
        if ry is not None and not -5 <= ry - m["year"] <= 3:
            continue
        a = bool(asn) and len(asn) > 2 and asn in (r["author"] + " " + r["resp"] + " " + r["title"]).lower()
        sc = sh + 0.3 * a
        if sh >= 0.4 and (best is None or sc > best[0]):
            best = (sc, {"near_share": round(sh, 2), "near_author": a, "near_title": r["title"][:150],
                         "near_author_field": r["author"][:60], "near_year": r["year"], "near_url": url,
                         "near_provider": prov, "near_place": r.get("place", "")[:60],
                         "near_publisher": r.get("publisher", "")[:60]})
    return best[1] if best else None


FUNCS = {"gbooks": r_gbooks, "k10loose": r_k10loose, "mdz": r_mdz, "ddb": r_ddb}


COLS = ["edition_cluster", "cat_year", "status", "n_hits", "score", "title_sim", "author_ok", "year_diff", "hit_title",
        "hit_author", "hit_year", "url", "provider", "near_share", "near_author", "near_title", "near_author_field",
        "near_year", "near_url", "near_provider", "nocopy_status", "nocopy_title", "nocopy_ppn", "nocopy_year",
        "hit_place", "hit_publisher", "near_place", "near_publisher"]


def run_route(route: str, everything: bool) -> None:
    src = population() if everything else pd.read_csv(SAMPLE, dtype=str, keep_default_na=False)
    if everything:
        src = src.rename(columns={"status": "k10_status"})
    out = D / f"mk_copy_routes_{route}{'_all' if everything else ''}.csv"
    done = set(pd.read_csv(out, dtype=str).edition_cluster) if out.exists() and out.stat().st_size else set()
    todo = src[~src.edition_cluster.isin(done)]
    log(f"{route}: {len(src)} editions, {len(done)} done, {len(todo)} to do -> {out.name}")
    t0, found = time.time(), {"probable": 0, "possible": 0, "near": 0}
    for i, e in enumerate(todo.itertuples(), 1):
        m = as_m(e)
        row = {"edition_cluster": e.edition_cluster, "cat_year": e.cat_year, "status": "none", "n_hits": 0}
        try:
            hits = FUNCS[route](m)
        except net.Busy as exc:
            log(f"  {e.edition_cluster}: {exc}")
            continue
        except SystemExit as exc:                       # Google Books refused (location): stop cleanly
            log(f"stopped: {exc}")
            break
        except RuntimeError as exc:                     # google_books.QuotaExceeded: resume tomorrow
            log(f"stopped ({type(exc).__name__}): {exc}")
            break
        row["n_hits"] = len(hits)
        nr = near(m, hits)
        if nr:
            row.update(nr)
        best = None
        for r, url, prov in hits:
            if not url:
                continue
            j = judge(m, r)
            if j and (best is None or rank(j) < rank(best[0])):
                best = (j, r, url, prov)
        judged = [(j, r) for j, r in ((judge(m, r), r) for r, url, _ in hits if not url) if j]
        rec_any = min(judged, key=lambda x: rank(x[0])) if judged else (None, None)
        if rec_any[0]:
            row.update({"nocopy_status": rec_any[0]["status"], "nocopy_title": rec_any[1]["title"][:150],
                        "nocopy_ppn": rec_any[1]["ppn"], "nocopy_year": rec_any[1]["year"]})
        if best:
            j, r, url, prov = best
            row.update({"status": j["status"], "score": j["score"], "title_sim": j["title_sim"],
                        "author_ok": j["author_ok"], "year_diff": j["year_diff"], "hit_title": r["title"][:150],
                        "hit_author": r["author"][:60], "hit_year": r["year"], "url": url, "provider": prov,
                       "hit_place": r.get("place", "")[:60], "hit_publisher": r.get("publisher", "")[:60]})
        pd.DataFrame([row]).reindex(columns=COLS).to_csv(out, mode="a", header=not out.exists() or out.stat().st_size == 0, index=False,
                                   lineterminator="\n")
        found[row["status"]] = found.get(row["status"], 0) + 1
        found["near"] += bool(row.get("near_url"))
        if i % 20 == 0:
            log(f"  {progress(i, len(todo), t0)} | probable {found['probable']}, possible {found['possible']}, "
                f"near misses {found['near']}")
    log(f"{route}: done")


def review_sheet(route: str, everything: bool = True) -> Path:
    """Candidates of a route run for reading (by eye or by `resolver.mk_copy_judge`): every judge hit and every near
    miss with a copy, beside the MK record and its catalogue entry. `everything=False`: the sample's run (the
    judge's calibration set). Columns verdict / note are left empty for the reader (the hand-check vocabulary)."""
    from resolver.mk_k10_search import mk_records
    suffix = "_all" if everything else ""
    r = pd.read_csv(D / f"mk_copy_routes_{route}{suffix}.csv", dtype=str, keep_default_na=False)
    src = population() if everything else pd.read_csv(SAMPLE, dtype=str, keep_default_na=False).rename(
        columns={"k10_status": "status"})
    src = src.drop_duplicates("edition_cluster").set_index("edition_cluster")
    mk = mk_records().set_index("rec_id")
    rows = []
    for e in r.drop_duplicates("edition_cluster").itertuples():
        if e.edition_cluster not in src.index:
            continue
        q = src.loc[e.edition_cluster]
        m = as_m(SimpleNamespace(rid=q.rid, k10_status=q.status, k10plus_title=q.k10plus_title))
        k = mk.loc[q.rid]
        base = {"edition_cluster": e.edition_cluster, "rid": q.rid, "catalogue": k.catalogue,
                "entry_text": k.entry_text, "mk_author": m["author"], "mk_translator": m["translator"],
                "mk_title": m["title"], "mk_place": m["place"], "mk_publisher": k.publisher, "mk_year": m["year"]}
        if e.status != "none":
            rows.append(base | {"candidate": "hit", "judge": e.status, "cand_title": e.hit_title,
                                "cand_author": e.hit_author, "cand_year": e.hit_year, "cand_place": e.hit_place,
                                "cand_publisher": e.hit_publisher, "provider": e.provider, "url": e.url})
        if e.near_url and e.near_title != e.hit_title:
            rows.append(base | {"candidate": "near", "judge": f"share {e.near_share}", "cand_title": e.near_title,
                                "cand_author": e.near_author_field, "cand_year": e.near_year,
                                "cand_place": e.near_place, "cand_publisher": e.near_publisher,
                                "provider": e.near_provider, "url": e.near_url})
    out = D / f"mk_copy_routes_{route}{suffix}_review.csv"
    pd.DataFrame(rows).assign(verdict="", note="").to_csv(out, index=False, lineterminator="\n")
    log(f"{out.name}: {len(rows)} candidates for {len({x['edition_cluster'] for x in rows})} editions")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, help="draw a random sample of N editions without a copy")
    ap.add_argument("--route", choices=ROUTES)
    ap.add_argument("--all", action="store_true", help="every edition without a copy, not the sample")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--sheet", choices=ROUTES, help="review sheet of a route's candidates (with --all: the full run)")
    a = ap.parse_args()
    if a.sample:
        draw(a.sample)
    if a.route:
        run_route(a.route, a.all)
    if a.sheet:
        review_sheet(a.sheet, a.all)
    if a.report:
        REPORT.write_text(report(), encoding="utf-8")
        log(f"written {REPORT}")


HANDCHECK = D / "mk_copy_routes_handcheck.csv"
YES = {"same_edition", "other_edition"}           # a copy of this translation: the same edition, or another one


def pass2() -> tuple[int, int, int]:
    """Idea 1: translations without a copy that have editions the K10plus search never tried (it searched one
    edition per old cluster). Returns (translations in the population, those with another edition, editions)."""
    d = pd.read_csv(D / "mk_dedupe_v1.csv", dtype=str, keep_default_na=False, low_memory=False)
    ec = d.set_index("rec_id").edition_cluster
    p = population()
    sub = d[d.translation_cluster.isin(set(p.tcl))]
    other = sub[~sub.edition_cluster.isin(set(p.rid.map(ec)))]
    return p.tcl.nunique(), other.translation_cluster.nunique(), other.edition_cluster.nunique()


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return 0.0, 0.0
    ph = k / n
    c = (ph + z * z / (2 * n)) / (1 + z * z / n)
    h = z * (ph * (1 - ph) / n + z * z / (4 * n * n)) ** 0.5 / (1 + z * z / n)
    return max(0.0, c - h), min(1.0, c + h)


def report() -> str:
    s, cop = editions_with_copy()
    n_ed, n_cop = s.edition_cluster.nunique(), len(cop & set(s.edition_cluster))
    sample = pd.read_csv(SAMPLE, dtype=str, keep_default_na=False)
    n, n_pop = len(sample), len(population())
    hc = pd.read_csv(HANDCHECK, dtype=str, keep_default_na=False) if HANDCHECK.exists() else pd.DataFrame(
        columns=["edition_cluster", "route", "verdict"])
    found: dict[str, set[str]] = {}
    lines = [
        "# Copies for Messkatalog-only titles: four ideas measured on one sample (2026-12-07; DDB added the same afternoon)", "",
        f"Baseline: {n_cop:,} of {n_ed:,} searched editions ({n_cop / n_ed:.1%}) have a free digitized copy (K10plus "
        "or the IA/MDZ fallback), counting K10plus links to open libraries without a licence note as free "
        "(`k10plus.is_free`, new today). "
        f"Population: the {n_pop:,} editions without a copy whose translation (v3 dedupe) has none either. "
        f"Sample: {n} editions, drawn once (seed {SEED}, `{SAMPLE.name}`) on 2026-12-07, when 7,436 editions had "
        "been searched (mostly 1750–1790) and 5,072 were without a copy; the later decades (1790–1830, where the "
        "copy rate is lower) are not in it, so their shares are an extrapolation until the full runs measure them. "
        f"A route's gain in points is its share of the sample × {n_pop:,} / {n_ed:,}.", "",
        "Hits were scored by `mk_k10_search.judge` (the K10plus rules) and every hit, probable or possible, "
        "and every near miss (≥ 40% of the title's stems, year −5/+3) was then read by hand "
        f"(`{HANDCHECK.name}`; Claude's reading, not David's; revised in 7 places after the model check, column `revised`). Verdicts: `same_edition`, `other_edition` (same "
        "translation, another edition: also usable for the preface), `other_translation`, `other_work`, `unsure`.", "",
        "| route | judge: probable / possible | read by hand | same edition | + other editions | share (95% CI) | "
        "gain, points: same edition / with other editions | judge's probable right |",
        "|---|---|---|---|---|---|---|---|"]
    strict: dict[str, set[str]] = {}
    gain = lambda k: k / n * n_pop / n_ed * 100
    for route in ROUTES:
        f = D / f"mk_copy_routes_{route}.csv"
        if not f.exists():
            lines.append(f"| {route} | not run | | | | | | |")
            continue
        r = pd.read_csv(f, dtype=str, keep_default_na=False).drop_duplicates("edition_cluster")
        h = hc[hc.route == route]
        same, yes = set(h[h.verdict == "same_edition"].edition_cluster), set(h[h.verdict.isin(YES)].edition_cluster)
        strict[route], found[route] = same, yes
        lo, hi = wilson(len(yes), n)
        prob = set(r[r.status == "probable"].edition_cluster)
        hp = h[(h.candidate == "hit") & h.edition_cluster.isin(prob)]
        lines.append(f"| {route} | {len(prob)} / {(r.status == 'possible').sum()} | {len(h)} | {len(same)} | "
                     f"{len(yes) - len(same)} | {len(yes) / n:.1%} ({lo:.1%}–{hi:.1%}) | "
                     f"+{gain(len(same)):.1f} / +{gain(len(yes)):.1f} | {hp.verdict.isin(YES).sum()} of {len(prob)} |")
    via = hc[hc.verdict.isin(YES) & hc.route.isin(ROUTES)].drop_duplicates(["edition_cluster", "route"])
    lines += ["", "Where the usable copies came from: " + ", ".join(
        f"{rt} {(g.candidate == 'hit').sum()} judge hits + {(g.candidate == 'near').sum()} near misses"
        for rt, g in via.groupby("route")) + ". The near misses are mostly the MK paraphrasing the title page, "
        "which the stem share cannot see; no threshold on stem share, author or year separates them from wrong "
        "near misses (at ≥ 60% stem share, about a third of the MDZ near misses are right), so a full run needs a check of its "
        "candidates: `resolver.mk_copy_judge` (below). Google Books adds nothing the other three do not find; "
        "MDZ + K10plus loose: 38 of 200, MDZ + DDB: 37, MDZ + K10plus loose + DDB: 43 (all of the 43)."]
    allf = set().union(*found.values()) if found else set()
    alls = set().union(*strict.values()) if strict else set()
    lo, hi = wilson(len(allf), n)
    lines += ["", f"**All routes together:** {len(alls)} of {n} editions with a copy of the same edition, "
              f"{len(allf)} ({len(allf) / n:.1%}, 95% CI {lo:.1%}–{hi:.1%}) counting other editions of the same "
              f"translation → **+{gain(len(alls)):.1f} to +{gain(len(allf)):.1f} points** "
              f"({n_cop / n_ed:.1%} → {(n_cop + len(alls) / n * n_pop) / n_ed:.1%} – "
              f"{(n_cop + len(allf) / n * n_pop) / n_ed:.1%}).", "",
              "Overlap (editions with a usable copy found by both routes):", "",
              "| | " + " | ".join(found) + " |", "|---" * (len(found) + 1) + "|"]
    for a in found:
        lines.append(f"| {a} | " + " | ".join(str(len(found[a] & found[b])) for b in found) + " |")
    only = {a: len(found[a] - set().union(*(found[b] for b in found if b != a))) for a in found}
    lines += ["", "Found by this route alone: " + ", ".join(f"{a} {k}" for a, k in only.items()) + ".", ""]
    none = sample[sample.k10_status == "none"]
    ink = hc[(hc.route == "k10plus_record") & hc.edition_cluster.isin(set(none.edition_cluster))]
    withc = ink.note.str.contains("with a copy").sum()
    lines += [f"**Idea 3, K10plus non-matches:** {len(none)} of the sample's editions had no K10plus match at all. "
              f"The looser K10plus queries show that at least {len(ink)} of them ({len(ink) / len(none):.0%}) are in "
              f"K10plus after all (matcher misses; {withc} of them with a free copy, counted above under k10loose). "
              "The rest of the 'none' editions are, as far as these queries can tell, not in K10plus: their holdings "
              "lie elsewhere (BSB/B3Kat, Swiss, Austrian libraries) or the books are lost or never appeared. "
              "Why the matcher missed (the notes in the hand-check file): title paraphrase in the MK, name forms (apostle, librettist, pseudonym, garbled), spelling, records "
              "without a usable year, and year gaps of two or more (announcements ahead of printing).", ""]
    t, t2, e2 = pass2()
    lines += [f"**Idea 1, other editions (pass 2):** {t2} of the {t:,} translations without a copy ({t2 / t:.1%}) "
              f"have editions the search never tried ({e2} editions). Even if every one turned up a copy that is "
              f"+{t2 / t * n_pop / n_ed * 100:.1f} points; at the search's own hit rate, about a third of that.", ""]
    lines += [
        "**Idea 2, Google Books:** usable, but it adds little beside MDZ: of its 9 usable copies, MDZ found 5 too "
        "(Google digitized the BSB's holdings), and its one find no other route had (Copenhagen Historische "
        "Abhandlungen) DDB found too (SLUB). Its daily quota (≈ 1,000 queries, three per edition) makes a full run "
        "take a week or more; not worth it with no unique find in 200.", "",
        "**Idea 4, collections outside K10plus:** the one that pays is **MDZ** (Bayerische Staatsbibliothek and "
        "the Bavarian libraries, via the JSON search behind digitale-sammlungen.de; robots.txt allows all). The BSB's "
        "holdings are in B3Kat, not K10plus, and the Internet Archive mirrors only part of them, so the IA fallback "
        "missed most. The others could not be measured from the cloud session:", "",
        "- HathiTrust catalogue: 403 to scripts (its German 18th-century books are mostly Google scans of the same "
        "libraries anyway);",
        "- e-rara (Swiss libraries): the search page is a proof-of-work bot check (D40: never solved). Its OAI-PMH "
        "interface answers (Dublin Core), so a full harvest and a local match would be possible, as a laptop job;",
        "- Deutsche Digitale Bibliothek: the website is behind Anubis (D40), but its public search index "
        "(api.deutsche-digitale-bibliothek.de/2/search/index/search/select, Solr) answers without a key, so it "
        "was measured as route `ddb` (above). It aggregates the libraries already covered (BSB, SLUB, ULB Halle, "
        "SUB Göttingen, SBB ...) and some K10plus does not link (UB Tübingen, SUB Hamburg). On its own it finds "
        "21 of 200 (10.5%), but 16 of those are found by MDZ or K10plus loose too: it adds 5 editions to them "
        "(38 → 43 of 200, +1.8 points). Filters: text records less articles (the ALZ reviews), newspapers, "
        "archival records, maps, music and playbills; a book section (Tübingen, SLUB and SBB catalogue them) counts "
        "as its book. On DDB the model's `same_edition` was right 23 of 27 times (MDZ: 40 of 41); its "
        "mistakes accept another volume or a namesake work;",
        "- Europeana, ÖNB, swisscovery (SLSP SRU), DNB SRU: blocked by the cloud session's proxy; not tested from "
        "the laptop. B3Kat's SRU (port 5661) did not answer either.", "",
        "**What it means for the prefaces:** each 10 points of MK-only copy rate ≈ +1,300 prefaces "
        "(reports/preface_estimates.md, 2026-12-07); MDZ alone ≈ +9 points ≈ +1,200, all routes together "
        "(+12.8 to +15.3 points) ≈ +1,650 to +2,000 (if the sample's shares hold in the later decades).", "",
        "**Caveats:** one sample of 200 (the CIs above); the hand check is Claude's reading of titles, years and "
        "places, not of the books, and `other_edition` assumes the preface was kept; a route's recall is only what "
        "its queries surface (the misses it never showed were not checked); the population will grow as the "
        "overnight K10plus run finishes, and the shares should carry over.", "",
        "**Laptop commands** (after `mk_k10_search` and `mk_ia_fallback` have finished, so the population is "
        "complete; resumable; the K10plus route only once `mk_k10_search` is done, as both use the same SRU host):",
        "", "```", "uv run python -m resolver.mk_copy_routes --route mdz --all        # ≈ 7–8 h (2 requests per edition)",
        "uv run python -m resolver.mk_copy_routes --route k10loose --all   # ≈ 12 h",
        "uv run python -m resolver.mk_copy_routes --route ddb --all        # ≈ 6 h (2 requests per edition)",
        "uv run python -m resolver.mk_copy_routes --sheet mdz --all       # the candidates",
        "uv run python -m resolver.mk_copy_routes --sheet k10loose --all",
        "uv run python -m resolver.mk_copy_routes --sheet ddb --all",
        "uv run python -m resolver.mk_copy_judge --route mdz --all --model openai/gpt-5.6-luna --budget 3",
        "uv run python -m resolver.mk_copy_judge --route k10loose --all --model openai/gpt-5.6-luna --budget 1",
        "uv run python -m resolver.mk_copy_judge --route ddb --all --model openai/gpt-5.6-luna --budget 0.9",
        "uv run python -m resolver.mk_copy_judge --accept --model openai/gpt-5.6-luna", "```", "",
        "The candidates are checked by a model (David, 2026-12-07: a cheap model check, $5 budget; "
        "`resolver/mk_copy_judge.py`, calibrated on this sample in `reports/mk_copy_judge_v1_gpt-5.6-luna.md`): "
        "its `same_edition` (63 of 68 usable over the four routes) is accepted, its `other_edition` / `unsure` (≈ 10% "
        "of the candidates) go to `mk_copy_routes_toread.csv`. ≈ 9,000 candidates (MDZ, K10plus loose) ≈ $2, DDB's "
        "≈ 3,600 ≈ $0.7; the sample checks cost $0.08. The accepted copies "
        "(`mk_copy_routes_copies_v1.csv`) are read by `survey_all --source mk` (MDZ copies under the default "
        "providers; DDB's other libraries, named as `survey_all` names them, need `--providers`)."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
