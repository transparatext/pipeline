"""Stage 3a (D36): MDZ books' page text from the Internet Archive's mirror of BSB scans, so that the MDZ block-page
fetch (`resolver.mdz_pages`) needs no MDZ requests for books that are there.

    caffeinate -i uv run python -m resolver.ia_text --source vd18            # find, fetch, align (IA only)
    uv run python -m resolver.ia_text --source vd18 --check                  # compare with cached MDZ pages
    uv run python -m resolver.ia_text --source vd18 --limit 20               # a test

Why: MDZ allows a client about 5,000 requests a day (D33 addendum); a book costs about 16 there. The Internet Archive
holds many BSB scans as item `<8-digit BSB number>bsb` with whole-book OCR (Tesseract 5.3): 20 of 40 random VD18 MDZ
books (2026-11-30), text about as good as MDZ's own (mean similarity 0.91 on 20 pages of 5 books). A book costs
three requests there (metadata, search text, page index), and IA sets no fixed allowance.

What it does, per MDZ book of the source's survey that `mdz_pages` has not finished:
1. `archive.org/metadata/<n>bsb`; not there -> `not_on_ia`; no OCR files -> `no_text`.
2. Downloads `<id>_hocr_searchtext.txt.gz` (the book's text, one line per paragraph, pages back to back) and
   `<id>_hocr_pageindex.json.gz` (one entry per scanned leaf: [text start, text end, hOCR start, hOCR end]) into
   cache/ia/<id>/. The text offsets are read as characters or as UTF-8 bytes, whichever fits the text's length.
3. **Page alignment.** IA's leaves need not be MDZ's pages one to one (IA often has one leaf more). The offset is
   taken from the survey's MDZ search hits, which say on which MDZ page a word stands (Vorrede, Leser …): the offset
   (−3 … +3) under which most hit pages carry their word on the IA page wins, if it explains ≥ 3 pages and ≥ 70% of
   them and beats the next offset by ≥ 2 pages (running heads such as "Vorrede" on every page of a preface make
   neighbouring offsets nearly as good). Otherwise `unaligned`: `mdz_pages` then fetches one MDZ page it needs anyway
   and aligns on its text (`align_text`). Leaf counts more than 3 apart -> `leaf_mismatch` (another scan).
Output: data/interim/<source>_ia_copies.csv (one row per book: status, IA id, leaves, offset, how it was aligned,
sha256 and date of the fetched text) — the manifest of what came from IA. Resumable: books already in it are skipped.
Books `mdz_pages` has already fetched from MDZ are skipped, except a sample of CHECK_SAMPLE (150) whose MDZ pages
are in cache/ocr: they are looked up first, for the check.

`--check` (no network): compares IA's page text with the MDZ pages already in cache/ocr (fetched from MDZ in v1/v2)
for the aligned books: text similarity, whether the page would get the same start keywords and the same chapter-head
verdict, and whether the hit-based offset agrees with the offset the text itself gives. Writes
reports/ia_text_check_<source>.md and data/interim/<source>_ia_check.json; `mdz_pages` uses IA text only when that
check passed (for a source without comparable pages: when the VD18 check passed).
"""
from __future__ import annotations

import argparse
import difflib
import gzip
import hashlib
import json
import re
import time
from pathlib import Path

import pandas as pd

from pipeline.detect import CHAPTER_HEAD, ocr_key
from resolver import net
from resolver.survey import CACHE, KW
from resolver.survey_all import INTERIM, ROOT, _log_file, append, log

IA_CACHE = CACHE / "ia"
META = "https://archive.org/metadata/{id}"
DOWNLOAD = "https://archive.org/download/{id}/{file}"
MAX_OFFSET = 3
MIN_SHARE = 0.4    # share of hit pages the best offset must explain
COLS = ["record_id", "manifest", "bsb", "ia_id", "status", "n_mdz", "n_ia", "offset", "align", "align_best",
        "align_second", "align_n", "offset_unit", "searchtext_sha256", "fetched", "seconds"]
