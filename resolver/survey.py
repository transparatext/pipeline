"""Stage 3 (survey): digitized copy -> IIIF manifest -> page list, table of contents, existing OCR of the
front matter (and the last pages), with preface keywords marked. No page images are downloaded (D18).

    uv run python -m resolver.survey --copies data/interim/vd18_copies.csv --limit 10

Per library, a small rule finds the manifest from the copy link; everything after that is generic
IIIF Presentation v2/v3. Existing OCR comes as hOCR (MDZ) or ALTO (SBB, Göttingen, many others).

Outputs:
    data/interim/survey_copies.csv   one row per copy: manifest, pages, has TOC, has OCR, TOC labels
    data/interim/survey_pages.csv    one row per surveyed page: label, TOC section, keyword hits, n words
    cache/ocr/<copy_key>/<page>.txt  OCR text of surveyed pages (git-ignored)
Polite: one request per second per run; everything cached in cache/iiif/ and cache/ocr/.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import os
import json
import re
import time
from urllib.parse import unquote
from pathlib import Path

import pandas as pd
import requests

from pipeline import ocr_lines
from resolver import net, rights

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
CACHE = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache"))
OUT_COPIES = ROOT / "data" / "interim" / "survey_copies.csv"
OUT_PAGES = ROOT / "data" / "interim" / "survey_pages.csv"
UA = "transparatext/0.1 (research project on translators' prefaces; polite IIIF client)"
PAUSE = 1.0
FRONT_MAX, BACK_N = 40, 10

# Paratext keywords (OCR-tolerant: ſ/f/s, ü/u/ue; Fraktur V read as B by Tesseract, "Borbericht": D43). Hits are hints
# for stage 4, not decisions.
KEYWORDS = {
    "vorrede": r"(?i)\b[vb]orr[eé]de",
    "vorbericht": r"(?i)\b[vb]orbericht",
    "vorerinnerung": r"(?i)\b[vb]orerinnerung",
    "vorwort": r"(?i)\b[vb]orwort",
    "einleitung": r"(?i)\beinleitung",
    "zueignung": r"(?i)\bzueignung|\bzuschrift|\bdedicat|\bwidmung",
    "nachrede": r"(?i)\bnachrede|\bnachschrift|\bnachwort|\bnachbericht",
    "an_den_leser": r"(?i)\b(?:an\s+den|geneigter|g[üu]e?nstiger|geehrter)\s+le[sſf]er",
    "uebersetzer": r"(?i)(?:[üu]e?|ue)ber[sſf]e[tzßſfgkh]{1,2}er",
    "uebersetzung": r"(?i)(?:[üu]e?|ue)ber[sſf](?:e[tzßſfgkh]{1,2}|ch)ung",
    "praefatio": r"(?i)\bpr(?:ae|æ)fatio|\bpréface|\bpreface",
    "nachricht": r"(?i)\b(?:vorl[äa]ufige\s+)?nachricht(?:\s+an\s+den|\s+f[üu]r\s+den|\s+von\s+die|\s*\.|\s*$)",
    "erinnerung": r"(?i)\b(?:vorl[äa]ufige|n[öo]thige|kurze)\s+erinnerung|\banmerkung\s+des\s+[üu]e?ber",
}
KW = {k: re.compile(v) for k, v in KEYWORDS.items()}

_last: dict[str, float] = {}
_lock = __import__("threading").Lock()


def _pause(url: str) -> None:
    """At most one request per PAUSE seconds per host (threads share this)."""
    host = url.split("/")[2]
    while True:
        with _lock:
            wait = PAUSE - (time.time() - _last.get(host, 0.0))
            if wait <= 0:
                _last[host] = time.time()
                return
        time.sleep(wait)


def get(url: str, kind: str, cache: bool = True) -> str | None:
    """GET with cache + politeness (resolver.net, D26). Returns text, or None on 404. `cache=False` for bulky
    raw OCR (ALTO/hOCR): only the extracted text is kept (cache/ocr/)."""
    path = CACHE / kind / (hashlib.sha256(url.encode()).hexdigest()[:24]) if cache else None
    return net.get_text(url, path)


def final_url(url: str) -> str:
    """Follow redirects (URN/PURL resolvers) once; cached."""
    path = CACHE / "redirects" / hashlib.sha256(url.encode()).hexdigest()[:24]
    if path.exists():
        cached = path.read_text(encoding="utf-8")
        if net.CHALLENGE not in cached and "nbn-resolving.org" not in cached:   # a guard's challenge page (before
            # D40), the URN resolver's details page or the URN itself (a failed lookup, cached before 2026-12-06)
            return cached
    r = net.fetch(url)
    final = r.url if r is not None else url
    if "nbn-resolving.org/gui/urn-details" in final:      # the URN resolver now and then shows its details page
        time.sleep(2)                                     # instead of redirecting (2026-12-06): ask once more,
        r = net.fetch(url)                                # and never cache the details page as a destination
        final = r.url if r is not None else url
        if "nbn-resolving.org/gui/urn-details" in final:
            return final
    if r is not None and net.CHALLENGE not in final and "nbn-resolving.org" not in final:   # only real destinations
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(final, encoding="utf-8")
    return final


# ---------------------------------------------------------------- manifest rules per library

JENA = "https://collections.thulb.uni-jena.de"


def redirect_location(url: str) -> str:
    """Where a resolver points (the Location of its redirect), without following it; cached. '' if it points
    nowhere (404)."""
    path = CACHE / "redirects" / ("loc_" + hashlib.sha256(url.encode()).hexdigest()[:24])
    if path.exists():
        return path.read_text(encoding="utf-8")
    r = net.fetch(url, follow=False)
    loc = r.headers.get("Location", "") if r is not None and 300 <= r.status_code < 400 else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(loc, encoding="utf-8")
    return loc


def jena_mets_url(urn: str) -> str | None:
    """ThULB Jena (MyCoRe, behind a behaviour-based guard: resolver.net GUARDED). Two URNs per copy (2026-12-03):
    - `urn:nbn:de:urmel-dfg-…` points (via nbn-resolving.org) at the DFG viewer with the METS URL in `tx_dlf[id]`:
      read from the redirect alone, no request to Jena (also for copies the plain URN does not resolve);
    - `urn:nbn:de:urmel-…` leads to /receive/<object>?derivate=<derivate> on collections.thulb.uni-jena.de or
      dhb.thulb.uni-jena.de (Gotha/Erfurt holdings) -> the derivate's METS on that same host (DFG-Viewer profile:
      pages, ALTO full text where present, logical sections). Jena's own /resolve/urn/ gives 404 for these URNs."""
    from urllib.parse import parse_qs, urlsplit
    if urn.startswith("urn:nbn:de:urmel-dfg-"):
        loc = redirect_location(f"https://nbn-resolving.org/{urn}")
        ids = parse_qs(urlsplit(loc).query).get("tx_dlf[id]") or []
        mets = next((i for i in ids if "MCRMETSServlet" in i), "")
        return mets.replace("http://", "https://") or None
    u = final_url(f"https://nbn-resolving.org/{urn}")
    host = urlsplit(u).netloc
    if not host.endswith("thulb.uni-jena.de"):
        return None                                 # nbn-resolving does not know the URN: nothing to ask Jena
    m = re.search(r"derivate=([A-Za-z0-9_.-]+)", u)
    if not m:
        page = get(u, "html") or ""
        m = re.search(r"\b([A-Za-z]+_derivate_\d+)\b", page)
    return f"https://{host}/servlets/MCRMETSServlet/{m.group(1)}?XSL.Style=dfg" if m else None


