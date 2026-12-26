"""Harvest ULB Halle's digitized VD18 / VD17 collections through its open OAI-PMH interface (METS with MODS), the route
Halle itself recommends, and match them to our VD records so that the survey can read their pages.

    uv run python -m resolver.halle_harvest --corpus vd18 --max-pages 2            # a probe: 50 records, ≈ 10 s
    caffeinate -i uv run python -m resolver.halle_harvest --corpus vd18            # ≈ 48,200 records, ≈ 2–3 h
    caffeinate -i uv run python -m resolver.halle_harvest --corpus vd17            # opendata2 (not from the cloud)
    uv run python -m resolver.halle_harvest --corpus vd18 --reparse                # records + matches from the cache

**Why this route (D83):** Halle's web pages, page images (`/retrieve/…jpg`) and PDFs sit behind a bot wall (Anubis,
never solved: D40). Christian Bethge (ULB Halle) answered David's access request on 2026-12-18: the OAI interfaces
stay open; harvest them with metadataPrefix `mets` (sets `digi_vd18` on opendata.uni-halle.de, `digi_vd17` on
opendata2.uni-halle.de); each METS holds clean MODS, the IIIF manifest (`dv:iiif`) and the ALTO full text of every
page, and both the manifest and the IIIF Image API are open. So: OAI → MODS + IIIF manifest URL → IIIF for images and
ALTO for text. Never the `/retrieve/` images or the PDF (walled; one Anubis page closes the host for the run, net.py).

**What it does:**
1. `ListRecords` over the whole set, 25 records an answer. Every answer is kept raw (D75: harvest broad), gzipped,
   in cache/halle_oai/list/<host>_<set>/<n>.xml.gz; the resumption token is saved after each answer, so a stopped run
   goes on where it was. Each record's METS is also written where the survey looks for it (the `GetRecord` URL in
   cache/mets/), so the survey asks Halle for no METS again.
2. One row per record -> data/interim/halle_<corpus>_records.csv (`RECORD_COLS`): VD numbers (own and the host work's),
   PPNs, URN, DOI, title, volume, year, place, publisher, language, people with role and GND number, pages, ALTO
   pages, the IIIF manifest, the library's structure types (title_page, dedication, preface …), licence.
3. Matching (`match`): our VD records by VD number, else by PPN; a record of a multi-volume work matches each of
   Halle's volumes through their host VD number / PPN (`matched_by` host_vd / host_ppn; the survey picks the volume by
   D58) -> data/interim/halle_<corpus>_matches.csv. `survey_all` takes these as ULB Halle copies (`copies`).

Requests: one at a time, `PACE` seconds apart (Halle asked for nothing specific; it says its IIIF side still needs
tuning, so we stay slow), our User-Agent; an answer that is not OAI XML (a bot page) stops the run (resumable).
Pilot (D66): the harvest goes in Halle's order (the token decides), so the pilot judges the first 10% of records as they
come: METS readable, IIIF manifest, VD number (thresholds below, fixed before the first run).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from resolver import net

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
CACHE = net.CACHE
LIST_CACHE = CACHE / "halle_oai" / "list"
HOSTS = {"vd18": ("opendata.uni-halle.de", "digi_vd18"), "vd17": ("opendata2.uni-halle.de", "digi_vd17")}
BASE = "https://{host}/oai/dd"
GET_RECORD = "https://{host}/oai/dd?verb=GetRecord&metadataPrefix=mets&identifier=oai:{host}:{handle}"
PACE = net.HOST_PACE["opendata.uni-halle.de"]     # seconds between two requests to a Halle host (env TRANSPARATEXT_HALLE_PACE)
URL = re.compile(r"(opendata2?\.uni-halle\.de)/+handle/(\d+/\d+)")
HALLE_LINK = re.compile(r"opendata2?\.uni-halle\.de|10\.25673/|urn:nbn:de:gbv:3:", re.I)

NS = {"o": "http://www.openarchives.org/OAI/2.0/", "mets": "http://www.loc.gov/METS/",
      "mods": "http://www.loc.gov/mods/v3", "dv": "http://dfg-viewer.de/", "xlink": "http://www.w3.org/1999/xlink"}
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
for _p, _u in {**NS, "xsi": "http://www.w3.org/2001/XMLSchema-instance", "vlz": "http://visuallibrary.net/vlz/1.0/",
               "b": "https://bibliothek.uni-halle.de"}.items():
    if _p != "o":
        ET.register_namespace(_p, _u)         # each record's METS is written to the cache with its usual prefixes
CONTAINERS = {"monograph", "volume", "multivolume_work", "periodical", "issue", "newspaper", "year", "month", "day"}

RECORD_COLS = ["oai_page", "handle", "host", "status", "datestamp", "sets", "type", "parent", "children", "vd16",
               "vd17", "vd18", "ppn", "host_vd", "host_ppn", "urn", "doi", "title", "part", "year", "place",
               "publisher", "lang", "extent", "people", "translators", "shelfmark", "n_pages", "n_alto", "iiif",
               "log_types", "license"]
MATCH_COLS = ["record_id", "host", "handle", "url", "matched_by", "type", "part", "year", "n_pages", "n_alto",
              "iiif", "log_types", "known_link", "title"]
_log_file: list[Path] = []


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in _log_file:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


# ---------------------------------------------------------------- one record (pure; tests/test_halle_harvest.py)

def _t(el) -> str:
    return re.sub(r"\s+", " ", (el.text or "")).strip() if el is not None else ""


def _handle(href: str) -> str:
    """The handle in an OAI identifier or link: `…identifier=oai:host:1981185920/86743` -> `1981185920/86743`."""
    m = re.search(r"oai:[\w.-]+:(\d+/\d+)", href) or re.search(r"/handle/(\d+/\d+)", href)
    return m.group(1) if m else ""


def norm_vd(x: str) -> str:
    """A VD number as we key it: no `vd18 ` prefix, no spaces, upper case (`9046513x` -> `9046513X`)."""
    return re.sub(r"^vd1[678]\s*", "", str(x or "").strip(), flags=re.I).replace(" ", "").upper()


def _own_div(logical) -> tuple[object | None, list]:
    """The record's own logical division (the first one with a DMDID) and the divisions above it."""
    def walk(div, path):
        if div.get("DMDID"):
            return div, path
        for c in div.findall("mets:div", NS):
            got = walk(c, path + [div])
            if got[0] is not None:
                return got
        return None, []
    for top in logical.findall("mets:div", NS):
        got = walk(top, [])
        if got[0] is not None:
            return got
    return None, []


