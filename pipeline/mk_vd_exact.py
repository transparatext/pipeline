"""Exact MK ↔ VD links (issue #61): links that need no title matching, from evidence the copy search already holds.

    uv run python -m pipeline.mk_vd_exact          # -> data/interim/mk_vd_links_exact.csv, reports/mk_vd_overlap_exact.md

The title linker (`pipeline/mk_link_vd.py`, D34) found 6,773 MK records → 4,555 VD records, with ≈ 68% recall.
The MK copy search (`resolver.mk_k10_search`) searched only editions *without* such a link (18,333 editions, 1750–1830
first). Any exact link found among them is therefore a link the title linker missed. Evidence, strongest first:

- `vd18_number`: the K10plus record the search matched to the MK edition carries a VD18 number that is one of our VD
  translation records (`records_vd.vd_number`). Match status (probable / possible) is kept: a `possible` K10plus match
  is itself uncertain.
- `k10plus_ppn`: the matched K10plus record is a VD record (`records_vd.source_ppn`, `vd18_copies.k10plus_ppn`).
- `same_scan`: a copy of the MK edition and a copy of the VD record are the same scan (BSB number, PPN in a digital
  library URL, URN, DOI, or the same manifest).

A VD18 number that is *not* among our VD translation records (`vd18_not_translation`) means the book is in VD18 but our
VD translation filter (D18) did not take it: counted apart, never linked.

Output: data/interim/mk_vd_links_exact.csv (edition_cluster, translation_cluster, cat_year, rec_id, vd_record,
evidence, k10_status); reports/mk_vd_overlap_exact.md (the overlap re-measured, by period, and the share of the estimate's
"MK-only" translations that are VD books). $0, no network.
"""
from __future__ import annotations

import re
import time

import pandas as pd

from pipeline.llm import ROOT

D = ROOT / "data" / "interim"
OUT = D / "mk_vd_links_exact.csv"
REPORT = ROOT / "reports" / "mk_vd_overlap_exact.md"
CHECK = ROOT / "data" / "gold" / "todo" / "mk_vd_exact_check.csv"   # David's worksheet
MAX_SHARE = 4
PERIODS = [(0, 1749, "before 1750"), (1750, 1799, "1750–1799"), (1800, 1830, "1800–1830"), (1831, 1860, "1831–1860")]