def is_mets(url: str) -> bool:
    """A METS file (DFG-Viewer profile) in place of a IIIF manifest: ThULB Jena, UB Freiburg, the DDB's copy of a
    library's METS (`ddb_mets`)."""
    return ("MCRMETSServlet" in url or url.rstrip("/").endswith("/mets") or url.startswith(DDB_RECORD.split("{")[0])
            or bool(re.search(r"/mets/[^/?#]+\.xml$", url)) or "bib-bvb.de/" in url    # Kitodo (WLB), Bavaria (D74)
            or bool(re.search(r"/mets/urn:[^/?#]+$", url))          # WLB without .xml (D85)
            or "/xml/metsmods/" in url                              # Deutsches Museum (D85)
            or ("verb=GetRecord" in url and "metadataPrefix=mets" in url))   # OAI METS (LB Oldenburg, D85)


# ---------------------------------------------------------------- the DDB's copy of a library's METS (2026-12-14)
# Visual Library sites behind a bot wall (Düsseldorf, Oldenburg, Paderborn, dilibri; Frankfurt answers 403) and
# libraries without a rule (Hamburg) deliver their METS to the Deutsche Digitale Bibliothek, whose API the cloud and
# the laptop reach: pages, images, logical types (preface, title_page) without opening the library's web pages (D40).
# The DDB index has the VD17/VD18 number, not the URN; the item's METS has the URN, so a find is kept only when the
# METS names the same VD number *and* the same copy (its URN or PPN). 38 of 40 walled VD18 books found (2026-12-14).
DDB_SEARCH = "https://api.deutsche-digitale-bibliothek.de/2/search/index/search/select"
DDB_RECORD = "https://api.deutsche-digitale-bibliothek.de/2/items/{id}/source/record"
DDB_FIRST = re.compile(r"urn:nbn:de:(?:hbz:061|gbv:45|hbz:466|0128|hebis:30|hbz:6:|gbv:ha33)|sub\.uni-hamburg\.de|"
                       r"ulb\.hhu\.de|lb-oldenburg\.de|uni-paderborn\.de|dilibri\.de|ub\.uni-frankfurt\.de|"
                       r"blb-karlsruhe\.de|dombibliothek-koeln\.de|ulb\.uni-muenster\.de|francke-halle\.de", re.I)
# (laptop probe 2026-12-14: Karlsruhe, Köln Dombibliothek, Münster, Franckesche Stiftungen and Hamburg's viewer serve
# bot-check pages too; the images the DDB's METS points to answered everywhere: Düsseldorf, Oldenburg, Paderborn,
# dilibri, Hamburg's pic.sub, Francke)


def _vd_norm(x: str) -> str:
    return re.sub(r"^VD1[78]\s*", "", x.strip(), flags=re.I).upper().replace(" ", "")


def copy_ids(urls: list[str]) -> list[re.Pattern]:
    """What names this copy in a METS file: its URN(s) and the PPN(s) in its links (a URN may append a check digit to
    a PPN: Hamburg's urn:nbn:de:gbv:18-5-PPN10247085439 for PPN1024708543)."""
    out = []
    for u in urls:
        for urn in re.findall(r"urn:nbn:[\w:.-]+", u, re.I):
            out.append(re.compile(re.escape(urn.rstrip(".-")) + r"(?![\w])", re.I))
        for ppn in re.findall(r"PPN[\dX]{6,}", u, re.I):
            out.append(re.compile(re.escape(ppn) + r"[\dX]?(?![\w])", re.I))
    return out


def ddb_mets(copy: dict) -> str | None:
    """The DDB's METS of this very copy (URL of its record), or None. Needs the record's VD number (`vd`)."""
    vd = _vd_norm(copy.get("vd") or "")
    ids = copy_ids([copy.get("url") or "", *(copy.get("alt") or [])])
    if not vd or not ids:
        return None
    from urllib.parse import urlencode
    q = urlencode({"q": f'"{vd}"', "fq": "type_fct:mediatype_003", "rows": 10, "fl": "id", "wt": "json"})
    found = get(f"{DDB_SEARCH}?{q}", "ddb")
    for doc in (json.loads(found)["response"]["docs"] if found else []):
        murl = DDB_RECORD.format(id=doc["id"])
        xml = get(murl, "iiif") or ""
        if not re.search(r'TYPE="page"', xml, re.I):    # a multi-volume parent's METS has no pages (Oldenburg)
            continue
        idents = re.findall(r"<(?:\w+:)?(?:identifier|recordIdentifier)\b([^>]*)>([^<]*)<", xml)
        if not any(re.search(r'type="vd1[78]"', a, re.I) and _vd_norm(v) == vd for a, v in idents):
            continue
        if any(rx.search(v) for _, v in idents for rx in ids):
            return murl
    return None


