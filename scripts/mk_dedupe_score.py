"""Score the M2 dedupe rules and the three judge models against David's 60 verdicts (2026-11-29/30).

    uv run python -m scripts.mk_dedupe_score

Input: David's sheet as he saved it, `data/gold/mk_dedupe_DK_comments.numbers` (Apple Numbers; short codes
E / T / W / D / ? and notes). It is copied, mapped to the full labels, into the `david` / `note` columns of
`data/gold/mk_dedupe_todo.csv` (the .numbers file stays as the original). Then:
- the rules' proposal (`data/interim/mk_dedupe_todo_key.csv`) and each model's verdict
  (`data/interim/mk_dedupe_judge_v1_<model>.csv`) are compared with David's verdict on the pairs he decided
  (not `unclear`);
- exact agreement on the five labels, and agreement on what the clusters need, level by level: "same edition?",
  "same translation or closer?", "same work or closer?" — with over-merges (says closer than David) and
  under-merges counted apart, since an over-merge loses a book and an under-merge only leaves a duplicate.
Output: reports/mk_dedupe_score.md.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
NUMBERS = ROOT / "data/gold/mk_dedupe_DK_comments.numbers"
TODO = ROOT / "data/gold/mk_dedupe_todo.csv"
KEY = ROOT / "data/interim/mk_dedupe_todo_key.csv"
REPORT = ROOT / "reports/mk_dedupe_score.md"
MODELS = ["deepseek-v4-flash", "claude-haiku-5.5", "gpt-5.6-luna"]
CODE = {"E": "same_edition", "T": "same_translation", "W": "same_work", "D": "different", "?": "unclear"}
PROPOSED = {"edition": "same_edition", "translation": "same_translation", "work": "same_work", "near": "unclear"}
RANK = {"same_edition": 3, "same_translation": 2, "same_work": 1, "different": 0}


def import_numbers() -> pd.DataFrame:
    from numbers_parser import Document
    rows = Document(str(NUMBERS)).sheets[0].tables[0].rows(values_only=True)
    n = pd.DataFrame(rows[1:], columns=rows[0])
    n["pair"] = n.pair.map(lambda x: str(int(float(x))))
    n["david"] = n.david.fillna("").astype(str).str.strip().str.upper().map(lambda c: CODE.get(c, ""))
    n["note"] = n.note.fillna("").astype(str).replace("nan", "")
    todo = pd.read_csv(TODO, dtype=str, keep_default_na=False)
    assert list(todo.pair) == list(n.pair) and list(todo.a) == list(n.a), "sheet and .numbers differ in pairs"
    todo["david"], todo["note"] = n.david.values, n.note.values
    todo.to_csv(TODO, index=False, lineterminator="\n")
    return todo


def md(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    return "\n".join(lines + ["| " + " | ".join(str(x) for x in r) + " |" for r in df.itertuples(index=False)])


def main() -> None:
    todo = import_numbers()
    x = todo[["pair", "david", "note"]].copy()
    key = pd.read_csv(KEY, dtype=str, keep_default_na=False)
    x = x.merge(key[["pair", "proposed", "why"]], on="pair", how="left")
    x["rules"] = x.proposed.map(PROPOSED)
    for m in MODELS:
        v = pd.read_csv(ROOT / f"data/interim/mk_dedupe_judge_v1_{m}.csv", dtype=str, keep_default_na=False)
        x = x.merge(v[["pair", "verdict"]].rename(columns={"verdict": m}), on="pair", how="left")
    extra = []
    for m in MODELS:   # prompt v2 runs, where they exist (in-sample: v2 was written from these 60 pairs)
        f = ROOT / f"data/interim/mk_dedupe_judge_v2_{m}.csv"
        if f.exists():
            v = pd.read_csv(f, dtype=str, keep_default_na=False)
            x = x.merge(v[["pair", "verdict"]].rename(columns={"verdict": f"{m} v2"}), on="pair", how="left")
            extra.append(f"{m} v2")
    votes = x[MODELS].apply(lambda r: r.value_counts().idxmax() if r.value_counts().max() >= 2 else "unclear", axis=1)
    x["models_majority"] = votes
    judges = ["rules", *MODELS, "models_majority", *extra]
    lab = x[x.david.isin(RANK)]
    rows = []
    for j in judges:
        ok = (lab[j] == lab.david).sum()
        r = {"judge": j, "exact": f"{ok}/{len(lab)} ({ok / len(lab):.0%})"}
        for lv, name in ((3, "same edition?"), (2, "translation or closer?"), (1, "work or closer?")):
            jr = lab[j].map(lambda v: RANK.get(v, -1))
            dr = lab.david.map(RANK)
            decided = jr >= 0
            agree = ((jr >= lv) == (dr >= lv))[decided].sum()
            over = ((jr >= lv) & (dr < lv))[decided].sum()
            under = ((jr < lv) & (dr >= lv))[decided].sum()
            r[name] = f"{agree}/{int(decided.sum())} (over {over}, under {under})"
        r["says unclear"] = int((~lab[j].isin(RANK)).sum())
        rows.append(r)
    S = pd.DataFrame(rows)
    conf = pd.crosstab(lab.david, lab.rules.fillna("-"), rownames=["David"], colnames=["rules"])
    conf_m = pd.crosstab(lab.david, lab["claude-haiku-5.5"].fillna("-"), rownames=["David"], colnames=["Haiku"])
    notes = x[x.note != ""][["pair", "david", "rules", "note"]]
    REPORT.write_text("\n".join([
        "# Dedupe: rules and models vs David (`scripts/mk_dedupe_score.py`)", "",
        f"David's verdicts on the 60-pair blind sheet: {x.david.value_counts().to_dict()} "
        f"(blank = not decided). Scored on the {len(lab)} pairs he decided.", "",
        "Columns per level: does the judge put the pair at that level or closer, as David does? *over* = the judge"
        " merges where David does not (loses a book), *under* = the judge keeps apart what David merges (leaves a"
        " duplicate).", "",
        md(S), "",
        "Judges marked *v2* use prompt `mk_dedupe_v2`, written from these 60 verdicts and notes: their score here"
        " is in-sample (optimistic); the fresh blind sheet `data/gold/mk_dedupe_check_v2.csv` is the real test.", "",
        "## Rules vs David", "", md(conf.reset_index()), "",
        "## Haiku 5.5 vs David", "", md(conf_m.reset_index()), "",
        "## David's notes", "", md(notes), "",
    ]) + "\n" + score_check() + score_v3() + score_v4(), encoding="utf-8")
    print(S.to_string(index=False))
    print(score_check())
    print(score_v3())
    print(score_v4())


CHECK = ROOT / "data/gold/mk_dedupe_check_v2.csv"
CHECK_KEY = ROOT / "data/interim/mk_dedupe_check_v2_key.csv"
UNCERTAIN = ROOT / "data/interim/mk_dedupe_judge_v2_gpt-5.6-luna_uncertain.csv"


def score_check() -> str:
    """The fresh blind sheet (D35): Luna v2 vs David, per verdict stratum and weighted by how often Luna gives each
    verdict on the uncertain pairs (the sheet samples strata equally). Short codes E/T/W/D/? accepted."""
    if not CHECK.exists():
        return ""
    c = pd.read_csv(CHECK, dtype=str, keep_default_na=False)
    c["david"] = c.david.str.strip().map(lambda v: CODE.get(v.upper(), v))
    c = c[c.david != ""]
    if c.empty:
        return "\n## Fresh blind check of v2 (`mk_dedupe_check_v2.csv`)\n\nNot labelled yet.\n"
    k = pd.read_csv(CHECK_KEY, dtype=str, keep_default_na=False)
    x = c.merge(k[["pair", "verdict"]], on="pair")
    lab = x[x.david.isin(RANK)]
    w = pd.read_csv(UNCERTAIN, dtype=str, keep_default_na=False).verdict.value_counts(normalize=True)
    rows = []
    for v, g in lab.groupby("verdict"):
        dr, jr = g.david.map(RANK), g.verdict.map(lambda t: RANK.get(t, -1))
        rows.append({"Luna v2 says": v, "share of uncertain pairs": f"{w.get(v, 0):.0%}", "pairs": len(g),
                     "David agrees": int((g.david == g.verdict).sum()),
                     "translation-level agrees": int(((jr >= 2) == (dr >= 2)).sum()),
                     "over-merges (translation)": int(((jr >= 2) & (dr < 2)).sum())})
    T = pd.DataFrame(rows)
    wexact = sum(w.get(r["Luna v2 says"], 0) * r["David agrees"] / r["pairs"] for r in rows) / max(
        sum(w.get(r["Luna v2 says"], 0) for r in rows), 1e-9)
    wtr = sum(w.get(r["Luna v2 says"], 0) * r["translation-level agrees"] / r["pairs"] for r in rows) / max(
        sum(w.get(r["Luna v2 says"], 0) for r in rows), 1e-9)
    return "\n".join(["", "## Fresh blind check of v2 (`mk_dedupe_check_v2.csv`)", "",
                       f"{len(lab)} pairs decided by David. Weighted by Luna's verdict shares: exact **{wexact:.0%}**,"
                       f" same translation or closer **{wtr:.0%}**.", "", md(T), ""])


V3_UNCERTAIN = ROOT / "data/interim/mk_dedupe_judge_v3_gpt-5.6-luna_uncertain.csv"
CHECK3 = ROOT / "data/gold/mk_dedupe_check_v3.csv"
CHECK3_KEY = ROOT / "data/interim/mk_dedupe_check_v3_key.csv"


def _tr(v: pd.Series) -> pd.Series:
    """same translation or closer (True / False; None for unclear)"""
    return v.map(lambda t: None if t not in RANK else RANK[t] >= 2)


READING3 = ROOT / "data/gold/mk_dedupe_check_v3_reading.csv"


def blind_views(y: pd.DataFrame) -> dict:
    """Score v3 and v2 on the blind sheet three ways (strict / tolerant / rule-adjusted, see score_v3). Per view and
    model: pairs scored, exact hits, translation-or-closer agreements, over- and under-merges at that level.
    Pairs judged `unclear` by a model count as misses, never as over- or under-merges."""
    r = pd.read_csv(READING3, dtype=str, keep_default_na=False) if READING3.exists() else pd.DataFrame(
        columns=["pair", "david_also", "rule_suggests"])
    y = y.merge(r[["pair", "david_also", "rule_suggests"]], on="pair", how="left").fillna("")
    sets = {
        "strict": y.david.map(lambda v: {v} if v in RANK else set()),
        "tolerant": y.david_also.map(lambda s: {CODE[t] for t in s.split()} - {"unclear"}),
        "rule-adjusted": [{CODE[s]} if s else ({v} if v in RANK else set())
                          for s, v in zip(y.rule_suggests, y.david)],
    }
    out = {}
    for view, accept in sets.items():
        res = {"n": int(sum(bool(a) for a in accept))}
        for m, col in (("v3", "verdict_v3"), ("v2", "verdict_v2")):
            c = {"exact": 0, "tr": 0, "over": 0, "under": 0}
            for v, acc in zip(y[col], accept):
                if not acc:
                    continue
                c["exact"] += v in acc
                if v not in RANK:
                    continue
                vt, gt = RANK[v] >= 2, {RANK[a] >= 2 for a in acc}
                c["tr"] += vt in gt
                c["over"] += vt and gt == {False}
                c["under"] += (not vt) and gt == {True}
            res[m] = c
        out[view] = res
    return out


def score_v3() -> str:
    """Prompt v3 (D44/D45). (1) In-sample: v3 on the 38 pairs of v2's check sheet (v3 was written from them).
    (2) The blind check: the pairs where v3 and v2 disagree (`mk_dedupe_check_v3.csv`, drawn at random from the ≈ 400
    pairs both judged, themselves a random sample of the uncertain pairs): whom David agrees with. (3) Estimate for all
    uncertain pairs: where v3 = v2, v2's accuracy on those pairs (from the 38-pair sheet, weighted by Luna's v2
    verdict shares as in D35); where they differ, v3's accuracy on the blind sheet."""
    if not V3_UNCERTAIN.exists():
        return ""
    v3 = pd.read_csv(V3_UNCERTAIN, dtype=str, keep_default_na=False).drop_duplicates(["a", "b"])
    out = ["", "## Prompt v3 (D44/D45)", ""]
    c = pd.read_csv(CHECK, dtype=str, keep_default_na=False)
    c["david"] = c.david.str.strip().map(lambda v: CODE.get(v.upper(), v))
    k2 = pd.read_csv(CHECK_KEY, dtype=str, keep_default_na=False)
    x = c.merge(k2[["pair", "a", "b", "verdict"]], on=["pair", "a", "b"]).merge(
        v3[["a", "b", "verdict"]].rename(columns={"verdict": "v3"}), on=["a", "b"], how="left")
    lab = x[x.david.isin(RANK) & x.v3.notna()]
    if len(lab):
        dt, t3 = _tr(lab.david), _tr(lab.v3)
        out += [f"**In-sample (v2's 38-pair sheet; v3 was written from it):** {len(lab)} pairs decided by David: v3 exact "
                f"{(lab.v3 == lab.david).sum()}, same translation or closer agrees {(t3 == dt).sum()}, translation-level "
                f"over-merges {int(((t3 == True) & (dt == False)).sum())} (v2: exact {(lab.verdict == lab.david).sum()}, "
                f"over-merges {int(((_tr(lab.verdict) == True) & (dt == False)).sum())}).", ""]
    if not CHECK3.exists():
        return "\n".join(out + ["Blind sheet of v3 ≠ v2 pairs: not drawn yet.", ""])
    s = pd.read_csv(CHECK3, dtype=str, keep_default_na=False)
    s["david"] = s.david.str.strip().map(lambda v: CODE.get(v.upper(), v))
    k = pd.read_csv(CHECK3_KEY, dtype=str, keep_default_na=False)
    y = s.merge(k, on=["pair", "a", "b"])
    n_both, n_diff = int(k.n_both.iloc[0]), int(k.n_diff.iloc[0])
    out.append(f"v3 differs from v2 on {n_diff} of {n_both} pairs ({n_diff / max(n_both, 1):.0%}).")
    if not (y.david.isin(RANK)).any():
        return "\n".join(out + ["Blind sheet of v3 ≠ v2 pairs: not labelled yet.", ""])
    views = blind_views(y)
    T = pd.DataFrame([{"view": v, "pairs": r["n"], "v3 exact": r["v3"]["exact"], "v2 exact": r["v2"]["exact"],
                       "v3 translation-or-closer agrees": r["v3"]["tr"], "v2 translation-or-closer agrees": r["v2"]["tr"],
                       "v3 over-merges": r["v3"]["over"], "v2 over-merges": r["v2"]["over"],
                       "v3 under-merges": r["v3"]["under"], "v2 under-merges": r["v2"]["under"]}
                      for v, r in views.items()])
    out += [f"**Blind sheet ({len(y)} pairs where v3 ≠ v2), three readings of David's labels** (he marked many calls "
            "as close; `mk_dedupe_check_v3_reading.csv` lists the levels each note allows and where a settled rule "
            "points elsewhere):", "",
            "- *strict*: David's first label, pairs he decided;",
            "- *tolerant*: right if any level his note allows (an over-merge only if v3 is closer than all of them);",
            "- *rule-adjusted*: the level a settled rule (D35/D44/D45) gives where it differs from his first label "
            "(Claude's reading, to be confirmed by David).", "", md(T), ""]
    if len(lab):
        # Anchor on v2's *blind* record on the random 38-pair sheet (weighted by verdict shares, as in D35), then add
        # what v3 changes: v3 differs from v2 only on `share` of pairs, and there the blind sheet measures both.
        # (Not v3's own score on the 38: v3 was written from them.)
        w = pd.read_csv(UNCERTAIN, dtype=str, keep_default_na=False).verdict.value_counts(normalize=True)
        by = lab.groupby("verdict")
        wsum = max(sum(w.get(v, 0) for v, _ in by), 1e-9)
        tr2 = sum(w.get(v, 0) * (_tr(h.verdict) == _tr(h.david)).mean() for v, h in by) / wsum
        ov2 = sum(w.get(v, 0) * ((_tr(h.verdict) == True) & (_tr(h.david) == False)).mean()
                  for v, h in by) / wsum
        share = n_diff / max(n_both, 1)
        est = [f"**Estimate on a random sample of uncertain pairs:** v2's blind record on the 38-pair sheet "
               f"(weighted): translation-or-closer {tr2:.0%}, over-merges {ov2:.1%} of pairs (≈ {ov2 * 38:.1f} per "
               f"38). v3 changes the verdict on {share:.0%} of pairs; on those the blind sheet gives the difference:",
               ""]
        for v, r in views.items():
            n = r["n"]
            d_tr = share * (r["v3"]["tr"] - r["v2"]["tr"]) / n
            d_ov = share * (r["v3"]["over"] - r["v2"]["over"]) / n
            est.append(f"- {v}: v3 translation-or-closer ≈ **{tr2 + d_tr:.0%}**, over-merges ≈ **{ov2 + d_ov:.1%}** "
                       f"(≈ {(ov2 + d_ov) * 38:.1f} per 38)")
        out += est + ["", "D35's bar, on a random blind sheet of 38: ≥ 85% and at most 2 over-merges (≈ 5%).", ""]
    return "\n".join(out)



