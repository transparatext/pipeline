# Internet Archive

_Last verified: 2026-12-07 · code: `resolver/fallback_ia.py`, `mk_ia_fallback.py`, `ia_text.py` · decisions: D25, D36 · reports: `ia_text_check_vd17.md`, `ia_text_check_vd18.md`_

**What it holds:** among much else, a **mirror of many BSB (MDZ) scans** as items `<8-digit BSB number>bsb`, with
whole-book OCR (Tesseract 5.3); also scans uploaded from Google Books (`bub_gb_…`) and others.

**Access:** no key. Search: `https://archive.org/advancedsearch.php` (title words, year, `mediatype:texts`,
`creator`). Item metadata: `archive.org/metadata/<id>`. Text: `<id>_hocr_searchtext.txt.gz` (one line per
paragraph) + `<id>_hocr_pageindex.json.gz` (offsets per leaf).

**Queries that work:** title words + year from three before to one after the catalogue year; a second query with
the author's surname as `creator`. `<n>bsb` → MDZ's `bsb<n>`: an IA hit for a BSB item means the book is at MDZ.

**Limits and etiquette:** no fixed allowance seen. Individual `ia8…` download hosts must each be allowlisted in the
cloud environment.

**Reachable from:** cloud (archive.org + listed download hosts) and laptop.

**What we measured:** found 34 of the 70 TPDP records without a reachable copy (all BSB mirrors). 20 of 40 random
VD18 MDZ books are on IA; text similarity to MDZ's OCR 0.91 (D36): saves about half the MDZ requests.

**What failed, and why:** IA leaves need not match MDZ pages one to one (often one leaf more): aligned by the survey's
hit words (offset −3…+3), else one MDZ page is fetched.

**MK at scale (2026-12-09, laptop, `ia_text --source mk`):** of 4,374 MDZ books with library OCR, 3,143 (72%) had
aligned IA text, 1,111 (25%) are not on IA, 43 leaf mismatches, 77 unaligned (none aligned on the second pass);
≈ 1,390 books/h, 3.2 h. `mdz_pages` then read 3,214 books from IA at ≈ 45,000 books/h (no MDZ request). VD18's 50%
was a 40-book sample; MK's 72% is the full set.

**2026-12-11 (overnight laptop run, `resolver.mk_ia_fallback`, $0):** the fallback had never run on the Messkatalog
periods added after it (before 1750, 1831–1860): 18,531 editions in 8 h (1 req/s, cached). Probable copies: 60
(1594–1699), 110 (1700–49), **2,173 (1831–60)**, where K10plus had copies for only 10% of matches. Of the 3,102 copies
(probable + possible), 1,456 are mirrors of MDZ scans (`<n>bsb`, read through MDZ as before) and 1,646 IA items, 725
of them Google scans uploaded as `bub_gb_…`. No survey route reads IA items yet: the IA's own OCR text
(`<id>_djvu.txt`) would be the cheap way in.

**IA items as a reading route (2026-12-11, `resolver.ia_items`):** a metadata sample of 80 of the 1,936 IA-only MK
copies: 41 have the page-indexed hOCR text (small), 38 only `_djvu.xml` (≈ 13 MB a book) and `_djvu.txt`, 1 none; none
dark. Languages: German 40, French 22, English 5, Latin and others the rest. The non-German ones are mostly the
originals that the fallback's title match took for the translation: the route sets them aside (`not_german`). Whether
`_djvu.txt` marks page breaks (form feeds) is not known from the cloud (download hosts blocked): the route tries it
first and falls back to the XML. Files may carry another stem than the item id (`PhadrusDesFreigelassenen…` →
`Phadrus_des_…_djvu.txt`).

**Line positions (2026-12-14, D71, `pipeline.line_positions`):** an item with hOCR has `<id>_hocr.html` (uncompressed,
e.g. 8.1 MB for `10292792bsb`, metadata API) and `<id>_hocr_pageindex.json.gz` (2.7 KB), whose entries are [search-text
start, end, hOCR start, end] per leaf: one ranged GET of `_hocr.html` gives a leaf's hOCR with line and word boxes
(page bbox = the IA image's pixels). Items without hOCR: `_djvu.xml` WORD `coords="left,bottom,right,top"` (OBJECT
width/height = page size). Unverified from the cloud (download hosts blocked): whether every download host honours
`Range` (the code cuts the whole file if one does not) and whether the hOCR byte offsets are exact; the backfill's
pilot checks both (the line texts must match the cached search text).