FINAL = {"ok", "unaligned", "not_on_ia", "no_text", "leaf_mismatch"}
SRC_MARK = ".ia"          # cache/ocr/<key>/<page>.ia marks a page whose text came from IA (for --check)
SURVEY = {"vd17": "vd17_survey", "vd18": "vd18_survey", "tpdp": "tpdp_mdz_survey", "mk": "mk_survey"}
# --check pass criteria (D36)
PASS_SIM, PASS_KW, PASS_ALIGN, MIN_PAGES = 0.80, 0.90, 0.98, 200
MIN_ALIGN_PAGES = 20  # pages compared before an alignment method is trusted
CHECK_SAMPLE = 150   # books fetched from MDZ before, looked up on IA for the check


def ia_id(manifest: str) -> str | None:
    m = re.search(r"bsb(\d{8})", manifest)
    return m.group(1) + "bsb" if m else None


def fold(s: str) -> str:
    """Case and long s folded: the form compared in the local search (Lefer stays Lefer)."""
    return str(s).lower().replace("ſ", "s")


def loose(s: str) -> str:
    """Letters only, f and s merged (IA's Tesseract reads ſ as f): the form compared when aligning pages."""
    return re.sub(r"[^a-zäöüß]", "", fold(s).replace("f", "s"))


# ---------------------------------------------------------------- reading IA's files

def split_pages(text: str, index: list) -> tuple[list[str], str]:
    """Page texts from the search text and the page index. Offsets in characters or UTF-8 bytes: whichever unit
    makes the last page end at the end of the text (ties: characters)."""
    if not index:
        return [], ""
    end = int(index[-1][1])
    raw = text.encode("utf-8")
    if abs(end - len(text)) <= abs(end - len(raw)):
        return [text[int(e[0]):int(e[1])] for e in index], "chars"
    return [raw[int(e[0]):int(e[1])].decode("utf-8", errors="replace") for e in index], "bytes"


def page_lines(page: str) -> list[str]:
    return [ln.strip() for ln in page.split("\n") if ln.strip()]


def _gunzip(b: bytes) -> bytes:
    try:
        return gzip.decompress(b)
    except OSError:          # served already decompressed
        return b


def load_pages(ident: str) -> tuple[list[str], str]:
    """The cached book: page texts (IA leaves) and the offset unit. Empty if not cached."""
    d = IA_CACHE / ident
    st, pi = d / f"{ident}_hocr_searchtext.txt.gz", d / f"{ident}_hocr_pageindex.json.gz"
    if not (st.exists() and pi.exists()):
        return [], ""
    text = _gunzip(st.read_bytes()).decode("utf-8", errors="replace")
    return split_pages(text, json.loads(_gunzip(pi.read_bytes())))


def fetch_file(ident: str, name: str) -> Path | None:
    path = IA_CACHE / ident / name
    if path.exists() and path.stat().st_size:
        return path
    r = net.fetch(DOWNLOAD.format(id=ident, file=name), timeout=180)
    if r is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(path)
    return path


# ---------------------------------------------------------------- line positions (D60, D71)

def page_index(ident: str) -> list | None:
    """The item's `_hocr_pageindex.json.gz` (cached in cache/ia/<id>/, a few KB): per leaf [text start, text end,
    hOCR start, hOCR end]. None if the item has none."""
    path = fetch_file(ident, f"{ident}_hocr_pageindex.json.gz")
    if path is None:
        return None
    try:
        return json.loads(_gunzip(path.read_bytes()))
    except ValueError:
        return None


def leaf_hocr(ident: str, leaf: int, index: list) -> str | None:
    """One leaf's hOCR from `<id>_hocr.html`, by its byte range in the page index (one ranged request; a server that
    ignores the range sends the whole file, which is then cut)."""
    if not 0 <= leaf < len(index) or len(index[leaf]) < 4:
        return None
    a, b = int(index[leaf][2]), int(index[leaf][3])
    if b <= a:
        return None
    r = net.fetch(DOWNLOAD.format(id=ident, file=f"{ident}_hocr.html"), timeout=120,
                  headers={"Range": f"bytes={a}-{b - 1}", "Accept-Encoding": "identity"})
    if r is None or not r.content:
        return None
    body = r.content if r.status_code == 206 else r.content[a:b]
    return body.decode("utf-8", errors="replace")


