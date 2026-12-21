"""Finding more copies of Messkatalog translations (D54, pilot 2026-12-08): Google Books as a finding aid, with a
layered year window, and model-assisted identification of the announced work.

    uv run python -m resolver.mk_find --testset                    # data/interim/mk_find_testset.csv (never redrawn)
    uv run python -m resolver.mk_find --identify --model anthropic/claude-sonnet-5.5 --sets tpdp_miss
    uv run python -m resolver.mk_find --gbooks --sets tpdp_miss    # candidates -> mk_find_gbooks[_<ident>]_review.csv
    uv run python -m resolver.mk_copy_judge --sheet data/interim/mk_find_gbooks_review.csv --model openai/gpt-5.6-luna
    uv run python -m resolver.mk_find --libs --sets tpdp_miss,ninecat,notfound --ident anthropic/claude-haiku-5.5
    uv run python -m resolver.mk_find --hathi --sets tpdp_miss,ninecat,notfound --ident anthropic/claude-haiku-5.5
    uv run python -m resolver.mk_find --score                      # reports/mk_find_pilot.md

**Test set** (`--testset`), three parts, one row each:
- `tpdp_miss`: dissertation items (TPDP) whose MK edition was searched and whose translation has no copy in the
  pipeline, although David found one by hand (his `Link` is the answer: recall with a known truth).
- `ninecat`: every searched edition announced in the nine Michaelmas catalogues the dissertation sampled (1750,
  1760 … 1830) whose translation has no copy (the comparison with David's ≈ 77%).
- `notfound`: the dissertation's `Not found` sheet (duplicates dropped). Finds here are not errors: libraries have
  digitized since, and David may have missed some (David, 2026-12-08); they are marked for David to read.

**Google Books** (`--gbooks`): full-view volumes only; queries from the K10plus title where the match was probable,
else the MK record (`resolver.google_books.queries_for`), plus the model's search strings with `--ident <model>`.
Candidates are kept by title-stem share and author, after dropping periodicals and reference works whose kind the
announced title does not share; then a **layered year window** around the imprint/catalogue year: −2/+3, else ±5,
else ±10 (David: narrowing the window filtered out reviews and later editions; on the 358 TPDP items found in the MK
the printed year lies within −2/+3 of the catalogue year for 82%, ±5 for 88%, ±10 for 93%). The tier is recorded.
The candidates go to the copy judge (`resolver.mk_copy_judge --sheet`, D51). The library that owns Google's scan
is read from the volume's identifiers (`BSB:` → an MDZ link; D54 (2): pages from the owning library).
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

from pipeline.llm import (
    FatalAPIError,
    Run,
    call,
    check_key,
    load_prompt,
    log,
    progress,
    settings_for,
    sha256,
)
from pipeline.mk_dedupe import stems
from resolver import google_books as gb
from resolver import hathifiles as hf
from resolver import lib_search as ls
from resolver import net
from resolver.mk_copy_routes import D, editions_with_copy
from resolver.mk_k10_search import as_query, mk_records

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
TESTSET = D / "mk_find_testset.csv"
REPORT = ROOT / "reports" / "mk_find_pilot.md"
NINE = [f"{y}_Michaelis" for y in range(1750, 1831, 10)]
TIERS = [(-2, 3), (-5, 5), (-10, 10)]
GB_FIELDS = ("totalItems,items(id,volumeInfo(title,subtitle,authors,publisher,publishedDate,industryIdentifiers,"
             "canonicalVolumeLink),accessInfo(viewability))")
# Kinds of book that quote other books' titles (reviews, book lists) or collect them: dropped unless the announced
# title is of the same kind ("Bibliothek der alten Aerzte" is a real target).
KINDS = ["zeitung", "journal", "magazin", "bibliothek", "literatur", "anzeige", "lexikon", "lexicon", "verzeichni",
         "bücherkunde", "catalog", "katalog", "ephemerid", "annalen", "beyträge", "beiträge", "sammler", "almanach",
         "intelligenzblatt", "neuigkeiten", "nachrichten", "repertorium", "encyklop", "encyclop", "conversations"]
USABLE = {"same_edition", "other_edition"}
IDENT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["recognized", "original_author", "original_title", "original_language", "author_de", "title_de",
                 "translator", "queries", "note"],
    "properties": {"recognized": {"type": "string", "enum": ["yes", "partly", "no"]},
                   "original_author": {"type": "string"}, "original_title": {"type": "string"},
                   "original_language": {"type": "string"}, "author_de": {"type": "string"},
                   "title_de": {"type": "string"}, "translator": {"type": "string"},
                   "queries": {"type": "array", "items": {"type": "string"}}, "note": {"type": "string"}}}


# ------------------------------------------------------------------------------------------------------- test set
def _translation_of() -> pd.Series:
    d = pd.read_csv(D / "mk_dedupe_v1.csv", dtype=str, keep_default_na=False, usecols=["rec_id",
                                                                                         "translation_cluster"])
    return d.set_index("rec_id").translation_cluster


def _usable_editions() -> set[str]:
    """Editions with a copy: K10plus free / IA (as mk_copy_routes) + MDZ / DDB candidates the model called usable."""
    _, cop = editions_with_copy()
    for route in ("mdz", "ddb"):
        f = D / f"mk_copy_routes_{route}_all_judged_v1_gpt-5.6-luna.csv"
        if f.exists():
            j = pd.read_csv(f, dtype=str, keep_default_na=False)
            cop |= set(j[j.model_verdict.isin(USABLE)].edition_cluster)
    return cop


def gid_of(url: str) -> str:
    p = urlparse(str(url).strip())
    q = parse_qs(p.query)
    if q.get("id"):
        return q["id"][0]
    return p.path.rstrip("/").split("/")[-1] if "/books/edition/" in p.path else ""


def _searched() -> pd.DataFrame:
    """Every searched MK edition (one row each) with its translation cluster and `missing`: neither the edition nor
    another edition of its translation has a usable copy."""
    s = pd.read_csv(D / "mk_k10_search_v1.csv", dtype=str, keep_default_na=False).drop_duplicates("edition_cluster")
    s["rid"] = s.records_searched.where(s.records_searched != "", s.records).str.split().str[0]
    s["tcl"] = s.rid.map(_translation_of())
    cop = _usable_editions()
    has_t = set(s[s.edition_cluster.isin(cop)].tcl)
    s["missing"] = ~s.edition_cluster.isin(cop) & ~s.tcl.isin(has_t)
    return s


def population() -> pd.DataFrame:
    """Set `missing` (the full run after the pilot): every searched edition whose translation has no usable copy,
    earliest edition of each translation only, the K10plus/MDZ/DDB/k10loose model verdicts as of today counted."""
    s = _searched()
    for f in D.glob("mk_copy_routes_k10loose_all_judged_v1_*.csv"):
        j = pd.read_csv(f, dtype=str, keep_default_na=False)
        ok = set(j[j.model_verdict.isin(USABLE)].edition_cluster)
        s.loc[s.tcl.isin(set(s[s.edition_cluster.isin(ok)].tcl)), "missing"] = False
    s = s[s.missing].sort_values(["cat_year", "edition_cluster"]).drop_duplicates("tcl")
    return s[["edition_cluster", "rid", "cat_year", "status", "k10plus_title", "k10plus_ppn", "tcl"]].assign(
        set="missing")


def build_testset() -> None:
    if TESTSET.exists():
        log(f"{TESTSET.name} exists: not rebuilt")
        return
    s, tr = _searched(), _translation_of()
    cols = ["edition_cluster", "rid", "cat_year", "status", "k10plus_title", "k10plus_ppn"]
    rows = []
    # tpdp_miss
    t = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database", dtype=str)
    t = t.drop_duplicates("TP ID (new)").set_index("TP ID (new)")
    r = pd.read_csv(D / "mk_tpdp_recall.csv", dtype=str, keep_default_na=False)
    r = r[r.status == "found"]
    r_rec = r.entry_id + "#" + r.book_no.str.replace(".0", "", regex=False)
    tp_tcl = dict(zip(r.tp_id, r_rec.map(tr)))
    first = s.sort_values(["cat_year", "edition_cluster"]).drop_duplicates("tcl").set_index("tcl")
    for tp, tcl in tp_tcl.items():
        if tcl in first.index and first.loc[tcl, "missing"]:
            e = first.loc[tcl]
            rows.append({**{c: e[c] for c in cols}, "tcl": tcl, "set": "tpdp_miss", "tp_id": tp,
                         "tp_title": t.at[tp, "Title"], "tp_year": t.at[tp, "Year (of translation)"],
                         "tp_link": t.at[tp, "Link"], "tp_gid": gid_of(t.at[tp, "Link"])})
    # ninecat
    s["cats"] = s.records.str.split().map(lambda L: {x.split(":")[0] for x in L})
    for e in s[s.missing & s.cats.map(lambda c: bool(c & set(NINE)))].itertuples():
        rows.append({**{c: getattr(e, c) for c in cols}, "tcl": e.tcl, "set": "ninecat"})
    # notfound
    n = pd.read_csv(D / "not_found_review.csv", dtype=str, keep_default_na=False)
    n = n[(n.flag != "probable duplicate") & (n.main_sheet_same_title == "") & n.decade.str.fullmatch(r"1\d{3}")]
    for e in n.itertuples():
        rows.append({"edition_cluster": f"nf{e.sheet_row}", "cat_year": e.decade, "set": "notfound",
                     "nf_author": e.author, "nf_title": e.title})
    out = pd.DataFrame(rows)
    out.to_csv(TESTSET, index=False, lineterminator="\n")
    log(f"{TESTSET.name}: " + ", ".join(f"{k} {v}" for k, v in out.set.value_counts().items()))


# ------------------------------------------------------------------------------------------- the query record
_MK: list[pd.DataFrame] = []


def record(e) -> dict:
    """Query record + what the judge shows: from the MK record (K10plus title where the match was probable), or the
    Not-found sheet's author and title."""
    if e.set == "notfound":
        title = e.nf_title
        return {"author": e.nf_author, "translator": "", "title": title, "stems": stems(title), "place": "",
                "year": int(e.cat_year), "catalogue": f"{e.cat_year}_Michaelis (Not found sheet)",
                "entry_text": f"{e.nf_author}: {title}", "publisher": "", "rid": ""}
    if not _MK:
        _MK.append(mk_records().set_index("rec_id"))
    k = _MK[0].loc[e.rid]
    m = as_query(k, e.rid)
    if e.status == "probable" and e.k10plus_title:
        m["title"], m["stems"] = e.k10plus_title, stems(e.k10plus_title)
    m.update({"catalogue": k.catalogue, "entry_text": k.entry_text, "publisher": k.publisher, "rid": e.rid})
    return m


