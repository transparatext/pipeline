"""Polite, robust HTTP for the resolver (D26): per-host pacing, network loss waited out, back-off on 429/5xx.

- At most one request per `PAUSE` seconds per host (threads share the clock), so one worker per library can
  run in parallel without hammering any of them.
- Network loss (DNS, connection refused, connect timeouts, a broken transfer): wait and retry with back-off up to 5
  minutes, no limit. A *read* timeout (the server took the request and never answered: a slow server or one heavy
  item, not the laptop's network; 2026-12-07, Greifswald stuck on 300 s retries for hours) gets `MAX_READ_TIMEOUT`
  attempts (30 s, 60 s apart), then `Busy`: the item is left for the next run.
- 429 / 502–504: back off (honouring Retry-After), up to `MAX_BUSY` attempts; then `Busy` is raised and the caller
  records the item as an error, to be retried on the next run. 500 (an internal error, mostly about that one URL):
  3 attempts (20 s, 40 s), then `Busy`; after 3 items in a row given up that way the host rests 10 minutes.
- Rate limits (2026-11-30: MDZ answered 429 for half an hour after ~10,000 page requests, with Retry-After 0/15 s,
  so obeying it literally kept knocking 4 times a minute): after 3 consecutive 429s from a host, the *host* is
  paused for all threads — 5, 10, 20, 40, 60 minutes — and its pace is slowed by half (up to 4 s per request)
  for the rest of the run. One success resets the count.
- Allowance headers (X-RateLimit-Remaining / -Reset, sent by MDZ, ~5,000 requests per window): when fewer than
  LOW_REMAINING are left, the host is not asked again until the server's Reset time (15 s to 1 h), then at
  normal pace — bursts while the allowance lasts, silence while it refills, no stream of 429s.
- Guarded hosts (behaviour-based bot protection; `GUARDED`): ThULB Jena asked us (Thomas Scheffler, 2026-12-02) to
  send requests one after another, at most one a second (we use 1.5 s); to rest at least two minutes after each work
  and at the latest after a few hundred requests (`rest_after_work()`, called by the caller after each book, and every
  `rest_every` requests); to honour status codes; to send our own User-Agent; and to watch the `X-Reputation` header
  ("OK (12.3)" fine; a negative value leads to a proof-of-work challenge, a 302 to /rep-pow-challenge): a negative
  reputation pauses the host 2 minutes; a challenge pauses it 2, 4, 8 … at most 30 minutes and is retried, and after
  `MAX_CHALLENGES` in a row `Busy` is raised and the host is closed for the rest of the run: every further request to
  it raises `Busy` at once, so its remaining items are recorded for a later run instead of knocking for hours (first
  probe from a café, 2026-12-02: "WARN (-300)" from the first request, unchanged over 23 minutes of pauses). The
  challenge page is never parsed as content.
- A bot-protection page (Anubis: HTML with `/.within.website/` assets; e-rara's proof-of-work page posting to
  `/js_check_verify`) closes the host for the run at once (`Busy`).
- 404 / 410 -> None. Other 4xx -> `requests.HTTPError`.
- User-Agent: project name, plus a contact address if `TRANSPARATEXT_CONTACT` is set in `.env` (kept local).
- Cache compression (2026-12-07, disk space): `get_text` reads `<file>.gz` before `<file>`, and writes new entries
  gzipped when they sit in one of `COMPRESSED` (catalogue answers, IIIF manifests, METS, Halle OAI: text that is only
  ever read through `get_text`). `scripts/cache_compress.py` converts the existing files.
"""
from __future__ import annotations

import gzip
import hashlib
import os
import re
import threading
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

from pipeline.paths import CODE, DATA as ROOT  # the data folder (pipeline.paths)
load_dotenv(CODE / ".env")

