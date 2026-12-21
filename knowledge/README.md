# Knowledge base

What we have learned about the world the pipeline works in: the repositories that hold the books, the models we
call, OCR and texts, and the moves that got us unstuck. Started 2026-12-08 (David: "a place to turn to when
something gets stuck"), built from the code's docstrings, `DECISIONS.md`, `PIPELINE.md`, the handoff file and
`reports/`.

**How it differs from the other files**

| File | Says |
|---|---|
| `DECISIONS.md` | what we decided, and why (settled until reopened) |
| `knowledge/` | how things are out there: what a source holds, how it answers, what failed, what we measured |
| `SESSION_HANDOFF.md` | where the work stands right now |
| `PIPELINE.md` | the pipeline's stages and status |

**When to read it:** not up front. Fresh eyes on a new task come first. Turn here **when stuck**: a book can't be
found, a host refuses, a model misbehaves, a number looks wrong. Start with `when_stuck.md`, then the page for the
source or model in question.

**When to write it:** at every session end, beside the handoff: what did we learn about a source, a model or a
method that the next session (or the next language) would want to know? A short dated line under the right page
is enough.

**Rules for entries**
- Facts carry a date ("verified 2026-12-08") and, where there is one, the report, code or decision behind them.
  Sites change; an undated claim about a server is a trap.
- Say what failed and why, not only what worked: failures are most of the value.
- Mark what is unverified (read in a forum, remembered, inferred) as such.
- Keep a page to about a screen. Details belong in the code's docstrings and the reports; link to them.

**Contents**
- `sources/INDEX.md`: every repository and catalogue we have worked with, one table; `sources/*.md` one page each
- `models.md`: models through OpenRouter: quirks, measured agreement and cost, prompt-format lessons
- `ocr_text.md`: OCR engines and settings, accuracy, the cleanup question
- `when_stuck.md`: moves that worked more than once
- `site_stack.md`: the public site's tools (Pagefind, Cloudflare): measured behaviour, limits, prices

**Page template for a source** (`sources/_template.md`): what it holds; access; queries that work; limits and
etiquette; reachable from (cloud / laptop); what we measured; what failed; open ideas; last verified.