# --------------------------------------------------------------------------------------------- identification
def ident_path(model: str) -> Path:
    return D / f"mk_find_ident_v1_{model.split('/')[-1]}.csv"


def identify(a, todo: pd.DataFrame) -> None:
    out = ident_path(a.model)
    done = set(pd.read_csv(out, dtype=str).edition_cluster) if out.exists() else set()
    todo = todo[~todo.edition_cluster.isin(done)]
    log(f"identify: {len(todo)} to do with {a.model} ({len(done)} done before)")
    if todo.empty:
        return
    check_key()
    how = settings_for(a.model, "off", IDENT_SCHEMA)
    system, _ = load_prompt("mk_identify", "v1")
    run = Run("mk_identify", a.model, "mk_identify", "v1",
              budget=getattr(a, "budget", None), planned=len(todo), input_checksum=sha256(todo.to_csv(index=False)),
              notes=f"{len(todo)} rows (set {a.sets}), reasoning {how['effort']}")
    lock, t0, n = threading.Lock(), time.time(), [0]

    stop = threading.Event()

    def one(e) -> None:
        if stop.is_set():
            return
        m = record(e)
        user = (f"Catalogue: {m['catalogue'].replace('_', ' ')} fair catalogue\nEntry as printed: {m['entry_text']}\n"
                f"Parsed: author {m['author'] or '-'} | translator {m['translator'] or '-'} | title {m['title']} | "
                f"place {m['place'] or '-'} | publisher {m['publisher'] or '-'}")
        try:
            res = call(a.model, system, user, IDENT_SCHEMA, extra=how["extra"], json_mode=how["json_mode"],
                       max_tokens=2000 if how["effort"] == "off" else 20000)
        except FatalAPIError:
            raise
        except Exception as exc:  # noqa: BLE001 - left for a re-run
            log(f"  call failed ({e.edition_cluster}): {exc}")
            return
        c = res["content"]
        row = {"edition_cluster": e.edition_cluster, **{k: c.get(k, "") for k in IDENT_SCHEMA["required"]}}
        row["queries"] = json.dumps(c.get("queries") or [], ensure_ascii=False)
        run.record(res, [row])
        if run.over(a.budget):
            stop.set()
        with lock:
            pd.DataFrame([row]).to_csv(out, mode="a", header=not out.exists(), index=False, lineterminator="\n")
            n[0] += 1
            if n[0] % 20 == 0:
                log(progress(n[0], len(todo), t0, run.meta["cost_usd"]))

    try:
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(one, todo.itertuples()))
    finally:
        log(("STOPPED at the budget (the same command resumes): " if stop.is_set() else "DONE ")
            + progress(n[0], len(todo), t0, run.meta["cost_usd"]))
        run.close()


