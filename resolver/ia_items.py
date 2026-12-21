"""Stage 3 for Internet Archive items (not MDZ mirrors): read the IA's own OCR of the front and back matter, so that
detection (`pipeline.detect`) and the set texts (`pipeline.tp_texts`) run on them unchanged.

    uv run python -m resolver.ia_items --source mk --limit 5           # a probe: five books, then look at the log
    caffeinate -i uv run python -m resolver.ia_items --source mk        # every IA copy not surveyed elsewhere
    caffeinate -i uv run python -m pipeline.detect --pages data/interim/mk_ia_items_pages.csv --out-prefix mk_ia_items_detect

Why (2026-12-11): the Internet Archive fallback (`resolver.mk_ia_fallback`) found probable copies for ≈ 1,900 MK
records that sit at the IA only, most of them 1831–60 and many Google scans uploaded as `bub_gb_…` / `…goog`. No IIIF
survey route reads them, but the IA gives each item's OCR for free, so no page image is needed (D18, D24).

Per book (one IA copy per record; records already surveyed at a library are skipped):
1. `archive.org/metadata/<id>` (cached in cache/ia/<id>/). Dark or access-restricted -> `restricted`. The item's
   language must allow German (`ger`/`deu`/German, or none given): another language is another book (the original
   or another translation) -> `not_german`.
2. The text, the first that the item has: `_hocr_searchtext.txt.gz` + `_hocr_pageindex.json.gz` (as resolver.ia_text:
   one entry per leaf), else `_djvu.txt` split at form feeds — only when that gives the item's leaf count (± 3) —,
   else `_djvu.xml` (one OBJECT per leaf, lines of WORDs; ≈ 13 MB a book, so last). Nothing usable -> `no_text`.
   Sample of 80 items (2026-12-11, metadata only): 41 page-indexed text, 38 only djvu.xml/txt, 1 none; languages
   German 40, French 22, English 5, Latin and others the rest — the other languages are mostly the originals.
3. Google's notice pages (English "This is a digital copy of a book…", German "Dies ist ein digitales Exemplar…")
   are blanked: they are not the book.
4. Every leaf's text goes to cache/ocr/<ocr_key(manifest)>/<leaf>.txt (an empty leaf gets an empty .head.txt beside
   it, so the set texts take it as read and empty, not as a page to OCR), manifest = https://archive.org/details/<id>.
   Page rows are written for the front FRONT_MAX and last BACK_N leaves (the survey's windows), with the survey's
   keywords (`pipeline.ocr_pages.page_kws`).
Disk (D75, 2026-12-14): the IA's text files are kept gzipped in cache/ia/<id>/ (a djvu.xml ≈ 13 MB, ≈ 2–3 MB gzipped),
beside the page texts (cache/ocr), the metadata and the page index. From 2026-12-11 to D75 they were not kept.
Line positions (D60, D71): from djvu.xml they are written beside the page texts; for page-indexed items the set pages'
positions are fetched later by byte range of the IA's hOCR (`pipeline.line_positions`, `pipeline.tp_texts`).
Outputs (resumable: books in the books file are skipped, errors are retried):
    data/interim/<source>_ia_items_books.csv   one row per book: status, IA id, leaves, text source, language, sha256
    data/interim/<source>_ia_items_pages.csv   the page rows, the columns of <source>_ocr_pages.csv (ocr = "ia")
Pilot (D66): the books go in a fixed random order; after 10% the run checks itself (`pilot_checks`) and goes on,
stops (a check failed) or, with `--pilot-only`, stops for a look; `--no-pilot` skips it.
Requests: resolver.net (1 per second per host; network loss waited out); 2 per book (metadata, one text file).
The cloud session reaches archive.org but not the IA's download hosts: run it on the laptop. Cost $0.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import re
import time

import pandas as pd

from pipeline.detect import ocr_key
from resolver import net
from resolver.survey import BACK_N, CACHE, FRONT_MAX

IA_CACHE = CACHE / "ia"
OCR_CACHE = CACHE / "ocr"
META = "https://archive.org/metadata/{id}"
DOWNLOAD = "https://archive.org/download/{id}/{file}"
DETAILS = "https://archive.org/details/{id}"
PROVIDER = "Internet Archive"
LEAF_SLACK = 3
GERMAN = re.compile(r"(?i)^(ger|deu|de|german|deutsch)$")
GOOGLE_NOTICE = re.compile(r"(?i)this is a digital copy of a book that was preserved|google book search|"
                           r"dies ist ein digitales exemplar eines buches|nutzungsrichtlinien|"
                           r"usage guidelines\s+google|books\.google\.com")
PAGE_COLS = ["record_id", "manifest", "page", "label", "toc_section", "mets_type", "n_words", "kw_head", "kw_any",
             "head", "ocr"]
BOOK_COLS = ["record_id", "provider", "manifest", "ia_id", "status", "n_pages", "text_source", "language", "ia_title",
             "ia_date", "n_rows", "n_notice", "sha256", "fetched", "seconds"]


# ---------------------------------------------------------------- pure parts (tested)

def ia_ident(url: str) -> str | None:
    m = re.search(r"archive\.org/(?:details|download|metadata)/([^/?#]+)", url or "")
    return m.group(1) if m else None


def languages(meta: dict) -> list[str]:
    lang = (meta.get("metadata") or {}).get("language") or []
    lang = lang if isinstance(lang, list) else [lang]
    return [str(x).strip() for x in lang if str(x).strip()]


def german_ok(langs: list[str]) -> bool:
    """No language given, or German among them (an English/French copy is another book)."""
    return not langs or any(GERMAN.match(x) for x in langs)


def text_choice(files: set[str], ident: str) -> str | None:
    if f"{ident}_hocr_searchtext.txt.gz" in files and f"{ident}_hocr_pageindex.json.gz" in files:
        return "searchtext"
    for kind, suffix in (("djvu_txt", "_djvu.txt"), ("djvu_xml", "_djvu.xml")):   # the small file first
        if any(f.endswith(suffix) for f in files):
            return kind
    return None


def file_name(files: set[str], ident: str, kind: str) -> list[str]:
    if kind == "searchtext":
        return [f"{ident}_hocr_searchtext.txt.gz", f"{ident}_hocr_pageindex.json.gz"]
    suffix = {"djvu_xml": "_djvu.xml", "djvu_txt": "_djvu.txt"}[kind]
    own = f"{ident}{suffix}"            # an item's files may carry another stem than its id (seen 2026-12-11)
    return [own if own in files else min(f for f in files if f.endswith(suffix))]


def djvu_xml_pages(xml: str) -> list[str]:
    """One text per OBJECT (leaf): its LINEs, each the WORDs joined by spaces."""
    out = []
    for obj in re.split(r"<OBJECT\b", xml)[1:]:
        lines = []
        for line in re.findall(r"<LINE\b.*?</LINE>", obj, flags=re.DOTALL):
            words = [html.unescape(w).strip() for w in re.findall(r"<WORD\b[^>]*>(.*?)</WORD>", line, flags=re.DOTALL)]
            if any(words):
                lines.append(" ".join(w for w in words if w))
        out.append("\n".join(lines))
    return out


def djvu_txt_pages(text: str, n_leaves: int) -> list[str] | None:
    """Pages split at form feeds, if that gives the leaf count (± LEAF_SLACK); else None (no page boundaries)."""
    parts = text.split("\x0c")
    if len(parts) > 1 and (not n_leaves or abs(len(parts) - n_leaves) <= LEAF_SLACK):
        return parts
    return None


def is_notice(text: str) -> bool:
    return bool(GOOGLE_NOTICE.search(text[:3000]))


def window(n: int) -> list[int]:
    """The survey's leaves: the front FRONT_MAX and the last BACK_N."""
    return sorted(set(range(min(n, FRONT_MAX))) | set(range(max(0, n - BACK_N), n)))


