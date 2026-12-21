# e-rara (Swiss digitized rare books)

_Last verified: 2026-12-08 · decisions: D40 · reports: `mk_copy_routes.md`_

**What it holds:** digitized early prints from Swiss libraries (Visual Library platform), DOIs `10.3931/e-rara-…`.

**Access:** the quick search `https://www.e-rara.ch/search/quick?query=…` answered HTML from the cloud on
2026-12-08; on 2026-12-07 the search served a **proof-of-work page** (posting to `/js_check_verify`): never solved
(D40), `resolver.net` closes the host when it sees one. An **OAI-PMH** interface answers (Dublin Core): a full harvest
and a local match is possible.

**Better route:** swisscovery's records link to e-rara copies (856), so searching swisscovery finds them without
touching e-rara's search.

**Reachable from:** cloud (allowlisted) and laptop; the bot page may appear at any time.

**IIIF (2026-12-08, cloud):** the DOI resolves to `www.e-rara.ch/zut/doi/10.3931/e-rara-<n>`, whose page names the
manifest `https://www.e-rara.ch/i3f/v20/<id>/manifest` (IIIF Presentation 2, with a table of contents as ranges:
"Vorderdeckel", "Erster Theil." …; no OCR link). Images `…/i3f/v20/<page id>/full/1200,/0/default.jpg` answer
(own OCR needed). `resolver/survey.py:manifest_url` has the rule; copies come in through swisscovery
(`mk_copy_judge.provider_of` names them `e-rara`).
