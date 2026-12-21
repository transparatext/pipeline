# AGENTS.md: rules for an AI assistant working with this code

Read this first, in every session. If you are helping a **movement lead** open a translation movement, read
[`docs/movement-lead/AI_BRIEF.md`](docs/movement-lead/AI_BRIEF.md) next: it says how to set up, what to do in what
order, and when to stop and ask.

## The two folders

- **This folder** is the public code (`pipeline/`, `resolver/`, `scripts/`, `public/`, `prompts/`, `tests/`,
  `knowledge/`). Anyone can read it. Never put data, contact details, keys or unpublished results here.
- **The movement's data folder** (a private repository) holds `data/`, `runs/`, `reports/` and the movement's own
  `CHARTER.md`, `HANDOFF.md`, `DECISIONS.md`, `TODO.md`. The code finds it through `TRANSPARATEXT_DATA` in this
  folder's `.env` (`pipeline/paths.py`). Commands run from this folder: `uv run python -m pipeline.<step> …`.

## Hard rules

- **Never edit `data/raw/`.** Inputs are read-only; every raw file gets a `<file>.PROVENANCE.md` (where it came from,
  when, how, licence). Derived files go to `data/interim/`.
- **Data paths go through `pipeline.paths`** (`from pipeline.paths import DATA as ROOT`; `CODE` for this folder:
  prompts, `.env`). A test forbids new hard-wired paths.
- **Prompts are versioned files** in `prompts/` (`detect_paratext_v2.md`), never strings inside code. A changed prompt
  is a new file with the next version number.
- **Every model run is logged** (model ID, prompt version, input checksum, output, cost) in the data folder's `runs/`,
  and its cost is appended to `reports/costs.csv` (`pipeline.llm` does both). Model calls go through OpenRouter.
- **Ask before spending.** Say the cost per item and at full scale before any model run; a run over $5 needs the
  OK of whoever pays for the key: for now each movement lead has their own key (for German, David Kretz). Start with
  a sample of 20 to 50 items.
- **Every run says what it is:** a runnable script runs `with announce(__doc__): main()` (`pipeline.runinfo`) first
  thing under `if __name__ == "__main__":` (a test enforces it).
- **Long runs check their first 10% before the rest** (`pipeline.pilot`, thresholds fixed before the run), print
  progress, rate, ETA and cost so far (`pipeline.llm.progress`), and are resumable: a stopped run starts again where
  it stopped, without paying twice (answers are cached).
- **Be polite to libraries:** `resolver.net` paces requests per host, backs off on 429/5xx, caches every answer, and
  sends `TRANSPARATEXT_CONTACT` in the User-Agent. Never get around a wall (a login, a bot check, a captcha); ask the
  library instead and write down what it said.
- **Harvest broad, keep what you fetched.** Raw answers and page images stay in the cache (`TRANSPARATEXT_CACHE`);
  large files never go into git (commit a manifest: URL, checksum, date).
- **Evidence:** every model judgement that a text is a paratext, or reflects on the translation, carries a verbatim
  quote that code checks against the text (`pipeline.quote`).
- **Checks are blind and drawn before you look:** sample sheets are drawn with a fixed seed; pass marks are written
  down before the sample is read.
- **Secrets** live in `.env` (git-ignored). Only `.env.example` is committed.
- **Tests:** `uv run pytest` before every commit that touches code. Tests that need a movement's data are marked
  `needs_data(...)` and skip where the data are absent.
- **Settled decisions stay settled.** Each movement logs its decisions in its own `DECISIONS.md`, dated, with
  reasons (prefix them: `IT-D1`). A decision that would change the shared code for every movement goes to the project
  lead first.
- **Say what is known, uncertain or inaccessible.** Check that every citation and link supports its claim.

## Changing the shared code

Work on a branch and open a pull request; the project lead merges. A script made for one movement starts in that
movement's own folder; it moves into the shared code (with tests) once a second movement needs it. Keep German
behaviour unchanged unless the pull request says why.
