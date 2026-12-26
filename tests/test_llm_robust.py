"""D26: a network outage is waited out (no lost call, no crash); results are cached atomically."""
import json

import requests

import pipeline.llm as llm


class FakeResp:
    status_code = 200

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": json.dumps({"ok": True})}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0}}


def test_outage_is_waited_out(monkeypatch, tmp_path):
    calls = {"n": 0}
    sleeps = []

    def fake_post(*a, **k):
        calls["n"] += 1
        if calls["n"] <= 7:  # seven failures in a row: more than any fixed retry limit we used before
            raise requests.ConnectionError("offline")
        return FakeResp()

    monkeypatch.setattr(llm.requests, "post", fake_post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(llm, "CACHE", tmp_path)
    out = llm.call("m", "sys", "user", {"type": "object"})
    assert out["content"] == {"ok": True} and not out["cached"]
    assert calls["n"] == 8 and max(sleeps) <= llm.MAX_WAIT
    assert len(list(tmp_path.glob("*.json"))) == 1 and not list(tmp_path.glob("*.tmp"))
    assert llm.call("m", "sys", "user", {"type": "object"})["cached"]  # resume costs nothing


def test_missing_key_stops_before_the_run(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    monkeypatch.setattr(llm, "ROOT", tmp_path)            # no .env here
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    try:
        llm.check_key()
        raise AssertionError("should have stopped")
    except SystemExit as e:
        assert "is empty" in str(e) and ".env" in str(e)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-abc")
    llm.check_key()                                       # well-formed key: no complaint


def test_two_threads_writing_one_cache_file(monkeypatch, tmp_path):
    """2026-12-15 mk_ocr_detect: two workers asked the same prompt, shared one .tmp name, and the second rename
    failed (No such file). Each writer now has its own tmp name, so both calls succeed."""
    import threading

    gate = threading.Barrier(2)

    def fake_post(*a, **k):
        gate.wait(timeout=5)  # both requests are in flight before either writes the cache
        return FakeResp()

    monkeypatch.setattr(llm.requests, "post", fake_post)
    monkeypatch.setattr(llm, "CACHE", tmp_path)
    errors, outs = [], []

    def run():
        try:
            outs.append(llm.call("m", "sys", "same", {"type": "object"}))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(outs) == 2
    assert len(list(tmp_path.glob("*.json"))) == 1 and not list(tmp_path.glob("*.tmp"))


def test_net_cache_writes_use_own_tmp_names(tmp_path):
    from resolver import net
    a = net._tmp(tmp_path / "x.json")
    assert a.name.startswith("x.json.") and a.name.endswith(".tmp")
    net.write_cached(tmp_path / "x.json", "hi")
    assert (tmp_path / "x.json").read_text(encoding="utf-8") == "hi" and not list(tmp_path.glob("*.tmp"))
