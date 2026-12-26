"""M2 pass B: bibliographic fields for every translation entry (after pass A + mk_decide + mk_bounds).

    uv run python -m pipeline.mk_bounds                                      # once: corrected entry ranges
    uv run python -m pipeline.mk_fields --model deepseek/deepseek-v4-flash --sample 200
    uv run python -m pipeline.mk_fields --model deepseek/deepseek-v4-flash --all --budget 6

One entry = one distinct (catalogue, start_line, end_line) among the translation lines of
data/interim/mk_entries_bounded_v1.csv. The model sees the entry with 6 lines of context before (for
"Derselbe", "Ebend." and descriptions that need the entry above) and 2 after, may correct the extent, and
returns the fields; the corrected entry text is rebuilt here from the OCR lines (verbatim, traceable).
Robust like pass A (D26): parallel workers, every batch appended at once, resumable, status line every minute.

Output: data/interim/mk_fields_<prompt>_<model>.csv (one row per entry) + runs/<run_id>/.
"""
from __future__ import annotations

import argparse
import json
import difflib
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from pipeline.llm import ROOT, FatalAPIError, Run, call, check_key, load_prompt, log, sha256
from pipeline.mk_bounds import catalogue
from pipeline.mk_entries import check_inputs, repair_tail
from pipeline.mk_segment import joined
from pipeline.mk_variant import PREFIX, SFX

PROMPT, PROMPT_VERSION = "mk_fields", "v6"  # v4 layers + books; v5 paired examples; v6 David check 2
BOUNDED = ROOT / "data" / "interim" / f"mk_entries_bounded_v1{SFX}.csv"
PER_CALL = 8
BEFORE, AFTER = 6, 2
SEED = 1750

BASIS = ["printed", "context", "knowledge", "none"]
BOOL = ["description_only_marked", "has_description", "several_entries_marked", "imprint_from_context",
        "preface_mentioned", "notes_mentioned", "continuation", "role_uncertain"]
TEXT = ["heading", "author", "author_norm", "author_inferred", "title", "title_norm", "original_title",
        "translation_statement", "translator", "translator_norm", "editor_or_reviser", "preface_by", "notes_by",
        "source_language", "source_language_inferred", "target_language", "place", "publisher", "commission",
        "year", "format",
        "volumes", "edition"]
ENUM = {"is_translation": ["yes", "no", "unclear"],
        "translator_role": ["translated", "revised", "adapted", "compiled", "unclear", ""],
        "author_basis": BASIS, "source_language_basis": BASIS, "certainty": ["certain", "likely", "unsure"]}
BOOK = ["start_line", "end_line", *BOOL, *TEXT, *ENUM]
FIELDS = ["entry_id", "book_no", *BOOK]
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["entries"],
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["entry_id", "books"],
        "properties": {"entry_id": {"type": "string"}, "books": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": BOOK,
            "properties": {"start_line": {"type": "integer"}, "end_line": {"type": "integer"},
                           **{f: {"type": "boolean"} for f in BOOL}, **{f: {"type": "string"} for f in TEXT},
                           **{f: {"type": "string", "enum": v} for f, v in ENUM.items()}}}}}}}},
}
VERBATIM = ("author", "title", "translator", "publisher", "translation_statement")  # printed layer only
META = ["catalogue", "signal_lines", "borderline", "basis", "bounds_start", "bounds_end"]
COLUMNS = [*FIELDS, "own_signal", *META, "entry_text", "problems", "model", "model_served", "prompt_version", "run_id"]


def load_entries() -> list[dict]:
    """Distinct translation entries from the bounded pass-A decisions."""
    if not BOUNDED.exists():
        raise SystemExit(f"no {BOUNDED.name} yet: run  uv run python -m pipeline.mk_bounds")
    d = pd.read_csv(BOUNDED, dtype=str, low_memory=False).fillna("")
    d = d[d.is_translation == "True"]
    out = []
    for (cat, s, e), g in d.groupby(["catalogue", "start_line", "end_line"], sort=True):
        out.append({"entry_id": f"{PREFIX}{cat}:{s}-{e}", "catalogue": cat, "bounds_start": int(s), "bounds_end": int(e),
                    "signal_lines": " ".join(sorted(set(g.signal_line), key=int)),
                    "borderline": str((g.borderline == "True").any()),
                    "basis": ";".join(sorted(set(g.basis)))})
    return out