def heidelberg_name(copy_url: str) -> str:
    """UB Heidelberg's diglit name of a copy, without opening any of its web pages (2026-12-08: the viewer and the
    METS files serve Anubis's bot check, the IIIF manifests do not): from the link itself, or from the Location of
    the URN or DOI resolver's redirect. A multi-volume parent ('…ga', no pages) becomes its first volume (D21)."""
    if m := re.search(r"digi\.ub\.uni-heidelberg\.de/diglit/([^/?#]+)", copy_url):
        name = m.group(1)
    elif m := (re.search(r"(urn:nbn:de:bsz:16-diglit-[^?#\s/]+)", copy_url)
               or re.search(r"(10\.11588/diglit\.[^?#\s/]+)", copy_url)):
        res = "https://doi.org/" if m.group(1).startswith("10.") else "https://nbn-resolving.org/"
        loc = redirect_location(res + m.group(1))
        if not (m := re.search(r"digi\.ub\.uni-heidelberg\.de/diglit/([^/?#]+)", loc)):
            return ""
        name = m.group(1)
    else:
        return ""
    return name[:-2] + "bd1" if name.endswith("ga") else name


def manifest_url(copy_url: str) -> str | None:
    copy_url = re.sub(r"epnresolver\?id(\d+)=$", r"epnresolver?id=\1", copy_url)   # HAAB links as catalogued (400)
    if HALLE.search(copy_url):          # ULB Halle (D83): never its web pages (bot wall); OAI METS -> IIIF manifest
        from resolver import halle_harvest
        return halle_harvest.manifest_for(copy_url)
    if m := re.search(r"(urn:nbn:de:urmel[^?#\s/]*)", copy_url):              # ThULB Jena: METS, not IIIF
        return jena_mets_url(m.group(1))
    if m := re.search(r"diglib\.hab\.de/(drucke|mss)/([^/?#]+)", copy_url):   # HAB: no IIIF; TEI image list
        return f"https://diglib.hab.de/{m.group(1)}/{m.group(2)}/facsimile.xml"
    if m := re.search(r"(bsb\d{8})", copy_url):  # MDZ: the id is in the URN, no need to resolve
        return f"https://api.digitale-sammlungen.de/iiif/presentation/v2/{m.group(1)}/manifest"
    if m := re.search(r"(urn:nbn:de:gbv:9-[^?#\s/]+)", copy_url):            # UB Greifswald (Digitale Bibliothek MV)
        # nbn-resolving.org mostly answers with its details page for these URNs (2026-12-07: 3 of 6); the
        # library's own viewer resolves them: /viewer/resolver?urn=... -> /viewer/image/<PPN>/...
        loc = redirect_location(f"https://www.digitale-bibliothek-mv.de/viewer/resolver?urn={m.group(1)}")
        if ppn := re.search(r"(PPN[\dX]+)", loc):
            return f"https://www.digitale-bibliothek-mv.de/viewer/api/v1/records/{ppn.group(1)}/manifest/"
    if "10.3931/e-rara" in copy_url or "e-rara.ch" in copy_url:              # e-rara (Swiss): IIIF id on its page
        page = get(final_url(copy_url), "html") or ""
        if m := re.search(r"i3f/v20/(\d+)/manifest", page):
            return f"https://www.e-rara.ch/i3f/v20/{m.group(1)}/manifest"
        return None
    if m := re.search(r"ABO[/_](?:%2B|\+)?Z(\d+)", copy_url):      # ÖNB Austrian Books Online (Google scans)
        # data.onb.ac.at/ABO/%2BZ<n> -> IIIF Presentation 2 (laptop, 2026-12-08); the cloud gets connection resets
        return f"https://iiif.onb.ac.at/presentation/ABO/+Z{m.group(1)}/manifest/"
    if hd := heidelberg_name(copy_url):     # before final_url: its web pages are behind Anubis, its IIIF is not
        return f"https://digi.ub.uni-heidelberg.de/diglit/iiif/{hd}/manifest.json"
    if rule := four_libraries(copy_url):    # WLB Stuttgart, LB Oldenburg, Deutsches Museum, UB Tübingen (D85)
        return rule[1]
    u = final_url(copy_url)
    if m := re.search(r"(bsb\d{8})", u):                                   # MDZ Munich
        return f"https://api.digitale-sammlungen.de/iiif/presentation/v2/{m.group(1)}/manifest"
    if "staatsbibliothek-berlin" in u and (m := re.search(r"PPN=?(PPN[\dX]+)|(PPN[\dX]+)", u)):
        return f"https://content.staatsbibliothek-berlin.de/dc/{m.group(1) or m.group(2)}/manifest"
    if "goettingen" in u:                                                   # SUB Göttingen (GDZ)
        if m := re.search(r"(PPN[\dX]+(?:_[\w.-]+)?)", u) or re.search(r"(PPN[\dX]+(?:_[\w.-]+)?)", copy_url):
            ppn, page = m.group(1), get(u, "html") or ""
            if "document not found" in page:
                return None
            if "Mehrbändig" in page:          # a multi-volume parent has no manifest (500): its first volume (D21)
                vols = [v for v in dict.fromkeys(re.findall(r"/id/(PPN[\dX]+(?:_[\w.-]+)?)", page)) if v != ppn]
                if vols:
                    ppn = vols[0]
            return f"https://manifests.sub.uni-goettingen.de/iiif/presentation/{ppn}/manifest"
        page = get(u, "html") or ""
        if m := re.search(r'https://manifests\.sub\.uni-goettingen\.de/[^"\' <]*manifest', page):
            return m.group(0)
    if "dl.ub.uni-freiburg.de/diglit/" in u:                                # UB Freiburg: no IIIF; METS
        return u.split("?")[0].rstrip("/").split("/diglit/")[0] + "/diglit/" + \
            u.split("/diglit/")[1].split("/")[0].split("?")[0] + "/mets"
    if m := re.search(r"rosdok[/_](ppn[\dX]+)", copy_url + " " + u, re.I):    # UB Rostock (RosDok)
        return f"https://rosdok.uni-rostock.de/iiif/presentation/rosdok_{m.group(1).lower()}/manifest"
    if "digi.ub.uni-heidelberg.de/diglit/" in u:                            # UB Heidelberg
        name = u.rstrip("/").split("/diglit/")[1].split("/")[0].split("?")[0]
        if name.endswith("ga"):       # 'Gesamtaufnahme' of a multi-volume work: no pages; its first volume (D21)
            name = name[:-2] + "bd1"
        return f"https://digi.ub.uni-heidelberg.de/diglit/iiif/{name}/manifest.json"
    if "digitale-bibliothek-mv.de" in u and (m := re.search(r"(PPN[\dX]+)", u)):  # Greifswald / MV
        return f"https://www.digitale-bibliothek-mv.de/viewer/api/v1/records/{m.group(1)}/manifest/"
    if "sachsen.digital" in u or "slub-dresden" in u:                       # SLUB Dresden
        if m := re.search(r"id(\d{6,}X?)", copy_url) or re.search(r"/(\d{6,}X?)", u):   # PPN: check digit may be X
            return f"https://iiif.slub-dresden.de/iiif/2/{m.group(1)}/manifest.json"
        page = get(u, "html") or ""
        if m := re.search(r"iiif\.slub-dresden\.de/iiif/2/(\d+X?)/manifest\.json", page):
            return "https://" + m.group(0)
        return None
    return generic_manifest(u, lambda: get(u, "html") or "")


