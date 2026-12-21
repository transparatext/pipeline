"""Prototype v3 data: the people and imprint of a record (K10plus), each paratext's printed heading, and the
translation-routes map (all VD18 sets). Throwaway like the rest of `public/prototype`; $0, no model calls.

People: K10plus MARC 100 / 700 (name, life dates, GND, relator code). K10plus rarely codes a translator as `trl`;
the translator is the catalogued person whose surname is in the statement of responsibility, else the name the
statement gives after "von" (no GND then), else "not named". Every value says how it is known.

Map: one row per VD18 paratext-set: year, source language, place of publication (catalogue place mapped through
`places.csv`, a hand-made gazetteer of ≈ 135 printing places with approximate coordinates and spelling variants; false
imprints "London i.e. Leipzig" go to the real place). A source language stands for a country of origin only as a
proxy (the original's own imprint is VARIABLES.md §B, not yet collected); Latin, Greek and Hebrew have no country and
are drawn from stand-ins (Rome, Athens, Jerusalem), dashed. Land outline: Natural Earth 1:50m land (public domain).
"""
from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from pipeline import persons, places
from resolver import net
from resolver.k10plus import NS, sru
from resolver.survey import CACHE

HERE = Path(__file__).resolve().parent
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
LAND_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_land.geojson"
LAND = CACHE / "public_proto" / "ne_50m_land.geojson"

LANGS = {  # code: (name, origin stand-in, lat, lon, learned = no country)
    "fre": ("French", "Paris", 48.857, 2.352, False), "eng": ("English", "London", 51.507, -0.128, False),
    "ita": ("Italian", "Florence", 43.770, 11.256, False), "dut": ("Dutch", "Amsterdam", 52.370, 4.895, False),
    "dan": ("Danish", "Copenhagen", 55.676, 12.568, False), "swe": ("Swedish", "Stockholm", 59.329, 18.069, False),
    "spa": ("Spanish", "Madrid", 40.417, -3.704, False), "rus": ("Russian", "St Petersburg", 59.934, 30.336, False),
    "por": ("Portuguese", "Lisbon", 38.722, -9.139, False), "pol": ("Polish", "Warsaw", 52.230, 21.012, False),
    "cze": ("Czech", "Prague", 50.075, 14.437, False), "lat": ("Latin", "Rome", 41.903, 12.496, True),
    "grc": ("Greek", "Athens", 37.984, 23.728, True), "gre": ("Greek", "Athens", 37.984, 23.728, True),
    "heb": ("Hebrew", "Jerusalem", 31.778, 35.235, True),
}
# map frame: lon −11…37, lat 29.5…62; equirectangular scaled by cos 48° (shapes right enough for Europe)
LON0, LON1, LAT0, LAT1, W = -11.0, 37.0, 29.5, 62.0, 1000.0
KX = math.cos(math.radians(48))
H = W * (LAT1 - LAT0) / ((LON1 - LON0) * KX)


def xy(lat: float, lon: float) -> tuple[float, float]:
    return (round((lon - LON0) / (LON1 - LON0) * W, 1), round((LAT1 - lat) / (LAT1 - LAT0) * H, 1))


# ---------------------------------------------------------------- people (K10plus, GND)

_GND: dict | None = None


def gnd_facts() -> dict:
    """GND facts per GND number, if `pipeline.persons gnd` has run (data/interim/persons_gnd.csv); else {}."""
    global _GND
    if _GND is None:
        f = ROOT / "data" / "interim" / "persons_gnd.csv"
        _GND = {}
        if f.exists():
            g = pd.read_csv(f, dtype=str).fillna("")
            _GND = {r.gnd: {k: r[k] for k in ("gender", "birth_place", "death_place", "occupations", "nobility",
                                               "academic_degree", "country", "wikidata", "places_of_activity")}
                    for _, r in g.iterrows() if r.found in ("True", "1")}
    return _GND


def agents(ppns: list[str]) -> dict:
    """Authors, translator(s), other persons, publisher, place, languages of a record (`pipeline.persons`: the
    fullest of its K10plus records; the translator by the order of evidence there), with GND facts where fetched."""
    x = ET.fromstring(sru(" or ".join(f"pica.ppn={p}" for p in ppns), len(ppns)))
    rec = persons.best(x.findall(".//m:record", NS))
    if rec is None:
        return {}
    d = persons.from_record(rec)
    g = gnd_facts()
    for p in d["authors"] + d["translators"] + d["others"]:
        p["role"], p["role_label"] = p.pop("relator", ""), p.pop("relator_label", "")
        p["g"] = g.get(p.get("gnd") or "", None)
    d.pop("persons")
    d["translator_how_code"] = d["translator_how"]
    d["translator_how"] = persons.HOW_LABEL.get(d["translator_how"], d["translator_how"])
    d["k10plus_ppn"] = persons._ppn(rec)
    return d


# ---------------------------------------------------------------- headings

HEAD = re.compile(r"(vorrede|vorbericht|vorerinnerung|nachricht|an den leser|anmerkung|einleitung|zuschrift|"
                  r"zueignung|erinnerung|préface|praefatio|ad lectorem|avertissement|widmung)", re.IGNORECASE)


