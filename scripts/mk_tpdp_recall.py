"""M2 recall on David's 473: does the Messkatalog pipeline (pass A -> boundaries -> pass B) find the translations the
dissertation took from the decade-year catalogues (t = 1750 … 1830: the Easter and Michaelmas catalogues of that
year)? Where it does not, where was the item lost?

    uv run python -m scripts.mk_tpdp_recall

Matching (no model): TPDP title against the pass-B record's title (key similarity / containment, or >= 75% of the
TPDP title's content words in the entry text), author surname checked fuzzily where TPDP names one.
Diagnosis of misses: the item's lines are located in the OCR by its title words (+ surname); then
- `passB_no`          pass B has the record but marked it is_translation = no
- `passA_not_translation`  a signal line there, decided "not a translation" in pass A (mk_decisions_v4)
- `no_signal`         located, but no translation signal line nearby (pass A never saw it)
- `not_located`       the title words were not found in the OCR of those two catalogues (OCR, wording, or
                      another catalogue year)
Outputs: data/interim/mk_tpdp_recall.csv, reports/mk_tpdp_recall.md.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import title_key
from pipeline.mk_bounds import catalogue
from pipeline.mk_segment import joined
from pipeline.mk_variant import pass_b_frame

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
FIELDS = ROOT / "data/interim/mk_fields_v6_deepseek-v4-flash.csv"
DECISIONS = ROOT / "data/interim/mk_decisions_v4.csv"
OUT = ROOT / "data/interim/mk_tpdp_recall.csv"
REPORT = ROOT / "reports/mk_tpdp_recall.md"
STOP = {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "eine", "einer",
        "eines", "zur", "zum", "über", "ueber", "uber", "für", "fuer", "nach", "durch", "einem", "sich", "auch", "dieser"}


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s).replace("ſ", "s").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.replace("ß", "ss")


def words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{4,}", fold(s)) if w not in STOP]


def surname(author: str) -> str:
    a = str(author or "").split(";")[0].split("&")[0].split(",")[0]
    a = re.sub(r"\(.*?\)?", " ", a).strip()
    if not a or fold(a) in ("anonymous", "anonym", "various", "nan", "?"):
        return ""
    w = re.findall(r"[^\W\d_]{3,}", a)
    return fold(w[-1]) if w else ""


def main_words(title: str, n: int = 6) -> list[str]:
    """Content words of the main title (before " : ", "...", " oder "), at most n."""
    t = re.split(r"\s:\s|\.\.\.|…|\s+oder\s+", str(title))[0]
    return words(t)[:n]


def stems(ws) -> set[str]:
    return {w[:5] for w in ws}


def fuzzy_in(w: str, hay: list[str]) -> bool:
    return any(w == h or (len(w) >= 5 and difflib.SequenceMatcher(None, w, h).ratio() >= 0.8) for h in hay)


def score(tp_title: str, sn: str, rec) -> float:
    ka, kb = title_key(tp_title), title_key(rec.title_norm or rec.title)
    s = 0.0
    if ka and kb:
        short, long_ = sorted((ka, kb), key=len)
        s = 0.95 if len(short) >= 12 and short[:25] in long_ else difflib.SequenceMatcher(None, ka[:80], kb[:80]).ratio()
    tw, hay = main_words(tp_title), stems(words(rec.entry_text))
    names = words(" ".join((rec.author, rec.author_norm, rec.heading, rec.entry_text[:160])))
    sn_ok = bool(sn) and (fuzzy_in(sn, names) or sn[:5] in stems(names))
    if len(tw) >= 1:
        share = sum(w[:5] in hay for w in tw) / len(tw)
        if share >= 0.8 and (sn_ok or not sn) and len(tw) >= 2:
            s = max(s, 0.9)
        elif share >= 0.6 and sn_ok:
            s = max(s, 0.88)
    if sn:   # penalize only an entry that names someone else (catalogues often name only the translator, or no one)
        s += 0.03 if sn_ok else (-0.15 if (rec.author or rec.author_norm) else -0.03)
    return min(round(s, 3), 1.0)


def locate(tp_title: str, sn: str, windows: list[tuple[str, int, set]]) -> tuple[str, int, float]:
    """Best place in the OCR of the item's catalogues: (catalogue, line, share of main-title word stems found)."""
    tw = stems(main_words(tp_title))
    if not tw:
        return "", -1, 0.0
    best = ("", -1, 0.0)
    for cat, i, st in windows:
        share = len(tw & st) / len(tw)
        if sn and sn[:5] not in st:
            share -= 0.25
        if share > best[2]:
            best = (cat, i, share)
    return best


def ocr_windows(cats: list[str]) -> list[tuple[str, int, set]]:
    out = []
    for c in cats:
        idx, txt = catalogue(c)
        for k in range(len(txt) - 2):
            out.append((c, idx[k], stems(words(joined(joined(txt[k], txt[k + 1]), txt[k + 2])))))
    return out