# ----------------------------------------------------------------------------------------------- Google Books
def year_of(s: str) -> int | None:
    m = re.search(r"1[4-9]\d\d", s or "")
    return int(m.group(0)) if m else None


def surname(author: str) -> str:
    a = re.sub(r"\(.*?\)", " ", str(author or "")).split(";")[0].split("|")[0]
    a = a.split(",")[0] if "," in a else (a.split()[-1] if a.split() else "")
    w = [x for x in re.findall(r"[A-Za-zÄÖÜäöüß]{3,}", a) if x.lower() not in ("von", "van", "der", "des", "herrn")]
    return re.sub(r"(en|ens|s)$", "", w[-1]) if w else ""


def wrong_kind(cand_title: str, mk_title: str) -> bool:
    c, m = cand_title.lower(), mk_title.lower()
    return any(k in c and k not in m for k in KINDS)


def owner_ids(vi: dict) -> str:
    return " ".join(x["identifier"] for x in vi.get("industryIdentifiers") or [] if x.get("type") == "OTHER")


def owner_link(ids: str) -> str:
    m = re.search(r"BSB:BSB(\d+)", ids)
    return f"https://www.digitale-sammlungen.de/view/bsb{m.group(1)}" if m else ""


def gb_candidates(m: dict, extra: list[str], extra_author: str = "", extra_title: str = "") -> tuple[int | None, list]:
    """Full-view Google Books volumes for one announced edition, filtered and ranked; the first year tier with any
    candidate wins. Returns (tier, [candidate dicts])."""
    qs = list(dict.fromkeys([q for q in extra if q.strip()] + gb.queries_for(m["title"], m["author"])[:3]))
    items = {}
    for q in qs:
        for it in gb.search(q, full=True, fields=GB_FIELDS).get("items") or []:
            items.setdefault(it["id"], (it, q))
    raw = []
    for gid, (it, q) in items.items():
        vi = it.get("volumeInfo", {})
        raw.append({"gid": gid, "title": " ".join(x for x in (vi.get("title"), vi.get("subtitle")) if x),
                    "author": ", ".join(vi.get("authors") or []), "publisher": vi.get("publisher", ""),
                    "year": year_of(vi.get("publishedDate", "")), "query": q, "ids": owner_ids(vi),
                    "url": vi.get("canonicalVolumeLink") or f"https://books.google.com/books?id={gid}"})
    return rank(m, raw, extra_author, extra_title)


