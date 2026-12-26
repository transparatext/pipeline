"""The IA fallback's --follow mode: picks up editions mk_k10_search appends while it runs, and stops when that run
has finished (or after the idle limit), without searching an edition twice."""
import json
import sys

import pandas as pd

from resolver import mk_ia_fallback as f

K10_COLS = ["edition_cluster", "translation_cluster", "cat_year", "status", "n_free_copies", "rec_id", "mk_author",
            "mk_translator", "mk_title", "mk_place", "k10plus_title", "records_searched", "records"]


def k10_row(ec: str, status: str = "probable", free: str = "0") -> dict:
    return {"edition_cluster": ec, "translation_cluster": ec, "cat_year": "1790", "status": status,
            "n_free_copies": free, "rec_id": "r" + ec, "mk_author": "A", "mk_translator": "", "mk_title": "T " + ec,
            "mk_place": "", "k10plus_title": "", "records_searched": "r" + ec, "records": "r" + ec}


def setup(tmp_path, monkeypatch, rows):
    k10, runs = tmp_path / "k10.csv", tmp_path / "runs"
    pd.DataFrame(rows, columns=K10_COLS).to_csv(k10, index=False)
    monkeypatch.setattr(f, "K10", k10)
    monkeypatch.setattr(f, "OUT", tmp_path / "ia.csv")
    monkeypatch.setattr(f, "OUT_COPIES", tmp_path / "ia_copies.csv")
    monkeypatch.setattr(f, "ROOT", tmp_path)
    (runs / "20260101T000000Z_mk_k10_search").mkdir(parents=True)
    searched = []

    def fake_search(e):
        searched.append(e.edition_cluster)
        return {"edition_cluster": e.edition_cluster, "status": "probable", "copy_url": "u", "provider": "p"}
    monkeypatch.setattr(f, "search_edition", fake_search)
    monkeypatch.setattr(f, "log", lambda m: None)
    return k10, runs, searched


def finish(runs):
    (runs / "20260101T000000Z_mk_k10_search/meta.json").write_text(json.dumps({"finished": "x"}), encoding="utf-8")


def test_follow_picks_up_new_editions_and_stops_when_k10_finished(tmp_path, monkeypatch):
    k10, runs, searched = setup(tmp_path, monkeypatch, [k10_row("e1"), k10_row("e2", free="2")])
    monkeypatch.setattr(f, "k10_finished", lambda: _fin(runs))
    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] == 1:  # mk_k10_search appends two editions, the last line still half-written
            with open(k10, "a", encoding="utf-8") as fh:
                pd.DataFrame([k10_row("e3", status="none"), k10_row("e4")], columns=K10_COLS).to_csv(
                    fh, header=False, index=False)
                fh.write("e5,e5,17")
        elif calls["n"] == 2:  # the line is completed and the run finishes
            with open(k10, "a", encoding="utf-8") as fh:
                fh.write("90,probable,0,re5,A,,T e5,,,re5,re5\n")
            finish(runs)
    monkeypatch.setattr(f.time, "sleep", fake_sleep)
    monkeypatch.setattr(sys, "argv", ["x", "--follow", "--every", "0"])
    f.main()
    assert searched == ["e1", "e3", "e4", "e5"]  # e2 has a free copy; nothing twice
    assert list(pd.read_csv(tmp_path / "ia.csv").edition_cluster) == ["e1", "e3", "e4", "e5"]


def _fin(runs):
    d = max(runs.glob("*_mk_k10_search")) / "meta.json"
    return d.exists() and "finished" in json.loads(d.read_text(encoding="utf-8"))


def test_follow_stops_after_idle_limit(tmp_path, monkeypatch):
    _, _, searched = setup(tmp_path, monkeypatch, [k10_row("e1")])
    monkeypatch.setattr(f, "k10_finished", lambda: False)
    clock = {"t": 0.0}
    monkeypatch.setattr(f.time, "time", lambda: clock["t"])
    monkeypatch.setattr(f.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + 3600))
    monkeypatch.setattr(sys, "argv", ["x", "--follow", "--idle-hours", "2"])
    f.main()  # k10 never finishes: returns after two idle hours instead of hanging
    assert searched == ["e1"]


def test_k10_finished(tmp_path):
    runs = tmp_path / "runs"
    assert f.k10_finished(runs)  # no run at all
    (runs / "20260101T000000Z_mk_k10_search").mkdir(parents=True)
    finish(runs)
    assert f.k10_finished(runs)
    (runs / "20260102T000000Z_mk_k10_search").mkdir()  # a newer run, no meta yet
    assert not f.k10_finished(runs)
    (runs / "20260103T000000Z_mk_k10_search_pilot").mkdir()  # pilots don't count
    assert not f.k10_finished(runs)


def test_follow_waits_before_retrying_failures(tmp_path, monkeypatch):
    """An edition whose search fails is not retried at once (it would come back as 'new' in a tight loop)."""
    _, runs, searched = setup(tmp_path, monkeypatch, [k10_row("e1"), k10_row("e2")])
    tries = {"e2": 0}

    def flaky(e):
        if e.edition_cluster == "e2" and tries["e2"] == 0:
            tries["e2"] += 1
            raise RuntimeError("503")
        searched.append(e.edition_cluster)
        return {"edition_cluster": e.edition_cluster, "status": "none"}
    monkeypatch.setattr(f, "search_edition", flaky)
    sleeps = []

    def fake_sleep(s):
        sleeps.append(s)
        finish(runs)
    monkeypatch.setattr(f.time, "sleep", fake_sleep)
    monkeypatch.setattr(f, "k10_finished", lambda: _fin(runs))
    monkeypatch.setattr(sys, "argv", ["x", "--follow", "--every", "7"])
    f.main()
    assert sleeps and sleeps[0] == 7          # waited before the retry
    assert searched == ["e1", "e2"]           # and the retry went through
