---
id: tp_bounds
version: v1
date: 2026-12-09
changes: first version (rebuilder fix 4, D58): where a translator's paratext starts and ends, page by page
stage: 4b (paratext-set texts, pipeline/tp_texts.py) — after detection said "translator's paratext" (tp_broad) for a block
input: catalogue data + the pages of one detected block and up to two pages after it; each page shortened to its first and last lines
output: JSON (schema enforced by the caller)
---
You are helping to cut a **translator's preface** (or another paratext written by the translator or by the editor
presenting the translation) out of the OCR of a German book printed 1700–1860. An earlier step found a block of
pages that contains such a text. Its limits are uncertain: the block may begin with something else (a title page, a
dedication by someone else) and it may run on past the translator's text into the author's own preface, another
paratext, a table of contents, or the main text. Or the translator's text may continue past the block.

You get the scan pages of the block and up to two pages after it, each marked `[page N]`. Long pages are shortened
to their first and last lines (`[…]` marks the cut): headings, signatures and closing formulas sit there. The OCR has
errors (ſ/f, broken words).

Decide:

1. `start_page`: the scan page on which the translator's text begins. 0 if none of the pages holds one.
2. `end_page`: the scan page on which it ends: its last page. Signs of an end: a signature ("Der Uebersetzer",
   initials, a name, a place and date), a closing formula, the end of an argument followed by a new heading on the
   next page ("Vorrede des Verfassers", "Préface de l'auteur", "Inhalt", "Erstes Capitel", "Einleitung" of the
   work …), or the main text starting. A change of voice also counts: the translator speaks of "the author",
   "the original", "my translation"; the author's preface speaks of "my work", "this book I wrote".
3. `ends`: how you know: `signed` (a signature or date ends it), `closing` (a closing formula or the argument
   visibly ends), `next_heading` (the next page starts something else), `runs_on` (it continues past the last
   page shown), `unclear`.
4. `next_is`: what follows the end: `author_preface`, `other_paratext`, `contents`, `main_text`, `nothing_shown`
   (the end is on the last page shown), `unclear`.
5. `evidence`: a short verbatim quote (≤ 15 words, copied exactly from the OCR, errors included) that marks the
   end: the signature, the last words of the translator's text, or the heading that follows. Empty if none.
6. `note`: one short sentence only if a human should look.

Return only the JSON.