# ULB Halle's copy links (handle, DOI 10.25673, URN gbv:3): resolver.halle_harvest, never final_url (Anubis, D40, D83)
HALLE = re.compile(r"opendata2?\.uni-halle\.de|10\.25673/|urn:nbn:de:gbv:3:", re.I)
# ---------------------------------------------------------------- four libraries with rules of their own (D85, 2026-12-21)
OLDENBURG = re.compile(r"urn:nbn:de:gbv:45:|lb-oldenburg\.de", re.I)
OLDENBURG_ID = re.compile(r"lb-oldenburg\.de/(?:\w+/)?(?:content/(?:titleinfo|pageview|structure)|download/\w+)/(\d+)")
WLB_PURL = re.compile(r"digital\.wlb-stuttgart\.de/purl/([\w-]+)")
DM_ITEM = re.compile(r"digital\.deutsches-museum\.de/(?:item|\w\w/digital-catalogue/library-object)/(BV\d+)", re.I)
DM_METS = re.compile(r"""["'](/xml/metsmods/[^"'\s<>]+\.xml)["']""")
OPENDIGI = re.compile(r"opendigi\.ub\.uni-tuebingen\.de/opendigi/(?!image/|api/)([\w.-]+)")
URN_DETAILS = re.compile(r"urn:nbn:de:bsz:(?:21-dt|24-digibib)-[\w-]+", re.I)
TUE_IDB = re.compile(r"idb\.ub\.uni-tuebingen\.de/diglit/([\w.-]+)")


def four_libraries(copy_url: str) -> tuple[str, str | None] | None:
    """(library, manifest or METS address) for the copy links of four libraries that had no rule (D85), or None.
    Each rule avoids the address a generic resolution would open:
    - **LB Oldenburg** (Visual Library): its web pages, the URN landing page included, are a bot check (D40); one
      such page closes the host for the run, images and all. The METS comes from its open OAI (resolver.oldenburg_oai,
      URN -> record); a link that names the record number directly needs no lookup. Never final_url.
    - **WLB Stuttgart** (Kitodo.Presentation): the purl answers 303 to an *http* address (refused by the cloud's
      proxy, an extra hop on the laptop); its https `resolve?docid=` lands on the viewer page, which links the METS
      (with or without `.xml`: 39 VD18 books failed on the missing `.xml`, 2026-12-14).
    - **Deutsches Museum**: `/item/<BV>` redirects to an http address; the https object page links the METS
      (`/xml/metsmods/DMM_<barcode>.xml`, Google's GBS profile, images on media.deutsches-museum.de, a IIIF image
      service). Its OCR files are named relative to nothing we can fetch: we OCR ourselves.
    - **UB Tübingen** (OpenDigi): the IIIF manifest is `/opendigi/<id>/manifest` (checked on one book, web search,
      2026-12-21; the host refused the cloud). The DDB's copy of its METS (D74) stays the fallback for VD books."""
    if (m := URN_DETAILS.search(copy_url)) and not (WLB_PURL.search(copy_url) or OPENDIGI.search(copy_url)):
        # Tübingen's and WLB's URNs: nbn-resolving.org shows its details page instead of redirecting (cloud and
        # laptop, 2026-12-14 and 2026-12-21: 13 MK books had no rule); the page names the library's address
        page = get(f"https://nbn-resolving.org/gui/urn-details?urn={m.group(0)}", "html") or ""
        target = OPENDIGI.search(page) or WLB_PURL.search(page)
        return four_libraries("https://" + target.group(0)) if target else None
    if OLDENBURG.search(copy_url):
        from resolver import oldenburg_oai
        if m := OLDENBURG_ID.search(copy_url):
            return "LB Oldenburg", oldenburg_oai.record_url(m.group(1))
        return "LB Oldenburg", oldenburg_oai.manifest_for(copy_url)
    if m := WLB_PURL.search(copy_url):
        u = final_url(f"https://digital.wlb-stuttgart.de/resolve?docid={m.group(1)}")
        return "WLB Stuttgart", generic_manifest(u, lambda: get(u, "html") or "")
    if m := DM_ITEM.search(copy_url):
        page = get(f"https://digital.deutsches-museum.de/de/digital-catalogue/library-object/{m.group(1).upper()}/",
                   "html") or ""
        x = DM_METS.search(page)
        return "Deutsches Museum", "https://digital.deutsches-museum.de" + x.group(1) if x else None
    if m := OPENDIGI.search(copy_url):
        return "UB Tübingen", f"https://opendigi.ub.uni-tuebingen.de/opendigi/{m.group(1)}/manifest"
    if m := TUE_IDB.search(copy_url):        # Tübingen's older DWork viewer, Heidelberg's software (1 VD17 book; unchecked)
        return "UB Tübingen", f"https://idb.ub.uni-tuebingen.de/diglit/iiif/{m.group(1)}/manifest.json"
    return None


GOOBI = re.compile(r"^(https?://[^/]+(?:/[\w.-]+)*?)/viewer/(?:image|fullscreen|metadata|toc|object|fulltext)/([^/?#]+)")
VISUAL_LIBRARY = re.compile(r"^(https?://[^/]+(?:/[\w.-]+)*?)/(?:\w+/)?content/(?:titleinfo|pageview|structure)/(\d+)")
PAGE_MANIFEST = [re.compile(r"(https?://[^\"'\s<>]+/i3f/v20/\d+/manifest)"),                   # Visual Library
                 re.compile(r"(https?://[^\"'\s<>]+/viewer/api/v1/records/[^/\"'\s<>]+/manifest/)"),  # Goobi viewer
                 re.compile(r"(https?://[^\"'\s<>]*iiif[^\"'\s<>]*/manifest(?:\.json)?)(?=[\"'\s<>&?#])")]
