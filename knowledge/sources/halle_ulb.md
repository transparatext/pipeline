# ULB Halle (Share_it / opendata)

_Last verified: 2026-12-18 · code: `resolver/halle_harvest.py` (and the older xoai inventory `resolver/halle_oai.py`)
· decisions: D25, D40, D83_

**What it holds:** VD18 copies on `opendata.uni-halle.de` (handle 1981185920/…; OAI set `digi_vd18`: **48,163
records** on 2026-12-18, `digi_vd` the same; `digi_vd18_ulb` 44,813 = Halle's own originals), VD17 and VD16 on
`opendata2.uni-halle.de` (handle 1516514412012/…; sets `digi_vd17`, `digi_vd16`). Halle's old VD18 portal
(`digitale.bibliothek.uni-halle.de`) is shut down: **TPDP's Halle links are dead.**

**Access (Halle's own answer to the project lead, email of 2026-12-18; checked the same day):**
- Walled (Anubis bot check, never solved, D40): item pages (`/handle/…`), page images in the METS `MAX` group
  (`/retrieve/<uuid>/<n>.jpg`), PDFs. One such answer closes the host for the run in `resolver.net`, so code never asks
  for them.
- **Open:** OAI-PMH at `https://<host>/oai/dd` (metadataPrefix `mets`; `GetRecord`, `ListRecords` 25 records an
  answer, ≈ 1.5 s, ≈ 4.4 MB; the resumption token looks stateless: `mets///digi_vd18/25`), the IIIF manifest named in
  the METS (`dv:iiif`, Presentation 2, ALTO linked per canvas in `seeAlso`), the ALTO files (`/retrieve/<uuid>/<n>.xml`,
  OCR-D), and the IIIF Image API (`/iiif-imgsrv/…`: `full/1200,` and `full/full` both answer).
- Halle's IIIF side "still needs tuning" (its words): we ask its hosts 1.5 s apart (`net.HOST_PACE`).
- **opendata2 is not reachable from the cloud** (our proxy refuses the host): VD17 only from the laptop.
- Halle would like to hear how it went ("positive, wie auch negative Meldung"): tell the library after the harvest.

**What the METS holds:** MODS with VD numbers (own and, for a volume, the host work's in `relatedItem type="host"`),
GVK/K10plus PPN, URN, DOI, names with GND URI and MARC role (`trl` = translator), place, publisher, year, language,
volume number (`mods:part`); `dv:license` (mostly the Public Domain Mark); the logical structure with Halle's own types
(`title_page`, `dedication`, `preface`, `contents`, `chapter` …) linked to pages; ALTO for most pages (75-record test:
72 of 73 books with pages had ALTO; of 4 older DOI-linked books, 2 had none: own OCR).

**Quirks:**
- Manifest URLs carry a doubled slash (`https://opendata.uni-halle.de//json/iiif/…`). The single-slash address
  answers the same; keep it single, since our page-text folders are named from the URL after `//` (D83 bug).
- A multi-volume parent record has no pages; its volumes are `mptr` children in its logical structure. A volume's
  own record names the parent through an `mptr` on the outer division.
- Some volume records have no title of their own: the host work's title stands in.

**What we measured:** ≈ 1,280 VD18 and ≈ 460 VD17 of our records had a Halle copy and no other copy read
(2026-12-10). First survey test (2026-12-18): 4 of 4 books opened; detection found a translator's preface in both books
with ALTO ($0.001).
