"""Stage 2 (resolve), VD18 side: VD18 number -> K10plus records -> digitized copies.

K10plus (the GBV/SWB union catalogue) is queried over SRU (MARCXML). A VD18 number sits in MARC 024
(`$a VD18 10571795 $2 vd18`, sometimes with a suffix like `-003`); free digitized copies appear as
MARC 856 `$u` links (usually URN resolvers, `$z kostenfrei`) and as 776 links to a separate online record.

    uv run python -m resolver.k10plus --sample 50          # random VD18 records (fixed seed)
    uv run python -m resolver.k10plus --all                # everything (run locally; ~11k requests)

Polite: one request per second, cached in cache/k10plus/ (re-runs cost nothing), resumable.
Outputs (data/interim/):
    vd18_resolve.csv   one row per VD18 record: status, n K10plus records, n copies
    vd18_copies.csv    one row per candidate copy: link, provider, from which K10plus record
"""
from __future__ import annotations

import argparse
import hashlib
import os
import random
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

import pandas as pd
from resolver import net

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
CACHE = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache")) / "k10plus"
RECORDS = ROOT / "data" / "interim" / "records_vd.csv"
OUT_STATUS = ROOT / "data" / "interim" / "vd18_resolve.csv"
OUT_COPIES = ROOT / "data" / "interim" / "vd18_copies.csv"

SRU = "https://sru.k10plus.de/opac-de-627"
UA = "transparatext/0.1 (research project on translators' prefaces; polite SRU client)"
PAUSE = 1.0
NS = {"m": "http://www.loc.gov/MARC21/slim"}
SEED = 1750

def sru(query: str, max_records: int = 25) -> str:
    """Raw SRU response (MARCXML), cached on disk; polite and robust (resolver.net, D26)."""
    url = (f"{SRU}?version=1.1&operation=searchRetrieve&recordSchema=marcxml"
           f"&maximumRecords={max_records}&query={quote(query)}")
    text = net.get_text(url, CACHE / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".xml"))
    if text is None:
        raise RuntimeError(f"SRU 404: {query}")
    return text


def _sub(df, code):
    return [s.text or "" for s in df.findall(f"m:subfield[@code='{code}']", NS)]


def orig_year(f008: str) -> str:
    """Year of the original printing from MARC 008: date 2 for a reproduction ('r20211768': scanned 2021, printed
    1768), else date 1; '' when not a year. 264 $c of an online reproduction gives the scan year."""
    if len(f008) < 15:
        return ""
    y = f008[11:15] if f008[6] == "r" else f008[7:11]
    return y if re.fullmatch(r"1[4-9]\d\d", y) else ""


def parse(xml: str) -> list[dict]:
    """MARCXML records -> dicts with the fields we need."""
    root = ET.fromstring(xml)
    out = []
    for rec in root.iter("{http://www.loc.gov/MARC21/slim}record"):
        cf = {c.get("tag"): c.text or "" for c in rec.findall("m:controlfield", NS)}
        d = {"ppn": cf.get("001", ""), "online": cf.get("007", "").startswith("cr"),
             "vd18": [], "urn": [], "links": [], "title": "", "resp": "", "place": "",
             "publisher": "", "year": "", "extent": "", "isil": [], "author": "", "level": "",
             "parent_ppn": "", "vol_sort": "", "vol_label": "", "vol_n": "", "orig_year": orig_year(cf.get("008", ""))}
        for df in rec.findall("m:datafield", NS):
            tag = df.get("tag")
            if tag == "024":
                kind = (_sub(df, "2") or [""])[0].lower()
                for a in _sub(df, "a"):
                    if kind == "vd18":
                        d["vd18"].append(a)
                    elif kind == "urn":
                        d["urn"].append(a)
            elif tag == "245":
                d["title"] = " ".join(_sub(df, "a") + _sub(df, "b")).strip()
                d["resp"] = " ".join(_sub(df, "c"))
                d["vol_n"] = " ".join(_sub(df, "n") + _sub(df, "p")).strip()
            elif tag == "100":
                d["author"] = d["author"] or (_sub(df, "a") or [""])[0]
            elif tag == "773":
                # volume of a multi-part work: link to the parent record, sort key ("1.1786"), label ("H. 1")
                w = [x for x in _sub(df, "w") if x.startswith("(DE-627)")]
                if w:
                    d["parent_ppn"] = w[0][len("(DE-627)"):]
                    d["vol_sort"] = (_sub(df, "q") or [""])[0]
                    d["vol_label"] = (_sub(df, "g") or [""])[0]
            elif tag == "951":
                d["level"] = (_sub(df, "a") or [""])[0]   # MC = multi-part parent, MV = volume, ...
            elif tag == "264":
                d["place"] = d["place"] or "; ".join(_sub(df, "a"))
                d["publisher"] = d["publisher"] or "; ".join(_sub(df, "b"))
                d["year"] = d["year"] or "; ".join(_sub(df, "c"))
            elif tag == "300":
                d["extent"] = " ".join(_sub(df, "a"))
            elif tag == "856":
                for u in _sub(df, "u"):
                    d["links"].append({"url": u, "note": " | ".join(_sub(df, "z")),
                                       "via": "856"})
            elif tag == "776":
                for o in _sub(df, "o"):
                    if o.startswith("urn:"):
                        d["links"].append({"url": "https://nbn-resolving.org/" + o,
                                           "note": " | ".join(_sub(df, "d")), "via": "776$o"})
            elif tag == "924":
                d["isil"] += _sub(df, "b")
        out.append(d)
    return out