def main() -> None:
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db[db["TP ID (new)"].notna()].copy()
    f = pass_b_frame()                       # original run + supplement runs
    f = f[f.certainty != "none_returned"]
    for c in ("start_line", "end_line"):
        f[c] = f[c].str.replace(r"\.0$", "", regex=True).astype(int)
    dec = pd.read_csv(DECISIONS, dtype=str, keep_default_na=False, low_memory=False)
    dec["signal_line"] = dec.signal_line.astype(int)
    rows = []
    for t, items in db.groupby("t"):
        cats = [f"{int(t)}_Oster", f"{int(t)}_Michaelis"]
        recs = f[f.catalogue.isin(cats)]
        windows = ocr_windows(cats)
        for it in items.itertuples():
            title, sn = str(it.Title), surname(it.Author)
            sc = [(score(title, sn, r), r) for r in recs.itertuples()]
            sc.sort(key=lambda x: -x[0])
            row = {"tp_id": it._3, "t": int(t), "preface": it.Preface, "author": it.Author, "title": title}
            if sc and sc[0][0] >= 0.85:
                s, r = sc[0]
                row.update({"status": "found" if r.is_translation != "no" else "passB_no", "score": s,
                            "matched_by": "title",
                            "entry_id": r.entry_id, "book_no": r.book_no, "is_translation": r.is_translation,
                            "mk_title": r.title[:120], "borderline": r.borderline})
            else:
                cat, line, share = locate(title, sn, windows)
                row.update({"score": sc[0][0] if sc else "", "located_catalogue": cat, "located_line": line,
                            "located_share": round(share, 2)})
                tw = stems(main_words(title))
                cover = recs[(recs.catalogue == cat) & (recs.start_line <= line + 4) & (recs.end_line >= line - 1)]
                hit = [r for r in cover.itertuples()
                       if tw and len(tw & stems(words(r.title_norm or r.title))) / len(tw) >= 0.6]
                if share >= 0.75 and hit:
                    r = hit[0]
                    row.update({"status": "found" if r.is_translation != "no" else "passB_no", "matched_by": "location",
                                "entry_id": r.entry_id, "book_no": r.book_no, "is_translation": r.is_translation,
                                "mk_title": r.title[:120], "borderline": r.borderline})
                elif share < 0.6:
                    row["status"] = "not_located"
                else:
                    near = dec[(dec.catalogue == cat) & (dec.signal_line.between(line - 4, line + 6))]
                    if near.empty:
                        row["status"] = "no_signal"
                    elif (near.is_translation == "True").any():
                        row["status"] = "passB_unmatched"   # pass A kept it; pass B record not matched by title
                    else:
                        row["status"] = "passA_not_translation"
                        row["passA_kind"] = ";".join(sorted(set(near.final_kind)))
                    idx, txt = catalogue(cat)
                    k = idx.index(line)
                    row["located_text"] = " / ".join(txt[k:k + 3])[:200]
            rows.append(row)
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, lineterminator="\n")
    report(out)
    print(out.status.value_counts().to_dict())


def report(out: pd.DataFrame) -> None:
    n = len(out)
    pre = out[out.preface.astype(str).isin(["1", "1.0"])]
    order = ["found", "passB_no", "passB_unmatched", "passA_not_translation", "no_signal", "not_located"]
    tab = pd.DataFrame({"all": out.status.value_counts(), "Preface = 1": pre.status.value_counts()}
                       ).reindex(order).fillna(0).astype(int)
    by_t = pd.crosstab(out.t, out.status).reindex(columns=order, fill_value=0)

    def md(df):
        cols = [df.index.name or ""] + [str(c) for c in df.columns]
        return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] +
                         ["| " + " | ".join([str(i)] + [str(v) for v in r]) + " |" for i, r in zip(df.index, df.values)])
    found = (out.status == "found").sum()
    lines = [
        "# M2 recall on the 473 TPDP translations (`scripts/mk_tpdp_recall.py`)",
        "",
        "Each TPDP item should be in the Easter or Michaelmas catalogue of its decade year (`t`). Matched by rule to",
        "the pass-B records (title key / title words + author surname); misses traced back through the pipeline.",
        "",
        f"**Found as a translation: {found} of {n} ({found / n:.0%}); Preface = 1: "
        f"{(pre.status == 'found').sum()} of {len(pre)} ({(pre.status == 'found').mean():.0%}).**",
        "",
        md(tab),
        "",
        "`passB_unmatched` = pass A kept the line as a translation but no pass-B record matched the TPDP title (usually a",
        "matching problem: short or differently worded TPDP title). `not_located` = the title words were not found in",
        "the two catalogues' OCR (OCR damage, different wording, or the item came from another catalogue).",
        "",
        "## By catalogue decade",
        "",
        md(by_t),
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
