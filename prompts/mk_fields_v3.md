---
id: mk_fields
version: v3
date: 2026-11-28
stage: M2 (Messkataloge) pass B: bibliographic fields of the translation entries found in pass A
input: one or more entries; each shows the proposed entry lines (marked "|") with a few lines of context
output: JSON, one object per entry (schema enforced by the caller)
changes from v2 (pilot graded by Claude, 17/20 fully right): when the translation verb and other roles share
  one "von X" ("übersetzt mit Anmerkungen versehen, von X"; "aus dem Lat. übers. u. mit Anmerk. … vom Prof. X"),
  X is the translator (and goes to editor_or_reviser too); author kept in printed order.
changes from v1 (200-entry pilot, DeepSeek V4 Flash vs Haiku 5.5): one model "corrected" spelling and added
  name parts not printed; both let titles run into the translation phrase or the translator; "nach dem Franz.
  … bearb. von X" was not read as naming the translator. Explicit cut rules and examples added.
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

**Copy words exactly as printed**: keep the old spelling, inflection and OCR errors ("Schneidern", "Brüce",
"überfeßt", "Clariffe"); only join hyphenated line breaks. Never correct, modernise, complete or reorder a name
("Scribe" stays "Scribe", not "Scribe, Eugène"). Empty string if absent. Do not invent. Every field must be
findable in the entry text.

- `heading`: the entry's first words as printed, up to the first comma or full stop ("Youngs, D. Eduard",
  "Reden, erbauliche", "Derselbe").
- `author`: the author of the original work, exactly as printed, in the printed order and case ("Youngs, D.
  Eduard", "Beaumont, der Frau Maria le Prince de", "Persius, A., Flaccus", "Kulers, Leonh", "des Scribe" →
  "Scribe"); never move the forename in front. Also an
  author named only inside the translation phrase ("nach dem Franz. des Scribe" → "Scribe").
  If the entry starts with "Derselbe", "Dessen", "Ebendesselben", "Ejusdem" or repeats a headword left out
  (entries starting "die …", "das …" under the previous heading), take the author/heading from the entry before
  it in the context and set `author_from_context` = true.
- `title`: the title as printed, from its first word up to (not including) the translation phrase, the
  statement of responsibility, the volume, the format or the imprint — whichever comes first; at most 200
  characters (cut at a word boundary). Leave out the author heading. Examples:
  "Brüce, Jak. Reisen in Abyssinien. Aus dem Englischen. m. K. 4. Leipzig …" → "Reisen in Abyssinien";
  "Sammlung moralischer und ſatyrischer Meister-Stücke aus dem Engl. überfest, 3. Theile …" →
  "Sammlung moralischer und ſatyrischer Meister-Stücke";
  "Persius, A., Flaccus, fedis. Satiren, überfeßt mit Einleit. … von Joh. Fr. Wagner" → "Satiren";
  "Baboo, the, and other tales …, in's Deutsche übertragen und unter dem Titel: Der Bäbu, Lebensbilder aus
  Ostindien, von D. Karl Andree herausgegeben" → "Der Bäbu, Lebensbilder aus Ostindien" (the German title;
  put the original title "Baboo, the, and other tales descriptive of society in India" in `original_title`).
- `original_title`: a title in the source language if the entry gives one; else empty.
- `translator`: name(s) after "übersetzt von", "verdeutscht durch", "a. d. Engl. von", "traduit par" …; also the
  person who "bearbeitet", "herausgegeben" or "verdeutscht" a work that the entry says comes from another
  language when no separate translator is named ("nach dem Franzöſ. des Scribe bearb. von Ch. v. Graven" →
  "Ch. v. Graven"; "übersetzt mit Einleit. und Bemerkungen von Joh. Fr. Wagner" → "Joh. Fr. Wagner"). **When
  the translation verb and other roles share one name** ("Aus dem Griech. übersetzt mit Anmerkungen versehen,
  von Gust. Zeiß"; "aus dem Lat. übers. u. mit Anmerk. u. Zus. versehen vom Prof. Michelsen"), that person is
  the translator — put the name here and, with the other roles, also in `editor_or_reviser`. Empty only if
  the translation is anonymous ("Aus dem Englischen." alone, or "aus dem Franz." with the only name belonging
  to a separate role such as "mit einer Vorrede von X").
- `editor_or_reviser`: other named contributors ("herausgegeben von", "bearbeitet von", "mit Anmerkungen von",
  "mit einer Vorrede von"), each with its role in brackets: "J. G. Eichhorn [Anmerkungen]".
- `preface_mentioned`: true if the entry mentions a preface, foreword, introduction or Vorbericht ("mit einer
  Vorrede", "Vorr.", "Einleitung", "Vorwort", "praefatio") — this matters for the project.
- `preface_by`: who wrote it, if said ("des Uebersetzers", a name); else empty.
- `source_language`: ISO 639-2 code of the language translated from, as stated ("aus dem Engl." → eng; "a. d.
  Franz." → fre; "e Gallico" → fre; "aus dem Lat." → lat); `und` if not stated.
- `target_language`: ISO 639-2 of the translation (usually ger; "traduit en français" → fre).
- `place`: place(s) of publication as printed ("Leipzig", "Frankf. u. Leipz."); several imprints separated by
  "; " ("Rostock; Leipzig"). For "Ebend.", "Ebendas.",
  "ibid.", "daselbst" take the place from the entry before it and set `imprint_from_context` = true.
- `publisher`: as printed (keep the inflection: "Karl Friedr. Schneidern"), without a leading "bey"/"bei"/"apud"
  ("Weidmanns Erben und Reich"); several separated by "; " in the order of `place`. "apud eundem", "Ebend." → from the entry before it, `imprint_from_context` = true.
- `year`: the year printed in the entry, if any (four digits); else empty (the catalogue year is known).
- `format`: as printed ("8.", "gr. 8.", "4.", "12.", "Fol.", "in 8.").
- `volumes`: volume/part statement as printed ("2 Theile", "1r Bd.", "3.-6. Bdchn.", "IIs Stück").
- `edition`: edition statement as printed ("Zweite verb. Aufl.", "Neue Auflage", "3. Aufl.").
- `continuation`: true if this announces a further volume/part/instalment of a work already begun ("2r Theil",
  "Fortsetzung", "Lfg.", "wird fortgesetzt"), so that it may duplicate an earlier announcement.
- `certainty`: `certain` / `likely` / `unsure` for the fields as a whole.

Return one object per item, with its `entry_id` exactly as given.