def rank(m: dict, raw: list[dict], extra_author: str = "", extra_title: str = "") -> tuple[int | None, list]:
    """Keep candidates by title-stem share and author (periodicals / reference works of another kind dropped), then
    the layered year window: the first tier with any candidate wins. Returns (tier, top 3)."""
    names = {x for x in (surname(m["author"]), surname(extra_author), surname(m.get("translator", ""))) if len(x) > 2}
    st = [x for x in (m["stems"] - {"uebers", "übers"}, stems(extra_title) - {"uebers", "übers"}) if x]
    cands = []
    for c in raw:
        if wrong_kind(c["title"], m["title"] + " " + extra_title):
            continue
        cs = stems(c["title"])
        share = max((len(x & cs) / len(x) for x in st), default=0.0)
        a = any(n.lower()[:6] in (c["author"] + " " + c["title"]).lower() for n in names)
        short = max((len(x) for x in st), default=0) <= 1
        if not ((share >= 0.34 and (a or not short)) or (a and share >= 0.2)):
            continue
        cands.append(c | {"share": round(share, 2), "author_ok": a})
    for k, (lo, hi) in enumerate(TIERS, 1):
        c = [x for x in cands if x["year"] is not None and lo <= x["year"] - m["year"] <= hi]
        if c:
            return k, sorted(c, key=lambda x: -(x["share"] + 0.3 * x["author_ok"]))[:3]
    return None, []


