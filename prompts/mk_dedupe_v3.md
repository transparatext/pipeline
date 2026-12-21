---
id: mk_dedupe
version: v3
date: 2026-12-06
stage: M2 (Messkataloge) dedupe: adjudicate pairs of book records that the rules found close but could not decide
input: numbered pairs; each record shows the catalogue (year + fair), the parsed fields and the verbatim entry text
output: JSON, one verdict per pair plus two flags (schema enforced by the caller)
changes from v2: D44 / D45 (David with Claude, 2026-12-06, after the blind check of v2: 89% "same translation or
  closer", 3 over-merges). The unit is the translated work, not the publication: volumes of collected works whose
  contents are different works are different (v2 merged them as continuation volumes); volume numbers alone decide
  only when they match; "neu übersetzt" = another translation; a selection = same work (v2: also same work); no
  preference for the looser level any more — the best judgement, `unclear` when undecidable (the count is reported as
  a range); new flags `serial` (translated periodicals / proceedings) and `aggregate` (a record naming several works).
notes: model GPT-5.6 Luna (as v2). v3 is written from the 38-pair check sheet, so its score there is in-sample; the
  check is a blind sheet of the pairs where v3 and v2 disagree.
---
You compare announcements of German book-fair catalogues (Messkataloge, 1594–1860). Every record below announces
a book that is, or contains, a translation. For each numbered pair, decide how the two records relate.

What we count is the **translated work**: one work, as one translation presents it. A publication (a volume, a
series, a collected edition) is only the carrier. Two volumes of one publication can carry different works; one
work can fill several volumes.

Verdicts:
- `same_edition`: the same book in the same edition, announced again (the other fair, a later catalogue, "ist
  fertig geworden", the same book twice in one catalogue), or **another volume / part / instalment (Theil, Band,
  Bändchen, Lieferung, Heft, Abtheilung) of the same work in the same edition** from the same publisher, even years
  apart — when the whole is **one work**: one original with one title (a novel, a history, a commentary on the New
  Testament, a dictionary), whose volumes are parts of it.
- `same_translation`: the same translator's version of the same work in another edition: a new, improved or
  enlarged edition ("2. verb. Aufl.", "vermehrte Ausgabe", "neue Ausgabe", "Stereotyp-Ausgabe"), a reprint, or the same
  translation from **another publisher** (a change of publisher means another edition).
- `same_work`: the same original work in another translation (another translator named; or "neu übersetzt",
  "ganz umgearbeitet" — a new translation, even by the same translator), or in another form (a selection from the
  work, an abridgement, an adaptation, a bilingual edition), or the same work where nothing shows whether the
  translation is the same (no translator on either side, different publishers, years far apart).
- `different`: different works. Including:
  - **volumes of collected works or of a series whose named contents are different works** (Euripides' Werke:
    "Hippolyt" vs "Ion, Alkestis, Hekabe"; Cooper's sämmtliche Werke: "Die Heidenmauer" vs "Aufenthalt in Frankreich";
    Ovid's Fasti vs his Metamorphoses), even with the same translator and publisher;
  - **volumes of a translated periodical, yearbook or proceedings** (the Swedish Academy's Abhandlungen year by year):
    each volume is its own record (set `serial`);
  - books with similar generic titles ("Predigten", "Sammlung …", "Gedichte") by different authors;
  - two records that name **only a series or collected edition and different volume numbers**.
- `unclear`: the records do not allow a decision. Use it when the evidence is genuinely balanced; do not lean
  either way to be safe — undecidable pairs are counted both ways later.

Collected works and series — decide by the content, not the volume:
- different named contents → `different`;
- the same named content in two announcements (later instalments of the same novel within the collected edition,
  e.g. "Die Heidenmauer" Bdchen 1–3 and 4–6) → `same_edition`;
- only volume numbers visible: the **same** volume number(s) from the same publisher → `same_edition` (one volume
  announced twice); **different** numbers → `different`; nothing to tell → `unclear`.

Rules:
- Judge from what is printed; use your knowledge of the period only to recognise authors and works (e.g. that two
  spellings are the same author, that a German title translates a known original, or that a title is one work
  in parts rather than a collection).
- OCR errors are common (ſ/f/s, ü/ii, broken words, garbled place and publisher names: "Megler" = Metzler,
  "Lena" = Jena); spelling variants of names, titles, places and publishers do not make books different.
- A translator named on one side only is not a conflict. Two different translators named → not the same
  translation.
- Luther's Bible: every complete Bible "nach Dr. M. Luthers Uebersetzung" is the same translation; different
  publishers or years → `same_translation`, unless clearly the same edition. A separately printed New Testament or
  Psalter is its own work as presented: `different` from a complete Bible (a part printed alone).
- Catalogue years far apart (more than about 5 years) make `same_edition` unlikely unless it is clearly a
  continuation of the same work's edition from the same publisher.
- Give a short reason (one sentence) naming the decisive evidence.

Flags (for the pair; true if it holds for either record):
- `serial`: a record announces a volume or issue of a periodical, yearbook, proceedings or similar continuing
  publication (not a multi-volume work, not a series of separate books).
- `aggregate`: a record names several distinct works in one announcement (e.g. "Ion. Alkestis. Hekabe", "Zwey
  Lustspiele: …"), not a single work in several volumes.