def page_rows(record_id: str, manifest: str, pages: list[str]) -> list[dict]:
    from pipeline.ocr_pages import page_kws
    rows = []
    for p in window(len(pages)):
        t = pages[p]
        kh, ka = page_kws(t)
        rows.append({"record_id": record_id, "manifest": manifest, "page": p, "label": "", "toc_section": "",
                     "mets_type": "", "n_words": len(t.split()), "kw_head": " ".join(sorted(kh)),
                     "kw_any": " ".join(sorted(ka)), "head": re.sub(r"\s+", " ", t[:300])[:120],
                     "ocr": "ia" if t.strip() else ""})
    return rows


def write_cache(manifest: str, pages: list[str], lines: list | None = None) -> None:
    """Page texts to cache/ocr; line positions beside them where the IA file gave them (not on blanked pages)."""
    from pipeline import ocr_lines
    d = OCR_CACHE / ocr_key(manifest)
    d.mkdir(parents=True, exist_ok=True)
    for p, t in enumerate(pages):
        (d / f"{p:04d}.txt").write_text(t, encoding="utf-8")
        if not t.strip():
            (d / f"{p:04d}.head.txt").write_text("", encoding="utf-8")   # read and empty: nothing to OCR (tp_texts)
        elif lines and p < len(lines) and lines[p]:
            ocr_lines.save(d, p, {**lines[p], "from": "ia"})              # line positions (D60, D71)