PAUSE = float(os.environ.get("TRANSPARATEXT_PAUSE", "1.0"))
MAX_WAIT = 300
MAX_BUSY = 12
MAX_READ_TIMEOUT = 3  # attempts at one URL whose server never answers
MAX_500 = 3          # attempts at one URL answering 500 (an error about that item, mostly)
OUTAGE_REST = 600    # a host answering 500 for 3 items in a row rests this long
COOL_MIN, COOL_MAX = 300, 3600    # host pause after repeated 429s: 5 min, doubling, at most 1 h
PACE_MAX = 4.0
LOW_REMAINING = 20
_JENA_RULES = {"pace": 1.5, "rest": 120, "rest_every": 200}
GUARDED = {"collections.thulb.uni-jena.de": _JENA_RULES,
           "dhb.thulb.uni-jena.de": _JENA_RULES}          # ThULB's Digital Historical Library (Gotha/Erfurt holdings)
# Hosts we ask more slowly than PAUSE (seconds per request). ULB Halle (D83, 2026-12-18): its OAI, IIIF and ALTO are open
# to us, its IIIF side "still needs tuning" (its own words), so we stay slow; every run that reads Halle obeys this.
_HALLE_PACE = float(os.environ.get("TRANSPARATEXT_HALLE_PACE", "1.5"))
HOST_PACE = {"opendata.uni-halle.de": _HALLE_PACE, "opendata2.uni-halle.de": _HALLE_PACE,
             # LB Oldenburg (D85): its web pages are walled, its OAI and images open; slow, so the wall stays away
             "digital.lb-oldenburg.de": 1.5}
CHALLENGE = "rep-pow-challenge"
ANUBIS = b"within.website"          # Anubis serves its challenge assets from /.within.website/
# other bot-check pages, never solved either (D40): e-rara's proof-of-work page posts to /js_check_verify
BOT_PAGES = (ANUBIS, b"/js_check_verify")
MAX_CHALLENGES = 6
CHALLENGE_MAX_WAIT = 1800
_slow: dict[str, float] = {}           # pace imposed by a low allowance (X-RateLimit-Remaining)
_contact = os.environ.get("TRANSPARATEXT_CONTACT", "").strip()
UA = ("transparatext/0.2 (research project on translators' prefaces; polite client, 1 req/s"
      + (f"; contact: {_contact}" if _contact else "") + ")")

_last: dict[str, float] = {}
_pause_host: dict[str, float] = {}     # adaptive per-host pace (seconds per request)
_blocked_until: dict[str, float] = {}  # host paused after repeated 429s
_strikes: dict[str, int] = {}          # consecutive 429s per host
_errs500: dict[str, int] = {}          # consecutive items given up on after 500s, per host
_cools: dict[str, int] = {}            # how many pauses so far per host
_count: dict[str, int] = {}            # requests to a guarded host since its last rest
_challenges: dict[str, int] = {}       # consecutive proof-of-work challenges per host
_reputation: dict[str, tuple[str, float]] = {}   # last X-Reputation per host: (label, value)
_closed: set[str] = set()              # guarded hosts given up on for this run (challenges did not stop)
# A host that cannot be reached while others answer is down, not the laptop's network (2026-12-14: Tübingen
# ConnectTimeout and tiho-hannover SSLError retried every 5 min for hours in the generic survey). Off unless a run
# sets HOST_DOWN_AFTER (survey_all does, for the generic libraries only): after that many failed attempts in a row,
# if another host answered since the first (or the `CANARY` answers now: one-thread runs), the host is skipped for
# HOST_DOWN_FOR seconds (`Busy` at once). With the network itself gone the canary fails too: wait, as before.
HOST_DOWN_AFTER: int | None = None
HOST_DOWN_FOR = 1800
_net_fail: dict[str, tuple[int, float]] = {}   # host -> (failed attempts in a row, time of the first)
_down_until: dict[str, float] = {}
_last_answer = [0.0]                            # time of the last answer from any host
CANARY = "https://nbn-resolving.org/"
_lock = threading.Lock()
_session = threading.local()
_log = print


