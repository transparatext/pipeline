"""Places of printing → normalized place → territory and confession in the year of printing (VARIABLES.md §A).
$0, no network, no model calls.

    uv run python -m pipeline.places            # → data/interim/places_vd17.csv, places_vd18.csv + coverage report

Reference tables (curated by hand; edit them, not this code):
    data/places.csv               one row per place: id, name, coordinates (approximate), country today, spellings
    data/place_territories.csv    one row per place × period: territory, confession of the place's church order
                                  (`confession`), the ruler's (`ruler_confession`); codes L Lutheran, R Reformed,
                                  C Catholic, M mixed / parity / legal equality, A Anglican, O Orthodox, I Islam
Both were drafted by Claude on 2026-12-10 from general historical knowledge and are marked unchecked; checking them
(and linking places to GeoNames / the World Historical Gazetteer, PUBLIC.md S1) is open.

How a catalogue place is read (`parse`, `how`):
    `place`          a spelling in the table ("Franckfurth am Mayn", "A Berlin", "Lipsiae")
    `real_place`     a false imprint with the real place given ("London [i.e. Leipzig]"): the real place is used
    `fictitious`     VD17 "fingiert" with no real place: none is used
    `frankfurt_leipzig`  "Frankfurt und Leipzig", a formula often used for books printed elsewhere: kept, flagged
    `country`        a country only ("[Deutschland]")
    `unknown`        not in the table (yet), or ambiguous ("Cölln": Köln or Cölln an der Spree; "Freyburg")
    `none`           no place ("s.l.", "Ort nicht ermittelbar", empty)
Several places ("Liegnitz | Leipzig", "Wien, Prag und Triest") give several ids; the first is the primary.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import pandas as pd

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
DATA = ROOT / "data"
INTERIM = DATA / "interim"
REPORT = ROOT / "reports" / "places.md"

NONE = re.compile(r"nicht ermittelbar|^\W*s\.\s?l\.?\W*$|^\W*o\.\s?o\.?\W*$|ohne ort|^\W*$", re.IGNORECASE)
COUNTRY = re.compile(r"^\W*(deutschland|germany|schweiz|österreich|frankreich|niederlande|mecklenburg|schlesien|"
                     r"sachsen|thüringen|böhmen|holland|england)\W*\??\W*$", re.IGNORECASE)
REAL = re.compile(r"\b(?:i\.\s?e\.|d\.\s?i\.|das ist|vielmehr|eigentl(?:ich|\.))\s+([^\]|]+)", re.IGNORECASE)
FRANKFURT_LEIPZIG = re.compile(r"^\W*fran[ck]+furt[h]?\W+(?:und|u\.|&|et)\W+leipzig\W*$", re.IGNORECASE)
LEAD = re.compile(r"^(?:à|a|in|zu|bey|bei|gedruckt\s+(?:zu|in))\s+", re.IGNORECASE)


def fold(s: str) -> str:
    s = s.replace("ſ", "s").replace("ͤ", "e").strip()
    s = re.sub(r"[\[\]?()]", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ,.;:").lower()
    return s


def _ascii(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def table() -> tuple[dict, dict, pd.DataFrame]:
    """(spelling → place id, place id → place row, territories)."""
    var, info = {}, {}
    with open(DATA / "places.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            info[r["place_id"]] = r
            for v in r["variants"].split("|"):
                for k in {fold(v), _ascii(fold(v))}:
                    if k:
                        var[k] = r["place_id"]
    T = pd.read_csv(DATA / "place_territories.csv", dtype={"from": int, "to": int}, keep_default_na=False)
    return var, info, T


def lookup(name: str) -> str | None:
    var = table()[0]
    k = fold(re.sub(r"\s*/\s*", ", ", re.sub(r"\s*\([^)]*\)", "", name)))     # "Köthen (Anhalt)", "Frankfurt/ Main"
    for cand in (k, _ascii(k), LEAD.sub("", k), _ascii(LEAD.sub("", k))):
        if cand in var:
            return var[cand]
    return None


def parse(raw: str) -> tuple[list[str], str]:
    """(place ids, how) of one catalogue place field; see the module docstring."""
    raw = str(raw or "").strip()
    if not raw or raw.lower() == "nan" or NONE.search(raw):
        return [], "none"
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    if any(re.match(r"^fingiert\??$", p, re.IGNORECASE) for p in parts):           # VD17: false imprint
        return [], "fictitious"                            # a place named beside it is the fake one
    m = REAL.search(raw)
    if m:
        ids, _ = parse(m.group(1))
        return (ids, "real_place") if ids else ([], "unknown")
    if len(parts) == 1 and FRANKFURT_LEIPZIG.search(parts[0]):
        return [lookup("Frankfurt am Main"), lookup("Leipzig")], "frankfurt_leipzig"
    ids: list[str] = []
    for p in parts:
        if COUNTRY.search(p):
            continue
        pid = lookup(p)
        if pid is None:                                    # "Wien, Prag und Triest", "Hambourg Et Brunswick"
            for q in re.split(r"\s*(?:,|\bund\b|\bu\.|&|\bet\b|\band\b)\s*", p, flags=re.IGNORECASE):
                if q and (x := lookup(q)):
                    ids.append(x)
            continue
        ids.append(pid)
    ids = list(dict.fromkeys(i for i in ids if i))
    if ids:
        return ids, "place"
    if all(COUNTRY.search(p) for p in parts):
        return [], "country"
    return [], "unknown"


def territory(place_id: str, year: int | None) -> dict:
    """The territory row for a place in a year ({} if the year is outside the table's periods)."""
    if not place_id or year is None:
        return {}
    T = table()[2]
    t = T[(T.place_id == place_id) & (T["from"] <= year) & (year <= T["to"])]
    if len(t) > 1:                                         # a boundary year: the later period
        t = t.sort_values("from").tail(1)
    return {} if t.empty else t.iloc[0][["territory", "confession", "ruler_confession", "note"]].to_dict()


def records(corpus: str) -> pd.DataFrame:
    v = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, keep_default_na=False,
                    usecols=["record_id", "source", "place", "year"])
    v = v[v.source == corpus.upper()]
    info = table()[1]
    rows = []
    for r in v.itertuples():
        ids, how = parse(r.place)
        y = int(r.year) if str(r.year).isdigit() else None
        t = territory(ids[0], y) if ids else {}
        rows.append({"record_id": r.record_id, "place_raw": r.place, "how": how, "place_ids": " ".join(ids),
                     "place": info[ids[0]]["name"] if ids else "", "year": y or "",
                     "territory": t.get("territory", ""), "confession": t.get("confession", ""),
                     "ruler_confession": t.get("ruler_confession", "")})
    return pd.DataFrame(rows)


