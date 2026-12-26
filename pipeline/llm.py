"""Shared helpers for model runs: OpenRouter calls, versioned prompts, run logs, cost ledger.

Every run gets a directory runs/<run_id>/ with meta.json (model, prompt version, codebook version,
input checksum, counts, cost) and outputs.jsonl; its cost is appended to reports/costs.csv.
Calls are cached by (model, prompt version, input) so an interrupted run resumes without paying twice.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
import threading
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

from pipeline.paths import CODE, DATA as ROOT  # the data folder (pipeline.paths)
PROMPTS = CODE / "prompts"
RUNS = ROOT / "runs"
COSTS = ROOT / "reports" / "costs.csv"
CACHE = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache")) / "llm"
API = "https://openrouter.ai/api/v1/chat/completions"
MAX_WAIT = 300  # seconds between retries while the network is down (D26)


LOG_FILE: list = []  # set by Run: every log line also goes to runs/<run_id>/log.txt


class FatalAPIError(RuntimeError):
    """An error that retrying cannot fix (bad key, no credits): the whole run must stop."""


class BadRequestError(RuntimeError):
    """HTTP 400: the request itself is wrong for this model (schema, parameters); carries OpenRouter's message."""


class OutputTooLongError(RuntimeError):
    """The answer hit `max_tokens` (finish_reason `length`): usually a model looping. Not retried: at temperature 0
    the same request loops again. The item is left uncoded and the run says so."""


def log(msg: str) -> None:
    """Timestamped status line, printed (flushed) and appended to the current run's log file."""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    for f in LOG_FILE:
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

# .env wins over the shell: an empty OPENROUTER_API_KEY exported in the shell must not hide the key in .env
load_dotenv(CODE / ".env", override=True)


def progress(done: int, total: int, t0: float, cost: float | None = None) -> str:
    """The status line every long run prints (David, 2026-12-07: always an ETA, and the cost where there is one):
    `done/total (pct) | rate/h | ETA … | $cost (≈ $projected at the end)`. `t0` = time.time() when the work (not
    the run) started. The projection (D56) assumes the rest costs what the done part did (cache hits make it low)."""
    el = max(time.time() - t0, 1)
    rate = done / el
    left = (total - done) / rate if rate else float("inf")
    eta = ("?" if left == float("inf") else f"{left / 3600:.1f} h" if left >= 5400 else f"{left / 60:.0f} min")
    out = f"{done}/{total} ({done / max(total, 1):.0%}) | {rate * 3600:.0f}/h | ETA {eta}"
    if cost is None:
        return out + " | $0 (no model calls)"
    proj = f" (≈ ${cost / done * total:.2f} at the end)" if done and total > done else ""   # D56: see it early
    return out + f" | ${cost:.3f}{proj}"


def check_key() -> None:
    """Fail before starting a run if no usable OpenRouter key is present (never prints the key).
    In the cloud the key is injected by the network proxy, so a placeholder is fine there."""
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if os.environ.get("CLAUDE_CODE_REMOTE") or key == "proxy-injected":
        return
    if key and not any(c.isspace() or c in "\"'" for c in key):
        if not key.startswith("sk-or-"):
            log(f"note: OPENROUTER_API_KEY starts with {key[:3]!r}, not the usual 'sk-or-'; trying it anyway")
        return
    env = CODE / ".env"
    hints = []
    if not env.exists():
        others = [p.name for p in CODE.glob(".env*") if p.name != ".env.example"]
        hints.append(f"no file {env} (found: {others or 'nothing'}; TextEdit may have saved it as .env.txt)")
    if not key:
        hints.append("OPENROUTER_API_KEY is empty: the line in .env must read OPENROUTER_API_KEY=sk-or-v1-... "
                     "(no quotes, no spaces, nothing else on the line)")
    else:
        hints.append("OPENROUTER_API_KEY contains spaces, line breaks or quotes: the line in .env must be "
                     "OPENROUTER_API_KEY=<key> with nothing else")
    if hints:
        raise SystemExit("Cannot start: " + "; ".join(hints))


def load_prompt(name: str, version: str) -> tuple[str, dict]:
    """Return (prompt body, front-matter dict) of prompts/<name>_<version>.md."""
    text = (PROMPTS / f"{name}_{version}.md").read_text(encoding="utf-8")
    meta = {}
    if text.startswith("---"):
        head, body = text[3:].split("---", 1)
        for line in head.strip().splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
        text = body.strip()
    return text, meta


