"""The run tracker and the pilot gate (David, 2026-12-10): every run says what it is; a run checks its first 10%."""
import ast
import glob
from pathlib import Path

import pandas as pd
import pytest

from pipeline import pilot, runinfo

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def tracker(tmp_path, monkeypatch):
    monkeypatch.setattr(runinfo, "TRACKER", tmp_path / "tracker.csv")
    monkeypatch.setattr(runinfo, "RUNS_MD", tmp_path / "RUNS.md")
    monkeypatch.setattr(runinfo, "STATUS", tmp_path / "status.csv")
    monkeypatch.setattr(runinfo, "_hook_exit", lambda: None)
    monkeypatch.setattr(runinfo, "_stopped", False)
    runinfo._current.clear()
    rows = [{"id": "old", "status": "done", "kind": "new", "what": "Did it before.",
                 "command": "uv run python -m pipeline.tp_texts --corpus vd17 --bounds m"},
            {"id": "vd17-redo", "status": "waiting", "kind": "redo", "what": "Builds VD17 again.", "replaces": "old",
                 "why": "D64", "next": "mint-ids",
                 "command": "caffeinate -i uv run python -m pipeline.tp_texts --corpus vd17 --redo --bounds m"},
            {"id": "survey", "status": "waiting", "kind": "new", "what": "Surveys.",
                 "command": 'uv run python -m resolver.survey_all --source mk --providers "A B,C" --revolume'}]
    pd.DataFrame(rows).reindex(columns=runinfo.COLS).astype(object).fillna("").to_csv(runinfo.TRACKER, index=False)
    return runinfo.TRACKER


def test_a_planned_run_explains_itself_and_is_marked_running_then_done(tracker):
    said = []
    row = runinfo.announce("doc.", "pipeline.tp_texts", ["--redo", "--corpus", "vd17", "--bounds", "m"], said.append)
    assert row["id"] == "vd17-redo"
    assert "Builds VD17 again." in said[0] and any("replaces: old" in s and "D64" in s for s in said)
    assert any("next: mint-ids" in s for s in said)
    t = runinfo.load().set_index("id")
    assert t.at["vd17-redo", "status"] == "running" and t.at["old", "status"] == "done"
    runinfo._finish()
    assert runinfo.load().set_index("id").at["vd17-redo", "status"] == "done"
    assert runinfo.plan().set_index("id").at["vd17-redo", "status"] == "waiting"   # the plan is never written by runs
    runinfo.render()
    assert "vd17-redo" in runinfo.RUNS_MD.read_text(encoding="utf-8")


def test_quoted_arguments_match_and_other_runs_fall_back_to_the_docstring(tracker):
    said = []
    assert runinfo.announce("x", "resolver.survey_all",
                            ["--source", "mk", "--providers", "A B,C", "--revolume"], said.append)["id"] == "survey"
    said.clear()
    assert runinfo.announce("Does a thing. More text.", "pipeline.other", ["--x"], said.append) == {}
    assert said == ["WHAT THIS IS [pipeline.other, not a planned run in RUNS.md]: Does a thing."]
    assert runinfo.announce("x", "pipeline.tp_texts", ["--help"], said.append) == {}


def test_a_failed_pilot_marks_the_run_stopped(tracker, tmp_path):
    runinfo.announce("x", "pipeline.tp_texts", ["--corpus", "vd17", "--redo", "--bounds", "m"], lambda _: None)
    checks = [pilot.Check("pages fetched", "1 of 2", False, "≥ 95%"), pilot.Check("volumes", "x", False, "≤ 10%", "warn")]
    assert not pilot.judge(checks, ["sample"], tmp_path / "run", 2, 20, False, log=lambda _: None)
    runinfo._finish()
    assert runinfo.load().set_index("id").at["vd17-redo", "status"] == "stopped"
    assert "FAIL" in (tmp_path / "run" / "pilot.md").read_text(encoding="utf-8")


def test_a_stopped_pilot_exits_non_zero_so_a_chain_stops(tracker, tmp_path, monkeypatch):
    """2026-12-16: chains like `detect && reflects && tp_texts` went on after a stopped pilot (main() returned)."""
    for module, argv in (("pipeline.tp_texts", ["--corpus", "vd17", "--redo", "--bounds", "m"]),
                         ("pipeline.not_planned", [])):                     # tracked or not
        monkeypatch.setattr(runinfo, "_stopped", False)
        runinfo._current.clear()
        with pytest.raises(SystemExit) as e:
            with runinfo.announce("x", module, argv, lambda _: None):
                pilot.judge([pilot.Check("pages", "1 of 2", False, "≥ 95%")], [], tmp_path / "run", 2, 20, False,
                            log=lambda _: None)
        assert e.value.code == 3
    monkeypatch.setattr(runinfo, "_stopped", False)
    with runinfo.announce("x", "pipeline.not_planned", [], lambda _: None):   # a passed pilot ends normally
        assert pilot.judge([pilot.Check("pages", "2 of 2", True, "≥ 95%")], [], tmp_path / "run", 2, 20, False,
                           log=lambda _: None)