def vd18_base(v: str) -> str:
    """'VD18 10571795-003' -> '10571795'."""
    m = re.search(r"(\d{7}[\dX])", v)
    return m.group(1) if m else ""


def copy_key(url: str) -> str:
    """Same copy behind different resolvers (nbn-resolving.org / .de / mdz-nbn-resolving.de): key on the URN."""
    m = re.search(r"urn:nbn:[^\s?#&]+", url, re.I)
    return m.group(0).lower() if m else url.lower()


def provider(url: str) -> str:
    u = url.lower()
    for key, name in (("bvb:12", "BSB München (MDZ)"), ("mdz", "BSB München (MDZ)"),
                      ("digitale-sammlungen", "BSB München (MDZ)"), ("gbv:3:", "ULB Halle"),
                      ("uni-halle", "ULB Halle"), ("bsz:14", "SLUB Dresden"), ("slub", "SLUB Dresden"),
                      ("gbv:7", "SUB Göttingen"), ("goettingen", "SUB Göttingen"),
                      ("kobv:b4", "SBB Berlin"), ("staatsbibliothek-berlin", "SBB Berlin"),
                      ("gbv:23", "HAB Wolfenbüttel"), ("hab.de", "HAB Wolfenbüttel"),
                      ("gbv:32", "HAAB Weimar"), ("klassik-stiftung", "HAAB Weimar"),
                      ("urmel", "ThULB Jena"), ("gbv:27", "ThULB Jena"),
                      ("hebis", "hebis (Frankfurt etc.)"), ("uni-heidelberg", "UB Heidelberg"),
                      ("10.11588", "UB Heidelberg"), ("10.25673", "ULB Halle"),
                      ("uni-rostock", "UB Rostock"), ("uni-freiburg", "UB Freiburg"),
                      ("gbv:9", "UB Greifswald"), ("gbv:33", "LB MV Schwerin"), ("gbv:45", "LB Oldenburg"), ("lb-oldenburg", "LB Oldenburg"), ("wlb-stuttgart", "WLB Stuttgart"), ("bsz:24", "WLB Stuttgart"), ("degruyter", "De Gruyter (licensed)"), ("bsz:16", "UB Heidelberg"),
                      ("bsz:25", "UB Freiburg"), ("bsz:21", "UB Tübingen"), ("uni-tuebingen", "UB Tübingen"),
                      ("hbz:", "NRW (hbz)"), ("ulb.uni-bonn", "ULB Bonn"), ("uni-muenster", "ULB Münster"), ("archive.org", "Internet Archive"),
                      ("books.google", "Google Books"), ("e-rara", "e-rara (CH)")):
        if key in u:
            return name
    return "other"


def _vol_key(r: dict) -> tuple:
    """Sort volumes: by the 773 $q sort key ("1.1786", "2"), then by the volume statement."""
    nums = [int(x) for x in re.findall(r"\d+", r["vol_sort"] or r["vol_label"] or r["vol_n"])[:2]]
    return (nums or [9999], r["vol_label"])


