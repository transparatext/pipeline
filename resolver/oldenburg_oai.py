"""LB Oldenburg's copies through its open OAI-PMH interface: a URN -> record map, so that the survey reads a book's
METS (pages, images, structure types) without ever opening the library's walled web pages (D85).

    uv run python -m resolver.oldenburg_oai --max-pages 2            # a probe: 20 records, ≈ 5 s
    caffeinate -i uv run python -m resolver.oldenburg_oai            # ≈ 5,890 records, ≈ 590 answers, ≈ 15 min
    uv run python -m resolver.oldenburg_oai --reparse                # the records file again, from the cache

**Why this route:** the Landesbibliothek Oldenburg runs Visual Library. Its web pages, the URN resolver's landing
pages (`/urn/…`) included, serve a bot check ("Verifying your browser"), never solved (D40); one such page closes the
host for the whole run (resolver.net), and with it the images. Its OAI interface (`/vd18/oai/`, `/ihd/oai/`) and its
page images (`/download/webcache/…`) are open (cloud check 2026-12-21). The DDB holds the METS of many of its VD18
books (D74), but not of the volumes of a multi-volume work (the DDB item is the parent, with no pages) and not of the
19th-century books the Messkataloge link (they have no VD number to search the DDB by).

**What it does:** `ListRecords` with metadataPrefix `oai_dc` (light: title, date, URN, PPN, VD18 number, the parent's
VD18 number for a volume) over the three sets of printed books, `lbolvd18` on the VD18 instance (973 records), `lbolihd`
(4,583, mostly 19th century) and the Brandes collection `lbolsb` (331), 10 records an answer. Every answer is kept raw (D75),
gzipped, in cache/oldenburg_oai/list/<instance>/<n>.xml.gz; the resumption token is saved after each answer, so a
stopped run goes on where it was. One row per record -> data/interim/oldenburg_records.csv (`RECORD_COLS`).

**How the survey uses it** (`resolver.survey.manifest_url`): a copy link with a `urn:nbn:de:gbv:45:` URN is looked up
in the records file; its METS is the OAI `GetRecord` answer for the record's number (`record_url`). A multi-volume
work's METS lists its volumes (`mets:mptr`), and the survey takes the first (D21, as for Göttingen and Halle). Without
the records file (not harvested yet) the link has no manifest (`no_manifest_rule`, asked again with `--retry`).

Requests: one at a time, `PACE` seconds apart (net.HOST_PACE), our User-Agent. An answer that is not OAI XML (a bot
page) stops the harvest (resumable). Pilot (D66): the first 10% of records must mostly carry a URN (below).
"""
from __future__ import annotations

import argparse
import json
import re
import time
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import pandas as pd

from resolver import net

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
RECORDS = INTERIM / "oldenburg_records.csv"
HOST = "digital.lb-oldenburg.de"
LIST_CACHE = net.CACHE / "oldenburg_oai" / "list"
# name -> (OAI base path, set): the printed books. VD18 instance, the main collection, the Brandes collection (331)
INSTANCES = {"vd18": ("vd18/", "lbolvd18"), "ihd": ("ihd/", "lbolihd"), "brandes": ("", "lbolsb")}
BASE = "https://" + HOST + "/{path}oai/"
PACE = net.HOST_PACE.get(HOST, 1.5)
URN = re.compile(r"urn:nbn:de:gbv:45:1-\d+", re.I)
NS = {"o": "http://www.openarchives.org/OAI/2.0/", "dc": "http://purl.org/dc/elements/1.1/"}
RECORD_COLS = ["instance", "oai_page", "id", "urn", "ppn", "vd18", "kind", "parent_vd18", "title", "creator", "date",
               "place", "language", "rights", "sets", "status"]
KINDS = ("book", "multivolumework", "fulltome", "volume", "journal", "periodical", "issue", "map", "manuscript")

_log_file: list[Path] = []


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in _log_file:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


# ---------------------------------------------------------------- addresses (pure; tests/test_four_libraries.py)

def record_url(rec_id: str) -> str:
    """The OAI GetRecord address of one record's METS. Any instance's records answer at /oai/ by their bare number
    (the parent METS points its volumes there). The number comes first in the query: our page-text folder is named
    from the manifest address cut at 80 characters (pipeline.detect.ocr_key), so with it last, books whose numbers
    differ only in the last digit would share a folder."""
    return f"https://{HOST}/oai/?identifier={rec_id}&verb=GetRecord&metadataPrefix=mets"