def csv(name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(D / f"{name}.csv", dtype=str, keep_default_na=False, low_memory=False, **kw)


def scan_keys(url: str) -> set[str]:
    """Identifiers of the scan behind a copy URL (several per URL where it carries several)."""
    u = str(url or "").strip()
    keys = set()
    if m := re.search(r"bsb(\d{8})", u):
        keys.add(f"bsb:{m.group(1)}")
    for m in re.finditer(r"(?i)ppn[:_=/]?(\d{8,10}[\dx])", u):
        keys.add(f"ppn:{m.group(1).upper()}")
    if m := re.search(r"(?i)urn:nbn:[\w:./-]+", u):
        keys.add(m.group(0).lower().rstrip("."))
    if m := re.search(r"(?i)10\.\d{4,9}/[^\s?#]+", u):
        keys.add("doi:" + m.group(0).lower().rstrip("/"))
    if m := re.search(r"(?i)(?:\+|%2B)Z(\d+)", u):
        keys.add(f"onb:{m.group(1)}")
    if not keys and u.startswith("http"):
        keys.add(re.sub(r"^https?://", "", u).rstrip("/").lower())
    return keys


def vd_scans() -> dict[str, set[str]]:
    """scan key -> VD records with a copy at that scan."""
    out: dict[str, set[str]] = {}

    def add(rid: str, url: str) -> None:
        for k in scan_keys(url):
            out.setdefault(k, set()).add(rid)
    for r in csv("vd18_copies").itertuples():
        add(r.record_id, r.url)
    for r in csv("records_vd", usecols=["record_id", "digitized_urls"]).itertuples():
        for u in re.split(r"[\s|]+", r.digitized_urls):
            if u:
                add(r.record_id, u)
    for src in ("vd18_survey_books", "vd17_survey_books"):
        for r in csv(src).itertuples():
            add(r.record_id, r.manifest)
            add(r.record_id, r.url)
    # A key shared by many records is not a scan (a truncated identifier, a collection URL): drop it. Up to 4 records
    # can share a scan legitimately (several volumes or works bound in one digitized item).
    return {k: v for k, v in out.items() if len(v) <= MAX_SHARE}


def mk_scans(rec_to_ed: dict[str, str]) -> list[tuple[str, str]]:
    """(edition_cluster, copy URL) for every MK copy we know."""
    out = []
    for r in csv("mk_k10_copies_v1").itertuples():
        out.append((r.edition_cluster, r.url))
    for r in csv("mk_ia_copies_v1").itertuples():
        out.append((r.edition_cluster, r.copy_url))
        if r.bsb:
            out.append((r.edition_cluster, f"bsb{r.bsb}"))
    for r in csv("mk_copy_routes_copies_v1").itertuples():
        out.append((r.edition_cluster, r.url))
    for src in ("mk_survey_books", "mk_onb_survey_books"):
        for r in csv(src).itertuples():
            ed = rec_to_ed.get(r.record_id.removeprefix("mk:"))
            if ed:
                out += [(ed, r.manifest), (ed, r.url)]
    return out


def build() -> tuple[pd.DataFrame, dict]:
    dd = csv("mk_dedupe_v1", usecols=["rec_id", "cat_year", "edition_cluster", "translation_cluster"])
    rec_to_ed = dict(zip(dd.rec_id, dd.edition_cluster))
    s = csv("mk_k10_search_v1").drop_duplicates("edition_cluster")
    rv = csv("records_vd", usecols=["record_id", "vd_number", "source_ppn"])
    by_vd18 = dict(zip(rv[rv.record_id.str.startswith("vd18:")].vd_number, rv[rv.record_id.str.startswith("vd18:")]
                       .record_id))
    by_ppn = dict(zip(rv.source_ppn, rv.record_id))
    by_ppn |= {p: r for p, r in zip(csv("vd18_copies").k10plus_ppn, csv("vd18_copies").record_id) if p}

    links, stats = [], {"vd18_not_translation": set()}
    for r in s[s.status.isin(["probable", "possible"])].itertuples():
        if r.vd18:
            if r.vd18 in by_vd18:
                links.append((r.edition_cluster, by_vd18[r.vd18], "vd18_number", r.status))
            else:
                stats["vd18_not_translation"].add(r.edition_cluster)
        if r.k10plus_ppn in by_ppn:
            links.append((r.edition_cluster, by_ppn[r.k10plus_ppn], "k10plus_ppn", r.status))
    vs = vd_scans()
    for ed, url in mk_scans(rec_to_ed):
        for k in scan_keys(url):
            for vr in vs.get(k, ()):
                links.append((ed, vr, "same_scan", ""))
    L = pd.DataFrame(links, columns=["edition_cluster", "vd_record", "evidence", "k10_status"])
    L = (L.groupby(["edition_cluster", "vd_record"])
         .agg(evidence=("evidence", lambda x: " ".join(sorted(set(x)))),
              k10_status=("k10_status", lambda x: " ".join(sorted({v for v in x if v}))))
         .reset_index())
    first = dd.sort_values("cat_year").drop_duplicates("edition_cluster")
    L = L.merge(first[["edition_cluster", "translation_cluster", "cat_year", "rec_id"]], on="edition_cluster",
                how="left")
    return L, stats


def period(y: float) -> str:
    return next((n for lo, hi, n in PERIODS if lo <= y <= hi), "other")


def report(L: pd.DataFrame, stats: dict) -> str:
    dd = csv("mk_dedupe_v1", usecols=["rec_id", "cat_year", "edition_cluster", "translation_cluster"])
    dd["y"] = pd.to_numeric(dd.cat_year, errors="coerce")
    ty = dd.groupby("translation_cluster").y.min()
    old = csv("mk_vd_links_v1", usecols=["rec_id", "vd_record"])
    old_t = set(dd[dd.rec_id.isin(set(old.rec_id))].translation_cluster)
    s = csv("mk_k10_search_v1").drop_duplicates("edition_cluster")
    searched_t = set(dd[dd.edition_cluster.isin(set(s.edition_cluster))].translation_cluster)
    strong = L[L.evidence.str.contains("same_scan") | L.k10_status.str.contains("probable")]
    new_t, strong_t = set(L.translation_cluster) - old_t, set(strong.translation_cluster) - old_t
    from resolver import mk_find
    cov = mk_find.coverage()
    lines = [f"# VD × Messkatalog overlap, re-measured with exact links ({time.strftime('%Y-%m-%d')}, issue #61)", "",
             ("Exact links (`pipeline/mk_vd_exact.py`) among the MK editions the copy search treated as MK-only (no title "
             "link to a VD record, D34). Evidence: the matched K10plus record's VD18 number, the K10plus record itself "
             "being a VD record, or the same scan. *Strong* = a same-scan link or a `probable` K10plus match."), "",
             f"Links: {len(L):,} (edition ↔ VD record), for {L.edition_cluster.nunique():,} editions / "
             f"{L.translation_cluster.nunique():,} translations. By evidence: "
             + ", ".join(f"{k} {v:,}" for k, v in pd.Series(" ".join(L.evidence).split()).value_counts().items())
             + f". Strong: {strong.translation_cluster.nunique():,} translations.", "",
             (f"Matched K10plus records with a VD18 number that is **not** one of our VD translation records: "
             f"{len(stats['vd18_not_translation']):,} editions (in VD18, but not taken by our translation filter)."), "",
             ("| period | MK translations | linked by title (D34) | + exact links (all / strong) | share linked: before → "
             "after (strong) | of the searched 'MK-only': now VD (strong) | … of them with a copy found (generous) |"),
             "|---|---|---|---|---|---|---|"]
    for lo, hi, name in PERIODS[:3]:
        t = set(ty[(ty >= lo) & (ty <= hi)].index)
        if not t:
            continue
        o, n, st = t & old_t, (t & new_t), (t & strong_t)
        srch = t & searched_t
        cov_p = cov[cov.index.isin(st)]
        lines.append(f"| {name} | {len(t):,} | {len(o):,} | {len(n):,} / {len(st):,} | {len(o) / len(t):.1%} → "
                     f"{len(o | n) / len(t):.1%} ({len(o | st) / len(t):.1%}) | {len(n & srch):,} / {len(srch):,} "
                     f"({len(st & srch) / max(len(srch), 1):.1%}) | {int(cov_p.generous.sum()):,} |")
    lines += ["", (f"**Title linker recall, bounded:** it found {len(old_t):,} linked translations; the exact links add "
              f"{len(strong_t):,} strong ones it missed, so its recall is at most "
              f"{len(old_t) / (len(old_t) + len(strong_t)):.0%} (earlier estimate 68%; exact links only see books with "
              "a K10plus record or a scan, so true recall is lower still)."), "",
              ("**What it means for the estimate (`reports/preface_estimates.md`):** the 1750–1800 column is a VD part "
              "(all VD18 translations) plus an MK-only part (the searched MK translations × preface share × copies × "
              "recall). A searched translation with a strong exact link is a VD book and belongs to the VD part only. "
              "The last column is the number of such translations the MK-only part counted with a copy: the "
              "double count, before preface share and detector recall."), "",
              ("**Precision:** the kinds of evidence are not independent: a same-scan link often exists because the copy "
              "search found the copy through the same K10plus match. A first look at 15 random links (2026-12-09): 12–13 "
              "right (some a different edition of the same translation, which is right at the translation level); 2 "
              "doubtful (a K10plus match to another work by the same author: Priestley's *Early Opinions* ↔ "
              "*Corruptions*; a bare 'Briefe' ↔ *Briefe des Aristänet*). So ≈ 85–90%. `data/gold/todo/mk_vd_exact_check.csv` "
              "holds 40 random links for a hand check (column `ok`: y / n / edition).")]
    return "\n".join(lines) + "\n"


def main() -> None:
    L, stats = build()
    L.to_csv(OUT, index=False, lineterminator="\n")
    if not CHECK.exists():  # the hand-check sheet is written once, never overwritten
        dd = csv("mk_dedupe_v1", usecols=["rec_id", "title", "author_key", "translator_key", "place_norm"]).rename(
            columns={"title": "mk_title", "author_key": "mk_author", "translator_key": "mk_translator",
                     "place_norm": "mk_place"})
        rv = csv("records_vd", usecols=["record_id", "title", "authors", "year", "source_ppn"]).rename(
            columns={"record_id": "vd_record", "title": "vd_title", "authors": "vd_author", "year": "vd_year"})
        ks = csv("mk_k10_search_v1", usecols=["edition_cluster", "k10plus_ppn", "k10plus_title"]).drop_duplicates(
            "edition_cluster")
        c = (L.sample(40, random_state=61).merge(dd, on="rec_id").merge(rv, on="vd_record")
             .merge(ks, on="edition_cluster", how="left").fillna(""))
        opac = "https://kxp.k10plus.de/DB=2.1/PPNSET?PPN="
        c["vd_link"] = opac + c.source_ppn
        c["k10plus_link"] = [opac + p if p else "" for p in c.k10plus_ppn]
        c.insert(0, "n", range(1, len(c) + 1))
        c["ok"], c["note"] = "", ""
        c[["n", "cat_year", "mk_author", "mk_translator", "mk_title", "mk_place", "vd_year", "vd_author", "vd_title",
           "vd_link", "k10plus_title", "k10plus_link", "evidence", "k10_status", "edition_cluster", "rec_id",
           "vd_record", "ok", "note"]].to_csv(CHECK, index=False, lineterminator="\n")
    r = report(L, stats)
    REPORT.write_text(r, encoding="utf-8")
    print(r)
    print(f"written {OUT.relative_to(ROOT)} and {REPORT.relative_to(ROOT)}; $0 (no model calls)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
