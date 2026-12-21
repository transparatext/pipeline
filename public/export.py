"""Site export (D79): writes the data the public site is built from, as JSON that can be served either as one page per
entity or as one template page per entity type that loads shards. Read-only on the pipeline's outputs; mints nothing.
$0, no model calls.

    uv run python -m public.export                               # everything → public/export_build/ (git-ignored)
    uv run python -m public.export --sample 40                   # a seeded sample → public/sample_export/ (committed,
                                                                 #   so cloud sessions can build the site on it)
    uv run python -m public.export --sets vd18=vd18_v5           # read another set file for a corpus
    uv run python -m public.export --layout                      # laptop: also write one line-positions file per copy
                                                                 #   from cache/ocr (D71); without it they are counted only

What it writes (URLs never depend on this layout; the site maps /set/<P id> etc. onto it):

    release.json              what was read (file, rows, sha256), counts, what was left out and why, warnings
    movements.json            the movements (public/movements.csv), with counts and coverage per decade
    sets/index.json           one row per paratext-set, for browse and search lists (with its shard)
    sets/<nnn>.json           full set entities, `--shard-size` per file
    texts/<nnn>.json          the sets' texts (title page, blocks, pages), `--text-shard-size` sets per file
    persons/index.json, persons/<nnn>.json      persons and bodies named on the sets' records
    places.json               the places of printing the sets name, with coordinates (data/places.csv, unchecked)
    layout/<C id>.json        line positions of the copy's set pages (only with --layout)
    id_changes.csv            public IDs merged, split or retired (D78)
    files.json                how many files the site needs served page by page vs as shards (memo O7)

Values that can compete (D78) are written as {"preferred": v, "values": [{"value", "sign", "source"}, ...]}; signs: ●
checked by a person, ◇ from a cited outside source (a catalogue, the GND, the literature), ○ by our own rule or model.
The preferred value: ● over ◇ over ○, then the newest. Persons have no A IDs until the first release (D60): they are
keyed `gnd:<id>` or `name:<name>` here, marked provisional.
"""
from __future__ import annotations

import argparse
import csv
import difflib
import gzip
import hashlib
import json
import math
import random
import re
import shutil
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

from pipeline.llm import progress

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
TEXTS = INTERIM / "tp_texts"
IDS = ROOT / "data" / "ids" / "public_ids.csv"
MOVEMENTS = Path(__file__).resolve().parent / "movements.csv"
OUT_FULL = ROOT / "public" / "export_build"
OUT_SAMPLE = ROOT / "public" / "sample_export"
SCHEMA = "0.1"
CORPORA = ["vd18", "vd17", "mk"]
# The finished set file per corpus. A redo writes <corpus>_sets.csv while it runs and keeps the last finished version
# as <corpus>_v<n>_sets.csv, so the default is the current file unless it is visibly unfinished: under 90% of the last
# kept version's sets, or a texts file cut short (checked below; a finished redo may drop a few sets, VD17 v4 did).
SET_FILES = {"vd18": "vd18", "vd17": "vd17", "mk": "mk"}
SOURCE = {"vd18": "VD18", "vd17": "VD17", "mk": "Messkataloge"}
SIGN_RANK = {"●": 0, "◇": 1, "○": 2}
LIBRARY = {  # manifest host → holding library (as public/prototype/build.py)
    "api.digitale-sammlungen.de": "Bayerische Staatsbibliothek (MDZ)",
    "manifests.sub.uni-goettingen.de": "SUB Göttingen",
    "iiif.slub-dresden.de": "SLUB Dresden",
    "content.staatsbibliothek-berlin.de": "Staatsbibliothek zu Berlin",
    "collections.thulb.uni-jena.de": "ThULB Jena",
    "dhb.thulb.uni-jena.de": "ThULB Jena",
    "dl.ub.uni-freiburg.de": "UB Freiburg",
    "digi.ub.uni-heidelberg.de": "UB Heidelberg",
    "diglib.hab.de": "HAB Wolfenbüttel",
    "www.digitale-bibliothek-mv.de": "Digitale Bibliothek Mecklenburg-Vorpommern",
    "iiif.onb.ac.at": "Österreichische Nationalbibliothek",
    "api.deutsche-digitale-bibliothek.de": "Deutsche Digitale Bibliothek",
    "opendata.uni-halle.de": "ULB Sachsen-Anhalt (Halle)",
    "opendata2.uni-halle.de": "ULB Sachsen-Anhalt (Halle)",
    "archive.org": "Internet Archive",
    "www.e-rara.ch": "e-rara (Swiss libraries)",
    "tudigit.ulb.tu-darmstadt.de": "ULB Darmstadt",
    "digipool.bib-bvb.de": "Bibliotheksverbund Bayern",
    "scripta.bbf.dipf.de": "BBF, Berlin (Scripta Paedagogica)",
    "digital.wlb-stuttgart.de": "WLB Stuttgart",
    "gei-digital.gei.de": "Georg-Eckert-Institut, Braunschweig",
    "gutenberg-capture.ub.uni-mainz.de": "UB Mainz",
}
# The emic term for translation on a title page or catalogue title, German and Latin (D78, Claude's tweak: a $0 pattern
# pass). Long s is folded to s first; the patterns allow common OCR slips (ſ read as f, z as ß) and the elliptical
# "Aus dem Französischen". The term is reported as it stands after folding. Other languages: later, costed then.
EMIC = re.compile(
    r"\b(?:[uüv]\W?e?ber[sf][eä][tzßf]+\w*|[uüv]e?ber[sf][eä]tzung\w*|[uüv]e?bertrag\w*|[uüv]e?bergetragen|"
    r"verdeut[sz]?ch\w*|verteut[sz]?ch\w*|verdol+met[sz]ch\w*|"
    r"(?:aus\W+dem|aus\W+der)\W+[A-ZÄÖÜ][a-zäöü]+(?:i[sf]ch|[sf]ch)(?:en|er)\b(?:\s+Sprache)?|"
    r"(?:ins|in\s+das|in\s+die)\s+(?:hoch)?(?:deut|teut)[sf]?che\w*|"
    r"in\s+(?:die|das|unsere?)\s+(?:hoch)?(?:deut|teut)[sf]?che\w*(?:\s+Sprache)?\s+(?:gebracht|ver[sf]etzt|gegeben)|"
    r"translat(?:us|a|um|i|ae|io|ione)\b|latine\s+redd\w+|latinitate\s+donat\w+|interprete\b|"
    r"e\s+(?:gallico|italico|anglico|belgico|hispanico|graeco|germanico)\w*\s+(?:sermone\s+)?in\s+latin\w+)",
    re.I)