# ---------------------------------------------------------------- network

def _gunzip(b: bytes) -> bytes:
    try:
        return gzip.decompress(b)
    except OSError:
        return b


def fetch_file(ident: str, name: str) -> bytes | None:
    """A text file of the item, kept gzipped in cache/ia/<id>/ (D75, 2026-12-14: the external drive holds the cache;
    from 2026-12-11 to D75 these files were read in memory only and lost, which made D71 fetch the IA's hOCR again).
    A plain file from an earlier run is read and kept."""
    import gzip
    path = IA_CACHE / ident / name
    gz = path.with_name(path.name + ".gz")
    if gz.exists() and gz.stat().st_size:
        return gzip.decompress(gz.read_bytes())
    if path.exists() and path.stat().st_size:
        return path.read_bytes()
    r = net.fetch(DOWNLOAD.format(id=ident, file=name), timeout=180)
    if r is None or not r.content:
        return None
    gz.parent.mkdir(parents=True, exist_ok=True)
    tmp = gz.with_name(gz.name + ".part")
    tmp.write_bytes(gzip.compress(r.content, compresslevel=6))
    tmp.replace(gz)
    return r.content


def leaves(ident: str, kind: str, names: list[str], n_leaves: int) -> tuple[list[str] | None, str, list | None]:
    """The item's page texts, the sha256 of the file read, and line positions per leaf where the file gives them
    (djvu.xml; D71); None if the text cannot be split into leaves. The searchtext route keeps the small page index in
    cache/ia/<id>/, from which `pipeline.line_positions` fetches a leaf's hOCR (its positions) by byte range."""
    from pipeline import ocr_lines
    from resolver.ia_text import page_lines, split_pages
    raw = [fetch_file(ident, n) for n in names]
    if any(b is None for b in raw):
        return None, "", None
    sha = hashlib.sha256(raw[0]).hexdigest()
    if kind == "searchtext":
        text = _gunzip(raw[0]).decode("utf-8", errors="replace")
        pages = split_pages(text, json.loads(_gunzip(raw[1])))[0]
        try:                                                   # a few KB: kept for the line positions
            (IA_CACHE / ident).mkdir(parents=True, exist_ok=True)
            (IA_CACHE / ident / names[1]).write_bytes(raw[1])
        except OSError:
            pass
        return ["\n".join(page_lines(p)) for p in pages], sha, None
    text = raw[0].decode("utf-8", errors="replace")
    if kind == "djvu_xml":
        return djvu_xml_pages(text), sha, ocr_lines.djvu_pages(text)
    return djvu_txt_pages(text, n_leaves), sha, None


