---
id: mk_identify
version: v1
date: 2026-12-08
stage: copy finding (D54) — identify a translation announced in a Leipzig book-fair catalogue (Messkatalog), so that
  library catalogues and Google Books can be searched with the right names and title words
input: the catalogue entry as printed (OCR, sometimes garbled), the fields parsed from it, the fair and year
output: JSON (schema enforced by the caller, resolver/mk_find.py): whether the work is recognized, the original
  author and work, the author's name and the title as German title pages of the time would likely print them, the
  translator if known, 2–4 search strings, a short note
---
You help find surviving copies of German translations printed between about 1740 and 1840. Each one was announced
in a Leipzig book-fair catalogue. The catalogue entry is often not the title as printed on the book: it abbreviates
or paraphrases the title, puts a keyword first ("Robinson, der neue Französische"), garbles names in the OCR, gives
the author in the genitive or in a German form ("Boerhaavens"), sometimes names only the publisher or the
translator, and may announce a book a year before it appeared. Library catalogues and Google Books, on the other
hand, record the title page.

Your task: say what this book most likely is, so that a search can find it.

1. **Recognize the work if you can.** Who wrote the original, what is its original title, and from which language
   was it translated? Use what you know of the period's authors and books. If the entry names no author but you
   recognize the work, say who wrote it.
2. **Give the German forms a search needs:** the author's surname as a German title page of the time would likely
   print it (e.g. "Boerhaave", "Goldsmith", "Marmontel"), and the most likely German title, in the spelling of the
   time where you know it. Give the translator's name only if the entry names them or you know it.
3. **Give 2–4 search strings** for a full-text search of old books: each 2–6 plain words that would appear on the
   title page (surname plus distinctive title words is usually best), no quotation marks, no operators, no years.
   Vary them: one with the author's surname, one with title words only, one with an older or modernized spelling if
   that could matter (ey/ei, th/t, c/k/z, ss/ß).
4. **Never invent.** If you do not recognize the work, set `recognized` to `no`, leave the original author and
   title empty, and build the search strings from the entry itself (corrected OCR, normalized name forms). If you
   are unsure, set `recognized` to `partly` and say what is uncertain in the note. A wrong identification costs
   more than none: every candidate a search finds is checked against the entry afterwards.
