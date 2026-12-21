"""Line positions for every page of every paratext-set (D71): fetched or OCR'd again for pages read before positions
were kept, so that the reading view can light up a text line on the scan for every item (David, 2026-12-14).

    uv run python -m pipeline.line_positions --limit 30 --pilot-only          # a test: 30 books, then stop for a look
    caffeinate -i uv run python -m pipeline.line_positions                    # every set page of every corpus
    caffeinate -i uv run python -m pipeline.line_positions --routes mdz       # MDZ's own pages: after the MDZ fetches

Why: positions are written beside the page text since 2026-12-10 (D60, `pipeline.ocr_lines`), but pages read before
have none, and the Internet Archive routes kept none (D71 closes that going forward). Only set pages are done here:
they are what the reading view shows. Pages already with a `.lines.json` are skipped; the cached text is never
changed (detection, set texts and codes were made from it).

Route of each page, from what is cached beside its text (`route`):
    ia_item    an Internet Archive item (archive.org/details/<id>): the leaf's hOCR by byte range (the small page index
               says where it is in `<id>_hocr.html`); items without hOCR: their djvu.xml, once per book (≈ 4–13 MB)
    ia_mirror  an MDZ page whose text came from the IA's mirror (a `.ia` mark): the IA leaf (page + the book's offset
               from `resolver.mdz_pages`), as above
    mdz        an MDZ page read at MDZ: MDZ's hOCR of it again (one request; draws on MDZ's daily allowance, so not in
               the default routes while another MDZ fetch runs)
    library    a library's own OCR (ALTO / hOCR named in the manifest): that file again
    tesseract  our own OCR (a `.head.txt` beside the text), or a library page without OCR: the image again, Tesseract
               again (the main pass only, same size and settings as `pipeline.ocr_pages`)
Check: positions are kept only if their line texts match the cached text (`ocr_lines.match` on the word sequence:
≥ 0.9; Tesseract ≥ 0.8, since another Tesseract version reads a little differently); the score goes into the file
(`match`). A mismatch keeps nothing (the page stays without positions; the log says so).
Output: cache/ocr/<copy>/<page>.lines.json; data/interim/line_positions.csv (one row per page tried: route, status,
match, lines, page size; resumable: pages with a line file, or with a final status, are skipped; `--retry` tries the
final ones again; errors and pages without cached text are always tried again).
Cache guard (2026-12-21): the run stops (exit 3, nothing recorded for the rest) if the OCR cache folder goes missing,
e.g. an external drive drops; a page without text counts as `no_text` only while the cache is there. Before this,
a drive that dropped mid-run marked 19,477 MDZ pages `no_text` in 3 seconds, and they were skipped as finished.
Pilot (D66): books in a fixed random order; after 10% the run checks itself (`pilot_checks`) and goes on or stops.
Requests: resolver.net (polite per host). Cost $0 (no model calls).
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import statistics
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from pipeline import ocr_lines
from pipeline.detect import CACHE_OCR, ocr_key

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
OUT = INTERIM / "line_positions.csv"
COLS = ["manifest", "page", "corpus", "record_id", "route", "status", "match", "n_lines", "w", "h", "date"]
ROUTES = ("ia_item", "ia_mirror", "library", "tesseract", "mdz")
DEFAULT_ROUTES = ("ia_item", "ia_mirror", "library", "tesseract")
KEEP = {"tesseract": 0.80}            # least word-sequence match to keep positions; other routes KEEP_DEFAULT
KEEP_DEFAULT = 0.90
FINAL = {"saved", "mismatch", "no_source", "empty"}    # no_text is not final: re-checking costs a file look, no request
CORPORA = ("vd18", "vd17", "mk", "tpdp")
SEED = 20261214


# ---------------------------------------------------------------- which pages, which route (pure parts, tested)

def set_pages(s: dict) -> list[int]:
    """The scan pages of one paratext-set: its title page and every block page."""
    out = set()
    tp = s.get("title_page") or {}
    if tp.get("page") is not None:
        out.add(int(tp["page"]))
    for b in s.get("blocks") or []:
        out |= {int(p["page"]) for p in b.get("pages") or []}
    return sorted(out)


def route(manifest: str, d: Path, page: int) -> str:
    if "archive.org/details/" in manifest:
        return "ia_item"
    if "digitale-sammlungen.de" in manifest:
        if (d / f"{page:04d}.ia").exists():
            return "ia_mirror"
        if (d / f"{page:04d}.head.txt").exists():      # no hOCR at MDZ for this page: we OCR'd it (tp_texts)
            return "tesseract"
        return "mdz"
    if (d / f"{page:04d}.head.txt").exists():
        return "tesseract"
    return "library"                                    # falls back to tesseract where the manifest names no OCR


def keep(route_: str, score: float) -> bool:
    return score >= KEEP.get(route_, KEEP_DEFAULT)


def ia_offsets() -> dict[str, int]:
    """IA leaf offsets of MDZ books whose text came from the IA (`resolver.mdz_pages` books files)."""
    out = {}
    for f in sorted(INTERIM.glob("*mdz_pages_books*.csv")):
        try:
            k = pd.read_csv(f, dtype=str, usecols=["manifest", "text_source"]).fillna("")
        except ValueError:
            continue
        for man, ts in zip(k.manifest, k.text_source):
            if m := re.match(r"ia \(offset (-?\d+)\)", ts):
                out[man] = int(m.group(1))
    return out


def set_items(corpora) -> dict[str, list[tuple[int, str, str]]]:
    """manifest -> [(page, corpus, record_id)] for every set page of the corpora's current set texts."""
    out: dict[str, dict[int, tuple[int, str, str]]] = {}
    for c in corpora:
        f = INTERIM / "tp_texts" / f"{c}_texts.jsonl.gz"
        if not f.exists():
            continue
        last = {}
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    s = json.loads(line)
                    last[s["record_id"]] = s             # a record's last line counts (tp_texts)
        except EOFError:                                  # tp_texts appends to it while it runs (2026-12-21 22:20)
            raise SystemExit(f"STOP: {f.name} ends mid-write: is tp_texts --corpus {c} running? Start this run "
                             f"after it has finished (nothing was done).") from None
        for rid, s in last.items():
            for p in set_pages(s):
                out.setdefault(s["manifest"], {}).setdefault(p, (p, c, rid))
    return {m: sorted(v.values()) for m, v in out.items()}


