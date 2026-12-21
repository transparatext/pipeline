# Copy routes: register (step 2 — find a copy; step 3 — read its pages)

_Started 2026-12-09 (David: "are we keeping good track of all the routes we've tried, and which remain to be
tried?"). One row per route, by what it gives; source details in the pages of `INDEX.md`. Update a row when a
route is run, measured, unlocked or given up. Yields for the Messkataloge are on the 18,084 searched translations
1750–1830 (`reports/mk_find_full.md`), cumulative order as there._

## Finding a copy (Messkataloge)

| Route | Status | Yield (MK 1750–1830) | Next / what would unlock more |
|---|---|---|---|
| K10plus title search + its links (IA, MDZ, library scans) | done 1750–1830; running 1831–1860, then before 1750 | 28.5% | — |
| MDZ search (BSB holdings, not in K10plus) | done | with DDB + looser K10plus → 45.2% (+16.7) | — |
| DDB API (German aggregator) | done | (in the line above) | — |
| Looser K10plus (other editions) | done | (in the line above) | — |
| ÖNB catalogue (Alma SRU) | done | → 50.6% (+5.4, with swisscovery) | — |
| swisscovery (Alma SRU; e-rara, Bern's Google scans) | done | (in the line above) | — |
| HathiTrust (HathiFiles offline match) | done (1690–1870 extract ready for new periods) | → 53.7% (+3.1; 558 found by no other route) | the pages: see "Reading" |
| Google Books API (finding aid) | pilot only (D54): with DDB it added nothing new; quota ≈ 1,000/day | ≈ 0 beyond the others | not worth a full run (2026-12-07) |
| Other editions (`other_edition` verdicts) | judged; 1,957 to read by hand | 53.7% → 59.6% generous | David's to-read sheet, or a second-model check |
| B3Kat SRU (Bavarian union catalogue) | not reached (no answer from the cloud) | — | try from the laptop; overlaps the MDZ search |
| DNB SRU | proxy-blocked in the cloud | — | low: DNB has few digitized old prints (unverified) |
| Europeana API (`api.europeana.eu`, key; the demo key `api2demo` works for probes) | **probed 2026-12-09**: no new copy | 0 real finds in a random 80 of the 7,309 MK translations 1750–1830 with no copy (7 hits, all other works with similar short titles; upper bound ≈ 4% at 95%) | not worth a full run now: its German texts 1750–1830 (636,106) are BSB 430k, ÖNB 146k, then DDB libraries we already search |
| Polish digital libraries (via Europeana; FBC aggregator) | **probed 2026-12-09** | in Europeana: 59,889 texts 1750–1830 from Polish libraries, all tagged `pl` at collection level; ≈ 130 German titles with „übersetzt“ (Elbląg, Wrocław, BN, Jagiellonian); 0 in the 80-gap sample | FBC's own API sits behind a browser-verification page (not solved, D40); a small route: at most a few hundred translations, mostly found elsewhere; revisit after 1830 |
| WorldCat (OCLC Discovery / Access Options / Search API v2) | docs read 2026-12-10: every API needs a key from a subscribing library (`worldcat_oclc.md`) | — | ask Yale Library whether it subscribes and lets a researcher use a key |
| KVK (Karlsruhe meta-catalogue) | not a route: no API (scraping it would be impolite) | — | — |

**What the gap is made of** (18,084 searched, 1750–1830): ≈ 54–60% have a copy. Of the other ≈ 40%, we cannot yet
tell how many were (a) never printed as announced, (b) printed but never digitized, (c) digitized somewhere we do not
search. The dissertation found ≈ 77% by hand on nine catalogues, mostly via Google Books (340 of 473 links), so (c)
is real but much of what Google shows comes from owners we already search (BSB, ÖNB, Bern) or HathiTrust.

## Reading the pages of a copy found

| Route | Status | Books | Next / what would unlock more |
|---|---|---|---|
| MDZ IIIF + hOCR (≈ 5,000 requests a day; not binding so far) | works | most VD17/VD18/MK copies | — |
| Internet Archive mirror of BSB scans | works (laptop; IA's file hosts are not reachable from the cloud) | ≈ half of MDZ books | — |
| SBB (ALTO OCR), German IIIF libraries (own OCR), Heidelberg, e-rara | works | — | — |
| ÖNB IIIF | works from the laptop (resets from the cloud) | 488 MK books surveyed | own OCR queued |
| **HathiTrust pages** | **blocked**: the viewer is behind a Cloudflare challenge (never solved, D40) | 558 MK translations 1750–1830 found only here; far more after 1830 (the extract's median year is 1846) | **Yale (a HathiTrust member):** research datasets of public-domain full text (OCR) on request; a member login for PDF downloads by hand. *Both from memory, unverified: hathitrust.org refuses scripts (2026-12-09); David to check in the browser or with Yale Library.* HTRC Extracted Features (per-page token counts) could at least tell which volumes have a "Vorrede" page |
| **Internet Archive items** (not BSB mirrors: Google scans `bub_gb_…`/`…goog`, others) | **built 2026-12-11** (`resolver.ia_items`: the IA's own OCR, no images; laptop) | 1,936 MK records, ≈ half German | run it (RUNS.md `mk-ia-items`) |
| **Libraries without a rule of their own** (Weimar, Tübingen, WLB, NRW, Oldenburg, hebis, "other") | **generic rule 2026-12-11** (`survey.generic_manifest`: Goobi viewer, Visual Library, IIIF link on the page) | VD17 673, VD18 625, MK 1,053 | run it (`vd-survey-generic`, `mk-survey-generic`); see which open |
| **WLB Stuttgart, LB Oldenburg, Deutsches Museum, UB Tübingen** | **rules of their own 2026-12-21** (D85: `survey.four_libraries`; Oldenburg through `resolver.oldenburg_oai`) | 357 records without text (VD18 177, VD17 3, MK 177) | laptop: `four-libs-*` in RUNS.md; Tübingen only if OpenDigi answers the laptop |
| Google-only scans (owners not otherwise reachable: Bodleian, BL, Ghent, Lyon …) | no script route (D54) | ≈ 400 MK translations 1750–1830 | by hand only |
| ThULB Jena | laptop on the Yale VPN, under agreed rules | ≈ 557 sole copies (VD) | runs |
| ULB Halle | **open since Halle's answer (2026-12-18, D83)**: OAI METS → IIIF manifest → ALTO + IIIF images; pages, `/retrieve/` images and PDFs stay walled | 1,281 VD18 + 457 VD17 records unread (2026-12-10) | `resolver.halle_harvest`, then the survey with `--providers "ULB Halle"` (RUNS.md `halle-*`) |
| UB Rostock | Anubis bot check | 441 VD18 + 97 VD17 records unread (2026-12-10) | **email**: the same ask |

## Asks to people (none sent yet; drafts and status in `knowledge/outreach.md`)

1. **Yale Library / HathiTrust** (largest): confirm Yale's membership and the research-dataset terms. Then request the
   public-domain OCR text of our HathiTrust-only volumes (a list of HathiTrust ids, ≈ 600 for 1750–1830, more after
   the 1831–1860 search). Also: an OCLC/WorldCat API key, if Yale has one for research use.
2. **UB Rostock and ULB Halle:** an allowlist for a named research client (user agent with contact, 1 request/s,
   front and back matter only); the counts above.
3. Not worth an email: Google (no bulk access to partner scans), MDZ (the allowance has not been binding).

**Phase Two sources (2026-12-10):** other booms' catalogues, lists of translations and texts are in
`booms/feasibility.csv`. Laptop probes: B3Kat SRU (VD16) answers from the laptop, not from the cloud. Gallica's SRU
gives 403 to our client; we will not disguise it, so read BnF's API terms. The NDL Search API gave 429 on its first
request. EEBO-TCP is on GitHub when the Oxford Text Archive times out.
