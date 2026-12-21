"""Inventory of the ULB Halle copies (Share_it / opendata) through OAI-PMH, without touching the protected pages.

Superseded (2026-12-18, D83) by `resolver.halle_harvest`, the route Halle recommends (OAI `mets` → IIIF + ALTO); kept for
the xoai fields (bundles, PDF size) of the 2026-12 probe.

    uv run python -m resolver.halle_oai --source vd18 --limit 3 --out-prefix halle_probe   # probe first
    caffeinate -i uv run python -m resolver.halle_oai --source vd18                          # ≈ 1,275 records
    caffeinate -i uv run python -m resolver.halle_oai --source vd17                          # ≈ 600 records

Halle's item pages and files are behind Anubis (proof-of-work for every client): never solved automatically (as with
Jena, D40). Its OAI-PMH interface is open (robots.txt does not exclude it; probed 2026-12-03 and 2026-12-05). Per
record, one Halle copy (DOI first, then URN):
1. where the copy lives, without a request to Halle: a DOI (10.25673/…) through doi.org's handle API (JSON), a URN
   through nbn-resolving.org's redirect (read, not followed). VD18 copies are on `opendata.uni-halle.de`
   (handle 1981185920/…); VD17 copies on `opendata2.uni-halle.de` (handle 1516514412012/…; its OAI interface is
   assumed to be the same — the probe checks it);
2. one OAI `GetRecord` (metadataPrefix `xoai`) on that host: the item's metadata and its file list.
Kept per record: the handle, the VD number in Halle's record (checked against ours), title, authors, translators with
GND numbers (D39: cross-boom identifiers), date, rights, the number of page images (bundle MAX_IMAGE), whether a text
file exists (bundle TEXT, DSpace's text of the PDF; quality unknown), the whole-book PDF's size, the METS file.
Multi-volume works: Halle's parent record has no images; its volumes (`dc.relation.haspart`, column `parts`) are
fetched afterwards, one OAI record each -> <prefix>_parts.csv. `--reparse` rebuilds the items file from the cache
(no requests where cached), e.g. after a parser fix.
The XML is cached (cache/halle_oai/, git-ignored): the OCR step reads the image list from there.

Requests: 1 per second per host (resolver.net), our own User-Agent. An answer that is not OAI XML (an Anubis
challenge page) is never parsed: the record is marked `challenge`, and after 3 in a row the run stops — then ask Halle
(see SESSION_HANDOFF: allow rule for our User-Agent, or the files in bulk). Resumable: finished records are skipped;
errors and challenges are retried.

Output: data/interim/<prefix>_items.csv (default prefix halle_<source>); log in runs/<time>_halle_<prefix>/.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from resolver import net
from resolver.survey import CACHE, redirect_location
from resolver.survey_all import copies_vd17, copies_vd18

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
OAI_CACHE = CACHE / "halle_oai"
SEED = 1750
X = "{http://www.lyncode.com/xoai}"
OAI = "https://{host}/oai/request?verb=GetRecord&metadataPrefix=xoai&identifier=oai:{host}:{handle}"
HANDLE = re.compile(r"https?://(opendata2?\.uni-halle\.de)/+handle/(\d+/\d+)")
MAX_CHALLENGES = 3
COLS = ["record_id", "source", "url", "host", "handle", "status", "vd", "vd_match", "ppn", "title", "authors",
        "translators", "date_issued", "rights", "n_images", "has_text", "text_url", "pdf_mb", "mets_url", "bundles", "parts"]
PART_COLS = ["record_id", "part_no", "host", "handle", "status", "vd", "title", "date_issued", "n_images", "has_text",
             "text_url", "pdf_mb", "mets_url", "bundles"]
_log_file: list[Path] = []


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in _log_file:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def halle_copies(source: str) -> pd.DataFrame:
    """One Halle copy per record: a DOI first (VD18), else a URN."""
    c = {"vd17": copies_vd17, "vd18": copies_vd18}[source]()
    c = c[c.provider == "ULB Halle"].copy()
    c["_k"] = (~c.url.str.contains("10.25673")).astype(int)
    return c.sort_values(["record_id", "_k", "url"]).drop_duplicates("record_id").drop(columns="_k")


def locate(url: str) -> tuple[str, str]:
    """(host, handle) of a Halle copy from its DOI or URN, asking doi.org / nbn-resolving.org only."""
    if m := re.search(r"(10\.25673/\d+)", url):
        cache = CACHE / "halle_doi" / (m.group(1).replace("/", "_") + ".json")
        txt = net.get_text(f"https://doi.org/api/handles/{m.group(1)}", cache)
        if not txt:
            return "", ""
        for v in json.loads(txt).get("values", []):
            if v.get("type") == "URL" and (h := HANDLE.search(str(v.get("data", {}).get("value", "")))):
                return h.group(1), h.group(2)
        return "", ""
    if m := re.search(r"(urn:nbn:de:gbv:3:[\w.:-]+)", url):
        loc = redirect_location(f"https://nbn-resolving.org/{m.group(1)}")
        if h := HANDLE.search(loc):
            return h.group(1), h.group(2)
    return "", ""


def parse_xoai(xml: str) -> dict:
    """Metadata and file list of one xoai record."""
    root = ET.fromstring(xml)
    md = root.find(f".//{{http://www.openarchives.org/OAI/2.0/}}metadata")
    if md is None:
        err = root.find(".//{http://www.openarchives.org/OAI/2.0/}error")
        return {"status": "oai_error: " + (err.get("code", "") if err is not None else "no metadata")}
    dc: dict[str, list[tuple[str, str]]] = {}

    def walk(e, path: list[str]) -> None:
        p = path + ([e.get("name")] if e.get("name") else [])
        vals, auth = [], []
        for f in e.findall(f"{X}field"):
            if f.get("name") == "value":
                vals.append((f.text or "").strip())
                auth.append("")
            elif f.get("name") == "authority" and auth:
                auth[-1] = (f.text or "").strip()
        if vals and p and p[0] == "dc":
            key = ".".join(x for x in p[1:] if x != "none")
            dc.setdefault(key, []).extend(zip(vals, auth))
        for c in e.findall(f"{X}element"):
            if c.get("name") != "bundles":
                walk(c, p)

    for c in md.iter(f"{X}element"):
        if c.get("name") == "dc":
            walk(c, [])
            break
    bundles: dict[str, list[dict]] = {}
    for b in md.iter(f"{X}element"):
        if b.get("name") != "bundle":
            continue
        name = next((f.text for f in b.findall(f"{X}field") if f.get("name") == "name"), "")
        bundles[name] = [{f.get("name"): (f.text or "") for f in bs.findall(f"{X}field")}
                         for bs in b.findall(f"{X}element[@name='bitstreams']/{X}element[@name='bitstream']")]

    def first(k: str) -> str:
        return dc.get(k, [("", "")])[0][0]

    def people(k: str) -> str:
        return "; ".join(f"{v} [{a}]" if a else v for v, a in dc.get(k, []))
    pdf = [x for x in bundles.get("ORIGINAL", []) if x.get("format") == "application/pdf"]
    text = bundles.get("TEXT", [])
    mets = bundles.get("METS", []) or bundles.get("METS_BACKUP", [])
    return {"status": "ok", "vd": " | ".join(v for v, _ in dc.get("identifier.vd", [])),
            "ppn": " | ".join(v for v, _ in dc.get("identifier.ppn", [])), "title": first("title")[:200],
            "authors": people("contributor.author"), "translators": people("contributor.translator"),
            "date_issued": first("date.issued"), "rights": first("rights.uri"),
            "n_images": len(bundles.get("MAX_IMAGE", [])), "has_text": bool(text),
            "text_url": text[0].get("url", "") if text else "",
            "pdf_mb": round(sum(int(x.get("size") or 0) for x in pdf) / 1e6, 1),
            "mets_url": mets[0].get("url", "") if mets else "",
            "bundles": " ".join(f"{k}:{len(v)}" for k, v in bundles.items()),
            "parts": " ".join(a.removeprefix("handle/") for _, a in dc.get("relation.haspart", []) if a)}


def vd_matches(record_id: str, vd: str, vd18_number: str = "") -> bool | str:
    """Our record vs Halle's 'vd18 <number>' / 'vd17 <number>' (VD18 numbers may end in the check digit X):
    True / False, or '' when Halle's record carries no VD number."""
    nums = re.findall(r"vd1[78]\s*([\w:]+)", vd.lower())
    if not nums:
        return ""
    want = record_id.split(":", 1)[1] if record_id.startswith("vd17:") else vd18_number
    return bool(want) and want.lower() in nums


