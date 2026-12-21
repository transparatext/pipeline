"""Prototype of the public site (PUBLIC.md §5 P2). Throwaway: real VD18 paratext-sets rendered as the public site might
show them, to design against before S1 (data model) and S8 (design).

**Copies page images** (800 px strips in `img/`), unlike the site, which loads them from the library (D88). Keep its
artifact private; never publish this output (legal audit 1, §4.4).

    uv run python -m public.prototype.build              # → public/prototype/build/ (index.html + img/, git-ignored)
    uv run python -m public.prototype.build --n 48 --seed 20261214    # the sample (these are the defaults)
    uv run python -m public.prototype.build --texts <file.jsonl.gz>   # sets from another texts file
    uv run python -m public.prototype.build --export-lines --skip-hosts <as the cloud build>
        # laptop: the sample's line positions from cache/ocr -> lines_sample.json.gz (committed), which a build on a
        # machine without the cache (the cloud) reads (D71)

v4 (2026-12-14, David chose "widen the prototype to real data"): every VD18 paratext-set is in the browse list and
has a record page (catalogue, persons, the set's parts, how sure each step is); a random sample (fixed seed, topped up
with the hard cases: uncertain ends, title pages from the weakest rule, failed pages, many parts) also carries its
scans and text. Any library, not only MDZ: IIIF, METS (Jena, Freiburg) and HAB's facsimile lists. Coverage per decade
(identified → copy → pages read → set) comes along, so that every count can show its denominator (PUBLIC.md §2.5).

Per sampled set: the title page and the set's pages as images (≤ MAX_IMG per set) with their OCR text and, where the
library's OCR has them, line positions; the rights of the scan; who or what did each step. No genre-move codes (D62).

Images: the real site shows scans through IIIF from the library's server (D59). The artifact viewer this prototype is
published to refuses remote images, so the build downloads the pages it shows (800 px) into cache/public_proto/ and
ships them beside the page; the IIIF references stay in the data. $0, no model calls.
"""
from __future__ import annotations

import argparse
import difflib
import gzip
import hashlib
import io
import json
import random
import re
import shutil
import signal
import time
from pathlib import Path

import pandas as pd
from PIL import Image

from pipeline import ocr_lines
from pipeline.llm import progress
from resolver import net, rights
from resolver.mdz_pages import OCR
from resolver.survey import (
    CACHE,
    get,
    is_mets,
    ocr_page,
    parse_facsimile,
    parse_manifest,
    parse_mets_pages,
)

from . import extra

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
HERE = Path(__file__).resolve().parent
OUT = HERE / "build"
IMG_CACHE = CACHE / "public_proto"
LINES_SAMPLE = HERE / "lines_sample.json.gz"      # the sample's line files, exported on the laptop (--export-lines)
_SAMPLE_LINES: dict | None = None


def sample_lines() -> dict:
    global _SAMPLE_LINES
    if _SAMPLE_LINES is None:
        _SAMPLE_LINES = json.loads(gzip.decompress(LINES_SAMPLE.read_bytes())) if LINES_SAMPLE.exists() else {}
    return _SAMPLE_LINES
INTERIM = ROOT / "data" / "interim"
WIDTH = 800
SET_LIMIT = 240         # seconds a sampled set may take to fetch (a hanging library: the set is left out, said so)
MAX_IMG = 12            # scans carried per sampled set; later pages show their text and a link to the library
LANG = {"eng": "English", "fre": "French", "ita": "Italian", "dut": "Dutch", "lat": "Latin", "ger": "German",
        "spa": "Spanish", "por": "Portuguese", "dan": "Danish", "swe": "Swedish", "gre": "Greek", "grc": "Greek",
        "heb": "Hebrew", "pol": "Polish", "rus": "Russian", "cze": "Czech", "hun": "Hungarian", "ara": "Arabic",
        "nor": "Norwegian", "fry": "Frisian", "ice": "Icelandic", "per": "Persian", "tur": "Turkish",
        "chi": "Chinese", "syr": "Syriac", "wel": "Welsh", "gle": "Irish", "fin": "Finnish", "est": "Estonian",
        "lav": "Latvian", "lit": "Lithuanian", "slv": "Slovenian", "hrv": "Croatian", "srp": "Serbian",
        "rum": "Romanian", "arm": "Armenian", "geo": "Georgian", "san": "Sanskrit", "cop": "Coptic",
        "eth": "Ethiopic", "egy": "Egyptian", "ota": "Ottoman Turkish", "mnc": "Manchu", "lap": "Sami", "smi": "Sami", "wen": "Sorbian", "mul": "several languages",
        "und": "undetermined", "zxx": "no language"}
