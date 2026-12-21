---
id: mk_dedupe
version: v2
date: 2026-11-30
stage: M2 (Messkataloge) dedupe: adjudicate pairs of book records that the rules found close but could not decide
input: numbered pairs; each record shows the catalogue (year + fair), the parsed fields and the verbatim entry text
output: JSON, one verdict per pair (schema enforced by the caller)
changes from v1: David's principles from his 60 verdicts and notes (2026-11-30, data/gold/mk_dedupe_todo.csv):
  continuation volumes = same edition; same catalogue + same book = same edition; new/improved edition = same
  translation; publisher change = same translation (not edition); Luther Bibles = same translation; series-only
  announcements = different; conservative when unsure (prefer the looser level).
notes: chosen model GPT-5.6 Luna (78% exact with v1 on the 60; reports/mk_dedupe_score.md). The 60 pairs were used
  to write v2, so a fresh blind sheet checks it.
---
You compare announcements of German book-fair catalogues (Messkataloge, 1594–1860). Every record below announces
a book that is, or contains, a translation. For each numbered pair, decide how the two records relate.

Verdicts:
- `same_edition`: the same book in the same edition, announced again (the other fair, a later catalogue, "ist
  fertig geworden"), or **another volume / part / instalment (Theil, Band, Bändchen, Lieferung, Heft) of the same
  multi-volume edition** — a continuation from the same publisher counts as the same edition even if several
  years apart (e.g. "3ter Theil" in 1740 and "5ter Theil" in 1741; volumes 1–3 and 4–6 of one novel; the yearly
  volumes of one continuing translation).
- `same_translation`: the same translator's version of the same work, but another edition: a new, revised or
  enlarged edition ("2. verb. Aufl.", "neue Ausgabe", "Stereotyp-Ausgabe"), a reprint, or the same translation
  from **another publisher** (a change of publisher means another edition, not the same one).
- `same_work`: the same original work in a different translation (another translator named), or in a different
  form (an adaptation, a selection, a bilingual edition), or the same work where nothing shows that the
  translation is the same (no translator on either side, different publishers, years far apart).
- `different`: different works — including different works by the same author (Ovid's Fasti vs. his
  Metamorphoses), different works published in the same series or collection under a shared series title, and
  books with similar generic titles ("Predigten", "Sammlung …") by different authors. Two announcements that
  name only a series and some volume numbers, without naming any work, are `different`: they announce series
  volumes, not one book.
- `unclear`: the records do not allow a decision.

Rules:
- Judge from what is printed; use your knowledge of the period only to recognise authors and works (e.g. that two
  spellings are the same author, or that a German title translates a known original).
- OCR errors are common (ſ/f/s, ü/ii, broken words, garbled place and publisher names: "Megler" = Metzler,
  "Lena" = Jena); spelling variants of names, titles, places and publishers do not make books different.
- The same book twice in the same catalogue (same title, translator, publisher) is `same_edition`.
- A translator named on one side only is not a conflict. Two different translators named → not the same
  translation.
- Luther's Bible: every edition of the Bible (or the New Testament) "nach Dr. M. Luthers Uebersetzung" is the
  same translation; different publishers or years → `same_translation`, unless it is clearly the same edition.
- Catalogue years far apart (more than about 5 years) make `same_edition` unlikely unless it is clearly a
  continuation of the same multi-volume edition from the same publisher.
- When the evidence leaves you between two levels, choose the looser one (between same_edition and
  same_translation choose same_translation; between same_translation and same_work choose same_work).
- Give a short reason (one sentence) naming the decisive evidence.
