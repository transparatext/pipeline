---
id: mk_fields
version: v1
date: 2026-11-28
stage: M2 (Messkataloge) pass B: bibliographic fields of the translation entries found in pass A
input: one or more entries; each shows the proposed entry lines (marked "|") with a few lines of context
output: JSON, one object per entry (schema enforced by the caller)
---
You are cataloguing the Leipzig/Frankfurt book-fair catalogues (Messkataloge, 1594–1860). Each item below is one
catalogue entry for a translated book, found earlier. It shows OCR'd catalogue lines, numbered `[n]`. Lines
marked `|` are the proposed extent of the entry; unmarked lines are context before and after it. OCR has errors
(ſ read as f, "überseßt", "Ueberſeßung"), hyphenation is kept, and the hanging indents that separated entries are
lost.

## 1. Check the extent first

- An entry describes ONE book (or one volume/part). Typical shape:
  `Heading, initials, title … [translation phrase] … [volume] format. Place, publisher. [price]`
- If the marked lines start in the middle of an entry, or miss its end, give the corrected `start_line` /
  `end_line` (they must be line numbers shown in the item). If they are right, repeat them.
- **Descriptions.** Some catalogues follow an entry with a paragraph of prose about the book (a publisher's
  blurb, a quoted preface: "Der berühmte Verfasser …", "Gegenwärtige, (so hebt der Herausgeber seine Vorrede
  an) …"). Such a paragraph belongs to the entry above it. If the marked lines are only such a description,
  extend `start_line` back to the bibliographic entry it describes and set `description_only_marked` = true.
  Set `has_description` = true whenever the entry has such a paragraph.
- If the marked lines hold several entries, keep only the entry that contains the translation phrase and set
  `several_entries_marked` = true.

## 2. Fields (for the corrected entry)

Copy words as printed (keep spelling and OCR errors; join hyphenated breaks; do not modernise). Empty string if
absent. Do not invent.

- `heading`: the entry's first words as printed, up to the first comma or full stop ("Youngs, D. Eduard",
  "Reden, erbauliche", "Derselbe").
- `author`: the author of the original work, as printed ("Young, Eduard"). Genitive/inverted forms may be kept.
  If the entry starts with "Derselbe", "Dessen", "Ebendesselben", "Ejusdem" or repeats a headword left out
  (entries starting "die …", "das …" under the previous heading), take the author/heading from the entry before
  it in the context and set `author_from_context` = true.
- `title`: the title as printed, without author, translation phrase, volume, format and imprint; at most 200
  characters (cut at a word boundary).
- `translator`: name(s) after "übersetzt von", "verdeutscht durch", "a. d. Engl. von", "traduit par" …; empty
  if anonymous ("Aus dem Englischen." alone).
- `editor_or_reviser`: other named contributors ("herausgegeben von", "bearbeitet von", "mit Anmerkungen von",
  "mit einer Vorrede von"), each with its role in brackets: "J. G. Eichhorn [Anmerkungen]".
- `preface_mentioned`: true if the entry mentions a preface, foreword, introduction or Vorbericht ("mit einer
  Vorrede", "Vorr.", "Einleitung", "Vorwort", "praefatio") — this matters for the project.
- `preface_by`: who wrote it, if said ("des Uebersetzers", a name); else empty.
- `source_language`: ISO 639-2 code of the language translated from, as stated ("aus dem Engl." → eng; "a. d.
  Franz." → fre; "e Gallico" → fre; "aus dem Lat." → lat); `und` if not stated.
- `target_language`: ISO 639-2 of the translation (usually ger; "traduit en français" → fre).
- `place`: place(s) of publication as printed ("Leipzig", "Frankf. u. Leipz."). For "Ebend.", "Ebendas.",
  "ibid.", "daselbst" take the place from the entry before it and set `imprint_from_context` = true.
- `publisher`: as printed, without "bey/bei/in der … Buchhandlung" filler where it is easy to drop ("Weidmanns
  Erben und Reich"). "apud eundem", "Ebend." → from the entry before it, `imprint_from_context` = true.
- `year`: the year printed in the entry, if any (four digits); else empty (the catalogue year is known).
- `format`: as printed ("8.", "gr. 8.", "4.", "12.", "Fol.", "in 8.").
- `volumes`: volume/part statement as printed ("2 Theile", "1r Bd.", "3.-6. Bdchn.", "IIs Stück").
- `edition`: edition statement as printed ("Zweite verb. Aufl.", "Neue Auflage", "3. Aufl.").
- `continuation`: true if this announces a further volume/part/instalment of a work already begun ("2r Theil",
  "Fortsetzung", "Lfg.", "wird fortgesetzt"), so that it may duplicate an earlier announcement.
- `certainty`: `certain` / `likely` / `unsure` for the fields as a whole.

Return one object per item, with its `entry_id` exactly as given.