# no IIIF linked: a METS file (laptop probe 2026-12-14). Kitodo.Presentation (WLB Stuttgart: /mets/<URN>.xml, the URN
# ends in a check digit, so it is read off the page)
PAGE_METS = [re.compile(r"(https?://[^\"'\s<>]+/mets/[^\"'\s<>/]+?(?:\.xml)?)(?=[\"'\s<>]|$)")]   # .xml or not (D85)
DFG_VIEWER = re.compile(r"dfg-viewer\.de/(?:\w+/)?show/?\?[^\"'\s<>]*?(?:tx_dlf(?:\[|%5B)id|set(?:\[|%5B)mets)(?:\]|%5D)="
                        r"(https?(?::|%3A)[^&\"'\s<>]+)", re.I)
# The Bavarian libraries' DigiTool viewer (Erlangen, Eichstätt, Augsburg; digital.bib-bvb.de): its `dtlmets?pid=` is
# only a title snippet; the viewer page names a DFG-Viewer service for the book's METS (laptop probe, 2026-12-14)
BVB_VIEWER = "http://digital.bib-bvb.de/webclient/DeliveryManager?custom_att_2=simple_viewer&pid={pid}"
BVB_DFG = re.compile(r"https?://digipool\.bib-bvb\.de/bvb/DFGViewer/service\.pl\?svc=dfgviewer&(?:amp;)?partitiona=[\w-]+"
                     r"&(?:amp;)?pid=\d+")


def bvb_mets(service: str) -> str:
    """The METS behind the Bavarian DFG-Viewer service: the service sends the DFG-Viewer
    `show?set[mets]=…/DFGViewer/dfgmets.pl?partitiona=<ISIL>&pid=<n>` (laptop, 2026-12-14), so it is built directly."""
    q = dict(re.findall(r"(partitiona|pid)=([\w-]+)", service))
    return f"http://digipool.bib-bvb.de/bvb/DFGViewer/dfgmets.pl?partitiona={q['partitiona']}&pid={q['pid']}"


def generic_manifest(u: str, page) -> str | None:
    """Libraries with no rule of their own (2026-12-11: Weimar, Kiel, Hamburg, Leipzig, Düsseldorf, Oldenburg, WLB,
    Tübingen … — ≈ 2,500 VD and MK records): the software many German libraries share. Goobi viewer
    (`/viewer/image/<id>/` -> `/viewer/api/v1/records/<id>/manifest/`, as Greifswald), Visual Library
    (`/content/titleinfo/<id>` -> `/i3f/v20/<id>/manifest`, as e-rara), else a IIIF manifest linked on the landing
    page (`page` is called only then: one request)."""
    if m := GOOBI.search(u):
        return f"{m.group(1)}/viewer/api/v1/records/{m.group(2)}/manifest/"
    if m := VISUAL_LIBRARY.search(u):
        return f"{m.group(1)}/i3f/v20/{m.group(2)}/manifest"
    if "bib-bvb.de" in u and (pid := re.search(r"[?&]pid=(\d+)", u)):
        # the viewer address carries a session (`dvs=`) that expires: a cached one answers 500 (2026-12-15, 117 VD17
        # books); the delivery address with the pid alone opens a fresh viewer page
        text = get(BVB_VIEWER.format(pid=pid.group(1)), "html") or ""
        m = BVB_DFG.search(text)
        return bvb_mets(html.unescape(m.group(0))) if m else None
    text = page()
    if "bib-bvb.de" in u:
        m = BVB_DFG.search(text)
        return bvb_mets(html.unescape(m.group(0))) if m else None
    for rx in PAGE_MANIFEST:
        if m := rx.search(text):
            return html.unescape(m.group(1))
    if m := DFG_VIEWER.search(text):                  # a DFG-Viewer link names the METS (TU Darmstadt, 2026-12-14)
        return unquote(html.unescape(m.group(1)))
    for rx in PAGE_METS:
        if m := rx.search(text):
            return html.unescape(m.group(1))
    if (m := re.search(r"/i3f/v20/(\d+)", text)) and (base := re.match(r"https?://[^/]+", u)):
        return f"{base.group(0)}/i3f/v20/{m.group(1)}/manifest"
    return None


def mets_url(copy_url: str) -> str | None:
    """METS file with standardized logical types (DFG-Viewer profile), where known."""
    if HALLE.search(copy_url):          # ULB Halle (D83): the record's METS through OAI (cached by the harvest)
        from resolver import halle_harvest
        return halle_harvest.mets_for(copy_url)
    if heidelberg_name(copy_url):           # Heidelberg's METS is behind Anubis (2026-12-08): the manifest's TOC only
        return None
    u = final_url(copy_url)
    if "staatsbibliothek-berlin" in u and (m := re.search(r"(PPN[\dX]+)", u)):
        return f"https://content.staatsbibliothek-berlin.de/dc/{m.group(1)}.mets.xml"
    if "dl.ub.uni-freiburg.de/diglit/" in u or "digi.ub.uni-heidelberg.de/diglit/" in u:
        return u.split("?")[0].rstrip("/") + "/mets"
    return None


def xml_root(xml):
    """The root element of a METS answer. A few libraries send junk after the document (the Bavarian digipool's
    dtlmets, 2026-12-14: "junk after document element"): the first complete element is read, the rest dropped. An
    HTML page in place of the METS (a viewer, an error page) raises NotMets."""
    import xml.etree.ElementTree as ET
    data = xml.encode("utf-8") if isinstance(xml, str) else xml
    head = data.lstrip()[:300].lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        raise NotMets("an HTML page, not METS")
    parser, depth = ET.XMLPullParser(events=("start", "end")), 0
    try:
        parser.feed(data)
        for event, el in parser.read_events():          # events before the junk come first, then its ParseError
            depth += 1 if event == "start" else -1
            if depth == 0:
                return el                               # the first complete element: the document itself
        parser.close()
    except ET.ParseError as exc:
        raise NotMets(f"unreadable XML ({exc})") from exc
    raise NotMets("unreadable XML (no complete element)")


class NotMets(ValueError):
    """What came back where a METS file was expected is not one (an HTML page, broken XML)."""


def mets_el(root):
    """The <mets> element itself: the root, or the METS inside an OAI-PMH GetRecord answer (LB Oldenburg, D85)."""
    if root.tag.rsplit("}", 1)[-1] == "mets":
        return root
    return next((el for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "mets"), root)