TYPE = {"note_to_reader": "Note to the reader", "preface": "Preface", "dedication": "Dedication", "postface": "Postface",
        "note": "Note", "introduction": "Introduction"}
ROLE = {"translator": "the translator", "author": "the author", "editor": "the editor", "publisher": "the publisher",
        "unknown": "unknown"}
LIBRARY = {  # manifest host → holding library (the scan's maker)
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
}
# hard cases a design must show; the sample is topped up until each has at least this many
HARD = {"uncertain_end": ("the end of a part is uncertain", 4), "imprint": ("title page told by its text only, weakly (imprint rule; D76 profile score < 10)", 4),
        "failed": ("a page could not be fetched", 3), "many_parts": ("three or more parts", 3),
        "earlier": ("starts earlier than detected (D64)", 3), "no_translator": ("translator not identified", 4),
        "long": ("longer than the scans carried", 2)}


def lang_name(code: str) -> str:
    code = str(code or "").split("|")[0].strip().rstrip(".")
    return LANG.get(code, code)


def library(manifest: str) -> str:
    host = manifest.split("/")[2] if "//" in manifest else ""
    return LIBRARY.get(host, host)


def ids() -> dict:
    reg = pd.read_csv(ROOT / "data" / "ids" / "public_ids.csv", dtype=str, keep_default_na=False)
    return {(r.type, r.anchor): r.public_id for r in reg.itertuples()}


def flags(s: pd.Series, tr: str) -> list[str]:
    """The hard-case flags of a set (keys of HARD)."""
    f = []
    if s.uncertain_end == "True":
        f.append("uncertain_end")
    if s.title_page == "imprint" or (s.title_page == "profile" and float(s.get("title_score") or 0) < 10):
        f.append("imprint")
    if s.n_failed not in ("", "0"):
        f.append("failed")
    if s.n_blocks.isdigit() and int(s.n_blocks) >= 3:
        f.append("many_parts")
    if "earlier" in s.starts.split():
        f.append("earlier")
    if tr != "yes":
        f.append("no_translator")
    if s.n_pages.isdigit() and int(s.n_pages) + 1 > MAX_IMG:
        f.append("long")
    return f


def sample(sets: pd.DataFrame, fl: dict, n: int, seed: int) -> dict[str, str]:
    """record_id → why it is in the sample: a random draw of n − (top-up room), then the hard cases topped up from
    the same random order. Fixed seed, so the sample is the same on every build."""
    order = list(sets.record_id)
    random.Random(seed).shuffle(order)
    base = max(1, n - 8)
    why = {r: "random draw" for r in order[:base]}
    for key, (label, k) in HARD.items():
        have = sum(key in fl[r] for r in why)
        for r in order[base:]:
            if have >= k or len(why) >= n + 8:
                break
            if r not in why and key in fl[r]:
                why[r] = f"added as a hard case: {label}"
                have += 1
    return why


def fetch_image(url: str, key: str) -> str:
    """A page image, cached, as a file name under img/ (IIIF service → 800 px; a plain image → resized here)."""
    name = f"{key}.jpg"
    path = IMG_CACHE / name
    if not path.exists():
        r = net.fetch(url)
        if r is None or not r.content:
            return ""
        try:
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
        except OSError:
            return ""
        if im.width > WIDTH:
            im = im.resize((WIDTH, round(im.height * WIDTH / im.width)))
        path.parent.mkdir(parents=True, exist_ok=True)
        im.save(path, quality=85)
    return name