CHECK4 = ROOT / "data/gold/mk_dedupe_check_v4.csv"
CHECK4_NUMBERS = ROOT / "data/gold/mk_dedupe_check_v4.numbers"
CHECK4_KEY = ROOT / "data/interim/mk_dedupe_check_v4_key.csv"
READING4 = ROOT / "data/gold/mk_dedupe_check_v4_reading.csv"


def import_check4() -> pd.DataFrame:
    """David's labels on the fresh random blind sheet (D48), from his .numbers file into the CSV's david / note."""
    c = pd.read_csv(CHECK4, dtype=str, keep_default_na=False)
    if CHECK4_NUMBERS.exists():
        from numbers_parser import Document
        rows = Document(str(CHECK4_NUMBERS)).sheets[0].tables[0].rows(values_only=True)
        n = pd.DataFrame(rows[1:], columns=rows[0])
        assert list(c.a) == list(n.a) and list(c.b) == list(n.b), "sheet and .numbers differ in pairs"
        c["david"] = n.david.fillna("").astype(str).str.strip().str.upper().map(lambda x: CODE.get(x, "")).values
        c["note"] = n.note.fillna("").astype(str).replace({"nan": "", "None": ""}).values
        c.to_csv(CHECK4, index=False, lineterminator="\n")
    return c


