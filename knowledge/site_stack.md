# The public site's tools: Pagefind and Cloudflare

What we measured or read about the tools the site is built on (D79). Decisions are in `DECISIONS.md` D77–D81.

## Pagefind (static search)

- **Verified 2026-12-15, Pagefind 1.6.0 from the cloud** (`npx -y pagefind@1.6.0` works there), on the full export
  (`public/export.py`): 7,755 set pages with their texts and 14,629 person pages, `lang="de"`. Index built in 35 s;
  **23,385 files**: 22,383 fragments (one per page), 988 index chunks, ~15 runtime files; 160 MB.
- Its German handling (queries in a headless browser): Übersetzung = Uebersetzung = Ubersetzung = Übersetzers
  (1,682 pages each: umlauts and ue are folded, and stems match). **Long s is not folded**: übersetzt 1,031 vs
  überſetzt 612; Französischen 1,158 vs Franzöſiſchen 1,325. Historical spelling variants are separate words
  (Teutsch 1,072, Deutsch 996), as expected.
- So the hidden normalised text (D79) needs at least ſ→s; umlaut folding comes free; old spellings (t/d, y/i,
  c/z) would need our own variant rules if we want them to match.
- Files: Pagefind indexes pages, so a page per set and per person costs one fragment each whatever else is sharded.
  Searching only the set pages (persons via the JSON index) would cut it to ≈ 8,100 + chunks.

## Cloudflare hosting (read 2026-12-15, not yet tried)

- Pages: 20,000 files a site on Free, 100,000 on Pro/Business/Enterprise (changelog 2026-01-23); 25 MiB a file.
  Pro is $20 a month billed yearly or $25 monthly, per domain (cloudflare.com/plans).
- Workers Paid: $5 a month minimum per account; static-asset requests free and unlimited; 100,000 assets a
  version (changelog 2025-09-02) (developers.cloudflare.com/workers/platform/pricing).
- Access can sit in front of a Worker (workers.dev, custom domains, preview URLs); since 2026-08 the policy attaches
  to the Worker itself (changelog 2026-08-14). Docs say every request is checked before the Worker runs; that
  static assets are covered too is inferred, **to check on the first deploy** (open an asset URL signed out).
- From the cloud container, developers.cloudflare.com and loc.gov do not resolve; use web search.
