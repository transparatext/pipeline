# Sources: index

_Started 2026-12-08. One row per repository or catalogue we have worked with; the page has the details._
Reach: ☁ = from the cloud session, 💻 = from David's laptop, ✗ = from neither (by script).

| Source | Holds | Access | Reach | Best use | Status / watch out | Page |
|---|---|---|---|---|---|---|
| K10plus | union catalogue N/C/SW Germany, links to copies | SRU, no key | ☁ 💻 | VD18 number → copies; title search | no Bavaria | `k10plus.md` |
| GND (lobid.org) | authority file for persons: dates, gender, places, occupations | JSON by GND number, no key | 💻 | person facts for translators and authors | gender recorded for 66%; some dates wrong | `gnd_lobid.md` |
| MDZ (BSB) | Bavarian scans, OCR on every page | IIIF, Content Search, hOCR, JSON search | ☁ 💻 | biggest VD17/18 source; MK copy route | ≈ 5,000 requests/day | `mdz.md` |
| Internet Archive | mirror of BSB scans with OCR, more | advancedsearch, metadata, text files | ☁ 💻 | MDZ text without MDZ requests | leaf offsets | `internet_archive.md` |
| DDB | aggregator of German libraries | public Solr API, no key | ☁ 💻 | third MK copy route | website Anubis; `objecttype` | `ddb.md` |
| Google Books | many partners' scans | API, key, ≈ 1,000/day | ☁ 💻 | **finding aid** + owning library | no downloads; poor API ranking | `google_books.md` |
| ÖNB / ABO | Austrian holdings, Google scans | Alma SRU, no key | ☁ 💻 | MK copies we miss | `imgk` = card scans | `onb.md` |
| swisscovery | Swiss academic libraries, Google scans, e-rara links | Alma SRU, no key | ☁ 💻 | MK copies we miss; OCLC numbers | — | `swisscovery.md` |
| HathiTrust | US libraries' (Google) scans | HathiFiles (bulk), Bib API by id | file: browser; API ☁ | offline match of MK titles (29 unique finds in 443) | search and viewer = Cloudflare: pages by hand | `hathitrust.md` |
| e-rara | Swiss early prints | OAI-PMH; search | ☁ 💻 | via swisscovery links | proof-of-work page at times | `e_rara.md` |
| Czech NKP / Kramerius | Czech holdings | Solr API | ☁ | — | little 1750–1830 | `czech_nkp.md` |
| SBB Berlin | scans with ALTO OCR, TOC | IIIF, METS | ☁ 💻 | VD survey | no search service | `german_iiif_libraries.md` |
| Göttingen, SLUB, Heidelberg, Freiburg, Greifswald, HAB, Weimar | scans, no OCR | IIIF / METS / TEI | 💻 (images) | own OCR → detection | per-library quirks | `german_iiif_libraries.md` |
| ThULB Jena | ≈ 557 sole copies | METS via URN | 💻 on Yale VPN | under agreed rules | guarded host | `jena_thulb.md` |
| ULB Halle | VD17/18 copies | OAI-PMH (METS) → IIIF + ALTO (D83) | ☁ (VD18) 💻 | metadata, IIIF images, ALTO | Anubis on pages, images, PDFs; opendata2 not from the cloud | `halle_ulb.md` |
| UB Rostock | 447 VD18 records | — | ✗ | — | Anubis | `german_iiif_libraries.md` |
| WorldCat (OCLC) | union catalogue: holdings, open-access links (HathiTrust, archive.org) | Discovery / Access Options / Search API v2, OAuth key | docs ☁; API none | — | key only through a subscribing library | `worldcat_oclc.md` |
| Europeana | European aggregator (BSB, ÖNB, DDB, Polish libraries …) | API, key (demo key for probes) | ☁ (allowed 2026-12-09) | — | adds ≈ nothing to our MK gap (probe 2026-12-09) | `ROUTES.md` |
| B3Kat, DNB, BL, Ghent | — | — | not tested | — | — | `not_reached.md` |

**By route** (what each finding or reading route yields, what is blocked, what remains untried, asks to people): `ROUTES.md`.
