# Opening a translation movement: a guide for movement leads

Welcome. This guide is for a scholar who knows a translation movement well and wants to bring it into the
Transparatext atlas: its translations, and the prefaces, dedications and title pages in which translators explained
what they had done. You don't need to program. You will work with an AI assistant on your own computer (Claude Code,
or a similar coding assistant), which does the typing; your part is judgement.

## What the project is

The atlas collects **paratext-sets**: everything around a translated text that reflects on the translation. That
includes the title page, a dedication, a preface ("Ai lettori", "Vorrede", "To the reader"), and sometimes notes at
the end. For the German case, a pipeline found about 66,000 catalogue entries for translations, located digitized
copies in libraries, read their front and back matter, and assembled about 12,500 paratext-sets with their scans. A
movement team does the same for its own corpus, with the same steps and the same checks, so that the atlas can
compare movements.

The atlas is the shared product. What each of us then does with the sets (coding, counting, mapping, close reading)
is our own research, and never holds up the atlas.

## Your role

| You (movement lead) | Your AI assistant | David Kretz (project lead) |
|---|---|---|
| Decide the movement's scope: languages, period, what counts as a translation | Sets up the tools and the folders | Creates your data repository and adds you to it |
| Name the catalogues and libraries that matter | Finds out what each catalogue and library offers, and builds the scripts | Reviews changes to the shared code |
| Judge the samples after each step | Runs the steps, draws the samples, keeps the logs | Agrees decisions that affect every movement |
| Decide inside the movement, and write it down | Keeps the handoff notes, the decision log and the to-do list | Monthly call across movements |

A research assistant can fill the sample sheets with you. They need no accounts, only the sheet and the scans.

## What you need

- A laptop (Mac, Windows or Linux) and a few hours a week. Long runs can go overnight.
- A **GitHub** account (free): send David your user name. He creates your movement's private data repository and
  adds you to it.
- An **AI coding assistant** that can run commands on your computer, e.g. Claude Code
  (https://code.claude.com/docs). It needs a paid plan of its own.
- Your own **model key** for OpenRouter (https://openrouter.ai), with a monthly limit you set. It pays for the cheap
  model calls inside the pipeline (detection costs well under a cent a book; for comparison, the whole German case
  has cost about $85 so far). Until the project has funding of its own, each movement pays for its own model calls;
  your assistant can walk you through making the key.

## How to start

1. Make an empty folder called `Transparatext` in your home folder.
2. Open your AI assistant in that folder. In Claude Code's desktop app, choose the folder when you start a session.
   In a terminal, `cd ~/Transparatext` and then `claude`.
   Another assistant works too, if it reads `AGENTS.md` (OpenAI Codex does): open it in the same folder. On Windows,
   keep the folder outside OneDrive; the brief has the other Windows steps.
3. Paste this, with your movement's name:

   > Please read https://github.com/transparatext/pipeline/blob/main/docs/movement-lead/AI_BRIEF.md and set
   > me up as movement lead for **Cinquecento Italian**. Explain each step in plain words before you do it, and ask
   > me before installing anything.

The assistant checks your computer, asks before it installs anything, gets the code and your data repository, and
runs the tests. Then it starts on step 1 with you.

## The eight steps of a movement

Each step ends with a **sample check** that you judge, against a pass mark written down before the sample is drawn.

| Step | The machine does | You judge, on a sample |
|---|---|---|
| 1. Feasibility | Maps catalogues and libraries; traces 20 editions by hand | Is the movement doable? You agree a one-page charter with David |
| 2. List of translations | Builds one table of editions from the catalogues | Are these translations, and in the movement? |
| 3. Copies found | Finds a digitized copy for each edition | Is the copy the same edition? |
| 4. Texts read | Reads front and back pages (library OCR or our own) | Is the text good enough to search? |
| 5. Paratexts detected | A model flags paratexts and whether they reflect on the translation | What was found, and what was missed? |
| 6. Sets built | Assembles each paratext-set | Are the first and last pages right? |
| 7. Private preview | The movement appears in the private atlas | Readers report problems |
| 8. Public release | A blind sample of the sets to publish | Pass, then release, decided with David |

Step 1 is the first milestone. It takes a few weeks and costs almost nothing. Its result is a short feasibility note
and a **charter**: scope, sources, team, monthly budget, and who decides what.

## The habits your assistant will keep

- It never changes the original catalogue exports (`data/raw/`), and writes down where each came from.
- It tells you what a model run will cost before it starts, tries 20 to 50 items first, and asks you before any run
  over $5.
- Every model judgement carries a quote from the page that the code checks.
- At the end of each session it updates `HANDOFF.md` (where things stand), `TODO.md` and `DECISIONS.md`, and saves
  your work to your repository.
- When something is stuck (a library refuses, a number looks wrong), it reads the project's knowledge pages first,
  and writes down what it learned for the next team.

## Working internationally

The project's teams work from several countries, possibly including countries under US sanctions, and names may
appear side by side in credits and publications. Funders and institutions have rules about such collaboration. Your
own institution may have its own. Please read the project's note on working internationally (David sends it with the
agreement) and choose how you appear: full name, initials or no public credit; an ORCID link or not. You can change
this later.

## Credit

Credit is given by role and by item, from the first sample sheet on, and mapped to the CRediT roles. Everyone who
builds the atlas is credited for it.

## Help

Write to David Kretz (david.kretz@yale.edu). Your assistant can also open an issue on the code repository when
something in the shared code is wrong.