def run_gbooks(a, todo: pd.DataFrame) -> None:
    ident = {}
    if a.ident:
        f = ident_path(a.ident)
        ident = {r.edition_cluster: r for r in pd.read_csv(f, dtype=str, keep_default_na=False).itertuples()}
        todo = todo[todo.edition_cluster.isin(ident)]
    tag = f"_{a.ident.split('/')[-1]}" if a.ident else ""
    out = D / f"mk_find_gbooks{tag}_review.csv"
    done = set(pd.read_csv(out, dtype=str).edition_cluster) if out.exists() else set()
    none_f = D / f"mk_find_gbooks{tag}_none.csv"
    done |= set(pd.read_csv(none_f, dtype=str).edition_cluster) if none_f.exists() else set()
    todo = todo[~todo.edition_cluster.isin(done)]
    gb.COUNTRY[0] = gb.COUNTRY[0] or "DE"
    log(f"gbooks{tag}: {len(todo)} to search ({len(done)} done before) -> {out.name}")
    t0, found, i = time.time(), 0, 0
    for i, e in enumerate(todo.itertuples(), 1):
        m = record(e)
        extra, ea, et = [], "", ""
        if e.edition_cluster in ident:
            x = ident[e.edition_cluster]
            extra, ea, et = json.loads(x.queries or "[]"), x.author_de, x.title_de
        try:
            tier, cands = gb_candidates(m, extra, ea, et)
        except gb.QuotaExceeded as exc:
            log(f"Google Books quota reached after {i - 1} of {len(todo)}: stopping; the same command resumes "
                f"tomorrow ({exc})")
            return
        base = {"edition_cluster": e.edition_cluster, "set": e.set, "rid": m["rid"], "catalogue": m["catalogue"],
                "entry_text": m["entry_text"], "mk_author": m["author"], "mk_translator": m["translator"],
                "mk_title": m["title"], "mk_place": m["place"], "mk_publisher": m["publisher"], "mk_year": m["year"]}
        if not cands:
            pd.DataFrame([base]).to_csv(none_f, mode="a", header=not none_f.exists(), index=False,
                                        lineterminator="\n")
        else:
            found += 1
            rows = [base | {"candidate": "gbooks", "judge": f"tier{tier}", "cand_title": c["title"],
                            "cand_author": c["author"], "cand_year": c["year"], "cand_place": "",
                            "cand_publisher": c["publisher"], "provider": "Google Books", "url": c["url"],
                            "verdict": "", "note": "", "tier": tier, "gid": c["gid"], "share": c["share"],
                            "author_ok": c["author_ok"], "query": c["query"], "owner_ids": c["ids"],
                            "owner_link": owner_link(c["ids"])} for c in cands]
            pd.DataFrame(rows).to_csv(out, mode="a", header=not out.exists(), index=False, lineterminator="\n")
        if i % 25 == 0:
            log(f"  {progress(i, len(todo), t0)} | with candidates {found}")
    log(f"gbooks{tag}: done, {found} of {len(todo)} with candidates")


# ------------------------------------------------------------------------------------- catalogues outside Germany
def lib_candidates(lib: str, m: dict, ea: str = "", et: str = "") -> tuple[int | None, list]:
    """Digitized copies in one catalogue (resolver.lib_search): queries from the model's German title and author
    form, then the MK title with and without the author; the first query whose answer survives `rank` wins."""
    sn, sn_i = surname(m["author"]), surname(ea)
    plans = [(et, sn_i or sn), (m["title"], sn), (m["title"], ""), (et, "")]
    seen = set()
    for title, name in plans:
        w = ls.words(title)
        if len(w) < (1 if name else 2) or (key := (tuple(w), name)) in seen:
            continue
        seen.add(key)
        q = ls.cql(w, name, m["year"], span=-TIERS[-1][0])
        _, recs = ls.search(lib, q)
        tier, cands = rank(m, [r | {"query": q, "gid": r["id"], "ids": ls.NAME[lib]} for r in recs], ea, et)
        if cands:
            return tier, cands
    return None, []


_HATHI: list = []
_HATHI_LOCK = threading.Lock()


def hathi_candidates(m: dict, ea: str = "", et: str = "") -> tuple[int | None, list]:
    """Full-view HathiTrust volumes from the HathiFiles extract (resolver.hathifiles), searched offline: records
    sharing title stems with the MK or the model's German title, within ±10 years, then `rank`."""
    with _HATHI_LOCK:
        if not _HATHI:
            _load_hathi()
    h, idx = _HATHI
    return _hathi_rank(h, idx, m, ea, et)


def _load_hathi() -> None:
    h = pd.read_csv(hf.extract_path(), dtype=str, keep_default_na=False)
    h = h[h.full_view == "True"].drop_duplicates("ht_bib_key").reset_index(drop=True)
    h["yr"] = pd.to_numeric(h.year, errors="coerce")
    idx: dict[str, set[int]] = {}
    for i, t in enumerate(h.title):
        for w in stems(t):
            idx.setdefault(w, set()).add(i)
    _HATHI.extend([h, idx])


def _hathi_rank(h: pd.DataFrame, idx: dict, m: dict, ea: str, et: str) -> tuple[int | None, list]:
    hits: dict[int, int] = {}
    for st in (m["stems"], stems(et)):
        for w in st:
            for i in idx.get(w, ()):
                hits[i] = hits.get(i, 0) + 1
    span = -TIERS[-1][0]
    raw = []
    for i, k in sorted(hits.items(), key=lambda x: -x[1])[:400]:
        r = h.iloc[i]
        if k < 2 or not (abs(r.yr - m["year"]) <= span):
            continue
        raw.append({"gid": r.htid, "title": r.title, "author": r.author, "publisher": r.imprint, "place": "",
                    "year": int(r.yr), "query": "hathifiles", "ids": f"HathiTrust ({r.source})",
                    "url": f"https://babel.hathitrust.org/cgi/pt?id={r.htid}",
                    "links": f"https://catalog.hathitrust.org/Record/{r.ht_bib_key}"})
    return rank(m, raw, ea, et)