def plan_work(items: dict[str, list[tuple[int, str, str]]], done: set[tuple[str, int]], routes
              ) -> tuple[Counter, list[tuple[str, list[tuple[int, str, str]]]]]:
    """(pages by state for the log: `have` a line file, `final` a final status without one, else their route;
    the books to do with only their pages on the run's routes). A book with nothing on the routes is left out, so
    the pilot judges only books that are tried."""
    plan: Counter = Counter()
    work = []
    for man, its in items.items():
        d = CACHE_OCR / ocr_key(man)
        todo = []
        for x in its:
            if ocr_lines.path(d, x[0]).exists():
                plan["have"] += 1
            elif (man, x[0]) in done:
                plan["final"] += 1
            else:
                rt = route(man, d, x[0])
                plan[rt] += 1
                if rt in routes:
                    todo.append(x)
        if todo:
            work.append((man, todo))
    return plan, work


# ---------------------------------------------------------------- fetching positions, per route

class CacheGone(RuntimeError):
    """The OCR cache folder is not there (an external drive unplugged or asleep): stop, record nothing."""


def check_cache() -> None:
    if not CACHE_OCR.is_dir():
        raise CacheGone(f"the OCR cache {CACHE_OCR} is not reachable (is the external drive plugged in and "
                        f"mounted?); nothing recorded for the pages left")