class Busy(RuntimeError):
    """The server kept answering 429/5xx; try this item again in a later run."""


def set_logger(fn) -> None:
    global _log
    _log = fn


def base_pace(host: str) -> float:
    """Seconds between two requests to `host` before any slow-down: a guarded host's own pace, `HOST_PACE`, else PAUSE."""
    return GUARDED.get(host, {}).get("pace", HOST_PACE.get(host, PAUSE))


def _pace(url: str) -> None:
    host = url.split("/")[2]
    while True:
        with _lock:
            now = time.time()
            pace = _pause_host.get(host, base_pace(host))
            wait = max(pace - (now - _last.get(host, 0.0)),
                       _blocked_until.get(host, 0.0) - now)
            if wait <= 0:
                _last[host] = time.time()
                return
        time.sleep(min(wait, 30))


def _rate_limited(host: str) -> None:
    """A 429: after 3 in a row, pause the host for everyone and slow its pace for the rest of the run."""
    with _lock:
        _strikes[host] = _strikes.get(host, 0) + 1
        if _strikes[host] < 3:
            return
        _strikes[host] = 0
        n = _cools.get(host, 0)
        _cools[host] = n + 1
        cool = min(COOL_MAX, COOL_MIN * 2 ** n)
        _blocked_until[host] = time.time() + cool
        _pause_host[host] = min(max(PACE_MAX, base_pace(host)), _pause_host.get(host, base_pace(host)) * 1.5)
    _log(f"{host} keeps answering 429 (rate limit): pausing this host {cool // 60:.0f} min; "
         f"then {_pause_host[host]:.1f} s per request")


def _allowance(host: str, r: requests.Response) -> None:
    """Follow the server's rate-limit headers: when the allowance is nearly used, stop asking this host until the
    server says it is back (X-RateLimit-Reset seconds, 15 s to 1 h), then go on at normal pace."""
    rem = r.headers.get("X-RateLimit-Remaining")
    if rem is None or not rem.strip().lstrip("-").isdigit():
        return
    rem = int(rem)
    try:
        reset = float(r.headers.get("X-RateLimit-Reset", ""))
    except ValueError:
        reset = 60.0
    if rem >= LOW_REMAINING:
        with _lock:
            was = _slow.pop(host, 0.0)
        if was:
            _log(f"{host}: allowance back ({rem} left) — normal pace")
        return
    wait = max(15.0, min(reset, float(COOL_MAX)))
    with _lock:
        until = time.time() + wait
        new = _blocked_until.get(host, 0.0) < until - 1
        _blocked_until[host] = max(_blocked_until.get(host, 0.0), until)
        _slow[host] = 0.0001          # marks "waiting for the allowance" for the log above
    if new:
        _log(f"{host}: allowance nearly used ({rem} left; server's reset in {reset:.0f} s) — waiting "
             f"{wait / 60:.1f} min, then normal pace")


def rest(host: str, seconds: float | None = None, why: str = "") -> None:
    """Pause a host for everyone (at least `seconds`, default its `rest`) and start its request count anew."""
    secs = seconds if seconds is not None else GUARDED.get(host, {}).get("rest", 120)
    with _lock:
        _blocked_until[host] = max(_blocked_until.get(host, 0.0), time.time() + secs)
        _count[host] = 0
    if why:
        _log(f"{host}: {why} — pausing {secs / 60:.1f} min")


def rest_after_work() -> None:
    """Call after each book: guarded hosts this thread asked since its last rest get their rest (ThULB Jena)."""
    touched = getattr(_session, "guarded", set())
    for host in list(touched):
        rest(host)
    touched.clear()


def reputation(host: str) -> tuple[str, float] | None:
    return _reputation.get(host)