def leaf_lines(ident: str, leaf: int, index: list | None = None) -> dict | None:
    """Line positions of one IA leaf (`pipeline.ocr_lines` payload, src hocr, from ia), or None."""
    from pipeline import ocr_lines
    index = index if index is not None else page_index(ident)
    raw = leaf_hocr(ident, leaf, index) if index else None
    payload = ocr_lines.hocr(raw) if raw else None
    if payload:
        payload["from"] = "ia"
    return payload


# ---------------------------------------------------------------- alignment

def hit_scores(hits: list[tuple[int, str]], pages: list[str]) -> tuple[dict[int, int], int]:
    """For each offset (IA leaf = MDZ page + offset): how many hit pages carry their word on the IA leaf; and the
    number of hit pages."""
    words: dict[int, set[str]] = {}
    for p, w in hits:
        lw = loose(w)
        if len(lw) >= 4:
            words.setdefault(int(p), set()).add(lw)
    lp = [loose(t) for t in pages]
    score = {off: sum(1 for p, ws in words.items() if 0 <= p + off < len(lp) and any(w in lp[p + off] for w in ws))
             for off in range(-MAX_OFFSET, MAX_OFFSET + 1)}
    return score, len(words)


def align_hits(hits: list[tuple[int, str]], pages: list[str]) -> tuple[int | None, int, int, int]:
    """Offset from MDZ search hits [(page, word)], if clear: ≥ 3 hit pages explained, ≥ 40% of them (IA's OCR misses
    some words MDZ's search found), and ≥ 2 more than under the next offset (running heads make neighbouring offsets
    nearly as good). Returns (offset or None, best, second best, number of hit pages)."""
    score, k = hit_scores(hits, pages)
    if not k:
        return None, 0, 0, 0
    ranked = sorted(score.items(), key=lambda kv: (-kv[1], abs(kv[0])))
    (off, best), second = ranked[0], ranked[1][1]
    ok = best >= 3 and best >= MIN_SHARE * k and best - second >= 2
    return (off if ok else None), best, second, k


def align(hits: list[tuple[int, str]], pages: list[str], n_mdz: int) -> tuple[int | None, str, int, int, int]:
    """(offset or None, method, best, second, hit pages). Methods: `hits` (clear by the hits); `leaf+1` — IA has one
    leaf more than MDZ and the hits do not speak against offset 0 (the extra leaf comes at the end: offset 0 in 62 of
    62 such books aligned by hits, 2026-11-30). A method is used by `mdz_pages` only when the check has confirmed it
    on MDZ pages (`align_methods_ok`)."""
    off, best, second, k = align_hits(hits, pages)
    if off is not None:
        return off, "hits", best, second, k
    if len(pages) - n_mdz == 1:
        score, _ = hit_scores(hits, pages)
        if not k or score[0] == max(score.values()):
            return 0, "leaf+1", best, second, k
    return None, "", best, second, k


def similarity(a: str, b: str) -> float:
    la, lb = loose(a), loose(b)
    if not la or not lb:
        return 0.0
    return difflib.SequenceMatcher(None, la[:1500], lb[:1500], autojunk=False).ratio()


def align_text(mdz_text: str, page: int, pages: list[str]) -> tuple[int | None, float, float]:
    """Offset from one MDZ page's text: the IA leaf near `page` most like it, if clearly so."""
    if len(loose(mdz_text)) < 150:
        return None, 0.0, 0.0
    sims = sorted(((similarity(mdz_text, pages[page + off]), off) for off in range(-MAX_OFFSET, MAX_OFFSET + 1)
                   if 0 <= page + off < len(pages)), key=lambda x: (-x[0], abs(x[1])))
    if not sims:
        return None, 0.0, 0.0
    best, second = sims[0][0], (sims[1][0] if len(sims) > 1 else 0.0)
    return (sims[0][1] if best >= 0.6 and best - second >= 0.15 else None), best, second


