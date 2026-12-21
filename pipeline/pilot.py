"""Pilot gate: a run checks the first 10% of what it produced before it spends the rest (David, 2026-12-10).

Runs go over their items in a random order (fixed seed), so the first 10% is a fair sample. When that much is done, the
run calls its own checks (each a rule with a threshold, written before the run, never after seeing the numbers), writes
`runs/<run>/pilot.md` with the checks and a few sample outputs to eyeball, and then:

- every check passes → the run goes on by itself (an overnight run is not held up);
- a check marked `stop` fails → the run stops; nothing is lost (outputs so far are kept, pages and model answers are
  cached). Fix the cause, or if the check was wrong, go on with `--no-pilot`;
- `--pilot-only` → the run always stops after the pilot, for a human look before the rest (new steps, new versions).

Checks marked `warn` only print. The cost pilot (D56, `pipeline.llm`: the first 2% projects the cost) stays separate.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

FRAC, MIN_ITEMS, MAX_ITEMS = 0.10, 20, 400


@dataclass
class Check:
    name: str          # what is checked, in words
    value: str         # what the pilot found
    ok: bool
    rule: str          # the threshold, fixed before the run
    level: str = "stop"   # stop | warn


def size(total: int) -> int:
    """How many items the pilot judges: 10%, at least 20 (or all), at most 400."""
    return min(total, max(MIN_ITEMS, min(MAX_ITEMS, round(total * FRAC))))


def share(n: int, d: int) -> str:
    return f"{n} of {d} ({n / d:.0%})" if d else "0 of 0"


def judge(checks: list[Check], samples: list[str], run_dir: Path, n_done: int, total: int,
          pilot_only: bool, log=print) -> bool:
    """Write the pilot report, print it, and say whether the run may go on."""
    failed = [c for c in checks if not c.ok and c.level == "stop"]
    warned = [c for c in checks if not c.ok and c.level == "warn"]
    verdict = ("STOP: a check failed" if failed else "pilot only: stopping for a look" if pilot_only
               else "go on" + (" (with warnings)" if warned else ""))
    lines = [f"# Pilot: the first {n_done} of {total} items", "", f"**Verdict: {verdict}.**", "",
             "| check | found | rule | result |", "|---|---|---|---|"]
    for c in checks:
        res = "ok" if c.ok else ("FAIL" if c.level == "stop" else "warning")
        lines.append(f"| {c.name} | {c.value} | {c.rule} | {res} |")
    lines += ["", "## Samples to eyeball", "", *[f"- {s}" for s in samples], ""]
    if failed or pilot_only:
        lines += [("Nothing is lost: outputs so far are kept and everything fetched or asked is cached. Fix the cause "
                   "and run the same command again; if a check itself was wrong, add `--no-pilot`."), ""]
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "pilot.md").write_text("\n".join(lines), encoding="utf-8")
    log(f"PILOT after {n_done} of {total}: {verdict}")
    for c in checks:
        log(f"  {'ok  ' if c.ok else ('FAIL' if c.level == 'stop' else 'warn')} {c.name}: {c.value} (rule: {c.rule})")
    log(f"  samples and details: {run_dir / 'pilot.md'}")
    if failed or pilot_only:
        from pipeline import runinfo
        runinfo.set_outcome("stopped", "pilot: " + ("; ".join(c.name for c in failed) or "stopped for a look"))
        return False
    return True
