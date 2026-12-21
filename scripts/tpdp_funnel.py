"""M1 copy funnel for the 473 TPDP translations: which items are linked to a fetchable scan, where, and why not.

    uv run python -m scripts.tpdp_funnel
Inputs (data/interim/, all from earlier resolver runs): tpdp_vd18_match, tpdp_resolve + tpdp_copies (VD18 route),
tpdp_k10_search + tpdp_k10_copies (K10plus title route), tpdp_ia, tpdp_hathi, tpdp_gbooks (fallbacks, D25),
tpdp_survey_copies (existing OCR found). Outputs: data/interim/tpdp_funnel.csv (one row per item),
reports/tpdp_copies_report.md.

Best copy per item, in the fallback order of D25 (within a tier, the right volume of a multi-volume work, D58): library copy with existing OCR > other reachable library copy
> MDZ via Internet Archive > HathiTrust full view > Google Books full view. Halle/Jena copies are found but not
harvestable (anti-bot challenge) and count as `blocked` unless something better exists.
"""
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
I = ROOT / "data" / "interim"
OCR_PROVIDERS = {"BSB München (MDZ)", "SBB Berlin"}          # existing OCR (survey: MDZ 24/24, SBB 5/6)
BLOCKED = {"ULB Halle", "ThULB Jena"}
NOT_FREE = {"De Gruyter (licensed)"}
TIERS = ["library_ocr", "library", "ia_mdz", "ia_other", "hathi", "google", "blocked", "none"]


def read(name: str) -> pd.DataFrame:
    p = I / name
    return pd.read_csv(p, dtype=str).fillna("") if p.exists() else pd.DataFrame()


def tier(provider: str, free: str) -> str:
    if provider in BLOCKED:
        return "blocked"
    if provider in NOT_FREE or free == "False":
        return ""
    return "library_ocr" if provider in OCR_PROVIDERS else "library"


def main() -> None:
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db[db["TP ID (new)"].notna()].rename(columns={"TP ID (new)": "tp_id", "Year (of translation)": "year"})
    m = read("tpdp_vd18_match.csv")
    db = db.merge(m[["tp_id", "match", "vd18_record"]], on="tp_id", how="left")
    vd = db.set_index("tp_id").vd18_record.where(db.set_index("tp_id").match.isin(["probable", "possible"]), "")

    # candidate copies per item: (tier, provider, url, route)
    cands: dict[str, list[tuple]] = {t: [] for t in db.tp_id}
    rec2tp: dict[str, list[str]] = {}
    for tp, rid in vd.items():
        if rid:
            rec2tp.setdefault(rid, []).append(tp)
    for c in read("tpdp_copies.csv").itertuples():
        for tp in rec2tp.get(c.record_id, []):
            if t := tier(c.provider, c.free):
                cands[tp].append((t, c.provider, c.url, "vd18"))
    k10 = read("tpdp_k10_search.csv")
    for c in read("tpdp_k10_copies.csv").itertuples():
        if c.tp_id in cands and (t := tier(c.provider, c.free)):
            cands[c.tp_id].append((t, c.provider, c.url, "k10plus_title"))
    for c in read("tpdp_ia.csv").itertuples():
        if c.status == "probable":
            for tp in rec2tp.get(c.record_id, []):
                cands[tp].append(("ia_mdz" if c.ia_identifier.endswith("bsb") else "ia_other", "Internet Archive",
                                  f"https://archive.org/details/{c.ia_identifier}", "ia"))
    for c in read("tpdp_ia_tp.csv").itertuples():      # IA searched by TPDP title (record_id = TPDP id)
        if c.record_id in cands and c.status == "probable":
            cands[c.record_id].append(("ia_mdz" if c.ia_identifier.endswith("bsb") else "ia_other", "Internet Archive",
                                       f"https://archive.org/details/{c.ia_identifier}", "ia_tpdp"))
    for c in read("tpdp_hathi.csv").itertuples():
        if c.full_view not in ("", "0"):
            for tp in rec2tp.get(c.record_id, []):
                cands[tp].append(("hathi", "HathiTrust", c.examples, "hathi"))
    for c in read("tpdp_gbooks.csv").itertuples():
        if c.status == "probable" and c.viewability == "ALL_PAGES":
            for tp in rec2tp.get(c.record_id, []):
                cands[tp].append(("google", "Google Books", c.link, "google_api"))
    for c in read("tpdp_gbooks_tp.csv").itertuples():   # searched by TPDP title/author (no catalogue record)
        if c.record_id in cands and c.status == "probable" and c.viewability == "ALL_PAGES":
            cands[c.record_id].append(("google", "Google Books", c.link, "google_api_tpdp"))

    surveyed = read("tpdp_survey_copies.csv")
    ocr_ok = set(surveyed[surveyed.has_ocr == "True"].url) if len(surveyed) else set()

    # a multi-volume work: within a tier, the volume printed in the item's year, else the first (D58); before
    # 2026-12-09 the order within a tier was a set's (arbitrary): 1772_002 got volume 10,1 instead of 7,1
    from resolver.volumes import rank, volume_years
    vyears = volume_years()
    vol = {}
    for f in ("tpdp_copies.csv", "tpdp_k10_copies.csv"):
        for c in read(f).itertuples():
            if getattr(c, "volume", ""):
                vol[c.url] = (c.volume, vyears.get(c.k10plus_ppn))

    def vkey(url: str, year) -> tuple:
        v, vy = vol.get(url, ("", None))
        y = pd.to_numeric(year, errors="coerce")
        return rank(v, vy, int(y) if pd.notna(y) else None)

    rows = []
    for t in db.itertuples():
        cs = sorted(dict.fromkeys(cands[t.tp_id]), key=lambda c: (TIERS.index(c[0]), vkey(c[2], t.year)))
        best = cs[0] if cs else ("none", "", "", "")
        # which volume rule decided (D58); several volumes of the item's year cannot be told apart by catalogue data
        same = [c for c in cs if c[0] == best[0] and vol.get(c[2])]
        vkeys = {vol[c[2]][0]: vkey(c[2], t.year) for c in same}
        how = ("" if len(vkeys) < 2 else
               "ambiguous_year" if sum(k[0] == 0 for k in vkeys.values()) > 1 else
               ["year", "first", "near_year", "lowest", "unlabelled"][vkey(best[2], t.year)[0]])
        link = str(t.Link) if str(t.Link) != "nan" else ""
        k = k10[k10.tp_id == t.tp_id]
        rows.append({
            "tp_id": t.tp_id, "preface": t.Preface, "year": t.year,
            "route": ("vd18" if vd.get(t.tp_id) else
                      "k10plus_title" if len(k) and k.iloc[0].status in ("probable", "possible") else "none"),
            "vd18_match": t.match, "k10_status": k.iloc[0].status if len(k) else "",
            "best_tier": best[0], "best_provider": best[1], "best_url": best[2], "best_route": best[3],
            "best_volume": vol.get(best[2], ("", None))[0], "volume_choice": how,
            "ocr_confirmed": best[2] in ocr_ok,
            "n_candidates": len(cs), "providers": " | ".join(dict.fromkeys(c[1] for c in cs)),
            "tpdp_link_host": link.split("/")[2] if link.count("/") >= 2 else "",
            "tpdp_link": link})
    f = pd.DataFrame(rows)
    f.to_csv(I / "tpdp_funnel.csv", index=False, lineterminator="\n")
    report(f)
    print(f.best_tier.value_counts().to_dict())