def mets_children(xml: str) -> list[str]:
    """The METS addresses of the volumes a multi-volume work's METS points to (`mets:mptr` in its volume divisions),
    in their ORDER; [] for a METS with pages or none. A volume's own METS points *up* to its work from the work's
    division, which is not taken. WLB Stuttgart (Kitodo) and LB Oldenburg (Visual Library) write them so (D85)."""
    try:
        root = mets_el(xml_root(xml))
    except NotMets:
        return []

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    kids = []
    for div in root.iter():
        if local(div.tag) != "div":
            continue
        if div.get("TYPE", "").lower() in ("multivolume_work", "periodical", "newspaper", "year"):
            continue
        for ptr in div:
            if local(ptr.tag) == "mptr":
                href = next((v for k, v in ptr.attrib.items() if local(k) == "href"), "")
                if href.startswith("http"):
                    order = div.get("ORDER", "")
                    kids.append((int(order) if order.isdigit() else 10 ** 6 + len(kids), href))
    from resolver import oldenburg_oai
    return [oldenburg_oai.normalize(h) for _, h in sorted(kids)]


def mets_types(xml: str) -> dict[int, str]:
    """Physical page order (0-based) -> logical type(s) from a METS file ('title_page', 'preface' ...). Parsed as XML,
    so the attribute order in a library's METS does not matter (ThULB Jena writes them in another order than SBB)."""
    try:
        root = mets_el(xml_root(xml))
    except NotMets:
        return {}

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def attr(el, name: str) -> str:
        return next((v for k, v in el.attrib.items() if local(k) == name), "")

    order: dict[str, int] = {}
    logical: dict[str, str] = {}
    gbs_title: set[str] = set()         # Google's GBS profile (Deutsches Museum): page tags, no logical map (D85)
    for sm in root.iter():
        if local(sm.tag) != "structMap":
            continue
        kind = attr(sm, "TYPE").upper()
        for div in sm.iter():
            if local(div.tag) != "div":
                continue
            if kind == "PHYSICAL" and attr(div, "TYPE").lower() == "page":
                order[attr(div, "ID")] = len(order)
                if attr(root, "PROFILE") == "gbs" and "TITLE" in attr(div, "ADMID").split():
                    gbs_title.add(attr(div, "ID"))
            elif kind == "LOGICAL" and attr(div, "TYPE"):
                logical[attr(div, "ID")] = attr(div, "TYPE")
    out: dict[int, str] = {}
    for link in root.iter():
        if local(link.tag) != "smLink":
            continue
        t, to = logical.get(attr(link, "from")), attr(link, "to")
        if t and to in order and t not in ("monograph", "volume", "multivolume_work"):
            prev = out.get(order[to], "")
            out[order[to]] = t if not prev else (prev if t in prev.split("+") else prev + "+" + t)
    for pid in gbs_title:
        out.setdefault(order[pid], "title_page")
    return out


# ---------------------------------------------------------------- generic IIIF + OCR

GERMAN = ("de", "ger", "deu", "de-DE")


def _label(x) -> str:
    """A IIIF label as one string. v2 may give a value, a {"@value", "@language"} object or a list of those (ÖNB:
    English and German; Greifswald: German, English, Polish); v3 a language map {"de": [...]}. Several languages:
    the German one, else the first (2026-12-08: before, such labels came out letter by letter, "F r o n t …")."""
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        if "@value" in x:
            return str(x["@value"])
        vals = {k: (" ".join(map(str, v)) if isinstance(v, list) else str(v)) for k, v in x.items()}  # v3 map
        return next((vals[k] for k in GERMAN if k in vals), next(iter(vals.values()), ""))
    if isinstance(x, list):
        if x and all(isinstance(y, dict) and "@value" in y for y in x):
            de = [y for y in x if y.get("@language") in GERMAN]
            return str((de or x)[0]["@value"])
        return " ".join(_label(y) for y in x)
    return ""


def page_sections(toc: list[dict]) -> dict[int, str]:
    """Page -> label of the smallest TOC range covering it. IIIF manifests may nest ranges under one 'top' range for
    the whole book (SLUB: "Über das Leben ..." over all pages, "Vorrede" inside it): the most specific one counts.
    Ties keep the first range listed."""
    section: dict[int, str] = {}
    size: dict[int, int] = {}
    for t in toc:
        for p in t["pages"]:
            if p not in size or len(t["pages"]) < size[p]:
                section[p], size[p] = t["label"], len(t["pages"])
    return section


def parse_manifest(m: dict) -> tuple[list[dict], list[dict]]:
    """(pages, toc). pages: id, label, image service, ocr url + format. toc: label, page indices."""
    if "sequences" in m:                                                    # v2
        canvases = (m["sequences"] or [{}])[0].get("canvases", [])        # no sequence: no pages (BLB Karlsruhe)
    else:                                                                   # v3
        canvases = m.get("items", [])
    pages, index = [], {}
    for i, c in enumerate(canvases):
        cid = c.get("@id") or c.get("id")
        index[cid] = i
        ocr = None
        for s in (c.get("seeAlso") or []) if isinstance(c.get("seeAlso"), list) else [c.get("seeAlso")]:
            if s and any(f in (s.get("format", "") + s.get("profile", "")).lower()
                         for f in ("alto", "hocr")):
                ocr = {"url": s.get("@id") or s.get("id"),
                       "format": "hocr" if "hocr" in s.get("format", "") + s.get("profile", "") else "alto"}
        try:
            img = c["images"][0]["resource"]["service"]["@id"]
        except (KeyError, IndexError, TypeError):
            img = ""
        try:
            width = int(c["images"][0]["resource"].get("width") or c.get("width") or 0)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            width = 0
        pages.append({"i": i, "canvas": cid, "label": _label(c.get("label")), "image": img, "width": width,
                      "ocr_url": ocr["url"] if ocr else "", "ocr_format": ocr["format"] if ocr else ""})
    toc = []
    for s in m.get("structures", []):
        idx = sorted(index[c] for c in s.get("canvases", []) if c in index)
        if idx:
            toc.append({"label": _label(s.get("label")), "pages": idx})
    return pages, toc


