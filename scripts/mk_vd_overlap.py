"""How the Messkataloge, VD17 and VD18 overlap and complement each other (translations, 1601–1800).

    uv run python -m scripts.mk_vd_overlap

Reads the MK ↔ VD links (D34, `pipeline/mk_link_vd.py`), the MK dedupe (editions) and the VD records, and asks:
1. How good is the linker? Recall on David's 473: TPDP items that are both found in the MK (scripts.mk_tpdp_recall)
   and matched to a VD18 record (tpdp_vd18_match, probable) — does the linker join the two?
2. Per decade: what share of VD translations the fairs announced (linked, or found in the OCR without translation
   wording = implicit), and what share of MK translation editions survive as VD records.
3. The same by source language and by place of printing — the questions the Feb 2026 dashboards left open
   ("no corpus overlap estimation"; English higher in the MK: fair channel or poorer survival?).
Only catalogue years with OCR count on the MK side. Output: reports/mk_vd_overlap.md.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from pipeline.mk_segment import OCR
from pipeline.mk_variant import pass_b_frame

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
I = ROOT / "data/interim"
REPORT = ROOT / "reports/mk_vd_overlap.md"
LANGS = ["fre", "eng", "lat", "ita", "dut", "grc", "spa"]
NAME = {"fre": "French", "eng": "English", "lat": "Latin", "ita": "Italian", "dut": "Dutch", "grc": "Greek",
        "spa": "Spanish"}


def md(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    return "\n".join(lines + ["| " + " | ".join(str(x) for x in r) + " |" for r in df.itertuples(index=False)])


def pct(a, b) -> str:
    return f"{a / b:.0%}" if b else "–"


def city(p: str) -> str:
    """First place, first word, folded: 'Frankfurt am Mayn' / 'Frankfurt, Main' -> 'Frankfurt'; '' if unknown."""
    from pipeline.mk_dedupe import fold
    w = re.findall(r"[a-z]{3,}", fold(re.split(r"[,;\[(|]", str(p or ""))[0]))
    return w[0].capitalize() if w and w[0] not in ("sine", "ohne", "loco") else ""


def first_lang(s: str) -> str:
    return str(s or "").split(" | ")[0].split()[0] if str(s or "").strip() else ""


def main() -> None:
    cats = {p.stem for p in OCR.glob("*.txt")}
    years_with = {int(c[:4]) for c in cats}
    L = pd.read_csv(I / "mk_vd_links_v1.csv", dtype=str, keep_default_na=False)
    S = pd.read_csv(I / "vd_in_mk_v1.csv", dtype=str, keep_default_na=False)
    V = pd.read_csv(I / "records_vd.csv", dtype=str, low_memory=False, keep_default_na=False)
    V = V[V.record_type != "volume"].copy()   # units: monographs + multi-part works (as in mk_link_vd)
    V["y"] = pd.to_numeric(V.year.str[:4], errors="coerce")
    V = V[V.y.notna()].copy()
    V["y"] = V.y.astype(int)
    V = V.merge(S[["vd_record", "status"]], left_on="record_id", right_on="vd_record", how="left")
    V["status"] = V.status.fillna("not_located")
    V["in_mk"] = V.status.isin(["linked", "implicit"])
    V["searchable"] = V.y.map(lambda y: y in years_with or (y + 1) in years_with)
    V["dec"] = (V.y // 10) * 10
    V["lang1"] = V.orig_lang.map(first_lang)
    V["place1"] = V.place.map(city)

    D = pd.read_csv(I / "mk_dedupe_v1.csv", dtype=str, keep_default_na=False)
    D["cat_year"] = D.cat_year.astype(int)
    f = pass_b_frame()
    f["rec_id"] = f.entry_id + "#" + f.book_no.str.replace(r"\.0$", "", regex=True)
    f["src"] = [a if a not in ("", "und") else b for a, b in zip(f.source_language, f.source_language_inferred)]
    D = D.merge(f[["rec_id", "src", "target_language"]], on="rec_id", how="left").fillna("")
    D["linked"] = D.rec_id.isin(set(L.rec_id))
    E = D[(D.cat_year >= 1601) & (D.cat_year <= 1801)].groupby("edition_cluster").agg(
        year=("cat_year", "min"), linked=("linked", "any"), src=("src", "first"),
        target=("target_language", "first"), place=("place_norm", "first")).reset_index()
    E["place"] = E.place.map(city)
    E["dec"] = (E.year // 10) * 10

    # 1. linker recall on the 473
    R = pd.read_csv(I / "mk_tpdp_recall.csv", dtype=str, keep_default_na=False)
    M = pd.read_csv(I / "tpdp_vd18_match.csv", dtype=str, keep_default_na=False)
    R = R[R.status == "found"].assign(rec_id=lambda d: d.entry_id + "#" + d.book_no.str.replace(r"\.0$", "", regex=True))
    both = R.merge(M[M.match == "probable"][["tp_id", "vd18_record"]], on="tp_id")
    pairs = set(zip(L.rec_id, L.vd_record))
    both["linked_right"] = [(r, v) in pairs for r, v in zip(both.rec_id, both.vd18_record)]
    both["linked_other"] = [(not ok) and r in set(L.rec_id) for r, ok in zip(both.rec_id, both.linked_right)]
    vd_status = dict(zip(S.vd_record, S.status))
    both["vd_status"] = both.vd18_record.map(vd_status).fillna("")
    recall = both.linked_right.mean() if len(both) else 0

    # 2. by decade
    rows = []
    for dec in range(1600, 1801, 10):
        v = V[(V.dec == dec)]
        vs = v[v.searchable]
        e = E[E.dec == dec]
        rows.append({"decade": dec, "VD translations": len(v), "searchable": len(vs),
                     "in MK (linked)": int((vs.status == "linked").sum()),
                     "in MK (implicit)": int((vs.status == "implicit").sum()),
                     "% of VD in MK": pct(vs.in_mk.sum(), len(vs)),
                     "MK editions": len(e), "MK editions in VD": int(e.linked.sum()),
                     "% of MK in VD": pct(e.linked.sum(), len(e))})
    T = pd.DataFrame(rows)

    # 3. by language and place, per century
    def by(col_v: str, col_e: str, keys: list[str], label) -> pd.DataFrame:
        out = []
        for c0, c1, name in ((1601, 1700, "17th c."), (1701, 1800, "18th c.")):
            v = V[(V.y >= c0) & (V.y <= c1) & V.searchable]
            e = E[(E.year >= c0) & (E.year <= c1 + 1)]
            for k in keys:
                vv, ee = v[v[col_v] == k], e[e[col_e] == k]
                out.append({"century": name, "group": label(k), "VD": len(vv), "% VD in MK": pct(vv.in_mk.sum(), len(vv)),
                            "MK editions": len(ee), "% MK in VD": pct(ee.linked.sum(), len(ee))})
        return pd.DataFrame(out)

    TL = by("lang1", "src", LANGS, lambda k: NAME[k])
    top_places = V[(V.y <= 1800) & (V.place1 != "")].place1.value_counts().head(10).index.tolist()
    TP = by("place1", "place", top_places, lambda k: k)

    tot_v = V[(V.y >= 1601) & (V.y <= 1800) & V.searchable]
    tot_e = E
    lines = [
        "# MK, VD17 and VD18: how the three overlap (translations 1601–1800; `scripts/mk_vd_overlap.py`)", "",
        "First record-linkage estimate (the Feb 2026 dashboards had none). MK = pass-B translation records,"
        " original + supplement, deduplicated to editions (`mk_dedupe`); VD = VD17/VD18 translation records"
        " (monographs and volumes). A VD record counts as *in the MK* when an MK record links to it (D34) or when its"
        " title is found in the OCR of its year's catalogues where pass A saw no translation (implicit). Only VD"
        " records whose year (or the next) has catalogue OCR are counted (`searchable`).", "",
        "## 1. How far to trust the links", "",
        f"David's 473 give a test: **{len(both)}** items are both found in the MK and matched to a VD18 record. The"
        f" linker joins **{int(both.linked_right.sum())}** of them to the right VD18 record (recall"
        f" **{recall:.0%}**); {int(both.linked_other.sum())} to another VD record; of the rest, the VD18 record's"
        f" status is {both[~both.linked_right].vd_status.value_counts().to_dict()}. Precision by eye (2026-11-30): 29"
        f" of 30 random links right, 14 of 15 late re-announcements, 14–15 of 15 author-confirmed short titles. The overlap shares below are therefore **lower bounds**; dividing by the recall gives"
        f" a rough upper estimate.", "",
        "## 2. Overall", "",
        f"VD translations 1601–1800 in searchable years: **{len(tot_v)}**; announced in the MK: **{int(tot_v.in_mk.sum())}**"
        f" ({pct(tot_v.in_mk.sum(), len(tot_v))}; linked {int((tot_v.status == 'linked').sum())}, implicit"
        f" {int((tot_v.status == 'implicit').sum())}). MK translation editions announced 1601–1801: **{len(tot_e)}**;"
        f" with a VD record: **{int(tot_e.linked.sum())}** ({pct(tot_e.linked.sum(), len(tot_e))}).", "",
        "## 3. By decade", "", md(T), "",
        "## 4. By source language", "",
        "VD: first original language (041 $h); MK: pass B's source language (stated or inferred).", "", md(TL), "",
        "## 5. By place of printing (the ten most frequent VD places)", "", md(TP), "",
        "## Caveats", "",
        "- Link recall is well below 100% (section 1), more so for short or generic titles and garbled OCR; small"
        " cells are noisy.",
        "- \"In the MK\" means announced at the Leipzig/Frankfurt fairs *and* findable in our OCR. Catalogue years"
        " without OCR are excluded; within a year, OCR gaps and catalogue sections not yet read (e.g. Latin lists in"
        " the early catalogues) lower the share.",
        "- MK editions include translations into Latin, French etc.; VD records include translations printed in"
        " German lands into any language.",
        "- VD translation status depends on the original-language field (completeness varies by library).",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"recall {recall:.0%} on {len(both)}; VD in MK {pct(tot_v.in_mk.sum(), len(tot_v))} of {len(tot_v)}; "
          f"MK in VD {pct(tot_e.linked.sum(), len(tot_e))} of {len(tot_e)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