def main() -> None:
    print("places: catalogue place → place → territory; $0 (no model calls)")
    lines = ["# Places of printing (`pipeline/places.py`)", "",
             ("Reference tables `data/places.csv` and `data/place_territories.csv` (drafted 2026-12-10, **unchecked**). "
              "`how`: see the module docstring."), ""]
    for corpus in ("vd18", "vd17"):
        P = records(corpus)
        P.to_csv(INTERIM / f"places_{corpus}.csv", index=False)
        sets = INTERIM / "tp_texts" / f"{corpus}_sets.csv"
        have = set(pd.read_csv(sets, usecols=["record_id"]).record_id) if sets.exists() else set()
        lines += [f"## {corpus.upper()}", "", "| how | records | with a paratext-set |", "|---|---|---|"]
        for how, n in P.how.value_counts().items():
            lines.append(f"| {how} | {n} | {P[(P.how == how) & P.record_id.isin(have)].shape[0]} |")
        placed = P[P.place_ids != ""]
        lines += ["", (f"Placed: {len(placed)} of {len(P)} ({len(placed) / max(len(P), 1):.0%}); with a territory for "
                       f"the year: {(placed.territory != '').sum()}."), "",
                  "Most frequent unknown places: " + "; ".join(
                      f"{k} ({n})" for k, n in P[P.how == "unknown"].place_raw.value_counts().head(25).items()), ""]
        print(f"  {corpus}: {len(placed)}/{len(P)} placed → data/interim/places_{corpus}.csv")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  → {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