def manifest_pages(man: str) -> tuple[list[dict], dict, str, bool]:
    """(pages, rights, the library's own page for the copy, whether page images are IIIF services) from a IIIF
    manifest, a METS file or a HAB list."""
    if is_mets(man):
        raw = get(man, "mets")
        pages, _ = parse_mets_pages(raw)
        return pages, rights.from_raw(raw, man), "", False
    if "diglib.hab.de" in man:
        raw = get(man, "facsimile")
        return parse_facsimile(raw), rights.from_raw(raw, man), man.rsplit("/", 1)[0] + "/start.htm", False
    raw = get(man, "iiif")
    m = json.loads(raw)
    pages, _ = parse_manifest(m)
    home = m.get("related") or m.get("homepage") or ""
    if isinstance(home, list):
        home = home[0] if home else ""
    if isinstance(home, dict):
        home = home.get("@id") or home.get("id") or ""
    return pages, rights.from_iiif(m), str(home), True


def same_text(a: str, b: str) -> bool:
    """Is the library OCR the text the pipeline read? (Else the pipeline used its own OCR: no positions shown.)"""
    wa, wb = a.split()[:120], b.split()[:120]
    return bool(wa) and difflib.SequenceMatcher(None, wa, wb).ratio() > 0.5


def page_lines(man: str, pg: dict, page: int, text: str) -> tuple[dict, str]:
    """(line positions, where the text comes from). The line file beside the cached text (D60); else MDZ's hOCR or
    the library's ALTO / hOCR, fetched once and kept only if it is the text the pipeline read; else the text alone."""
    plain = {"w": 0, "h": 0, "lines": [[0, 0, 0, 0, t] for t in text.split("\n") if t.strip()]}
    d = CACHE / "ocr" / re.sub(r"\W+", "_", man.split("//")[1])[:80]
    if (got := ocr_lines.load(d, page)) is not None and got.get("lines"):
        return got, "ocr"
    if (got := sample_lines().get(f"{d.name}/{page}")) and got.get("lines"):
        return got, "ocr"
    bsb = re.search(r"(bsb\d{8})", man)
    raw_got = None
    if bsb:
        raw = net.get_text(OCR.format(bsb=bsb.group(1), n=page + 1))
        raw_got = ocr_lines.hocr(raw) if raw else None
    elif pg.get("ocr_url"):
        try:
            _, raw_got = ocr_page(pg["ocr_url"], pg["ocr_format"])
        except (net.Busy, OSError, ValueError):   # a library that refuses: the text without positions
            raw_got = None
    if raw_got and raw_got.get("lines") and same_text(" ".join(ln[4] for ln in raw_got["lines"]), text):
        ocr_lines.save(d, page, raw_got)
        return raw_got, "library"
    return plain, "text"


_PERSONS: pd.DataFrame | None = None


def people_of(rid: str, meta: pd.Series) -> dict:
    """Authors, translator(s), other persons of a record from `pipeline.persons` (data/interim/persons_vd18*.csv),
    with GND facts where fetched. (v3 asked K10plus live, `extra.agents`; v4 reads the pipeline's own output: the
    same parse, no network, and it is what the site will be built from.)"""
    global _PERSONS
    if _PERSONS is None:
        _PERSONS = pd.read_csv(INTERIM / "persons_vd18.csv", dtype=str, keep_default_na=False)
    rows = _PERSONS[_PERSONS.record_id == rid]
    rec = pd.read_csv(INTERIM / "persons_vd18_records.csv", dtype=str, keep_default_na=False).set_index("record_id")
    how = rec.translator_how.get(rid, "")
    g = extra.gnd_facts()

    def person(r) -> dict:
        y = lambda v: int(v) if str(v).lstrip("-").isdigit() else None
        return {"name": r.name, "dates": r.dates, "born": y(r.born), "died": y(r.died), "gnd": r.gnd,
                "role": r.relator, "role_label": r.relator_label or r.role.replace("_", " "), "g": g.get(r.gnd or "")}
    pick = lambda *roles: [person(r) for r in rows.itertuples() if r.role in roles]
    pub = [r.name for r in rows.itertuples() if r.role == "printer_publisher"]
    return {"authors": pick("author"), "translators": pick("translator"),
            "others": pick("translator_candidate", "editor", "dedicatee", "other"),
            "publisher": meta.publisher or (pub[0] if pub else ""), "places": [],
            "translator_how": extra.persons.HOW_LABEL.get(how, how), "translator_how_code": how,
            "k10plus_ppn": rec.k10plus_ppn.get(rid, "")}