def book_row(rec: dict) -> tuple[dict, list[dict]]:
    t0 = time.time()
    ident = ia_ident(rec["url"])
    manifest = DETAILS.format(id=ident) if ident else rec["url"]
    row = {"record_id": rec["record_id"], "provider": PROVIDER, "manifest": manifest, "ia_id": ident or ""}
    done = lambda st, **kw: ({**row, **kw, "status": st, "seconds": round(time.time() - t0, 1)}, [])
    if not ident:
        return done("no_ia_id")
    meta_txt = net.get_text(META.format(id=ident), cache=IA_CACHE / ident / "metadata.json")
    meta = json.loads(meta_txt) if meta_txt else {}
    md = meta.get("metadata") or {}
    files = {f.get("name", "") for f in meta.get("files", [])}
    langs = languages(meta)
    row.update(language=" ".join(langs), ia_title=str(md.get("title") or "")[:120], ia_date=str(md.get("date") or ""))
    if not files:
        return done("not_on_ia")
    if meta.get("is_dark") or str(md.get("access-restricted-item") or "").lower() == "true":
        return done("restricted")
    if not german_ok(langs):
        return done("not_german")
    kind = text_choice(files, ident)
    if not kind:
        return done("no_text")
    n_leaves = int(float(md.get("imagecount") or 0))
    pages, sha, lines = leaves(ident, kind, file_name(files, ident, kind), n_leaves)
    if pages is None and kind == "djvu_txt" and any(f.endswith("_djvu.xml") for f in files):
        kind = "djvu_xml"                 # the plain text has no page breaks: the word file has (≈ 13 MB a book)
        pages, sha, lines = leaves(ident, kind, file_name(files, ident, kind), n_leaves)
    if not pages:
        return done("no_page_breaks" if kind == "djvu_txt" else "no_text", text_source=kind)
    notice = [p for p, t in enumerate(pages[:6]) if is_notice(t)] + \
             [p for p in range(max(6, len(pages) - 3), len(pages)) if is_notice(pages[p])]
    for p in notice:
        pages[p] = ""
    write_cache(manifest, pages, lines)
    rows = page_rows(rec["record_id"], manifest, pages)
    return ({**row, "status": "ok", "n_pages": len(pages), "text_source": kind, "n_rows": len(rows),
             "n_notice": len(notice), "sha256": sha, "fetched": time.strftime("%Y-%m-%d"),
             "seconds": round(time.time() - t0, 1)}, rows)


# ---------------------------------------------------------------- the run

def todo(source: str) -> pd.DataFrame:
    """One IA copy per record that has one and no surveyed copy elsewhere (status ok in any survey)."""
    from resolver.survey_all import INTERIM, copies_mk
    if source != "mk":
        raise SystemExit("only --source mk has IA items so far")
    c = copies_mk()
    c = c[c.provider == PROVIDER].drop_duplicates("record_id")
    seen: set[str] = set()
    for f in ("mk_survey_books", "mk_onb_survey_books"):
        p = INTERIM / f"{f}.csv"
        if p.exists():
            b = pd.read_csv(p, dtype=str, usecols=["record_id", "status"], on_bad_lines="skip").fillna("")  # a survey
            # may be appending to it in another tab
            seen |= set(b[b.status == "ok"].record_id)
    return c[~c.record_id.isin(seen)].reset_index(drop=True)


def pilot_checks(seen: list[tuple[dict, list[dict]]]) -> list:
    """Fixed before the first run (2026-12-11), from the 80-item metadata sample and the other routes: errors are rare,
    German items nearly all have text, the text is split into pages with words on them, and some front matter carries
    a preface word."""
    from pipeline.pilot import Check, share
    n = len(seen)
    err = sum(r["status"].startswith("error") for r, _ in seen)
    ok = [(r, rows) for r, rows in seen if r["status"] == "ok"]
    words = [sum(int(x["n_words"]) for x in rows if int(x["page"]) < FRONT_MAX) for _, rows in ok]
    texty = sum(w >= 1000 for w in words)
    kw = sum(any(x["kw_any"] for x in rows) for _, rows in ok)
    german = [r for r, _ in seen if r["status"] not in ("not_german",) and not r["status"].startswith("error")]
    nong = sum(r["status"] == "not_german" for r, _ in seen)
    return [Check("books that failed (network, server)", share(err, n), err <= 0.10 * n, "≤ 10%"),
            Check("German (or unmarked) books read (status ok)", share(len(ok), len(german)),
                  len(ok) >= 0.70 * len(german), "≥ 70%"),
            Check("books in another language (the original, mostly)", share(nong, n), nong <= 0.65 * n,
                  "≤ 65% (sample: ≈ 45%)", "warn"),
            Check("read books with ≥ 1,000 words in the front 40 leaves", share(texty, len(ok)),
                  texty >= 0.70 * len(ok), "≥ 70% (text split into pages)"),
            Check("read books with a preface word in their windows", share(kw, len(ok)), kw >= 0.15 * len(ok),
                  "≥ 15%", "warn")]