def heading(lines: list[str]) -> str:
    """The heading printed at the top of a block's first page, if any (first 6 OCR lines; lines that continue it)."""
    top = [ln.strip() for ln in lines[:6] if ln.strip()]
    for k, ln in enumerate(top):
        if HEAD.search(ln) and len(ln) < 70:
            out = ln
            if k + 1 < len(top) and len(top[k + 1]) < 40 and re.match(r"^(des|der|an|für|zur|zum)\b", top[k + 1], re.IGNORECASE):
                out += " " + top[k + 1]
            return re.sub(r"\s+([.,:;])", r"\1", out)
    return ""


# ---------------------------------------------------------------- map

def clip(pts: list, x0: float, y0: float, x1: float, y1: float) -> list:
    """Clip a closed polygon to a rectangle (Sutherland–Hodgman)."""
    edges = [(lambda p: p[0] >= x0, lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[0] <= x1, lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[1] >= y0, lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0)),
             (lambda p: p[1] <= y1, lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1))]
    for inside, cut in edges:
        out = []
        for i, b in enumerate(pts):
            a = pts[i - 1]
            if inside(b):
                if not inside(a):
                    out.append(cut(a, b))
                out.append(b)
            elif inside(a):
                out.append(cut(a, b))
        pts = out
        if not pts:
            break
    return [(round(x, 1), round(y, 1)) for x, y in pts]


def land_path() -> str:
    """Natural Earth land, projected to the frame and thinned (points < 2.2 px apart dropped), as one SVG path."""
    if not LAND.exists():
        r = net.fetch(LAND_URL)
        LAND.parent.mkdir(parents=True, exist_ok=True)
        LAND.write_bytes(r.content)
    g = json.loads(LAND.read_text(encoding="utf-8"))
    parts = []
    for feat in g["features"]:
        geom = feat["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for poly in polys:
            ring = poly[0]
            lons, lats = [c[0] for c in ring], [c[1] for c in ring]
            if max(lons) < LON0 - 3 or min(lons) > LON1 + 3 or max(lats) < LAT0 - 3 or min(lats) > LAT1 + 3:
                continue
            pts, last = [], None
            for lon, lat in ring:
                p = xy(lat, lon)
                if last is None or abs(p[0] - last[0]) + abs(p[1] - last[1]) >= 2.2:
                    pts.append(p)
                    last = p
            pts = clip(pts, -20, -20, W + 20, H + 20)          # cut off-frame land at the frame
            if len(pts) < 4:
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if (max(xs) - min(xs)) * (max(ys) - min(ys)) < 6:
                continue
            parts.append("M" + "L".join(f"{p[0]:g} {p[1]:g}" for p in pts) + "Z")
    return "".join(parts)


def map_data(meta: pd.DataFrame, sets: pd.DataFrame) -> dict:
    """Map rows from `pipeline.places` (data/places.csv): the primary place; false imprints at the real place;
    "Frankfurt und Leipzig" at Frankfurt (flagged in the count); fictitious, unknown, country-only: not drawn."""
    info = places.table()[1]
    x = meta.loc[meta.index.intersection(sets.record_id)]
    pl_idx, langs, rows, fake, formula = {}, {}, [], 0, 0
    unplaced = {"no place": 0, "place not identified": 0, "language not mapped": 0, "outside the map": 0}
    for rid, r in x.iterrows():
        lang = str(r.orig_lang).split("|")[0].strip().rstrip(".")
        lang = {"gre": "grc"}.get(lang, lang)                     # one Greek (VD18 uses both codes)
        if lang not in LANGS:
            unplaced["language not mapped"] += 1
            continue
        ids, how = places.parse(str(r.place))
        if not ids:
            unplaced["no place" if how == "none" else "place not identified"] += 1
            continue
        p = info[ids[0]]
        lat, lon = float(p["lat"]), float(p["lon"])
        if not (LAT0 <= lat <= LAT1 and LON0 <= lon <= LON1):
            unplaced["outside the map"] += 1                      # Philadelphia, Germantown
            continue
        fake += how == "real_place"
        formula += how == "frankfurt_leipzig"
        pl_idx.setdefault(p["name"], (len(pl_idx), lat, lon))
        langs.setdefault(lang, len(langs))
        y = int(r.year) if str(r.year).isdigit() else 0
        rows.append([y, langs[lang], pl_idx[p["name"]][0], re.sub(r"\s+", " ", str(r.title))[:90], rid])
    L = {i: c for c, i in langs.items()}
    return {
        "w": W, "h": round(H, 1), "land": land_path(),
        "places": [{"name": n, "xy": xy(la, lo)} for n, (_, la, lo) in sorted(pl_idx.items(), key=lambda kv: kv[1][0])],
        "langs": [{"code": L[i], "name": LANGS[L[i]][0], "origin": LANGS[L[i]][1], "xy": xy(*LANGS[L[i]][2:4]),
                   "learned": LANGS[L[i]][4]} for i in range(len(L))],
        "rows": rows, "n_sets": len(x), "unplaced": unplaced, "false_imprints": fake, "frankfurt_leipzig": formula,
    }
