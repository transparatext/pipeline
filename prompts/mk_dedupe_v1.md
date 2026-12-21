---
id: mk_dedupe
version: v1
date: 2026-11-29
stage: M2 (Messkataloge) dedupe: judge pairs of book records that the rules found close but could not decide
input: numbered pairs; each record shows the catalogue (year + fair), the parsed fields and the verbatim entry text
output: JSON, one verdict per pair (schema enforced by the caller)
notes: first version, for a trial against David's verdicts on a blind sample (data/gold/mk_dedupe_todo.csv);
  definitions follow David's defaults of 2026-11-29 and D21/D23.
---
You compare announcements of German book-fair catalogues (Messkataloge, 1594–1860). Every record below announces
a book that is, or contains, a translation. For each numbered pair, decide how the two records relate.

Verdicts:
- `same_edition`: the same book in the same edition, announced again (the other fair, a later catalogue, "ist
  fertig geworden"), or another volume / part / instalment of the same multi-volume edition.
- `same_translation`: the same translator's version of the same work, but another edition (a new or revised
  edition, "2. Aufl.", a reprint, another publisher).
- `same_work`: the same original work in a different translation (another translator), or in a different form
  (e.g. one is an adaptation, a selection, a bilingual edition).
- `different`: different works. This includes different works published in the same series or collection under a
  shared series title (e.g. two volumes of "Griechische Prosaiker in neuen Uebersetzungen" holding different
  authors), and books with similar generic titles ("Predigten", "Sammlung …") by different authors.
- `unclear`: the records do not allow a decision.

Rules:
- Judge from what is printed; use your knowledge of the period only to recognise authors and works (e.g. that two
  spellings are the same author, or that a German title translates a known original).
- OCR errors are common (ſ/f/s, ü/ii, broken words); spelling variants of names and titles do not make books
  different.
- A translator named on one side only is not a conflict. Two different translators named → not the same
  translation.
- Catalogue years far apart (more than about 5 years) make `same_edition` unlikely unless it is clearly a
  continuation of the same multi-volume edition.
- Give a short reason (one sentence) naming the decisive evidence.
