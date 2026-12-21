# OCR and texts

_Last verified: 2026-12-08 · code: `pipeline/ocr_pages.py`, `ocr_clean.py`, `ocr_gate.py`, `m1_texts.py` · decisions: D15, D24, D32, D43, D53 · reports: `ocr_calibration.md`, `ocr_pilot_tesseract_2026-11-29.csv`, `m1_text_test_haiku.md`_

- **Library OCR is good where it exists:** MDZ hOCR 97–99% letter match with David's transcriptions (pilot,
  4 pages); SBB gives ALTO for most copies; Göttingen, SLUB, Heidelberg, Freiburg, Greifswald, HAB give none.
- **Own OCR: Tesseract 5 `frk+deu` at 1,200 px wide** (mean letter accuracy 0.916, median 0.957 against MDZ's OCR on
  12 preface pages; 1,200 px beat 2,000 px with every model and is twice as fast; ≈ 2.8 s a page). Weak pages:
  ornaments, decorated initials, bleed-through. Good enough for detection (headings and gist), not for transcription.
- **The Internet Archive's OCR of BSB scans** (Tesseract 5.3) matches MDZ's at 0.91 similarity; same kinds of errors
  (ſ read as f).
- **ſ / f confusion** is the commonest error: merge f and s when comparing; keyword lists carry both spellings
  ("Leſer", "Vorred .").
- **The dissertation texts are OCR** (D32): `v1` raw, `v3` David's 2024 GPT-4 cleanup (not the text David coded);
  ground truth comes from page images.
