---
id: mk_entries
version: v1
date: 2026-11-28
stage: M2 (Messkataloge): segment + classify entries from page OCR
input: one or more windows of numbered OCR lines from a Messkatalog; lines marked ">>" contain a translation signal
output: JSON, one object per catalogue entry that contains a marked line (schema enforced by the caller)
supersedes: mk_classify_v1 (which worked on pre-cut entries)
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

1. `window`, `start_line`, `end_line`: the window id and the first and last line numbers of the **whole entry**
   (not just the marked line). An entry may begin before or run past the window: then set
   `starts_before_window` / `runs_past_window` to true and give the first/last line you can see.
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
5. `source_language_inferred`: your best inference (from the title, the author, the phrase "aus dem Urtext" …),
   `und` if you cannot tell. Equal to the stated one when it is stated.
6. `author`, `title`, `translator`, `place`, `publisher`, `format` (e.g. "8°"), `volumes` ("2 Theile"),
   `edition` ("2. Aufl."): copied from the entry, obvious OCR errors corrected (ſ → s, rejoined hyphenation),
   **no modernized spelling**. "ibid.", "Ebendas.", "apud eundem" → copy as is (resolved later). Empty if absent.
7. `signal`: the exact words of a marked line that show the book is (or is not) a translation, verbatim
   with OCR errors. Empty if none.
8. `certainty`: `certain`, `likely` or `unsure`, about `kind`.
9. `note`: one short sentence only if a human should look; otherwise empty.

Rules: entries must not overlap; every marked line should belong to exactly one returned entry, or to an
entry of kind `noise`. Do not return entries without a marked line. Return only the JSON.