class Book:
    """One copy's pages to do; fetches what the routes need once per book."""

    def __init__(self, manifest: str, ia_off: int | None = None, lang: str | None = None, tesseract: bool = True):
        self.manifest, self.ia_off, self.lang, self.tesseract = manifest, ia_off, lang, tesseract
        self.dir = CACHE_OCR / ocr_key(manifest)
        self._pages, self._index, self._djvu, self._files = None, None, None, None

    def pages(self) -> list[dict]:
        if self._pages is None:
            from pipeline.ocr_pages import manifest_pages
            self._pages = manifest_pages(self.manifest)
        return self._pages

    def ia_files(self, ident: str) -> set[str]:
        if self._files is None:
            from resolver import net
            from resolver.ia_items import IA_CACHE, META
            txt = net.get_text(META.format(id=ident), cache=IA_CACHE / ident / "metadata.json")
            self._files = {f.get("name", "") for f in (json.loads(txt) if txt else {}).get("files", [])}
        return self._files

    def ia_leaf(self, ident: str, leaf: int) -> dict | None:
        from resolver import ia_text
        files = self.ia_files(ident)
        if f"{ident}_hocr.html" in files and f"{ident}_hocr_pageindex.json.gz" in files:
            if self._index is None:
                self._index = ia_text.page_index(ident) or []
            return ia_text.leaf_lines(ident, leaf, self._index) if self._index else None
        xml = sorted(f for f in files if f.endswith("_djvu.xml"))
        if not xml:
            return None
        if self._djvu is None:
            from resolver.ia_items import fetch_file
            name = f"{ident}_djvu.xml" if f"{ident}_djvu.xml" in xml else xml[0]
            raw = fetch_file(ident, name)
            self._djvu = ocr_lines.djvu_pages(raw.decode("utf-8", errors="replace")) if raw else []
        p = self._djvu[leaf] if 0 <= leaf < len(self._djvu) else None
        return {**p, "from": "ia"} if p else None

    def fetch(self, rt: str, page: int) -> tuple[str, dict | None]:
        """(route actually used, positions or None)."""
        from resolver import ia_text, net
        if rt == "ia_item":
            from resolver.ia_items import ia_ident
            return rt, self.ia_leaf(ia_ident(self.manifest), page)
        if rt == "ia_mirror":
            if self.ia_off is None:
                return rt, None
            return rt, self.ia_leaf(ia_text.ia_id(self.manifest), page + self.ia_off)
        if rt == "mdz":
            from resolver.mdz_pages import OCR
            bsb = re.search(r"(bsb\d{8})", self.manifest).group(1)
            raw = net.get_raw(OCR.format(bsb=bsb, n=page + 1), "ocr_raw")     # kept raw (D75)
            return rt, ocr_lines.hocr(raw) if raw else None
        pages = self.pages()
        if page >= len(pages):
            return rt, None
        pg = pages[page]
        if rt == "library" and pg.get("ocr_url"):
            from resolver.survey import ocr_page
            return rt, ocr_page(pg["ocr_url"], pg.get("ocr_format") or "alto")[1]
        if not self.tesseract:                     # a library page without OCR, and Tesseract not among the routes
            return rt, None
        from pipeline.ocr_pages import LANG, image_url, ocr_image_boxes
        url = image_url(self.manifest, pg)
        data = net.get_bytes(url) if url else None                     # the image kept (D75)
        if not data:
            return "tesseract", None
        return "tesseract", ocr_image_boxes(data, self.lang or LANG)[1]