def _guard(r: requests.Response) -> bool:
    """Guarded hosts: read X-Reputation along the redirect chain (negative -> pause), count requests (rest every
    `rest_every`), and tell whether the answer is a proof-of-work challenge (True)."""
    challenged = False
    for resp in [*r.history, r]:
        host = resp.url.split("/")[2]
        if host not in GUARDED:
            continue
        if not hasattr(_session, "guarded"):
            _session.guarded = set()
        _session.guarded.add(host)
        with _lock:
            _count[host] = _count.get(host, 0) + 1
            n = _count[host]
        if n >= GUARDED[host]["rest_every"]:
            rest(host, why=f"{n} requests since the last rest")
        if m := re.match(r"\s*([A-Za-z]+)\s*\(\s*(-?\d+(?:\.\d+)?)\s*\)", resp.headers.get("X-Reputation", "")):
            label, value = m.group(1).upper(), float(m.group(2))
            before = _reputation.get(host)
            _reputation[host] = (label, value)
            if value < 0 or label != "OK":
                rest(host, why=f"reputation {label} ({value:g})" if not before or before[1] >= 0 else "")
            elif before and (before[1] < 0 or before[0] != "OK"):
                _log(f"{host}: reputation back to {label} ({value:g})")
        if CHALLENGE in resp.headers.get("Location", "") or CHALLENGE in resp.url:
            challenged = True
    return challenged


def _host_down(host: str, exc: Exception) -> bool:
    """Count a failed attempt at `host`; True (and the host skipped for HOST_DOWN_FOR) once HOST_DOWN_AFTER attempts in
    a row failed and another host answered after the first of them. Never while the network itself is gone."""
    if not HOST_DOWN_AFTER:
        return False
    with _lock:
        n, first = _net_fail.get(host, (0, time.time()))
        n += 1
        _net_fail[host] = (n, first)
        if n < HOST_DOWN_AFTER:
            return False
        others = _last_answer[0] > first
    if not others and host != CANARY.split("/")[2]:
        try:
            others = _sess().head(CANARY, timeout=15).status_code < 500
        except requests.RequestException:
            others = False
    if not others:
        return False
    with _lock:
        _net_fail.pop(host, None)
        _down_until[host] = time.time() + HOST_DOWN_FOR
    _log(f"{host}: unreachable {n} times in a row ({type(exc).__name__}) while other hosts answer: "
         f"skipped for {HOST_DOWN_FOR // 60} min; its items are left for a later run")
    return True


def _ok(host: str) -> None:
    if _strikes.get(host) or _errs500.get(host):
        with _lock:
            _strikes[host] = 0
            _errs500[host] = 0


def _sess() -> requests.Session:
    if not hasattr(_session, "s"):
        _session.s = requests.Session()
        _session.s.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip"})
    return _session.s


