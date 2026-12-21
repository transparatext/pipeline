"""Stage 1 (ingest), VD side: VD17 + VD18 exports -> one record table in a common schema,
plus a link table for records that are probably the same edition.

Nothing is merged or deleted: every source row becomes exactly one record, and `record_links.csv`
says which records belong together, how we know, and how sure we are.

    uv run python pipeline/ingest_vd.py

Outputs (regenerable; documented in data/README.md):
    data/interim/records_vd.csv
    data/interim/record_links_vd.csv

Note: the `PPN` columns of the two exports come from different numbering systems (the 39 PPNs
the files share point to unrelated books), so PPNs are never compared across sources.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from pathlib import Path

import pandas as pd

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
RAW = ROOT / "data" / "raw"
OUT_RECORDS = ROOT / "data" / "interim" / "records_vd.csv"
OUT_LINKS = ROOT / "data" / "interim" / "record_links_vd.csv"

YEAR_MIN, YEAR_MAX = 1450, 1860   # plausible printing years for this corpus
TITLE_SIM_SAME = 0.92             # cross-source: probable same edition
TITLE_SIM_POSSIBLE = 0.80         # cross-source: possible, for review

COLUMNS = [
    "record_id", "source", "source_row", "source_ppn", "vd_number", "record_type", "parent_ppn",
    "volume", "title", "authors", "contributors", "place", "publisher", "year", "year_raw",
    "year_flag", "lang", "orig_lang", "genre_terms", "pages", "n_copies", "libraries",
    "digitized_urls", "title_key", "work_cluster",
]


# ---------------------------------------------------------------- normalization

def title_key(title: str) -> str:
    """Matching key for titles: lower case, ſ -> s, umlaut spellings unified, letters only.

    Unifies the commonest variant spellings of the period (ae/ä, ue/ü, oe/ö, ß/ss, th/t, y/i,
    c/k/z before vowels is left alone) so that "Uebersetzung" and "Übersetzung" match.
    """
    t = unicodedata.normalize("NFC", str(title or "")).lower()
    t = t.replace("ſ", "s").replace("ß", "ss")
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("å", "a")):
        t = t.replace(a, b)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("th", "t").replace("y", "i")
    return re.sub(r"[^a-z]", "", t)


def parse_year(raw) -> tuple[int | None, str]:
    """Return (year, flag). Flags: '' ok, 'missing', 'anno_lucis' (Masonic year = AD + 4000),
    'implausible'."""
    s = "" if pd.isna(raw) else str(raw).strip()
    m = re.search(r"\d{4}", s)
    if not m:
        return None, "missing"
    y = int(m.group())
    if YEAR_MIN <= y <= YEAR_MAX:
        return y, ""
    if 5450 <= y <= 5860:
        return y - 4000, "anno_lucis"
    return None, "implausible"


def clean(v) -> str:
    return "" if pd.isna(v) else str(v).strip()


def split_list(v) -> str:
    """Normalize the exports' list separators ('|' in VD17, '; ' in VD18) to ' | '."""
    parts = re.split(r"\s*[|;]\s*", clean(v))
    return " | ".join(p for p in parts if p)


# ---------------------------------------------------------------- ingest