def _identifiers(mods, kinds: tuple[str, ...]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for i in mods.findall("mods:identifier", NS):
        k = (i.get("type") or "").lower()
        if k in kinds and _t(i):
            out.setdefault(k, []).append(_t(i))
    for r in mods.findall("mods:recordInfo/mods:recordIdentifier", NS):
        if "ppn" in (r.get("source") or "").lower() and _t(r):
            out.setdefault("ppn", []).append(_t(r))
    return out


def _person(n) -> tuple[str, str, str]:
    """(name, role codes, GND id) of a mods:name."""
    name = _t(n.find("mods:displayForm", NS))
    if not name:
        fam, giv = _t(n.find("mods:namePart[@type='family']", NS)), _t(n.find("mods:namePart[@type='given']", NS))
        name = ", ".join(x for x in (fam, giv) if x) or " ".join(_t(p) for p in n.findall("mods:namePart", NS)
                                                                   if not p.get("type"))
    roles = ",".join(_t(r) for r in n.findall("mods:role/mods:roleTerm[@type='code']", NS))
    gnd = (n.get("valueURI") or "").rsplit("/", 1)[-1] if "gnd" in (n.get("valueURI") or "") else ""
    return name, roles, gnd


def parse_mets(mets) -> dict:
    """The fields of one Halle METS (an element `mets:mets`)."""
    logical = mets.find("mets:structMap[@TYPE='LOGICAL']", NS)
    own, above = _own_div(logical) if logical is not None else (None, [])
    dmd_id = (own.get("DMDID") or "").split()[0] if own is not None else ""
    mods = mets.find(f"mets:dmdSec[@ID='{dmd_id}']//mods:mods", NS) if dmd_id else None
    mods = mods if mods is not None else mets.find(".//mods:mods", NS)
    row: dict = {"type": own.get("TYPE", "") if own is not None else ""}
    parent = next((m.get(XLINK_HREF, "") for d in above for m in d.findall("mets:mptr", NS)), "")
    row["parent"] = _handle(parent)
    kids = [_handle(m.get(XLINK_HREF, "")) for m in own.iter(f"{{{NS['mets']}}}mptr")] if own is not None else []
    row["children"] = " ".join(k for k in kids if k)
    if mods is not None:
        ids = _identifiers(mods, ("vd16", "vd17", "vd18", "gbv", "urn", "doi"))
        host = mods.find("mods:relatedItem[@type='host']", NS)
        hids = _identifiers(host, ("vd16", "vd17", "vd18", "gbv")) if host is not None else {}
        ppns = list(dict.fromkeys(ids.get("ppn", []) + ids.get("gbv", [])))
        hppns = list(dict.fromkeys(hids.get("ppn", []) + hids.get("gbv", [])))
        def title_of(m) -> str:                   # the main title (not a uniform or other kind of title)
            ti = next((x for x in m.findall("mods:titleInfo", NS) if not x.get("type")), None) if m is not None else None
            t, sub = (_t(ti.find("mods:title", NS)), _t(ti.find("mods:subTitle", NS))) if ti is not None else ("", "")
            return t + (" : " + sub if t and sub else "")
        title = title_of(mods) or title_of(host)  # a volume without a title of its own: the work's
        pub = next((o for o in mods.findall("mods:originInfo", NS) if o.get("eventType") != "digitization"), None)
        date = ""
        if pub is not None:
            key = pub.find("mods:dateIssued[@keyDate='yes']", NS)
            date = _t(key if key is not None else pub.find("mods:dateIssued", NS))
        people = [_person(n) for n in mods.findall("mods:name", NS)]
        row.update(
            vd16=" ".join(norm_vd(x) for x in ids.get("vd16", [])),
            vd17=" ".join(norm_vd(x) for x in ids.get("vd17", [])),
            vd18=" ".join(norm_vd(x) for x in ids.get("vd18", [])),
            ppn=" ".join(ppns), urn=" ".join(ids.get("urn", [])),
            doi=" ".join(x.removeprefix("doi:") for x in ids.get("doi", [])),
            host_vd=" ".join(norm_vd(x) for k in ("vd16", "vd17", "vd18") for x in hids.get(k, [])),
            host_ppn=" ".join(hppns),
            title=title[:300],
            part=_t(mods.find("mods:part/mods:detail/mods:number", NS)) or (own.get("LABEL", "") if own is not None
                                                                              and row["type"] == "volume" else ""),
            year=date,
            place=" ; ".join(_t(p) for p in pub.findall("mods:place/mods:placeTerm", NS)) if pub is not None else "",
            publisher=" ; ".join(_t(p) for p in pub.findall("mods:publisher", NS)) if pub is not None else "",
            lang=" ".join(_t(x) for x in mods.findall("mods:language/mods:languageTerm", NS)),
            extent=_t(mods.find("mods:physicalDescription/mods:extent", NS)),
            people=" ; ".join(f"{n} [{r}]" + (f" gnd:{g}" if g else "") for n, r, g in people),
            translators=" ; ".join(n + (f" gnd:{g}" if g else "") for n, r, g in people if "trl" in r.split(",")),
            shelfmark=_t(mods.find("mods:location/mods:shelfLocator", NS)),
        )
    phys = mets.find("mets:structMap[@TYPE='PHYSICAL']", NS)
    row["n_pages"] = sum(1 for d in phys.iter(f"{{{NS['mets']}}}div") if (d.get("TYPE") or "").lower() == "page") \
        if phys is not None else 0
    row["n_alto"] = len(mets.findall("mets:fileSec/mets:fileGrp[@USE='FULLTEXT']/mets:file", NS))
    row["iiif"] = clean_url(_t(mets.find(".//dv:iiif", NS)))
    row["license"] = _t(mets.find(".//dv:license", NS))
    types = {d.get("TYPE") for d in (own.iter(f"{{{NS['mets']}}}div") if own is not None else [])}
    row["log_types"] = " ".join(sorted(t for t in types if t and t not in CONTAINERS))
    return row


def parse_record(rec) -> tuple[dict, object | None]:
    """(row, METS element or None) of one OAI `record`."""
    h = rec.find("o:header", NS)
    ident = _t(h.find("o:identifier", NS)) if h is not None else ""
    m = re.match(r"oai:([\w.-]+):(\d+/\d+)$", ident)
    row = {"host": m.group(1) if m else "", "handle": m.group(2) if m else ident,
           "datestamp": _t(h.find("o:datestamp", NS)) if h is not None else "",
           "sets": " ".join(_t(s) for s in h.findall("o:setSpec", NS)) if h is not None else ""}
    if h is not None and h.get("status") == "deleted":
        return {**row, "status": "deleted"}, None
    mets = rec.find("o:metadata/mets:mets", NS)
    if mets is None:
        return {**row, "status": "no_mets"}, None
    return {**row, "status": "ok", **parse_mets(mets)}, mets


def parse_page(xml: str) -> tuple[list[tuple[dict, str]], str, int | None, str]:
    """(rows with each record's METS as text, next resumption token, completeListSize, OAI error code) of one
    ListRecords answer."""
    root = ET.fromstring(xml)
    err = root.find("o:error", NS)
    if err is not None:
        return [], "", None, err.get("code", "error")
    out = []
    for rec in root.iterfind("o:ListRecords/o:record", NS):
        row, mets = parse_record(rec)
        out.append((row, ET.tostring(mets, encoding="unicode") if mets is not None else ""))
    tok = root.find("o:ListRecords/o:resumptionToken", NS)
    size = tok.get("completeListSize") if tok is not None else None
    return out, _t(tok), int(size) if size and size.isdigit() else None, ""


# ---------------------------------------------------------------- where the survey finds a Halle copy's METS / manifest

def mets_cache(url: str) -> Path:
    """The survey's cache file for a METS URL (resolver.survey.get(url, "mets"))."""
    return CACHE / "mets" / hashlib.sha256(url.encode()).hexdigest()[:24]


def locate(url: str) -> tuple[str, str]:
    """(host, handle) of a Halle copy link: a handle link directly; a DOI or URN through doi.org / nbn-resolving.org
    (resolver.halle_oai.locate), never through Halle's own pages."""
    if m := URL.search(url):
        return m.group(1), m.group(2)
    from resolver import halle_oai
    return halle_oai.locate(url)


def record_mets(host: str, handle: str) -> tuple[str, str] | None:
    """(GetRecord URL, its METS answer) of one Halle record: from the harvest's cache, else one OAI request. A bot
    page or OAI error is no answer (and not kept)."""
    url = GET_RECORD.format(host=host, handle=handle)
    xml = net.get_text(url, mets_cache(url))
    if not xml or ("<OAI-PMH" not in xml[:3000] and "<mets:mets" not in xml[:3000] and "METS/" not in xml[:3000]):
        net.gz_path(mets_cache(url)).unlink(missing_ok=True)
        mets_cache(url).unlink(missing_ok=True)
        return None
    return url, xml


def _resolve(copy_url: str) -> tuple[str, dict] | None:
    """(GetRecord URL, parsed fields) of the record with pages behind a Halle copy link: a multi-volume parent
    (no pages) leads to its first volume, as for Göttingen (D21; the harvest's matches name the volume themselves)."""
    host, handle = locate(copy_url)
    if not handle:
        return None
    for _ in range(2):
        got = record_mets(host, handle)
        if not got:
            return None
        url, xml = got
        root = ET.fromstring(xml.encode("utf-8"))
        mets = root if root.tag == f"{{{NS['mets']}}}mets" else root.find(".//mets:mets", NS)
        if mets is None:
            return None
        row = parse_mets(mets)
        if row["n_pages"] or not row["children"]:
            return url, row
        handle = row["children"].split()[0]
    return None


def clean_url(url: str) -> str:
    """Halle writes `https://opendata.uni-halle.de//json/iiif/…`: the doubled slash is dropped (the address answers
    the same). It matters: our page-text folder is named from the manifest URL after `//` (pipeline.detect.ocr_key),
    so with it every Halle book would write its pages into one folder (seen in the first test, 2026-12-18)."""
    return re.sub(r"(?<!:)/{2,}", "/", url)


def manifest_for(copy_url: str) -> str | None:
    """The IIIF manifest of a Halle copy (named in its METS, `dv:iiif`)."""
    got = _resolve(copy_url)
    return clean_url(got[1]["iiif"]) if got and got[1]["iiif"] else None


def mets_for(copy_url: str) -> str | None:
    """The METS (OAI GetRecord) URL of a Halle copy: the library's structure types (title_page, preface …)."""
    got = _resolve(copy_url)
    return got[0] if got else None


# ---------------------------------------------------------------- matching to our records

def our_records(corpus: str) -> pd.DataFrame:
    """record_id, VD number, PPNs and whether we already know a Halle link, for one corpus."""
    r = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, low_memory=False).fillna("")
    r = r[r.source == corpus.upper()]
    out = pd.DataFrame({"record_id": r.record_id, "vd": r.vd_number.map(norm_vd), "ppn": r.source_ppn,
                        "links": r.digitized_urls})
    if corpus == "vd17":
        out["vd"] = r.record_id.str.removeprefix("vd17:").map(norm_vd)
    else:
        c = pd.read_csv(INTERIM / "vd18_copies.csv", dtype=str).fillna("")
        links = c.groupby("record_id").url.agg(" ".join)
        out["links"] = out.links + " " + out.record_id.map(links).fillna("")
        out["ppn"] = out.ppn.where(out.ppn != "", r.record_id.str.removeprefix("vd18:"))
    out["known_link"] = out.links.str.contains(HALLE_LINK)
    return out.drop(columns="links")