def one(r, vd18_numbers: dict[str, str]) -> dict:
    row = {"record_id": r.record_id, "source": r.record_id.split(":")[0], "url": r.url}
    host, handle = locate(r.url)
    if not handle:
        return {**row, "status": "no_handle"}
    row.update(host=host, handle=handle)
    info = get_record(host, handle)              # a challenge page is no answer: never kept, never parsed
    row.update(info)
    if info["status"] == "ok":
        row["vd_match"] = vd_matches(r.record_id, info["vd"], vd18_numbers.get(r.record_id, ""))
    return row


def get_record(host: str, handle: str) -> dict:
    """One OAI record (cached), parsed; status challenge / oai_404 / error otherwise."""
    cache = OAI_CACHE / f"{host}_{handle.replace('/', '_')}.xml"
    xml = net.get_text(OAI.format(host=host, handle=handle), cache)
    if xml is None:
        return {"status": "oai_404"}
    if "<OAI-PMH" not in xml[:2000]:
        cache.unlink(missing_ok=True)
        return {"status": "challenge"}
    try:
        return parse_xoai(xml)
    except ET.ParseError as exc:
        cache.unlink(missing_ok=True)
        return {"status": f"error: {exc}"[:80]}


def parts_pass(items: Path, out: Path) -> None:
    """Multi-volume works: Halle's parent record has no images, its volumes (dc.relation.haspart) do. One OAI
    record per volume, same host. Resumable."""
    d = pd.read_csv(items, dtype=str).fillna("")
    d = d[(d.status == "ok") & (d.parts != "")]
    done = set()
    if out.exists() and out.stat().st_size:
        p = pd.read_csv(out, dtype=str).fillna("")
        keep = p[~(p.status.str.startswith("error") | (p.status == "challenge"))]
        keep.to_csv(out, index=False, lineterminator="\n")
        done = set(keep.handle)
    todo = [(r.record_id, k, r.host, h) for r in d.itertuples() for k, h in enumerate(r.parts.split(), 1) if h not in done]
    log(f"volumes: {len(d)} multi-volume records, {len(todo)} volume records to fetch -> {out.name}")
    streak, stats = 0, {}
    for n, (rid, k, host, h) in enumerate(todo, 1):
        try:
            info = get_record(host, h)
        except net.Busy as exc:
            info = {"status": f"error: {exc}"[:80]}
        row = {"record_id": rid, "part_no": k, "host": host, "handle": h, **info}
        pd.DataFrame([row]).reindex(columns=PART_COLS).to_csv(out, mode="a", header=not out.exists() or
                                                              out.stat().st_size == 0, index=False, lineterminator="\n")
        stats[row["status"]] = stats.get(row["status"], 0) + 1
        streak = streak + 1 if row["status"] == "challenge" else 0
        if streak >= MAX_CHALLENGES:
            log(f"{MAX_CHALLENGES} challenge pages in a row: stopped.")
            break
        if n % 50 == 0 or n == len(todo):
            log(f"volumes {n}/{len(todo)} | {stats}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["vd17", "vd18"], required=True)
    ap.add_argument("--limit", type=int, help="at most N records (a probe)")
    ap.add_argument("--out-prefix", help="default: halle_<source>")
    ap.add_argument("--reparse", action="store_true",
                    help="rebuild the items file from the cache (no requests where cached), e.g. after a parser fix")
    ap.add_argument("--no-parts", action="store_true", help="skip the volume records of multi-volume works")
    a = ap.parse_args()
    prefix = a.out_prefix or f"halle_{a.source}"
    out = INTERIM / f"{prefix}_items.csv"
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_halle_{prefix}")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)

    copies = halle_copies(a.source)
    done: set[str] = set()
    if a.reparse and out.exists():
        out.unlink()
    if out.exists() and out.stat().st_size:
        b = pd.read_csv(out, dtype=str).fillna("")
        keep = b[~(b.status.str.startswith("error") | (b.status == "challenge"))].drop_duplicates("record_id", keep="last")
        keep.to_csv(out, index=False, lineterminator="\n")
        done = set(keep.record_id)
    todo = copies[~copies.record_id.isin(done)].sample(frac=1, random_state=SEED)
    if a.limit:
        todo = todo.head(a.limit)
    vd18 = {}
    if a.source == "vd18":
        c = pd.read_csv(INTERIM / "vd18_copies.csv", dtype=str).fillna("")
        vd18 = dict(zip(c.record_id, c.vd18))
    log(f"{a.source}: {len(copies)} records with a Halle copy, {len(done)} done, {len(todo)} to do -> {out.name}")
    t0, streak, stats = time.time(), 0, {}
    for k, r in enumerate(todo.itertuples(), 1):
        try:
            row = one(r, vd18)
        except net.Busy as exc:
            row = {"record_id": r.record_id, "source": a.source, "url": r.url, "status": f"error: {exc}"[:80]}
        pd.DataFrame([row]).reindex(columns=COLS).to_csv(out, mode="a", header=not out.exists() or
                                                         out.stat().st_size == 0, index=False, lineterminator="\n")
        stats[row["status"]] = stats.get(row["status"], 0) + 1
        streak = streak + 1 if row["status"] == "challenge" else 0
        if streak >= MAX_CHALLENGES:
            log(f"{MAX_CHALLENGES} challenge pages in a row: stopped (never solved automatically). Ask Halle for an "
                "allow rule for our User-Agent, or the files in bulk.")
            break
        if k % 25 == 0 or k == len(todo):
            el = time.time() - t0
            log(f"{k}/{len(todo)} | {k / el * 60:.0f}/min | ETA {(len(todo) - k) / max(k / el, 1e-9) / 60:.0f} min | "
                f"{stats}")
    if not a.no_parts and streak < MAX_CHALLENGES and not a.limit:
        parts_pass(out, INTERIM / f"{prefix}_parts.csv")
    log(f"done: {stats} -> {out.relative_to(ROOT)} (+ _parts.csv); push them with {run_dir.relative_to(ROOT)}/")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
