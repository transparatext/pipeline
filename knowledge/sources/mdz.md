# MDZ / BSB München (digitale-sammlungen.de)

_Last verified: 2026-12-07 · code: `resolver/survey_all.py`, `mdz_pages.py`, `ia_text.py`, `mk_copy_routes.py --route mdz` · decisions: D25, D29, D33, D36 · reports: `mk_copy_routes.md`, `ia_text_check_vd18.md`_

**What it holds:** the Bayerische Staatsbibliothek's digitized books (much of it Google-scanned), plus other Bavarian
libraries; **OCR on every page** (hOCR). The largest single source for VD17/VD18 (VD18 survey: 3,689 books).
BSB holdings are catalogued in **B3Kat, not K10plus**.

**Access:** no key.
- IIIF manifests; IIIF Content Search per book: `https://api.digitale-sammlungen.de/iiif/services/search/v1/…`
  (space-separated words are OR'd, 50 hits a page, hit position on the page).
- Page OCR: `https://api.digitale-sammlungen.de/ocr/<bsb id>/<canvas number>` (canvas = page index + 1).
- Catalogue search: the JSON search behind the website, `https://www.digitale-sammlungen.de/api/search`
  (robots.txt allows all).
- Viewer links: `https://www.digitale-sammlungen.de/view/bsb<8 digits>`.

**Queries that work:** two whole-volume searches per book (preface headings; translator words) replace reading 50
pages (~3 s a book). For finding a book: title words + year window, judged like K10plus hits.

**Limits and etiquette:** an allowance of **≈ 5,000 requests a day**, announced in `X-RateLimit-Remaining` /
`-Reset` headers; 429s for half an hour after ~10,000 page requests (2026-11-30). `resolver.net` waits for the
reset instead of knocking. Save requests via the Internet Archive mirror (see `internet_archive.md`).

**Reachable from:** cloud and laptop.

**What we measured:** VD18 MDZ books with a preface heading near the top of a front page: 62% (VD17: 44%). MK copy
route: 13.5% of the D51 sample usable (the best of four routes); the model judge's `same_edition` right 40 of 41.

**What failed, and why:** OCR misreads of headings (ſ as f, "Vorred ." variants) hide prefaces from keyword search;
`HIT_KW` in `mdz_pages` covers the common ones.

**Open ideas:** B3Kat SRU (port 5661) did not answer from the cloud (2026-12-07): untested from the laptop.

**MK survey (2026-12-08, laptop):** ≈ 600 books/h with two searches each, ≈ 3,000 books in 5 hours without the
allowance stopping it (feared: 2–3 days). The allowance binds on page fetches (`mdz_pages`), not on searches at this rate.

**MK page fetch (2026-12-09, laptop, `mdz_pages --source mk` after IA):** the ≈ 1,160 books not on IA cost ≈ 15 MDZ
requests each. The allowance stopped the run after ≈ 5,800 requests (02:06–05:17 local, ≈ 3 h), then ≈ 220 books/h.
The ETA line averaged the fast IA books in and said "1 h" where ≈ 2 h were left; it now also shows the last 30
minutes' rate and takes its ETA from that.

**Rights (2026-12-10):** MDZ manifests state rightsstatements.org NoC-NC 1.0 (no copyright, non-commercial use only).
**Rights, more (2026-12-21, legal audit 1):** NoC-NC marks MDZ's Google-partnership scans; MDZ's FAQ asks for the credit
"digitalisiert von Google" on them (via search; the FAQ is behind Anubis from the cloud). Of 60 set copies sampled
without a recorded statement, 58 said NoC-NC and 2 the Public Domain Mark: MDZ's own digitizations are PDM. The
Internet Archive's `<n>bsb` items are the same Google scans. `legal/sources.csv`.
The MDZ survey (`survey_all.survey_mdz`) never cached its manifests, so their rights come from `scripts/copy_rights.py
--fetch` (≈ 1 s per manifest) or from new surveys (`<prefix>_survey_rights.csv`). MDZ page hOCR fetched before
2026-12-10 kept text only; its line positions would need the pages fetched again (MDZ allowance).

**hOCR gaps (2026-12-14):** a few MDZ books have no hOCR for single pages (`/ocr/<bsb>/<n>` answers 404 inside the
scan; e.g. bsb10959756 pages 1, 2, 4; bsb10293534 pages 3, 5). `tp_texts` now reads such a page by Tesseract on the
IIIF image. A 404 at canvas n+1 (past the scan) is not a gap: it was the bounds model's look-ahead, and was wrongly
counted as a failed page in ≈ 36 of 48 sets (fixed the same day; `Copy` knows the page count).

**MK page fetch, 2026-12-14:** `mdz_pages --source mk` ran ≈ 75 books/h overall (290–310/h in good spells, ≈ 130/h for
hours after a ConnectionError burst at 12:45 ET); the allowance warning came at 13:10 ET after ≈ 37,000 requests in
the run (spread over days), with the server's reset ≈ 24 h away. Plan other MDZ-heavy runs (`tp_texts` redos) after it.

**Title pages (2026-12-14, D76):** MDZ IIIF manifests (v2 and v3) carry no structure ranges for these books (no
"Titelblatt" label to read), so the title page must be found in the text. The D33 page fetch never read the front pages,
which left 85% of the sets without a title page. In a cloud sample of 60 sets, the title page sat 2–6 pages before the
first block (usually page 2, 4 or 6: rectos after the cover and endpapers). Reading every page before the first block
cost ≈ 9 hOCR requests a set. MDZ's hOCR drops large display type (the main title words) often enough that the score
leans on the imprint, the year and the names, not only on the title words.