def match(records: pd.DataFrame, ours: pd.DataFrame, corpus: str) -> pd.DataFrame:
    """One row per (our record, Halle record with pages): by the record's own VD number, else its PPN; our record of a
    multi-volume work also matches Halle's volumes through their host VD number / PPN."""
    h = records[(records.status == "ok")].copy()
    own_vd = h[corpus].fillna("") if corpus in h else pd.Series("", index=h.index)
    keys = []
    for col, by in ((own_vd, "vd"), (h.ppn, "ppn"), (h.host_vd, "host_vd"), (h.host_ppn, "host_ppn")):
        k = h.assign(key=col.fillna("").str.split(), matched_by=by).explode("key")
        keys.append(k[k.key.notna() & (k.key != "")])
    k = pd.concat(keys)
    k["key"] = k.key.map(norm_vd)
    by_vd = ours[ours.vd != ""].assign(key=ours.vd)[["record_id", "key", "known_link"]]
    by_ppn = ours[ours.ppn != ""].assign(key=ours.ppn.map(norm_vd))[["record_id", "key", "known_link"]]
    m = pd.concat([k[k.matched_by.isin(["vd", "host_vd"])].merge(by_vd, on="key"),
                   k[k.matched_by.isin(["ppn", "host_ppn"])].merge(by_ppn, on="key")])
    rank = {"vd": 0, "ppn": 1, "host_vd": 2, "host_ppn": 3}
    m = m.assign(_r=m.matched_by.map(rank)).sort_values(["record_id", "_r", "handle"])
    m = m.drop_duplicates(["record_id", "handle"])
    direct = set(m[m.matched_by.isin(["vd", "ppn"]) & (m.n_pages.astype(int) > 0)].record_id)
    m = m[~(m.matched_by.isin(["host_vd", "host_ppn"]) & m.record_id.isin(direct))]   # its own copy beats volumes
    m = m[m.n_pages.astype(int) > 0]
    m["url"] = "https://" + m.host + "/handle/" + m.handle
    return m.reindex(columns=MATCH_COLS).reset_index(drop=True)