def do_book(manifest: str, items: list[tuple[int, str, str]], routes, ia_off: int | None = None,
            lang: str | None = None) -> list[dict]:
    """Positions for a book's pages that have none; one row per page tried."""
    import subprocess

    from resolver import net
    book, rows, today = Book(manifest, ia_off, lang, "tesseract" in routes), [], time.strftime("%Y-%m-%d")
    for page, corpus, rid in items:
        if ocr_lines.path(book.dir, page).exists():
            continue
        row = {"manifest": manifest, "page": page, "corpus": corpus, "record_id": rid, "date": today}
        f = book.dir / f"{page:04d}.txt"
        text = f.read_text(encoding="utf-8") if f.exists() else None
        rt = route(manifest, book.dir, page)
        if rt not in routes:
            continue
        if text is None:
            check_cache()                               # a missing text is believed only while the cache is there
        if text is None or not text.strip():
            rows.append({**row, "route": rt, "status": "no_text" if text is None else "empty"})
            continue
        try:
            used, payload = book.fetch(rt, page)
        except (net.Busy, OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
            rows.append({**row, "route": rt, "status": f"error: {type(exc).__name__}: {exc}"[:160]})
            continue
        if not payload:
            rows.append({**row, "route": used, "status": "no_source"})
            continue
        score = round(ocr_lines.match(text, payload), 3)
        info = {"route": used, "match": score, "n_lines": len(payload["lines"]), "w": payload.get("w"),
                "h": payload.get("h")}
        if keep(used, score):
            ocr_lines.save(book.dir, page, {**payload, "match": score})
            rows.append({**row, **info, "status": "saved"})
        else:
            rows.append({**row, **info, "status": "mismatch"})
    return rows


def for_set(manifest: str, s: dict, ia: tuple[str, int] | None = None, routes=("ia_item", "ia_mirror")) -> int:
    """Going forward (D71, called by `pipeline.tp_texts` for each new set): positions for the set's pages from the
    routes that keep the IA's positions retrievable but were not fetched with the text. Never raises; returns the
    number of pages that got positions."""
    try:
        rows = do_book(manifest, [(p, "", "") for p in set_pages(s)], routes, ia[1] if ia else None)
    except Exception:  # noqa: BLE001 — positions must never cost a set
        return 0
    return sum(r["status"] == "saved" for r in rows)


# ---------------------------------------------------------------- pilot (rules fixed 2026-12-14, before the run)

def pilot_checks(rows: list[dict]) -> list:
    from pipeline.pilot import Check, share
    tried = [r for r in rows if r["status"] not in ("empty", "no_text")]
    n = len(tried)
    if not n:                                         # nothing to judge is a stop, said plainly (not "median 0.000")
        return [Check("pages tried (with cached text, on the run's routes)", f"0 of {len(rows)} rows", False, "≥ 1")]
    err = sum(r["status"].startswith("error") for r in tried)
    saved = [r for r in tried if r["status"] == "saved"]
    med = statistics.median([r["match"] for r in saved]) if saved else 0.0
    sized = sum(bool(r.get("w")) and bool(r.get("h")) for r in saved)
    out = [Check("pages that failed (network, server)", share(err, n), err <= 0.10 * n, "≤ 10%"),
           Check("pages tried that got positions", share(len(saved), n), len(saved) >= 0.70 * n, "≥ 70%"),
           Check("median match of the kept positions with the cached text", f"{med:.3f}", med >= 0.95, "≥ 0.95"),
           Check("kept positions with a page size (the viewer scales by it)", share(sized, len(saved)),
                 sized >= 0.95 * len(saved), "≥ 95%")]
    for rt in sorted({r["route"] for r in tried}):
        mine = [r for r in tried if r["route"] == rt]
        mis = sum(r["status"] in ("mismatch", "no_source") for r in mine)
        out.append(Check(f"{rt}: pages without positions (mismatch or no source)", share(mis, len(mine)),
                         mis <= 0.20 * len(mine), "≤ 20%", "warn"))
    return out


def pilot_samples(rows: list[dict]) -> list[str]:
    saved = [r for r in rows if r["status"] == "saved"]
    out = []
    for r in random.Random(SEED).sample(saved, min(8, len(saved))):
        p = ocr_lines.load(CACHE_OCR / ocr_key(r["manifest"]), int(r["page"])) or {}
        first = next((ln[4] for ln in p.get("lines", []) if len(ln[4]) > 12), "")
        out.append(f"{r['record_id']} page {r['page']} ({r['route']}, match {r['match']}, {r['n_lines']} lines, "
                   f"{r['w']}×{r['h']}): «{first[:70]}» — {r['manifest']}")
    c = Counter(f"{r['route']} {r['status'].split(':')[0]}" for r in rows)
    return out + ["route and status: " + ", ".join(f"{k} {v}" for k, v in sorted(c.items()))]


# ---------------------------------------------------------------- the run

def main() -> None:
    from pipeline import pilot
    from pipeline.llm import progress
    from resolver import net
    from resolver.survey_all import _log_file, append, log
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", nargs="+", choices=CORPORA, default=list(CORPORA))
    ap.add_argument("--routes", nargs="+", choices=ROUTES, default=list(DEFAULT_ROUTES))
    ap.add_argument("--workers", type=int, default=4, help="books at a time (each runs its own Tesseract)")
    ap.add_argument("--limit", type=int, help="at most N books (a test)")
    ap.add_argument("--retry", action="store_true", help="try pages with a final status (mismatch, no source) again")
    ap.add_argument("--no-pilot", action="store_true", help="skip the check of the first 10%%")
    ap.add_argument("--pilot-only", action="store_true", help="stop after the first 10%% for a look")
    a = ap.parse_args()
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "_line_positions")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)
    if "tesseract" in a.routes:
        from pipeline.ocr_pages import LANG, tesseract_info
        tess = tesseract_info(LANG)
        log(f"Tesseract {tess['version']} ({LANG}); the pages were OCR'd with the version in their run's meta.json")
    try:
        check_cache()
    except CacheGone as exc:
        raise SystemExit(f"STOP: {exc}") from None
    items = set_items(a.corpus)
    done: set[tuple[str, int]] = set()
    if OUT.exists() and OUT.stat().st_size:
        old = pd.read_csv(OUT, dtype=str).fillna("")
        fin = old[old.status.isin(FINAL)] if not a.retry else old[old.status == "saved"]
        done = set(zip(fin.manifest, fin.page.astype(int)))
    offs = ia_offsets()
    plan, work = plan_work(items, done, set(a.routes))
    random.Random(SEED).shuffle(work)                     # fixed random order: the pilot's 10% is a fair sample
    if a.limit:
        work = work[:a.limit]
    total = sum(len(t) for _, t in work)
    log(f"line_positions {' '.join(a.corpus)}: {sum(len(v) for v in items.values())} set pages in "
        f"{len(items)} copies; by route: " + ", ".join(f"{k} {v}" for k, v in sorted(plan.items()))
        + f"; this run: routes {' '.join(a.routes)}, {len(work)} books, ≤ {total} pages; $0 (no model calls); "
        f"UA: {net.UA}")
    meta = {"stage": "line positions (D71)", "corpora": a.corpus, "routes": a.routes, "plan": dict(plan),
            "books": len(work), "pages": total, "keep": {**{r: KEEP_DEFAULT for r in ROUTES}, **KEEP}}
    n_pilot = 0 if a.no_pilot or len(work) < 50 else pilot.size(len(work))
    seen: list[dict] = []
    tally: Counter = Counter()
    t0, last, n_pages, k = time.time(), time.time(), 0, 0
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futs = {pool.submit(do_book, m, t, set(a.routes), offs.get(m)): m for m, t in work}
        for fut in as_completed(futs):
            try:
                rows = fut.result()
            except CacheGone as exc:
                log(f"STOP: {exc}. Plug the drive in, check `ls cache/ocr | head`, and run the same command again.")
                meta.update(status=dict(tally), stopped="cache gone")
                (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
                pool.shutdown(wait=False, cancel_futures=True)
                raise SystemExit(3) from None
            except Exception as exc:  # noqa: BLE001 — one book's failure is logged; its pages are tried next run
                log(f"{futs[fut]}: {type(exc).__name__}: {exc}")
                rows = []
            with lock:
                append(OUT, rows, COLS)
                k += 1
                n_pages += len(rows)
                tally.update(r["status"].split(":")[0] for r in rows)
                if n_pilot and k <= n_pilot:
                    seen += rows
                    if k == n_pilot and not pilot.judge(pilot_checks(seen), pilot_samples(seen), run_dir, k,
                                                        len(work), a.pilot_only, log):
                        meta.update(status=dict(tally), stopped="pilot")
                        (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise SystemExit(3)
                if time.time() - last >= 60 or k == len(work):
                    last = time.time()
                    log(progress(n_pages, total, t0) + f" | books {k}/{len(work)} | "
                        + ", ".join(f"{s} {c}" for s, c in sorted(tally.items())))
    meta.update(status=dict(tally), finished=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    log(f"done: {dict(tally)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