# ---------------------------------------------------------------------------------------------------------- helpers

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_csv(p: Path, **kw) -> pd.DataFrame:
    return pd.read_csv(p, dtype=str, keep_default_na=False, low_memory=False, **kw)


def value(v, sign: str, source: str, date: str = "") -> dict:
    d = {"value": v, "sign": sign, "source": source}
    if date:
        d["date"] = date
    return d


def preferred(values: list[dict]):
    """The value a page shows first (D78): ● over ◇ over ○, then the newest (by `date`, missing = oldest), then the
    first given. None for an empty list."""
    vals = [v for v in values if v.get("value") not in (None, "", [])]
    if not vals:
        return None
    best = min(range(len(vals)), key=lambda i: (SIGN_RANK.get(vals[i]["sign"], 9),
                                                 _neg(vals[i].get("date", "")), i))
    return vals[best]["value"]


def _neg(date: str) -> str:
    """Sorts newer dates first under min()."""
    return "".join(chr(0x10FFFF - ord(c)) for c in date) if date else "\U0010ffff"


def field(*values: dict) -> dict:
    vals = [v for v in values if v and v.get("value") not in (None, "", [])]
    return {"preferred": preferred(vals), "values": vals}


def fold(s: str) -> str:
    s = s.replace("ſ", "s").replace("ꝛ", "r").replace("\u0364", "e")   # combining e above (uͤ) → ue
    s = unicodedata.normalize("NFC", s)
    return s


LANG_ADJ = ["französisch", "frantzösisch", "englisch", "engländisch", "lateinisch", "italienisch", "italiänisch",
            "spanisch", "holländisch", "niederländisch", "griechisch", "hebräisch", "ebräisch", "arabisch", "dänisch",
            "schwedisch", "polnisch", "russisch", "portugiesisch", "türkisch", "persisch", "böhmisch", "ungarisch",
            "isländisch", "chinesisch", "syrisch", "chaldäisch", "welsch", "flämisch", "norwegisch", "sinesisch",
            "malabarisch", "grönländisch", "lappländisch", "finnisch", "estnisch", "lettisch", "litauisch"]
NOT_LANG = {"römisch", "christlich", "chemisch", "historisch", "physisch", "medicinisch", "theologisch", "politisch"}


def _is_language(term: str) -> bool:
    """For "aus dem/der X-ischen": is X a language (allowing OCR slips), not "aus der römischen Geschichte"?"""
    m = re.search(r"([A-Za-zÄÖÜäöüß]+?)[sf]?ch(?:en|er)\b", term.split()[-1] if term.split() else "")
    if not m:
        return True
    w = term.split()[-1].lower()
    w = re.sub(r"[^a-zäöüß]", "", w).replace("f", "s")
    w = re.sub(r"(en|er)$", "", w)
    if w in NOT_LANG:
        return False
    return max(difflib.SequenceMatcher(None, w, x).ratio() for x in LANG_ADJ) >= 0.8


def _emic_search(text: str):
    for m in EMIC.finditer(text):
        t = m.group(0)
        if re.match(r"aus\W", t, re.I) and not _is_language(re.sub(r"\s+Sprache$", "", t)):
            continue
        return re.sub(r"\s+", " ", t)
    return None


def emic_term(tp: dict | None, catalogue_title: str) -> dict:
    """Where the set's own title page (or else the catalogue title) names the translation, and with which word."""
    if tp and tp.get("found_by") not in (None, "", "catalogue") and tp.get("text"):
        m = _emic_search(fold(tp["text"]).replace("\n", " "))
        return {"status": "found", "term": m, "where": "title page", "sign": "○",
                "source": "rule: emic_term v1"} if m else \
            {"status": "no term found", "where": "title page", "sign": "○", "source": "rule: emic_term v1"}
    if catalogue_title:
        m = _emic_search(fold(catalogue_title))
        return {"status": "found", "term": m, "where": "catalogue", "sign": "○",
                "source": "rule: emic_term v1"} if m else \
            {"status": "not checked", "where": "", "note": "no title page read; the catalogue title names no term"}
    return {"status": "not checked", "where": ""}


def year_of(x) -> int | None:
    m = re.search(r"1[4-9]\d\d", str(x or ""))
    return int(m.group(0)) if m else None


def library(manifest: str) -> str:
    host = manifest.split("/")[2] if "//" in manifest else ""
    return LIBRARY.get(host, host)


def person_key(name: str, gnd: str) -> str:
    if gnd:
        return f"gnd:{gnd}"
    n = re.sub(r"\s+", " ", unicodedata.normalize("NFC", name)).strip()
    return f"name:{n}" if n else ""


def shard_of(i: int, size: int) -> str:
    return f"{i // size:03d}"


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# ------------------------------------------------------------------------------------------------- what goes public

HOLD = {  # reasons a machine-built set is held back from the public site (rule "confident v1", proposed 2026-12-21)
    "dupe_review": "a duplicate pair still to review (D73: extents differ, or the folded copy is more complete)",
    "scope_unasked": "not yet asked whether it reflects on the translation (D70)",
    "failed_pages": "pages that could not be loaded",
    "volume_uncertain": "the scan may be another volume or edition",
    "end_uncertain": "the end of a part is uncertain",
    "end_unchecked": "the model's start/end for a part could not be verified against the text, so the rules' cut stands",
    "no_title_page": "no title page found on the scan",
}


def hold_reasons(r: dict, review: set[str]) -> list[str]:
    """Why a set is not (yet) confident enough to publish; [] = publish. From the set file's own columns."""
    out = []
    if r["record_id"] in review:
        out.append("dupe_review")
    if r.get("scope", "reflects") == "unasked":
        out.append("scope_unasked")
    if int(r.get("n_failed") or 0):
        out.append("failed_pages")
    if r.get("volume_check", "single") not in ("single", "year_match"):
        out.append("volume_uncertain")
    b = r.get("bounds", "")
    if r.get("uncertain_end") == "True" or any(x in b for x in ("no_text", "overlap", "pages_out_of_range", "failed")):
        out.append("end_uncertain")
    if "unverified" in b:
        out.append("end_unchecked")
    if r.get("title_page") == "catalogue":
        out.append("no_title_page")
    return out


# ----------------------------------------------------------------------------------------------------------- inputs