def parse_mets_pages(xml: str) -> tuple[list[dict], list[dict]]:
    """(pages, toc) from a METS file (DFG-Viewer profile; ThULB Jena): pages in physical order with the image (file
    group DEFAULT / MAX) and the ALTO full text (FULLTEXT / ALTO / OCR) where present; toc = labelled logical
    sections (not the work itself) with their page indices."""
    root = mets_el(xml_root(xml))

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def attr(el, name: str) -> str:
        for k, v in el.attrib.items():
            if local(k) == name:
                return v
        return ""

    if local(root.tag) != "mets":     # the Bavarian digipool's dtlmets answers an HTML snippet (2026-12-14)
        raise NotMets(f"<{local(root.tag)}>, not <mets>")
    files: dict[str, tuple[str, str]] = {}                     # file ID -> (group USE, href)
    for grp in root.iter():
        if local(grp.tag) != "fileGrp":
            continue
        use = attr(grp, "USE").upper()
        for f in grp.iter():
            if local(f.tag) == "file":
                loc = next((x for x in f.iter() if local(x.tag) == "FLocat"), None)
                if loc is not None:
                    files[attr(f, "ID")] = (use, attr(loc, "href"))
    pages, order = [], {}
    phys = next((sm for sm in root.iter() if local(sm.tag) == "structMap" and attr(sm, "TYPE") == "PHYSICAL"), None)
    for div in (phys.iter() if phys is not None else []):
        if local(div.tag) != "div" or attr(div, "TYPE").lower() != "page":
            continue
        img = ocr = ""
        for fp in div:
            if local(fp.tag) != "fptr":
                continue
            use, href = files.get(attr(fp, "FILEID"), ("", ""))
            if not href.startswith("http"):     # a file named relative to nothing we can fetch (Google's GBS METS at
                continue                        # the Deutsches Museum: `00000001.txt`; D85): no text, no image
            if use in ("FULLTEXT", "ALTO", "OCR") and not ocr:
                ocr = href
            elif use in ("DEFAULT", "MAX", "MASTER") and not img:
                img = href
        order[attr(div, "ID")] = len(pages)
        pages.append({"i": len(pages), "canvas": attr(div, "ID"), "label": attr(div, "ORDERLABEL") or attr(div, "LABEL"),
                      "image": img, "ocr_url": ocr, "ocr_format": "alto" if ocr else ""})
    labels: dict[str, str] = {}
    log = next((sm for sm in root.iter() if local(sm.tag) == "structMap" and attr(sm, "TYPE") == "LOGICAL"), None)
    for div in (log.iter() if log is not None else []):
        if local(div.tag) == "div" and attr(div, "LABEL") and attr(div, "TYPE") not in (
                "monograph", "volume", "multivolume_work", "periodical"):
            labels[attr(div, "ID")] = attr(div, "LABEL")
    sec: dict[str, list[int]] = {}
    for link in root.iter():
        if local(link.tag) == "smLink":
            frm, to = attr(link, "from"), attr(link, "to")
            if frm in labels and to in order:
                sec.setdefault(frm, []).append(order[to])
    toc = [{"label": labels[k], "pages": sorted(v)} for k, v in sec.items()]
    return pages, sorted(toc, key=lambda t: t["pages"][0])


def parse_facsimile(xml: str) -> list[dict]:
    """HAB Wolfenbüttel (diglib.hab.de): TEI <facsimile> with one <graphic url=…> per page; no OCR, no TOC."""
    urls = re.findall(r'<graphic\b[^>]*\burl="([^"]+)"', xml)
    return [{"i": i, "canvas": u, "label": u.rsplit("/", 1)[-1].split(".")[0], "image": u.replace("http://", "https://"),
             "ocr_url": "", "ocr_format": ""} for i, u in enumerate(urls)]


def ocr_page(url: str, fmt: str) -> tuple[str, dict | None]:
    """(page text, line positions) of a library's ALTO / hOCR page. The raw file is not cached (bulky); its line boxes
    are kept in a small file beside the text (pipeline.ocr_lines, D60)."""
    from pipeline import ocr_lines
    raw = get(url, "ocr_raw")                  # kept raw, gzipped (D75; was not cached before 2026-12-14)
    if not raw:
        return "", None
    return ocr_text(url, fmt, raw), ocr_lines.parse(raw, fmt)


def ocr_text(url: str, fmt: str, raw: str | None = None) -> str:
    raw = raw if raw is not None else get(url, "ocr_raw")
    if not raw:
        return ""
    if fmt == "hocr":
        words = re.findall(r"class=['\"]ocrx_word['\"][^>]*>([^<]*)<", raw)
        return html.unescape(" ".join(words))
    lines = []
    for tl in re.findall(r"<(?:\w+:)?TextLine\b.*?</(?:\w+:)?TextLine>", raw, re.S):
        lines.append(" ".join(html.unescape(w) for w in re.findall(r'CONTENT="([^"]*)"', tl)))
    return "\n".join(lines)


def _ddb(copy: dict) -> tuple[str | None, str | None]:
    try:
        m = ddb_mets(copy)
        return (m, get(m, "iiif")) if m else (None, None)
    except (net.Busy, ValueError, KeyError):     # the DDB busy or an odd answer: the library's own route decides
        return None, None


def _pages(murl: str, raw: str) -> tuple[str, list[dict], list[dict]]:
    """(status, pages, toc) of a manifest / METS / facsimile answer: "ok" only with pages."""
    if raw.lstrip()[:15].lower().startswith("<!doctype html") and re.search(r"not a bot|anubis|challenge", raw[:3000], re.I):
        return "bot_challenge", [], []                       # e.g. RosDok Rostock (Anubis): never solved (D40)
    if murl.endswith("facsimile.xml"):
        pages, toc = parse_facsimile(raw), []
    elif is_mets(murl):                                     # ThULB Jena, UB Freiburg, the DDB: METS, not IIIF
        try:
            pages, toc = parse_mets_pages(raw)
        except NotMets:                                     # e.g. a viewer page where the METS link pointed
            return "not_mets", [], []
    else:
        pages, toc = parse_manifest(json.loads(raw))
    # a METS or manifest without pages (a multi-volume parent, a format we misread): not ok
    return ("ok" if pages else "no_pages"), pages, toc