def md(df: pd.DataFrame) -> str:
    """Markdown table without the tabulate dependency."""
    cols = [df.index.name or ""] + [str(c) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join([str(i)] + [str(v) for v in r]) + " |" for i, r in zip(df.index, df.values)]
    return "\n".join(out)


def report(f: pd.DataFrame) -> None:
    n = len(f)
    pre = f[f.preface.astype(str) == "1"]
    tiers = pd.DataFrame({"all 473": f.best_tier.value_counts(), "Preface = 1": pre.best_tier.value_counts()}
                         ).reindex(TIERS).fillna(0).astype(int)
    found = f.best_tier.isin(TIERS[:6])
    by_route = pd.crosstab(f.route, f.best_tier).reindex(columns=TIERS, fill_value=0)
    prov = f[found].best_provider.value_counts()
    none = f[f.best_tier == "none"]
    lines = [
        "# M1: copies for the 473 TPDP translations",
        "",
        f"_Built by `scripts/tpdp_funnel.py` from the resolver outputs in `data/interim/`; {n} items._",
        "",
        "Best copy per item in the fallback order of D25 (library with existing OCR > other library > MDZ via",
        "Internet Archive (`ia_mdz`) > other Internet Archive scans > HathiTrust > Google Books full view). `blocked` = only Halle/Jena copies found (anti-bot",
        "challenge). Google Books counts only where the API reports full view for a probable title/year match.",
        "",
        f"**Fetchable copy found: {found.sum()} of {n} ({found.mean():.0%}); "
        f"of the {len(pre)} with `Preface` = 1: {pre.best_tier.isin(TIERS[:6]).sum()} "
        f"({pre.best_tier.isin(TIERS[:6]).mean():.0%}).** Blocked only: {(f.best_tier == 'blocked').sum()}; "
        f"nothing: {(f.best_tier == 'none').sum()}.",
        "",
        "**Caveats.** Matches are automatic (title/author/year scores); precision was checked by eye on samples",
        "only (K10plus title search: 2 wrong of ~25 before the fixes; IA by TPDP title: 15 of 15 right; Google:",
        "9 of David's 13 known Google copies found). The copy may be another volume than the one David used",
        "(D21: first volume); `possible` K10plus matches count as found. Google Books ran out of daily quota before",
        "the last ~38 items (re-run tomorrow, cached). Items with `none` mostly still have David's own TPDP link,",
        "usually Google Books (table at the end): the copy exists, the pipeline just did not find it.",
        "",
        "## Best tier",
        "",
        md(tiers),
        "",
        "## By route (how the catalogue record was found)",
        "",
        "`vd18` = matched to the VD18 translations export; `k10plus_title` = found by title search in K10plus",
        "(other VD18 records, post-1800 editions); `none` = no catalogue record found.",
        "",
        md(by_route),
        "",
        "## Library of the best copy",
        "",
        md(prov.to_frame("items")),
        "",
        "## Items without a fetchable copy: where David's TPDP link points",
        "",
        md(none.tpdp_link_host.replace("", "(no link)").value_counts().to_frame("items")),
        "",
    ]
    (ROOT / "reports" / "tpdp_copies_report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
