"""Stage 3b (D29, D33): fetch the MDZ OCR of the pages around the survey's paratext hits, so that stage 4
(`pipeline.detect`) can build candidate blocks and classify them — VD17 and VD18 copies at BSB München.

    caffeinate -i uv run python -m resolver.mdz_pages --source vd18
    caffeinate -i uv run python -m resolver.mdz_pages --source vd17
    caffeinate -i uv run python -m resolver.mdz_pages --source tpdp      # the 473's own MDZ copies (M1 test)
    uv run python -m resolver.mdz_pages --source vd18 --limit 20      # a test

Input: <source>_survey_books.csv + <source>_survey_hits.csv (resolver.survey_all, MDZ rows with status ok).
Which pages: only front matter (the first 40 pages) and back matter (the last 10) count (D18). A **start page**
has a heading hit (HEAD query) in the top 35% of the page, or any translator-word hit (TRANS query). From each
start page the script fetches the page and the following ones, one by one, while they stay in the front/back
range, and stops at a page whose first lines look like a chapter heading, at an empty page, or AFTER pages after
the last start page of the run (running heads such as "Vorrede" make every page of a preface a start page, so a
long preface is followed to its end). Pages are fetched once even when runs overlap.

OCR address: MDZ serves hOCR at https://api.digitale-sammlungen.de/ocr/<bsb id>/<canvas number>, canvas number =
page index + 1 (checked against the manifests' seeAlso links, 2026-11-29); no manifest is downloaded.
Polite and robust as resolver.net (D26): 1 request/s per host, network loss waited out, every finished book
appended at once, a re-run skips finished books, status line every minute, log in runs/.

**v2 (review 2026-11-30, F2/F3/F5).** (1) One extra MDZ search per book with the words the survey's queries lacked
(`EXTRA_HEAD`: "Lefer" = Leſer as Fraktur OCR reads it, Lectori, Dedicatio, Avis, Erinnerung, Nachricht …;
`EXTRA_TRANS`: Uebersetzers, Verteutschung, Interpres, Traducteur …; verb forms such as "übersetzt" are left out:
they hit title pages, which start no block). Its hits are kept in <source>_mdz_extra_hits.csv (query `head2` /
`trans2`); a heading-type hit needs the page height for its position, taken from the manifest (cached), fetched
only when such a hit needs it. Every MDZ book with OCR gets this search, also books without any survey hit.
(2) Second tier: a strong heading (Vorrede, Vorbericht, Vorerinnerung, Vorwort, Praefatio, Prooemium, Préface,
Lectori, Interpres …) or a translator word in the top 35% of a page **outside** the front/back range starts a run
too (D18's whole-volume search; long roman front matter, a second work or part in the same scan); such a run is
followed for at most TIER2_MAX pages, and a book gets at most TIER2_BOOK_MAX pages outside the range. (3) Books matched to the dissertation's 473 come first (`--source tpdp`
surveys and fetches the TPDP items' own MDZ copies; in vd18 the matched records lead the queue). Books done in v1
are upgraded: pages already in cache/ocr are not fetched again, so a v1 book costs one search (+ a manifest when
needed) and its new pages only. Books file column `version` = v2.

Outputs (data/interim/): <source>_mdz_pages.csv — one row per fetched page, the same columns as the SBB page
survey (record_id, manifest, page, label, toc_section, mets_type, n_words, kw_head, kw_any, head), so that
`pipeline.detect --pages` reads it unchanged; <source>_mdz_pages_books.csv — one row per book (status, pages).
Page text: cache/ocr/<manifest key>/<page>.txt (git-ignored; where pipeline.detect looks for it).

**Internet Archive text (D36).** Books that `resolver.ia_text` found on IA's mirror of BSB scans (and aligned) come
right after the TPDP-matched ones: their extra search runs on IA's text (`local_extra_hits`; position on the page =
share of the page's text, as IA's search text has no coordinates) and their pages come from it — no MDZ request.
`unaligned` books spend one MDZ page (a start page they need anyway) to align. Used only when `ia_text --check`
passed; `--no-ia` turns it off. Pages from IA carry a `<page>.ia` marker in cache/ocr; books file: `text_source`,
`n_mdz_requests`.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from pipeline import ocr_lines
from pipeline.detect import CHAPTER_HEAD, ocr_key
from resolver import ia_text, net
from resolver.survey import BACK_N, CACHE, FRONT_MAX, KW
from resolver.survey_all import (INTERIM, MAX_RESULT_PAGES, PAGE_COLS, ROOT, SEARCH, TOP, _canvas_height, _log_file,
                                 append, log)

OCR = "https://api.digitale-sammlungen.de/ocr/{bsb}/{n}"
AFTER = 8            # pages followed after the last start page of a run
HEAD_LINES = 6       # the "head" of a page = its first lines (heading, running head)
# the survey's search words (resolver.survey_all HEAD/TRANS) -> detection's start keywords (pipeline.detect.START_KW);
# the MDZ search matches OCR forms that the page keywords miss ("Vorred .", "Leſer")
HIT_KW = [(re.compile(r"(?i)^vorr\w*"), "vorrede"), (re.compile(r"(?i)^vorbericht"), "vorbericht"),
          (re.compile(r"(?i)^vorerinnerung"), "vorerinnerung"), (re.compile(r"(?i)^vorwort"), "vorwort"),
          (re.compile(r"(?i)^(?:zueignung|zuschr|widmung|dedicat|epistol)"), "zueignung"),
          (re.compile(r"(?i)^(?:pr(?:ae|æ|ä)fat|prooem|proœm)"), "praefatio"),
          (re.compile(r"(?i)^(?:avis|avertiss|pr[ée]face)"), "vorrede"),
          (re.compile(r"(?i)^nach(?:rede|bericht|schr)"), "nachrede"),
          (re.compile(r"(?i)^(?:le[sſf]er|lector|benevol)"), "an_den_leser"),
          (re.compile(r"(?i)^erinnerung"), "erinnerung"), (re.compile(r"(?i)^nachricht"), "nachricht"),
          (re.compile(r"(?i)^(?:[üu]e?ber[sſ]e|verdeut|verteut|verdolmet|dolmet|interpre|translat|traduct)"),
           "uebersetzer")]
# v2 (review F3): words the survey's HEAD / TRANS queries lacked. One OR-query per book.
EXTRA_HEAD = ("Lefer Lefern Leſern Lesern Lectori Lectorem Lectoris Benevolo Dedicatio Epistola Avis Avertissement "
              "Préface Preface Erinnerung Nachricht Vorrcde")
EXTRA_TRANS = ("Uebersetzers Übersetzers Ueberſetzers Überſetzers Uebersezers Ueberſezers Übersezers Uebersetzern "
               "Verteutschung Verteutſchung Verdolmetschung Interpres Interpretis Interpretem Translator Traducteur "
               "Dolmetschers")
TRANS_WORD = re.compile(r"(?i)^(?:[üu]e?ber[sſ]e|verdeut|verteut|verdolmet|dolmet|interpre|translat|traduct)")
# v2 (review F2): headings strong enough to start a run outside the front/back range
STRONG = re.compile(r"(?i)^(?:vorr|vorbericht|vorerinn|vorwort|pr(?:ae|æ|ä)fat|prooem|proœm|pr[ée]face|lector|"
                    r"interpre|[üu]e?ber[sſ]e|verteut|traduct)")
TIER2_MAX = 20       # pages at most in a run that starts outside the front/back range
TIER2_BOOK_MAX = 30  # pages at most per book outside the range (a long preface with running heads past p. 40)
VERSION = "v2"
SURVEY = {"vd17": "vd17_survey", "vd18": "vd18_survey", "tpdp": "tpdp_mdz_survey", "mk": "mk_survey"}
HIT_COLS = ["record_id", "query", "page", "label", "y_rel", "match"]
BOOK_COLS = ["record_id", "manifest", "status", "n_pages", "n_starts", "n_tier2", "n_extra_hits", "n_fetched",
             "seconds", "version", "text_source", "n_mdz_requests"]
MAX_LOCAL_HITS = 150  # as MDZ's search: at most 3 result pages of 50


def hocr_lines(raw: str) -> list[str]:
    """Text lines of an hOCR page (words joined per ocr_line)."""
    out = []
    for ln in re.findall(r"class=['\"]ocr_line['\"].*?(?=class=['\"]ocr_line['\"]|</body>)", raw, re.S):
        words = re.findall(r"class=['\"]ocrx_word['\"][^>]*>([^<]*)<", ln)
        if words:
            out.append(html.unescape(" ".join(w.strip() for w in words if w.strip())))
    return out


def hit_kw(match) -> set[str]:
    w = re.sub(r"^[\W\d_]+", "", str(match).strip())       # "1.Vorrede", "-Vorrede", "/#.Vorrede"
    return {k for rx, k in HIT_KW if rx.search(w)}


def in_range(p: int, n: int) -> bool:
    return p < FRONT_MAX or p >= n - BACK_N


def word(match) -> str:
    return re.sub(r"^[\W\d_]+", "", str(match).strip())


def starts_for(hits: pd.DataFrame, n: int, tier2: bool = False) -> dict[int, set[str]]:
    """Start pages -> keywords from the hits that made them starts. Queries `head`/`head2` are heading words (count
    in the top 35% of a page), `trans`/`trans2` translator words (count anywhere). With `tier2`, strong headings and
    translator words in the top 35% of a page outside the front/back range start a run too (v2, review F2)."""
    out: dict[int, set[str]] = {}
    for h in hits.itertuples():
        p = int(h.page)
        y = pd.to_numeric(h.y_rel, errors="coerce")
        top = pd.notna(y) and y < TOP
        head, trans = str(h.query).startswith("head"), str(h.query).startswith("trans")
        if in_range(p, n):
            if (head and top) or trans:
                out.setdefault(p, set()).update(hit_kw(h.match) if top else set())
        elif tier2 and top and p < n and STRONG.search(word(h.match)):
            out.setdefault(p, set()).update(hit_kw(h.match))
    return out


def search_raw(bsb: str, q: str) -> list[dict]:
    """Hits of one OR-query without the manifest: canvas id, page index (canvas n - 1), absolute y, match."""
    url, out = SEARCH.format(id=bsb, q=quote(q)), []
    for _ in range(MAX_RESULT_PAGES):
        txt = net.get_text(url)
        if not txt:
            break
        r = json.loads(txt)
        for res in r.get("resources", []):
            cid, _, frag = res.get("on", "").partition("#")
            m, c = re.search(r"xywh=(\d+),(\d+)", frag), re.search(r"/canvas/(\d+)$", cid)
            if c:
                out.append({"cid": cid, "page": int(c.group(1)) - 1, "y": int(m.group(2)) if m else None,
                            "match": str(res.get("resource", {}).get("chars", ""))[:60]})
        url = r.get("next")
        if not url:
            break
    return out


def extra_hits(record_id: str, manifest: str, bsb: str, n: int) -> list[dict]:
    """v2 (review F3): the extra query; heading-type hits get their position from the manifest's canvas heights
    (cached; fetched only if a heading-type hit could start a run)."""
    raw = search_raw(bsb, EXTRA_HEAD + " " + EXTRA_TRANS)
    rows, height = [], None
    for h in raw:
        w = word(h["match"])
        trans, inside = bool(TRANS_WORD.search(w)), in_range(h["page"], n)
        y_rel = ""
        if h["y"] is not None and ((inside and not trans) or (not inside and STRONG.search(w))):
            if height is None:
                cache = CACHE / "manifests" / f"{bsb}.json"
                txt = net.get_text(manifest, cache=cache)
                height = _canvas_height(json.loads(txt)) if txt else {}
            if height.get(h["cid"]):
                y_rel = round(h["y"] / height[h["cid"]], 3)
        rows.append({"record_id": record_id, "query": "trans2" if trans else "head2", "page": h["page"], "label": "",
                     "y_rel": y_rel, "match": h["match"]})
    return rows


def local_extra_hits(record_id: str, pages: list[str], offset: int, n: int) -> list[dict]:
    """D36: the extra query run on the IA text instead of MDZ's search API. Only hits that can start a run are kept
    (in the front/back range; outside it a strong heading or translator word in the top of the page)."""
    def keep(p: int, w: str, y: float) -> bool:
        return in_range(p, n) or (y < TOP and bool(STRONG.search(word(w))))
    hits = ia_text.search_pages(pages, offset, n, EXTRA_HEAD + " " + EXTRA_TRANS, record_id, keep)
    return [{**h, "query": "trans2" if TRANS_WORD.search(word(h["match"])) else "head2"}
            for h in hits][:MAX_LOCAL_HITS]


def page_row(record_id: str, manifest: str, page: int, label: str, lines: list[str], hit_kw: set[str]) -> dict:
    text = "\n".join(lines)
    head = " ".join(lines[:HEAD_LINES])[:300]
    kw_head = {k for k, rx in KW.items() if rx.search(head)} | hit_kw
    return {"record_id": record_id, "manifest": manifest, "page": page, "label": label, "toc_section": "",
            "mets_type": "", "n_words": len(text.split()), "kw_head": " ".join(sorted(kw_head)),
            "kw_any": " ".join(k for k, rx in KW.items() if rx.search(text)),
            "head": re.sub(r"\s+", " ", head)[:120]}


def fetch_book(book: dict, hits: pd.DataFrame, extra: list[dict] | None = None,
               ia: dict | None = None) -> tuple[dict, list[dict], list[dict]]:
    """Fetch the block pages of one book. `extra` = the book's extra-query hits if already searched, else None
    (then the search is done here). `ia` = {"pages": IA page texts, "offset": int or None} when the Internet Archive
    has the book (D36): then the search runs on its text and pages come from it; with offset None (not aligned by
    the survey hits) one MDZ page the book needs anyway is fetched first and the IA leaves are aligned on its text.
    Returns (book info, page rows, extra-hit rows)."""
    t0 = time.time()
    manifest, n = book["manifest"], int(float(book["n_pages"] or 0))
    bsb = re.search(r"(bsb\d{8})", manifest).group(1)
    key = ocr_key(manifest)
    mdz_requests = 0
    ia_pages, off, source = (ia or {}).get("pages") or [], (ia or {}).get("offset"), "mdz"

    def get_mdz(p: int) -> list[str]:
        nonlocal mdz_requests
        cache = CACHE / "ocr" / key / f"{p:04d}.txt"
        if cache.exists():                     # fetched before (v1, another run, the same copy for TPDP)
            return cache.read_text(encoding="utf-8").split("\n")
        url = OCR.format(bsb=bsb, n=p + 1)
        if net.read_cached(net.raw_path(url, "ocr_raw")) is None:     # a request to MDZ (the allowance)
            mdz_requests += 1
        raw = net.get_raw(url, "ocr_raw")      # the hOCR kept raw (D75)
        lines = hocr_lines(raw) if raw else []
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("\n".join(lines), encoding="utf-8")
        if raw:
            ocr_lines.save(cache.parent, p, ocr_lines.hocr(raw))      # line positions (D60)
        return lines

    if ia_pages and off is None:               # align on one MDZ page: a survey start page, else a body page
        s0 = starts_for(hits, n) if len(hits) else {}
        probe = min(s0) if s0 else min(20, max(n - 1, 0))
        off = ia_text.align_text("\n".join(get_mdz(probe)), probe, ia_pages)[0]
    if ia_pages and off is not None:
        source = "ia"
    if extra is None:
        if source == "ia":
            extra = local_extra_hits(book["record_id"], ia_pages, off, n)
        else:
            extra = extra_hits(book["record_id"], manifest, bsb, n)
            mdz_requests += 1
    allhits = pd.concat([hits, pd.DataFrame(extra, columns=HIT_COLS)], ignore_index=True) if extra else hits
    labels = dict(zip(hits.page.astype(int), hits.label.fillna(""))) if len(hits) else {}
    starts = starts_for(allhits, n, tier2=True) if len(allhits) else {}
    rows, fetched = [], set()

    def get(p: int) -> list[str]:
        cache = CACHE / "ocr" / key / f"{p:04d}.txt"
        if source != "ia" or cache.exists():
            return get_mdz(p)
        leaf = p + off
        lines = ia_text.page_lines(ia_pages[leaf]) if 0 <= leaf < len(ia_pages) else []
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("\n".join(lines), encoding="utf-8")
        cache.with_suffix(ia_text.SRC_MARK).write_text("", encoding="utf-8")   # this page came from IA (--check)
        return lines

    outside = 0
    for s in sorted(starts):
        p, last_start, inside = s, s, in_range(s, n)
        while p < n and p - last_start <= AFTER and (in_range(p, n) if inside else p - s < TIER2_MAX):
            if not in_range(p, n):
                if outside >= TIER2_BOOK_MAX:
                    break
                outside += 1
            if p in starts:
                last_start = p
            lines = get(p)
            if p not in fetched:
                fetched.add(p)
                rows.append(page_row(book["record_id"], manifest, p, labels.get(p, ""), lines, starts.get(p, set())))
            text = "\n".join(lines)
            if p != s and p not in starts and (not text.strip() or CHAPTER_HEAD.search(" ".join(lines[:3])[:60])):
                break
            p += 1
    info = {"record_id": book["record_id"], "manifest": manifest, "status": "ok", "n_pages": n,
            "n_starts": len(starts), "n_tier2": sum(1 for s in starts if not in_range(s, n)),
            "n_extra_hits": len(extra), "n_fetched": len(fetched), "seconds": round(time.time() - t0, 1),
            "version": VERSION, "text_source": source + (f" (offset {off})" if source == "ia" else ""),
            "n_mdz_requests": mdz_requests}
    return info, sorted(rows, key=lambda r: r["page"]), extra


def priority_ids(source: str) -> set[str]:
    """Records matched to the dissertation's 473 (review F5): fetched first, for the M1 funnel test."""
    if source == "tpdp":
        return set()
    f = INTERIM / "tpdp_vd18_match.csv"
    if source != "vd18" or not f.exists():
        return set()
    m = pd.read_csv(f, dtype=str).fillna("")
    return set(m[m.match.isin(["probable", "possible"])].vd18_record)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["vd17", "vd18", "tpdp", "mk"], required=True)
    ap.add_argument("--limit", type=int, help="at most N books (tests)")
    ap.add_argument("--no-ia", action="store_true", help="never use the Internet Archive's text (D36)")
    a = ap.parse_args()
    out_pages = INTERIM / f"{a.source}_mdz_pages.csv"
    out_books = INTERIM / f"{a.source}_mdz_pages_books.csv"
    out_extra = INTERIM / f"{a.source}_mdz_extra_hits.csv"
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_mdz_pages_{a.source}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)

    b = pd.read_csv(INTERIM / f"{SURVEY[a.source]}_books.csv", dtype=str).fillna("")
    b = b[b.provider.str.contains("MDZ") & (b.status == "ok") & (b.has_ocr == "True")].drop_duplicates("record_id")
    h = pd.read_csv(INTERIM / f"{SURVEY[a.source]}_hits.csv", dtype=str).fillna("")
    h = h[h.record_id.isin(b.record_id)]
    by_rec = dict(tuple(h.groupby("record_id")))

    # resume: books done in this version are skipped; v1 books are redone (their cached pages cost nothing)
    done: set[str] = set()
    extra_done: dict[str, list[dict]] = {}
    if out_books.exists() and out_books.stat().st_size:
        ob = pd.read_csv(out_books, dtype=str).fillna("").reindex(columns=BOOK_COLS, fill_value="")
        ok = ob[ob.status == "ok"].drop_duplicates("record_id", keep="last")
        done = set(ok[ok.version == VERSION].record_id)
        ok.to_csv(out_books, index=False, lineterminator="\n")
        if out_pages.exists() and out_pages.stat().st_size:
            pg = pd.read_csv(out_pages, dtype=str)
            pg = pg[pg.record_id.isin(set(ok.record_id))].drop_duplicates(["record_id", "page"], keep="last")
            pg.to_csv(out_pages, index=False, lineterminator="\n")
    if out_extra.exists() and out_extra.stat().st_size:   # searched, but the book not finished: no new search
        ex = pd.read_csv(out_extra, dtype=str).fillna("")
        extra_done = {r: [x for x in g.to_dict("records") if x["query"] != "none"] for r, g in ex.groupby("record_id")}
    first = priority_ids(a.source)
    ia_rows: dict[str, dict] = {}
    use_ia = not a.no_ia and ia_text.check_passed(a.source)
    if use_ia:
        c = ia_text.copies(a.source)
        trusted = ia_text.methods_ok(a.source)
        ia_rows = {r["record_id"]: r for r in c[c.status.isin(["ok", "unaligned"])].to_dict("records")}
        for r in ia_rows.values():           # aligned by a method the check has not confirmed: align on one MDZ page
            if r["status"] == "ok" and (r.get("align") or "hits") not in trusted:
                r["status"], r["offset"] = "unaligned", ""
    todo = [r for r in b.to_dict("records") if r["record_id"] not in done]
    # stable: TPDP-matched records first, then books on IA (no MDZ requests), then IA books still to be aligned
    todo.sort(key=lambda r: (r["record_id"] not in first,
                             {"ok": 0, "unaligned": 1}.get(ia_rows.get(r["record_id"], {}).get("status"), 2)))
    if a.limit:
        todo = todo[: a.limit]
    log(f"mdz_pages {a.source} ({VERSION}): {len(b)} MDZ books with OCR, {len(by_rec)} with survey hits, "
        f"{len(done)} done before, to do {len(todo)} (TPDP-matched first: "
        f"{sum(1 for r in todo if r['record_id'] in first)}); Internet Archive text: "
        + (f"{sum(1 for r in todo if r['record_id'] in ia_rows)} books" if use_ia else
           "not used (--no-ia, or `resolver.ia_text --check` has not passed)") + f"; UA: {net.UA}")
    t0, last, n_pages, n_err, n_ia, n_req = time.time(), time.time(), 0, 0, 0, 0
    recent: deque[tuple[float, int]] = deque([(t0, 0)])
    empty = pd.DataFrame(columns=HIT_COLS)
    for k, book in enumerate(todo, 1):
        rid = book["record_id"]
        try:
            ia = None
            if rid in ia_rows:
                pages, _ = ia_text.load_pages(ia_rows[rid]["ia_id"])
                o = ia_rows[rid].get("offset", "")
                ia = {"pages": pages, "offset": int(float(o)) if str(o).strip() else None} if pages else None
            info, rows, extra = fetch_book(book, by_rec.get(rid, empty), extra_done.get(rid), ia)
            n_ia += str(info.get("text_source", "")).startswith("ia")
            n_req += int(info.get("n_mdz_requests") or 0)
        except Exception as exc:  # noqa: BLE001 - recorded, retried on the next run
            info, rows, extra = {"record_id": rid, "manifest": book["manifest"],
                                 "status": f"error: {type(exc).__name__}: {exc}"[:200]}, [], []
            n_err += 1
        if info.get("status") == "ok" and rid not in extra_done:
            append(out_extra, extra or [{"record_id": rid, "query": "none"}], HIT_COLS)   # "none": searched, no hit
        append(out_pages, rows, PAGE_COLS)
        append(out_books, [info], BOOK_COLS)       # last: a book counts as done only with its pages written
        n_pages += len(rows)
        if time.time() - last >= 60 or k == len(todo):
            last = time.time()
            el = time.time() - t0
            rate = k / el * 3600
            recent.append((last, k))
            while len(recent) > 2 and last - recent[0][0] > 1800:   # the last ~30 min: IA books are fast,
                recent.popleft()                                    # MDZ ones slow, so the average misleads
            dt, dk = last - recent[0][0], k - recent[0][1]
            now = dk / dt * 3600 if dt > 0 and dk > 0 else rate
            log(f"{k}/{len(todo)} books ({rate:.0f}/h overall, {now:.0f}/h lately, "
                f"ETA {(len(todo) - k) / max(now, 1e-9):.1f} h at the recent rate) | "
                f"{n_pages} page rows | from IA {n_ia} | MDZ requests {n_req} | errors {n_err}")
    log("done")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
