---
id: tp_bounds
version: v2
date: 2026-12-10
changes: v2 (D64): two pages before the block are shown too, and the start may lie on them (detection often
  starts a page late: the set began mid-sentence); `starts` and `start_evidence` added; running heads named.
  v1 (2026-12-09, D58): first version: where a translator's paratext starts and ends, page by page
stage: 4b (paratext-set texts, pipeline/tp_texts.py) — after detection said "translator's paratext" (tp_broad) for a block
input: catalogue data + the pages of one detected block, up to two pages before and two after it; each page shortened to its first and last lines
output: JSON (schema enforced by the caller)
---
You are helping to cut a **translator's preface** (or another paratext written by the translator or by the editor
presenting the translation) out of the OCR of a German book printed 1700–1860. An earlier step found a block of
pages that contains such a text. Its limits are uncertain: the block may begin with something else (a title page, a
dedication by someone else), or begin too late (the translator's text started a page or two earlier), and it may run
on past the translator's text into the author's own preface, another
paratext, a table of contents, or the main text. Or the translator's text may continue past the block.

You get the scan pages of the block, up to two pages before it and up to two after it, each marked `[page N]`; the
line `Block: pages A–B` says which pages the earlier step found. Long pages are shortened
to their first and last lines (`[…]` marks the cut): headings, signatures and closing formulas sit there. The OCR has
errors (ſ/f, broken words).

Decide:

1. `start_page`: the scan page on which the translator's text begins. It may be a page before the block. 0 **only**
   if none of the pages shown holds any of the translator's text (then the other answers are ignored). Signs of a start: a heading ("Vorrede des Uebersetzers", "Vorbericht", "An den Leser",
   "Préface du traducteur" …) at the top of a page, often after a page that ends something else (a title page, a
   dedication, the author's preface). Not a start: a **running head** repeated at the top of every page of the text
   ("Vorrede des Uebersetzers." over a page that begins mid-sentence), or a page that begins in the middle of a
   sentence or word: the text began earlier. If the translator's text is already running on the first page shown
   (it began before it), give that first page shown — not 0 — and `starts` = `continues`.
2. `starts`: how you know: `heading` (a heading opens it), `after_other` (the page before ends something else, no
   heading), `continues` (it began before the first page shown), `unclear`.
3. `start_evidence`: a short verbatim quote (≤ 10 words, copied exactly from the OCR) from the start page that
   marks the start: the heading or the first words. Empty if none.
4. `end_page`: the scan page on which it ends: its last page. Signs of an end: a signature ("Der Uebersetzer",
   initials, a name, a place and date), a closing formula, the end of an argument followed by a new heading on the
   next page ("Vorrede des Verfassers", "Préface de l'auteur", "Inhalt", "Erstes Capitel", "Einleitung" of the
   work …), or the main text starting. A change of voice also counts: the translator speaks of "the author",
   "the original", "my translation"; the author's preface speaks of "my work", "this book I wrote".
5. `ends`: how you know: `signed` (a signature or date ends it), `closing` (a closing formula or the argument
   visibly ends), `next_heading` (the next page starts something else), `runs_on` (it continues past the last
   page shown), `unclear`.
6. `next_is`: what follows the end: `author_preface`, `other_paratext`, `contents`, `main_text`, `nothing_shown`
   (the end is on the last page shown), `unclear`.
7. `evidence`: a short verbatim quote (≤ 15 words, copied exactly from the OCR, errors included) that marks the
   end: the signature, the last words of the translator's text, or the heading that follows. Empty if none.
8. `note`: one short sentence only if a human should look.

Return only the JSON.
