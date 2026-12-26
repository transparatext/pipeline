"""M2 step 2: segment + classify Messkatalog entries from the OCR windows (pipeline/mk_segment.py).

The model returns, per entry, the line range in the window plus the classification; the entry text is
rebuilt here from those lines, so it is verbatim OCR and every entry can be traced to catalogue + lines.

    uv run python -m pipeline.mk_segment                                    # once: build windows
    uv run python -m pipeline.mk_entries --model anthropic/claude-haiku-5.5 --sample 100
    uv run python -m pipeline.mk_entries --model anthropic/claude-haiku-5.5 --all --budget 12

Resumable: windows already done for this model + prompt version are skipped. `--budget` (USD) stops the
run once the logged cost of this run reaches it.

Output: data/interim/mk_entries_<prompt>_<model>.csv (one row per entry) + runs/<run_id>/.
"""
from __future__ import annotations

import argparse
import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from pipeline.llm import ROOT, FatalAPIError, Run, call, check_key, load_prompt, log, sha256
from pipeline.mk_variant import SFX, windows_path

WINDOWS = windows_path()
from pipeline.mk_segment import joined

PROMPT = "mk_entries"
PROMPT_VERSION = "v4"  # v1: bibliographic fields; v2: no D23/boundary rules; v3: "übersehen" too broad
WINDOWS_PER_CALL = 6
SEED = 1750

KINDS = ["translation", "bilingual", "exercise_book", "about_translation", "not_translation",
         "noise", "unclear"]
TEXT = ["signal"]  # v2: bibliographic fields moved to pass B (mk_fields)
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["entries"],
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["window", "start_line", "end_line", "starts_before_window", "runs_past_window",
                     "kind", "partial", "bilingual", "target_language", "source_language_stated",
                     "source_language_inferred", "certainty", *TEXT],
        "properties": {
            "window": {"type": "string"},
            "start_line": {"type": "integer"}, "end_line": {"type": "integer"},
            "starts_before_window": {"type": "boolean"}, "runs_past_window": {"type": "boolean"},
            "partial": {"type": "boolean"}, "bilingual": {"type": "boolean"},
            "kind": {"type": "string", "enum": KINDS},
            "target_language": {"type": "string"},
            "source_language_stated": {"type": "string"},
            "source_language_inferred": {"type": "string"},
            "certainty": {"type": "string", "enum": ["certain", "likely", "unsure"]},
            **{f: {"type": "string"} for f in TEXT},
        }}}},
}


def load_windows() -> list[dict]:
    if not WINDOWS.exists():
        raise SystemExit("no windows yet: run  uv run python -m pipeline.mk_segment")
    return [json.loads(l) for l in WINDOWS.open(encoding="utf-8")]


def render(w: dict) -> str:
    sig = set(w["signal_lines"])
    rows = [f"{'>>' if l['i'] in sig else '  '} [{l['i']}|{l['page']}] {l['text']}" for l in w["lines"]]
    return f"### window {w['window_id']}\n" + "\n".join(rows)


def out_path(model: str) -> Path:
    slug = model.split("/")[-1].replace(":", "-")
    return ROOT / "data" / "interim" / f"mk_entries_{PROMPT_VERSION}_{slug}{SFX}.csv"


def entry_text(w: dict, a: int, b: int) -> str:
    text = ""
    for l in w["lines"]:
        if a <= l["i"] <= b:
            text = joined(text, l["text"]) if text else l["text"]
    return text


def validate(e: dict, w: dict) -> list[str]:
    """Checks that make a model error visible instead of silent."""
    problems = []
    ids = [l["i"] for l in w["lines"]]
    if not (e["start_line"] in ids and e["end_line"] in ids and e["start_line"] <= e["end_line"]):
        problems.append("line_range_invalid")
    elif not any(e["start_line"] <= s <= e["end_line"] for s in w["signal_lines"]):
        problems.append("no_marked_line_in_range")
    if e["signal"] and e["signal"] not in "\n".join(l["text"] for l in w["lines"]) \
            and e["signal"] not in entry_text(w, ids[0], ids[-1]):
        problems.append("signal_not_verbatim")
    return problems


COLUMNS = [*SCHEMA["properties"]["entries"]["items"]["required"], "catalogue", "page", "entry_text",
           "problems", "model", "model_served", "prompt_version", "run_id"]


