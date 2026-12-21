"""Every long run's status line carries an ETA and the cost (David, 2026-12-07)."""
import time

from pipeline.llm import progress


def test_progress_has_eta_and_cost():
    t0 = time.time() - 3600                      # one hour for 100 of 400
    line = progress(100, 400, t0, cost=0.5)
    assert line.startswith("100/400 (25%)") and "100/h" in line and "ETA 3.0 h" in line and "$0.500" in line


def test_progress_without_model_calls_says_so():
    line = progress(10, 20, time.time() - 60)
    assert "ETA 1 min" in line and "no model calls" in line


def test_progress_before_any_item_done():
    assert "ETA ?" in progress(0, 20, time.time())


def test_progress_projects_the_final_cost():
    line = progress(100, 400, time.time() - 3600, cost=0.5)
    assert "(≈ $2.00 at the end)" in line
    assert "at the end" not in progress(400, 400, time.time() - 60, cost=2.0)


def test_cost_flags_every_ten_dollars():
    from pipeline.costs import flags_after, kind_of
    assert flags_after(54.49, 0.4) == []
    assert len(flags_after(58.0, 13.0)) == 2                      # passed $60 and $70
    assert kind_of("detect", 2942, "2942 blocks") == "production"
    assert kind_of("code_m1", 98, "98 items") == "experiment"
    assert kind_of("mk_copy_judge", 3974, "mk_find_libs_all review sample: 3974 of 3974") == "production"


def test_pilot_stops_a_run_projected_over_its_budget(tmp_path, monkeypatch):
    import pipeline.llm as llm
    monkeypatch.setattr(llm, "RUNS", tmp_path)
    monkeypatch.setattr(llm, "_cost_status", lambda budget=None: 0.0)
    run = llm.Run("test", "m/x", "p", "v1", input_checksum="0", budget=1.0, planned=1000)
    run.meta.update(cost_usd=0.03, n_items=10)
    assert not run.over(1.0)                              # 10 items: still inside the pilot (needs 20)
    run.meta.update(cost_usd=0.06, n_items=20)
    assert run.over(1.0)                                  # projects to $3.00 > 1.2 × $1
    run.meta.update(cost_usd=0.01, n_items=20)
    assert not run.over(1.0)                              # projects to $0.50: fine
    run.meta.update(cost_usd=1.0, n_items=300)
    assert run.over(1.0)                                  # the budget itself
    run.out.close()
