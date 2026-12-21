# How the pipeline works

Six steps take a catalogue entry to a published paratext-set. Each step was built for the German case; the module
names below are where to look when adapting a step to another movement. Each step ends with a sample check by a
person before the next step runs at scale.

| Step | What it does | German code to learn from |
|---|---|---|
| 1. Identify | A list of the movement's translations, one row per edition, in one common schema | `pipeline/ingest_vd.py` (catalogue exports → records), `pipeline/mk_*.py` (a printed catalogue read by OCR and a model) |
| 2. Find a copy | For each edition, a digitized copy at a library: its IIIF manifest or page images | `resolver/k10plus.py`, `resolver/k10plus_search.py` (union catalogue → copies), `resolver/*_oai.py`, `resolver/halle_harvest.py` (a library's own OAI-PMH), `resolver/google_books.py`, `resolver/fallback_ia.py` (fallbacks), `resolver/volumes.py` (the right volume) |
| 3. Read the pages | Front and back matter as text: the library's own OCR where it exists, else our own | `resolver/survey.py`, `resolver/survey_all.py` (manifest → pages, structure, existing OCR), `pipeline/ocr_pages.py` (Tesseract), `pipeline/ocr_lines.py`, `pipeline/line_positions.py` (where each line sits on the scan) |
| 4. Detect | Which pages are paratexts (title page, dedication, preface …), who wrote them, and whether they reflect on the translation; each judgement with a verbatim quote | `pipeline/detect.py`, `pipeline/reflects.py`, `pipeline/title_pages.py`; prompts `prompts/detect_paratext_v2.md`, `prompts/detect_reflects_v3.md` |
| 5. Assemble | The paratext-set: its pages, first and last page, its text, line positions; duplicates across catalogues merged | `pipeline/tp_texts.py`, `pipeline/tp_refine.py`, `pipeline/set_dupes.py`; prompt `prompts/tp_bounds_v2.md` |
| 6. Publish | A blind sample check of the sets to publish, then the export and the site | `public/export.py`, `public/site/build.py` |

Around the steps:

- `resolver/net.py`: polite HTTP (pacing per host, back-off, caching, contact in the User-Agent).
- `resolver/rights.py`: each copy's rights and credit line, as its library states them.
- `pipeline/llm.py`: model calls through OpenRouter, versioned prompts, run logs, the cost ledger.
- `pipeline/costs.py`: spend so far, against the budget. `pipeline/runinfo.py`: what ran, runs and waits.
- `pipeline/pilot.py`: the 10% check inside a long run. `pipeline/quote.py`: is a model's quote really in the text?
- `pipeline/persons.py`, `pipeline/places.py`: who is named (with GND links) and where a book was printed.
- `pipeline/paths.py`: where the data folder is.

## What carries over to a new movement, and what doesn't

- **Carries over:** steps 3 to 6 for any library that serves IIIF manifests, with or without its own OCR; the
  model calls, logging, pilot and cost machinery; the checks.
- **Has to be built per movement:** step 1 (each movement has its own catalogues and export formats); step 2's routes
  to the libraries that hold the movement's books; the detection prompts' vocabulary (paratext headings and
  translator words in the movement's language); OCR settings for its scripts and typefaces.
- **Check early:** how much of the movement is digitized at all, and where; whether the libraries allow bulk access.
  `knowledge/sources/` has one page per library we have used, with what works and what is walled.

## The numbers to keep

For every step, a movement keeps the count that entered it, the count that came out, and the count that is stuck and
why (the funnel). The German funnel, for comparison, went from about 66,000 catalogue entries to about 12,500
assembled paratext-sets for about $85 in model calls (December 2026).
