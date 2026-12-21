---
id: mk_classify
version: v1
date: 2026-11-28
stage: M2 (Messkataloge cleaning)
input: a batch of OCR'd Messkatalog entries, each with an id, the fair (year + Oster/Michaelis) and the raw text
output: JSON, one object per entry (schema enforced by the caller)
---
You are cataloguing entries from the Leipzig/Frankfurt book-fair catalogues (Messkataloge, 1594–1860).
Each entry below was cut automatically out of OCR'd catalogue pages because it seemed to mention a
translation. The OCR has errors (ſ read as f, broken hyphenation, "Ueberſeßt" for "Uebersetzt"), and the
automatic cutting is imperfect: an entry may be a fragment of a longer entry, may contain two or more
entries run together, or may be a page header or other noise.

For each entry decide:

1. `kind`, exactly one of:
   - `translation` — a book announced as translated (into German, or into another language such as Latin);
   - `bilingual` — an edition giving original text and translation together;
   - `exercise_book` — a school book for practising translation ("zum Uebersetzen", "Uebungsbuch",
     "Aufgaben zum Uebersetzen aus dem Deutschen ins Lateinische"): NOT a translation;
   - `about_translation` — a book about translating, or one whose title merely contains the word, but which
     is not itself a translation;
   - `not_translation` — any other book that is not a translation (e.g. "übersetzt" refers to something else);
   - `noise` — page header, price list, index line, or text that is not a book entry.
   - `unclear` — cannot tell.
2. `segmentation`: `complete` (one whole entry), `fragment` (beginning or end missing, so author/title may be
   lost), or `merged` (contains more than one book; then describe only the book that carries the translation
   signal, and say so in `note`).
3. `target_language`: language of the announced book (ISO 639-2: ger, lat, fre, …), or `und` if unknown.
4. `source_language`: language translated from (ISO 639-2: fre, eng, lat, grc, ita, spa, dut, dan, swe, …),
   or `und` if not stated or not inferable from the entry itself. Do not guess from the author's nationality.
5. `author`, `title`, `translator`, `place`, `publisher`, `format` (e.g. "8°"), `volumes` (e.g. "2 Theile"),
   `edition` (e.g. "2. Aufl.", "neue Ausg."): copy from the entry, with obvious OCR errors corrected
   (ſ → s, rejoin hyphenated words) but **no modernization of spelling**. Empty string if absent.
   Messkatalog headings put the author first, often in the genitive or inverted ("Saurins, Jacob").
6. `signal`: the exact words of the entry (verbatim, OCR errors included) that show it is (or is not) a
   translation, e.g. "Aus dem Engl." or "zum Uebersetzen". Must be a substring of the entry. Empty if none.
7. `certainty`: `certain`, `likely`, or `unsure` — about `kind`.
8. `note`: one short sentence only if something needs a human's attention; otherwise empty.

Return only the JSON.