def normalize(url: str) -> str:
    """An Oldenburg OAI METS address in the form `record_url` writes (the parent METS writes the number last)."""
    if HOST in url and "GetRecord" in url and (m := re.search(r"identifier=(?:oai(?:%3A|:)[^&]*?(?:%3A|:))?(\d+)", url)):
        return record_url(m.group(1))
    return url


def urn_of(copy_url: str) -> str:
    m = URN.search(copy_url or "")
    return m.group(0).lower() if m else ""


# ---------------------------------------------------------------- one answer (pure)

def _t(el) -> str:
    return re.sub(r"\s+", " ", (el.text or "")).strip() if el is not None else ""


def parse_page(xml: str, instance: str) -> tuple[list[dict], str, int | None, str]:
    """(rows, next token, complete list size, OAI error) of one ListRecords answer (oai_dc)."""
    root = ET.fromstring(xml.encode("utf-8"))
    err = root.find("o:error", NS)
    if err is not None:
        code = err.get("code", "")
        return [], "", None, "" if code == "noRecordsMatch" else f"{code}: {_t(err)}"
    rows = []
    for rec in root.iter(f"{{{NS['o']}}}record"):
        h = rec.find("o:header", NS)
        ident = _t(h.find("o:identifier", NS)) if h is not None else ""
        sets = [_t(s) for s in h.findall("o:setSpec", NS)] if h is not None else []
        row = {"instance": instance, "id": ident.rsplit(":", 1)[-1], "sets": " ".join(sets),
               "kind": next((s for s in sets if s in KINDS), ""),
               "status": "deleted" if h is not None and h.get("status") == "deleted" else "ok"}
        dc = rec.find(".//{http://www.openarchives.org/OAI/2.0/oai_dc/}dc")
        if dc is not None:
            ids = [_t(e) for e in dc.findall("dc:identifier", NS)]
            rel = [_t(e) for e in dc.findall("dc:relation", NS)]
            row.update({
                "urn": next((i.lower() for i in ids if i.lower().startswith("urn:nbn:")), ""),
                "ppn": next((i.split(":", 1)[1] for i in ids if i.startswith("gbv:")), ""),
                "vd18": next((i.split(":", 1)[1].upper() for i in ids if i.lower().startswith("vd18:")), ""),
                # a volume (`fulltome`) names its multi-volume work by the work's VD18 number (2026-12-21)
                "parent_vd18": next((r.upper() for r in rel if re.fullmatch(r"\d{7}[\dXx]", r)), ""),
                "title": _t(dc.find("dc:title", NS))[:300], "creator": _t(dc.find("dc:creator", NS))[:120],
                "date": _t(dc.find("dc:date", NS)), "place": _t(dc.find("dc:coverage", NS)),
                "language": _t(dc.find("dc:language", NS)), "rights": _t(dc.find("dc:rights", NS))})
        rows.append(row)
    tok = root.find(".//o:resumptionToken", NS)
    size = tok.get("completeListSize") if tok is not None else None
    return rows, (_t(tok) if tok is not None else ""), (int(size) if size and size.isdigit() else None), ""


# ---------------------------------------------------------------- the lookup the survey uses

@lru_cache(maxsize=1)
def _by_urn(path: str = str(RECORDS)) -> dict[str, str]:
    p = Path(path)
    if not p.exists():
        return {}
    d = pd.read_csv(p, dtype=str).fillna("")
    d = d[(d.status == "ok") & (d.urn != "")]
    return dict(zip(d.urn.str.lower(), d.id))


def manifest_for(copy_url: str) -> str | None:
    """The METS (OAI GetRecord) address of an Oldenburg copy, from its URN; None if the URN is not harvested."""
    urn = urn_of(copy_url)
    rec = _by_urn().get(urn) if urn else None
    return record_url(rec) if rec else None


# ---------------------------------------------------------------- the harvest

class State:
    def __init__(self, instance: str):
        self.dir = LIST_CACHE / instance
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


def pilot_checks(rows: list[dict]):
    from pipeline.pilot import Check, share
    live = [r for r in rows if r.get("status") != "deleted"]
    urn = sum(bool(r.get("urn")) for r in live)
    return [Check("records with a URN (the survey's key)", share(urn, len(live)), urn >= 0.90 * len(live), "≥ 90%")]