def copies(corpus: str, interim: Path = INTERIM) -> pd.DataFrame:
    """ULB Halle copies from the harvest's matches, as `resolver.survey_all` takes copies (empty before a harvest)."""
    f = interim / f"halle_{corpus}_matches.csv"
    cols = ["record_id", "url", "provider", "volume", "vd"]
    if not f.exists() or not f.stat().st_size:
        return pd.DataFrame(columns=cols)
    m = pd.read_csv(f, dtype=str).fillna("")
    m = m[m.iiif != ""]
    vol = [f"{p} ({y})".strip() if by.startswith("host") and (p or y) else ""
           for p, y, by in zip(m.part, m.year, m.matched_by)]
    vd = m.record_id.str.removeprefix("vd17:") if corpus == "vd17" else ""
    return pd.DataFrame({"record_id": m.record_id, "url": m.url, "provider": "ULB Halle", "volume": vol,
                         "vd": vd}).reindex(columns=cols)


def with_halle(c: pd.DataFrame, corpus: str, interim: Path = INTERIM) -> pd.DataFrame:
    """Our copy list with the harvest's Halle copies: a record the harvest matched gets Halle's handle link in place
    of the DOI / URN links to Halle from the catalogue (the same copy, reached without doi.org); records the catalogue
    gave no copy at all may get one here."""
    h = copies(corpus, interim)
    if h.empty:
        return c
    if corpus == "vd18":
        vd = c.drop_duplicates("record_id").set_index("record_id").vd
        h = h.assign(vd=h.record_id.map(vd).fillna(""), k10plus_ppn="")
    old = (c.provider == "ULB Halle") & c.record_id.isin(set(h.record_id))
    return pd.concat([c[~old], h.reindex(columns=c.columns.union(h.columns, sort=False))], ignore_index=True)


