# When stuck: moves that worked

_Started 2026-12-08. Add a move when it has worked twice; say where._

**A book or copy can't be found**
1. **Ask who owns the scan.** Google Books' `industryIdentifiers` (search results only) name the owning library;
   go to that library's own catalogue. This turned the MK copy hunt from Germany to Vienna and Switzerland
   (2026-12-08: ÖNB + swisscovery found 26 of the 75 books David had found by hand; Google's API 12).
2. **Let a model identify the work first** (original author and title, German author form, likely German title),
   then search with those forms. Cheap models suffice (Haiku).
3. **Year window around the catalogue date, layered** (−2/+3, ±5, ±10): kills reviews and later editions.
4. **Search for another edition of the same translation**: usable for its preface.
5. **Loosen the query** (fewer words, no year): k10loose found what the strict matcher missed.
6. Check the source index (`sources/INDEX.md`) for catalogues not yet tried.

**A host refuses**
1. **Look for the machine interface**: SRU, OAI-PMH, IIIF, a public Solr index, a bulk file. Halle's pages are
   Anubis, its OAI is open; DDB's website is Anubis, its API is open; HathiTrust's search is Cloudflare, its
   HathiFiles are downloadable (a bulk file + an offline match found 29 copies no other route had, 2026-12-08).
2. **Look for a mirror**: BSB scans on the Internet Archive. **Or the aggregator's copy of the library's own METS**: the DDB API's `items/{id}/source/record` opened Düsseldorf, Oldenburg, Paderborn and Hamburg behind their bot walls (2026-12-14, D74; `sources/ddb.md`). **Or the library's own OAI**: a Visual Library site walls its pages but not `/oai/` (LB Oldenburg, 2026-12-21, D85: an `oai_dc` harvest maps URN → record, GetRecord gives the METS).
   **Or a redirect you didn't need**: a purl that 303s to *http* (WLB Stuttgart) or an `/item/` that 301s to http
   (Deutsches Museum) fails in the cloud; build the https target directly (D85).
3. **Ask the library** (Jena gave rules and "bonus points"; Halle answered on 2026-12-18 with the open route:
   OAI METS → IIIF + ALTO, D83). Ask which interface they *want* bots to use: they often have one.
4. Never solve a bot challenge (D40). From the cloud, check the environment allowlist first (`get_environment`):
   a CONNECT 403 from the proxy is ours, not the site's.

**A model misbehaves**
1. `models.md` quirks first (schema size, required reasoning, loops).
2. Probe with one call before a batch; cap `max_tokens`; cache.
3. Calibrate a judge on a hand sample; accept only the verdict class that proved reliable.

**A number looks wrong**
1. Check the join keys (2026-12-08: `rec_id` filled only for matched rows dropped unmatched editions).
2. Check what the denominator counts (editions vs translations; usable = same + other edition or same only).
3. Re-run with a control whose answer is known (David's own titles as the truth set).

## The laptop's disk is full (2026-12-11)

Runs stall; Finder hangs (even on mounting an external drive). The pipeline's caches grow on purpose (re-runs are free):
`cache/` was ≈ 13 GB on 2026-12-07 (catalogue answers 4.6, IIIF manifests 2.5, MDZ manifests 1.3, page texts 1.1,
PDFs 1.2) and grows with every survey. `uv run python -m scripts.disk_usage` shows where the space went and what is
safe. Never delete `cache/ocr` (page texts: days of OCR) or `cache/llm` (paid model answers), and since D75
(2026-12-14) nothing else in `cache/` either: raw OCR, images and IA files are kept on purpose. Safe: `uv cache prune`,
leftover `tt_ocr_*` temp folders, Trash;
`scripts.cache_compress` gzips old catalogue/manifest files. The lasting fix: the cache on an external drive (a
symlink `cache` → the drive; git ignores it), with the drive plugged in whenever runs go.

## The external cache drive drops mid-run (2026-12-21)

At 15:18 CET on 2026-12-21 the laptop lost the network and the cache drive at once (a USB hub or dock coming loose
would do both; a guess). The `cache` symlink then dangled: `mkdir` raised `FileExistsError: .../cache`, and every page
text read as missing, so `line_positions --routes mdz` marked 19,477 pages `no_text` in 3 seconds, finished "done",
and the next run skipped them as final (its plan showed 4 MDZ pages; its pilot judged 0 rows: "median 0.000").
Fixed: `line_positions` stops (exit 3) when `cache/ocr` is gone and `no_text` is no longer final. Other runs going at
the time may have logged errors that were really the drive: check their error counts after such a drop, and run
`ls cache/ocr | head` before relaunching. Runs that read the cache without such a guard are still exposed.

## RUNS.md says a run is running, but it is not (2026-12-14)

A run killed with `pkill -f` (SIGTERM) or by closing its terminal tab (SIGHUP) ended without its exit hooks, so
`runs/status.csv` never got its `stopped` line (the VD17 generic surveys). Since 2026-12-14 `pipeline.runinfo` catches
both and logs `stopped` ("killed (SIGTERM)"); runs started before that pull still show `running`. A `;` chain goes on
to its next command when one is killed: the Tab 4 chain started the VD18 survey after its VD17 part was stopped. Check
with `pgrep -fl "<module>"` and the run's log before trusting the status, and kill the whole chain's shell if needed.

## A survey's error rows: what did the library send? (2026-12-14)

- `uv run python scripts/show_survey_errors.py --corpus <c> --match "<status regex>" --full` (laptop, mostly from
  cache) runs the survey again on two books per kind of error and keeps every answer whole in
  `reports/survey_errors_<c>/`. That is how the Bavarian METS (`dfgmets.pl`) and Darmstadt's DFG-Viewer link were found.
- A probe that guesses addresses meets 500s: each is retried for about a minute and a host rests 10 minutes after
  three in a row, so stop it (Ctrl-C) once the pages you need are saved.
- A `--retry` pass asks again only books that failed, so many errors are normal: its pilot now only warns on errors
  (it stopped the VD17 pass 2 at 69% on 2026-12-14 before this fix). Error rows are dropped at a resume and
  redone; until then the books CSV has fewer rows for those books, which is not a loss.
