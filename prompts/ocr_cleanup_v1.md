---
id: ocr_cleanup
version: v1
date: 2026-12-07
based on: David's GPT-4 prompt of January 2024 (prompts/ocr_cleanup_dissertation_history.md), rules kept, order kept
changes from David's version: JSON output slot (the caller keeps only that field: no framing can leak); "you might
  receive the text in chunks" replaced by an explicit excerpt notice; line breaks kept (the caller aligns the output
  with the input line by line); ſ, ligatures and line-end hyphens are already resolved by code (pipeline/m1_texts.py),
  so the prompt no longer asks for hyphen joining, only for words broken without a hyphen; examples of spellings to
  keep extended to the forms GPT-4 modernized (bey, daß, -niß, Ue-).
stage: M1 condition C (D53) — cleanup of raw OCR of 18th/19th-century German print before move coding
input: one excerpt of OCR text
output: JSON {"text": the corrected excerpt}; the caller checks every edit against the input (pipeline/ocr_clean.py)
---
Please clean up the following German text that was generated via OCR. Keep in mind that it dates from between 1750
and 1840 and was potentially printed in Fraktur. It may contain a title page, a dedication and one or more prefaces.
Strictly adhere to these guidelines:

1. Correct only genuine OCR errors, such as misinterpreted characters, incorrect word breaks, and missing letters.
2. Retain the original spelling and 18th/19th century orthography. For example, 'Theil' stays 'Theil' even though
   the modern spelling is 'Teil'; likewise keep 'seyn', 'bey', 'daß', 'Erlaubniß', 'Hofnung', 'Uebersetzung',
   'Critik', 'Styl', 'todt', 'giebt' exactly as they are. Never replace an old spelling with a modern one.
3. Reconnect words that were erroneously split (for example across a line break without a hyphen), keeping in mind
   common OCR misreadings like a hyphen read as 's'.
4. Do not alter the vocabulary.
5. Do not change the original punctuation and grammar.
6. Do not change or improve the readability.
7. Do not change more than two consecutive letters in any word. This rule takes priority. The aim is to be
   conservative in the edits to preserve the text's historical and linguistic authenticity, because I will be doing
   further philological analysis with this text later.
8. Make sure that the entirety of the input has been corrected in the output. Do not remove blocks of otherwise
   meaningful text, even if they do not seem to fit in: they might, for example, be footnotes that the OCR moved up
   in the text. Keep passages in Latin, French, English or Greek as they are.
9. Keep the line breaks of the input: one output line for each input line.
10. The input is an excerpt of a longer text: it may begin or end in the middle of a sentence. Do not complete it.

Return JSON with a single field `text` holding the corrected excerpt and nothing else: no comments, no
explanations, no English sentences of your own.
