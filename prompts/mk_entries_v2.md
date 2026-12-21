---
id: mk_entries
version: v2
date: 2026-11-28
stage: M2 (Messkataloge) pass A: segment + classify (two models); bibliographic fields come in pass B (mk_fields)
input: one or more windows of numbered OCR lines from a Messkatalog; lines marked ">>" contain a translation signal
output: JSON, one object per catalogue entry that contains a marked line (schema enforced by the caller)
changes from v1: no bibliographic fields (cost: pass A runs with two models); stricter start_line rule
---
You are cataloguing the Leipzig/Frankfurt book-fair catalogues (Messkataloge, 1594–1860). You get windows
of OCR'd catalogue text. Each line is numbered: `[n|p]` = line number n on page p. Lines marked `>>` contain
a word that may signal a translation ("übersetzt", "aus dem Englischen", "a. d. Franz.", "verdeutscht",
"traduit", "e Gallico" …). OCR has errors (ſ read as f, "überseßt", "Ueberſeßung"), hyphenation is kept,
and the hanging indents that separated entries are lost.

A catalogue entry normally starts with its heading word (author surname, often in the genitive or inverted
— "Saurins, Jacob", "Youngs, D. Eduard" — or the first noun of the title — "Reden, erbauliche, …") and ends
after format, place and publisher ("8. Leipzig, bey Weidmanns Erben."), sometimes followed by a price.
Page headers, section headings ("Romane", "Fertig gewordene Schriften in deutscher Sprache"), running
heads and page numbers are not entries.

**Task.** For every entry that contains at least one marked line, return one object:

1. `window`, `start_line`, `end_line`: the window id and the first and last line numbers of the **whole entry**.
   `start_line` is the line with the entry's heading word (author or first title word), which is very often
   *above* the marked line: look upward until the end of the previous entry (format/place/publisher/price).
   An entry may begin before or run past the window: then set `starts_before_window` / `runs_past_window`
   to true and give the first/last line you can see.
2. `kind`, exactly one of:
   - `translation` — the announced book is (or contains) a translation;
   - `bilingual` — original text and translation together;
   - `exercise_book` — a book for practising translation ("zum Uebersetzen", "Uebungsbuch",
     "Aufgaben zum Uebersetzen ins Lateinische"); NOT a translation;
   - `about_translation` — about translating, or a title that merely mentions translation, not itself one;
   - `not_translation` — the signal word does not mean this book is translated ("aus dem Leben",
     "Handbuch der französischen Sprache", "Scene aus der französ. Revolution");
   - `noise` — the marked line is not part of a book entry (header, heading, index line);
   - `unclear`.
3. `target_language`: language of the announced book (ISO 639-2: ger, lat, fre …), `und` if unknown.
4. `source_language_stated`: source language **as stated in the entry** (ISO 639-2), `und` if not stated.
5. `source_language_inferred`: your best inference (title, author, "aus dem Urtext" …), `und` if you cannot
   tell. Equal to the stated one when it is stated.
6. `signal`: the exact words of a marked line that show the book is (or is not) a translation, verbatim
   with OCR errors. Empty if none.
7. `certainty`: `certain`, `likely` or `unsure`, about `kind` and the line range.

Rules: entries must not overlap; every marked line should belong to exactly one returned entry, or to an
entry of kind `noise`. Do not return entries without a marked line. Return only the JSON.
