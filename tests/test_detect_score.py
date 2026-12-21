"""scripts.detect_score: pool weighting (each answered book stands for its pool) and the answer codes."""
import pandas as pd

from scripts.detect_score import answer, weighted


def test_answer_codes():
    assert [answer(x) for x in ("Yes", "ja", "n", "0", "?", "", " x ")] == ["yes", "yes", "no", "no", "?", "", "yes"]


def test_weighted_precision_recall():
    # flagged pool 100 (4 answered: 3 yes), unflagged pool 900 (3 answered: 1 yes)
    rows = pd.DataFrame({"model_says": ["tp_broad"] * 4 + ["no_block"] * 3,
                         "truth": ["yes", "yes", "yes", "no", "yes", "no", "no"]})
    rows["pred"] = rows.model_says == "tp_broad"
    e = weighted(rows, {"tp_broad": 100, "no_block": 900}, "pred")
    assert round(e["tp"]) == 75 and round(e["fp"]) == 25 and round(e["fn"]) == 300
    assert abs(e["precision"] - 0.75) < 1e-9 and abs(e["recall"] - 75 / 375) < 1e-9
