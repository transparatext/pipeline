# K10plus (GBV/SWB union catalogue)

_Last verified: 2026-12-08 · code: `resolver/k10plus.py`, `k10plus_search.py`, `mk_k10_search.py`, `mk_copy_routes.py --route k10loose` · decisions: D10, D25, D42, D45 · reports: `mk_k10_pilot.md`, `mk_copy_routes.md`_

**What it holds:** the union catalogue of northern, central and south-western German libraries (GBV + SWB):
Göttingen, Halle, Berlin, Dresden, Jena, Wolfenbüttel … with links to their digitized copies. **Not** Bavaria (BSB
and the Bavarian libraries are in B3Kat), not Austria or Switzerland.

**Access:** SRU, MARCXML, no key: `https://sru.k10plus.de/opac-de-627`.

**Queries that work:** VD18 number in MARC 024 (`$a VD18 10571795 $2 vd18`, sometimes with a suffix `-003`).
Free copies: 856 `$u` (usually URN resolvers, `$z kostenfrei`) and 776 links to a separate online record.
Multi-part works: the parent (`951 MC`) carries no links; the volumes link back in `773 $w`. Title search: author
surname + title words + year window (−3/+1 for MK editions: books dated forward, announced late).
`k10plus.is_free` counts links to open libraries without a licence note as free.

**Limits and etiquette:** 1 request/s; no trouble seen at that pace (VD18 ≈ 11k records ≈ 4 h).

**Reachable from:** cloud and laptop.

**What we measured:** VD18 sample of 60: 54 digitized (90%). MK editions without a VD link: a free copy for
≈ 28.5% (with the IA fallback, 2026-12-07). Looser queries (`k10loose`: no year, fewer words) find copies the strict
matcher missed: 6.5% of the D51 sample; full run judged 2026-12-08 (580 `same_edition`, 515 `other_edition` of
2,203 candidates), +1.5 to +3 points on the MK copy rate.

**What failed, and why:** the strict matcher misses MK titles that paraphrase the title page, name forms
(pseudonyms, garbled names), records without a usable year, and year gaps ≥ 2.

**Exact links to VD (2026-12-09, #61):** of 3,466 K10plus records matched to MK editions, all of them editions with
no title link to VD, 475 carry the VD18 number of one of our VD translation records. These are links the title linker
missed. 2,991 carry a VD18 number outside our VD translation set: these books are in VD18 but missed by the D18
translation filter. The PPN, VD18 number and scan URLs give links without title matching (`pipeline/mk_vd_exact.py`).
**A trap:** URNs from Wolfenbüttel contain a slash (`urn:nbn:de:gbv:23-drucke/td-269s4`). Cut at the slash, 143 VD
records shared one "scan". Cap any scan key shared by more than 4 records.

**Open ideas:** none pending.

**MK copy search by period (2026-12-09, laptop, `mk_k10_search --from/--to`):** 1831–1860: 15,005 editions, 28,716
requests in 8.4 h; probable 55%, possible 6%, none 39%. 1700–1749: 2,765 editions, 2.1 h; probable 37%. **A
probable record has an online copy in K10plus for 58% of the editions before 1750, 48% in 1750–1799, 15% in
1800–1830 and 10% in 1831–1860.** K10plus finds the 19th-century books but rarely links a scan: Google's library
scans (MDZ, ÖNB, HathiTrust) are not in its records. For 1831–1860 the copy routes after K10plus matter most.

**Persons and translators in the records (2026-12-10, `pipeline/persons.py`):** all 3,914 VD18 sets have K10plus
records (one set often several: `k10plus_ppns`); VD17 numbers are not K10plus PPNs, query `pica.all="<VD17 nr>"` and
match MARC 024 `$2 vd17` (1,813 of 1,923 found). **Translators are rarely coded:** a 700 with `$4 trl` (or `$e
Übersetzer`) in only 334 of 3,914 VD18 sets and 7 of 1,923 VD17. Most translators sit as `$4 oth` (or no relator) and
must be read from the statement: 245 `$c`, but also 245 `$a $b` (old titles run on: "…aus dem Französischen übersetzt
von …"), 250 and 500 notes ("Übers. ermittelt …" = the cataloguer identified the translator). A 700 with `$t` is a
work, not a person. **Traps:** a person named in the title is often the subject or the author ("des Herrn von X");
editors and annotators sit beside translators ("übersetzt … mit Anmerkungen von Y"); "übersehen" matches "übers";
names are inflected (Langen, Grotii); 17th-century phrasing ("Teutsch gegeben Durch …", "Latinitate donatus a …").
A lone `oth` person in a translation record is the translator only ≈ 3 in 8 (sample), so it is kept as a candidate.
Result: a translator for 41% of VD18 sets, 21% of VD17. GND numbers on persons: 5,539 distinct (VD18), 2,967 (VD17).