def shown_lines(en: dict) -> list[tuple[int, str]]:
    idx, txt = catalogue(en["catalogue"])
    pos = {i: k for k, i in enumerate(idx)}
    a, b = pos[en["bounds_start"]], pos[en["bounds_end"]]
    return [(idx[k], txt[k]) for k in range(max(0, a - BEFORE), min(len(idx), b + AFTER + 1))]


def render(en: dict) -> str:
    rows = [f"{'|' if en['bounds_start'] <= i <= en['bounds_end'] else ' '} [{i}] {t}" for i, t in shown_lines(en)]
    return f"### entry {en['entry_id']} (catalogue {en['catalogue']})\n" + "\n".join(rows)


def entry_text(lines: list[tuple[int, str]], a: int, b: int) -> str:
    text = ""
    for i, t in lines:
        if a <= i <= b:
            text = joined(text, t) if text else t
    return text


def _norm(s: str) -> str:
    return re.sub(r"[^a-zäöüß]", "", s.lower().replace("ſ", "s"))


def snap(value: str, text: str) -> str:
    """The span of `text` (same number of words, ±1) closest to a value that is not verbatim in it."""
    words = text.split()
    n = len(value.split())
    best, score = "", 0.0
    for k in (n - 1, n, n + 1):
        if k < 1:
            continue
        for i in range(0, max(1, len(words) - k + 1)):
            cand = " ".join(words[i:i + k]).strip(" ,.;:")
            s = difflib.SequenceMatcher(None, _norm(value), _norm(cand)).ratio()
            if s > score:
                best, score = cand, s
    return best if score >= 0.75 else ""


LEAD = re.compile(r"^(?:bey|bei|ben|apud|ap\.|verl\.|verlegts|in der|im)\s+", re.I)


def tidy(r: dict) -> list[str]:
    """Deterministic clean-ups after the model: they need no judgement, so they are not left to it."""
    problems = []
    for f in ("publisher", "commission"):
        r[f] = LEAD.sub("", r[f].strip())
    for f in ("source_language", "source_language_inferred", "target_language"):
        if r[f] and not re.fullmatch(r"[a-z]{3}", r[f]):
            if f == "source_language_inferred" and r["source_language_basis"] == "printed":
                r[f] = r["source_language"]  # the basis was put in the code field
            else:
                problems.append(f"{f}_not_a_code")
                r[f] = ""
    if not r["source_language_inferred"]:
        if r["source_language_basis"] == "printed":
            r["source_language_inferred"] = r["source_language"]
        elif r["source_language_basis"] in ("context", "knowledge") and r["source_language"] not in ("", "und"):
            # the model put an inferred language in the "as stated" field: move it
            r["source_language_inferred"], r["source_language"] = r["source_language"], "und"
            problems.append("source_language_moved")
    if len(r["title"]) > 200:
        r["title"] = r["title"][:200].rsplit(" ", 1)[0]
        problems.append("title_cut")
    return problems


def validate(r: dict, lines: list[tuple[int, str]]) -> list[str]:
    """Checks that make a model error visible: range inside the shown lines, fields copied from the text."""
    problems = []
    ids = [i for i, _ in lines]
    if not (r["start_line"] in ids and r["end_line"] in ids and r["start_line"] <= r["end_line"]):
        problems.append("line_range_invalid")
    hay = _norm(entry_text(lines, ids[0], ids[-1]))
    text = entry_text(lines, ids[0], ids[-1])
    for f in VERBATIM:
        probe = _norm(r[f])[:20]
        if probe and probe not in hay:
            fixed = snap(r[f], text)
            if fixed and _norm(fixed)[:20] in hay:
                r[f] = fixed  # printed layer repaired from the OCR text; recorded in problems
                problems.append(f"{f}_snapped")
            else:
                problems.append(f"{f}_not_verbatim")
    return problems