def survey(copy: dict) -> tuple[dict, list[dict]]:
    murl, raw = None, None
    urls = [u for u in [copy["url"], *(copy.get("alt") or [])]          # alt: the library's other links (Jena)
            if isinstance(u, str) and u.strip(" |")]                   # not the "|" of a VD17 link list (D74)
    if not urls:
        return {"record_id": copy["record_id"], "url": "", "provider": copy["provider"], "status": "no_url"}, []
    if copy.get("vd") and DDB_FIRST.search(" ".join(urls)):         # walled library: never open its web pages
        murl, raw = _ddb(copy)
    walled = None
    if not raw:
        for u in urls:
            try:
                m = manifest_url(u)
                if m and (raw := get(m, "iiif")):
                    murl = m
                    break
            except net.Busy as exc:          # a bot wall or a dead host: the DDB may still have this copy's METS
                walled, m = exc, None
            murl = murl or m
    ddb_tried = bool(copy.get("vd") and DDB_FIRST.search(" ".join(urls)))
    if not raw and copy.get("vd") and not ddb_tried:
        ddb_tried = True
        m, r = _ddb(copy)
        if r:
            murl, raw = m, r
    if not raw and walled is not None:
        raise walled
    base = {"record_id": copy["record_id"], "url": copy["url"], "provider": copy["provider"],
            "manifest": murl or ""}
    if not murl:
        return {**base, "status": "no_manifest_rule"}, []
    if not raw:
        return {**base, "status": "manifest_404"}, []
    status, pages, toc = _pages(murl, raw)
    if status == "no_pages" and is_mets(murl):     # a multi-volume work: its first volume (D21; WLB, Oldenburg, D85)
        for child in mets_children(raw)[:1]:
            if (r := get(child, "iiif")) and (got := _pages(child, r))[0] == "ok":
                murl, raw, (status, pages, toc) = child, r, got
                base["manifest"] = murl
    if status != "ok" and copy.get("vd") and not ddb_tried:   # the library's answer has no pages: the DDB may (D74)
        m, r = _ddb(copy)
        if r and (got := _pages(m, r))[0] == "ok":
            murl, raw, (status, pages, toc) = m, r, got
            base["manifest"] = murl
    if status != "ok":
        return {**base, "status": status}, []
    section = page_sections(toc)
    right = rights.from_raw(raw, murl)                     # the library's rights statement for this copy (D60)
    types: dict[int, str] = {}
    if is_mets(murl):
        types = mets_types(raw)
    elif murl_mets := mets_url(copy["url"]):
        if xml := get(murl_mets, "mets"):
            types = mets_types(xml)
            right = rights.merge(right, rights.from_mets(xml))
    n = len(pages)
    wanted = sorted(set(range(min(FRONT_MAX, n))) | set(range(max(0, n - BACK_N), n)))
    key = re.sub(r"\W+", "_", murl.split("//")[1])[:80]
    rows = []
    for i in wanted:
        p = pages[i]
        text, lines = ocr_page(p["ocr_url"], p["ocr_format"]) if p["ocr_url"] else ("", None)
        if text:
            out = CACHE / "ocr" / key / f"{i:04d}.txt"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            ocr_lines.save(out.parent, i, lines)
        head = text[:300]
        rows.append({"record_id": copy["record_id"], "manifest": murl, "page": i, "label": p["label"],
                     "toc_section": section.get(i, ""), "mets_type": types.get(i, ""),
                     "n_words": len(text.split()),
                     "kw_head": " ".join(k for k, rx in KW.items() if rx.search(head)),
                     "kw_any": " ".join(k for k, rx in KW.items() if rx.search(text)),
                     "head": re.sub(r"\s+", " ", head)[:120]})
    info = {**base, "status": "ok", "n_pages": n, "has_toc": bool(toc),
            "has_ocr": any(p["ocr_url"] for p in pages), "has_mets_types": bool(types),
            "mets_types": " ".join(sorted(set("+".join(types.values()).split("+")) - {""})),
            "toc_labels": " | ".join(t["label"] for t in toc)[:500],
            "front_pages_with_kw": sum(1 for r in rows if r["kw_head"] and r["page"] < FRONT_MAX), **right}
    return info, rows


def run_group(copies: list[dict]) -> tuple[list[dict], list[dict]]:
    """Survey one library's copies sequentially (the per-host pause is respected per thread)."""
    infos, rows = [], []
    for copy in copies:
        try:
            info, r = survey(copy)
        except Exception as exc:  # noqa: BLE001
            info, r = {"record_id": copy["record_id"], "url": copy["url"],
                       "provider": copy["provider"], "status": f"error: {exc}"[:200]}, []
        infos.append(info)
        rows += r
        print(f"  {info['provider']:20s} {info['status']:16s} pages={info.get('n_pages', '')} "
              f"ocr={info.get('has_ocr', '')} mets={info.get('mets_types', '')}", flush=True)
    return infos, rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--copies", default=str(ROOT / "data" / "interim" / "vd18_copies.csv"))
    ap.add_argument("--providers", default="BSB München (MDZ),SBB Berlin,SUB Göttingen,UB Heidelberg,"
                    "UB Greifswald,SLUB Dresden,UB Freiburg,HAB Wolfenbüttel")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out-prefix", default="survey")
    ap.add_argument("--parallel", action="store_true", help="one worker per library (politeness is per host)")
    a = ap.parse_args()
    c = pd.read_csv(a.copies, dtype=str).fillna("")
    # one copy per record: prefer libraries whose OCR/structure we can read (order of --providers)
    pref = {p: i for i, p in enumerate(a.providers.split(","))}
    c = c[c.provider.isin(pref)].assign(_p=lambda d: d.provider.map(pref))
    c = c.sort_values(["record_id", "_p"]).drop_duplicates("record_id").drop(columns="_p")
    if a.limit:
        c = c.head(a.limit)
    infos, rows = [], []
    if a.parallel:
        from concurrent.futures import ThreadPoolExecutor
        groups = [g.to_dict("records") for _, g in c.groupby("provider")]
        with ThreadPoolExecutor(max_workers=len(groups) or 1) as ex:
            for inf, rws in ex.map(run_group, groups):
                infos += inf
                rows += rws
    for copy in ([] if a.parallel else c.to_dict("records")):
        try:
            info, r = survey(copy)
        except Exception as exc:  # noqa: BLE001
            info, r = {"record_id": copy["record_id"], "url": copy["url"],
                       "provider": copy["provider"], "status": f"error: {exc}"[:200]}, []
        infos.append(info)
        rows += r
        print(f"  {info['provider']:20s} {info['status']:16s} pages={info.get('n_pages', '')} "
              f"toc={info.get('has_toc', '')} ocr={info.get('has_ocr', '')} "
              f"kw-pages={info.get('front_pages_with_kw', '')}", flush=True)
    pd.DataFrame(infos).to_csv(OUT_COPIES.with_name(f"{a.out_prefix}_copies.csv"), index=False,
                               lineterminator="\n")
    pd.DataFrame(rows).to_csv(OUT_PAGES.with_name(f"{a.out_prefix}_pages.csv"), index=False,
                              lineterminator="\n")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