def pilot_samples(seen: list[tuple[dict, list[dict]]]) -> list[str]:
    out = []
    for r, rows in [x for x in seen if x[0]["status"] == "ok"][:8]:
        hit = next((x for x in rows if x["kw_head"]), None)
        out.append(f"{r['record_id']} — {r['manifest']} ({r.get('text_source')}, {r.get('language') or 'no language'},"
                   f" {r.get('n_pages')} leaves): " + (f"leaf {hit['page']} «{hit['head'][:80]}»" if hit
                                                       else "no heading keyword"))
    others: dict[str, int] = {}
    for r, _ in seen:
        others[r["status"][:40]] = others.get(r["status"][:40], 0) + 1
    return out + ["statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(others.items()))]


def main() -> None:
    from pipeline.llm import progress
    from resolver.survey_all import INTERIM, ROOT, _log_file, append, log
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["mk"], default="mk")
    ap.add_argument("--limit", type=int, help="at most N books (a probe)")
    ap.add_argument("--no-pilot", action="store_true", help="skip the check of the first 10%%")
    ap.add_argument("--pilot-only", action="store_true", help="stop after the first 10%% for a look")
    a = ap.parse_args()
    out_b, out_p = INTERIM / f"{a.source}_ia_items_books.csv", INTERIM / f"{a.source}_ia_items_pages.csv"
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_ia_items_{a.source}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)
    t = todo(a.source)
    done: set[str] = set()
    if out_b.exists() and out_b.stat().st_size:
        b = pd.read_csv(out_b, dtype=str).fillna("")
        err = b.status.str.startswith("error")
        if err.any():                                   # errors are retried: drop their rows (pages had none)
            b[~err].to_csv(out_b, index=False)
        done = set(b[~err].record_id)
    work = t[~t.record_id.isin(done)].sample(frac=1, random_state=1750).reset_index(drop=True)  # fixed random order
    if a.limit:
        work = work.head(a.limit)
    log(f"ia_items {a.source}: {len(t)} records with an IA copy only, {len(done)} done before, {len(work)} to do; "
        f"$0 (no model calls); UA: {net.UA}")
    meta = {"stage": "3 IA items", "source": a.source, "records": len(t), "done_before": len(done),
            "todo": len(work), "started": run_dir.name[:16], "front_max": FRONT_MAX, "back_n": BACK_N}
    tally: dict[str, int] = {}
    t0, last = time.time(), time.time()
    from pipeline import pilot
    n_pilot = 0 if a.no_pilot or len(work) < 50 else pilot.size(len(work))
    seen_rows: list[tuple[dict, list[dict]]] = []
    for k, rec in enumerate(work.to_dict("records"), 1):
        try:
            row, rows = book_row(rec)
        except net.Busy as exc:
            row, rows = {"record_id": rec["record_id"], "provider": PROVIDER, "status": f"error: Busy: {exc}"[:200]}, []
        except Exception as exc:  # noqa: BLE001 - recorded, retried on the next run
            row, rows = {"record_id": rec["record_id"], "provider": PROVIDER,
                         "status": f"error: {type(exc).__name__}: {exc}"[:200]}, []
        if rows:
            append(out_p, rows, PAGE_COLS)
        append(out_b, [row], BOOK_COLS)
        st = "error" if row["status"].startswith("error") else row["status"]
        tally[st] = tally.get(st, 0) + 1
        if n_pilot and k <= n_pilot:
            seen_rows.append((row, rows))
            if k == n_pilot and not pilot.judge(pilot_checks(seen_rows), pilot_samples(seen_rows), run_dir, k,
                                                len(work), a.pilot_only, log):
                meta.update(status=tally, stopped="pilot")
                (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
                raise SystemExit(3)
        if time.time() - last >= 60 or k == len(work):
            last = time.time()
            log(progress(k, len(work), t0, 0.0) + " | " + ", ".join(f"{s} {n}" for s, n in sorted(tally.items())))
    meta.update(status=tally, finished=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    log(f"done: {tally}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