# ---------------------------------------------------------------- the harvest

class State:
    """Where a harvest stands: the next resumption token and the next answer's number (cache/…/state.json)."""

    def __init__(self, host: str, oai_set: str):
        self.dir = LIST_CACHE / f"{host}_{oai_set}"
        self.path = self.dir / "state.json"
        d = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.token, self.page = d.get("token", ""), d.get("page", 0)
        self.size, self.finished = d.get("size"), d.get("finished", False)

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"token": self.token, "page": self.page, "size": self.size,
                                   "finished": self.finished}), encoding="utf-8")
        tmp.replace(self.path)

    def page_file(self, n: int) -> Path:
        return self.dir / f"{n:05d}.xml"


def append_rows(path: Path, rows: list[dict]) -> None:
    if rows:
        pd.DataFrame(rows).reindex(columns=RECORD_COLS).to_csv(
            path, mode="a", header=not path.exists() or path.stat().st_size == 0, index=False, lineterminator="\n")


def store_page(xml: str, page: int, out: Path) -> tuple[list[dict], str, int | None, str]:
    """Parse one kept answer: its rows go to `out`, each record's METS to the survey's cache."""
    recs, token, size, err = parse_page(xml)
    rows = []
    for row, mets in recs:
        if mets and row.get("handle"):
            url = GET_RECORD.format(host=row["host"], handle=row["handle"])
            if not net.read_cached(mets_cache(url)):
                net.write_cached(mets_cache(url), mets)
        rows.append({"oai_page": page, **row})
    append_rows(out, rows)
    return rows, token, size, err