def sha256(s: str | bytes) -> str:
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def json_mode_system(system: str, schema: dict) -> str:
    """The system prompt for plain JSON mode: the run's prompt plus `prompts/json_mode_v1.md` with the schema."""
    add, _ = load_prompt("json_mode", "v1")
    return system + "\n\n" + add.replace("{schema}", json.dumps(schema, ensure_ascii=False, indent=1))


def parse_json(text: str) -> dict:
    """JSON from a model's answer; tolerates code fences and text around the object (plain JSON mode)."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        t = t.rsplit("```", 1)[0]
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise
        return json.loads(t[a:b + 1])


def call(model: str, system: str, user: str, schema: dict, *, temperature: float = 0,
         seed: int = 1750, retries: int = 5, extra: dict | None = None, json_mode: bool = False,
         max_tokens: int | None = None, cache_prompt: bool = True) -> dict:
    """One chat call with a JSON schema. Returns {'content': parsed JSON, 'usage': {...}}.
    Cached on disk by request hash. `json_mode`: for providers that refuse the schema (Anthropic: "compiled grammar
    is too large"), plain JSON mode with the schema written into the system prompt (`prompts/json_mode_v1.md`).
    `max_tokens` caps the answer (reasoning included); an answer that hits it raises OutputTooLongError.
    `cache_prompt`: ask Anthropic models to cache the system prompt (others cache by themselves, where they do)."""
    if json_mode:
        system, fmt = json_mode_system(system, schema), {"type": "json_object"}
    else:
        fmt = {"type": "json_schema", "json_schema": {"name": "result", "strict": True, "schema": schema}}
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature, "seed": seed,
        "response_format": fmt,
        "usage": {"include": True},
        **({"max_tokens": max_tokens} if max_tokens else {}),
        **(extra or {}),
    }
    key = sha256(json.dumps(body, sort_keys=True))
    if cache_prompt and model.startswith("anthropic/"):
        # D56: Anthropic caches only on request; the system prompt (codebook, instructions) repeats in every call.
        # Marked after the key is computed, so answers cached on disk before 2026-12-08 stay valid.
        body["messages"][0] = {"role": "system", "content": [
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]}
    cached = CACHE / f"{key}.json"
    if cached.exists():
        out = json.loads(cached.read_text(encoding="utf-8"))
        out["cached"] = True
        return out

    headers = {"Authorization": f"Bearer {os.environ.get('OPENROUTER_API_KEY', 'sk-or-dummy')}",
               "Content-Type": "application/json", "X-Title": "transparatext"}
    bad = 0       # bad answers / server errors: limited retries
    offline = 0   # network down: retry forever (D26), waiting up to MAX_WAIT between attempts
    while True:
        try:
            r = requests.post(API, headers=headers, json=body, timeout=180)
        except (requests.ConnectionError, requests.Timeout) as exc:
            offline += 1
            wait = min(MAX_WAIT, 5 * 2 ** min(offline, 6))
            log(f"network problem ({type(exc).__name__}); retry #{offline} in {wait}s")
            time.sleep(wait)
            continue
        if offline:
            log("network back")
            offline = 0
        if r.status_code == 404:
            # model unknown, or no provider can serve the request as specified: retrying cannot help
            raise FatalAPIError(f"OpenRouter HTTP 404 for {model}: {r.text[:300]} — model name or routing "
                                f"settings (e.g. provider.require_parameters) leave no provider")
        if r.status_code in (401, 402, 403):
            # key missing/wrong, credits exhausted, or not allowed: retrying cannot help -> stop the run
            raise FatalAPIError(f"OpenRouter HTTP {r.status_code}: {r.text[:300]} — check OPENROUTER_API_KEY "
                                f"in .env and the credit balance at openrouter.ai")
        if r.status_code == 400:
            raise BadRequestError(f"OpenRouter HTTP 400 for {model}: {r.text[:600]}")
        if r.status_code in (408, 429) or r.status_code >= 500:
            bad += 1
            if bad > retries * 3:
                raise RuntimeError(f"{model}: HTTP {r.status_code} after {bad} attempts")
            try:
                wait = float(r.headers.get("Retry-After", ""))
            except ValueError:
                wait = 5 * 2 ** min(bad, 6)
            log(f"HTTP {r.status_code} from OpenRouter; waiting {min(MAX_WAIT, wait):.0f}s")
            time.sleep(min(MAX_WAIT, wait))
            continue
        r.raise_for_status()
        data = r.json()
        try:
            finish = data["choices"][0].get("finish_reason")
        except (KeyError, IndexError, TypeError, AttributeError):
            finish = None
        if finish == "length":
            raise OutputTooLongError(f"{model}: answer hit max_tokens={max_tokens} "
                                     f"({data.get('usage', {}).get('completion_tokens', '?')} tokens) — looping?")
        try:
            content = parse_json(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            bad += 1
            if bad > retries:
                raise RuntimeError(f"{model}: no valid JSON after {bad} attempts")
            time.sleep(2 ** bad)
            continue
        out = {"content": content, "usage": data.get("usage", {}), "model_served": data.get("model")}
        CACHE.mkdir(parents=True, exist_ok=True)
        # one tmp name per writer: two threads asking the same prompt must not share it
        tmp = cached.with_name(f"{cached.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cached)  # atomic: a crash never leaves a half-written cache file
        out["cached"] = False
        return out


PROBE_SCHEMA = {"type": "object", "properties": {"ok": {"type": "string"}}, "required": ["ok"],
                "additionalProperties": False}


def settings_for(model: str, effort: str = "off", schema: dict | None = None) -> dict:
    """How a run calls `model`: {'extra': reasoning parameter, 'effort': effort used, 'json_mode': bool}. One tiny
    probe call (cached, a fraction of a cent) with the run's schema; on HTTP 400 it adapts and the caller's label
    must say so: a model that cannot run with reasoning off (2026-12-07: Gemini 3.8 Flash, Mistral Large 4,
    Sonnet 5.5, Opus 5.5) gets effort `low` (`__r-low`); a provider that refuses the schema (Anthropic: "compiled
    grammar is too large") gets plain JSON mode (`__json`). Anything else stops the run before it starts."""
    json_mode = False
    while True:
        extra = {"reasoning": {"enabled": False}} if effort == "off" else {"reasoning": {"effort": effort}}
        try:
            call(model, "Answer in JSON as the schema asks; put 'ok' in every string and the first allowed value "
                 "in every field with a fixed list of values.", "Probe.", schema or PROBE_SCHEMA, extra=extra,
                 json_mode=json_mode, max_tokens=PROBE_TOKENS)
            return {"extra": extra, "effort": effort, "json_mode": json_mode}
        except BadRequestError as exc:
            msg = str(exc).lower()
            if not json_mode and "grammar" in msg:
                log(f"{model} refuses the JSON schema as too large: plain JSON mode, schema in the prompt "
                    f"(label gets __json)")
                json_mode = True
            elif effort == "off" and "reason" in msg:
                log(f"{model} cannot run with reasoning off: using effort low (label gets __r-low)")
                effort = "low"
            else:
                raise


PROBE_TOKENS = 16000


def max_tokens_for(answer_tokens: int, effort: str) -> int:
    """The cap for one call: room for the answer, plus room for reasoning when it is on (reasoning tokens count
    against max_tokens). A looping model stops here instead of running to the model's own limit."""
    return answer_tokens + (0 if effort == "off" else 24000)


PILOT_FRAC, PILOT_MIN, PILOT_SLACK = 0.02, 20, 1.2   # D56: judge a run's cost on its first 2% (≥ 20 items)


def _cost_status(budget: float | None = None) -> float:
    """Print where spend stands before a run (D56: project total, the week against the aim, OpenRouter's limit);
    returns the project total so that close() can flag every $10 crossed. Never raises."""
    try:
        from pipeline.costs import COSTS, load, status_line
        for line in status_line(budget, remote="PYTEST_CURRENT_TEST" not in os.environ):
            log(line)
        return float(load().cost.sum()) if COSTS.exists() else 0.0
    except Exception as e:  # noqa: BLE001
        log(f"(cost status unavailable: {e})")
        return 0.0


class Run:
    """Context for one logged model run."""

    def __init__(self, stage: str, model: str, prompt_name: str, prompt_version: str,
                 input_checksum: str, codebook_version: str = "", notes: str = "", budget: float | None = None,
                 planned: int | None = None):
        """`budget`: the run's --budget (status line, D56). `planned`: items this run is to do, counted as record()
        counts them; with both, `over()` stops a run whose pilot projects past its budget."""
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        slug = model.split("/")[-1].replace(":", "-")
        self.id = f"{stamp}_{stage}_{slug}"
        self.dir = RUNS / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta = {"run_id": self.id, "date": stamp, "stage": stage, "model": model,
                     "prompt": f"{prompt_name}_{prompt_version}", "prompt_version": prompt_version,
                     "codebook_version": codebook_version, "input_checksum": input_checksum,
                     "n_items": 0, "n_calls": 0, "n_cached": 0, "input_tokens": 0,
                     "output_tokens": 0, "cost_usd": 0.0, "notes": notes}
        self.out = (self.dir / "outputs.jsonl").open("a", encoding="utf-8")
        LOG_FILE[:] = [self.dir / "log.txt"]
        self.lock = __import__("threading").Lock()
        self.spend_before = _cost_status(budget)
        self.planned, self._said = planned, False

    def over(self, budget: float) -> bool:
        """True when the run must stop: it has cost `budget`, or (D56, the pilot) after the first PILOT_FRAC of the
        planned items (at least PILOT_MIN) its projected total passes PILOT_SLACK × budget. Says why, once."""
        cost, done = self.meta["cost_usd"], self.meta["n_items"]
        if cost >= budget:
            reason = f"budget ${budget} reached"
        elif (self.planned and done >= max(PILOT_MIN, PILOT_FRAC * self.planned) and done < self.planned
              and (proj := cost / done * self.planned) > PILOT_SLACK * budget):
            reason = (f"pilot: {done} of {self.planned} items cost ${cost:.3f}, so the run projects to ≈ ${proj:.2f}, "
                      f"over its --budget ${budget}")
        else:
            return False
        if not self._said:
            self._said = True
            log(f"STOP ({reason}): a re-run with a higher --budget continues where this one stopped (D56)")
            from pipeline import runinfo     # exit non-zero at the end, so a chain (`a && b`) stops here (2026-12-16)
            runinfo.set_outcome("stopped", f"budget: {reason}"[:120])
        return True

    def record(self, result: dict, items: list[dict]) -> None:
        with self.lock:
            self._record(result, items)
            self.out.flush()
            (self.dir / "meta.json").write_text(json.dumps(self.meta, indent=2, ensure_ascii=False), encoding="utf-8")

    def _record(self, result: dict, items: list[dict]) -> None:
        u = result.get("usage", {})
        self.meta["n_calls"] += 1
        self.meta["n_cached"] += int(result.get("cached", False))
        if not result.get("cached"):
            self.meta["input_tokens"] += u.get("prompt_tokens", 0)
            self.meta["input_tokens_cached"] = (self.meta.get("input_tokens_cached", 0)
                                                + int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0))
            self.meta["output_tokens"] += u.get("completion_tokens", 0)
            self.meta["cost_usd"] += float(u.get("cost", 0) or 0)
        self.meta["n_items"] += len(items)
        for it in items:
            self.out.write(json.dumps(it, ensure_ascii=False) + "\n")

    def close(self, estimate_usd: float | str = "") -> None:
        self.out.close()
        self.meta["cost_usd"] = round(self.meta["cost_usd"], 6)
        (self.dir / "meta.json").write_text(json.dumps(self.meta, indent=2, ensure_ascii=False), encoding="utf-8")
        new = not COSTS.exists() or COSTS.stat().st_size == 0
        with COSTS.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            if new:
                w.writerow(["run_id", "date", "stage", "model", "prompt_version", "codebook_version",
                            "n_items", "input_tokens", "output_tokens", "cost_usd", "estimate_usd", "notes"])
            m = self.meta
            w.writerow([m["run_id"], m["date"], m["stage"], m["model"], m["prompt"],
                        m["codebook_version"], m["n_items"], m["input_tokens"], m["output_tokens"],
                        m["cost_usd"], estimate_usd, m["notes"]])
        try:
            from pipeline.costs import flags_after
            for line in flags_after(self.spend_before, float(m["cost_usd"])):
                log(line)
        except Exception as e:  # noqa: BLE001 — cost flags must never break a finished run
            log(f"(cost flags unavailable: {e})")
