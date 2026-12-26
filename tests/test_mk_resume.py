"""D26: resume safety for long runs — truncated last line repaired, changed inputs refused, columns aligned."""
import pandas as pd
import pytest

from pipeline import mk_entries as mk


def test_repair_truncated_tail(tmp_path):
    f = tmp_path / "out.csv"
    f.write_text('window,kind,entry_text\nw1,translation,"ok"\nw2,translation,"cut off mid', encoding="utf-8")
    mk.repair_tail(f)
    assert list(pd.read_csv(f).window) == ["w1"]


def test_changed_prompt_is_refused(tmp_path):
    f = tmp_path / "out.csv"
    f.write_text("window\nw1\n", encoding="utf-8")
    mk.check_inputs(f, "p1", "w1", force=False)          # first run: stamp written
    mk.check_inputs(f, "p1", "w1", force=False)          # same inputs: fine
    with pytest.raises(SystemExit):
        mk.check_inputs(f, "p2", "w1", force=False)      # prompt changed: refuse
    mk.check_inputs(f, "p2", "w1", force=True)           # deliberate override


def test_align_columns(tmp_path):
    f = tmp_path / "out.csv"
    pd.DataFrame({"window": ["w1"], "kind": ["translation"]}).to_csv(f, index=False)
    mk.align_columns(f)
    assert list(pd.read_csv(f).columns) == mk.COLUMNS
