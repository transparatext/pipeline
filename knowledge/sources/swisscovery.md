# swisscovery (SLSP: Swiss academic libraries) and their Google scans

_Last verified: 2026-12-08 · code: `resolver/lib_search.py`, `mk_find.py --libs` · decisions: D54_

**What it holds:** the network catalogue of Swiss academic libraries (Bern, Basel, Zürich ZB, Lausanne …). Records
link to the libraries' **Google scans** and to e-rara / e-manuscripta. Bern (UBBE), Zürich (ZHBL) and Basel (UBBS)
appear as owners of Google scans of MK translations we miss.

**Access:** Ex Libris Alma SRU, MARCXML, no key: `https://swisscovery.slsp.ch/view/sru/41SLSP_NETWORK`.

**Queries that work:** CQL as for ÖNB (`alma.title all "…"`, `alma.creator=`, `alma.main_pub_date>=`). Digital links:
856 `$u` `https://urn.ub.unibe.ch/urn:ch:slsp:UBBE-…:full:google` (Bern's Google copy), e-rara DOIs
(`10.3931/e-rara-…`). Records often carry OCLC numbers (035 `(OCoLC)…`): a key for the HathiTrust Bib API.

**Limits and etiquette:** ≈ 1.2 s an answer; 1 request/s. One proxy hiccup in 600 editions, retried fine.

**Reachable from:** cloud (added 2026-12-08) and laptop.

**What we measured** (2026-12-08, `reports/mk_find_pilot.md`): *Ethelinde* (1792) found with Bern's Google scan; with
ÖNB, 26 of the 75 books David found by hand that the pipeline missed; swisscovery supplied 32 of the 71 usable finds.

**Full run (2026-12-08, morning):** with ÖNB, a `same_edition` copy for 975 of the 9,143 MK translations without one:
ÖNB ABO 516, Bern's Google scans 393, e-rara 38, Google Books 28 (as first pick). Bern's scans (`urn.ub.unibe.ch/…:full:google`)
lead to Google: no script route to the pages; e-rara has IIIF (see `e_rara.md`).
