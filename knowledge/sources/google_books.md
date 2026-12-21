# Google Books

_Last verified: 2026-12-08 · code: `resolver/google_books.py`, `mk_find.py --gbooks` · decisions: D10, D25, D52, **D54** · reports: `mk_find_pilot.md`, `mk_copy_routes.md`, `tpdp_copies_report.md`_

**What it holds:** scans from many partner libraries (BSB, ÖNB, Bern, Zürich, Basel, Prague, Harvard, Columbia,
Chicago, California, British Library, Ghent …). 340 of the 473 TPDP links are Google Books: David's main source in
the dissertation. **A finding aid, not a page source** (D54): pages come from the owning library.

**Access:** API `https://www.googleapis.com/books/v1/volumes`; key in the `X-Goog-Api-Key` header (`.env` on the
laptop, injected by the proxy in the cloud). **`country=DE` is needed** from the cloud. Partial responses (`fields`)
and gzip.

**Queries that work:**
- `filter=full` (full view only): Google lists catalogue-only `…ACAAJ` records before scans.
- Proper author and title forms beat MK title words, which drown in review journals and book lists: let a model
  identify the work first (`mk_find --identify`, Haiku is enough).
- **Layered year window** around the catalogue year: −2/+3, else ±5, else ±10 (David's practice; nearly all finds
  in the first tier).
- Drop periodicals and reference works (Zeitung, Journal, Bibliothek, Lexikon …) unless the MK title is one.
- **The owning library** is in `industryIdentifiers` of type `OTHER` (`BSB:BSB…`, `ONB:+Z…`, `UBBE:…`, `NKP:…`,
  `HARVARD:…`), **only in search results; the volume GET lacks it**.
- Book URLs come as `books?id=<ID>` and `/books/edition/<name>/<ID>` (`mk_find.gid_of`).

**Limits and etiquette:** **≈ 1,000 queries a day** (429 "quota exceeded"; resets at midnight Pacific). Raising it:
Cloud console → the key's project → Books API → Quotas (forum reports: needs billing; the old Books form is dead).
Raising the quota (2026-12-08): the console's "apply here" link led David to a generic help page: a dead end.
The $300 Cloud free trial does not buy quota (the Books API has no paid tier); upgrading to a paid account may unlock
quota requests (forum claim, unverified). Only 10 results per search, and the API's ranking is worse than the website's. **No automatic downloads from Google**
(bot checks; D10/D54).

**Reachable from:** cloud and laptop.

**What we measured:** D51 sample: 4.5% usable, nothing unique beside MDZ + DDB (title-word queries). Pilot on the 75
dissertation titles we miss (2026-12-08): catalogue title only 6 usable; + Haiku's identification 12 (8 the very
book David used); the API did not return David's book for 51 of 75.

**What failed, and why:** title-word queries; volume GET for owner ids; long runs (quota).

**Open ideas:** control search with David's own titles (is the API the ceiling?); a raised quota.