- **Cleanup before coding does not pay** (2026-12-08, Haiku, 99 prefaces): raw 76%, normalized 76%, Haiku-cleaned
  76%, GPT-4-cleaned 74%. Coding from raw OCR is also the philologically conservative choice (David). Cleanup does
  make quotes match exactly more often (60% → 75%; GPT-4's text 93%): relevant for display, not for coding.
- **Gate every model rewrite** ("rewrite, then veto"): models modernize spelling (bey → bei, daß → dass), drop long
  passages and add framing; `ocr_gate` reverts and restores. Rule 7 (no long rewrites) stays in the prompt too.

**Other languages and roman type (2026-12-08, `reports/ocr_calibration.md` addendum):** `frk+deu` reads roman-type
German, Latin and English at ≈ 99% on synthetic pages (Tesseract retries unsure words with the second model); French
loses its accents (≈ 96%; 99% with `fra`). Extra models (`+fra+lat`, `+Latin`) add 40–45% time and no gain on
Fraktur. Real 18th-c. Antiqua untested. Language models for the cloud: `apt-get install tesseract-ocr-fra
tesseract-ocr-lat tesseract-ocr-script-latn`.

**Where a preface ends (2026-12-09, `pipeline/tp_texts.py`, D57; 26 tuning items against David's v1):** detection's
blocks more often run *on* than stop short. Same-keyword running heads ("Vorrede") merge the translator's preface
with the author's, and pages without a heading (letters, a "Litterarische Notiz", the main text) join it. The most
reliable end mark is the **signature**: a short line with a date ("Den 28sten October / 1783 / Ostertag", "Stuttgart,
im Oktober 1833", "London den 23 Sept. 1769") or "Der Uebersetzer.", often 5–7 lines above the page foot (catchword,
signature mark and the signer's titles come after it). A heading at the top can hide behind one stray OCR character
("Sh | Erster Brief ."): match line by line. Two OCR engines (Cloud Vision vs MDZ) share ≈ 80–87% of word pairs on
the same, complete text: that is the ceiling for a text-overlap check. Multi-volume works: our copy can be another
volume than the one David read (2 of 26), which no assembly rule fixes.

**End pages by a model, volumes, title pages (2026-12-09, D58; the same 26 tuning sets):** a cheap model
(deepseek-v4-flash, `prompts/tp_bounds_v1.md`) finds the end of the translator's text well when it sees only each
page's first 80 and last 50 words with `[page N]` markers. Headings and signatures sit there, and the call costs
≈ $0.0002 a block. 27 of 40 answers were applied; 1793_002's excess fell from 95% to 31%. Its answer is used only if
its end quote is in the text. Where it says "no translator's text here", keep the block anyway: those blocks held
text David transcribed (1782_002: −8 coverage points if dropped). **Volumes:** MDZ manifests name the volume at the
end of the label ("… Zeit. 10,1, …", "… zu bauen. 3") and give its year under "Date"/"Zeit". K10plus volume labels
come as "7,1", "3.1781" (number.year), "Fünfter Theil", "Tome sixième", "VII. Band" (`resolver/volumes.py`).
A Google Books volume's subtitle names the volume too, but the API needs `country=DE` from the cloud (else 403
"unknownLocation"). **Title pages:** found in only 6 of 26 sets from the page text. The catalogue's title statement
(K10plus 245 $a $b / $c) fills the rest and adds ≈ 3 coverage points.

**Line positions (2026-12-10, D60):** Tesseract writes `txt` and `hocr` from one recognition (`tesseract img out -l deu
--psm 3 txt hocr`); the text is byte-identical to the stdout text (tested on a synthetic page), so keeping positions
costs no extra OCR and does not invalidate cached detection blocks. Tesseract's hOCR quotes the image path inside the
page `title` (`image "p.png"; bbox 0 0 W H`): parse titles by their own quote character, or the page size reads as 0.

**Title page by the `imprint` rule (2026-12-10, evidence: 7 VD18 v2 sets in the public-page prototype):** 5 of 7 pages
taken for the title page by "a year and 10–200 words in the first 15 pages" are not title pages (a Vorbericht page, a
censor's approbation, text pages, a near-blank page). A year on a page is weak evidence of an imprint in front matter.
See issue #62.

**Searching OCR text (2026-12-10, prototype v2):** "Übersetzer" in 7 VD18 prefaces from MDZ OCR appears as
"Uebersetzers", "Überſetzer", "Uebersekers" (t → k), "Uebersezers", "Ueberseker". Folding case, ſ/s, ß/ss and
ä/ae/aͤ finds 2 of 7 sets; plain search on raw OCR is not enough for the public site (normalized layer plus fuzzy
matching, `PUBLIC.md` §4 E). Hyphenated line ends ("Ueber-" / "setzer") must be joined before searching.

**Checking the title-page pick (2026-12-10, #62, `reports/tp_title_page_check.md`):** of 40 VD18 pages picked by the
imprint rule, 36 were title pages and 4 not (dedication dated at the end, library stamp page, a Vorbericht page).
Requiring an imprint or translation word, or two of the catalogue title's first words (5-letter prefixes, so OCR
spelling and ſ/s survive), keeps 35 of 36 and rejects all 4. On all 605 imprint picks it rejects 54; ≈ 5 of those are
real title pages whose OCR is too garbled to match anything.

**Catchwords tell where a text continues, and where the next one starts (2026-12-14, `reports/tp_bounds_qc.md`):**
in 17th–18th-c. prints the last word of a page (the catchword) repeats the next page's first word. Inside our tp
blocks the crude match (last token = one of the next page's first 15) finds it on 37% of page pairs in VD17, 34% in
VD18, 24% in MK (OCR noise, running heads and page numbers in the way; 19th-c. books drop catchwords). It also links a
section's last page to the next section's heading ("PHARA-" / "PHARAMUNDUS", "APPRO-" / "APPROBATIO"), so a match
on a heading word marks a boundary, not a continuation. Excluding heading words, the match caught 6 of 9 late starts
in a 45-set sample with 2 false alarms in 36: a usable flag, not a rule on its own.

**Two OCRs of one printed preface still share most rare word 4-grams (2026-12-14, `reports/set_dupes.md`, D73):** sets
read from the same scan by two runs (MK and VD) share ≥ 0.5 of the smaller set's 4-grams (words ≥ 3 letters, ſ → s,
4-grams in ≤ 20 of 8,888 sets) in 336 of 344 pairs; different copies of one edition land at 0.5–0.85, so ≥ 0.5 both
ways is a usable "same text" test (≈ 30 of 33 read pairs clearly right). Catalogue links are weaker evidence of the
same text: 27 linked MK × VD set pairs share under 0.3 (18 nothing). The low band (0.3–0.5) mixes revised editions,
a new preface beside the old one and noisy OCR: read, don't merge. Containment of the smaller alone is a trap: a first
edition's preface sits inside a later edition that adds a second one.