def run_libs(a, todo: pd.DataFrame, sources: list[str], prefix: str = "libs") -> None:
    ident = {}
    if a.ident:
        ident = {r.edition_cluster: r for r in pd.read_csv(ident_path(a.ident), dtype=str,
                                                            keep_default_na=False).itertuples()}
    tag = f"_{a.ident.split('/')[-1]}" if a.ident else ""
    prefix += "_all" if a.sets == "missing" else ""
    out, none_f = D / f"mk_find_{prefix}{tag}_review.csv", D / f"mk_find_{prefix}{tag}_none.csv"
    done = set()
    for f in (out, none_f):
        done |= set(pd.read_csv(f, dtype=str).edition_cluster) if f.exists() else set()
    todo = todo[~todo.edition_cluster.isin(done)]
    log(f"{prefix}{tag} ({', '.join(ls.NAME.get(x, 'HathiFiles') for x in sources)}): {len(todo)} to search ({len(done)} done before) -> "
        f"{out.name}; $0 (no model calls)")
    lock, t0, stat = threading.Lock(), time.time(), {"n": 0, "found": 0, "busy": 0}

    def one(e) -> None:
        m = record(e)
        ea = et = ""
        if e.edition_cluster in ident:
            x = ident[e.edition_cluster]
            ea, et = x.author_de, x.title_de
        rows = []
        base = {"edition_cluster": e.edition_cluster, "set": e.set, "rid": m["rid"], "catalogue": m["catalogue"],
                "entry_text": m["entry_text"], "mk_author": m["author"], "mk_translator": m["translator"],
                "mk_title": m["title"], "mk_place": m["place"], "mk_publisher": m["publisher"], "mk_year": m["year"]}
        try:
            for lib in sources:
                tier, cands = hathi_candidates(m, ea, et) if lib == "hathi" else lib_candidates(lib, m, ea, et)
                rows += [base | {"candidate": lib, "judge": f"tier{tier}", "cand_title": c["title"],
                                 "cand_author": c["author"], "cand_year": c["year"], "cand_place": c["place"],
                                 "cand_publisher": c["publisher"], "provider": ls.NAME.get(lib, "HathiTrust"), "url": c["url"],
                                 "verdict": "", "note": "", "tier": tier, "gid": c["gid"], "share": c["share"],
                                 "author_ok": c["author_ok"], "query": c["query"], "owner_ids": c["ids"],
                                 "owner_link": c["links"]} for c in cands]
        except net.Busy as exc:
            with lock:
                stat["busy"] += 1
            log(f"  {e.edition_cluster}: {exc}; left for the next run")
            return
        with lock:
            stat["n"] += 1
            if rows:
                stat["found"] += 1
                pd.DataFrame(rows).to_csv(out, mode="a", header=not out.exists(), index=False, lineterminator="\n")
            else:
                pd.DataFrame([base]).to_csv(none_f, mode="a", header=not none_f.exists(), index=False,
                                            lineterminator="\n")
            if stat["n"] % 25 == 0:
                log(f"  {progress(stat['n'], len(todo), t0)} | with candidates {stat['found']}")

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, todo.itertuples()))
    log(f"{prefix}{tag}: done, {stat['found']} of {stat['n']} with candidates; {stat['busy']} left for the next run")


# ------------------------------------------------------------------------------------------------------ scoring
def _sim(a: str, b: str) -> float:
    sa, sb = stems(a), stems(b)
    return len(sa & sb) / min(len(sa), len(sb)) if sa and sb else 0.0


def none_of(judged: Path) -> set[str]:
    """Editions the search ran on without any candidate (the `_none` file beside the judged sheet)."""
    f = D / (judged.name.split("_judged_")[0] + "_none.csv")
    return set(pd.read_csv(f, dtype=str).edition_cluster) if f.exists() else set()


RECOUNT = ROOT / "reports" / "mk_find_full.md"


PERIODS = [(1700, 1749, "before 1750"), (1750, 1799, "1750–1799"), (1800, 1830, "1800–1830"),
           (1831, 1860, "1831–1860")]


def period_of(y: float) -> str:
    return next((name for lo, hi, name in PERIODS if lo <= y <= hi), "other")