def first_volume(parent: dict) -> dict | None:
    """The first volume of a multi-part parent record (951 MC). Volumes link to the parent in 773 $w but no SRU
    index searches that link, so search the parent's title words (and year) and keep the records whose 773 $w
    is the parent's PPN."""
    words = [w for w in re.findall(r"[^\W\d_]{4,}", parent["title"]) if w.lower() not in
             {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "eine",
              "einer", "eines", "welche", "über", "ueber", "nach", "durch"}][:6]
    words = sorted(dict.fromkeys(words), key=len, reverse=True)[:3]
    if not words:
        return None
    q = " and ".join(f'pica.tit="{w}"' for w in words)
    vols = [r for r in parse(sru(q, max_records=100)) if r["parent_ppn"] == parent["ppn"]]
    return min(vols, key=_vol_key) if vols else None


# Open digital libraries whose K10plus links carry no "kostenfrei" note (2026-12-07: 66 MK editions had only such
# links and counted as without a copy). Licensed sources (national licences "Deutschlandweit zugänglich", De Gruyter,
# Gale, EZB journal links, GBV document server PDFs, DNB services) never count.
OPEN_LINK = re.compile(
    r"nbn-resolving\.(?:de|org)/urn:nbn:de:|mdz-nbn-resolving\.de|resolver\.sub\.uni-goettingen\.de|"
    r"(?:dx\.)?doi\.org/10\.(?:25673|20345)/|viewer\.tiho-hannover\.de|kruenitz1\.uni-trier\.de|dlib\.gnm\.de|"
    r"archive\.thulb\.uni-jena\.de|ark\.bnf\.fr|gallica\.bnf\.fr|books\.google\.|reader\.digitale-sammlungen\.de|"
    r"digitale-sammlungen\.de|iiif\.ub\.uni-leipzig\.de|archive\.org/details/|e-rara\.ch|digi\.ub\.uni-heidelberg\.de|"
    r"digital\.slub-dresden\.de|digitale\.bibliothek\.uni-halle\.de|opendata\.uni-halle\.de|diglib\.hab\.de|"
    r"dl\.ub\.uni-freiburg\.de|digitale-bibliothek-mv\.de|digital\.staatsbibliothek-berlin\.de", re.I)
CLOSED_NOTE = re.compile(r"lizenzpflichtig|deutschlandweit zugänglich|nationallizenz", re.I)


def is_free(url: str, note: str, via: str = "") -> bool:
    """A free digitized copy: K10plus says "kostenfrei", or it is an online reproduction (776$o), or the link
    leads to an open digital library and carries no licence note."""
    if "kostenfrei" in (note or "").lower() or via == "776$o":
        return True
    return bool(OPEN_LINK.search(url or "")) and not CLOSED_NOTE.search(note or "")


def resolve(vd18_number: str, first_vol: bool = True) -> tuple[list[dict], list[dict]]:
    """Return (K10plus records carrying this VD18 number, candidate copies). For a multi-part parent without
    copies of its own, the copies of its first volume (D21) are added, marked with `volume`."""
    recs = [r for r in parse(sru(f"pica.all={vd18_number}"))
            if any(vd18_base(v) == vd18_number for v in r["vd18"])]
    copies, seen = [], set()

    def add(r: dict, volume: str = "") -> None:
        for l in r["links"]:
            url = l["url"].replace("http://", "https://")
            if copy_key(url) in seen:
                continue
            seen.add(copy_key(url))
            copies.append({"vd18": vd18_number, "k10plus_ppn": r["ppn"], "record_online": r["online"],
                           "url": url, "via": l["via"], "note": l["note"],
                           "free": is_free(url, l["note"], l["via"]),
                           "provider": provider(url), "volume": volume})

    for r in recs:
        add(r)
    if first_vol and not copies:
        for parent in [r for r in recs if r["level"] == "MC"]:
            vol = first_volume(parent)
            if not vol:
                continue
            label = vol["vol_label"] or vol["vol_sort"] or vol["vol_n"] or "1"
            add(vol, label)
            for nr in {vd18_base(v) for v in vol["vd18"]} - {"", vd18_number}:
                for r in resolve(nr, first_vol=False)[0]:
                    add(r, label)
            if copies:
                break
    return recs, copies


STATUS_COLS = ["record_id", "vd18", "status", "n_k10plus", "n_copies", "k10plus_ppns", "k10plus_title",
               "k10plus_resp"]
