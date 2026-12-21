"""D26 for pass B: a failed batch is retried on the next run, finished entries are never redone or lost,
and a fatal API error (bad key, no credit) stops the run without losing what was saved."""
import sys

import pandas as pd
import pytest

from pipeline import llm
from pipeline import mk_fields as mf

ENTRIES = [{"entry_id": f"C:{i}-{i}", "catalogue": "C", "bounds_start": i, "bounds_end": i,
            "signal_lines": str(i), "borderline": "False", "basis": "agreed"} for i in range(20)]


def fake_answer(user):
    ids = [l.split()[2] for l in user.splitlines() if l.startswith("### entry")]
    recs = [{"entry_id": e, "books": [{**{f: "" for f in mf.TEXT}, **{f: False for f in mf.BOOL},
                                        "start_line": int(e.split(":")[1].split("-")[0]),
                                        "end_line": int(e.split("-")[-1]), "title": "Titel",
                                        "author_basis": "none", "source_language_basis": "none",
                                        "is_translation": "yes", "translator_role": "",
                                        "certainty": "certain"}]} for e in ids]
    return {"content": {"entries": recs}, "usage": {"cost": 0.001}, "model_served": "fake"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(mf, "load_entries", lambda: [dict(e) for e in ENTRIES])
    monkeypatch.setattr(mf, "shown_lines", lambda en: [(en["bounds_start"], "Titel. 8. Leipzig, Barth.")])
    monkeypatch.setattr(mf, "out_path", lambda model: tmp_path / "out.csv")
    monkeypatch.setattr(mf, "check_key", lambda: None)
    monkeypatch.setattr(llm, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(llm, "COSTS", tmp_path / "costs.csv")
    monkeypatch.setattr(mf, "load_prompt", lambda n, v: ("system", {}))
    return tmp_path


def run(monkeypatch, fake):
    monkeypatch.setattr(mf, "call", fake)
    monkeypatch.setattr(sys, "argv", ["mk_fields", "--model", "x/y", "--all", "--workers", "2", "--budget", "9"])
    mf.main()


def test_failed_batch_retried_and_nothing_lost(env, monkeypatch):
    calls = {"n": 0}

    def flaky(model, system, user, schema, **kw):
        calls["n"] += 1
        if "### entry C:0-0" in user:  # first batch fails (e.g. server error after retries)
            raise RuntimeError("HTTP 502 after 15 attempts")
        return fake_answer(user)

    run(monkeypatch, flaky)
    done = pd.read_csv(env / "out.csv", dtype=str)
    assert len(done) == 12 and "C:0-0" not in set(done.entry_id)  # 20 entries, batch of 8 lost

    run(monkeypatch, lambda model, system, user, schema, **kw: fake_answer(user))
    done = pd.read_csv(env / "out.csv", dtype=str)
    assert sorted(done.entry_id) == sorted(e["entry_id"] for e in ENTRIES)  # all, none twice


def test_fatal_error_stops_but_keeps_results(env, monkeypatch):
    def dies(model, system, user, schema, **kw):
        if "### entry C:8-8" in user:
            raise llm.FatalAPIError("HTTP 402 no credit")
        return fake_answer(user)

    monkeypatch.setattr(mf, "PER_CALL", 4)
    run(monkeypatch, dies)
    done = pd.read_csv(env / "out.csv", dtype=str)
    assert 0 < len(done) < 20 and "C:8-8" not in set(done.entry_id)


def test_drop_superseded_empty(tmp_path):
    import pandas as pd
    from pipeline.mk_fields import drop_superseded_empty
    f = tmp_path / "out.csv"
    pd.DataFrame({"entry_id": ["a", "b", "a", "c", "c"], "book_no": ["", "1", "1", "", ""],
                  "certainty": ["none_returned", "certain", "likely", "none_returned", "none_returned"]}
                 ).to_csv(f, index=False)
    drop_superseded_empty(f)
    d = pd.read_csv(f, dtype=str, keep_default_na=False)
    assert d.entry_id.tolist() == ["b", "a", "c"]          # a's placeholder gone, c kept once


def test_drop_stale(tmp_path):
    import pandas as pd
    from pipeline.mk_fields import drop_stale
    f = tmp_path / "out.csv"
    pd.DataFrame({"entry_id": ["s2:A:1-2", "s2:A:1-2", "s2:B:5-9"], "book_no": ["1", "2", "1"]}).to_csv(f, index=False)
    drop_stale(f, {"s2:A:1-2", "s2:C:3-4"})
    assert pd.read_csv(f, dtype=str).entry_id.tolist() == ["s2:A:1-2", "s2:A:1-2"]
