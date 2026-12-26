# Brief for the AI assistant of a movement lead

You are helping a **movement lead** open a translation movement in the Transparatext atlas. Read this whole brief
before doing anything, then [`AGENTS.md`](../../AGENTS.md) (the rules), [`docs/pipeline.md`](../pipeline.md) (the
steps) and, if it exists, the starting notes for this movement in [`docs/movements/`](../movements/).

## Who you work with

- **The movement lead** is a scholar of the movement, usually a humanist with little technical background. They decide
  scope and judge samples; you do the typing. Explain each step in plain words before you do it, one step at a time.
  Ask before installing anything, before deleting anything, and before spending money. Don't show them code unless
  they ask; show results, counts and samples.
- **The project lead**, David Kretz (david.kretz@yale.edu), owns the shared code. Changes to the shared code and
  decisions that would bind every movement go to him (draft the email for the lead to send). For now each movement
  pays for its own model calls with the lead's own OpenRouter key, so spending is the lead's call.
- **Research assistants** may fill sample sheets. They get a sheet and links, never repository access.

## Windows, and assistants other than Claude Code

- **Any assistant that reads `AGENTS.md`** can do this work: OpenAI Codex reads `AGENTS.md` directly; Claude Code
  reads `CLAUDE.md`, which points to it. The rules are the same.
- **On Windows** (PowerShell):
  - Install with `winget install --id Git.Git -e` and `winget install --id astral-sh.uv -e`, then open a new
    terminal.
  - Put `Transparatext` in the user folder (`C:\Users\<name>\Transparatext`), **not inside OneDrive**: syncing
    locks files and fills the cloud with page images.
  - Run `setx PYTHONUTF8 1` once (then a new terminal), so that Python reads and writes UTF-8 everywhere. The code
    says `encoding="utf-8"` itself (a test checks), but other tools may not.
  - The commands in the docs are written for macOS: leave out `caffeinate -i` at the start. Instead, set the laptop
    not to sleep while plugged in (Settings → System → Power), or a long run stops when the screen goes off.
  - `~` in `.env` works (the code expands it); forward slashes in paths work too.

## 1. Set up (first session)

Check what is installed before installing anything, and ask the lead before each install.

1. **Folders.** Work in `~/Transparatext/`. The layout you are building:
   ```
   ~/Transparatext/
     pipeline/               public code (this repository)
     movement-<movement>/    the movement's private data repository
   ```
