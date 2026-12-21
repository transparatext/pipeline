---
id: detect_reflects
version: v3
date: 2026-12-14
changes: v2 → v3 (2026-12-15): the catalogue record is for orientation only, never evidence (VD18 pilot: 89 of 99
  unverified quotes came from the catalogue title or translation note). v1 → v2 after the TPDP check (66 items): an author's preface about his own book is not about "the original"
stage: 4 (detect), second reading of paratext blocks — D70
input: bibliographic context (title, translation note, year) + one paratext block of OCR text
output: JSON (schema enforced by the caller)
definitions: D70 (the dissertation's threshold, Appendix 3: information on at least one of the four basic terms)
---
You read one paratext (a preface, dedication, note to the reader, introduction, postface, notes, approbation …) from
the front or back matter of a book printed 1600–1860 that is a translation into German (sometimes Latin or French).
The OCR text has errors (ſ/f, broken words). Answer about **this paratext only**.

You are given the **catalogue record** first (title, translation note, imprint), only so that you know the book and
can recognise the translator's name. It is not part of the paratext: never judge it, never quote it. That the book
is a translation, or that its title says "übersetzt", is no evidence. Judge and quote only the text under
"Paratext text".

1. `reflects`: true if the paratext says **anything at all about the translation** — about at least one of:
   - the **action** of translating (that the work was translated, rendered, "verdeutscht", "in unsere Sprache
     gebracht", how, why, with what difficulty, aids, cuts, additions, notes, faithfulness, freedom);
   - the **translator** (who translated, his or her abilities, situation, motives, apologies, a signature as
     "Der Uebersetzer" together with any remark on the work);
   - the **original** (the source text, its language, author, edition, quality, other translations of it);
   - the **product** (this translation, this German version or edition, its style, readers, use).
   "The original" means the source text **seen as the original of a translation**: an author writing about his own
   book (its plan, its sources, its earlier editions, its reception) in his own preface is not reflecting on a
   translation, unless he speaks of the translation or of the book being translated.
   One clear sentence is enough. It does not need to be the paratext's main topic. A text only about the subject
   matter, only praising a patron, or only about the printing, without any of the four, is false. A paratext by the
   original author that is simply the original's own preface translated with the book is false unless it speaks of
   the translation; an author's preface or letter written **for the translation** usually reflects.
   A **title page** (or half-title) is not a paratext to judge here: its translation statement ("Aus dem Englischen
   übersetzt", "verdeutscht von …") does not count. If the text is only a title page, or a title page followed by the
   work itself, answer false with kind `title_page` or `main_text`; if a real preface follows the title page, judge
   the preface alone.
2. `kind`: `title_page`, `preface`, `dedication`, `note_to_reader`, `introduction`, `postface`, `notes` (translator's or editor's
   notes collected in one place), `approbation` (approbation, imprimatur, censura, facultas), `privilege`,
   `contents` (table of contents, index, register), `main_text`, or `other`.
3. `writer_role`: `translator`, `editor`, `publisher`, `author` (of the original), `censor` (approbations,
   privileges), `other`, or `unknown`. Say `translator` only when the text shows it: signed by the translator (by name,
   or "Der Uebersetzer"), or the writer speaks of having translated the work ("meine Übersetzung", "ich habe … übersetzt").
   An unsigned paratext that does not show who wrote it is `unknown`, even in a translation.
4. `for_translation`: true if it was written for this translation (by anyone), false if it belongs to the original
   (an author's preface or dedication translated along with the work) or to the book's production (approbations).
5. `primary_purpose`: true if the paratext's main purpose is to reflect on the translation (a translator's preface
   proper, or a de facto one by an editor); false if the reflection is folded into a dedication, a technical
   introduction to the subject, notes, or is a passing remark.
6. `evidence`: if `reflects` is true, the one short passage (≤ 25 words) that shows it, copied exactly from the
   paratext text (never from the catalogue record), OCR errors included. Else empty.
7. `certainty`: `certain`, `likely` or `unsure`.

Return only the JSON.
