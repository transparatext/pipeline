"""The pipeline funnel: how many translations sit at which step, and what waits where (David, 2026-12-09: "keep this
as a table and update it constantly, so we can always see at a glance where we have chunks of data sitting
somewhere in the pipeline waiting to move forward").

    uv run python scripts/funnel.py          # -> reports/funnel.md and the funnel section of PIPELINE.md

Run at every session end (CLAUDE.md), and whenever results come in. Counts come from the data files; only the
blocker notes (NOTES below) are written by hand — update them when a blocker moves.

Units: VD17 / VD18 count records; the Messkataloge count translations (translation clusters, D47–D50; the period of
a translation is its earliest catalogue year), the dissertation counts its items. A copy found = a digitized copy
linked (VD) or a usable copy judged (MK strict = same edition; generous = another edition too, D54). Steps:

1. identified · 2. copy found · 2b. copy surveyed (manifest read) · 3a. front pages read (text: library OCR, IA or
our Tesseract) · 3b. detected (read pages run through stage 4) → flagged (a translator's paratext, broad; proper in
brackets) · 4. paratext-set text assembled (`pipeline.tp_texts`) · 5. coded (genre moves).
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import pandas as pd

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)
D = ROOT / "data" / "interim"
REPORT = ROOT / "reports" / "funnel.md"
PIPELINE = ROOT / "PIPELINE.md"
START, END = "<!-- funnel:start -->", "<!-- funnel:end -->"

# Hand-kept: what blocks each group, step by step. Date every change.
NOTES = {
    "VD17": "Set texts redone with D64 + title-page rule v4 (2026-12-11, $0.89): 1,916 sets (7 records now share "
            "a scan), 235 start earlier, uncertain ends 254 → 144, median 1,058 words; pilot passed. Jena (VPN), "
            "Halle: route open since 2026-12-18 (D83: OAI METS → IIIF + ALTO; harvest + survey on the laptop, RUNS.md halle-*); Rostock (bot wall): no route. 2026-12-14: generic-library survey (D74) pass 1: 318 of 655 "
            "books open; rules for Bavaria (dfgmets.pl) and Darmstadt (DFG-Viewer link) added after laptop checks; "
            "pass 2 (≈ 280 books) to rerun, then own OCR + detection of the new books. v5 redo after the MK MDZ fetch.",
    "VD18": "Set texts redone with D64 (2026-12-10, $1.62): 3,913 sets (one is now shared with another record), 239 "
            "start earlier than detected, uncertain ends 394 → 279, median 853 words; 20 sets still have a failed "
            "page (MDZ 10, Göttingen 5, Jena 4). Title-page rule v4 done (2026-12-11, $0; 37 title pages changed). Next: David checks 30 "
            "sets (worksheet 4). Halle: route open since 2026-12-18 (D83; RUNS.md halle-*). Rostock: no route. 2026-12-14: generic-library survey "
            "(D74) pass 2 done 2026-12-14: 405 of 614 books open (WLB /purl links, Düsseldorf's ALTO wall, Oldenburg "
            "multi-volume parents, dead hosts left: TODO.md); then own OCR + detection. v5 redo (D69, D76) after the MK MDZ fetch. "
            "2026-12-21: rules for WLB, Oldenburg (OAI), Deutsches Museum, Tübingen (D85): ≈ 177 VD18 + 177 MK books, "
            "laptop runs four-libs-* (Tübingen only if OpenDigi answers).",
    "MK before 1750": "K10plus search done (1,024 of 2,765 editions probable; 1594–1699 added 2026-12-11: 805 of "
                      "2,621). Internet Archive (2026-12-11): 170 probable; looser K10plus, MDZ, DDB for 1594–1699: "
                      "540 probable, judges next (≈ $0.4). Survey round 2 done (2026-12-11); own OCR and detection "
                      "of its books next (RUNS.md).",
    "MK 1750–1799": "2026-12-14 night: ÖNB copies (ABO, 1,412 accepted) were never surveyed: `mk-survey-onb` "
                    "queued. 2026-12-14: set texts for the own-OCR and IA detections ($0.35): 3,059 MK sets in all "
                    "(2,195 before), 19 with a failed page (SBB 500s); MDZ page fetch 4,786 of 6,721 books, its "
                    "detection and the MK v5 redo after it. Earlier: MDZ detection done (2026-12-09, $1.88); own OCR (SBB, Heidelberg, e-rara …) and ÖNB OCR "
                    "detected (2026-12-10, $0.16: 101 of 219 and 174 of 488 books flagged; 1 ÖNB block to rerun). "
                    "Set texts done (2026-12-10, $0.94, with D64): 2,195 sets, 60 on a later volume (check). Copy search: DDB, MDZ and "
                    "looser-K10plus judges done ($1.69, $2.70, $0.56); `--accept` done "
                    "(2026-12-11). The second survey round (Göttingen, SLUB, HAB, Freiburg, Greifswald + new periods, "
                    "`--revolume`) is rerunning (2026-12-11; the first attempt hit a network drop). HathiTrust or Google only (≈ 11% of copies): no script route.",
    "MK 1800–1830": "As 1750–1799.",
    "MK 1831–1860": "K10plus search done (2026-12-09): only 10% of the probable editions have a copy in K10plus. "
                    "Internet Archive (2026-12-11, $0): 2,173 probable copies, 1,056 of them mirrors of MDZ scans "
                    "(survey round 3 next) and 1,117 IA items, mostly Google scans: `resolver.ia_items` reads their IA "
                    "OCR (built 2026-12-11; ≈ half are not German). ÖNB/swisscovery/HathiTrust search "
                    "for this period and before 1750 (`mk-find-gap`) done 2026-12-14: identify $2.17, judge $3.17, accept "
                    "+ recount: strict copies for 59.8% of 1831–1860 translations (5.3% before); new readable copies "
                    "ÖNB 696, e-rara 37 (survey `mk-survey-onb`); HathiTrust 1,099, Bern/Google 779: no route.",
    "Dissertation (M1)": "Coding waits for David's blind recode sheet + the threshold rule ([10]–[15], [20]); "
                         "then prompt/codebook v1 and the held-out run (228, untouched, D8).",
}

VD_FILES = {   # (pages file, detect prefix) per corpus: as pipeline.tp_texts.SOURCES, plus the SBB survey pages
    "vd18": [("vd18_mdz_pages", "vd18_detect"), ("vd18_survey_pages", "vd18_sbb_detect"),
             ("vd18_ocr_pages", "vd18_ocr_detect"), ("vd18_ocr_libs_pages", "vd18_ocr_libs_detect"),
             ("vd18_ocr_halle_pages", "vd18_ocr_halle_detect")],
    "vd17": [("vd17_mdz_pages", "vd17_detect"), ("vd17_survey_pages", "vd17_sbb_detect"),
             ("vd17_ocr_pages", "vd17_ocr_detect"), ("vd17_ocr_libs_pages", "vd17_ocr_libs_detect"),
             ("vd17_ocr_halle_pages", "vd17_ocr_halle_detect")],
    "mk": [("mk_survey_pages", "mk_sbb_detect"), ("mk_mdz_pages", "mk_mdz_detect"),
           ("mk_onb_ocr_pages", "mk_onb_ocr_detect"), ("mk_ocr_pages", "mk_ocr_detect"),
           ("mk_ia_items_pages", "mk_ia_items_detect")],
    "tpdp": [("tpdp_mdz_pages", "tpdp_mdz_detect"), ("tpdp_survey_pages", "tpdp_detect")],
}
MK_PERIODS = [(0, 1749, "MK before 1750"), (1750, 1799, "MK 1750–1799"), (1800, 1830, "MK 1800–1830"),
              (1831, 1860, "MK 1831–1860")]



def dupes_note() -> str:
    """The set texts left once duplicates across catalogues are folded (`pipeline.set_dupes`), if it has run."""
    f = D / "set_dupes.csv"
    if not f.exists():
        return ""
    g = pd.read_csv(f, dtype=str, keep_default_na=False)
    n = int((g.keeper != "True").sum())
    return (f" Duplicates (`reports/set_dupes.md`): {n:,} set texts are the same printed paratext as another set "
            f"(same scan or same text), {int(((g.keeper != 'True') & (g.corpus == 'mk')).sum()):,} of them MK sets.")

def csv(name: str, **kw) -> pd.DataFrame | None:
    f = D / f"{name}.csv"
    return pd.read_csv(f, dtype=str, keep_default_na=False, low_memory=False, **kw) if f.exists() else None


def ids_ok(name: str) -> set[str]:
    b = csv(name)
    return set() if b is None else set(b[b.status == "ok"].record_id)


def read_and_detected(corpus: str) -> tuple[set[str], set[str], set[str], set[str]]:
    """Records with front-page text; of those, the ones a detection run has read; flagged broad; flagged proper."""
    read, det, broad, proper = set(), set(), set(), set()
    for pages, prefix in VD_FILES[corpus]:
        p = csv(pages, usecols=["record_id", "n_words"])
        if p is None:
            continue
        r = set(p[pd.to_numeric(p.n_words, errors="coerce").fillna(0) > 0].record_id)
        if pages.endswith("_mdz_pages"):
            # MDZ: a book whose full-text search found no preface heading or translator word has no page fetched;
            # it was read (by MDZ's search) and has nothing to detect
            r |= ids_ok(f"{pages}_books")
        read |= r
        b = csv(f"{prefix}_books")
        if b is not None:
            det |= r
            broad |= set(b[b.tp_broad == "True"].record_id)
            proper |= set(b[b.tp_proper == "True"].record_id)
    return read, det, broad, proper


def assembled(corpus: str) -> set[str]:
    s = csv(f"tp_texts/{corpus}_sets")
    return set() if s is None else set(s.record_id)


def coded(corpus: str) -> set[str]:
    """Paratext-sets coded. M1: the dissertation items any model coded (tuning only so far, D8)."""
    if corpus == "tpdp":
        out = set()
        for f in (D / "m1_codes").glob("*.csv"):
            out |= set(pd.read_csv(f, dtype=str, usecols=["item_id"]).item_id)
        return out
    return set()


def vd_row(name: str, corpus: str) -> dict:
    rec = pd.read_csv(D / "records_vd.csv", dtype=str, keep_default_na=False, usecols=["record_id", "digitized_urls"])
    rec = rec[rec.record_id.str.startswith(corpus + ":")]
    if corpus == "vd18":
        c = csv("vd18_copies")
        copies = set(c[c.url != ""].record_id)
    else:
        copies = set(rec[rec.digitized_urls != ""].record_id)
    surveyed = ids_ok(f"{corpus}_survey_books")
    read, det, broad, proper = read_and_detected(corpus)
    return {"group": name, "identified": len(rec), "copy": len(copies), "surveyed": len(surveyed), "read": len(read),
            "detected": len(det), "broad": len(broad), "proper": len(proper), "assembled": len(assembled(corpus)),
            "coded": len(coded(corpus))}


def mk_rows() -> list[dict]:
    from resolver import mk_find
    dd = csv("mk_dedupe_v1", usecols=["rec_id", "cat_year", "translation_cluster"])
    dd["y"] = pd.to_numeric(dd.cat_year, errors="coerce")
    year = dd.groupby("translation_cluster").y.min()
    tcl = dict(zip("mk:" + dd.rec_id, dd.translation_cluster))
    cov = mk_find.coverage()
    surveyed = ids_ok("mk_survey_books") | ids_ok("mk_onb_survey_books") | ids_ok("mk_ia_items_books")
    read, det, broad, proper = read_and_detected("mk")
    sets = assembled("mk")

    def nt(ids: set[str], lo: int, hi: int) -> int:
        """Translations (not records: one copy per translation counts) of the period among records `ids`."""
        return int(sum(lo <= year.get(x, 0) <= hi for x in {tcl.get(r) for r in ids} - {None}))

    rows = []
    for lo, hi, name in MK_PERIODS:
        c = cov[(cov.year >= lo) & (cov.year <= hi)]     # the recount's period: earliest searched edition
        rows.append({"group": name, "identified": int(((year >= lo) & (year <= hi)).sum()),
                     "searched": len(c), "copy": int(c.strict.sum()), "copy_generous": int(c.generous.sum()),
                     "surveyed": nt(surveyed, lo, hi), "read": nt(read, lo, hi), "detected": nt(det, lo, hi),
                     "broad": nt(broad, lo, hi), "proper": nt(proper, lo, hi), "assembled": nt(sets, lo, hi),
                     "coded": 0})
    return rows


def tpdp_row() -> dict:
    _, _, broad, _ = read_and_detected("tpdp")
    return {"group": "Dissertation (M1)", "identified": 473, "copy": 356, "surveyed": None, "read": None,
            "detected": None, "broad": 331, "proper": None, "assembled": 331, "coded": len(coded("tpdp")),
            "note_cells": "copies: 356 found by script (75%, `reports/tpdp_copies_report.md`), the rest by David; "
                          f"paratext-sets: David's 331 (his transcriptions, v1/v3); the pipeline's own detection on "
                          f"the items' copies flagged {len(broad)} records; coded: tuning items only (D8)"}


def fmt(x) -> str:
    return "–" if x is None else f"{x:,}"


def build() -> str:
    rows = [vd_row("VD17", "vd17"), vd_row("VD18", "vd18")] + mk_rows() + [tpdp_row()]
    head = ("| group | 1 identified | 2 copy found | 2b surveyed | 3a pages read | 3b detected → flagged (proper) "
            "| 4 set text | 5 coded |")
    built = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    lines = [(f"_Built {built} by `scripts/funnel.py` from the data files; run it at every session end. "
              "VD: records; MK: translations; M1: items._"), "", head, "|---" * 8 + "|"]
    for r in rows:
        copy = fmt(r["copy"])
        if "searched" in r:
            copy = (f"{fmt(r['copy'])}–{fmt(r['copy_generous'])} of {fmt(r['searched'])} searched"
                    if r["searched"] else "not searched")
        flagged = "–" if r["broad"] is None else f"{fmt(r['detected'])} → **{fmt(r['broad'])}** ({fmt(r['proper'])})"
        if r["group"] == "Dissertation (M1)":
            flagged = f"**{fmt(r['broad'])}** (David)"
        lines.append(f"| {r['group']} | {fmt(r['identified'])} | {copy} | {fmt(r['surveyed'])} | {fmt(r['read'])} "
                     f"| {flagged} | {fmt(r['assembled'])} | {fmt(r['coded'])} |")
    vdmk = [r for r in rows if r["group"] != "Dissertation (M1)"]
    lines += ["", (f"**Flagged so far (VD + MK, overlap counted twice):** {sum(r['broad'] for r in vdmk):,} broad, "
                   f"{sum(r['proper'] for r in vdmk):,} proper; set texts {sum(r['assembled'] for r in vdmk):,}; "
                   f"coded {sum(r['coded'] for r in vdmk):,}." + dupes_note()), "",
              "### Waiting between steps", "",
              ("| group | copy, not surveyed | surveyed, no text yet | read, not detected | flagged, no set text "
               "| set text, not coded | blocked by |"), "|---" * 7 + "|"]
    for r in rows:
        if r["group"] == "Dissertation (M1)":
            lines.append(f"| {r['group']} | – | – | – | – | {fmt(r['assembled'] - r['coded'])} (228 of them the "
                         "held-out test, untouched on purpose) "
                         f"| {NOTES[r['group']]} |")
            continue
        w = [max(r["copy"] - r["surveyed"], 0), max(r["surveyed"] - r["read"], 0), r["read"] - r["detected"],
             r["broad"] - r["assembled"], r["assembled"] - r["coded"]]
        lines.append(f"| {r['group']} | " + " | ".join(fmt(x) for x in w) + f" | {NOTES[r['group']]} |")
    lines += ["", "Notes: _M1:_ " + rows[-1]["note_cells"] + ". _VD copies, not surveyed:_ mostly libraries without "
              "a script route (Jena, Halle, Rostock …) and multi-volume duplicates. _MK copies:_ strict–generous "
              "(D54); copies found but surveyed in no IIIF route include those only at HathiTrust/Google. About 1,010 "
              "MK translations counted here (962 in 1750–1799) are VD books by exact links (`reports/mk_vd_overlap_exact."
              "md`, #61): dedupe by translation before counting prefaces. "
              "_Read, not detected_ = text in hand, detection not run yet."]
    return "\n".join(lines) + "\n"


def main() -> None:
    body = build()
    REPORT.write_text("# Pipeline funnel\n\n" + body, encoding="utf-8")
    p = PIPELINE.read_text(encoding="utf-8")
    if START in p:
        p = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: f"{START}\n{body}{END}", p, flags=re.DOTALL)
        PIPELINE.write_text(p, encoding="utf-8")
    print(body)
    print(f"written {REPORT.relative_to(ROOT)}" + (" and PIPELINE.md" if START in p else
                                                      f" (PIPELINE.md has no {START} section)"))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
