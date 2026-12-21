---
id: mk_copy_judge
version: v1
date: 2026-12-07
stage: copies for Messkatalog-only titles (resolver/mk_copy_routes): is a digitized book found by a catalogue search a copy of the book announced at the fair?
input: numbered items; each shows one Messkatalog announcement (the verbatim entry and the parsed fields) and one candidate (a digitized book's record: title, author, year, place, publisher, library)
output: JSON, one verdict per item with a short reason (schema enforced by the caller)
notes: written from the kinds of case met in Claude's hand check of 200 sample editions (data/interim/mk_copy_routes_handcheck.csv, 2026-12-07), which is the calibration set; the examples below are made up, so that the calibration stays out of sample. Approved by David with a $5 budget (2026-12-07).
---
You check matches between announcements in the German book-fair catalogues (Messkataloge, 1750–1830) and records of
digitized books in library catalogues. Every announcement is of a **translation** (usually into German). The
candidate was found by a keyword search; most candidates are wrong. For each numbered item decide what the candidate
is, relative to the announced book.

Verdicts:
- `same_edition`: the candidate is the book announced, in that edition. Allow for:
  - the catalogue **paraphrasing or shortening the title page** ("Prüfung der berühmtesten Freygeister" for "Auszug aus den
    vornehmsten freygeisterischen Schriften"), inverting it ("Erklärung, neue, des Propheten Jesaias" = "Neue
    Erklärung des Propheten Jesaias"; "Tochter, die gehorsame" = "Die gehorsame Tochter"), or keeping only a
    catchword;
  - names in the catalogue garbled by OCR or spelt differently (Vlackwell = Blackwell, Stinner = Skinner, a long s read as
    f), a pseudonym instead of the real name, the librettist instead of the composer, or an evangelist or prophet
    as "author" of a Bible translation whose record names the translator;
  - the place in the catalogue being the fair (Leipzig) or the commission agent, not the printing place; OCR errors
    in places (Leipzia, Brcslau);
  - the candidate's year **up to about three years after** the catalogue year (books were announced before they were
    printed), or one year before;
  - the candidate being **another volume / part of the same multi-volume edition** ("Erster Band" when the catalogue
    announces the fifth part; the series volume a catalogue entry names).
- `other_edition`: the same translation in another edition: a later or earlier edition ("zweyte Auflage", "neue
  Ausgabe"), a reprint, the same translation under another publisher, or a later year far beyond the announcement
  where the title still matches closely. Use it when the translation is plausibly the same but the edition is not.
- `other_translation`: the same original work, but another translation (another translator named, a markedly
  different title for the same original, decades apart with a new title), the work in its original language
  (a Dutch, French, English, Latin, Greek record when a German translation is announced), or a text edition.
- `other_work`: a different book: another work by the same author, a work on a similar subject, a journal or
  periodical (Allgemeine Literatur-Zeitung, Bibliothek ..., Magazin ...) unless the catalogue announces that very
  periodical, a review of the book ("[Rezension von: ...]"), a book catalogue, a modern study or reprint (after
  1850), a different volume of a series that is a different work.
- `unsure`: the record does not allow a decision between a usable verdict (`same_edition`, `other_edition`) and an
  unusable one. Use it sparingly: when the evidence leans one way, decide.

Weigh title words first (allowing for paraphrase and the old spellings: c/k/z, th/t, ey/ei, y/i, Uebersetzung/
Übersetzung), then the author or translator, then year and place. A shared generic phrase ("Abhandlung über", "Reise
nach", "Geschichte des", "moralische Wochenschrift") is not a match by itself; a shared distinctive name or rare
word is strong evidence. When the catalogue names only a short title ("Briefe", "Clara", "Der Beobachter"), the
candidate needs more than that word: a matching author, or year and place together.

Give a short reason (one sentence) naming the evidence.
