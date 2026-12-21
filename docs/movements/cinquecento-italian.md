# Starting notes: Cinquecento Italian

_Written 2026-12-21 for the movement lead and their assistant, as a starting point for step 1 (feasibility). Nothing
here is settled: the scope is the movement lead's to decide, and every claim about a catalogue or library below is
**unverified** until someone checks it and writes the date and the evidence into `feasibility.md`._

## Working definition (to be decided in the charter)

The atlas lists the movement as "Cinquecento Italian", 1500–1600, translations into Italian (`ita`), source
languages open. The movement lead decides whether that is the right cut: whether to include translations from Italian,
Latin translations printed in Italy, *volgarizzamenti* reprinted from the fifteenth century, partial translations and
adaptations, and where the years should start and end.

## Catalogues to check first

- **EDIT16** (Censimento nazionale delle edizioni italiane del XVI secolo, ICCU): editions printed 1501–1600 in Italy
  in any language, and abroad in Italian. Its own site describes authority records for authors and printers. To
  find out: how many records it holds now, whether translations are marked (notes, "tradotto", uniform titles,
  language of the original), whether records can be exported in bulk (download, API, OAI-PMH), on what terms, and
  whether records link to digitized copies. <https://edit16.iccu.sbn.it/>
- **OPAC SBN** (Servizio Bibliotecario Nazionale, ICCU): Italy's union catalogue, with an "antico" search for older
  books; ICCU states Z39.50 access and records in UNIMARC. To find out: an SRU endpoint or another bulk route, and
  the terms. <https://opac.sbn.it/>
- **USTC** (Universal Short Title Catalogue, St Andrews): books printed before 1601 in all languages, useful for
  Italian printed abroad and as a cross-check. To find out: export terms, and whether translation is a field or only
  appears in titles. <https://www.ustc.ac.uk/>
- Specialist bibliographies the movement lead knows (for example of Bible translations, or of the classics in the
  *volgare*) can serve as a check on what the catalogues mark as translations.

## Libraries with digitized copies to check

Already described in `knowledge/sources/`: the Bayerische Staatsbibliothek's MDZ (large Italian sixteenth-century
holdings, IIIF, OCR on many books), e-rara, the Austrian National Library, Google Books, HathiTrust and the Internet
Archive. To check: Internet Culturale (ICCU's portal of Italian digital libraries), the Biblioteca Europea di
Informazione e Cultura (BEIC), the Biblioteca Nazionale Centrale di Firenze and di Roma, the Ambrosiana, Gallica, and
any library the movement lead knows to hold many of the movement's books. For each: IIIF manifests, OCR, bulk access,
credit line.

## Things that differ from the German case

- **Typefaces:** roman and italic, not Fraktur; the library OCR may be better, and our Tesseract settings need an
  Italian (and Latin) model rather than Fraktur.
- **Paratext headings and translator words** differ: "A' lettori", "Ai lettori", "Il traduttore a' lettori",
  "Proemio", "Prefatione", "Dedicatoria", "tradotto", "fatto volgare", "ridotto in lingua toscana", "volgarizzato"
  (the movement lead knows the full repertoire; the detection prompts need it).
- **Dedications** are frequent and long; whether a dedication by the translator reflects on the translation is the
  same question as in German (for the translator, reflection is presumed; for others, the text must show it).
- **Editions and issues:** sixteenth-century Venetian printing has many reissues and variant states; agree early how
  the list of translations counts them.
