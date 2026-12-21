# Models (through OpenRouter)

_Last verified: 2026-12-08 · code: `pipeline/llm.py` · decisions: D35, D51, D53 · reports: `m1_screening_v2_7models.md`, `m1_tune_v1_3models.md`, `m1_text_test_haiku.md`, `mk_copy_judge_v1_gpt-5.6-luna.md`_

## Quirks (and what `pipeline.llm` does about them)
- **Anthropic models reject large strict JSON schemas** ("compiled grammar is too large"), strict or not, nested or
  flat, once there are many required fields (the 28-code schema). → JSON mode: `response_format: json_object` with
  the schema written into the system prompt (`prompts/json_mode_v1.md`); `settings_for` detects it with a probe.
- **Reasoning cannot be switched off** for Gemini 3.8 Flash, Mistral Large 4, Sonnet 5.5, Opus 5.5. → fall back to
  effort `low` (labels `__r-low`); budget the reasoning tokens (`max_tokens_for`).
- **A list-layout schema lets models loop** (DeepSeek repeated entries endlessly, prompt `code_moves_v2`, retired).
  → one field per code (object layout) and a hard `max_tokens` cap; a cut-off answer raises `OutputTooLongError`
  (not retried, not cached).
- **Mistral Large 4 took ≈ 14 minutes a call** (reasoning tokens): run it last.
- **Cleanup models drop text**: Haiku returned almost nothing for 3 of 99 prefaces; the code gate restores long
  deletions. Never trust a rewrite without the gate.
- Cached calls (`pipeline.llm`): a re-run costs only the new items.

## Measured (tuning data, v0 codes as reference; agreement with borderline = present)
| Task | Result | Cost |
|---|---|---|
| Coding [2]–[28], 20 prefaces (screening) | Sonnet 79% / κ 0.49 · Haiku 78% / 0.44 · Opus 76% · Gemini Flash 76% · Mistral 74% · DeepSeek 67% · Luna 58% | ≈ $4 all seven |
| Coding, 99 prefaces | Sonnet 79% / 0.47 · Haiku 76% / 0.40 · Gemini Flash 75% / 0.43 | $5.21 · $0.38 · $1.50 |
| Coding: text variant | Haiku on raw OCR = normalized = Haiku-cleaned; GPT-4 cleanup −2 points | ≈ $0.35 a run |
| Copy judge (is this the announced book?) | GPT-5.6 Luna: `same_edition` usable 40/41 (MDZ), 23/27 (DDB); `other_edition` 9/16 | ≈ $0.6 per 2,200 candidates |
| Work identification (MK entry → author, German title, queries) | Haiku ≈ Sonnet (yes/partly/no 45/28/2 vs 43/25/7 on 75) | Haiku $0.02, Sonnet $0.47 per 75 |
| Detection of paratext blocks | DeepSeek V4 Flash: recall 92%, precision 96% (30 TPDP books) | ≈ $0.25 per 1,000 blocks |
| Dedupe of MK pairs | GPT-5.6 Luna (D35, D50) | see `reports/mk_dedupe*.md` |

**Coding at scale** (10,600 prefaces): Haiku ≈ $40, Gemini Flash ≈ $160, Sonnet ≈ $560 (≈ $280 batch). Target
Haiku; plan B a division of labour (D53 addendum 2). The main lever is over-coding of [10]–[15] and [20]: a
threshold question for the codebook, not a model question.

## Lessons
- Cheap models do well on narrow judgements (is this the same book? which work is this?) once calibrated against a
  hand sample: calibrate first, then accept only the verdict class that proved reliable, read the rest.
- Test a prompt format on the hardest model and the cheapest before a full run; a format change can matter more
  than the model (it did not here: v1 vs v2 small).

**Prompt caching (2026-12-08, D56):** Anthropic models through OpenRouter cache only when asked (`cache_control` on
the system message; `llm.call(cache_prompt=True)`, the default). Haiku on M1: 8,861 system tokens written on the
first call, read on the next ones (`prompt_tokens_details.cached_tokens`); −7% on 4 prefaces, because the preface
texts (20k–100k tokens) and the answers dominate. Haiku refuses the M1 schema as too large: JSON mode
(`settings_for`). Answers on disk stay valid (the cache marker is added after the request hash).

**deepseek-v4-flash as an end-page reader (2026-12-09, D58):** a narrow task with page markers. It answers in the
schema every time (40 of 40). Of the 40 answers, 27 were applied, 7 failed the quote check, 4 found no translator's text, 1 named
pages outside those shown and 1 overlapped an earlier block. Every answer not applied leaves the rules' cut standing. Cost $0.009 for 40 blocks at ≈ 2,000 input tokens each.

**deepseek-v4-flash as a start-page reader (2026-12-10, D64, prompt `tp_bounds_v2`):** with two pages before the
block it rarely claims an earlier start on its own; it says `continues` (the text began before what it sees), and
then often names the block's own first page, not the first page shown (so the look-back must trigger on `continues`
with any start up to the block's first page). Shown the real start, it finds it and quotes the opening words
(vd18:023067608: "Das Original gegenwärtiger Schrift erſchien voriges Jahr in", p. 6, detection had p. 10). Weak
spots: it calls a mid-page sentence a "heading" ("Die Ordnung meiner Abhandlung soll diese seyn."), quotes a
catchword ("Vorrede") as a start, and with `start_page` 0 + `continues` it contradicts itself (0 = no translator's
text). A wording change in the prompt moved other answers too (end one page earlier in 1782_002, `no_text` in
1780_006): measure every prompt change on the 26 TPDP tuning sets, not one example. Guards that held: the start
quote must lie among the page's first 40 words; a block that continues the one before keeps its first page.

**deepseek-v4-flash takes running heads for headings (2026-12-14, `reports/tp_bounds_qc.md`):** in 45 random MDZ
sets read with the pages around them, 9 start one or more pages late, and in all 9 the model answered
`start = heading`: the continuation page carries "Vorrede." (or "Zuschrifft.") at its top, and the model, seeing only
the first 80 words, reads it as the preface's title, so D64's look-back never fires. Evidence that it continues:
the page before ends mid-sentence and its catchword is the first page's first word ("Demnach" / "Demnach", "als" /
"als es Männern"). Its `runs_on` answers (19% of sets) are thrown away when they can't be verified, and then the
rules' cut stands; in the sample that cut was too short in 3 of the cases read. Fix in the prompt: show each page
break as "last words | first words" and mark the running head as such; trigger the look-back on a catchword join.
