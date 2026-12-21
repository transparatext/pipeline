"""Stage 3 at scale (D29): survey every VD record's digitized copy for paratext signals, overnight and resumable.

    caffeinate -i uv run python -m resolver.survey_all --source vd17      # links from the VD17 export
    caffeinate -i uv run python -m resolver.survey_all --source vd18      # after `resolver.k10plus --all`
    caffeinate -i uv run python -m resolver.survey_all --source mk        # Messkatalog copies (mk_k10_search, mk_ia_fallback)

One copy per record (library order of --providers), one worker thread per library (1 request/s per host,
resolver.net), records in random order (fixed seed) so a partial run is a random sample. Every finished book is
appended at once; a re-run skips finished books and retries errors (D26). Status line every minute.

- **MDZ (BSB München):** IIIF manifest + IIIF Content Search over the *whole* volume's OCR, two queries:
  preface headings (HEAD) and translator words (TRANS). Each hit is kept with page and vertical position (a hit in
  the top fifth of a page is a heading or running head). ~3–5 requests per book; no page OCR fetched here.
- **SBB Berlin** (no search service): the page survey of `resolver.survey` (front 40 + last 10 pages of ALTO).

Outputs (data/interim/): <source>_survey_books.csv (one row per record), <source>_survey_hits.csv (MDZ search
hits), <source>_survey_pages.csv (SBB pages). Page text of SBB pages in cache/ocr/ (git-ignored).
Detection (stage 4) reads these next: candidate blocks from hits, then OCR of the block pages + the model.
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from resolver import net
from resolver.k10plus import provider
from resolver import rights
from resolver.survey import FRONT_MAX, manifest_url, parse_manifest, survey

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
SEED = 1750
SEARCH = "https://api.digitale-sammlungen.de/iiif/services/search/v1/{id}?q={q}"
# Space-separated words are OR'd by the MDZ search (checked 2026-11-29). OCR keeps ſ in places: both spellings.
HEAD = ("Vorrede Vorred Vorrhede Vorbericht Vorerinnerung Vorwort Zueignung Zuschrift Zuschrifft Widmung "
        "Dedication Praefatio Praefation Prooemium Nachrede Nachbericht Nachschrift Leser Leſer")
TRANS = ("Uebersetzer Übersetzer Ueberſetzer Überſetzer Uebersezer Ueberſezer Übersezer Verdeutscher Dolmetscher "
         "Uebersetzung Übersetzung Ueberſetzung Überſetzung Uebersezung Verdeutschung")
TOP = 0.35                    # hit in the top 35% of the page: heading or running head (decorative bands)
MAX_RESULT_PAGES = 3          # 50 hits per result page; a book with >150 hits is noted, not exhausted
DEFAULT_PROVIDERS = "BSB München (MDZ),SBB Berlin"
RETRY = {"manifest_404", "no_manifest_rule", "no_pages", "not_mets"}

BOOK_COLS = ["record_id", "source", "provider", "url", "manifest", "status", "n_pages", "has_toc", "toc_labels",
             "has_ocr", "mets_types", "n_head_hits", "n_trans_hits", "total_head", "total_trans",
             "head_pages_top", "trans_pages", "front_pages_with_kw", "seconds"]
HIT_COLS = ["record_id", "query", "page", "label", "y_rel", "match"]
RIGHTS_COLS = ["record_id", "provider", "manifest", *rights.FIELDS]     # <prefix>_rights.csv (D60)
PAGE_COLS = ["record_id", "manifest", "page", "label", "toc_section", "mets_type", "n_words", "kw_head", "kw_any",
             "head"]

_wlock = threading.Lock()
_log_file: list[Path] = []


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in _log_file:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def append(path: Path, rows: list[dict], cols: list[str]) -> None:
    if not rows:
        return
    with _wlock:
        new = not path.exists() or path.stat().st_size == 0
        pd.DataFrame(rows).reindex(columns=cols).to_csv(path, mode="a", header=new, index=False,
                                                        lineterminator="\n")


# the libraries the generic rule serves (survey.generic_manifest, the DDB route); RUNS.md rows vd-/mk-survey-generic
GENERIC = {"HAAB Weimar", "UB Tübingen", "WLB Stuttgart", "NRW (hbz)", "LB Oldenburg", "hebis (Frankfurt etc.)", "other"}


# ----------------------------------------------------------------------------- inputs

def copies_vd17() -> pd.DataFrame:
    r = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, low_memory=False).fillna("")
    r = r[(r.source == "VD17") & (r.digitized_urls != "")]
    c = r[["record_id", "digitized_urls"]].assign(url=r.digitized_urls.str.split()).explode("url")
    c = c[c.url.str.match(r"https?://", na=False)]        # 1,612 records list their links as "a | b": not the "|"
    c["url"] = c.url.str.replace("http://", "https://", regex=False)
    c["provider"] = c.url.map(provider)
    c["vd"] = c.record_id.str.replace(r"^vd17:", "", regex=True)     # the VD17 number: the DDB route (survey.ddb_mets)
    from resolver.halle_harvest import with_halle                     # ULB Halle copies from its OAI harvest (D83)
    return with_halle(c[["record_id", "url", "provider", "vd"]], "vd17", INTERIM)


def copies_vd18() -> pd.DataFrame:
    c = pd.read_csv(INTERIM / "vd18_copies.csv", dtype=str).fillna("")
    c = c[c.free.str.lower() != "false"]
    from resolver.halle_harvest import with_halle                     # ULB Halle copies from its OAI harvest (D83)
    return with_halle(c[["record_id", "url", "provider", "volume", "k10plus_ppn"]].assign(vd=c.vd18), "vd18",
                      INTERIM)  # vd: DDB


def copies_tpdp() -> pd.DataFrame:
    """The dissertation's items whose best copy is at MDZ, directly or as an Internet Archive mirror of a BSB copy
    (`<n>bsb` = bsb<n>): the M1 funnel test (review F5). record_id = tpdp:<tp_id>."""
    f = pd.read_csv(INTERIM / "tpdp_funnel.csv", dtype=str).fillna("")
    bsb = f.best_url.str.extract(r"bsb(\d{8})")[0].fillna(f.best_url.str.extract(r"(\d{8})bsb")[0])
    f = f[bsb.notna()].assign(bsb=bsb[bsb.notna()])
    return pd.DataFrame({"record_id": "tpdp:" + f.tp_id, "provider": "BSB München (MDZ)",
                         "url": "https://www.digitale-sammlungen.de/view/bsb" + f.bsb})


def copies_mk() -> pd.DataFrame:
    """Messkatalog editions (resolver.mk_k10_search + mk_ia_fallback): free copies of *probable* matches only
    (possible ones wait for a check); plus the copies of the further routes accepted by resolver.mk_copy_judge.
    record_id = mk:<rec_id> of the record searched (stable across re-dedupes)."""
    out = []
    k = INTERIM / "mk_k10_copies_v1.csv"
    if k.exists():
        c = pd.read_csv(k, dtype=str).fillna("")
        c = c[(c.match_status == "probable") & (c.free.str.lower() == "true")]
        out.append(pd.DataFrame({"record_id": "mk:" + c.rec_id, "url": c.url, "provider": c.provider,
                                 "volume": c.volume, "k10plus_ppn": c.k10plus_ppn}))
    ia, s = INTERIM / "mk_ia_copies_v1.csv", INTERIM / "mk_ia_search_v1.csv"
    if ia.exists() and s.exists():
        c = pd.read_csv(ia, dtype=str).fillna("")
        c = c[c.status == "probable"]
        k10 = pd.read_csv(INTERIM / "mk_k10_search_v1.csv", dtype=str).fillna("").drop_duplicates("edition_cluster")
        rid = k10.assign(r=[(a or b).split()[0] for a, b in zip(k10.records_searched, k10.records)]
                         ).set_index("edition_cluster").r
        c = c[c.edition_cluster.isin(rid.index)]
        out.append(pd.DataFrame({"record_id": "mk:" + c.edition_cluster.map(rid), "url": c.copy_url,
                                 "provider": c.provider}))
    cr = INTERIM / "mk_copy_routes_copies_v1.csv"     # resolver.mk_copy_judge --accept (MDZ, looser K10plus)
    if cr.exists():
        c = pd.read_csv(cr, dtype=str).fillna("")
        out.append(c[["record_id", "url", "provider"]])
    if not out:
        return pd.DataFrame(columns=["record_id", "url", "provider"])
    c = pd.concat(out).fillna("")
    return c.assign(rec_year=c.record_id.str.extract(r"(1[5-8]\d\d)_", expand=False).fillna(""))


def pick(c: pd.DataFrame, providers: list[str]) -> pd.DataFrame:
    """One copy per record: the first library in `providers` order that has one."""
    from resolver.volumes import add_rank
    pref = {p: i for i, p in enumerate(providers)}
    c = c[c.provider.isin(pref)].assign(_p=lambda d: d.provider.map(pref),
                                        _d=lambda d: (~d.url.str.contains("urmel-dfg-")).astype(int))
    had_volume = "volume" in c
    if not had_volume:
        c = c.assign(volume="")
    c = add_rank(c.fillna(""))       # a multi-volume work: the volume of the record's year, else the first (D58)
    c = c.sort_values(["record_id", "_p", "_vt", "_vn", "_vn2", "_d"], kind="stable")  # Jena: urmel-dfg URN first
    others = c.groupby(["record_id", "provider", "volume"]).url.agg(list)
    first = c.drop_duplicates("record_id").drop(columns=["_p", "_d", "_vt", "_vn", "_vn2"])
    first["alt"] = [[u for u in others[(r, p, v)] if u != url]   # the same library's other links to the same
                    for r, p, v, url in zip(first.record_id, first.provider, first.volume, first.url)]  # volume
    return first if had_volume else first.drop(columns=["volume"])


# ----------------------------------------------------------------------------- MDZ: manifest + content search

def _canvas_height(m: dict) -> dict[str, float]:
    canv = m["sequences"][0]["canvases"] if "sequences" in m else m.get("items", [])
    return {(c.get("@id") or c.get("id")): float(c.get("height") or 0) for c in canv}


def mdz_search(bsb: str, q: str, index: dict[str, int], height: dict[str, float]) -> tuple[list[dict], int]:
    """All hits of one OR-query (up to MAX_RESULT_PAGES result pages): page index, vertical position, match."""
    url, hits, total = SEARCH.format(id=bsb, q=quote(q)), [], 0
    for _ in range(MAX_RESULT_PAGES):
        txt = net.get_raw(url, "mdz_search")          # kept (D75)
        if not txt:
            break
        r = json.loads(txt)
        total = int(r.get("within", {}).get("total", 0)) or max(total, len(r.get("resources", [])))
        for res in r.get("resources", []):
            on = res.get("on", "")
            cid, _, frag = on.partition("#")
            if cid not in index:
                continue
            m = re.search(r"xywh=(\d+),(\d+),(\d+),(\d+)", frag)
            h = height.get(cid) or 0
            hits.append({"page": index[cid], "y_rel": round(int(m.group(2)) / h, 3) if m and h else "",
                         "match": str(res.get("resource", {}).get("chars", ""))[:60]})
        url = r.get("next")
        if not url:
            break
    return hits, total or len(hits)


def survey_mdz(copy: dict) -> tuple[dict, list[dict], list[dict]]:
    murl = manifest_url(copy["url"])
    base = {"record_id": copy["record_id"], "provider": copy["provider"], "url": copy["url"], "manifest": murl or ""}
    m_id = re.search(r"(bsb\d{8})", murl or "")
    if not m_id:
        return {**base, "status": "no_manifest_rule"}, [], []
    raw = net.get_raw(murl, "iiif")                     # kept (D75; the MDZ survey never cached its manifests)
    if not raw:
        return {**base, "status": "manifest_404"}, [], []
    m = json.loads(raw)
    base.update(rights.from_iiif(m))                       # the library's rights statement (D60)
    pages, toc = parse_manifest(m)
    index = {p["canvas"]: p["i"] for p in pages}
    label = {p["i"]: p["label"] for p in pages}
    height = _canvas_height(m)
    hits_out, info = [], {**base, "status": "ok", "n_pages": len(pages), "has_toc": bool(toc),
                          "toc_labels": " | ".join(t["label"] for t in toc)[:500],
                          "has_ocr": any(p["ocr_url"] for p in pages)}
    for name, q in (("head", HEAD), ("trans", TRANS)):
        hits, total = mdz_search(m_id.group(1), q, index, height)
        info[f"n_{name}_hits"], info[f"total_{name}"] = len(hits), total
        hits_out += [{"record_id": copy["record_id"], "query": name, "label": label.get(h["page"], ""), **h}
                     for h in hits]
    top = sorted({h["page"] for h in hits_out if h["query"] == "head" and h["y_rel"] != "" and h["y_rel"] < TOP})
    info["head_pages_top"] = " ".join(map(str, top[:60]))
    info["trans_pages"] = " ".join(map(str, sorted({h["page"] for h in hits_out if h["query"] == "trans"})[:60]))
    info["front_pages_with_kw"] = sum(1 for p in top if p < FRONT_MAX)
    return info, hits_out, []


def survey_pages_mode(copy: dict) -> tuple[dict, list[dict], list[dict]]:
    info, rows = survey(copy)
    info = {**info, "url": copy["url"]}
    return info, [], rows


# ----------------------------------------------------------------------------- runner

class Pilot:
    """The D66 gate for a survey: after the first `n` books (all libraries together, random order) the checks below,
    fixed before the run (2026-12-14, with D74): stop if most books fail, or if routes give manifests without pages."""

    def __init__(self, n: int, run_dir: Path, pilot_only: bool, retry: bool = False):
        self.n, self.run_dir, self.pilot_only, self.total = n, run_dir, pilot_only, n
        self.retry = retry      # a retry pass asks again the books that failed: many errors are expected, so they warn
        self.rows: list[dict] = []
        self.stop = threading.Event()
        self.lock = threading.Lock()

    def add(self, info: dict) -> None:
        if not self.n:
            return
        with self.lock:
            if len(self.rows) >= self.n:
                return
            self.rows.append(info)
            if len(self.rows) < self.n:
                return
        from pipeline import pilot
        st = [r["status"] for r in self.rows]
        err = sum(x.startswith("error") for x in st)
        ok = st.count("ok")
        nop = st.count("no_pages")
        checks = [pilot.Check("books ended in an error", pilot.share(err, len(st)), err <= .6 * len(st), "≤ 60%",
                              "warn" if self.retry else "stop"),
                  pilot.Check("books with a manifest but no pages", pilot.share(nop, len(st)), nop <= .2 * len(st),
                              "≤ 20%"),
                  pilot.Check("books opened (ok)", pilot.share(ok, len(st)), ok >= .2 * len(st), "≥ 20%", "warn")]
        samples = [f"`{r['record_id']}` {r['provider']}: {r['status'][:80]} {r.get('manifest', '')[:90]}"
                   for r in self.rows[:8]]
        if not pilot.judge(checks, samples, self.run_dir, len(st), self.total, self.pilot_only, log):
            self.stop.set()


def run_library(copies: list[dict], out: dict[str, Path], source: str, stats: dict, gate: Pilot | None = None) -> None:
    lib = copies[0]["provider"] if copies else ""
    fn = survey_mdz if lib == "BSB München (MDZ)" else survey_pages_mode
    for copy in copies:
        if gate is not None and gate.stop.is_set():
            return
        t = time.time()
        try:
            info, hits, pages = fn(copy)
        except Exception as exc:  # noqa: BLE001 - recorded, retried on the next run
            info, hits, pages = {"record_id": copy["record_id"], "provider": lib, "url": copy["url"],
                                 "status": f"error: {type(exc).__name__}: {exc}"[:200]}, [], []
        info.update({"source": source, "seconds": round(time.time() - t, 1)})
        append(out["hits"], hits, HIT_COLS)
        append(out["pages"], pages, PAGE_COLS)
        if info.get("rights_from"):
            append(out["rights"], [info], RIGHTS_COLS)
        append(out["books"], [info], BOOK_COLS)        # last: a book counts as done only with its hits written
        if gate is not None:
            gate.add(info)
        net.rest_after_work()                          # guarded hosts (ThULB Jena) rest after each work
        s = stats.setdefault(lib, {"done": 0, "ok": 0, "other": 0, "err": 0, "todo": len(copies)})
        s["done"] += 1
        st = info["status"]
        s["ok" if st == "ok" else "err" if st.startswith("error") else "other"] += 1


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["vd17", "vd18", "tpdp", "mk"], required=True)
    ap.add_argument("--providers", default=DEFAULT_PROVIDERS, help="libraries to survey, in order of preference")
    ap.add_argument("--limit", type=int, help="at most N records per library (tests)")
    ap.add_argument("--out-prefix", help="default: <source>_survey (tpdp: tpdp_mdz_survey)")
    ap.add_argument("--revolume", action="store_true",
                    help="redo books whose record now picks another volume (D58, resolver.volumes)")
    ap.add_argument("--retry", action="store_true",
                    help="redo books of these libraries that ended as manifest_404 / no_manifest_rule / no_pages / not_mets")
    ap.add_argument("--only", help="only copies whose link matches this regular expression (e.g. one library's "
                    "hosts and URN prefixes; D85): other books are neither surveyed nor asked again")
    ap.add_argument("--no-pilot", action="store_true", help="skip the 10%% pilot checks (pipeline.pilot)")
    ap.add_argument("--pilot-only", action="store_true", help="stop after the 10%% pilot for a look")
    a = ap.parse_args()
    prefix = a.out_prefix or ("tpdp_mdz_survey" if a.source == "tpdp" else f"{a.source}_survey")
    out = {k: INTERIM / f"{prefix}_{k}.csv" for k in ("books", "hits", "pages", "rights")}
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_survey_{prefix}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)

    copies = {"vd17": copies_vd17, "vd18": copies_vd18, "tpdp": copies_tpdp, "mk": copies_mk}[a.source]()
    providers = a.providers.split(",")
    if set(providers) <= GENERIC:      # libraries with no rule of their own: a host that stays unreachable while the
        net.HOST_DOWN_AFTER = 3        # others answer is skipped for half an hour, not retried every 5 min (2026-12-14)
    chosen = pick(copies, providers)
    if a.only:                         # D85: a new rule for a few libraries is tried on their books alone
        hit = lambda s: s.fillna("").astype(str).str.contains(a.only, case=False, regex=True)  # noqa: E731
        chosen = chosen[hit(chosen.url) | hit(chosen.alt.map(" ".join))]
    # resume: finished books are skipped; error rows and the hits/pages of unfinished books are dropped
    done: set[str] = set()
    if out["books"].exists() and out["books"].stat().st_size:
        b = pd.read_csv(out["books"], dtype=str).fillna("")
        redo = b.status.str.startswith("error")
        if a.retry:                                          # after a manifest-rule fix: ask again
            redo |= b.status.isin(RETRY) & b.provider.isin(providers)
        if a.only:                                           # the other books' rows stay as they are
            redo &= b.url.fillna("").str.contains(a.only, case=False, regex=True) | b.record_id.isin(set(chosen.record_id))
        if a.revolume:                                       # D58: the volume rule picks another copy now
            now = dict(zip(chosen.record_id, chosen.url))
            nvol = copies[copies.get("volume", pd.Series("", index=copies.index)).fillna("") != ""]
            multi = set((nvol.groupby("record_id").volume.nunique() > 1).loc[lambda x: x].index)
            redo |= b.record_id.isin(multi) & (b.record_id.map(now).fillna(b.url) != b.url)
            log(f"revolume: {int(redo.sum())} books picked another volume; surveyed again")
        ok = b[~redo].drop_duplicates("record_id", keep="last")
        done = set(ok.record_id)
        ok.to_csv(out["books"], index=False, lineterminator="\n")
        for k in ("hits", "pages"):
            if out[k].exists() and out[k].stat().st_size:
                d = pd.read_csv(out[k], dtype=str)
                d[d.record_id.isin(done)].to_csv(out[k], index=False, lineterminator="\n")
    todo = chosen[~chosen.record_id.isin(done)].sample(frac=1, random_state=SEED)
    groups = {lib: g.to_dict("records")[: a.limit] if a.limit else g.to_dict("records")
              for lib, g in todo.groupby("provider")}
    log(f"survey {a.source}: {copies.record_id.nunique()} records with a link, {len(chosen)} at "
        f"{', '.join(providers)}; {len(done)} done before; to do: "
        + ", ".join(f"{k} {len(v)}" for k, v in groups.items()) + f"; UA: {net.UA}")
    stats: dict = {}
    t0 = time.time()
    total = sum(len(g) for g in groups.values())
    from pipeline import pilot as _pilot
    gate = Pilot(0 if a.no_pilot or total < 50 else _pilot.size(total), run_dir, a.pilot_only,
                 retry=bool(a.retry or a.revolume))
    gate.total = total
    if gate.n:
        log(f"pilot: after {gate.n} books the run checks them (pipeline.pilot) and "
            f"{'stops for a look' if a.pilot_only else 'goes on if every check passes'}")
    with ThreadPoolExecutor(max_workers=max(1, len(groups))) as ex:
        futs = [ex.submit(run_library, g, out, a.source, stats, gate) for g in groups.values()]
        last = time.time()
        while not all(f.done() for f in futs):
            time.sleep(2)
            if time.time() - last < 60:
                continue
            last = time.time()
            el = time.time() - t0
            parts = []
            for lib, s in stats.items():
                rate = s["done"] / max(el, 1) * 3600
                eta = (s["todo"] - s["done"]) / max(rate, 1e-9)
                parts.append(f"{lib}: {s['done']}/{s['todo']} ({rate:.0f}/h, ETA {eta:.1f} h, no manifest {s['other']}, errors {s['err']})")
            for host in net.GUARDED:                   # e.g. ThULB Jena: its X-Reputation, as last seen
                if rep := net.reputation(host):
                    parts.append(f"{host} reputation {rep[0]} ({rep[1]:g})")
            log(" | ".join(parts) or "starting …")
        for f in futs:
            f.result()
    if gate.stop.is_set():
        from pipeline.runinfo import set_outcome
        set_outcome("stopped", "pilot")
        log(f"stopped after the pilot ({run_dir / 'pilot.md'}); books so far are kept; the same command goes on")
        raise SystemExit(1)
    log("done: " + str(stats))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