def fetch(url: str, *, timeout: int = 60, params: dict | None = None,
          follow: bool = True, headers: dict | None = None) -> requests.Response | None:
    """GET politely. Returns the response (2xx; with `follow=False` also a 3xx, to read where a resolver points), or
    None for 404/410. `headers`: extra request headers (e.g. a byte `Range`; a server may ignore it and send 200)."""
    offline, busy, slow = 0, 0, 0
    if url.split("/")[2] in _closed:
        raise Busy(f"{url.split('/')[2]} closed for this run (proof-of-work challenges did not stop): {url}")
    while True:
        if _down_until.get(url.split("/")[2], 0.0) > time.time():
            raise Busy(f"{url.split('/')[2]} unreachable while other hosts answer; skipped for now: {url}")
        _pace(url)
        try:
            r = _sess().get(url, params=params, timeout=timeout, allow_redirects=follow, headers=headers)
        except requests.ReadTimeout as exc:
            slow += 1
            if slow >= MAX_READ_TIMEOUT:
                raise Busy(f"no answer after {MAX_READ_TIMEOUT} attempts of {timeout}s: {url}") from exc
            _log(f"no answer from {url.split('/')[2]} within {timeout}s; retry in {30 * slow}s")
            time.sleep(30 * slow)
            continue
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as exc:
            offline += 1
            if _host_down(url.split("/")[2], exc):
                raise Busy(f"{url.split('/')[2]} unreachable ({type(exc).__name__}) while other hosts answer: "
                           f"{url}") from exc
            wait = min(MAX_WAIT, 5 * 2 ** min(offline, 6))
            _log(f"network problem ({type(exc).__name__}) at {url.split('/')[2]}; retry in {wait}s")
            time.sleep(wait)
            continue
        host = url.split("/")[2]
        with _lock:
            _last_answer[0] = time.time()
            _net_fail.pop(host, None)
        _allowance(host, r)
        if _guard(r):                 # a proof-of-work challenge: pause, ask again, never parse it as content
            # the host that served the challenge, never a resolver that redirected to it (doi.org, nbn-resolving)
            gh = next((x.url.split("/")[2] for x in [*r.history, r] if x.url.split("/")[2] in GUARDED),
                      r.url.split("/")[2])
            with _lock:
                _challenges[gh] = _challenges.get(gh, 0) + 1
                k = _challenges[gh]
            if k > MAX_CHALLENGES:
                with _lock:
                    _challenges[gh] = 0
                    _closed.add(gh)
                rep_now = _reputation.get(gh)
                _log(f"{gh}: still challenged after {MAX_CHALLENGES} pauses (reputation "
                     f"{rep_now[0] + ' (' + format(rep_now[1], 'g') + ')' if rep_now else 'unknown'}) — no more "
                     f"requests to it in this run; its remaining items are left for a later run")
                raise Busy(f"{gh}: {MAX_CHALLENGES} proof-of-work challenges in a row: {url}")
            rest(gh, min(CHALLENGE_MAX_WAIT, 120 * 2 ** (k - 1)), why=f"proof-of-work challenge ({k} in a row)")
            continue
        if "text/html" in r.headers.get("Content-Type", "") and any(b in r.content[:20000] for b in BOT_PAGES):
            # Anubis bot protection (Rostock, Halle, Greifswald's full-size images): never solved (D40); the host is
            # closed for this run so its items wait for a later run instead of collecting challenges
            bh = r.url.split("/")[2]       # the host that served it, not a resolver that redirected there
            with _lock:
                _closed.add(bh)
            _log(f"{bh}: bot-protection page — no more requests to it in this run")
            raise Busy(f"{bh}: bot-protection page: {url}")
        if any(x.url.split("/")[2] in GUARDED for x in [*r.history, r]):
            for x in [*r.history, r]:
                _challenges.pop(x.url.split("/")[2], None)
        if r.status_code in (404, 410):
            _ok(host)
            return None
        if r.status_code in (500, 501, 505):
            # an internal error is usually about this URL (2026-12: a Göttingen multi-volume parent, a SLUB id
            # without its X), not a busy server: ask 3 times, then leave the book for the next run. Several URLs
            # of one host failing in a row is an outage: the host rests 10 minutes for all threads.
            busy += 1
            if busy >= MAX_500:
                with _lock:
                    _errs500[host] = _errs500.get(host, 0) + 1
                    down = _errs500[host] >= 3
                    if down:
                        _errs500[host] = 0
                        _blocked_until[host] = max(_blocked_until.get(host, 0.0), time.time() + OUTAGE_REST)
                if down:
                    _log(f"{host}: 500 on several items in a row: resting this host {OUTAGE_REST // 60:.0f} min")
                raise Busy(f"{r.status_code} after {MAX_500} attempts: {url}")
            _log(f"{r.status_code} from {host}; retry in {20 * busy}s")
            time.sleep(20 * busy)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            busy += 1
            if busy > MAX_BUSY:
                raise Busy(f"{r.status_code} after {MAX_BUSY} attempts: {url}")
            if r.status_code == 429:
                _rate_limited(host)    # repeated 429s pause the whole host (in _pace)
            try:
                wait = max(int(r.headers.get("Retry-After", "")), 5)
            except ValueError:
                wait = min(MAX_WAIT, 10 * 2 ** busy)
            _log(f"{r.status_code} from {host}; waiting {wait}s")
            time.sleep(min(wait, MAX_WAIT))
            continue
        _ok(host)
        r.raise_for_status()
        return r