# ---------------------------------------------------------------- local search (instead of MDZ's search API)

TOKEN = re.compile(r"[^\W\d_]+")


def search_pages(pages: list[str], offset: int, n_mdz: int, words: str, record_id: str, keep) -> list[dict]:
    """MDZ-search-like hits of `words` (space-separated, OR) on IA page texts, in MDZ page numbers. y_rel = where on
    the page the word stands, as a share of the page's text (IA's search text has no coordinates). `keep(page, word,
    y_rel)` filters, as only some hits can start a run."""
    want = {fold(w) for w in words.split()}
    out = []
    for leaf, text in enumerate(pages):
        p = leaf - offset
        if not 0 <= p < n_mdz or not text:
            continue
        for m in TOKEN.finditer(text):
            if fold(m.group()) in want:
                y = round(m.start() / max(len(text), 1), 3)
                if keep(p, m.group(), y):
                    out.append({"record_id": record_id, "page": p, "label": "", "y_rel": y, "match": m.group()})
    return out


# ---------------------------------------------------------------- the fetch

def book_row(book: dict, hits: list[tuple[int, str]]) -> dict:
    t0 = time.time()
    ident = ia_id(book["manifest"])
    n = int(float(book.get("n_pages") or 0))
    row = {"record_id": book["record_id"], "manifest": book["manifest"], "bsb": (ident or "")[:8], "ia_id": ident,
           "n_mdz": n}
    if not ident:
        return {**row, "status": "no_bsb_id"}
    meta_txt = net.get_text(META.format(id=ident), cache=IA_CACHE / ident / "metadata.json")
    meta = json.loads(meta_txt) if meta_txt else {}
    files = {f.get("name", "") for f in meta.get("files", [])}
    if not files:
        return {**row, "status": "not_on_ia", "seconds": round(time.time() - t0, 1)}
    st, pi = f"{ident}_hocr_searchtext.txt.gz", f"{ident}_hocr_pageindex.json.gz"
    if st not in files or pi not in files:
        return {**row, "status": "no_text", "seconds": round(time.time() - t0, 1)}
    stp, pip = fetch_file(ident, st), fetch_file(ident, pi)
    if not (stp and pip):
        return {**row, "status": "no_text", "seconds": round(time.time() - t0, 1)}
    pages, unit = load_pages(ident)
    row.update({"n_ia": len(pages), "offset_unit": unit, "searchtext_sha256": hashlib.sha256(stp.read_bytes())
                .hexdigest(), "fetched": time.strftime("%Y-%m-%d")})
    if abs(len(pages) - n) > MAX_OFFSET:
        return {**row, "status": "leaf_mismatch", "seconds": round(time.time() - t0, 1)}
    off, method, best, second, k = align(hits, pages, n)
    row.update({"align_best": best, "align_second": second, "align_n": k})
    if off is None:
        return {**row, "status": "unaligned", "seconds": round(time.time() - t0, 1)}
    return {**row, "status": "ok", "offset": off, "align": method, "seconds": round(time.time() - t0, 1)}


def survey_books(source: str) -> tuple[pd.DataFrame, dict[str, list[tuple[int, str]]]]:
    b = pd.read_csv(INTERIM / f"{SURVEY[source]}_books.csv", dtype=str).fillna("")
    b = b[b.provider.str.contains("MDZ") & (b.status == "ok") & (b.has_ocr == "True")].drop_duplicates("record_id")
    h = pd.read_csv(INTERIM / f"{SURVEY[source]}_hits.csv", dtype=str).fillna("")
    h = h[h.record_id.isin(b.record_id)]
    hits = {r: list(zip(g.page.astype(int), g.match)) for r, g in h.groupby("record_id")}
    return b, hits


