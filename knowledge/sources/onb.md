# ÖNB Wien (Austrian National Library) and Austrian Books Online (ABO)

_Last verified: 2026-12-08 · code: `resolver/lib_search.py`, `mk_find.py --libs` · decisions: D54_

**What it holds:** the ÖNB's historical holdings; **ABO** is its Google-scanned collection (public domain, free to
read, IIIF at `iiif.onb.ac.at`). Google Books names ÖNB as the owner of many scans of MK translations we miss
(10 of the owner ids in the pilot).

**Access:** Ex Libris Alma SRU, MARCXML, no key:
`https://obv-at-oenb.alma.exlibrisgroup.com/view/sru/43ACC_ONB`.

**Queries that work:** CQL `alma.title all "w1 w2 w3" and alma.creator=<surname> and alma.main_pub_date>=Y1 and
alma.main_pub_date<=Y2`. `alma.all_for_ui` returned 0 where `alma.title` found records. Digitized copies: MARC 856
`$u` `http://data.onb.ac.at/ABO/%2BZ<number>`; `data.onb.ac.at/imgk/…` links are **catalogue-card scans**, not the
book.

**Limits and etiquette:** answers in < 1 s; 1 request/s.

**Reachable from:** cloud (hosts added 2026-12-08) and laptop. The search website (`search.onb.ac.at`) is not needed.

**What we measured** (2026-12-08, `reports/mk_find_pilot.md`): with swisscovery, on the copy-finding test set: 26 of
the 75 books David found by hand that the pipeline missed (23 the very book), 50 of 443 nine-catalogue editions without
a copy, 16 of 138 `Not found` entries; ÖNB supplied 39 of the 71 usable finds. Raised the nine-catalogue copy rate
from 44.3% to 49.3% (`same_edition` only).

**IIIF from the cloud (2026-12-08):** `iiif.onb.ac.at` and `digital.onb.ac.at` are on the allowlist but **reset the
connection** (curl 35) from the cloud, even for `/`; `data.onb.ac.at` (the ABO links) is not allowlisted. So the ABO
pages must be tried from the laptop first: manifest pattern
`https://iiif.onb.ac.at/presentation/ABO/+Z<number>/manifest/`: **verified from the laptop** (2026-12-08, IIIF
Presentation 2, metadata with GND links). Rule in `survey.manifest_url`; survey ÖNB from the laptop under its own
prefix (`--out-prefix mk_onb_survey`, then `ocr_pages --survey mk_onb_survey`).

**Survey (2026-12-08, laptop):** 488 of 521 ABO copies with a manifest (33 → 404), ≈ 3,600 books/h; no OCR in the
manifests (own OCR needed); the ranges are Google's page classes in English and German (Front Cover/Vordeckel,
Title/Titelseite, Chapter/Kapitel, Table of Contents, Index/Register, Back Cover/Hinterdeckel), not the book's own
sections: no "Vorrede" from the TOC, the front pages are read in steps as for books without a TOC.
