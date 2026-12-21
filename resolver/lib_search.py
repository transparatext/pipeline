"""Catalogues outside Germany, searched for digitized copies (D54 idea 3, 2026-12-08).

The Google Books pilot showed that the scans of the MK translations we miss are mostly owned by libraries outside
Germany (ÖNB Vienna, Bern, Basel, Zürich, Prague, US libraries), which K10plus, MDZ and DDB do not cover. Two of
them have open SRU interfaces (Ex Libris Alma) whose records carry the link to the digitized copy:

- **ÖNB** (`43ACC_ONB`): 856 links to `data.onb.ac.at/ABO/+Z…`: Austrian Books Online, the ÖNB's Google-scanned
  collection, free to read and with IIIF (`iiif.onb.ac.at`).
- **swisscovery** (`41SLSP_NETWORK`, the Swiss academic network: Bern, Basel, Zürich, Lausanne …): 856 links to the
  libraries' Google scans (`urn.ub.unibe.ch/…:full:google`), e-rara and e-manuscripta.

Only records with such a link are returned. Answers are cached in `cache/libs/`; one request per second per host
(`resolver.net`). Not covered yet: the Czech National Library (Kramerius answers free text with single pages; needs
its model/accessibility filters worked out) and HathiTrust (its search sits behind a Cloudflare challenge, which we
do not solve (D40); its Bib API answers by OCLC number only).
"""
from __future__ import annotations

import hashlib
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from resolver import net

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
CACHE = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache")) / "libs"
LIBS = {
    "onb": "https://obv-at-oenb.alma.exlibrisgroup.com/view/sru/43ACC_ONB",
    "swiss": "https://swisscovery.slsp.ch/view/sru/41SLSP_NETWORK",
}
NAME = {"onb": "ÖNB Wien (ABO)", "swiss": "swisscovery"}
M = "{http://www.loc.gov/MARC21/slim}"
DIGITAL = re.compile(r"/ABO/|full:google|e-rara|10\.3931/|e-manuscripta|books\.google|digital\.onb|hathitrust", re.IGNORECASE)
SKIP_WORDS = {"uebersetzt", "übersetzt", "übersetzet", "uebersetzet", "franzoesischen", "französischen",
              "englischen", "italienischen", "lateinischen", "spanischen", "hollaendischen", "holländischen",
              "theile", "theil", "bänden", "baenden", "auflage", "verbesserte", "vermehrte", "deutsch", "deutschen",
              "herausgegeben", "nebst", "einer", "eines", "welche", "welcher", "worinnen", "darinnen"}


def words(title: str, n: int = 3) -> list[str]:
    """The n longest distinctive words of a title, in its own spelling (the catalogues keep the old spelling)."""
    w = [x for x in re.findall(r"[A-Za-zÄÖÜäöüßſ]{5,}", str(title or "").replace("ſ", "s"))
         if x.lower() not in SKIP_WORDS]
    w = list(dict.fromkeys(w))
    return sorted(w, key=len, reverse=True)[:n]


def cql(title_words: list[str], surname: str, year: int, span: int = 10) -> str:
    q = [f'alma.title all "{" ".join(title_words)}"']
    if surname:
        q.append(f"alma.creator={surname}")
    q.append(f"alma.main_pub_date>={year - span} and alma.main_pub_date<={year + span}")
    return " and ".join(q)


def _sub(df, code: str) -> list[str]:
    return [s.text or "" for s in df.findall(f"{M}subfield[@code='{code}']")]


def parse(xml: str) -> tuple[int, list[dict]]:
    """(numberOfRecords, records with a digital link) from an Alma SRU MARCXML answer."""
    x = ET.fromstring(xml)
    tot = int(x.findtext("{http://www.loc.gov/zing/srw/}numberOfRecords") or 0)
    out = []
    for rec in x.iter(f"{M}record"):
        def f(tag: str, code: str, rec=rec) -> list[str]:
            return [v for df in rec.findall(f"{M}datafield[@tag='{tag}']") for v in _sub(df, code)]
        links = [u for u in f("856", "u") if DIGITAL.search(u)]
        if not links:
            continue
        c008 = next((c.text or "" for c in rec.findall(f"{M}controlfield[@tag='008']")), "")
        y = c008[7:11]
        year = int(y) if y.isdigit() else None
        if year is None:
            m = re.search(r"1[5-9]\d\d", " ".join(f("264", "c") + f("260", "c")))
            year = int(m.group(0)) if m else None
        title = " ".join(f("245", "a") + f("245", "b")).replace("<<", "").replace(">>", "")
        out.append({"title": re.sub(r"\s+", " ", title).strip(" /:;"),
                    "author": "; ".join(f("100", "a") + f("700", "a")[:2]),
                    "place": "; ".join(f("264", "a") + f("260", "a")).strip(" :;"),
                    "publisher": "; ".join(f("264", "b") + f("260", "b")).strip(" ,;"),
                    "year": year, "url": links[0], "links": " ".join(links),
                    "id": next((c.text or "" for c in rec.findall(f"{M}controlfield[@tag='001']")), "")})
    return tot, out


def search(lib: str, query: str, n: int = 25) -> tuple[int, list[dict]]:
    params = {"version": "1.2", "operation": "searchRetrieve", "query": query, "maximumRecords": str(n)}
    key = hashlib.sha256(f"{lib}|{query}|{n}".encode()).hexdigest()[:24]
    text = net.get_text(LIBS[lib], CACHE / lib / f"{key}.xml", params=params)
    return parse(text) if text else (0, [])