def copies(source: str) -> pd.DataFrame:
    f = INTERIM / f"{source}_ia_copies.csv"
    if not f.exists() or not f.stat().st_size:
        return pd.DataFrame(columns=COLS)
    return pd.read_csv(f, dtype=str).fillna("").drop_duplicates("record_id", keep="last")


def realign(source: str) -> int:
    """Align `unaligned` books again from the cached IA files with the current rules (no network); appends the
    books that align now (the file keeps the last row per book). Returns their number."""
    c = copies(source)
    u = c[c.status == "unaligned"]
    if not len(u):
        return 0
    _, hits = survey_books(source)
    new = []
    for r in u.to_dict("records"):
        pages, _ = load_pages(r["ia_id"])
        if not pages:
            continue
        off, method, best, second, k = align(hits.get(r["record_id"], []), pages, int(float(r["n_mdz"] or 0)))
        if off is not None:
            new.append({**r, "status": "ok", "offset": off, "align": method, "align_best": best,
                        "align_second": second, "align_n": k})
    append(INTERIM / f"{source}_ia_copies.csv", new, COLS)
    log(f"realign {source}: {len(new)} of {len(u)} unaligned books aligned now")
    return len(new)


def _check_json(source: str) -> dict:
    for s in (source, "vd18"):
        f = INTERIM / f"{s}_ia_check.json"
        if f.exists():
            c = json.loads(f.read_text(encoding="utf-8"))
            if c.get("n_pages", 0) >= MIN_PAGES:
                return c
    return {}


def methods_ok(source: str) -> set[str]:
    """Alignment methods the check confirmed (older checks: `hits` if passed)."""
    c = _check_json(source)
    return set(c.get("align_methods_ok", ["hits"] if c.get("passed") else []))


def check_passed(source: str) -> bool:
    """IA text may be used for `source`: its check passed, or it has too few comparable pages and VD18's passed."""
    return bool(_check_json(source).get("passed"))


def run_fetch(source: str, limit: int | None) -> None:
    out = INTERIM / f"{source}_ia_copies.csv"
    b, hits = survey_books(source)
    c = copies(source)
    have = set(c[c.status.isin(FINAL)].record_id)
    from_mdz: set[str] = set()
    fin = INTERIM / f"{source}_mdz_pages_books.csv"
    if fin.exists() and fin.stat().st_size:
        mb = pd.read_csv(fin, dtype=str).fillna("")
        if "version" in mb:
            from_mdz = set(mb[(mb.status == "ok") & (mb.version == "v2")].record_id)   # fetched from MDZ already
    recs = b.to_dict("records")
    # the check's sample first: books whose pages MDZ gave already (cache/ocr), so that IA can be compared with them
    sample = [r for r in recs if r["record_id"] in from_mdz and r["record_id"] not in have
              and (CACHE / "ocr" / ocr_key(r["manifest"])).is_dir()][:max(0, CHECK_SAMPLE - len(have & from_mdz))]
    todo = sample + [r for r in recs if r["record_id"] not in have | from_mdz]
    if limit:
        todo = todo[:limit]
    log(f"ia_text {source}: {len(b)} MDZ books with OCR, {len(have)} looked up before, {len(from_mdz)} fetched from "
        f"MDZ already; to do {len(todo)} (check sample {len(sample)}); UA: {net.UA}")
    t0, last, tally = time.time(), time.time(), {}
    for k, book in enumerate(todo, 1):
        try:
            row = book_row(book, hits.get(book["record_id"], []))
        except Exception as exc:  # noqa: BLE001 - recorded, retried on the next run
            row = {"record_id": book["record_id"], "manifest": book["manifest"],
                   "status": f"error: {type(exc).__name__}: {exc}"[:200]}
        append(out, [row], COLS)
        st = row["status"] if not row["status"].startswith("error") else "error"
        tally[st] = tally.get(st, 0) + 1
        if time.time() - last >= 60 or k == len(todo):
            last = time.time()
            rate = k / (time.time() - t0) * 3600
            log(f"{k}/{len(todo)} books ({rate:.0f}/h, ETA {(len(todo) - k) / max(rate, 1e-9):.1f} h) | "
                + ", ".join(f"{s} {c}" for s, c in sorted(tally.items())))
    realign(source)
    log("done")