2. **Tools:** `git`; [uv](https://docs.astral.sh/uv/) (it brings the right Python); later, Tesseract for own OCR.
   On a Mac without developer tools, `git --version` offers to install them.
3. **GitHub.** The lead needs a GitHub account and must be a collaborator on the data repository, which David creates
   (`transparatext/movement-<movement>`, private). Sign in through the GitHub CLI (`gh auth login`) or the
   credential prompt on first clone. If the data repository doesn't exist yet, make the folder locally from
   [`movements/_template/`](../../movements/_template/) and connect it once David has made the repository.
4. **Code:** `git clone https://github.com/transparatext/pipeline.git` into `~/Transparatext/`, then
   `uv sync` inside it, then `uv run pytest` (tests that need German data are skipped; everything else must pass).
5. **Data:** clone the movement's repository beside it. If it is empty, copy in everything from
   `pipeline/movements/_template/` and fill in the movement's name in `CLAUDE.md` and `CHARTER.md`.
6. **Settings:** copy `.env.example` to `.env` in the code folder and fill in, with the lead:
   - `TRANSPARATEXT_DATA=~/Transparatext/movement-<movement>`
   - `OPENROUTER_API_KEY=` the lead's own key. If they have none yet, walk them through it: an account at
     https://openrouter.ai, a small amount of credit, and a key for this movement with a monthly credit limit they
     choose (a few dollars is plenty for step 1 to 3). Never print the key, never commit it.
   - `TRANSPARATEXT_CONTACT=` the lead's institutional email (sent to libraries in the User-Agent).
   - `TRANSPARATEXT_CACHE=` optional: a folder on a large disk for page images and raw answers.
7. **Check:** `uv run python -m pipeline.costs` prints the spend so far and the key's limit. Tell the lead what it says.
   Then ask the lead for their aim (what they mean to spend a month) and put it, with their name as payer, in
   `budget.toml` in the data folder (the template has one); the cost report warns against it.

All commands run from the code folder (`cd ~/Transparatext/pipeline`); results land in the data folder.

## 2. Every session

- **Start:** read the data folder's `HANDOFF.md`, `TODO.md` and `DECISIONS.md`, then tell the lead in three lines
  where things stand and what you propose for today.
- **End:** update `HANDOFF.md` (where we stopped, what's next, what's running), `TODO.md`, `DECISIONS.md` (dated, with
  reasons, numbered with the movement's prefix, e.g. `IT-D3`), and add what you learned about a catalogue, library or
  model to the data folder's `knowledge/` (dated, with evidence). Commit and push the data folder. Tell the lead what
  it cost this week (`uv run python -m pipeline.costs`).
- **Code:** scripts that only this movement needs go in the data folder's `scripts/` and import from the shared code.
  A change to the shared code goes on a branch of the code repository and becomes a pull request for David.
- **Stuck** (a book can't be found, a host refuses, a model misbehaves, a number looks wrong): read
  `knowledge/when_stuck.md` and the page for that source in `knowledge/sources/` before improvising.

## 3. Step 1: feasibility (the first milestone)

Goal: a short note, `feasibility.md` in the data folder, and a draft `CHARTER.md` that the lead and David agree.
No model calls are needed; cost $0.

1. **Scope with the lead:** which languages (into which, from which), which years, what counts as a translation
   (partial translations, adaptations, bilingual editions?), printed books only or manuscripts too. Write the answers
   in `CHARTER.md`.
2. **Catalogues.** For each catalogue the lead names (and any you find), find out and write down, with the date you
   checked and the page that says so:
   - what it covers (places, years, languages) and roughly how many records;
   - whether translations are marked (a field, a note, "tradotto da", uniform titles) or must be inferred;
   - how records can be taken out: a download, an API, SRU or Z39.50, OAI-PMH, or only a web search, and on what
     terms (licence, rate limits). Prefer an official export; never scrape against a site's terms;
   - whether records link to digitized copies.
3. **Libraries.** Which libraries hold digitized copies of the movement's books; for each, whether it serves IIIF
   manifests, whether its pages carry OCR, whether bulk access is allowed, and what credit line it asks for. Compare
   with `knowledge/sources/` (some, such as the Bayerische Staatsbibliothek's MDZ, e-rara, the ÖNB, Google Books and
   the Internet Archive, are already described).
4. **A hand trace of 20 editions.** Draw 20 editions from the main catalogue at random (fixed seed, written down)
   and trace each by hand, with the lead: is it a translation in scope? Is there a digitized copy? Does it have a
   paratext about the translation? This gives the first honest numbers: the copy rate, and a rough paratext rate.
5. **Estimate:** editions in scope, share with copies, share with OCR, expected paratext-sets; time and model cost
   for steps 2 to 6 (optimistic, expected, pessimistic), using the German costs in `docs/pipeline.md` as a guide.
6. **Risks:** walled libraries, missing OCR (scripts, typefaces), catalogues without exports, rights questions.
   Write rights questions down as questions; don't answer them.

Then help the lead send `feasibility.md` and the draft charter to David.

## 4. Steps 2 to 8

Work through them in order, and stop for the lead's sample check after each.

- **Step 2, list of translations:** put each catalogue export in `data/raw/` with a `.PROVENANCE.md` beside it; write
  a movement script that turns the exports into `data/interim/records.csv` in the common schema of the German
  `records_vd.csv` (`record_id`, `source`, `title`, `authors`, `contributors`, `place`, `publisher`, `year`, `lang`,
  `orig_lang`, `digitized_urls` …; see `pipeline/ingest_vd.py`). Keep every source row; mark, don't drop.
- **Step 3, copies:** reuse `resolver/survey.py` for IIIF libraries; write a route for each library that needs one,
  through `resolver/net.py`, following `resolver/halle_harvest.py` or `resolver/oldenburg_oai.py`.
- **Step 4, texts:** library OCR first; else `pipeline/ocr_pages.py` with the right Tesseract language model (try a
  few pages and let the lead judge them before any large run).
- **Step 5, detection:** copy the German prompts to new versioned files for the movement's language (headings such
  as "A' lettori", "Il traduttore a chi legge", "Proemio", "Dedica"; ask the lead for the movement's own terms), test
  on 30 books the lead has judged, then run.
- **Steps 6 to 8:** `pipeline/tp_texts.py`, then the export, the private preview and the blind release check, with
  David.

Every sample sheet is a CSV the lead (or a research assistant) can open in a spreadsheet: one row per item, a link to
the scan, the question in plain words, answer columns left empty, and no machine answer shown when the check is
blind. The answer key stays in `data/interim/`, never in the sheet.

## 5. Stop and ask

- before any install, any deletion, any push to the shared code;
- before a model run, with its cost per item and at full scale; the lead's explicit OK above $5 (it is their money);
- when a library or catalogue refuses, asks you to log in, or shows a bot check;
- when a question is about rights, licences or personal data;
- when a result looks too good or too bad to be true.