def _coverage_layers() -> tuple[pd.DataFrame, list[tuple[str, set[str], set[str]]]]:
    """Every searched MK translation (index: translation cluster; year, editions, period) and the copy-route layers
    (name, editions with a `same_edition` copy, editions with a usable copy)."""
    s = _searched()
    s["year"] = pd.to_numeric(s.cat_year, errors="coerce")
    t = s.groupby("tcl").agg(year=("year", "min"), eds=("edition_cluster", set))
    t["period"] = [period_of(y) for y in t.year]
    _, base = editions_with_copy()
    layers: list[tuple[str, set[str], set[str]]] = [("K10plus + IA/MDZ (catalogue copies)", base, base)]

    def judged(files) -> tuple[set[str], set[str]]:
        st, ge = set(), set()
        for f in files:
            j = pd.read_csv(f, dtype=str, keep_default_na=False)
            st |= set(j[j.model_verdict == "same_edition"].edition_cluster)
            ge |= set(j[j.model_verdict.isin(USABLE)].edition_cluster)
        return st, ge
    layers.append(("+ MDZ, DDB, looser K10plus", *judged(
        [f for r in ("mdz", "ddb", "k10loose") for f in D.glob(f"mk_copy_routes_{r}_all_judged_v1_*.csv")])))
    layers.append(("+ ÖNB, swisscovery", *judged(D.glob("mk_find_libs_all_*_judged_v1_*.csv"))))
    layers.append(("+ HathiTrust", *judged(D.glob("mk_find_hathi_all_*_judged_v1_*.csv"))))
    return t, layers


def coverage() -> pd.DataFrame:
    """Every searched MK translation with `strict` / `generous`: some edition has a copy after all routes (the last
    line of the recount). Used by scripts/funnel.py."""
    t, layers = _coverage_layers()
    st = set().union(*(x[1] for x in layers))
    ge = set().union(*(x[2] for x in layers))
    return t.assign(strict=[bool(e & st) for e in t.eds], generous=[bool(e & ge) for e in t.eds])


def recount() -> str:
    """Copy coverage of every searched MK translation, by period, route by route, after the full runs (set
    `missing`): strict = some edition of the translation has a `same_edition` copy (or a K10plus/IA copy, which the
    search matched on the edition); generous = `other_edition` counted too. Periods with no searched translation are
    left out (2026-12-09: 1750–1830 searched; before 1750 and 1831–1860 to come)."""
    t, layers = _coverage_layers()
    periods = [name for _, _, name in PERIODS if (t.period == name).any()]
    lines = ["# Copies for the Messkatalog translations: full count (D54)", "",
             (f"Every searched MK translation ({len(t):,}; its earliest edition's catalogue year sets the period). "
              "A translation counts once one of its editions has a copy. Strict: the model's `same_edition` "
              "(K10plus/IA copies as matched by the catalogue search); generous: `other_edition` too "
              "(usable 9 of 16 times in calibration). The ÖNB/swisscovery/HathiTrust runs searched only the "
              "translations still without a usable copy (one edition each), so their layer adds to the generous count "
              "before it. A period whose later routes have not run yet shows only the routes that have."), "",
             "| routes (cumulative) | " + " | ".join(f"{p} strict | {p} generous" for p in periods)
             + " | all strict | all generous |", "|---" * (2 * len(periods) + 3) + "|"]
    st_all, ge_all = set(), set()
    for name, st, ge in layers:
        st_all |= st
        ge_all |= ge
        cells = []
        for sub in [t[t.period == p] for p in periods] + [t]:
            for cop in (st_all, ge_all):
                n = sum(bool(e & cop) for e in sub.eds)
                cells.append(f"{n:,} ({n / len(sub):.1%})")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    n = t.period.value_counts()
    lines += ["", "Translations: " + ", ".join(f"{p} {n.get(p, 0):,}" for p in periods) + ".", ""]
    return "\n".join(lines)