def ingest_vd17(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, dtype=str)
    rows = []
    for i, r in df.iterrows():
        year, flag = parse_year(r["Jahr"])
        kind = {"Monographie": "monograph", "Teilband": "volume",
                "Teilband mit eigenem Titel": "volume"}.get(clean(r["Erscheinungsweise"]), "other")
        rows.append({
            "record_id": f"vd17:{clean(r['VDN'])}", "source": "VD17", "source_row": i + 2,
            "source_ppn": clean(r["PPN"]), "vd_number": clean(r["VDN"]), "record_type": kind,
            "parent_ppn": clean(r["PPN_Gesamtaufnahme"]), "volume": clean(r["Band"]),
            "title": clean(r["Titel"]), "authors": split_list(r["VerfasserInnen"]),
            "contributors": split_list(r["Beteiligte"]), "place": split_list(r["Orte"]),
            "publisher": split_list(r["DruckerInnen_VerlegerInnen"]),
            "year": year, "year_raw": clean(r["Jahr"]), "year_flag": flag,
            "lang": split_list(r["Sprachen"]), "orig_lang": split_list(r["Originalsprachen"]),
            "genre_terms": split_list(r["Gattungsbegriffe"]), "pages": clean(r["Seiten"]),
            "n_copies": clean(r["Anzahl_Exemplare"]), "libraries": split_list(r["Bibliotheken"]),
            "digitized_urls": split_list(r["Digitalisate"]),
        })
    out = pd.DataFrame(rows)
    # VDN is not quite unique (3 repeats in the export): disambiguate, keep both rows.
    dup = out["record_id"].duplicated(keep=False)
    out.loc[dup, "record_id"] = out.loc[dup, "record_id"] + "#" + out.loc[dup, "source_ppn"]
    return out


