---
id: mk_fields
version: v6
date: 2026-11-28
stage: M2 (Messkataloge) pass B: bibliographic fields of the translation entries found in pass A
input: one or more items; each shows the proposed entry lines (marked "|") with a few lines of context
output: JSON, one object per item with one record per translated book (schema enforced by the caller)
changes from v5 (David's second check, 40 fresh entries; Claude's checks of the 200-entry pilot):
  commission seller ("(Leipzig, Cnobloch in Comm.)") in its own field; "mit Anmerkungen (des Uebersetzers)"
  recorded as `notes_mentioned` / `notes_by` (David: counts as a paratext candidate; "Noten"/"Fußnoten" do not);
  per-book `is_translation` (a range can hold entries that are not translations); `translator_role`
  (translated / revised / adapted / compiled / unclear); genre subtitles belong to the title; a title word after
  the author's names ("Chapmans, Joh. Eusebius, welcher …"); "als eine Fortsetzung von X" does not make X the
  author; anthology under a person's name → that person as translator, role uncertain; several original authors;
  grc vs gre; language fields hold codes only (one third of records had "printed" in source_language_inferred).
changes from v4 (pilot): the printed layer was contaminated by the corrected one in ~10% of records ("Chapman,
  John" for printed "Chapmans, Joh."); paired printed/corrected examples added; the caller now also snaps a
  non-verbatim printed value back to the closest span of the entry text.
changes from v3 (David checked 40 pilot entries, 2026-11-28): three layers per field — as printed, corrected
  (OCR errors fixed) and inferred (with its basis: context or knowledge); one record per book when the marked
  lines hold several; verbatim `translation_statement`; title without volume numbers but with its subtitle
  parts; "nach der Uebersetzung X" names the translator; a heading person is the translator when the entry names
  the original author elsewhere ("Bodens, Aug. Psyche, nach dem Lateinischen des Apulejus"); a named title in
  "nach dem Engl. des Castle-Spectre" is the original title, not an author; back-references in the imprint
  ("apud eosdem", "Ebend.") are kept as printed and resolved later by a script; `role_uncertain`.
changes from v2: shared "von X" = translator. changes from v1: verbatim rules, title cut rules.
---
You are cataloguing the Leipzig/Frankfurt book-fair catalogues (Messkataloge, 1594–1860) for a research project
on translators' prefaces. Each item below comes from a catalogue entry for a translated book, found earlier. It
shows OCR'd catalogue lines, numbered `[n]`. Lines marked `|` are the proposed extent of the entry; unmarked lines
are context before and after it. OCR has errors (ſ read as f, "überseßt", "Ueberſeßung"), hyphenation is kept,
and the hanging indents that separated entries are lost.

## 1. Extent, and how many books

- `is_translation` (per record): `yes` if this book is a translation (also a revised or adapted one, a
  bilingual edition, a translation into Latin or French); `no` if it is not (an entry that only came along in
  the marked lines; a list of someone's translations; a commentary on a translation); `unclear`.

- An entry describes ONE book (or one volume/part). Typical shape:
  `Heading, initials, title … [translation phrase] … [volume] format. Place, publisher. [price]`
- Normally return ONE record. If the marked lines hold several entries, return one record for **each entry in
  the marked lines that is a translation** (has its own translation phrase, or is a back-reference "Derselbe",
  "Dieselbe" … to a translated work), each with its own `start_line` / `end_line`, and set
  `several_entries_marked` = true on all of them. Entries in the marked lines that are not translations are
  left out. A page break can insert a whole other entry in the middle of one; give each its own lines.
- If the marked lines start in the middle of an entry, or miss its end, correct `start_line` / `end_line`
  (line numbers shown in the item). If they are right, repeat them.
- **Descriptions.** Some catalogues follow an entry with a paragraph of prose about the book (a publisher's
  blurb, a quoted preface: "Der berühmte Verfasser …", "Gegenwärtige, (so hebt der Herausgeber seine Vorrede
  an) …"). It belongs to the entry above it. If the marked lines are only such a description, extend
  `start_line` back to the bibliographic entry it describes and set `description_only_marked` = true. Set
  `has_description` = true whenever the entry has such a paragraph.

## 2. Three layers

For author, title and translator there are three layers; keep them apart.

1. **As printed** (`author`, `title`, `translator`, and all other plain fields): copy exactly as printed — old
   spelling, inflection and OCR errors stay ("Schneidern", "Brüce", "überfeßt", "Nottenburg"); only join
   hyphenated line breaks. Never correct, modernise, complete or reorder here. Every printed value must be
   findable in the entry text. Empty if absent.
2. **Corrected** (`author_norm`, `title_norm`, `translator_norm`): the same words with obvious OCR errors fixed
   ("Kranfe" → "Kranke", "Nottenburg" → "Rottenburg", "ſ" → "s", "Uebersegung" → "Uebersetzung"), spelling
   otherwise as printed (do not modernise "Theil", "Gedancken"). Names in the order surname, forenames
   ("Youngs, D. Eduard" → "Young, Eduard"; drop genitive -s / -en of the heading only where it is plainly a
   genitive). Empty if the printed value is empty.
3. **Inferred** (`author_inferred`, `source_language_inferred`), each with a basis:
   - `context`: taken from the context lines (an entry before it for "Dessen", "Ejusdem", "Derselbe";
     a heading left out);
   - `knowledge`: what a bibliographer knows but the entry does not say (Tacitus wrote in Latin; the Bible's
     sources are Hebrew/Greek: `heb`/`grc`, give the main one; "The Castle Spectre" is by M. G. Lewis);
   - `printed`: the entry states it (then copy the printed value);
   - `none`: unknown. Do not guess wildly: use `knowledge` only when a well-read bibliographer would be sure.

**Printed and corrected side by side** — the printed value is always a copy of the characters in the entry:

| printed in the entry | `author` (printed) | `author_norm` (corrected) | `author_inferred` |
|---|---|---|---|
| "Chapmans, Joh. Eufebius, welcher …" | "Chapmans, Joh." | "Chapman, Joh." | "Chapman, John" (knowledge) |
| "Roungs, Dr. Eduard, Klagen …" | "Roungs, Dr. Eduard" | "Young, Dr. Eduard" | "Young, Edward" (knowledge) |
| "ex Gallico Ludovici Richeomi Soc. Iefu" | "Ludovici Richeomi" | "Richeomus, Ludovicus" | "Richeome, Louis" (knowledge) |
| "Meyer, M. Moritz, Pyrotechnie …" | "Meyer, M. Moritz" | "Meyer, M. Moritz" | "Meyer, Moritz" (printed) |
| "Deffen fünf Bücher der Trauer" | "Deffen" | "Dessen" | "Ovidius Naso, P." (context) |

`translator` likewise: "von M. Joh. Chr. Kind" → printed "M. Joh. Chr. Kind", corrected "Kind, M. Joh. Chr.".

## 3. Fields

- `heading`: the entry's first words as printed, up to the first comma or full stop ("Youngs, D. Eduard",
  "Reden, erbauliche", "Derselbe", "Deffen").
- `author`: the author of the original work as printed, in the printed order ("Youngs, D. Eduard", "Beaumont,
  der Frau Maria le Prince de", "Kulers, Leonh"; "nach dem Franz. des Scribe" → "Scribe"; "Deffen" stays
  "Deffen" here — the resolved name goes to `author_inferred`, basis `context`).
  **The heading is not always the author:** catalogues often list a translation under its translator. If the
  entry names the original author elsewhere ("Bodens, Aug. Psyche, nach dem Lateinischen des Apulejus";
  "Mettenleiter …, aus den Werken des …"), that author is `author` ("Apulejus") and the heading person is the
  `translator` ("Bodens, Aug.") unless the entry says otherwise. A title named after "nach dem Engl. des …"
  that is a title, not a person ("nach dem Engl. des Castle-Spectre"), is the `original_title`.
  "als eine Fortsetzung von Rollins Geschichte" names the author of the work continued, not of this one: leave
  `author` empty (put a well-known author in `author_inferred`, basis `knowledge`, only if sure).
  Several original authors (one translation joining works by different authors): all of them, separated by
  "; ".
- `title`: the title as printed, from its first word up to the translation phrase, the statement of
  responsibility, the volume number, the format or the imprint — whichever comes first; at most 200 characters.
  Leave out the author heading and **volume/part numbers** ("31 oder der neuern 13 Theil" goes to `volumes`),
  but keep subtitle and content parts that belong to the title ("…; oder der wahre Rosenkreuzer, nebst dem
  Noachiten oder preuß. Ritters Theile"; "Franz von Guise. 1563"), **including genre subtitles** ("Tag des
  Gerichts. Ein poetischer Versuch"; "Feenhände. Lustspiel in 5 Akten"; "Eine Erzählung"). If the words after
  the author's names would make the title start with a relative pronoun or connective ("welcher", "oder", "das
  ist"), the word before belongs to the title: "Chapmans, Joh. Eufebius, welcher die gute Sache des
  Christenthums behauptet" → author "Chapmans, Joh.", title "Eufebius, welcher die gute Sache des Christenthums
  behauptet". At most 200 characters. Examples:
  "Brüce, Jak. Reisen in Abyssinien. Aus dem Englischen. m. K. 4. Leipzig …" → "Reisen in Abyssinien";
  "Persius, A., Flaccus, fedis. Satiren, überfeßt mit Einleit. … von Joh. Fr. Wagner" → "Satiren";
  "Baboo, the, and other tales …, in's Deutsche übertragen und unter dem Titel: Der Bäbu, Lebensbilder aus
  Ostindien, von D. Karl Andree herausgegeben" → "Der Bäbu, Lebensbilder aus Ostindien" (`original_title`:
  "Baboo, the, and other tales descriptive of society in India").
- `original_title`: a title in the source language if the entry gives one; else empty.
- `translation_statement`: the translation formula verbatim, with the translator and any manner words, as
  printed: "Metrisch übertragen von Fr. Frize", "Nach d. Franzóf. v. Fanny Tarnow", "In's Hochdeutsche
  übertragen von N. Neinick", "aus dem Lat. übers. u. mit Anmerk. u. Zus. versehen vom Prof. Michelsen",
  "nach der deutschen Uebersegung Dr. Mt. Luthers", "ex Gallico … latinitate donata". Empty if none.
- `translator`: as printed: name(s) after "übersetzt von", "verdeutscht durch", "a. d. Engl. von", "traduit
  par" …; also:
  - the person who "bearbeitet", "herausgegeben" or "verdeutscht" a work said to come from another language,
    when no separate translator is named ("nach dem Franzöſ. des Scribe bearb. von Ch. v. Graven");
  - when the translation verb and other roles share one name ("Aus dem Griech. übersetzt mit Anmerkungen
    versehen, von Gust. Zeiß"), that person — also listed with the other roles in `editor_or_reviser`;
  - "nach der (deutschen) Uebersetzung (von) X", "in der Uebersetzung des X" → X ("Dr. Mt. Luthers"); a reviser
    of that translation goes to `editor_or_reviser`;
  - the heading person in the case described under `author`;
  - the heading person of an anthology or collection of foreign texts with no single original author, when no
    other translator is named ("Hoffmann, Blüthen spanischer Poesie. Metrisch übertragen." → "Hoffmann",
    `translator_role` `compiled`, `role_uncertain` = true);
  - for "versionem emendavit", "übersehen und verbessert": the reviser, `translator_role` `revised`.
  Empty only if the translation is anonymous.
- `translator_role`: what the `translator` did: `translated`; `revised` (an existing translation revised or
  emended: "übersehen", "verbessert", "versionem emendavit", "revidirte Ausgabe" of Luther's Bible goes to the
  reviser in `editor_or_reviser`, with Luther as translator, role `translated`); `adapted` ("frei bearbeitet",
  "für die deutsche Bühne bearbeitet", "im Auszuge"); `compiled` (a collection translated and put together by
  one person); `unclear`. Empty if `translator` is empty.
- `role_uncertain`: true if a named person may or may not be the translator and the entry does not settle it
  (an editor of an anonymous translation, "bearb. … v. F. Neumayer" next to "a. d. Ital. überſ.").
- `editor_or_reviser`: other named contributors with their role in brackets: "J. G. Eichhorn [Anmerkungen]",
  "Dr. W. Hopf [revidirte Ausgabe]".
- `notes_mentioned`: true if the entry mentions notes or commentary added to the translation: "mit Anmerkungen",
  "mit Anmerk. des Uebersetzers", "mit Erläuterungen", "mit Zusätzen und Anmerkungen", "commentarios addidit".
  Not for "Noten" or "Fußnoten" alone (musical or bare footnotes), and not for a separate commentary work.
- `notes_by`: who wrote them, if said ("des Uebersetzers", a name); else empty.
- `preface_mentioned`: true if the entry mentions a preface, foreword, introduction or Vorbericht ("mit einer
  Vorrede", "Vorr.", "Einleitung", "Vorwort", "praefatio") — this matters for the project.
- `preface_by`: who wrote it, if said ("des Uebersetzers", a name); else empty.
- **Language fields hold ISO 639-2 codes only** (three lower-case letters) — never "printed", "knowledge" etc.;
  the basis goes in `source_language_basis`. Greek: `grc` for Ancient Greek (classical, Hellenistic, the New
  Testament, Byzantine texts), `gre` for Modern Greek (after 1453). Scottish Gaelic `gla`, Irish `gle`.
- `source_language`: ISO 639-2 code as **stated** in the entry ("aus dem Engl." → eng; "a. d. Franz." → fre;
  "e Gallico" → fre; "aus dem Lat." → lat); `und` if not stated.
- `target_language`: ISO 639-2 of the translation: as stated ("traduit en français", "latinitate donata");
  otherwise the language of the title as printed (a Latin or French title → lat / fre), unless something
  contradicts it; otherwise `ger`.
- `commission`: a bookseller who only sells the book on commission, as printed, with its place: "(Leipzig,
  Cnobloch in Comm.)" → "Leipzig, Cnobloch"; "in Commiß. bey B. Ch. Breitkopf" → "B. Ch. Breitkopf". It is not
  the publisher and its place is not the place of publication: "gr. 8. Schleswig. (Leipzig, Cnobloch in
  Comm.)" → place "Schleswig", publisher "", commission "Leipzig, Cnobloch"; "S. Schneeberg. (Zwickau, Gebr.
  Schumann in Comm.)" → place "Schneeberg", commission "Zwickau, Gebr. Schumann".
- `place`, `publisher`: as printed; several imprints separated by "; " in the same order ("Rostock; Leipzig").
  Drop a leading "bey"/"bei"/"apud". **Back-references** ("Ebend.", "Ebendas.", "ibid.", "daselbst", "apud
  eundem", "apud eosdem", "ap. eund."): copy them as printed into `place` and/or `publisher` and set
  `imprint_from_context` = true; do not resolve them (a script does that from the whole catalogue).
- `year`: the year printed in the entry, if any (four digits, as printed); else empty.
- `format`, `volumes`, `edition`: as printed ("gr. 8.", "in 8."; "2 Theile", "1. Liefg.: Hekabe", "31 oder der
  neuern 13 Theil"; "Neue Auflage", "24. Aufl.").
- `continuation`: true if this announces a further volume/part/instalment of a work already begun ("2r Theil",
  "Fortsetzung", "Lfg.", "wird fortgesetzt").
- `certainty`: `certain` / `likely` / `unsure` for the record as a whole.

Return one object per item with its `entry_id` exactly as given and its `books` (usually one).