def out_path(model: str) -> Path:
    slug = model.split("/")[-1].replace(":", "-")
    return ROOT / "data" / "interim" / f"mk_fields_{PROMPT_VERSION}_{slug}{SFX}.csv"


def process_batch(batch: list[dict], model: str, system: str, reasoning: str, run_id: str):
    by_id = {en["entry_id"]: en for en in batch}
    res = call(model, system, "\n\n".join(render(en) for en in batch), SCHEMA, seed=SEED,
               extra={"reasoning": {"enabled": False} if reasoning == "off" else {"effort": reasoning},
                      **({"provider": {"require_parameters": True}} if model.startswith("deepseek/") else {})})
    items, seen = [], set()
    for item in res["content"]["entries"]:
        en = by_id.get(item["entry_id"])
        if en is None or item["entry_id"] in seen or not item["books"]:
            continue
        seen.add(item["entry_id"])
        lines = shown_lines(en)
        sig = {int(s) for s in en["signal_lines"].split()}
        for n, r in enumerate(item["books"], 1):
            probs = tidy(r) + validate(r, lines)
            items.append({"entry_id": item["entry_id"], "book_no": n, **{k: r[k] for k in BOOK},
                          "own_signal": any(r["start_line"] <= s <= r["end_line"] for s in sig),
                          **{k: en[k] for k in META},
                          "entry_text": "" if "line_range_invalid" in probs
                          else entry_text(lines, r["start_line"], r["end_line"]),
                          "problems": ";".join(probs), "model": model, "model_served": res.get("model_served", ""),
                          "prompt_version": PROMPT_VERSION, "run_id": run_id})
    for eid in set(by_id) - seen:  # counts as done; re-ask with --retry-empty
        items.append({"entry_id": eid, **{k: by_id[eid][k] for k in META}, "certainty": "none_returned",
                      "model": model, "prompt_version": PROMPT_VERSION, "run_id": run_id})
    return res, items


def drop_stale(out: Path, current: set) -> None:
    """Remove rows of entries that are no longer in the entry list (their ranges changed or they disappeared)."""
    if not out.exists():
        return
    d = pd.read_csv(out, dtype=str, keep_default_na=False)
    stale = ~d.entry_id.isin(current)
    if stale.any():
        d[~stale].to_csv(out, index=False, lineterminator="\n")
        log(f"--keep-matching: kept {d[~stale].entry_id.nunique()} entries, dropped {d[stale].entry_id.nunique()} stale "
            f"entries ({int(stale.sum())} rows)")
    else:
        log(f"--keep-matching: all {d.entry_id.nunique()} entries in the output are still current")