def check_inputs(out: Path, prompt_sha: str, windows_sha: str, force: bool) -> None:
    """Refuse to resume into an output file made with a different prompt text or different windows."""
    stamp = out.with_suffix(".inputs.json")
    now = {"prompt_sha256": prompt_sha, "windows_sha256": windows_sha}
    if stamp.exists() and out.exists():
        before = json.loads(stamp.read_text(encoding="utf-8"))
        changed = [k for k in now if before.get(k) != now[k]]
        if changed and not force:
            raise SystemExit(f"{', '.join(changed)} changed since {out.name} was started: results would mix. "
                             f"Bump the prompt version, rebuild nothing, or pass --force deliberately.")
    stamp.write_text(json.dumps(now, indent=2), encoding="utf-8")


def repair_tail(out: Path) -> None:
    """After a hard crash the last CSV line may be cut off: drop unparsable trailing rows (they are re-done)."""
    if not out.exists():
        return
    try:
        pd.read_csv(out, dtype=str)
    except pd.errors.ParserError:
        lines = out.read_text(encoding="utf-8").splitlines(keepends=True)
        for cut in range(1, 50):
            tmp = out.with_suffix(".repair")
            tmp.write_text("".join(lines[:-cut]), encoding="utf-8")
            try:
                pd.read_csv(tmp, dtype=str)
                tmp.replace(out)
                log(f"repaired {out.name}: dropped {cut} truncated line(s); those windows will be redone")
                return
            except pd.errors.ParserError:
                continue
        raise SystemExit(f"{out} is damaged beyond the last 50 lines; inspect it by hand")


def align_columns(out: Path) -> None:
    """Rewrite an older output file once if its columns differ from COLUMNS (appends must line up)."""
    if out.exists():
        old = pd.read_csv(out, dtype=str)
        if list(old.columns) != COLUMNS:
            old.reindex(columns=COLUMNS).to_csv(out, index=False, lineterminator="\n")
            log(f"{out.name}: columns updated to the current layout")


