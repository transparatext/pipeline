"""Per-folder budgets (P-D1): each data folder's `budget.toml` sets who pays and the aim; the defaults hold without
one; `--across` puts folders side by side."""
import datetime as dt

import pytest

from pipeline import costs

HEAD = ("run_id,date,stage,model,prompt_version,codebook_version,n_items,input_tokens,output_tokens,cost_usd,"
        "estimate_usd,notes\n")


def _folder(tmp_path, name, rows, toml=None):
    f = tmp_path / name
    (f / "reports").mkdir(parents=True)
    now = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    (f / "reports" / "costs.csv").write_text(
        HEAD + "".join(f"r{i},{now},detect,m/x,p1,,600,1,1,{c},,\n" for i, c in enumerate(rows)), encoding="utf-8")
    if toml:
        (f / "budget.toml").write_text(toml, encoding="utf-8")
    return f


def _point(monkeypatch, f):
    monkeypatch.setattr(costs, "COSTS", f / "reports" / "costs.csv")
    monkeypatch.setattr(costs, "BUDGET", f / "budget.toml")


def test_defaults_without_budget_file(tmp_path):
    b = costs.folder_budget(tmp_path / "budget.toml")
    assert b == costs.DEFAULTS | {}


def test_budget_file_names_the_payer_and_period(tmp_path, monkeypatch):
    f = _folder(tmp_path, "movement-italian", [3.0, 4.5], 'payer = "Marco"\naim_usd = 6\naim_per = "month"\n')
    _point(monkeypatch, f)
    lines = costs.status_line(remote=False)
    assert "month" in lines[0] and "paid by Marco" in lines[0] and "$7.50 of the $6 aim" in lines[0]
    assert any("COST WARNING" in x and "Marco agreed" in x for x in lines)


def test_ask_over_line_and_flag_step(tmp_path, monkeypatch):
    f = _folder(tmp_path, "m", [1.0], 'payer = "Ana"\nask_over_usd = 2\nflag_every_usd = 5\n')
    _point(monkeypatch, f)
    assert any("over $2: Ana agrees" in x for x in costs.status_line(budget=3.0, remote=False))
    assert costs.flags_after(4.0, 2.0) and not costs.flags_after(1.0, 2.0)


def test_bad_period_refused(tmp_path):
    (tmp_path / "budget.toml").write_text('aim_per = "fortnight"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        costs.folder_budget(tmp_path / "budget.toml")


def test_across_puts_folders_side_by_side(tmp_path):
    a = _folder(tmp_path, "movement-german", [10.0, 15.0], 'payer = "David"\n')
    b = _folder(tmp_path, "movement-italian", [1.0], 'payer = "Marco"\naim_usd = 10\naim_per = "month"\n')
    out = costs.across([a, b, tmp_path / "empty"])
    assert "| movement-german | David | $25.00 |" in out and "(over)" in out.splitlines()[2]
    assert "| movement-italian | Marco | $1.00 |" in out and "a month" in out
    assert "| empty | whoever pays for the key | $0.00 |" in out