def harvest(instance: str, out: list[dict], max_pages: int | None, gate: dict) -> bool:
    """Go on with one instance's ListRecords; True when it is complete. Rows are added to `out`."""
    st = State(instance)
    t0, pages = time.time(), 0
    from pipeline import pilot as _pilot
    from pipeline.llm import progress
    while not st.finished:
        params = {"verb": "ListRecords", **({"resumptionToken": st.token} if st.token else
                                            {"metadataPrefix": "oai_dc", "set": INSTANCES[instance][1]})}
        cache = st.page_file(st.page)
        xml = net.read_cached(cache)
        if xml is None:
            r = net.fetch(BASE.format(path=INSTANCES[instance][0]), params=params, timeout=120)
            xml = r.content.decode("utf-8", errors="replace") if r is not None else ""
            if "<OAI-PMH" not in xml[:3000]:
                log(f"{instance} answer {st.page} is not OAI XML ({xml[:120]!r}); stopped. The same command goes on.")
                return False
            net.write_cached(cache, xml)
        rows, token, size, err = parse_page(xml, instance)
        if err:
            net.gz_path(cache).unlink(missing_ok=True)
            log(f"OAI error {err!r} at {instance} answer {st.page}; stopped. If the token expired, run with --restart.")
            return False
        out += [{"oai_page": st.page, **r} for r in rows]
        st.size = size or st.size
        st.page, st.token, st.finished = st.page + 1, token, not token
        st.save()
        pages += 1
        if pages % 20 == 0 or st.finished:
            log(f"{instance}: answers {st.page} | {progress(st.page * 10, max(st.size or 0, st.page * 10), t0)}")
        if gate.get("n") and len(out) >= gate["n"]:
            gate["n"] = 0
            samples = [f"{r['instance']}:{r['id']} {r.get('kind')} {r.get('urn')} vd18 {r.get('vd18')} | "
                       f"{r.get('title', '')[:70]} ({r.get('date')})" for r in out[:8]]
            if not _pilot.judge(pilot_checks(out), samples, gate["dir"], len(out), gate["total"], gate["only"], log):
                from pipeline.runinfo import set_outcome
                set_outcome("stopped", "pilot")
                return False
        if max_pages and pages >= max_pages:
            log(f"--max-pages {max_pages}: stopped after {pages} answers (the same command without it goes on)")
            return False
    return True


def reparse(instance: str) -> list[dict]:
    """The rows of every kept answer of one instance (no requests)."""
    st, rows = State(instance), []
    for k in range(st.page):
        xml = net.read_cached(st.page_file(k))
        if xml is None:
            log(f"{instance} answer {k} is not in the cache: its rows stop before it")
            break
        rows += [{"oai_page": k, **r} for r in parse_page(xml, instance)[0]]
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, help="stop after N OAI answers per instance (10 records each): a probe")
    ap.add_argument("--reparse", action="store_true", help="rebuild the records file from the cache, no requests")
    ap.add_argument("--restart", action="store_true", help="start both lists again (kept answers are read from cache)")
    ap.add_argument("--no-pilot", action="store_true", help="skip the 10%% pilot check (pipeline.pilot)")
    ap.add_argument("--pilot-only", action="store_true", help="stop after the 10%% pilot for a look")
    a = ap.parse_args()
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "_oldenburg_oai")
    run_dir.mkdir(parents=True, exist_ok=True)
    _log_file.append(run_dir / "log.txt")
    net.set_logger(log)
    log(f"LB Oldenburg OAI harvest: sets {', '.join(f'{s} on /{p}oai/' for p, s in INSTANCES.values())}, oai_dc, one "
        f"request every {PACE:g} s; cost $0 (no model calls); UA: {net.UA}")
    if a.restart:
        for inst in INSTANCES:
            st = State(inst)
            st.token, st.page, st.finished = "", 0, False
            st.save()
    from pipeline import pilot as _pilot
    total = 5890
    gate = {"n": 0 if a.no_pilot or a.max_pages or a.reparse else _pilot.size(total), "dir": run_dir,
            "total": total, "only": a.pilot_only}
    rows: list[dict] = []
    complete = True
    for inst in INSTANCES:
        rows_inst = reparse(inst)            # what is kept already (a resumed run starts from its saved answer)
        if not a.reparse:
            new: list[dict] = []
            complete &= harvest(inst, new, a.max_pages, gate)
            seen = {r["oai_page"] for r in new}
            rows_inst = [r for r in rows_inst if r["oai_page"] not in seen] + new
        rows += rows_inst
        if not complete:
            break
    d = pd.DataFrame(rows).reindex(columns=RECORD_COLS).fillna("").drop_duplicates(["instance", "id"], keep="last")
    d.to_csv(RECORDS, index=False, lineterminator="\n")
    log(f"{len(d)} records ({(d.urn != '').sum()} with a URN; kinds {d.kind.value_counts().to_dict()}) -> "
        f"{RECORDS.relative_to(ROOT)}" + ("" if complete else "; harvest not complete: the same command goes on"))
    log(f"push {RECORDS.relative_to(ROOT)} and {run_dir.relative_to(ROOT)}/")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