def clean_label(label: str, page: int) -> str:
    """A page label as printed ("VII", "12"); MDZ's "VII (0013)" as it is; a label without a number ("Seite - ",
    SLUB) → the scan image in brackets, as bibliographers mark an unnumbered page."""
    lab = re.sub(r"(?i)\b(seite|page|blatt|bl\.|s\.)\b|[-–]", " ", str(label or "")).strip()
    if re.search(r"\d", lab) or re.fullmatch(r"(?i)[ivxlcdm]+[rv]?", lab):
        return str(label).strip() if "(" in str(label) else lab
    return f"[{page + 1}]"


def record(rid: str, s: dict, srow: pd.Series, meta: pd.Series, k10: pd.Series | None, blocks: pd.DataFrame,
           pid: dict, why: str) -> dict:
    man = s["manifest"]
    pages, right, home, iiif = manifest_pages(man)
    key = hashlib.sha1(man.encode()).hexdigest()[:10]
    bsb = re.search(r"(bsb\d{8})", man)
    tpage = (s.get("title_page") or {}).get("page")
    want = ([tpage] if tpage is not None else []) + [p["page"] for b in s["blocks"] for p in b["pages"]]
    text = {p["page"]: p["text"] for b in s["blocks"] for p in b["pages"]}
    if tpage is not None:
        text[tpage] = s["title_page"].get("text", "")
    shown = []
    for k, p in enumerate(dict.fromkeys(want)):
        pg = pages[p] if p < len(pages) else {"label": "", "image": "", "canvas": ""}
        svc = pg.get("image", "")
        url = f"{svc.rstrip('/')}/full/{WIDTH},/0/default.jpg" if svc and iiif else svc
        img = fetch_image(url, f"{key}_{p:04d}") if url and k < MAX_IMG else ""
        lines, src = page_lines(man, pg, p, text.get(p, ""))
        viewer = f"https://www.digitale-sammlungen.de/de/view/{bsb.group(1)}?page={p + 1}" if bsb else (home or man)
        shown.append({"page": p, "label": clean_label(pg.get("label", ""), p), "img": img, "iiif": svc, "canvas": pg.get("canvas", ""),
                      "role": "title" if p == tpage and k == 0 else "text", "ocr": lines, "src": src,
                      "capped": bool(url) and k >= MAX_IMG, "viewer": viewer})
    det = []
    for b in s["blocks"]:
        d0 = int(str(b.get("detected") or b["first_page"]).split("-")[0])   # the detection's own block (D64 may move it)
        row = blocks[(blocks.first_page <= d0) & (blocks.last_page >= d0)]
        r = row.iloc[0] if len(row) else None
        det.append({"pages": f"{b['first_page']}–{b['last_page']}", "first": b["first_page"], "last": b["last_page"],
                    "limits": "model" if b.get("bounds") == "applied" else "rules", "start": b.get("start", "detected"),
                    "type": TYPE.get(b["paratext_type"], b["paratext_type"]),
                    "writer": ROLE.get(b["writer_role"], b["writer_role"]), "end": b["end"],
                    "evidence": "" if r is None else str(r.evidence), "model": "" if r is None else str(r.model),
                    "verified": bool(r is not None and str(r.evidence_verified) in ("1", "1.0", "True")),
                    "prompt": "" if r is None else str(r.prompt_version), "run": "" if r is None else str(r.run_id)})
    title = (k10.k10plus_title if k10 is not None and k10.k10plus_title else meta.title)
    resp = k10.k10plus_resp if k10 is not None else ""
    ppns = str(k10.k10plus_ppns).split() if k10 is not None and isinstance(k10.k10plus_ppns, str) else []
    people = people_of(rid, meta)
    ppn = people.get("k10plus_ppn", ppns[0] if ppns else "")
    for d, b in zip(det, s["blocks"]):
        page = next((p for p in shown if p["page"] == b["first_page"]), None)
        d["heading"] = extra.heading([ln[4] for ln in (page or {}).get("ocr", {}).get("lines", [])])
    first_text = next((p for p in shown if p["role"] != "title"), shown[0] if shown else None)
    return {
        "pid": pid.get(("paratext_set", rid), ""), "rid": pid.get(("record", rid), ""),
        "cid": pid.get(("copy", man), ""), "record_id": rid, "vd18": rid.split(":", 1)[1], "vd_number": meta.vd_number,
        "title": title, "resp": resp, "authors": meta.authors, "contributors": meta.contributors,
        "place": meta.place, "publisher": meta.publisher, "year": meta.year, "pages_cat": meta.pages,
        "lang": LANG.get(meta.lang, meta.lang), "orig": lang_name(meta.orig_lang),
        "genre": meta.genre_terms, "manifest": man, "library": library(man), "home": home,
        "viewer": (first_text or {}).get("viewer", home or man),
        "rights": right, "pages": shown, "blocks": det, "people": people, "k10plus_ppn": ppn,
        "words": sum(len(p["text"].split()) for b in s["blocks"] for p in b["pages"]),
        "title_found_by": (s.get("title_page") or {}).get("found_by", ""),
        "volume_check": s.get("volume_check", ""), "text_version": s.get("version", ""),
        "n_failed": int(srow.n_failed or 0), "uncertain_end": srow.uncertain_end == "True", "why": why,
    }