def test_pilot_size_and_verdicts(tmp_path):
    assert (pilot.size(10), pilot.size(100), pilot.size(3913), pilot.size(50_000)) == (10, 20, 391, 400)
    warn = [pilot.Check("volumes", "x", False, "≤ 10%", "warn")]
    assert pilot.judge(warn, [], tmp_path, 1, 10, False, log=lambda _: None)
    assert not pilot.judge(warn, [], tmp_path, 1, 10, True, log=lambda _: None)


def test_every_runnable_script_announces_itself():
    """David's rule (2026-12-10): a script that runs says what it is when it starts."""
    missing = []
    for f in glob.glob(str(ROOT / "pipeline" / "*.py")) + glob.glob(str(ROOT / "resolver" / "*.py")) + \
            glob.glob(str(ROOT / "scripts" / "*.py")) + glob.glob(str(ROOT / "public" / "prototype" / "*.py")):
        src = Path(f).read_text(encoding="utf-8")
        runnable = '__name__ == "__main__"' in src and not f.endswith("runinfo.py")
        if runnable and ("with announce(__doc__):" not in src or not ast.get_docstring(ast.parse(src))):
            missing.append(Path(f).name)
    assert not missing, f"no `with announce(__doc__):` or no docstring: {missing}"


def test_the_real_tracker_is_well_formed():
    t = runinfo.load()
    assert t.id.is_unique and set(t.status) <= set(runinfo.STATUS_ORDER)
    assert (t.what.str.len() > 10).all()


def test_an_argparse_error_or_exit_code_marks_the_run_stopped(tracker):
    """Tab 3, 2026-12-10: `--accept` without `--model` died in argparse; the tracker must not call that done."""
    with pytest.raises(SystemExit), runinfo.announce("x", "pipeline.tp_texts",
                                                      ["--corpus", "vd17", "--redo", "--bounds", "m"], lambda _: None):
        raise SystemExit(2)
    runinfo._finish()
    t = runinfo.load().set_index("id")
    assert t.at["vd17-redo", "status"] == "stopped" and "exit 2" in t.at["vd17-redo", "notes"]


def test_a_clean_exit_marks_the_run_done(tracker):
    with pytest.raises(SystemExit), runinfo.announce("x", "pipeline.tp_texts",
                                                      ["--corpus", "vd17", "--redo", "--bounds", "m"], lambda _: None):
        raise SystemExit(0)
    runinfo._finish()
    assert runinfo.load().set_index("id").at["vd17-redo", "status"] == "done"


def test_a_killed_run_is_marked_stopped(tracker):
    """2026-12-14: `pkill -f` (SIGTERM) left the generic surveys `running` in RUNS.md; a kill must read as stopped."""
    import signal
    saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    with pytest.raises(SystemExit) as e, runinfo.announce("x", "pipeline.tp_texts",
                                                          ["--corpus", "vd17", "--redo", "--bounds", "m"], lambda _: None):
        try:
            runinfo._on_term(signal.SIGTERM, None)
        finally:
            for s, h in saved.items():
                signal.signal(s, h)
    assert e.value.code == 128 + signal.SIGTERM
    runinfo._finish()
    t = runinfo.load().set_index("id")
    assert t.at["vd17-redo", "status"] == "stopped" and "SIGTERM" in t.at["vd17-redo", "notes"]


def test_a_budget_stop_marks_the_run_stopped(monkeypatch):
    """2026-12-16: mk_mdz_detect stopped at its budget pilot but exited 0, so its chain went on without its answers."""
    from types import SimpleNamespace

    from pipeline import llm
    monkeypatch.setattr(runinfo, "_stopped", False)
    monkeypatch.setattr(llm, "log", lambda *_: None)
    fake = SimpleNamespace(meta={"cost_usd": 1.2, "n_items": 10}, planned=100, _said=False)
    assert llm.Run.over(fake, 1.0)
    assert runinfo._stopped


def test_tp_texts_refuses_unanswered_detection(tmp_path, monkeypatch):
    """2026-12-16: an MK rebuild would have read a detection file with 98% of its blocks unanswered."""
    from pipeline import tp_texts
    monkeypatch.setattr(tp_texts, "INTERIM", tmp_path)
    monkeypatch.setitem(tp_texts.SOURCES, "zz", [("zz_detect", "zz_pages", "zz_books")])
    pd.DataFrame({"is_paratext": [True] * 10 + [None] * 90}).to_csv(tmp_path / "zz_detect_blocks.csv", index=False)
    with pytest.raises(SystemExit, match="90 of 100 blocks"):
        tp_texts.check_answered("zz")
    pd.DataFrame({"is_paratext": [True, False] * 50}).to_csv(tmp_path / "zz_detect_blocks.csv", index=False)
    tp_texts.check_answered("zz")