def pilot_checks(rows: list[dict], corpus: str):
    from pipeline.pilot import Check, share
    live = [r for r in rows if r.get("status") != "deleted"]
    n = len(live)
    ok = sum(r.get("status") == "ok" for r in live)
    iiif = sum(bool(r.get("iiif")) for r in live)
    vd = sum(bool(r.get(corpus) or r.get("host_vd")) for r in live)
    withp = [r for r in live if int(r.get("n_pages") or 0)]
    alto = sum(int(r.get("n_alto") or 0) > 0 for r in withp)
    return [Check("records with a readable METS", share(ok, n), ok >= 0.95 * n, "≥ 95%"),
            Check("records with a IIIF manifest", share(iiif, n), iiif >= 0.80 * n, "≥ 80%"),
            Check(f"records with a {corpus.upper()} number (own or the work's)", share(vd, n), vd >= 0.70 * n,
                  "≥ 70%"),
            Check("records with pages that have ALTO text", share(alto, len(withp)), alto >= 0.60 * len(withp),
                  "≥ 60%", level="warn")]


def harvest(corpus: str, out: Path, run_dir: Path, max_pages: int | None, pilot: bool, pilot_only: bool) -> bool:
    """Go on with the ListRecords harvest; True when the set is complete."""
    host, oai_set = HOSTS[corpus]
    st = State(host, oai_set)
    if st.finished:
        log(f"{oai_set} on {host}: harvested before ({st.page} answers); --restart harvests again")
        return True
    if out.exists() and out.stat().st_size:            # rows of answers after the saved state (a crash) are dropped
        d = pd.read_csv(out, dtype=str).fillna("")
        d[d.oai_page.astype(int) < st.page].to_csv(out, index=False, lineterminator="\n")
    t0, n0, pages, seen, gate_n = time.time(), st.page, 0, [], None
    from pipeline import pilot as _pilot
    from pipeline.llm import progress
    while True:
        params = {"verb": "ListRecords", **({"resumptionToken": st.token} if st.token else
                                            {"metadataPrefix": "mets", "set": oai_set})}
        cache = st.page_file(st.page)
        xml = net.read_cached(cache)
        if xml is None:
            r = net.fetch(BASE.format(host=host), params=params, timeout=300)
            xml = r.content.decode("utf-8", errors="replace") if r is not None else ""
            if "<OAI-PMH" not in xml[:3000]:
                log(f"answer {st.page} is not OAI XML ({xml[:120]!r}); stopped. The same command goes on from here.")
                return False
            net.write_cached(cache, xml)
        rows, token, size, err = store_page(xml, st.page, out)
        if err:
            net.gz_path(cache).unlink(missing_ok=True)
            log(f"OAI error {err!r} at answer {st.page} (token {st.token!r}); stopped. If the token expired, "
                "run again with --restart (kept answers are read from the cache, not fetched).")
            return False
        seen += rows
        st.size = size or st.size
        st.page, st.token, st.finished = st.page + 1, token, not token
        st.save()
        pages += 1
        todo = max((st.size or 0) - n0 * 25, len(seen))           # records this run has to go over
        if pages % 20 == 0 or st.finished:
            log(f"answers {st.page} | {progress(len(seen), todo, t0)}")
        if pilot and gate_n is None:
            gate_n = _pilot.size(todo)
        if pilot and gate_n and len(seen) >= gate_n:
            samples = [f"{r['handle']}: {r.get('title', '')[:70]} | {r.get(corpus) or r.get('host_vd')} | "
                       f"pages {r.get('n_pages')} alto {r.get('n_alto')} | {r.get('log_types')}" for r in seen[:8]]
            gate_n = 0
            if not _pilot.judge(pilot_checks(seen, corpus), samples, run_dir, len(seen), todo, pilot_only, log):
                from pipeline.runinfo import set_outcome
                set_outcome("stopped", "pilot")
                return False
        if st.finished:
            return True
        if max_pages and pages >= max_pages:
            log(f"--max-pages {max_pages}: stopped after {pages} answers (the same command without it goes on)")
            return False


