"""Which Phase Two sources answer from here (booms/feasibility.csv, issue #63).

One GET per distinct `source` URL (polite: one at a time, 2 s apart, our User-Agent); prints status and time and,
with --write, fills the sheet's `reach_laptop` column ("200 (0.4 s)", "403", "timeout" …). No retries, no bot
challenges solved (D40): a challenge page counts as not reachable. $0 (no model calls).

    uv run python scripts/probe_hosts.py --write
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)
SHEET = ROOT / "booms" / "feasibility.csv"
CHALLENGE = ("anubis", "cf-chl", "just a moment", "verifying your browser", "proof-of-work")
# --endpoints: the data services themselves (round 1 often hit documentation pages). Several URLs are guesses from
# memory (marked ?): a failure there may mean a wrong URL, not a closed door.
ENDPOINTS = {
    "Gallica (BnF)": "https://gallica.bnf.fr/SRU?operation=searchRetrieve&version=1.2"
                     "&query=dc.title%20all%20%22traduit%22&maximumRecords=1",
    "BnF Catalogue général (SRU)": "https://catalogue.bnf.fr/api/SRU?version=1.2&operation=searchRetrieve"
                                   "&query=bib.title%20all%20%22traduit%22&maximumRecords=1",
    "EEBO-TCP (Phases 1 and 2)": "https://ota.bodleian.ox.ac.uk/repository/xmlui/handle/20.500.12024/5",
    "EEBO-TCP on GitHub (?)": "https://github.com/textcreationpartnership/A00002",
    "CBETA XML-P5": "https://github.com/cbeta-org/xml-p5",
    "NDL Search OpenSearch API (?)": "https://ndlsearch.ndl.go.jp/api/opensearch?title=%E7%BF%BB%E8%A8%B3&cnt=1",
    "NDL Digital Collections": "https://dl.ndl.go.jp/",
    "VD16 via B3Kat SRU (?)": "http://bvbr.bib-bvb.de:5661/bvb01sru?version=1.1&operation=searchRetrieve"
                              "&query=marcxml.title%3DVorrede&maximumRecords=1",
    "VD16 (Gateway Bayern)": "https://www.gateway-bayern.de/",
    "CCPB (new address ?)": "https://ccpb.cultura.gob.es/",
    "ESTC beta at CERL (?)": "https://estc.cerl.org/",
    "USTC search (?)": "https://www.ustc.ac.uk/explore",
}


def probe(url: str, ua: str) -> str:
    t0 = time.time()
    try:
        r = requests.get(url, headers={"User-Agent": ua}, timeout=20, allow_redirects=True)
    except requests.Timeout:
        return "timeout"
    except requests.RequestException as exc:
        return f"error: {type(exc).__name__}"
    head = r.text[:4000].lower() if "text" in r.headers.get("content-type", "") else ""
    tag = " (bot check)" if any(c in head for c in CHALLENGE) else ""
    return f"{r.status_code}{tag} ({time.time() - t0:.1f} s)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write the results into reach_laptop")
    ap.add_argument("--endpoints", action="store_true", help="test the data services (ENDPOINTS) instead; with "
                    "--write, results go to booms/endpoints_probe.csv (the sheet stays as it is)")
    a = ap.parse_args()
    if a.endpoints:
        from resolver.net import UA
        out = []
        for i, (name, u) in enumerate(ENDPOINTS.items(), 1):
            r = probe(u, UA)
            out.append({"resource": name, "url": u, "result": r, "date": datetime.now(UTC).date().isoformat()})
            print(f"{i}/{len(ENDPOINTS)} | {r:<28} | {name} | $0 (no model calls)", flush=True)
            time.sleep(2)
        if a.write:
            p = ROOT / "booms" / "endpoints_probe.csv"
            with p.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(out[0]), lineterminator="\n")
                w.writeheader()
                w.writerows(out)
            print(f"written {p.relative_to(ROOT)}")
        return
    from resolver.net import UA
    rows = list(csv.DictReader(SHEET.open(encoding="utf-8")))
    urls = sorted({r["source"] for r in rows if r["source"].startswith("http")})
    res: dict[str, str] = {}
    for i, u in enumerate(urls, 1):
        res[u] = probe(u, UA)
        print(f"{i}/{len(urls)} | {res[u]:<28} | {u} | $0 (no model calls)", flush=True)
        time.sleep(2)
    if a.write:
        for r in rows:
            if r["source"] in res:
                r["reach_laptop"] = f"{res[r['source']]}, {datetime.now(UTC).date().isoformat()}"
        with SHEET.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        print(f"written {SHEET.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