def set_file(corpus: str, stem: str, warnings: list[str]) -> Path:
    """The set file to read; warns when a redo is visibly unfinished (fewer sets than the last finished version)."""
    p = TEXTS / f"{stem}_sets.csv"
    if stem == corpus:
        versions = sorted(TEXTS.glob(f"{corpus}_v*_sets.csv"),
                          key=lambda q: int(re.search(r"_v(\d+)_", q.name).group(1)))
        if versions:
            last = versions[-1]
            n_now = sum(1 for _ in open(p, encoding="utf-8")) - 1 if p.exists() else 0
            n_last = sum(1 for _ in open(last, encoding="utf-8")) - 1
            whole = _gzip_whole(texts_file(p))
            if n_now < 0.9 * n_last or not whole:
                warnings.append(f"{corpus}: {p.name} has {n_now:,} sets against {n_last:,} in {last.name}"
                                f"{'' if whole else ', and its texts file is cut short'}: a redo is unfinished, so "
                                f"{last.name} is read")
                p = last
    return p


def _gzip_whole(p: Path) -> bool:
    try:
        with gzip.open(p, "rb") as f:
            while f.read(1 << 20):
                pass
        return True
    except (OSError, EOFError):
        return False


def texts_file(sets_csv: Path) -> Path:
    return sets_csv.with_name(sets_csv.name.replace("_sets.csv", "_texts.jsonl.gz"))


def load_records() -> tuple[pd.DataFrame, pd.DataFrame]:
    vd = read_csv(INTERIM / "records_vd.csv").set_index("record_id")
    from resolver.mk_k10_search import mk_records
    mk = mk_records()
    mk["record_id"] = "mk:" + mk.rec_id
    return vd, mk.set_index("record_id")


def load_persons() -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = [read_csv(INTERIM / f"persons_{c}.csv") for c in ("vd18", "vd17") if (INTERIM / f"persons_{c}.csv").exists()]
    persons = pd.concat(rows, ignore_index=True)
    gnd = read_csv(INTERIM / "persons_gnd.csv").drop_duplicates("gnd").set_index("gnd")
    return persons, gnd



# --------------------------------------------------------------------------------------------- places, who did what

def place_ids(raw, sign: str, source: str) -> dict:
    """The catalogue place matched to the gazetteer (pipeline.places: data/places.csv, drafted by hand, unchecked):
    place ids for the map, and how the place was read (place / real_place / frankfurt_leipzig / fictitious / country /
    unknown / none)."""
    from pipeline import places
    ids, how = places.parse(raw)
    return {"place_ids": ids, "place_how": how, "place_ids_source": f"{sign} rule: pipeline.places on the {source} place"}


def gazetteer(ids: set[str]) -> dict:
    from pipeline import places
    info = places.table()[1]
    out = {}
    for i in sorted(ids):
        r = info.get(i)
        if r and r.get("lat") and r.get("lon"):
            out[i] = {"name": r["name"], "lat": float(r["lat"]), "lon": float(r["lon"]),
                      "coordinates": r.get("coordinates", ""), "source": r.get("source", "")}
    return out


# The text of a set's pages: whose OCR it is (D59: our own OCR and others' are credited apart). With --layout the line
# files say it page by page (`src`); otherwise the detection source of the set says whose text the pages came from.
OCR_BY = {"hocr": "MDZ (Bayerische Staatsbibliothek), the library's OCR", "djvu": "Internet Archive, its OCR",
          "tesseract": "Transparatext, our OCR (Tesseract) of the library's scan", "alto": "{library}, the library's OCR"}
SOURCE_OCR = [("_ocr_halle_detect", "alto"), ("_ocr_libs_detect", "tesseract"), ("_onb_ocr_detect", "tesseract"),
              ("_ocr_detect", "tesseract"), ("_sbb_detect", "alto"), ("_ia_items_detect", "djvu"), ("_detect", "hocr")]


def source_ocr(source: str) -> str:
    return next((k for suf, k in SOURCE_OCR if source.endswith(suf)), "")



RIGHTS = {  # rights statements and licences as the libraries' IIIF manifests give them
    "rightsstatements.org/vocab/NoC-NC/": "No copyright, non-commercial use only (the library's terms, often for "
                                          "Google-digitized books)",
    "rightsstatements.org/vocab/NoC-OKLR/": "No copyright, other known legal restrictions",
    "rightsstatements.org/vocab/NKC/": "No known copyright",
    "rightsstatements.org/vocab/InC": "In copyright",
    "creativecommons.org/publicdomain/mark/": "Public domain",
    "creativecommons.org/publicdomain/zero/": "CC0",
    "creativecommons.org/licenses/by-sa/": "CC BY-SA",
    "creativecommons.org/licenses/by/": "CC BY",
    "creativecommons.org/licenses/by-nc": "CC BY-NC",
}