def decade(y: str) -> int | None:
    return int(y) // 10 * 10 if str(y).isdigit() and 1700 <= int(y) <= 1809 else None


def coverage(meta: pd.DataFrame, sets: pd.DataFrame) -> dict:
    """Per decade, VD18: translations identified → a digitized copy found → front pages read → a paratext-set, by the
    funnel's own definitions (scripts/funnel.py steps 1, 2, 3a, 4), so the two never disagree."""
    from scripts import funnel
    vd = meta[meta.source == "VD18"]
    c = funnel.csv("vd18_copies")
    copy = set(c[c.url != ""].record_id)
    read = funnel.read_and_detected("vd18")[0]
    have = set(sets.record_id)
    rows = {}
    for rid, y in vd.year.items():
        d = decade(y)
        k = d if d is not None else "no year"
        n = rows.setdefault(k, [0, 0, 0, 0])
        n[0] += 1
        n[1] += rid in copy
        n[2] += rid in read
        n[3] += rid in have
    keys = sorted(k for k in rows if k != "no year") + (["no year"] if "no year" in rows else [])
    tot = [sum(rows[k][i] for k in keys) for i in range(4)]
    return {"steps": ["identified as translations in VD18", "a digitized copy found", "front pages read",
                      "a translator's paratext-set found"],
            "rows": [[k, *rows[k]] for k in keys], "total": tot}


