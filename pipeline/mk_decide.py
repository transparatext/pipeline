"""M2: final decision per signal line from the two pass-A models plus the tie-breaker.

    uv run python -m pipeline.mk_decide

Rule (D27): if DeepSeek and Haiku agree on the kind (bilingual = translation, D23) -> that kind (`agreed`).
Otherwise (disputed, or one model skipped the line):
  - if any of the three models (DeepSeek, Haiku, tie-breaker GPT-5.6 Luna) says translation -> translation,
    `borderline` = True ("when in doubt, keep"); basis `tiebreak` if the tie-breaker sided with that, else `any_model`;
  - else the tie-breaker's kind if it matches one of the two (`tiebreak`), else `unresolved`.
David's labels (all MK label sheets, adjudications applied) override the models: basis `david`; borderline only
if his note calls it a borderline case. The line range: the models' union (range disputes go to the boundary rules).

Inputs: data/interim/mk_compare_full_v4.csv, mk_entries_v4_gpt-5.6-luna.csv; output: mk_decisions_v4.csv
"""
from __future__ import annotations

import json

import pandas as pd

from pipeline.llm import ROOT
from pipeline.mk_compare import per_signal_line
from pipeline.mk_score import load_gold
from pipeline.mk_variant import SFX, catalogue_of, windows_path

WINDOWS = windows_path()

D = ROOT / "data" / "interim"
YES = {"translation", "bilingual"}
GOLD = ROOT / "data" / "gold"
LABELS = ["mk_labels_v1.csv", "mk_labels_heldout_v1.csv", "mk_labels_tiebreak_v1.csv"]


def norm(k: str) -> str:
    return "translation" if k == "bilingual" else k


def main() -> None:
    windows = {w["window_id"]: w for w in map(json.loads, WINDOWS.open(encoding="utf-8"))}
    c = pd.read_csv(D / f"mk_compare_full_v4{SFX}.csv", dtype=str, low_memory=False).fillna("")
    c["signal_line"] = c.signal_line.astype(int)
    tb = pd.read_csv(D / f"mk_entries_v4_gpt-5.6-luna{SFX}.csv", dtype=str, low_memory=False).fillna("")
    t = per_signal_line(tb[tb.window.isin(set(c[c.decision.isin(["REVIEW", "SKIPPED"])].window))], windows)
    t["signal_line"] = t.signal_line.astype(int)
    c = c.merge(t[["window", "signal_line", "kind"]].rename(columns={"kind": "kind_t"}),
                on=["window", "signal_line"], how="left").fillna({"kind_t": ""})

    def decide(r):
        if r.decision not in ("REVIEW", "SKIPPED"):
            return norm(r.decision), "agreed"
        votes = [norm(k) for k in (r.kind_a, r.kind_b) if k not in ("", "unassigned")]
        if "translation" in votes + [norm(r.kind_t)]:
            return "translation", "tiebreak" if norm(r.kind_t) == "translation" else "any_model"
        if norm(r.kind_t) in votes:
            return norm(r.kind_t), "tiebreak"
        return "", "unresolved"

    c[["final_kind", "basis"]] = c.apply(lambda r: pd.Series(decide(r)), axis=1)
    c["borderline"] = (c.basis != "agreed") & (c.final_kind == "translation")
    labels = pd.concat([load_gold(GOLD / f) for f in LABELS])
    labels["kind_david"] = labels.label_kind.str.lower().str.strip().map(norm)
    labels = labels[labels.kind_david.isin(YES | {"exercise_book", "about_translation", "not_translation", "noise"})]
    labels["border_david"] = labels.note.str.contains("borderline", case=False)
    c = c.merge(labels[["window", "signal_line", "kind_david", "border_david"]].drop_duplicates(
        ["window", "signal_line"], keep="last"), on=["window", "signal_line"], how="left")
    hit = c.kind_david.notna()
    c.loc[hit, "final_kind"] = c.loc[hit, "kind_david"]
    c.loc[hit, "basis"] = "david"
    c.loc[hit, "borderline"] = c.loc[hit, "border_david"].astype(bool) & c.loc[hit, "final_kind"].eq("translation")
    c["is_translation"] = c.final_kind.isin(YES)
    c["bilingual"] = c.kind_a.eq("bilingual") | c.kind_b.eq("bilingual")
    c["catalogue"] = c.window.map(catalogue_of)
    c["year"] = c.catalogue.str[:4].astype(int)
    cols = ["window", "catalogue", "year", "signal_line", "start_line", "end_line", "final_kind", "basis",
            "is_translation", "borderline", "bilingual", "range_disputed", "kind_a", "kind_b", "kind_t",
            "source_language_inferred_a", "source_language_inferred_b", "target_language_a",
            "entry_text_a", "entry_text_b"]
    c[[x for x in cols if x in c.columns]].to_csv(D / f"mk_decisions_v4{SFX}.csv", index=False, lineterminator="\n")
    print(c.basis.value_counts().to_dict())
    print("borderline translations:", int(c.borderline.sum()), "| translations:", int(c.is_translation.sum()))
    print("final kinds:", c.final_kind.replace("", "UNRESOLVED").value_counts().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