def reparse(corpus: str, out: Path) -> None:
    """Rebuild the records file from the kept answers (no requests), e.g. after a parser fix."""
    host, oai_set = HOSTS[corpus]
    st = State(host, oai_set)
    out.unlink(missing_ok=True)
    n = 0
    for k in range(st.page):
        xml = net.read_cached(st.page_file(k))
        if xml is None:
            log(f"answer {k} is not in the cache: the records file stops before it")
            break
        n += len(store_page(xml, k, out)[0])
    log(f"reparse: {n} records from {st.page} kept answers -> {out.relative_to(ROOT)}")


def write_matches(corpus: str, records_file: Path) -> None:
    rec = pd.read_csv(records_file, dtype=str).fillna("")
    m = match(rec, our_records(corpus), corpus)
    out = INTERIM / f"halle_{corpus}_matches.csv"
    m.to_csv(out, index=False, lineterminator="\n")
    ok = rec[rec.status == "ok"]
    log(f"Halle {corpus}: {len(rec)} records ({len(ok)} with METS, {int((ok.n_pages.astype(int) > 0).sum())} with "
        f"pages, {int((ok.n_alto.astype(int) > 0).sum())} with ALTO); our records matched: {m.record_id.nunique()} "
        f"({m[~m.known_link.astype(str).eq('True')].record_id.nunique()} with no Halle link in the catalogue) "
        f"by {m.drop_duplicates('record_id').matched_by.value_counts().to_dict()} -> {out.relative_to(ROOT)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=sorted(HOSTS), required=True)
    ap.add_argument("--max-pages", type=int, help="stop after N OAI answers (25 records each): a probe")
    ap.add_argument("--reparse", action="store_true", help="rebuild records + matches from the cache, no requests")
    ap.add_argument("--match-only", action="store_true", help="only match the records file to our records again")
    ap.add_argument("--restart", action="store_true",
                    help="start the list again from its first answer (kept answers are read from the cache)")
    ap.add_argument("--no-pilot", action="store_true", help="skip the 10%% pilot checks (pipeline.pilot)")
    ap.add_argument("--pilot-only", action="store_true", help="stop after the 10%% pilot for a look")
    a = ap.parse_args()
    out = INTERIM / f"halle_{a.corpus}_records.csv"
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_halle_harvest_{a.corpus}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)
    host, oai_set = HOSTS[a.corpus]
    log(f"Halle OAI harvest: set {oai_set} on {host}, metadataPrefix mets, one request every {PACE:g} s; "
        f"cost $0 (no model calls); UA: {net.UA}")
    if a.restart:
        st = State(host, oai_set)
        st.token, st.page, st.finished = "", 0, False
        st.save()
        out.unlink(missing_ok=True)
    complete = False
    if a.reparse:
        reparse(a.corpus, out)
    elif not a.match_only:
        complete = harvest(a.corpus, out, run_dir, a.max_pages, not a.no_pilot and not a.max_pages, a.pilot_only)
    if out.exists() and out.stat().st_size:
        write_matches(a.corpus, out)
    if not complete and not a.reparse and not a.match_only:
        log("harvest not complete yet: the same command goes on where it stopped")
    log(f"push data/interim/halle_{a.corpus}_records.csv, _matches.csv and {run_dir.relative_to(ROOT)}/")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
