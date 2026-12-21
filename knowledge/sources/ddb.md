# Deutsche Digitale Bibliothek (DDB)

_Last verified: 2026-12-07 · code: `resolver/mk_copy_routes.py --route ddb` · decisions: D52 · reports: `mk_copy_routes.md`_

**What it holds:** an aggregator of German libraries' digitizations (BSB, SLUB, ULB Halle, SUB Göttingen, SBB …) and
some that K10plus does not link (UB Tübingen, SUB Hamburg).

**Access:** **no key exists** for public use (David, 2026-12-07: only a public interface). The public Solr index
answers: `https://api.deutsche-digitale-bibliothek.de/2/search/index/search/select` (`q`, `fq`, `fl`, `rows`,
facets). `items/{id}/iiif` gives a manifest. `/search` and `/items/search` gave 403 from the cloud.

**Queries that work:** fields `label`, `view` (imprint, roles, URN, links), `type` (`mediatype_003` = text),
`digitalisat`, `begin_time` (days; year Y starts near (Y − 1) × 365.2425), `provider_item_id`. Exclude articles
("Aufsatz": the Allgemeine Literatur-Zeitung's reviews are catalogued like books), newspapers, archival records,
maps, music, playbills. **Never use `objecttype` as an allow-list**: the BSB fills it with genres.

**Limits and etiquette:** the **website** is behind Anubis (bot check, D40): never used.

**Reachable from:** cloud and laptop (the API).

**What we measured:** 10.5% of the D51 sample usable on its own, +1.8 points beyond MDZ + k10loose. The judge's
`same_edition` right 23 of 27 (it accepted another volume or a namesake work).

**The libraries' own METS, through the API (2026-12-14, D74):** `GET /2/items/{id}/source/record` (no key; `/items/…`
without `/2/` answers 403) returns the METS the library delivered: page images on the library's host (Visual
Library: `download/webcache/1000/<id>` as DEFAULT, `/0/` full size as MAX), its ALTO where it has one, logical types
(preface, dedication, title_page) and `mods:identifier` with the URN and `type="vd18"`/`"vd17"`. The index does not
search URNs (0 hits) but does find the bare VD number in quotes (`q="12070467"`): 38 of 40 failed VD18 books from the
walled libraries were there (Düsseldorf ULB 78k texts, Oldenburg, Paderborn, Hamburg SUB …). The URN in the METS ties
an item to the exact copy (Hamburg's URN appends a check digit to the link's PPN). Some items are multi-volume parents
with no pages. Düsseldorf's images and ALTO answered from the cloud although its web pages are walled.
