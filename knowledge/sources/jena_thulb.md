# ThULB Jena (UrMEL / collections.thulb.uni-jena.de)

_Last verified: 2026-12-03 · code: `resolver/net.py` (`GUARDED`) · decisions: **D40**_

**What it holds:** the only usable copy for ≈ 557 records (VD18 304, VD17 253); also the Digital Historical Library
(Gotha/Erfurt holdings, `dhb.thulb.uni-jena.de`).

**Access:** via nbn-resolving.org (Jena's own `/resolve/urn/` gave 404 for these URNs); the derivate's METS (DFG
profile: pages, ALTO where present, logical sections).

**Limits and etiquette — agreed with the library** (Thomas Scheffler, 2026-12-02; Yale got "bonus points" with their
behaviour-based protection): one request after another, at most 1/s (we use 1.5 s); a 2-minute rest after every book
and after every 200 requests; honour status codes; our own User-Agent; watch `X-Reputation` ("OK (12.3)" fine;
negative → pause 2 min); a proof-of-work challenge (302 to `/rep-pow-challenge`) is never solved: pause 2, 4, 8 … 30
minutes, give up after 6 in a row. **Tell Mr Scheffler afterwards whether the tips helped** (he asked).

**Reachable from:** **the laptop on the Yale VPN only.** From the cloud the first request got "WARN (-200.21)" and the
challenge; from a café, "WARN (-300)" unchanged over 23 minutes.

**What we measured:** VD18 ≈ 17 h, VD17 ≈ 14 h estimated, mostly rests.

**Re-read (2026-12-09):** 121 Jena books (VD17 28, VD18 93) had a whole-work range (see
`german_iiif_libraries.md`); 46 were read on ≤ 3 pages. `ocr_pages --replan` with SBB and Jena together, on the VPN.
