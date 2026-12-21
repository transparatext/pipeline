"""resolver.net: repeated 429s pause the host and slow its pace; a success resets the count."""
import time

from resolver import net


def test_three_429s_pause_host_and_slow_pace(monkeypatch):
    host = "example.test"
    for d in (net._strikes, net._cools, net._blocked_until, net._pause_host):
        d.pop(host, None)
    monkeypatch.setattr(net, "_log", lambda *_: None)
    net._rate_limited(host)
    net._rate_limited(host)
    assert host not in net._blocked_until
    net._rate_limited(host)
    assert net._blocked_until[host] > time.time() + net.COOL_MIN - 5
    assert net._pause_host[host] == net.PAUSE * 1.5
    net._rate_limited(host)
    net._ok(host)
    assert net._strikes[host] == 0


def test_allowance_low_waits_until_reset_then_normal(monkeypatch):
    class R:
        def __init__(self, rem, reset):
            self.headers = {"X-RateLimit-Remaining": str(rem), "X-RateLimit-Reset": str(reset)}
    host = "allowance.test"
    net._blocked_until.pop(host, None)
    monkeypatch.setattr(net, "_log", lambda *_: None)
    net._allowance(host, R(4999, 17))
    assert host not in net._blocked_until
    net._allowance(host, R(1, 1800))
    assert 1790 < net._blocked_until[host] - time.time() <= 1800
    net._allowance(host, R(0, 5))           # at least 15 s, never shortens an earlier wait
    assert net._blocked_until[host] - time.time() > 1790
    net._allowance(host, R(5000, 17))
    assert host not in net._slow


def test_500_gives_up_after_three_and_rests_host_after_three_items(monkeypatch):
    """A 500 is mostly about that URL: 3 attempts, then Busy (the book is retried on the next run); three items in
    a row given up that way rest the whole host (an outage), instead of 12 attempts and 45 minutes per book."""
    import pytest

    class R:
        status_code, headers, history, url = 500, {}, [], ""
    host = "five-hundred.test"
    for d in (net._errs500, net._blocked_until, net._last):
        d.pop(host, None)
    calls = []
    monkeypatch.setattr(net, "_log", lambda *_: None)
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    monkeypatch.setattr(net, "_pace", lambda url: None)

    class S:
        def get(self, url, **kw):
            calls.append(url)
            r = R()
            r.url = url
            return r
    monkeypatch.setattr(net, "_sess", lambda: S())
    for k in range(3):
        with pytest.raises(net.Busy):
            net.fetch(f"https://{host}/item{k}")
    assert len(calls) == 9                                  # 3 attempts per item
    assert net._blocked_until[host] > time.time() + net.OUTAGE_REST - 5


def test_read_timeout_gives_up_but_network_loss_is_waited_out(monkeypatch):
    """A server that takes the request and never answers (ReadTimeout) gets 3 attempts, then Busy: the item waits for
    the next run instead of 300 s retries for hours. Network loss (ConnectionError) is still waited out."""
    import pytest
    import requests

    monkeypatch.setattr(net, "_log", lambda *_: None)
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    monkeypatch.setattr(net, "_pace", lambda url: None)
    calls = []

    class Slow:
        def get(self, url, **kw):
            calls.append(url)
            raise requests.ReadTimeout("no answer")
    monkeypatch.setattr(net, "_sess", lambda: Slow())
    with pytest.raises(net.Busy):
        net.fetch("https://slow.test/manifest")
    assert len(calls) == net.MAX_READ_TIMEOUT

    class R:
        status_code, headers, history, url = 200, {}, [], "https://flaky.test/x"
        def raise_for_status(self):
            pass
    seq = [requests.ConnectionError("offline")] * 8 + [R()]

    class Flaky:
        def get(self, url, **kw):
            x = seq.pop(0)
            if isinstance(x, Exception):
                raise x
            return x
    monkeypatch.setattr(net, "_sess", lambda: Flaky())
    assert net.fetch("https://flaky.test/x").status_code == 200   # 8 losses waited out, no give-up


def test_anubis_page_closes_host(monkeypatch):
    """An Anubis challenge page is never solved (D40): Busy at once, and the host is closed for the run."""
    import pytest
    monkeypatch.setattr(net, "_log", lambda *_: None)
    monkeypatch.setattr(net, "_pace", lambda url: None)
    calls = []

    class R:
        status_code, history = 200, []
        headers = {"Content-Type": "text/html; charset=utf-8"}
        content = b'<html><title>Making sure you are not a bot!</title><link href="/viewer/.within.website/x/x.css">'
        url = "https://anubis.test/img/full/full/0/default.jpg"

    class S:
        def get(self, url, **kw):
            calls.append(url)
            return R()
    monkeypatch.setattr(net, "_sess", lambda: S())
    with pytest.raises(net.Busy):
        net.fetch("https://anubis.test/img/full/full/0/default.jpg")
    with pytest.raises(net.Busy):
        net.fetch("https://anubis.test/img2/full/1200,/0/default.jpg")
    assert len(calls) == 1
    net._closed.discard("anubis.test")


def test_js_check_page_closes_host(monkeypatch):
    """e-rara's proof-of-work page (posts to /js_check_verify) is a bot check too: never solved (D40)."""
    import pytest
    monkeypatch.setattr(net, "_log", lambda *_: None)
    monkeypatch.setattr(net, "_pace", lambda url: None)

    class R:
        status_code, history = 200, []
        headers = {"Content-Type": "text/html"}
        content = b'<html><script>return fetch("/js_check_verify", {method: "POST"})</script>'
        url = "https://jscheck.test/search/quick?query=x"

    class S:
        def get(self, url, **kw):
            return R()
    monkeypatch.setattr(net, "_sess", lambda: S())
    with pytest.raises(net.Busy):
        net.fetch("https://jscheck.test/search/quick?query=x")
    assert "jscheck.test" in net._closed
    net._closed.discard("jscheck.test")


def test_bot_page_behind_a_resolver_closes_the_library_not_the_resolver(monkeypatch):
    """A DOI that redirects to a library's bot check closes that library, not doi.org (other DOIs still work)."""
    import pytest
    monkeypatch.setattr(net, "_log", lambda *_: None)
    monkeypatch.setattr(net, "_pace", lambda url: None)

    class R:
        status_code = 200
        headers = {"Content-Type": "text/html"}
        content = b'<html><link href="/.within.website/x/x.css">'
        url = "https://library.test/diglit/book1"
        history = [type("H", (), {"url": "https://doi.test/10.11588/x"})()]

    class S:
        def get(self, url, **kw):
            return R()
    monkeypatch.setattr(net, "_sess", lambda: S())
    with pytest.raises(net.Busy):
        net.fetch("https://doi.test/10.11588/x")
    assert "library.test" in net._closed and "doi.test" not in net._closed
    net._closed.discard("library.test")