def process_batch(batch: list[dict], model: str, system: str, reasoning: str, run_id: str):
    """One model call for a batch of windows -> (result, rows). Raises on failure."""
    by_id = {w["window_id"]: w for w in batch}
    res = call(model, system, "\n\n".join(render(w) for w in batch), SCHEMA, seed=SEED,
               extra={"reasoning": {"enabled": False} if reasoning == "off" else {"effort": reasoning},
                      # route only to providers that honour every parameter, incl. the strict JSON schema
                      # (some DeepSeek providers do not, which caused failed batches on the full run).
                      # Only for DeepSeek: for Haiku and GPT-5.6 Luna no endpoint supports all our parameters (404).
                      **({"provider": {"require_parameters": True}} if model.startswith("deepseek/") else {})})
    items, seen = [], set()
    for e in res["content"]["entries"]:
        w = by_id.get(e["window"])
        if w is None:
            continue
        seen.add(w["window_id"])
        probs = validate(e, w)
        items.append({**{k: e[k] for k in SCHEMA["properties"]["entries"]["items"]["required"]},
                      "catalogue": w["catalogue"],
                      "page": next((l["page"] for l in w["lines"] if l["i"] == e["start_line"]), ""),
                      "entry_text": "" if "line_range_invalid" in probs
                      else entry_text(w, e["start_line"], e["end_line"]),
                      "problems": ";".join(probs), "model": model,
                      "model_served": res.get("model_served", ""), "prompt_version": PROMPT_VERSION,
                      "run_id": run_id})
    for wid in set(by_id) - seen:  # recorded so the window counts as done; re-ask with --retry-empty
        items.append({"window": wid, "catalogue": by_id[wid]["catalogue"], "kind": "none_returned",
                      "model": model, "prompt_version": PROMPT_VERSION, "run_id": run_id})
    return res, items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--sample", type=int, help="random sample of windows (fixed seed)")
    g.add_argument("--all", action="store_true")
    g.add_argument("--ids", help="file with one window_id per line")
    ap.add_argument("--budget", type=float, default=2.0, help="stop when this run's cost reaches $")
    ap.add_argument("--workers", type=int, default=4, help="parallel model calls")
    ap.add_argument("--status-every", type=int, default=60, help="seconds between status lines")
    ap.add_argument("--redo", action="store_true",
                    help="with --ids: ask again even if done (e.g. lines a model skipped); one window per call")
    ap.add_argument("--retry-empty", action="store_true",
                    help="re-ask windows for which the model returned nothing earlier")
    ap.add_argument("--force", action="store_true",
                    help="resume even though the prompt text or the windows changed (results would mix!)")
    ap.add_argument("--reasoning", default="off", choices=["off", "low", "medium"],
                    help="off for cheap models; some models (e.g. Sonnet 5.5) require low/medium")
    a = ap.parse_args()

    check_key()
    windows = load_windows()
    if a.sample:
        windows = random.Random(SEED).sample(windows, a.sample)
    elif a.ids:
        want = set(Path(a.ids).read_text(encoding="utf-8").split())
        windows = [w for w in windows if w["window_id"] in want]
    out = out_path(a.model)
    system, _ = load_prompt(PROMPT, PROMPT_VERSION)
    check_inputs(out, sha256(system), sha256(WINDOWS.read_bytes()), a.force)
    repair_tail(out)
    align_columns(out)
    done: set = set()
    if out.exists():
        prev = pd.read_csv(out, usecols=["window", "kind"], dtype=str)
        done = set(prev.window) if not a.retry_empty else set(prev[prev.kind != "none_returned"].window)
    if not (a.redo and a.ids):
        windows = [w for w in windows if w["window_id"] not in done]
    if not windows:
        log("nothing to do")
        return

    run = Run("mk_entries", a.model, PROMPT, PROMPT_VERSION,
              budget=getattr(a, "budget", None), input_checksum=sha256(WINDOWS.read_bytes()),
              notes=f"{'sample ' + str(a.sample) if a.sample else 'ids/all'}; {len(windows)} windows")
    per_call = 1 if a.redo else WINDOWS_PER_CALL
    batches = [windows[i:i + per_call] for i in range(0, len(windows), per_call)]
    lock = threading.Lock()
    stats = {"windows": 0, "failed": 0, "t0": time.time(), "last": 0.0}

    def write(items: list[dict]) -> None:
        """Append immediately (D26): a crash loses at most the batches in flight."""
        with lock:
            new = not out.exists()
            pd.DataFrame(items).reindex(columns=COLUMNS).to_csv(out, mode="a", header=new, index=False,
                                                               lineterminator="\n")

    def status(final: bool = False) -> None:
        el = time.time() - stats["t0"]
        rate = stats["windows"] / el if el else 0
        eta = (len(windows) - stats["windows"]) / rate if rate else 0
        log(f"{'DONE ' if final else ''}{stats['windows']}/{len(windows)} windows "
            f"({stats['windows'] / len(windows):.0%}) | {rate * 60:.0f}/min | ETA {eta / 60:.0f} min | "
            f"${run.meta['cost_usd']:.3f} | failed batches {stats['failed']}")

    stop = threading.Event()

    def heartbeat() -> None:
        """Status line every --status-every seconds even if no batch finishes (shows we are not stuck)."""
        while not stop.wait(a.status_every):
            status()

    def work(batch):
        if stop.is_set() or run.over(a.budget):
            return
        try:
            res, items = process_batch(batch, a.model, system, a.reasoning, run.id)
        except FatalAPIError as exc:
            if not stop.is_set():  # report once, not once per worker
                log(f"FATAL — stopping the run: {exc}")
            stop.set()
            return
        except Exception as exc:  # noqa: BLE001 - logged; re-running the command picks it up
            with lock:
                stats["failed"] += 1
            log(f"batch failed, will be retried on the next run: {exc}")
            return
        run.record(res, items)
        write(items)
        with lock:
            stats["windows"] += len(batch)

    log(f"{a.model}: {len(windows)} windows to do in {len(batches)} calls, {a.workers} workers, "
        f"budget ${a.budget}")
    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            list(ex.map(work, batches))
    except KeyboardInterrupt:
        log("interrupted — everything finished so far is saved; re-run the same command to resume")
    finally:
        stop.set()
        run.meta["prompt_sha256"] = sha256(system)
        run.meta["windows_sha256"] = sha256(WINDOWS.read_bytes())
        run.close()
        status(final=True)
        if run.meta["cost_usd"] >= a.budget:
            log(f"budget ${a.budget} reached — re-run with a higher --budget to continue")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
