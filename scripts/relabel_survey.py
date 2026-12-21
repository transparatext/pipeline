"""Repair survey labels written letter by letter (before the 2026-12-08 fix of resolver.survey._label): IIIF labels
given as lists of {"@value", "@language"} came out as "F r o n t   C o v e r e n V o r d e c k e l g e r".

    uv run python scripts/relabel_survey.py mk_onb_survey vd18_survey vd17_survey

Every such label joined each character with a space, so every second character is the text: "Front CoverenVordeckelger"
(value + language code, one after another). The German value is looked up in KNOWN (ÖNB's Google page classes,
Greifswald's three-language labels); a label not in KNOWN is kept and reported rather than guessed. Rewrites
<prefix>_pages.csv (toc_section) and <prefix>_books.csv (toc_labels) in place; derived files, no raw data.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA

import pandas as pd

D = DATA / "data" / "interim"
GARBLED = re.compile(r"^(?:\S ){3,}")
KNOWN = {   # letters of the garbled label (every second character) -> the German label
    "Front CoverenVordeckelger": "Vordeckel", "TitleenTitelseiteger": "Titelseite", "ChapterenKapitelger": "Kapitel",
    "Table of ContentsenInhaltsverzeichnisger": "Inhaltsverzeichnis", "IndexenRegisterger": "Register",
    "Back CoverenHinterdeckelger": "Hinterdeckel",
    "deEinbandenCoverplWiązanie": "Einband", "deTitelseiteenTitle pageplStrona tytułowa": "Titelseite",
    "deEinleitungenIntroductionplWprowadzenie": "Einleitung", "deRegisterenIndexplRejestr": "Register",
    "deVorblattenPrepageplOkładka": "Vorblatt", "deWerbungenAdvertisingplReklama": "Werbung",
    "deNachtragenRemarksplUwagi": "Nachtrag",
}


def fix(label: str, cut: bool = False) -> str:
    """`cut`: the label may be the last of a list the survey cut at 500 characters (books' toc_labels)."""
    if not GARBLED.match(label):
        return label
    key = label[::2]
    if cut and key not in KNOWN and (m := [v for k, v in KNOWN.items() if k.startswith(key)]):
        return m[0] if len(set(m)) == 1 else ""
    if key not in KNOWN:            # e.g. "§ 1 - § 1 ." is a real label that only looks garbled: kept, reported
        print(f"  kept as it is (not a known garbled label): {label!r}")
        return label
    return KNOWN[key]


def main() -> None:
    for prefix in sys.argv[1:]:
        p = pd.read_csv(D / f"{prefix}_pages.csv", dtype=str, keep_default_na=False, low_memory=False)
        b = pd.read_csv(D / f"{prefix}_books.csv", dtype=str, keep_default_na=False, low_memory=False)
        n = int(p.toc_section.str.match(GARBLED).sum())
        p["toc_section"] = p.toc_section.map(fix)
        b["toc_labels"] = [" | ".join(fix(x, cut=True) for x in t.split(" | ")) if t else t for t in b.toc_labels]
        p.to_csv(D / f"{prefix}_pages.csv", index=False, lineterminator="\n")
        b.to_csv(D / f"{prefix}_books.csv", index=False, lineterminator="\n")
        print(f"{prefix}: {n} page labels repaired")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
