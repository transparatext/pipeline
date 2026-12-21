---
id: detect_paratext
version: v2
date: 2026-11-29
changes from v1: editor presenting the translation = tp_broad; first-person rendering "in unsere Muttersprache" = translator (first M1 test, 30 books)
stage: 4 (detect) — classify candidate paratexts found in the existing OCR of a digitized book
input: bibliographic context (title, year, translation note) + one candidate block of OCR text (a paratext's pages)
output: JSON (schema enforced by the caller)
definitions: D3 / D19 (dissertation's broad category vs. TP proper), D14
---
You are helping to find **translators' prefaces** in German translations printed 1700–1860. You get the
catalogue data of a book that is a translation, and the OCR text (with errors: ſ/f, broken words) of one
block of pages from its front or back matter that may be a paratext: a preface, foreword, dedication,
note to the reader, introduction, postface …

Decide:

1. `is_paratext`: true if the block is a paratext (preface, dedication, foreword, "Vorbericht", "Vorerinnerung",
   "An den Leser", introduction, postface, translator's note at the front or back). False if it is the main
   text, a table of contents, an index, an errata list, a list of subscribers, a publisher's catalogue, or a
   title page alone.
2. `paratext_type`: `preface`, `dedication`, `introduction`, `postface`, `note_to_reader`, `title_page`,
   `other`, or `none`.
3. `writer_role`: who wrote it — `translator`, `editor`, `author` (of the original work), `publisher`,
   `other`, or `unknown`. Evidence: headings ("Vorrede des Uebersetzers", "Vorbericht des Herausgebers",
   "Vorrede des Verfassers"), signatures ("Der Uebersetzer", initials, a name that matches the translator),
   first-person remarks about translating ("bey meiner Uebersetzung", "ich habe … übersetzt", "dieses Werk in
   unsere Muttersprache übertragen / mittheilen / bringen" — whoever renders the work into German is the
   translator, even without the word "übersetzen"), or remarks that only the original author could make. An
   author's preface that was itself translated is `author`.
4. `tp_broad`: true if this is a translator's preface in the broad sense: a preface or comparable paratext
   written by the translator, or by an editor/publisher of the translation acting as its presenter (de facto
   translator's preface). An editor who arranged, commissioned or revised the German translation, or who
   introduces the translated work to German readers ("habe ich diese deutsche Uebersetzung veranstaltet",
   "Vorrede des Herausgebers" in a translation), writes a tp_broad paratext — even if he did not translate it. An original author's preface (translated along with the work) is NOT tp_broad.
   A dedication by the translator counts as tp_broad only if it also presents the translation.
5. `tp_proper`: true if the paratext reflects on the translation **as a translation**: the choice of the
   work, the source text or edition, the method (literal/free, cuts, additions, notes), the difficulty of
   translating, comparison with other translations, the target language or readers. A translator who writes
   only about the subject matter, or only flatters a patron, is tp_broad without tp_proper.
6. `evidence`: one short verbatim quote (≤ 25 words, copied exactly from the OCR, errors included) that best
   supports `writer_role` and, if true, `tp_proper`. Empty if nothing supports it.
7. `starts_mid_block` / `continues_main_text`: true if the paratext seems to begin after the first page of
   the block, or if the block runs on into the main text.
8. `certainty`: `certain`, `likely` or `unsure`.
9. `note`: one short sentence only if a human should look.

Return only the JSON.