def score() -> str:
    ts = pd.read_csv(TESTSET, dtype=str, keep_default_na=False)
    lines = ["# Finding more MK copies: pilot (D54)", "",
             (f"Test set: {', '.join(f'{k} {v}' for k, v in ts.set.value_counts().items())} "
              f"(`{TESTSET.relative_to(ROOT)}`). Usable = the copy judge's `same_edition` or `other_edition`."), ""]
    for f in sorted(D.glob("mk_find_*_judged_*.csv")):
        if "_all_" in f.name:          # the full runs (set `missing`): counted by recount(), not the test set
            continue
        j = pd.read_csv(f, dtype=str, keep_default_na=False)
        if j.empty:
            continue
        j = j.merge(ts[["edition_cluster", "tp_title", "tp_year", "tp_gid"]], on="edition_cluster", how="left")
        u = j[j.model_verdict.isin(USABLE)]
        lines += [f"## `{f.name}`", "", "| set | searched | with candidates | usable (any tier) | tier 1 | tier 2 | tier 3 |",
                  "|---|---|---|---|---|---|---|"]
        searched = set(j.edition_cluster) | none_of(f)
        for st in ("tpdp_miss", "ninecat", "notfound"):
            ids = set(ts[ts.set == st].edition_cluster) & searched
            n = len(ids)
            c = j[j.edition_cluster.isin(ids)].edition_cluster.nunique()
            uu = u[u.edition_cluster.isin(ids)].sort_values("tier").drop_duplicates("edition_cluster")
            lines.append(f"| {st} | {n} | {c} | {len(uu)} ({len(uu) / max(n, 1):.0%}) | "
                         + " | ".join(str((uu.tier == str(k)).sum()) for k in (1, 2, 3)) + " |")
        tp = u[u.edition_cluster.isin(set(ts[ts.set == "tpdp_miss"].edition_cluster))].copy()
        if len(tp):
            tp["right"] = [(g == c) or (_sim(a, b) >= 0.5 and abs((year_of(y) or 0) - (year_of(z) or -99)) <= 2)
                           for g, c, a, b, y, z in zip(tp.gid, tp.tp_gid, tp.cand_title, tp.tp_title,
                                                       tp.cand_year, tp.tp_year)]
            best = tp.sort_values(["right", "tier"], ascending=[False, True]).drop_duplicates("edition_cluster")
            lines += ["", (f"tpdp_miss, against David's copy: {int(best.right.sum())} of {len(best)} editions with "
                           f"a usable find match his book (same volume, or title stems ≥ 50% and year ±2); "
                           f"{len(best) - int(best.right.sum())} do not (read them: another edition or a mistake).")]
        oi = u.drop_duplicates("edition_cluster").owner_ids
        own = oi.str.extract(r"^(\w+):")[0].fillna(oi.where(oi != "", "none"))
        lines += ["", "Library owning Google's scan (usable finds): "
                  + ", ".join(f"{k} {v}" for k, v in own.value_counts().items()), ""]
    idf = sorted(D.glob("mk_find_ident_v1_*.csv"))
    for f in idf:
        x = pd.read_csv(f, dtype=str, keep_default_na=False)
        lines += [f"Identification `{f.name}`: {len(x)} rows; recognized "
                  + ", ".join(f"{k} {v}" for k, v in x.recognized.value_counts().items()), ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--testset", action="store_true")
    ap.add_argument("--sets", default="tpdp_miss",
                    help="comma-separated test sets (tpdp_miss, ninecat, notfound), or `missing`: the full run")
    ap.add_argument("--identify", action="store_true")
    ap.add_argument("--model", help="model for --identify")
    ap.add_argument("--gbooks", action="store_true")
    ap.add_argument("--ident", help="with --gbooks / --libs: add this model's identification (search strings, names)")
    ap.add_argument("--libs", action="store_true", help="ÖNB and swisscovery catalogues (resolver.lib_search)")
    ap.add_argument("--budget", type=float, default=5.0, help="with --identify: stop at this cost (USD)")
    ap.add_argument("--hathi", action="store_true", help="HathiTrust, offline from the HathiFiles extract")
    ap.add_argument("--workers", type=int, default=4, help="with --libs: editions searched in parallel")
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--recount", action="store_true", help="coverage of all searched MK translations, by period, after the "
                    "full runs -> reports/mk_find_full.md")
    a = ap.parse_args()
    if a.testset:
        build_testset()
    todo = pd.DataFrame()
    if a.identify or a.gbooks or a.libs or a.hathi:
        if a.sets == "missing":
            todo = population()
            log(f"set missing: {len(todo)} editions (one per translation without a usable copy)")
        else:
            ts = pd.read_csv(TESTSET, dtype=str, keep_default_na=False)
            todo = ts[ts.set.isin(a.sets.split(","))].drop_duplicates("edition_cluster")
    if a.identify:
        identify(a, todo)
    if a.gbooks:
        run_gbooks(a, todo)
    if a.libs:
        run_libs(a, todo, list(ls.LIBS))
    if a.hathi:
        if not hf.extract_path().exists():
            raise SystemExit(f"{hf.OUT.name} missing: run resolver.hathifiles on the downloaded HathiFile first")
        run_libs(a, todo, ["hathi"], "hathi")
    if a.score:
        REPORT.write_text(score() + "\n", encoding="utf-8")
        log(f"written {REPORT.relative_to(ROOT)}")
    if a.recount:
        RECOUNT.write_text(recount(), encoding="utf-8")
        log(f"written {RECOUNT.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