def index(sets: pd.DataFrame, meta: pd.DataFrame, k10: pd.DataFrame, pid: dict, fl: dict, why: dict) -> dict:
    """One compact row per VD18 paratext-set, for browsing and the light record pages."""
    pr = pd.read_csv(INTERIM / "persons_vd18_records.csv", dtype=str, keep_default_na=False).set_index("record_id")
    pe = pd.read_csv(INTERIM / "persons_vd18.csv", dtype=str, keep_default_na=False)
    authors = pe[pe.role == "author"].groupby("record_id").name.apply(lambda x: " | ".join(dict.fromkeys(x)))
    pl = pd.read_csv(INTERIM / "places_vd18.csv", dtype=str, keep_default_na=False).drop_duplicates("record_id") \
        .set_index("record_id")
    fields = ["pid", "rid", "recid", "year", "title", "resp", "author", "translator", "tr_id", "tr_how", "tp_names", "place",
              "place_raw", "publisher", "orig", "library", "manifest", "ppn", "vd", "n_pages", "words", "types",
              "pages", "title_page", "vol", "flags", "sample"]
    rows = []
    for s in sets.itertuples():
        rid = s.record_id
        m = meta.loc[rid] if rid in meta.index else None
        k = k10.loc[rid] if rid in k10.index else None
        p = pr.loc[rid] if rid in pr.index else None
        title = (k.k10plus_title if k is not None and k.k10plus_title else (m.title if m is not None else ""))
        rows.append([
            pid.get(("paratext_set", rid), ""), pid.get(("record", rid), ""), rid,
            int(m.year) if m is not None and str(m.year).isdigit() else None,
            re.sub(r"\s+", " ", str(title)).strip(), "" if k is None else k.k10plus_resp,
            authors.get(rid, "" if m is None else m.authors.split("|")[0].strip()),
            "" if p is None else p.translators, "" if p is None else p.translator_identified,
            "" if p is None else p.translator_how, "" if p is None else p.title_page_names,
            pl.place[rid] if rid in pl.index else "", "" if m is None else m.place,
            "" if m is None else m.publisher, lang_name("" if m is None else m.orig_lang), library(s.manifest),
            s.manifest, "" if p is None else p.k10plus_ppn, "" if m is None else m.vd_number,
            int(s.n_pages or 0), int(s.words or 0), s.types, s.pages, s.title_page, s.volume_check, fl[rid],
            int(rid in why)])
    return {"fields": fields, "rows": sorted(rows, key=lambda r: (r[3] or 0, r[4]))}     # year, title


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", type=Path, default=INTERIM / "tp_texts" / "vd18_texts.jsonl.gz",
                    help="the paratext-set texts to read (default: the finished VD18 file)")
    ap.add_argument("--n", type=int, default=52, help="sets drawn at random for scans and text (≈ n + up to 8 hard cases)")
    ap.add_argument("--seed", type=int, default=20261214)
    ap.add_argument("--skip-hosts", default="", help="manifest hosts to leave out of the sample (comma-separated), "
                    "e.g. collections.thulb.uni-jena.de from a cloud machine, where Jena answers with challenges")
    ap.add_argument("--export-lines", action="store_true", help=f"only write the sample's line files from cache/ocr "
                    f"to {LINES_SAMPLE.name} (laptop), then stop")
    a = ap.parse_args()
    t0 = time.time()

    def too_slow(*_):
        raise TimeoutError(f"over {SET_LIMIT}s")
    signal.signal(signal.SIGALRM, too_slow)
    meta = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, keep_default_na=False, low_memory=False) \
        .set_index("record_id")
    k10 = pd.read_csv(INTERIM / "vd18_resolve.csv", dtype=str, keep_default_na=False).set_index("record_id")
    blocks = pd.read_csv(INTERIM / "vd18_detect_blocks.csv", low_memory=False)
    for f in ("vd18_ocr_detect_blocks", "vd18_ocr_libs_detect_blocks", "vd18_sbb_detect_blocks"):
        if (INTERIM / f"{f}.csv").exists():
            blocks = pd.concat([blocks, pd.read_csv(INTERIM / f"{f}.csv", low_memory=False)], ignore_index=True)
    sets = pd.read_csv(INTERIM / "tp_texts" / "vd18_sets.csv", dtype=str, keep_default_na=False)
    trid = pd.read_csv(INTERIM / "persons_vd18_records.csv", dtype=str, keep_default_na=False) \
        .set_index("record_id").translator_identified
    fl = {s.record_id: flags(s, trid.get(s.record_id, "")) for _, s in sets.iterrows()}
    skip = {h.strip() for h in a.skip_hosts.split(",") if h.strip()}
    pool = sets[~sets.manifest.str.split("/").str[2].isin(skip)]
    why = sample(pool, fl, a.n, a.seed)
    print(f"prototype: {len(sets):,} sets in the list; {len(why)} with scans and text; "
          + progress(0, len(why), t0), flush=True)
    texts = {}
    with gzip.open(a.texts, "rt", encoding="utf-8") as f:
        for line in f:
            m = re.match(r'\{"record_id": "([^"]+)", "manifest": "([^"]+)"', line)
            if m and m.group(1) in why:
                s = json.loads(line)
                if s["manifest"] == sets.set_index("record_id").manifest.get(s["record_id"]):
                    texts[s["record_id"]] = s
    if a.export_lines:
        from pipeline.line_positions import set_pages
        got, n = {}, 0
        for rid, s in texts.items():
            d = CACHE / "ocr" / re.sub(r"\W+", "_", s["manifest"].split("//")[1])[:80]
            for p in set_pages(s):
                n += 1
                if (x := ocr_lines.load(d, p)) and x.get("lines"):
                    got[f"{d.name}/{p}"] = x
        LINES_SAMPLE.write_bytes(gzip.compress(json.dumps(got, ensure_ascii=False, separators=(",", ":")).encode(),
                                               mtime=0))
        print(f"→ {LINES_SAMPLE.relative_to(ROOT)}: line positions for {len(got)} of {n} sample pages; commit it")
        return
    pid = ids()
    srows = sets.set_index("record_id")
    out = []
    for i, rid in enumerate(why, 1):
        if rid not in texts:
            print(f"  {rid}: no text in {a.texts.name}; left out")
            continue
        b = blocks[(blocks.record_id == rid) & (blocks.manifest == texts[rid]["manifest"])]
        signal.alarm(SET_LIMIT)            # a library that hangs (the polite fetch waits for it): leave the set out
        try:
            out.append(record(rid, texts[rid], srows.loc[rid], meta.loc[rid], k10.loc[rid] if rid in k10.index else None,
                              b, pid, why[rid]))
        except (net.Busy, OSError, ValueError, KeyError, IndexError, TimeoutError) as e:  # one library down
            print(f"  {rid}: left out ({type(e).__name__}: {str(e)[:120]})")
        finally:
            signal.alarm(0)
        print("  " + progress(i, len(why), t0), flush=True)
    data = {"built": time.strftime("%Y-%m-%d"), "texts": a.texts.name, "seed": a.seed, "max_img": MAX_IMG,
            "skipped_hosts": sorted(LIBRARY.get(h, h) for h in skip),
            "map": extra.map_data(meta, sets[["record_id"]]), "coverage": coverage(meta, sets),
            "index": index(sets, meta, k10, pid, fl, {r["record_id"] for r in out}),
            "hard": {k: v[0] for k, v in HARD.items()},
            "records": sorted(out, key=lambda r: str(r["year"]))}
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "img").mkdir(parents=True)
    for r in out:
        # one image per set: its pages stacked (the page shows one by cropping), so the preview is ~50 files, not ~400
        ims = [(p, Image.open(IMG_CACHE / p["img"]).convert("RGB")) for p in r["pages"] if p["img"]]
        if not ims:
            continue
        ims = [(p, im if im.width == WIDTH else im.resize((WIDTH, round(im.height * WIDTH / im.width)))) for p, im in ims]
        total = sum(im.height for _, im in ims)
        strip, y = Image.new("RGB", (WIDTH, total), "white"), 0
        name = ims[0][0]["img"].split("_")[0] + ".jpg"
        for p, im in ims:
            strip.paste(im, (0, y))
            p["img"] = name
            p["crop"] = [y, im.height, total, WIDTH]           # top, height, strip height, width (px)
            y += im.height
        strip.save(OUT / "img" / name, quality=52, optimize=True, progressive=True)
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = (HERE / "template.html").read_text(encoding="utf-8").replace("/*DATA*/null", js)
    (OUT / "index.html").write_text(html, encoding="utf-8")
    n_img = sum(1 for _ in (OUT / "img").iterdir())
    mb = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1e6
    print(f"→ {OUT.relative_to(ROOT)}/index.html + {n_img} images ({mb:.0f} MB); {len(out)} sets with scans; "
          f"$0 (no model calls)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