COMPRESSED = {"k10plus", "iiif", "manifests", "mets", "halle_oai", "oldenburg_oai", "libs",     # cache folders kept gzipped
              "ocr_raw", "mdz_search"}
CACHE = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache"))
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"\x00\x00\x00\x0cjP", b"\xff\x4f\xff\x51", b"GIF8", b"II*\x00", b"MM\x00*")


def raw_path(url: str, kind: str) -> Path:
    """Where the raw answer for `url` is kept (D75: harvest broad, keep what was fetched): cache/<kind>/<sha256[:24]>,
    the same scheme as `resolver.survey.get`; gzipped when `kind` is in COMPRESSED."""
    return CACHE / kind / hashlib.sha256(url.encode()).hexdigest()[:24]


def get_raw(url: str, kind: str, **kw) -> str | None:
    """Text of a URL, kept raw in the cache (D75): ALTO/hOCR pages (`ocr_raw`), MDZ search answers, manifests."""
    return get_text(url, raw_path(url, kind), **kw)


def get_bytes(url: str, kind: str = "images", **kw) -> bytes | None:
    """A page image, kept as fetched under cache/<kind>/ (D75, David 2026-12-14: "Go maximalist"; replaces D24's
    deletion after OCR). Read from the cache first, so a page is fetched once in all runs (MDZ's allowance, guarded
    hosts). Only an answer that is an image is kept (never an error page served with 200)."""
    path = raw_path(url, kind).with_suffix(".img")
    if path.exists() and path.stat().st_size:
        return path.read_bytes()
    r = fetch(url, **kw)
    if r is None or not r.content:
        return None
    if r.content.startswith(IMAGE_MAGIC) or r.headers.get("Content-Type", "").startswith("image/"):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _tmp(path)
        tmp.write_bytes(r.content)
        tmp.replace(path)
    return r.content


def gz_path(cache: Path) -> Path:
    return cache.with_name(cache.name + ".gz")


def read_cached(cache: Path) -> str | None:
    """The cached text at `cache` (gzipped or plain), or None if there is none."""
    gz = gz_path(cache)
    if gz.exists():
        return gzip.decompress(gz.read_bytes()).decode("utf-8")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    return None


def _tmp(path: Path) -> Path:
    """A temporary name of this writer's own, so that two threads or processes writing the same
    cache file never rename each other's half-file (the 2026-12-15 race in mk_ocr_detect)."""
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def write_cached(cache: Path, text: str) -> None:
    """Atomic write; gzipped when the file sits in a `COMPRESSED` cache folder."""
    cache.parent.mkdir(parents=True, exist_ok=True)
    if COMPRESSED & set(cache.parts):
        tmp = _tmp(gz_path(cache))
        tmp.write_bytes(gzip.compress(text.encode("utf-8"), compresslevel=6))
        tmp.replace(gz_path(cache))
        cache.unlink(missing_ok=True)
    else:
        tmp = _tmp(cache)
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(cache)


def get_text(url: str, cache: Path | None = None, **kw) -> str | None:
    """Text of a URL (UTF-8), cached at `cache` when given (a 404 is cached as a marker)."""
    if cache is not None and (t := read_cached(cache)) is not None:
        return None if t == "\0404" else t
    r = fetch(url, **kw)
    text = None if r is None else r.content.decode("utf-8", errors="replace")
    if cache is not None:
        write_cached(cache, "\0404" if text is None else text)
    return text