# ---------------------------------------------------------------- the check

def _row_kw(lines: list[str]) -> tuple[frozenset, bool]:
    head = " ".join(lines[:6])[:300]
    return frozenset(k for k, rx in KW.items() if rx.search(head)), bool(CHAPTER_HEAD.search(" ".join(lines[:3])[:60]))


def run_check(source: str) -> dict:
    from resolver.mdz_pages import starts_for  # noqa: I001 - here: mdz_pages imports this module
    realign(source)
    c = copies(source)
    c = c[c.status == "ok"]
    h = pd.read_csv(INTERIM / f"{SURVEY[source]}_hits.csv", dtype=str).fillna("")
    h = h[h.record_id.isin(c.record_id)]
    by_rec = dict(tuple(h.groupby("record_id")))
    rows, align_rows = [], []
    for r in c.itertuples():
        pages, _ = load_pages(r.ia_id)
        if not pages:
            continue
        d = CACHE / "ocr" / ocr_key(r.manifest)
        mdz = sorted(f for f in d.glob("*.txt") if not f.with_suffix(SRC_MARK).exists()) if d.exists() else []
        off = int(float(r.offset))
        method = r.align or "hits"
        hk = starts_for(by_rec[r.record_id], int(float(r.n_mdz))) if r.record_id in by_rec else {}
        for f in mdz:
            p = int(f.stem)
            if not 0 <= p + off < len(pages):
                continue
            m_lines = f.read_text(encoding="utf-8").split("\n")
            i_lines = page_lines(pages[p + off])
            m_text, i_text = "\n".join(m_lines), "\n".join(i_lines)
            if len(loose(m_text)) < 40:
                continue
            mk, mc = _row_kw(m_lines)
            ik, ic = _row_kw(i_lines)
            hit = frozenset(hk.get(p, set()))      # a survey hit gives its page the keyword in the fetch anyway
            rows.append({"record_id": r.record_id, "page": p, "method": method, "sim": similarity(m_text, i_text),
                         "kw_same_text": mk == ik, "kw_same": (mk | hit) == (ik | hit), "chapter_same": mc == ic,
                         "mdz_kw": " ".join(sorted(mk | hit)), "ia_kw": " ".join(sorted(ik | hit))})
        dense = [f for f in mdz if len(loose(f.read_text(encoding="utf-8"))) >= 150][:3]
        for f in dense:
            t_off = align_text(f.read_text(encoding="utf-8"), int(f.stem), pages)[0]
            if t_off is not None:
                align_rows.append({"record_id": r.record_id, "method": method, "hits_offset": off,
                                   "text_offset": t_off})
    df, al = pd.DataFrame(rows), pd.DataFrame(align_rows)
    res = {"source": source, "date": time.strftime("%Y-%m-%d"), "n_books": int(df.record_id.nunique()) if len(df)
           else 0, "n_pages": len(df)}
    if len(df):
        res.update({"sim_median": round(float(df.sim.median()), 3), "sim_p10": round(float(df.sim.quantile(.1)), 3),
                    "kw_same": round(float(df.kw_same.mean()), 3),
                    "kw_same_text": round(float(df.kw_same_text.mean()), 3),
                    "chapter_same": round(float(df.chapter_same.mean()), 3)})
    if len(al):
        al["agree"] = al.hits_offset == al.text_offset
        res["align_agree"] = round(float(al.agree.mean()), 3)
        res["align_n"] = len(al)
        res["align_by_method"] = {m: {"n": len(g), "agree": round(float(g.agree.mean()), 3)}
                                  for m, g in al.groupby("method")}
    res["align_methods_ok"] = sorted(m for m, v in res.get("align_by_method", {}).items()
                                     if v["n"] >= MIN_ALIGN_PAGES and v["agree"] >= PASS_ALIGN)
    res["passed"] = bool(len(df) >= MIN_PAGES and res.get("sim_median", 0) >= PASS_SIM
                         and res.get("kw_same", 0) >= PASS_KW and "hits" in res["align_methods_ok"])
    (INTERIM / f"{source}_ia_check.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    allc = copies(source)
    lines = [f"# IA text vs MDZ text — {source} ({res['date']})", "",
             ("`resolver.ia_text --check` (D36): the Internet Archive's page text for the aligned books, compared "
              "with the same pages fetched from MDZ earlier (cache/ocr)."), "",
             "## Copies on the Internet Archive", "", "| status | books |", "|---|---|"]
    lines += [f"| {s} | {k} |" for s, k in allc.status.str.replace(r"^error.*", "error", regex=True)
              .value_counts().items()]
    ok = allc[allc.status == "ok"]
    if len(ok):
        lines += ["", "Offsets (IA leaf = MDZ page + offset): "
                  + ", ".join(f"{o}: {k}" for o, k in ok.offset.value_counts().items())
                  + "; offset unit: " + ", ".join(f"{u}: {k}" for u, k in ok.offset_unit.value_counts().items())]
    lines += ["", "## Comparison", "", "| measure | value | pass at |", "|---|---|---|",
              f"| books / pages compared | {res['n_books']} / {res['n_pages']} | ≥ {MIN_PAGES} pages |",
              (f"| text similarity, median (10th percentile) | {res.get('sim_median', '–')} "
               f"({res.get('sim_p10', '–')}) | ≥ {PASS_SIM} |"),
              (f"| same start keywords in the page head (with the survey hit's keyword, as the fetch does) | "
               f"{res.get('kw_same', '–')} | ≥ {PASS_KW} |"),
              f"| same start keywords, text only | {res.get('kw_same_text', '–')} | – |",
              f"| same chapter-head verdict | {res.get('chapter_same', '–')} | – |",
              (f"| hit offset = text offset ({res.get('align_n', 0)} pages) | {res.get('align_agree', '–')} | "
               f"≥ {PASS_ALIGN} |"),
              *[f"| — aligned by `{m}`: {v['n']} pages | {v['agree']} | ≥ {PASS_ALIGN} on ≥ {MIN_ALIGN_PAGES} pages |"
                for m, v in res.get("align_by_method", {}).items()],
              "", (f"Alignment methods confirmed: {', '.join(res['align_methods_ok']) or 'none'} (books aligned "
                   "otherwise spend one MDZ page in `mdz_pages`)."), "", f"**{'PASSED' if res['passed'] else 'NOT PASSED'}** — "
              + ("`mdz_pages` takes these books' pages from IA." if res["passed"] else
                 "`mdz_pages` keeps fetching from MDZ (for VD17 without comparable pages: VD18's verdict).")]
    if len(df):
        worst = df[~df.kw_same].head(15)
        if len(worst):
            lines += ["", "## Pages where the start keywords differ (first 15)", "", "| record | page | MDZ | IA |",
                      "|---|---|---|---|"]
            lines += [f"| {w.record_id} | {w.page} | {w.mdz_kw} | {w.ia_kw} |" for w in worst.itertuples()]
    (ROOT / "reports" / f"ia_text_check_{source}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"check {source}: {json.dumps(res)}")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["vd17", "vd18", "tpdp", "mk"], required=True)
    ap.add_argument("--limit", type=int, help="at most N books (tests)")
    ap.add_argument("--check", action="store_true", help="compare with cached MDZ pages (no network)")
    a = ap.parse_args()
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_ia_text_{a.source}"
                               + ("_check" if a.check else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)
    if a.check:
        run_check(a.source)
    else:
        run_fetch(a.source, a.limit)


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