COPY_COLS = ["record_id", "vd18", "k10plus_ppn", "record_online", "url", "via", "note", "free", "provider", "volume"]


def _append(path: Path, rows: list[dict], cols: list[str]) -> None:
    if not rows:
        return
    df = pd.DataFrame(rows).reindex(columns=cols)
    df.to_csv(path, mode="a", header=not path.exists() or path.stat().st_size == 0, index=False,
              lineterminator="\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--sample", type=int)
    g.add_argument("--all", action="store_true")
    g.add_argument("--record-ids", help="file with one record_id per line")
    ap.add_argument("--out-prefix", default="vd18", help="outputs: <prefix>_resolve.csv, <prefix>_copies.csv")
    ap.add_argument("--fresh", action="store_true", help="start the outputs anew instead of resuming")
    a = ap.parse_args()
    out_status = OUT_STATUS.with_name(f"{a.out_prefix}_resolve.csv")
    out_copies = OUT_COPIES.with_name(f"{a.out_prefix}_copies.csv")

    recs = pd.read_csv(RECORDS, dtype=str).fillna("")
    vd18 = recs[(recs.source == "VD18") & (recs.vd_number != "")].drop_duplicates("vd_number")
    if a.sample:
        vd18 = vd18.sample(a.sample, random_state=SEED)
    elif a.record_ids:
        vd18 = vd18[vd18.record_id.isin(set(Path(a.record_ids).read_text(encoding="utf-8").split()))]
    else:
        vd18 = vd18.sample(frac=1, random_state=SEED)   # random order: a partial run is a random sample

    # resume (D26): records already written (and not errors) are skipped; rows are appended as they finish
    if a.fresh or a.sample or a.record_ids:
        for f in (out_status, out_copies):
            f.unlink(missing_ok=True)
    done = set()
    if out_status.exists() and out_status.stat().st_size:
        old = pd.read_csv(out_status, dtype=str).fillna("")
        keep = old[~old.status.str.startswith("error")]
        done = set(keep.record_id)
        if len(keep) < len(old):   # drop error rows so they are retried
            keep.to_csv(out_status, index=False, lineterminator="\n")
        if out_copies.exists() and out_copies.stat().st_size:   # and copies of records not finished
            c = pd.read_csv(out_copies, dtype=str)
            if (~c.record_id.isin(done)).any():
                c[c.record_id.isin(done)].to_csv(out_copies, index=False, lineterminator="\n")
    todo = vd18[~vd18.record_id.isin(done)]
    run_dir = ROOT / "runs" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"_resolve_k10plus_{a.out_prefix}")
    run_dir.mkdir(parents=True, exist_ok=True)
    log_file = run_dir / "log.txt"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        print(line, flush=True)
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    net.set_logger(log)
    log(f"K10plus resolve: {len(vd18)} records, {len(done)} done before, {len(todo)} to do -> {out_status.name}")
    t0, last, counts = time.time(), 0.0, {}
    for i, r in enumerate(todo.itertuples(), 1):
        nr = vd18_base(r.vd_number)
        try:
            k, c = resolve(nr)
            st = ("no_k10plus_record" if not k else "digitized" if c else "no_digital_copy")
            row = {"record_id": r.record_id, "vd18": nr, "status": st, "n_k10plus": len(k),
                   "n_copies": len(c), "k10plus_ppns": " ".join(x["ppn"] for x in k),
                   "k10plus_title": k[0]["title"] if k else "", "k10plus_resp": k[0]["resp"] if k else ""}
            copies = [{"record_id": r.record_id, **x} for x in c]
        except Exception as exc:  # noqa: BLE001 - record, retry on the next run
            st, row, copies = "error", {"record_id": r.record_id, "vd18": nr, "status": f"error: {exc}"[:200]}, []
        _append(out_copies, copies, COPY_COLS)     # copies first: a crash between the two re-does the record
        _append(out_status, [row], STATUS_COLS)
        counts[st] = counts.get(st, 0) + 1
        if time.time() - last >= 60 or i == len(todo):
            last = time.time()
            rate = i / max(1e-9, last - t0) * 60
            eta = (len(todo) - i) / max(rate, 1e-9)
            log(f"{i}/{len(todo)} ({rate:.0f}/min, ETA {eta / 60:.1f} h) {counts}")
    log(f"done: {counts}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
