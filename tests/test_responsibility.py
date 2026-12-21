"""Who did what (D60): every file in data/gold has an agent, and every agent and role is known."""
import pytest
from pathlib import Path

import pandas as pd

pytestmark = pytest.mark.needs_data('data/agents.csv', 'data/responsibility.csv')

ROOT = Path(__file__).resolve().parents[1]
ROW_AGENT = ("labelled_by", "decided_by", "verdict_by", "by")


def _agents():
    a = pd.read_csv(ROOT / "data" / "agents.csv", dtype=str).fillna("")
    names = {n for r in a.itertuples() for n in [r.agent_id, *r.aliases.split("|")] if n}
    return set(a.agent_id), names


def test_every_gold_file_has_an_agent():
    resp = pd.read_csv(ROOT / "data" / "responsibility.csv", dtype=str).fillna("")
    listed = set(resp.path)
    files = [p for p in (ROOT / "data" / "gold").rglob("*") if p.suffix in (".csv", ".txt", ".numbers")]
    missing = [str(p.relative_to(ROOT)) for p in files if str(p.relative_to(ROOT)) not in listed]
    assert not missing, f"add these to data/responsibility.csv (who made them, in which role): {missing}"


def test_row_level_agents_are_known():
    _, names = _agents()
    for p in (ROOT / "data" / "gold").rglob("*.csv"):
        head = pd.read_csv(p, dtype=str, nrows=0).columns
        for col in (c for c in head if c in ROW_AGENT):
            vals = {v for x in pd.read_csv(p, dtype=str, usecols=[col])[col].dropna() for v in x.split("+")}  # joint
            assert vals <= names, f"{p.name}: {col} has agents not in data/agents.csv: {vals - names}"


def test_responsibility_rows_are_valid():
    ids, _ = _agents()
    roles = set(pd.read_csv(ROOT / "data" / "roles.csv", dtype=str).role)
    resp = pd.read_csv(ROOT / "data" / "responsibility.csv", dtype=str).fillna("")
    for r in resp.itertuples():
        assert (ROOT / r.path).exists(), f"{r.path} does not exist"
        assert r.role in roles, f"{r.path}: unknown role {r.role}"
        if r.agent.startswith("script:"):
            assert (ROOT / r.agent[7:]).exists(), f"{r.path}: script {r.agent} not found"
        else:
            assert r.agent.startswith("model:") or r.agent in ids, f"{r.path}: unknown agent {r.agent}"
