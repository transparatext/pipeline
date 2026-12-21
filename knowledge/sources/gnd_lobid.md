# GND via lobid.org

_Last verified: 2026-12-11 · code: `pipeline/persons.py` (`gnd`, `years_of`), `scripts/translator_profile.py` · decisions: D65, D67 · reports: `reports/translator_profile.md`, `reports/translator_nymity.md`_

**What it holds:** the Gemeinsame Normdatei (DNB authority file) for persons: names, life dates, gender, places of
birth/death/activity, occupations, titles of nobility, academic degrees, links to Wikidata.

**Access:** `https://lobid.org/gnd/<GND-ID>.json`, no key. Our GND numbers come from the K10plus records of the VD sets
(`persons_<corpus>_records.csv`).

**Limits and etiquette:** no limit met at ≈ 8,000 requests in ≈ 3 minutes (2026-12-10, laptop).

**Reachable from:** laptop only (the cloud environment blocks lobid.org; don't look for another host).

**What we measured (2026-12-10/11):** 8,162 persons found; occupation 7,058, birthplace 3,676, birth year 5,936,
Wikidata 7,076. Gender recorded for 5,423 (66%); "Unbekannt" means *not recorded*, not unknown to history.

**What failed, and why (2026-12-11):**
- Dates come in several forms: "1753-11-03", "1753", "[157X]" (decade), "-0525" (before Christ). A naive parse read
  BC years as AD and gave 52 "impossible" lives; `persons._year` handles all four, and only 7 implausible lives remain.
- Some GND dates are simply wrong (Ancher 1810–1788; Lindemayr died "1983"; Meißner "1907"): `dates_ok` (0–105
  years) flags them; analyses drop them.
- An author's GND record outlives the author: catalogue years after death are posthumous editions (Luther 1601–1798,
  Warbeck 1660–1784; 9% of translator–book pairs, falling from 22% before 1650 to 4% in 1775–99). Count age at
  translation only for books printed in the translator's life.

**Open ideas:** Wikidata for the 34% without gender in the GND (laptop; cost $0).
