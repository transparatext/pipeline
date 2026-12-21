"""Which of the generic survey's libraries answer from the laptop, and how (2026-12-14): a short look before the
generic survey runs again, at what the cloud cannot reach.

For two failed books per library host (`<corpus>_survey_books.csv`, the generic libraries, status not ok):
- where the DDB has the copy's METS (`resolver.survey.ddb_mets`): one page image and one ALTO file from the library,
  as the survey and own OCR would ask them (are images and text behind the same wall as the web pages?);
- else the copy link itself, followed: final address, status, type, a bot-check page or not, and any IIIF manifest,
  METS or OAI link on the page (the clues for a new rule: WLB Stuttgart, Deutsches Museum, Hamburg …).
Polite: one request at a time, 2 s apart, our User-Agent, no retries, no bot check ever solved (D40). About 60
requests, 2–3 minutes. $0 (no model calls). Writes reports/probe_generic_libraries.md (paste it to Claude).

    uv run python scripts/probe_generic_libraries.py
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)
OUT = ROOT / "reports" / "probe_generic_libraries.md"
BOT = ("within.website", "anubis", "js_check_verify", "cf-chl", "just a moment", "verifying your browser",
       "proof-of-work", "rep-pow-challenge", "not a bot")
CLUES = re.compile(r"""https?://[^"'\s<>]*(?:manifest|mets|iiif|i3f|/oai|presentation)[^"'\s<>]*""", re.I)


def look(url: str, ua: str) -> dict:
    t0 = time.time()
    try:
        r = requests.get(url, headers={"User-Agent": ua}, timeout=25, allow_redirects=True)
    except requests.RequestException as exc:
        return {"result": f"{type(exc).__name__}", "final": "", "type": "", "bytes": 0, "bot": "", "clues": "",
                "seconds": round(time.time() - t0, 1)}
    ctype = r.headers.get("Content-Type", "").split(";")[0]
    text = r.text[:60000] if ctype.startswith("text") or "xml" in ctype or "json" in ctype else ""
    clues = sorted(set(CLUES.findall(text)))[:4]
    return {"result": str(r.status_code), "final": r.url, "type": ctype, "bytes": len(r.content),
            "bot": "BOT PAGE" if any(b in text.lower() for b in BOT) else "",
            "clues": " ".join(clues), "seconds": round(time.time() - t0, 1)}


def lib_key(url: str) -> str:
    if m := re.search(r"urn:nbn:de:([a-z]+:\d+|\d{4})", url, re.I):
        return "urn " + m.group(1)
    return re.sub(r"^https?://([^/]+).*", r"\1", url) or "(no link)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=2, help="books per library host")
    a = ap.parse_args()
    from resolver import survey, survey_all
    from resolver.net import UA
    samples = []
    for corpus, copies in (("vd18", survey_all.copies_vd18), ("vd17", survey_all.copies_vd17)):
        b = pd.read_csv(ROOT / "data" / "interim" / f"{corpus}_survey_books.csv", dtype=str).fillna("")
        bad = b[b.provider.isin(survey_all.GENERIC) & (b.status != "ok") & (b.url != "")]
        c = survey_all.pick(copies(), sorted(survey_all.GENERIC))
        c = c[c.record_id.isin(bad.record_id) & (c.url != "")].assign(key=lambda d: d.url.map(lib_key))
        for _, g in c.groupby("key"):
            samples += [(corpus, x) for x in g.head(a.per).to_dict("records")]
    lines = [f"# Generic libraries probed from the laptop ({datetime.now():%Y-%m-%d %H:%M})", "",
             "| corpus | library | via | asked | result | type | bytes | bot | final address / clues |",
             "|---|---|---|---|---|---|---|---|---|"]
    print(f"{len(samples)} books to look at, 2 s apart | $0 (no model calls)", flush=True)
    for i, (corpus, copy) in enumerate(samples, 1):
        key, asks = lib_key(copy["url"]), []
        try:
            murl = survey.ddb_mets(copy)
        except Exception as exc:  # noqa: BLE001  (a probe: note it and go on)
            murl = None
            print(f"  DDB lookup failed: {exc}")
        if murl:
            pages = survey.parse_mets_pages(survey.get(murl, "iiif") or "")[0]
            p = next((x for x in pages[2:] + pages if x["image"]), None)
            if p:
                asks.append(("DDB METS: image", p["image"]))
            if p and p["ocr_url"]:
                asks.append(("DDB METS: ALTO", p["ocr_url"]))
        else:
            asks.append(("copy link", copy["url"]))
        for via, u in asks:
            r = look(u, UA)
            lines.append(f"| {corpus} | {key} | {via} | {u[:80]} | {r['result']} ({r['seconds']} s) | {r['type']} | "
                         f"{r['bytes']} | {r['bot']} | {r['final'][:90]} {r['clues'][:200]} |")
            print(f"{i}/{len(samples)} | {key} | {via} | {r['result']} {r['type']} {r['bot']} | {r['final'][:80]}",
                  flush=True)
            time.sleep(2)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
