# German libraries reached through K10plus / IIIF (no OCR of their own)

_Last verified: 2026-12-07 · code: `resolver/survey.py`, `survey_all.py`, `pipeline/ocr_pages.py` · decisions: D24, D29, D43 · reports: `ocr_calibration.md`_

Copies found through K10plus links (and URN resolvers). **None of these gives OCR** for our books, so the pipeline
OCRs their front and back pages itself (Tesseract, D43). VD18 survey 2026-12-06/07: Göttingen 1,861, SLUB 1,196,
HAB 143, Freiburg 132, Heidelberg 105, Greifswald 56. Image hosts of Göttingen and SLUB are **not reachable from the
cloud** (laptop only). Detection on the own OCR: proper TP share by library from HAB 34% to SLUB 55% (2026-12-08).

| Library | Access, rules, quirks |
|---|---|
| **SUB Göttingen** (GDZ) | IIIF manifest from the PPN; a multi-volume parent → its first volume. Manifests give every page a placeholder 300 × 400 size: ask images at 1,200 px. 3 books answer 500 on every try (multi-volume parents, probably). |
| **SLUB Dresden** | IIIF (`iiif.slub-dresden.de`); PPN check digit `X`; nested IIIF ranges: the smallest range names the page (TOC labels such as "Vorbericht des Uebersetzers" come through). Occasional 500s on manifests. |
| **UB Heidelberg** | `…ga` parent → `…bd1`; METS logical types. **Answers resizing with 403**: ask pages `full/full`. Its web pages sit behind Anubis (the IIIF works). |
| **UB Freiburg** | METS (read like Jena's), logical types. |
| **UB Greifswald** | IIIF; URNs resolved through the library's own viewer resolver (nbn-resolving.org answers with an info page). Image ids end in `.tif`; **`full/full` gives an Anubis bot page**: ask 1,200 px. |
| **HAB Wolfenbüttel** | No IIIF, no METS, no OCR: the TEI `facsimile.xml` page list. No TOC, so ≈ 33 pages a book are OCR'd. |
| **SBB Berlin** | IIIF + METS, **ALTO OCR** for most copies (5/6 in the TPDP test bed), TOC; no search service: page survey (front 40 + last 10), 40–100 books/h. |
| **HAAB Weimar** | allowlisted (`haab-digital.klassik-stiftung.de`); no notes yet. |
| **UB Rostock** (RosDok) | **Anubis** on the item pages: 447 VD18 records wait (D40). |

General IIIF lesson: an IIIF image is always addressed through its **service id** (Heidelberg's ids end in `.jpg`,
Greifswald's in `.tif`; fetching them as files fails).

**From the cloud (2026-12-08):** a probe of `survey_all --source mk` got Heidelberg's bot-protection page (Anubis) for
both books, also through nbn-resolving; the other libraries answered. Survey Heidelberg from the laptop.
**Fix (2026-12-08):** Heidelberg's viewer pages *and* its METS files serve Anubis (laptop too, the same morning);
its IIIF manifests and images do not. `survey.heidelberg_name` takes the diglit name from the link, or from the
Location of the URN (`nbn-resolving.org`) or DOI (`doi.org/10.11588/diglit.<n>`) redirect, never opening a
Heidelberg page; the survey uses the manifest's table of contents only. 8 of 8 test books ok from the cloud.

**Image hosts differ from manifest hosts (2026-12-09, cloud):** Göttingen serves manifests from
`manifests.sub.uni-goettingen.de` but images from `gdz.p.sub.uni-goettingen.de`. Dresden serves manifests from
`iiif.slub-dresden.de` but images from `images.iiif.slub-dresden.de`. A cloud environment needs both hosts. With
only the first, the proxy refuses the images (ProxyError) and `resolver.net` retries for many minutes. Both are now on the
transparatext environment's allowlist. Göttingen images also drop connections at times (ChunkedEncodingError);
one retry got through.

**SLUB's whole-work range (2026-12-09):** many SLUB manifests (and a few Heidelberg, Greifswald, Freiburg ones) carry
the work's title as one range over every page without a deeper section ("Arma Suecica" on pages 0–260). Stage 3b
(`ocr_pages.plan`) took it for a named main-text section and read one or two pages. In VD17 this hit 333 books (306
read on ≤ 3 pages, keyword hits 2% against 32%). VD17's own-OCR detection flagged 23% of the books read, other
corpora 40–47%. `ocr_pages.whole_work` now treats such a label as no section (a label on ≥ 50% of the pages,
present among the first four content pages, not a paratext label). `--replan` re-reads the books concerned.

**The re-read, measured (2026-12-10):** after `--replan`, the 321 VD17 books concerned (316 of them SLUB) have
5,137 pages with text instead of 414. Flagged (broad) went from 417 to 424 only. That is no second bug. These books
are pamphlets: median 16 pages, 89% of them ≤ 40 pages, against a median of 216 pages for the other VD17 library
books. Short books are flagged at 3% in both groups. The low rate seen on 2026-12-09 was mostly the size of the books,
not the page choice. In VD18 the same fix moved library-OCR flags from 1,275 to 1,635 books. Lesson: before
reading a low flag rate as a reading failure, compare it within the same page-count band.

**Rights statements, as the files state them (2026-12-10, one real manifest per library, `resolver/rights.py`, D60):**
- MDZ (BSB): `license` = rightsstatements.org **NoC-NC** 1.0 (no copyright, *non-commercial use only*), attribution
  "München, Bayerische Staatsbibliothek". Matters for any commercial reuse of MDZ images (S4).
- SLUB, SUB Göttingen, UB Heidelberg: Public Domain Mark 1.0 in `license` (SLUB's URI ends in a stray `\`).
- UB Greifswald (Goobi viewer): no `license`; the PDM sits in a `metadata` row labelled `MD_USEANDREPRODUCTIONLICENSE`.
- UB Freiburg (METS): `mods:accessCondition` with the PDM URI; owner in `dv:owner`.
- SBB Berlin: `Lizenz: UNKNOWN` in the manifest and `accessCondition` UNKNOWN in the METS; only the owner is stated.
- HAB (TEI facsimile list) and e-rara (manifest): nothing per item; their terms are on their web sites (to record in
  the rights register, S4).
- ThULB Jena (METS): nothing found in the one METS read (not looked at further: guarded host).

**Libraries without a rule, probed from the laptop (2026-12-14, `reports/probe_generic_libraries.md`, D74):**
Visual Library sites behind bot walls (Düsseldorf, Oldenburg, Paderborn, dilibri, Karlsruhe BLB, Köln Dombibliothek,
Münster ULB, Franckesche Stiftungen) and Hamburg's viewer (a `/challenge` page): their web pages are walled, but the
page images their METS names (`download/webcache/1000/…`, Hamburg's `pic.sub.uni-hamburg.de`) answer; the METS comes
from the DDB API (`sources/ddb.md`). **WLB Stuttgart** (Kitodo.Presentation): the purl lands on a viewer page that
links `/mets/<URN>.xml` (the URN ends in a check digit, so read it off the page). **Bavarian digipool** (Erlangen,
Augsburg, Eichstätt, via `digital.bib-bvb.de`): the viewer address carries `pid=<n>`; METS at
`digipool.bib-bvb.de/bvb/delivery/metadata/dtlmets?pid=<n>`. Unreachable from the laptop too: digital.deutsches-
museum.de, tudigit.ulb.tu-darmstadt.de, iiif.ub.uni-leipzig.de (ConnectTimeout). Frankfurt (`sammlungen.ub.uni-
frankfurt.de`) answers 403 to our client. HAAB Weimar links catalogued as `epnresolver?id<n>=` answer 400 (mended).
The Stuttgart and Bavarian METS parse is untested (the cloud cannot reach them): the survey's pilot checks `no_pages`.
2026-12-14 late, first survey rows: the Bavarian dtlmets fails strict XML parsing ("junk after document element", line
3), so the survey reads the first complete element only; TU Darmstadt answered once and its METS link gave an HTML
page ("mismatched tag", now `not_mets`). VD17 `digitized_urls` may be "a | b": split on the bar too. To see what a
failed book's library sent: `scripts/show_survey_errors.py` (laptop, from cache).
Same evening, from `reports/survey_errors_vd17.md`: digipool `dtlmets?pid=<n>` (without `mid=`) returns an HTML snippet
(`<div class="bibLabel">Titel … Link zu diesem Werk`), not METS: the METS rule for Bavaria is still open (158 VD17
books). TU Darmstadt (`tudigit`, Kitodo/TYPO3) links `dfg-viewer.de/show/?tx_dlf[id]=https://tudigit…/mets/<id>.xml`:
the METS is the `tx_dlf[id]` value. DDB search for VD17 824:724065Y finds only a Bamberg copy at MDZ (MARC record).
Bavarian probe (reports/probe_bvb/, 2026-12-14): the viewer `digital.bib-bvb.de/view/bvb_mets/viewer.0.6.5.jsp` sets
`metspid`, `partitiona` (ISIL: DE-824 Eichstätt, DE-29 Erlangen) and URL patterns in `getURL()`: `DFG` ->
`digipool.bib-bvb.de/bvb/DFGViewer/service.pl?svc=dfgviewer&partitiona=<ISIL>&pid=<pid>`; `structMap` ->
`getStructMap.jsp?pid=..&parta=..&au=BAY01`; `metadata` -> dtlmets with `mid=<desc_mid>` (MARC display, not METS).
`webclient/MetadataManager?pid=<pid>` (600 KB HTML) shows the entity: type METS, stream `mets.xml`, page child pids.
Guessed addresses answer 500 (each retried ~1 min; a host rests 10 min after three).
The service answers the DFG-Viewer page `dfg-viewer.de/show?set[mets]=http://digipool.bib-bvb.de/bvb/DFGViewer/dfgmets.pl?partitiona=<ISIL>&pid=<pid>`: that dfgmets.pl is the METS. The DFG-Viewer link may use `set[mets]=` or `tx_dlf[id]=`.

**Four libraries with rules of their own (2026-12-21, D85; cloud probes after the hosts were allowed):**
- **WLB Stuttgart** (`digital.wlb-stuttgart.de`, Kitodo.Presentation): `/purl/<id>` → 303 to *http*`://…/resolve?docid=<id>`
  → 301 to the viewer page; ask `https://…/resolve?docid=<id>` directly (the cloud proxy refuses http). The page links
  `/mets/<URN>` with **or without** `.xml` (both answer; the D74 rule wanted `.xml`: 39 VD18 + 45 MK books failed).
  A multi-volume work's METS has no pages, only `mets:mptr` to its volumes (Kitodo writes the volume METS address
  without `.xml`). Images: `/content/<URN>/jpg/default/<n>.jpg` (≈ 800 KB), no OCR, logical types (preface, dedication,
  title_page). Its URNs (`bsz:24-digibib`) get nbn-resolving's details page, which names the http purl.
- **LB Oldenburg** (`digital.lb-oldenburg.de`, Visual Library): **every web page is a bot check** ("Verifying your
  browser"), the `/urn/…` landing page included; the OAI is open: `/vd18/oai/` (set `lbolvd18`, 973), `/ihd/oai/` and
  `/oai/` (set `lbolihd`, 4,583; `lbolsb` Brandes, 331; newspapers `lbolrz`, not harvested). `oai_dc` carries the URN,
  the PPN (`gbv:`), the VD18 number (`vd18:`) and, for a volume (`fulltome`), the work's VD18 number in `dc:relation`.
  `GetRecord&metadataPrefix=mets&identifier=<n>` at `/oai/` answers for any instance by bare number; a work's METS
  (`multivolume_work`) points to its volumes' METS with `mets:mptr` in volume order. File groups DEFAULT/MAX/MIN/…, no
  FULLTEXT; images `/download/webcache/1000/<n>` answer (200, ≈ 300 KB). Harvest: 589 answers, ≈ 1.5 s each, 15 min.
- **Deutsches Museum** (`digital.deutsches-museum.de`): `/item/<BV>` → 301 to *http*`://…/de/digital-catalogue/
  library-object/<BV>/`; the https object page links `/xml/metsmods/DMM_<barcode>.xml` (Google's **GBS profile**: MAX
  images, `OCR` .txt and `coordOCR` hOCR named relative to nothing we can fetch; page tags such as `TITLE`,
  `CHAPTER_START` in ADMID) or `<n>_dfg.xml` (DFG profile, logical types). Images: `https://media.deutsches-museum.de/
  id/<n>` → 303 to `/iiif/3/<n>/info.json` (Cantaloupe 5, IIIF Image 3); `…/id/<n>/full/1200,/0/default.jpg` answers.
  Rights: rightsstatements NoC-NC. Unreachable from the laptop on 2026-12-14 (ConnectTimeout); from the cloud fine.
- **UB Tübingen** (`opendigi.ub.uni-tuebingen.de`, `idb.ub.uni-tuebingen.de`): the cloud's tunnel closes after ≈ 12 s
  (2026-12-21); the laptop saw ConnectTimeouts on 2026-12-14 and "unreachable" during OCR on 2026-12-17. Manifest pattern
  `/opendigi/<id>/manifest` (IIIF 2; one example by web search), METS `/opendigi/<id>/mets`, OAI
  `/opendigi/api/oai?verb=GetRecord&metadataPrefix=mets&identifier=opendigi:project/<id>` (named in the DDB's METS).
  The DDB holds Tübingen's METS for VD books (VD number search; images point to OpenDigi `…/full/full/0/default.jpg`).
  Its URNs (`bsz:21-dt`) get nbn-resolving's details page, which names the OpenDigi address.