def drop_superseded_empty(out: Path) -> None:
    """After --retry-empty: remove the `none_returned` placeholder of every entry that now has real rows."""
    d = pd.read_csv(out, dtype=str, keep_default_na=False)
    real = set(d[d.certainty != "none_returned"].entry_id)
    empty = d.certainty == "none_returned"
    stale = empty & (d.entry_id.isin(real) | d.entry_id.duplicated(keep="first"))   # one placeholder at most
    if stale.any():
        d[~stale].to_csv(out, index=False, lineterminator="\n")
        log(f"removed {int(stale.sum())} superseded empty rows")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--sample", type=int, help="random sample of entries (fixed seed)")
    g.add_argument("--all", action="store_true")
    g.add_argument("--ids", help="file with one entry_id per line")
    ap.add_argument("--budget", type=float, default=2.0, help="stop when this run's cost reaches $")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--status-every", type=int, default=60)
    ap.add_argument("--retry-empty", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--keep-matching", action="store_true",
                    help="the entry list changed (e.g. pass A was completed): keep the results of entries still in "
                         "the list, drop the others, do the new ones; a changed prompt is still refused")
    ap.add_argument("--reasoning", default="off", choices=["off", "low", "medium"])
    a = ap.parse_args()

    check_key()
    entries = load_entries()
    all_ids = [e["entry_id"] for e in entries]
    entries_sha = sha256("\n".join(all_ids))
    if a.sample:
        entries = random.Random(SEED).sample(entries, a.sample)
    elif a.ids:
        want = set(Path(a.ids).read_text(encoding="utf-8").split())
        entries = [e for e in entries if e["entry_id"] in want]
    out = out_path(a.model)
    system, _ = load_prompt(PROMPT, PROMPT_VERSION)
    force = a.force
    if a.keep_matching:
        repair_tail(out)
        stamp = out.with_suffix(".inputs.json")
        if stamp.exists() and json.loads(stamp.read_text(encoding="utf-8")).get("prompt_sha256") != sha256(system):
            raise SystemExit("the prompt changed since this output was started: --keep-matching does not mix prompts")
        drop_stale(out, set(all_ids))
        force = True
    check_inputs(out, sha256(system), entries_sha, force)
    repair_tail(out)
    if out.exists():
        prev = pd.read_csv(out, usecols=["entry_id", "certainty"], dtype=str)
        done = set(prev.entry_id) if not a.retry_empty else set(prev[prev.certainty != "none_returned"].entry_id)
        entries = [e for e in entries if e["entry_id"] not in done]
    if not entries:
        log("nothing to do")
        return

    run = Run("mk_fields", a.model, PROMPT, PROMPT_VERSION,
              budget=getattr(a, "budget", None), input_checksum=entries_sha,
              notes=f"{'sample ' + str(a.sample) if a.sample else 'ids/all'}; {len(entries)} entries")
    batches = [entries[i:i + PER_CALL] for i in range(0, len(entries), PER_CALL)]
    lock = threading.Lock()
    stats = {"n": 0, "failed": 0, "t0": time.time()}
    stop = threading.Event()

    def write(items):
        with lock:
            df = pd.DataFrame(items).reindex(columns=COLUMNS)
            for c in ("book_no", "start_line", "end_line"):   # keep integers integer when a batch has gaps
                df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
            df.to_csv(out, mode="a", header=not out.exists(),
                                                               index=False, lineterminator="\n")

    def status(final=False):
        el = time.time() - stats["t0"]
        rate = stats["n"] / el if el else 0
        eta = (len(entries) - stats["n"]) / rate if rate else 0
        log(f"{'DONE ' if final else ''}{stats['n']}/{len(entries)} entries ({stats['n'] / len(entries):.0%}) | "
            f"{rate * 60:.0f}/min | ETA {eta / 60:.0f} min | ${run.meta['cost_usd']:.3f} | "
            f"failed batches {stats['failed']}")

    def heartbeat():
        while not stop.wait(a.status_every):
            status()

    def work(batch):
        if stop.is_set() or run.over(a.budget):
            return
        try:
            res, items = process_batch(batch, a.model, system, a.reasoning, run.id)
        except FatalAPIError as exc:
            if not stop.is_set():
                log(f"FATAL — stopping the run: {exc}")
            stop.set()
            return
        except Exception as exc:  # noqa: BLE001 - logged; re-running picks it up
            with lock:
                stats["failed"] += 1
            log(f"batch failed, will be retried on the next run: {exc}")
            return
        run.record(res, items)
        write(items)
        with lock:
            stats["n"] += len(batch)

    log(f"{a.model}: {len(entries)} entries in {len(batches)} calls, {a.workers} workers, budget ${a.budget}")
    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            list(ex.map(work, batches))
    except KeyboardInterrupt:
        log("interrupted — everything finished so far is saved; re-run the same command to resume")
    finally:
        stop.set()
        run.meta["prompt_sha256"] = sha256(system)
        run.close()
        status(final=True)
        if a.retry_empty:
            drop_superseded_empty(out)
        if run.meta["cost_usd"] >= a.budget:
            log(f"budget ${a.budget} reached — re-run with a higher --budget to continue")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