def score_v4() -> str:
    """The fair test (D48): 40 uncertain pairs drawn at random (none from the earlier sheets), labelled blind by
    David; v3 (the decision since D47) and the gates (D48) scored on them. Strict = David's label; tolerant = any
    level his note allows (`mk_dedupe_check_v4_reading.csv`, his own words quoted). `unclear` counts as a miss,
    never as an over- or under-merge; over / under are at the translation line (same translation or closer)."""
    c = import_check4()
    if not (c.david != "").any():
        return "\n## Random blind sheet v4\n\nNot labelled yet.\n"
    c["pair"] = c.pair.astype(str)
    v3 = pd.read_csv(V3_UNCERTAIN, dtype=str, keep_default_na=False).drop_duplicates(["a", "b"])
    k = pd.read_csv(CHECK4_KEY, dtype=str, keep_default_na=False)
    y = (c.merge(v3[["a", "b", "verdict"]].rename(columns={"verdict": "v3"}), on=["a", "b"], how="left")
          .merge(k[["a", "b", "gate_level", "confidence"]].rename(columns={"gate_level": "gates"}),
                 on=["a", "b"], how="left"))
    r = pd.read_csv(READING4, dtype=str, keep_default_na=False) if READING4.exists() else pd.DataFrame(
        columns=["pair", "david_also"])
    y = y.merge(r[["pair", "david_also"]], on="pair", how="left").fillna("")
    views = {"strict": y.david.map(lambda v: {v} if v in RANK else set()),
             "tolerant": [{CODE[t] for t in s.split()} if s else ({v} if v in RANK else set())
                          for s, v in zip(y.david_also, y.david)]}
    rows = []
    for view, accept in views.items():
        for j in ("v3", "gates"):
            n = ex = tr = over = under = unc = 0
            for v, acc in zip(y[j], accept):
                if not acc:
                    continue
                n += 1
                ex += v in acc
                if v not in RANK:
                    unc += 1
                    continue
                vt, gt = RANK[v] >= 2, {RANK[a] >= 2 for a in acc}
                tr += vt in gt
                over += vt and gt == {False}
                under += (not vt) and gt == {True}
            rows.append({"view": view, "judge": j, "pairs": n, "exact": ex,
                         "same translation or closer agrees": tr, "over-merges": over, "under-merges": under,
                         "says unclear": unc})
    T = pd.DataFrame(rows)
    hi = lambda j: [f"{p} ({v} / David {d})" for p, d, v in zip(y.pair, y.david, y[j])
                    if v in RANK and d in RANK and RANK[v] > RANK[d]]
    lo = lambda j: [f"{p} ({v} / David {d})" for p, d, v in zip(y.pair, y.david, y[j])
                    if v in RANK and d in RANK and RANK[v] < RANK[d]]
    return "\n".join(["", "## Random blind sheet v4 (the fair test, D48)", "",
                      f"40 uncertain pairs at random, labelled blind by David: {y.david.value_counts().to_dict()}. "
                      "Over / under at the translation line.", "", md(T), "",
                      f"- v3 closer than David (any level): {', '.join(hi('v3')) or 'none'}",
                      f"- v3 further apart than David: {', '.join(lo('v3')) or 'none'}",
                      f"- gates closer than David: {', '.join(hi('gates')) or 'none'}",
                      f"- gates further apart than David: {', '.join(lo('gates')) or 'none'}", ""])


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
