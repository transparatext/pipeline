# HathiTrust

_Last verified: 2026-12-08 · code: `resolver/hathifiles.py`, `mk_find.py --hathi` · decisions: D20, D25, D54 · reports: `tpdp_copies_report.md`_

**What it holds:** the scans of US research libraries (Google-digitized Harvard, Columbia, Chicago, California …,
and others). Google Books names these as the owners of several MK translations we miss.

**Access:**
- **Search pages, catalogue and babel viewer: Cloudflare challenge** (`cf-mitigated: challenge`) to scripts, from the
  cloud (2026-12-08). Never solved (D40).
- **Bib API** `https://catalog.hathitrust.org/api/volumes/brief/oclc/<n>.json` answers JSON (by OCLC, LCCN, ISBN or
  HathiTrust id only, no title search). OCLC numbers come from K10plus or swisscovery records (MARC 035 `(OCoLC)`).
- **HathiFiles**: the whole catalogue as one tab-separated file a month, `hathi_full_YYYYMMDD.txt.gz` (≈ 1 GB; the
  small `hathi_upd_…` files are daily changes), plus a header file. From
  https://www.hathitrust.org/member-libraries/resources-for-librarians/data-resources/hathifiles/ (behind the
  challenge for scripts: download it in the browser). **`/files/hathifiles/…` itself answered a script from the cloud**
  (2026-12-08: `hathi_field_list.txt`, 200): only the listing page is challenged. Columns (26, tab-separated, no
  header row) checked against `hathi_field_list.txt` on 2026-12-08.

**Queries that work:** offline: `resolver.hathifiles` keeps German books dated 1740–1840 (`lang = ger`,
`bib_fmt = BK`) with a full-view flag (`rights` pd / pdus …); `mk_find --hathi` matches MK editions by title stems
and year.

**Reachable from:** Bib API: cloud. Everything else: the browser.

**What we measured:** via OCLC numbers from K10plus: 1 of the 36 TPDP records without another copy (2026-11-29).
HathiFiles of 2026-12-01: **57,854 German volumes dated 1740–1840** (31,744 titles; almost all full view; Harvard
12,989, Chicago 8,656, NYPL 6,794, California 5,970, Michigan 5,920 …). Offline match on the copy-finding test set
(2026-12-08, judged by Luna, $0.13): 9 of the 75 books David found by hand, 37 of 443 nine-catalogue editions (**29 found
by no other route**), 7 `Not found` entries. The stem match is loose: 789 candidates for 594 editions, so the judge
does the work.

**What failed, and why:** pages cannot be fetched by script (the `babel` viewer is behind the challenge): a HathiTrust
find is a copy found, with the pages question open (D54 (2)); read in the browser.

**Open ideas:** the same match on all 9,143 MK translations without a copy; OCLC numbers from swisscovery records →
Bib API; HathiTrust's research datasets for full text (not explored).

**Full run (2026-12-08, morning):** on all 9,143 MK translations 1750–1830 without a usable copy, the offline match
gave candidates for 5,770 (12,029 candidates, judge $2.11) and a `same_edition` copy for **558 translations no
other route had**, mostly 1800–1830 (+5.2 points there, +1.3 for 1750–1799). They are the largest group of copies
without a script route to the pages. Idea, not tried: HTRC Extracted Features (per-page token counts) could tell
whether a volume has a "Vorrede" page without the viewer; it would not give the text.