def ingest_vd18(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, dtype=str)
    rows = []
    for i, r in df.iterrows():
        year, flag = parse_year(r["Jahr"])
        vdn = clean(r["VD18-Nummer"]).removeprefix("VD18").strip()
        status = clean(r["Status"])
        rows.append({
            "record_id": f"vd18:{clean(r['PPN'])}", "source": "VD18", "source_row": i + 2,
            "source_ppn": clean(r["PPN"]), "vd_number": vdn,
            # Acv: multi-part record (to verify against K10plus); Aav/Aavs: single record.
            "record_type": "multipart" if status == "Acv" else "monograph",
            "parent_ppn": "", "volume": "", "title": clean(r["Titel"]),
            "authors": split_list(r["Verfasser"]), "contributors": "",
            "place": split_list(r["Ort"]), "publisher": "",
            "year": year, "year_raw": clean(r["Jahr"]), "year_flag": flag,
            "lang": split_list(r["Sprache"]), "orig_lang": split_list(r["Originalsprache"]),
            "genre_terms": "", "pages": "", "n_copies": "", "libraries": "", "digitized_urls": "",
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- linking

def place_key(place: str) -> str:
    return title_key(place.split("|")[0]) if place else ""


def link(records: pd.DataFrame) -> pd.DataFrame:
    links = []

    # 1. Same VD18 number on two records: same edition (duplicate catalogue records).
    vd18 = records[(records.source == "VD18") & (records.vd_number != "")]
    for vdn, g in vd18.groupby("vd_number"):
        ids = list(g.record_id)
        for other in ids[1:]:
            links.append({"record_a": ids[0], "record_b": other, "relation": "same_edition",
                          "method": "same_vd18_number", "score": 1.0, "needs_review": 0})

    # 2. VD17 <-> VD18 where their years overlap: same title (fuzzy), year within 1, place agrees.
    a = records[(records.source == "VD17") & (records.year >= 1690)]
    b = records[(records.source == "VD18") & (records.year <= 1712)]
    for _, ra in a.iterrows():
        cand = b[(b.year - ra.year).abs() <= 1]
        for _, rb in cand.iterrows():
            ka, kb = ra.title_key[:80], rb.title_key[:80]
            if not ka or not kb:
                continue
            sim = difflib.SequenceMatcher(None, ka, kb, autojunk=False).ratio()
            if sim < TITLE_SIM_POSSIBLE:
                continue
            pa, pb = place_key(ra.place), place_key(rb.place)
            place_ok = bool(pa and pb and (pa in pb or pb in pa))
            same = sim >= TITLE_SIM_SAME and ra.year == rb.year and place_ok
            links.append({"record_a": ra.record_id, "record_b": rb.record_id,
                          "relation": "same_edition" if same else "possible_same_edition",
                          "method": f"title_sim={sim:.2f};year_diff={abs(ra.year - rb.year)};"
                                    f"place_agrees={int(place_ok)}",
                          "score": round(sim, 3), "needs_review": int(not same)})

    # 3. Within each source: same title (fuzzy) in the same year = issue variant or reprint
    #    (VD catalogues each separately, so these are related editions, not duplicate records).
    #    Same place -> probable variant/issue; different place -> probable reprint (Nachdruck).
    for src in ("VD17", "VD18"):
        x = records[(records.source == src) & records.year.notna() & (records.title_key != "")]
        for _, g in x.groupby("year"):
            rows = list(g.itertuples())
            for j, rb in enumerate(rows):
                for ra in rows[:j]:
                    ka, kb = ra.title_key[:80], rb.title_key[:80]
                    if abs(len(ka) - len(kb)) > 20 or ka[:6] != kb[:6]:
                        continue
                    sim = difflib.SequenceMatcher(None, ka, kb, autojunk=False).ratio()
                    if sim < 0.9:
                        continue
                    pa, pb = place_key(ra.place), place_key(rb.place)
                    same_place = bool(pa and pb and (pa in pb or pb in pa))
                    links.append({"record_a": ra.record_id, "record_b": rb.record_id,
                                  "relation": "variant_or_issue" if same_place else "variant_or_reprint",
                                  "method": f"same_year;title_sim={sim:.2f};place_agrees={int(same_place)}",
                                  "score": round(sim, 3), "needs_review": 0})

    # 4. Same title in different years = possible later edition (D21's second pass).
    #    Exact match on the first 60 key characters; short, generic titles skipped.
    x = records[records.year.notna() & (records.title_key.str.len() >= 25)].copy()
    x["k60"] = x.title_key.str[:60]
    for _, g in x.groupby("k60"):
        if g.year.nunique() < 2 or len(g) > 30:
            continue
        rows = list(g.sort_values("year").itertuples())
        for j, rb in enumerate(rows):
            for ra in rows[:j]:
                if ra.year != rb.year:
                    links.append({"record_a": ra.record_id, "record_b": rb.record_id,
                                  "relation": "possible_other_edition",
                                  "method": "title_prefix60_exact;"
                                            f"years={ra.year}-{rb.year}",
                                  "score": 1.0, "needs_review": 0})

    return pd.DataFrame(links, columns=["record_a", "record_b", "relation", "method",
                                        "score", "needs_review"])


def work_clusters(records: pd.DataFrame, links: pd.DataFrame) -> pd.Series:
    """Connected components over the confident links (everything except needs_review=1):
    one `work_cluster` id per group of records that are editions/issues/copies of one work."""
    parent = {r: r for r in records.record_id}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for l in links[links.needs_review == 0].itertuples():
        ra, rb = find(l.record_a), find(l.record_b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return records.record_id.map(lambda r: "w:" + find(r))


def main() -> None:
    records = pd.concat([ingest_vd17(RAW / "VD17_translations.xlsx"),
                         ingest_vd18(RAW / "VD18_translations.xlsx")], ignore_index=True)
    records["title_key"] = records["title"].map(title_key)
    records["year"] = records["year"].astype("Int64")
    links = link(records)
    records["work_cluster"] = work_clusters(records, links)
    records = records[COLUMNS]

    OUT_RECORDS.parent.mkdir(parents=True, exist_ok=True)
    records.to_csv(OUT_RECORDS, index=False, lineterminator="\n")
    links.to_csv(OUT_LINKS, index=False, lineterminator="\n")

    print(f"records: {len(records)} "
          f"({(records.source == 'VD17').sum()} VD17, {(records.source == 'VD18').sum()} VD18)")
    print("year flags:", records.year_flag.replace("", "ok").value_counts().to_dict())
    print("links:", links.relation.value_counts().to_dict())
    sizes = records.work_cluster.value_counts()
    print(f"work clusters: {len(sizes)} (from {len(records)} records); "
          f"{(sizes > 1).sum()} with >1 record; largest {sizes.iloc[0]}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