def _text(v) -> str:
    """A IIIF label/value in any of its shapes, as plain text (first English or German value; HTML stripped)."""
    if isinstance(v, list):
        vals = [x for x in v if isinstance(x, dict)]
        pick = next((x for x in vals if x.get("@language") in ("en", "de")), vals[0] if vals else None)
        v = pick.get("@value", "") if pick else (v[0] if v and isinstance(v[0], str) else "")
    elif isinstance(v, dict):
        if "@value" in v:
            v = v["@value"]
        else:          # IIIF 3 language map
            v = next(iter((v.get("en") or v.get("de") or v.get("none") or next(iter(v.values()), [""]))), "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(v or ""))).strip()


def scan_rights(manifest: str) -> dict:
    """Who scanned the copy and on what terms, from the cached IIIF manifest (cache/iiif; the laptop holds them all):
    the library's attribution (requiredStatement in IIIF 3) and its licence or rights statement, as the library gives
    them. Empty where the manifest is not cached: the reading view reads the live manifest anyway."""
    from resolver.net import raw_path, read_cached
    try:
        raw = read_cached(raw_path(manifest, "iiif"))
        m = json.loads(raw) if raw else None
    except (OSError, ValueError):
        m = None
    if not isinstance(m, dict):
        return {}
    attr = m.get("attribution")
    rs = m.get("requiredStatement")
    if rs and not attr:
        attr = rs.get("value") if isinstance(rs, dict) else rs
    lic = m.get("license") or m.get("rights") or ""
    if isinstance(lic, list):
        lic = lic[0] if lic else ""
    lic = str(lic)
    name = next((n for k, n in RIGHTS.items() if k in lic), "")
    return {k: v for k, v in {"attribution": _text(attr)[:300], "rights": lic, "rights_label": name}.items() if v}


_DETECT: dict[str, dict] = {}


def detect_rows(source: str) -> dict:
    """(record_id, manifest) → the detection rows of a detection source (<source>_blocks.csv), read once."""
    if source not in _DETECT:
        p = INTERIM / f"{source}_blocks.csv"
        d = defaultdict(list)
        if source and p.exists():
            cols = ["record_id", "manifest", "first_page", "last_page", "is_paratext", "evidence_verified", "model",
                    "prompt_version", "run_id"]
            for r in read_csv(p, usecols=lambda c: c in cols).to_dict("records"):
                d[(r["record_id"], r["manifest"])].append(r)
        _DETECT[source] = d
    return _DETECT[source]


BOUNDS = {"applied": ("the model's limits, its quotes found in the text", "○ model"),
          "unverified": ("the rules' cut: the model's answer failed the quote check", "○ rule"),
          "no_text": ("the rules' cut: the model saw no text", "○ rule"),
          "pages_out_of_range": ("the rules' cut: the model named pages outside the block", "○ rule"),
          "overlap": ("the rules' cut: the model's limits ran into another part", "○ rule"),
          "failed": ("the rules' cut: the model call failed", "○ rule"),
          "": ("the rules only (signatures, headings, page labels)", "○ rule")}
D70 = {"reflects_detection": "it speaks of the translation (the detection model's quote)",
       "reflects": "it speaks of the translation (the reflects model's verified quote)",
       "translator": "the translator's own paratext, kept whatever it says (D70)",
       "unasked": "not yet asked; the older rule kept it", "-": "not recorded"}
STARTS = {"detected": "where detection put it", "looked_back": "moved earlier: the model looked at the pages before",
          "earlier": "moved earlier by the rules", "later": "moved later by the rules",
          "joined": "joined to the part before it"}


def who_did_what(s: dict, srow: dict, rec: dict, folded: list[dict]) -> list[dict]:
    """Each step that built the set, who or what did it, and the sign (D59, D78). The OCR step is filled in later
    (`ocr_step`), once the line files are read."""
    cat = rec.get("catalogue", "")
    steps = []
    if cat == "Messkataloge":
        rb = rec.get("read_by") or {}
        steps.append({"step": "The record", "what": f"a Messkatalog entry ({rec.get('entry', '')}), read from our OCR "
                      "of the catalogue by a language model", "by": f"{rb.get('model', '')} (prompt "
                      f"{rb.get('prompt_version', '')}, run {rb.get('run', '')})", "sign": "○"})
        steps.append({"step": "The copy", "what": f"{library(s['manifest'])}, found by our search of library "
                      "catalogues for the entry and matched by rule or model", "by": "resolver (Transparatext)",
                      "sign": "○"})
    else:
        steps.append({"step": "The record", "what": f"{cat} {rec.get('vd_number', '')}, as the catalogue gives it",
                      "by": f"{cat} (via K10plus)", "sign": "◇"})
        steps.append({"step": "The copy", "what": f"{library(s['manifest'])}, linked from the catalogue record",
                      "by": f"{cat} / the library", "sign": "◇"})
    r = scan_rights(s["manifest"])
    steps.append({"step": "The scan", "what": f"made by {library(s['manifest'])}"
                  + (f" (“{r['attribution']}”)" if r.get("attribution") else "")
                  + (f"; terms: {r.get('rights_label') or r['rights']}" if r.get("rights") else
                     "; terms: as the library's manifest gives them")
                  + ". Linked from the library's server, never copied to this site.",
                  "by": "the library (IIIF manifest)", "sign": "◇"})
    steps.append({"step": "The text of the pages", "what": "", "by": "", "sign": "", "_ocr": True})
    det = detect_rows(srow.get("source", "")).get((s["record_id"], s["manifest"]), [])
    for i, b in enumerate(s["blocks"], 1):
        part = f"Part {i} ({b.get('paratext_type') or 'paratext'}, pages {b.get('first_page')}–{b.get('last_page')})"
        lo, _, hi = str(b.get("detected", "")).partition("-")
        row = next((r for r in det if r["first_page"] == lo and r["last_page"] == hi), None) or \
            next((r for r in det if lo.isdigit() and r["first_page"].isdigit() and r["last_page"].isdigit()
                  and int(r["first_page"]) <= int(lo) <= int(r["last_page"])), None)
        if b.get("start") == "joined" and not b.get("detected"):
            steps.append({"step": part, "what": "added by the rules: a dedication ending on the page before the first "
                          "part, whose last lines name the translator (D69, D3: the translator's dedication belongs)",
                          "by": "pipeline.tp_refine rules", "sign": "○"})
            steps.append({"step": "", "what": "kept as the translator's own paratext (D70)", "by": "rule D70",
                          "sign": "○"})
            continue
        if row:
            ok = str(row.get("evidence_verified")).lower() == "true"
            steps.append({"step": part, "what": f"found on pages {lo}–{hi or lo} by a language model reading the "
                          f"front and back pages; its quote {'was' if ok else 'was not'} found in the text",
                          "by": f"{row['model']} (prompt detect {row['prompt_version']}, run {row['run_id']})",
                          "sign": "○"})
        else:
            steps.append({"step": part, "what": f"found on pages {b.get('detected', '')} by detection",
                          "by": f"pipeline.detect ({srow.get('source', '')})", "sign": "○"})
        start = STARTS.get(b.get("start", "detected"), b.get("start", ""))
        how, by = BOUNDS.get(b.get("bounds", ""), (b.get("bounds", ""), "○ rule"))
        steps.append({"step": "", "what": f"start {start}; end: {how}" + (f" (the rules said “{b['rule_end']}”, the "
                      f"model “{b['model_end']}”)" if b.get("model_end") and b.get("rule_end") else ""),
                      "by": "deepseek/deepseek-v4-flash (prompt tp_bounds v2) and pipeline.tp_texts rules"
                      if by.endswith("model") or b.get("model_end") else "pipeline.tp_texts rules", "sign": "○"})
        steps.append({"step": "", "what": "kept because " + D70.get(b.get("d70", "-") or "-", b.get("d70", "")),
                      "by": "deepseek/deepseek-v4-flash (prompt detect_reflects v3)"
                      if b.get("d70") == "reflects" else "rule D70 (pipeline.reflects)", "sign": "○"})
    tp = s.get("title_page") or {}
    fb = tp.get("found_by", "")
    steps.append({"step": "The title page", "what": {
        "label": f"page {tp.get('page')}, named title page by the library's page labels",
        "profile": f"page {tp.get('page')}, picked by its likeness to the catalogue title and to title pages "
                   f"(score {srow.get('title_score') or '?'}; 10 or more counts as sure)",
        "catalogue": "not found on the scan: the catalogue's title is shown instead"}.get(fb, fb or "not looked for"),
        "by": "the library (METS labels)" if fb == "label" else "rule D76 (pipeline.title_pages)", "sign":
        "◇" if fb == "label" else "○"})
    vc = srow.get("volume_check", "")
    if vc and vc != "single":
        steps.append({"step": "The volume", "what": {"year_match": "a volume of several, matched to the record by "
                      "its year", "first": "the first volume of several", "other_volume": "another volume than "
                      "the record names"}.get(vc, vc), "by": "pipeline.tp_texts rules", "sign": "○"})
    if folded:
        steps.append({"step": "Duplicates", "what": f"the same preface in {len(folded)} other record"
                      f"{'s' if len(folded) > 1 else ''}, folded into this one (same scan or same text; the VD "
                      "record, then the earliest, keeps the set)", "by": "rule D73 (pipeline.set_dupes)", "sign": "○"})
    steps.append({"step": "Checked by a person", "what": "nobody yet; the set passed the release rule "
                  "“confident v1” (D84), and a blind sample of such sets is checked by hand before launch",
                  "by": "", "sign": ""})
    return steps


def ocr_step(steps: list[dict], srow: dict, lib: str, srcs: Counter | None) -> None:
    """Fill in whose OCR the set's text is: by page from the line files where read, else from the set's source."""
    st = next(x for x in steps if x.get("_ocr"))
    del st["_ocr"]
    n = int(srow.get("n_pages") or 0)
    failed = int(srow.get("n_failed") or 0)
    if srcs:
        parts = [f"{k} page{'s' if k > 1 else ''}: {OCR_BY.get(src, src).format(library=lib)}"
                 for src, k in srcs.most_common()]
        how = "from the line files of each page"
    else:
        k = source_ocr(srow.get("source", ""))
        counts = Counter()
        for col, who in (("n_mdz", "hocr"), ("n_ia", "djvu"), ("n_tesseract", "tesseract"),
                         ("n_library", "alto"), ("n_cache", k or "cache")):
            if int(srow.get(col) or 0):
                counts[who] += int(srow[col])
        parts = [f"{OCR_BY.get(src, 'text read earlier and cached').format(library=lib)}" for src, _ in
                 counts.most_common()]
        how = "from the set's source"
    sign = "○" if (srcs or Counter()).get("tesseract") or (not srcs and "tesseract" in
                                                          (source_ocr(srow.get("source", "")),)) else "◇"
    st.update({"what": "; ".join(parts) or "not recorded", "by": how + (f"; {failed} page{'s' if failed > 1 else ''} "
               "could not be loaded" if failed else ""), "sign": sign, "pages": n})


# ------------------------------------------------------------------------------------------------------- entities

def record_entity(rid: str, rid_pub: str, vd: pd.DataFrame, mk: pd.DataFrame) -> dict:
    corpus = rid.split(":")[0]
    if corpus in ("vd17", "vd18") and rid in vd.index:
        r = vd.loc[rid]
        src = SOURCE[corpus]
        return {"id": rid_pub, "anchor": rid, "catalogue": src, "vd_number": r.vd_number,
                "title": field(value(r.title, "◇", src)),
                "year": field(value(year_of(r.year), "◇", src)), "year_as_printed": r.year_raw,
                "place": field(value(r.place, "◇", src)), "publisher": field(value(r.publisher, "◇", src)),
                **place_ids(r.place, "◇", src),
                "language": r.lang, "original_language": field(value(r.orig_lang, "◇", src)),
                "genre_terms": [g.strip() for g in r.genre_terms.split("|") if g.strip()],
                "authors_as_found": r.authors, "contributors_as_found": r.contributors,
                "display_restricted": False}
    if corpus == "mk" and rid in mk.index:
        r = mk.loc[rid]
        if isinstance(r, pd.DataFrame):
            r = r.iloc[0]
        src = f"Messkatalog {r.catalogue}"
        return {"id": rid_pub, "anchor": rid, "catalogue": "Messkataloge", "entry": r.catalogue,
                "title": field(value(r.t or r.title, "○", f"model reading of {src}")),
                "year": field(value(year_of(r.year), "○", f"model reading of {src}"),
                              value(int(r.cat_year) if str(r.cat_year).isdigit() else None, "◇", src)),
                "place": field(value(r.place_norm or r.place, "○", f"model reading of {src}")),
                "publisher": field(value(r.publisher_resolved or r.publisher, "○", f"model reading of {src}")),
                **place_ids(r.place_norm or r.place, "○", f"model reading of {src}, matched to data/places.csv"),
                "read_by": {"model": r.model, "prompt_version": r.prompt_version, "run": r.run_id},
                "language": r.target_language or "ger",
                "original_language": field(value(r.source_language or r.source_language_inferred, "○",
                                                 f"model reading of {src}")),
                "entry_text": r.entry_text, "authors_as_found": r.author_full,
                "contributors_as_found": r.translator_full, "display_restricted": False}
    return {"id": rid_pub, "anchor": rid, "catalogue": SOURCE.get(corpus, corpus), "missing": True,
            "display_restricted": False}


def persons_of(rid: str, persons_by_rec: dict, mk: pd.DataFrame) -> list[dict]:
    out = []
    for p in persons_by_rec.get(rid, []):
        key = person_key(p["name"], p["gnd"])
        if key:
            out.append({"person": key, "name_as_found": p["name"], "role": p["role"],
                        "relator": p["relator"] or "", "sign": "◇", "source": SOURCE.get(rid.split(":")[0], ""),
                        "evidence": p["evidence"]})
    if rid.startswith("mk:") and rid in mk.index:
        r = mk.loc[rid]
        if isinstance(r, pd.DataFrame):
            r = r.iloc[0]
        for role, names, rel in (("author", r.author_full, "aut"), ("translator", r.translator_full, "trl")):
            for n in [x.strip() for x in str(names or "").split(";") if x.strip()]:
                out.append({"person": person_key(n, ""), "name_as_found": n, "role": role, "relator": rel,
                            "sign": "○", "source": f"model reading of Messkatalog {r.catalogue}"})
    return out


def person_entity(key: str, names: Counter, gnd: pd.DataFrame) -> dict:
    e = {"key": key, "provisional_key": True, "kind": "historical agent",
         "name": field(value(names.most_common(1)[0][0], "◇", "catalogue")), "names_as_found": sorted(names),
         "status": "", "display_restricted": False}
    if key.startswith("gnd:") and key[4:] in gnd.index:
        g = gnd.loc[key[4:]]
        e["name"] = field(value(g["name"], "◇", "GND"), *e["name"]["values"])
        e["gnd"] = key[4:]
        e["wikidata"] = g.wikidata
        facts = {"birth_year": g.birth_year, "birth_place": g.birth_place, "death_year": g.death_year,
                 "death_place": g.death_place, "gender": g.gender, "nobility": g.nobility,
                 "academic_degree": g.academic_degree, "occupations": g.occupations,
                 "places_of_activity": g.places_of_activity}
        for k, v in facts.items():
            if k in ("occupations", "places_of_activity"):
                v = [x.strip() for x in v.split("|") if x.strip()]
            elif k.endswith("_year"):
                v = int(v) if str(v).lstrip("-").isdigit() else None
            e[k] = field(value(v, "◇", "GND", g.fetched))
        if str(g.dates_ok).lower() == "false":
            e["warnings"] = ["GND birth and death dates disagree (death before birth or similar)"]
        e["confession"] = {"preferred": None, "values": [], "note": "not harvested yet"}
    return e


def set_entity(pid: str, s: dict, srow: dict, rec: dict, people: list[dict], copy_id: str, also: list[dict],
               movement_links: list[dict]) -> tuple[dict, dict]:
    tp = s.get("title_page") or {}
    types = [b.get("paratext_type", "") for b in s["blocks"]]
    pages = [p["page"] for b in s["blocks"] for p in b["pages"]]
    flags = []
    if srow.get("uncertain_end") == "True":
        flags.append("may_continue")
    if tp.get("found_by") == "catalogue" or not tp:
        flags.append("title_page_not_found")
    elif tp.get("found_by") == "profile" and float(srow.get("title_score") or 0) < 10:
        flags.append("title_page_probable")
    if int(srow.get("n_failed") or 0):
        flags.append(f"incomplete:{srow['n_failed']}")
    year = rec.get("year", {}).get("preferred") or s.get("volume_year")
    ent = {"id": pid, "anchor": s["record_id"], "record": rec["id"], "catalogue": rec.get("catalogue"),
           "title": rec.get("title", {}).get("preferred") or "", "year": year,
           "copy": {"id": copy_id, "manifest": s["manifest"], "library": library(s["manifest"]),
                    "volume": s.get("volume") or "", **scan_rights(s["manifest"])},
           "parts": [{"type": b.get("paratext_type", ""), "writer_role": b.get("writer_role", ""),
                      "first_page": b.get("first_page"), "last_page": b.get("last_page"),
                      "end": b.get("end", ""), "sign": "○", "source": "pipeline.tp_texts " + s.get("version", "")}
                     for b in s["blocks"]],
           "title_page": {"page": tp.get("page"), "found_by": tp.get("found_by", "")},
           "words": int(srow.get("words") or 0), "pages": len(pages), "flags": flags,
           "persons": people, "emic_term": emic_term(tp, rec.get("title", {}).get("preferred") or ""),
           "movements": movement_links, "same_preface_in": also,
           "translation_status": {"value": "attested", "sign": "◇", "source": rec.get("catalogue")},
           "display_restricted": False}
    text = {"id": pid, "title_page": {"page": tp.get("page"), "found_by": tp.get("found_by", ""),
                                      "text": tp.get("text", "")},
            "blocks": [{"type": b.get("paratext_type", ""), "pages": [{"page": p["page"], "text": p.get("text", "")}
                                                                    for p in b["pages"]]} for b in s["blocks"]]}
    return ent, text


# ----------------------------------------------------------------------------------------------------------- files

def file_counts(n: dict, shard_size: int) -> dict:
    """Files the site needs, two ways (memo O7). Pagefind writes one fragment per indexed page plus index chunks
    (measured 2026-12-15 on the full export: 22,383 pages → 988 chunks, ≈ 1 per 23 pages) and ~15 runtime files."""
    static = 8                                   # home, browse, map, methods, about, reading view, 404, search
    pages_html = static + n["movements"] + n["sets"] + n["persons"]
    indexed = n["sets"] + n["persons"] + n["movements"]
    pagefind = indexed + math.ceil(indexed / 22) + 15
    shards = math.ceil(n["sets"] / shard_size) + math.ceil(n["sets"] / 50) + math.ceil(n["persons"] / shard_size) + 4
    per_page = {"html_pages": pages_html, "pagefind_estimate": pagefind, "layout_files": n["copies"],
                "assets": 30}
    sharded = {"html_templates": static + 3, "json_shards": shards, "pagefind_estimate": pagefind,
               "layout_files": n["copies"], "assets": 30}
    per_page["total"] = sum(per_page.values())
    sharded["total"] = sum(sharded.values())
    return {"page_per_entity": per_page, "templates_and_shards": sharded,
            "limits": {"pages_free": 20000, "pages_paid": 100000, "workers_paid_assets": 100000,
                       "per_file_mib": 25},
            "note": "Pagefind indexes the set and person pages either way (search needs the text in HTML), so its "
                    "fragments count in both; layout files are one per copy (D79)."}


def layout_for(manifest: str, pages: list[int]) -> dict | None:
    from pipeline import ocr_lines
    from pipeline.detect import ocr_key
    from resolver.survey import CACHE
    d = CACHE / "ocr" / ocr_key(manifest)
    if not d.is_dir():
        return None
    out = {}
    for p in sorted(set(pages)):
        pl = ocr_lines.load(d, p)
        if pl:
            out[str(p)] = pl
    return out or None


# ------------------------------------------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, help="output folder (default: public/export_build, or public/sample_export "
                                              "with --sample)")
    ap.add_argument("--sample", type=int, default=0, help="only this many sets (seeded, spread over the corpora)")
    ap.add_argument("--seed", type=int, default=20261215)
    ap.add_argument("--shard-size", type=int, default=500)
    ap.add_argument("--text-shard-size", type=int, default=50, help="sets per texts file (the reading view loads one)")
    ap.add_argument("--sets", nargs="*", default=[], help="corpus=stem, e.g. vd18=vd18_v4")
    ap.add_argument("--layout", action="store_true", help="write line files from cache/ocr (laptop)")
    ap.add_argument("--publish", choices=["confident", "all"], default="confident",
                    help="confident (default): only sets no rule holds back (HOLD); all: every kept set (review builds)")
    a = ap.parse_args()
    out = a.out or (OUT_SAMPLE if a.sample else OUT_FULL)
    t0 = time.time()
    print("$0 (no model calls)")
    warnings, left_out, inputs, no_movement = [], Counter(), [], 0
    held_any, held_first, held_by_cat = Counter(), Counter(), Counter()

    stems = dict(SET_FILES)
    for kv in a.sets:
        c, _, st = kv.partition("=")
        stems[c] = st
    ids = read_csv(IDS)
    by_anchor = {(r.type, r.anchor): r.public_id for r in ids.itertuples()}
    dupes = read_csv(INTERIM / "set_dupes.csv") if (INTERIM / "set_dupes.csv").exists() else pd.DataFrame()
    folds = {r.set_id: r for r in dupes.itertuples() if r.keeper != "True"} if len(dupes) else {}
    review = set()
    if len(dupes):
        g = dupes[(dupes.extent_differs == "True") | (dupes.better_text_elsewhere == "True")].group
        review = set(dupes[dupes.group.isin(set(g))].set_id)
    also = defaultdict(list)
    for r in folds.values():
        also[r.folds_into].append({"anchor": r.set_id, "id": r.public_id, "relation": r.evidence, "sign": "○",
                                   "source": "pipeline.set_dupes (D73)"})

    srows, files = {}, {}
    for c in CORPORA:
        p = set_file(c, stems[c], warnings)
        files[c] = p
        df = read_csv(p)
        for r in df.to_dict("records"):
            srows[r["record_id"]] = r
        for q in (p, texts_file(p)):
            inputs.append({"file": str(q.relative_to(ROOT)), "sha256": sha256(q),
                           **({"rows": len(df)} if q == p else {})})
    for q in (IDS, INTERIM / "records_vd.csv", INTERIM / "set_dupes.csv", INTERIM / "persons_gnd.csv", MOVEMENTS,
              ROOT / "data" / "places.csv"):
        if q.exists():
            inputs.append({"file": str(q.relative_to(ROOT)), "sha256": sha256(q)})

    # which sets: keepers with a public id (and, with --sample, a seeded draw spread over the corpora)
    chosen = []
    for rid in srows:
        if rid in folds:
            left_out["folded into another set (D73)"] += 1
            continue
        if ("paratext_set", rid) not in by_anchor:
            left_out[f"no public id yet ({rid.split(':')[0]})"] += 1
            continue
        why = hold_reasons(srows[rid], review)
        for w in why:
            held_any[w] += 1
        if why and a.publish == "confident":
            held_first[why[0]] += 1
            held_by_cat[rid.split(":")[0]] += 1
            continue
        chosen.append(rid)
    n_all = len(chosen)
    if a.sample:
        rng = random.Random(a.seed)
        per = {c: sorted(r for r in chosen if r.startswith(c + ":")) for c in CORPORA}
        take = []
        for c in CORPORA:
            k = max(1, round(a.sample * len(per[c]) / max(1, len(chosen))))
            take += rng.sample(per[c], min(k, len(per[c])))
        chosen = sorted(take)
    chosen_set = set(chosen)

    print(f"reading records ({len(chosen):,} sets) …")
    vd, mk = load_records()
    persons, gnd = load_persons()
    persons_by_rec = defaultdict(list)
    for p in persons.to_dict("records"):
        persons_by_rec[p["record_id"]].append(p)
    mv = read_csv(MOVEMENTS)

    sets, texts, layout_pages, person_names, person_sets = [], {}, defaultdict(list), defaultdict(Counter), \
        defaultdict(list)
    copies = {}
    for c in CORPORA:
        with gzip.open(texts_file(files[c]), "rt", encoding="utf-8") as f:
            for line in f:
                s = json.loads(line)
                rid = s["record_id"]
                if rid not in chosen_set:
                    continue
                pid = by_anchor[("paratext_set", rid)]
                rid_pub = by_anchor.get(("record", rid), "")
                if not rid_pub:
                    warnings.append(f"{rid}: no record id")
                rec = record_entity(rid, rid_pub, vd, mk)
                if rec.get("missing"):
                    warnings.append(f"{rid}: record not found in the catalogue tables")
                cid = by_anchor.get(("copy", s["manifest"]), "")
                if not cid:
                    left_out["copy without a public id (set kept, copy id blank)"] += 1
                people = persons_of(rid, persons_by_rec, mk)
                lang = str(rec.get("language") or "")
                links = [{"movement": "de", "sign": "○",
                          "source": "rule: a translation into German listed in VD17, VD18 or the Messkataloge"}] \
                    if ("ger" in lang or not lang) else []
                if not links:
                    no_movement += 1
                ent, txt = set_entity(pid, s, srows[rid], rec, people, cid, also.get(rid, []), links)
                ent["record_entity"] = rec
                ent["who_did_what"] = who_did_what(s, srows[rid], rec, also.get(rid, []))
                ent["_srow"] = srows[rid]
                sets.append(ent)
                texts[pid] = txt
                if cid:
                    copies[cid] = s["manifest"]
                    layout_pages[cid] += [p["page"] for b in s["blocks"] for p in b["pages"]] + \
                        ([s["title_page"]["page"]] if (s.get("title_page") or {}).get("page") is not None else [])
                for p in people:
                    person_names[p["person"]][p["name_as_found"]] += 1
                    person_sets[p["person"]].append({"set": pid, "role": p["role"], "year": ent["year"],
                                                     "title": (ent["title"] or "")[:160]})
    sets.sort(key=lambda e: e["id"])

    # persons
    plist = []
    for key in sorted(person_names):
        e = person_entity(key, person_names[key], gnd)
        by = e.get("birth_year", {}).get("preferred")
        e["sets"] = [{**x, "age": (x["year"] - by) if (by and x["year"]) else None}
                     for x in sorted(person_sets[key], key=lambda x: (x["year"] or 0, x["set"]))]
        plist.append(e)

    # write
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    n_layout, ocr_src = 0, {}
    if a.layout:
        todo, t1 = sorted(copies.items()), time.time()
        for i, (cid, man) in enumerate(todo, 1):
            if i % 500 == 0:
                print("layout " + progress(i, len(todo), t1))
            lay = layout_for(man, layout_pages[cid])
            if lay:
                write_json(out / "layout" / f"{cid}.json", {"copy": cid, "manifest": man, "pages": lay})
                n_layout += 1
                ocr_src[cid] = {int(k): v.get("src", "") for k, v in lay.items()}
    used_places = set()
    for e in sets:
        srow = e.pop("_srow")
        pg = ocr_src.get(e["copy"]["id"], {})
        mine = [x["page"] for b in texts[e["id"]]["blocks"] for x in b["pages"]]
        srcs = Counter(pg[x] for x in mine if pg.get(x))
        ocr_step(e["who_did_what"], srow, e["copy"]["library"], srcs or None)
        used_places.update(e["record_entity"].get("place_ids") or [])
    places_out = gazetteer(used_places)
    write_json(out / "places.json", places_out)
    S = a.shard_size
    index = []
    for i, e in enumerate(sets):
        e["shard"] = shard_of(i, S)
        tr = [p["name_as_found"] for p in e["persons"] if p["role"] == "translator"]
        index.append({"id": e["id"], "title": e["title"][:200], "year": e["year"], "catalogue": e["catalogue"],
                      "translators": tr, "words": e["words"], "flags": e["flags"],
                      "types": sorted({p["type"] for p in e["parts"]}), "library": e["copy"]["library"],
                      "orig_lang": e["record_entity"].get("original_language", {}).get("preferred"),
                      "emic": e["emic_term"].get("term", ""),
                      "place": (e["record_entity"].get("place") or {}).get("preferred") or "",
                      "pl": e["record_entity"].get("place_ids") or [],
                      "pl_how": e["record_entity"].get("place_how", ""),
                      "mv": [x["movement"] for x in e["movements"]],
                      "publisher": ((e["record_entity"].get("publisher") or {}).get("preferred") or "")[:120],
                      "shard": e["shard"],
                      "tshard": shard_of(i, a.text_shard_size)})
    write_json(out / "sets" / "index.json", index)
    for k in range(0, len(sets), S):
        sh = shard_of(k, S)
        write_json(out / "sets" / f"{sh}.json", sets[k:k + S])
    T = a.text_shard_size
    for k in range(0, len(sets), T):
        write_json(out / "texts" / f"{shard_of(k, T)}.json", {e["id"]: texts[e["id"]] for e in sets[k:k + T]})
    pindex = []
    for i, e in enumerate(plist):
        e["shard"] = shard_of(i, S)
        pindex.append({"key": e["key"], "name": e["name"]["preferred"], "n_sets": len(e["sets"]),
                       "birth_year": e.get("birth_year", {}).get("preferred"), "shard": e["shard"]})
    write_json(out / "persons" / "index.json", pindex)
    for k in range(0, len(plist), S):
        write_json(out / "persons" / f"{shard_of(k, S)}.json", plist[k:k + S])


    # movements, with coverage per decade of what this export holds
    mvs = []
    for m in mv.to_dict("records"):
        live = m["status"] == "open"
        mine = [e for e in sets if any(x["movement"] == m["alias"] for x in e["movements"])]
        yrs = [e["year"] for e in mine if e["year"]]
        mvs.append({"alias": m["alias"], "name": m["name"], "status": m["status"], "target_lang": m["target_lang"],
                    "source_langs": m["source_langs"].split(),
                    "span": {"start": int(m["span_start"]) if m["span_start"] else None,
                             "end": int(m["span_end"]) if m["span_end"] else None,
                             "citation": m["span_citation"] or None},
                    "coverage_span": {"start": min(yrs), "end": max(yrs)} if yrs else None,
                    "sets": len(mine) if live else None,
                    "sets_per_decade": {str(k): v for k, v in sorted(Counter((e["year"] // 10) * 10 for e in mine
                                                                            if e["year"]).items())} if live else None,
                    "estimate": {"low": int(m["est_low"]) if m["est_low"] else None,
                                 "high": int(m["est_high"]) if m["est_high"] else None,
                                 "sign": "○", "source": m["est_source"] or None},
                    "peaks": [], "place": {"lat": float(m["lat"]), "lon": float(m["lon"])}, "note": m["note"]})
        if not m["span_citation"] and m["span_start"]:
            warnings.append(f"movement {m['alias']}: span without a citation")
    write_json(out / "movements.json", mvs)

    ch = ids[(ids.status != "active") | (ids.successor != "")]
    with open(out / "id_changes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["public_id", "type", "change", "successor", "date", "note"])
        for r in ch.itertuples():
            w.writerow([r.public_id, r.type, r.status, r.successor, r.released or r.minted, r.note])

    n_full = {"sets": len(sets), "persons": len(plist), "movements": len(mvs), "copies": len(copies)}
    fc = file_counts(n_full, S)
    fc["basis"] = "this export" if not a.sample else "this sample only: run the full export for the site's count"
    write_json(out / "files.json", fc)

    emic = Counter(e["emic_term"]["status"] + (" (" + e["emic_term"]["where"] + ")" if e["emic_term"].get("where")
                                               else "") for e in sets)
    rel = {"schema": SCHEMA, "built": time.strftime("%Y-%m-%d %H:%M"), "sample": a.sample or None,
           "seed": a.seed if a.sample else None, "inputs": inputs,
           "counts": {"sets": len(sets), "sets_in_no_movement": no_movement, "persons": len(plist), "copies": len(copies), "movements": len(mvs),
                      "layout_files": n_layout, "places": len(places_out),
                      "sets_on_map": sum(1 for e in sets if set(e["record_entity"].get("place_ids") or []) & set(places_out)),
                      "sets_by_catalogue": dict(Counter(e["catalogue"] for e in sets)),
                      "emic_term": dict(emic)},
           "publish": a.publish, "rule": "confident v1" if a.publish == "confident" else None,
           "held_back": {"total": sum(held_first.values()), "by_catalogue": dict(held_by_cat),
                         "by_first_reason": dict(held_first), "sets_with_reason": dict(held_any),
                         "reasons": HOLD},
           "left_out": dict(left_out), "warnings": warnings[:200], "n_warnings": len(warnings),
           "files": {"written": sum(1 for _ in out.rglob("*") if _.is_file()) + 1}}
    write_json(out / "release.json", rel)
    print(json.dumps({k: rel[k] for k in ("counts", "held_back", "left_out", "n_warnings", "files")}, ensure_ascii=False,
                     indent=1, default=str)[:3000])
    print(f"files at full scale: page per entity {fc['page_per_entity']['total']:,}, "
          f"templates and shards {fc['templates_and_shards']['total']:,} ({fc['basis']})")
    if a.sample:
        n_all_line = f"sample of {len(sets):,} from {n_all:,} sets"
        print(n_all_line)
    print(f"→ {out.relative_to(ROOT)} in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
