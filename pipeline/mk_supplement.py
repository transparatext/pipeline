"""M2 supplement run (D30): the whole pass A -> decisions -> boundaries -> pass B chain on the supplement windows,
in one resumable command for David's laptop.

    caffeinate -i uv run python -m pipeline.mk_supplement                # supp2, default budgets
    caffeinate -i uv run python -m pipeline.mk_supplement --dry-run      # print the steps only

Every step is one of the existing scripts, run with MK_SUPP=<supp> so that all inputs and outputs are the
`*_<supp>` files (pipeline/mk_variant.py); the original run's files are never touched. Each step resumes on its
own (finished windows / entries are skipped, model calls are cached), so after an interruption the same command
continues. A step that fails stops the chain; its log says why.

Steps (budgets in USD, hard stops per step):
  1. windows        mk_segment --supplement (supplement-2 signals; lines outside decided entries)
  2. pass A         mk_entries: DeepSeek V4 Flash and Haiku 5.5, in parallel
  3. re-ask         windows a model skipped (mk_compare --reask -> mk_entries --ids --redo)
  4. compare        mk_compare -> mk_compare_full_v4_<supp>.csv
  5. tie-break      GPT-5.6 Luna on the REVIEW/SKIPPED windows
  6. decide+bounds  mk_decide (D27 rule), mk_bounds
  7. pass B         mk_fields v6, DeepSeek; then --retry-empty
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

from pipeline.llm import ROOT, log

PY = [sys.executable, "-m"]
A, B, T = "deepseek/deepseek-v4-flash", "anthropic/claude-haiku-5.5", "openai/gpt-5.6-luna"


def run(cmd: list[str], env: dict, dry: bool) -> None:
    log("$ MK_SUPP=" + env["MK_SUPP"] + " " + " ".join(cmd))
    if dry:
        return
    r = subprocess.run(cmd, env=env, cwd=CODE)
    if r.returncode != 0:
        raise SystemExit(f"step failed (exit {r.returncode}); fix and re-run the same command to continue")


def parallel(cmds: list[list[str]], env: dict, dry: bool) -> None:
    for c in cmds:
        log("$ MK_SUPP=" + env["MK_SUPP"] + " " + " ".join(c) + "   (in parallel)")
    if dry:
        return
    procs = [subprocess.Popen(c, env=env, cwd=CODE) for c in cmds]
    codes = [p.wait() for p in procs]
    if any(codes):
        raise SystemExit(f"a parallel step failed (exit codes {codes}); re-run the same command to continue")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--supp", default="supp2")
    ap.add_argument("--budget-a", type=float, default=2.0, help="per pass-A model")
    ap.add_argument("--budget-t", type=float, default=0.8, help="tie-breaker")
    ap.add_argument("--budget-b", type=float, default=1.5, help="pass B")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sample", type=int, help="pass A on N windows only (an end-to-end test)")
    a = ap.parse_args()
    env = {**os.environ, "MK_SUPP": a.supp}
    sfx = f"_{a.supp}"
    D = ROOT / "data" / "interim"
    ea, eb = (D / f"mk_entries_v4_{m.split('/')[-1]}{sfx}.csv" for m in (A, B))
    cmp_out = D / f"mk_compare_full_v4{sfx}.csv"
    reask = D / f"mk_reask{sfx}"
    t0 = time.time()

    log(f"=== 1. windows ({a.supp})")
    run(PY + ["pipeline.mk_segment", "--supplement"], env, a.dry_run)

    log("=== 2. pass A, two models in parallel")
    w = str(a.workers)
    which = ["--sample", str(a.sample)] if a.sample else ["--all"]
    parallel([PY + ["pipeline.mk_entries", "--model", m, *which, "--budget", str(a.budget_a), "--workers", w]
              for m in (A, B)], env, a.dry_run)

    log("=== 3. re-ask windows a model skipped")
    run(PY + ["pipeline.mk_compare", str(ea), str(eb), "--reask", str(reask)], env, a.dry_run)
    for m, f in ((A, ea), (B, eb)):
        ids = Path(f"{reask}_{f.stem}.txt")
        if a.dry_run or (ids.exists() and ids.read_text(encoding="utf-8").split()):
            run(PY + ["pipeline.mk_entries", "--model", m, "--ids", str(ids), "--redo", "--budget", "0.5"],
                env, a.dry_run)

    log("=== 4. compare")
    run(PY + ["pipeline.mk_compare", str(ea), str(eb), "--out", str(cmp_out)], env, a.dry_run)

    log("=== 5. tie-breaker on REVIEW/SKIPPED windows")
    tb_ids = D / f"mk_tiebreak_ids{sfx}.txt"
    if not a.dry_run:
        c = pd.read_csv(cmp_out, dtype=str, usecols=["window", "decision"]).fillna("")
        ids = sorted(set(c[c.decision.isin(["REVIEW", "SKIPPED"])].window))
        tb_ids.write_text("\n".join(ids) + "\n", encoding="utf-8")
        log(f"{len(ids)} windows for the tie-breaker")
    run(PY + ["pipeline.mk_entries", "--model", T, "--ids", str(tb_ids), "--budget", str(a.budget_t),
              "--workers", w], env, a.dry_run)

    log("=== 6. decisions and boundaries")
    run(PY + ["pipeline.mk_decide"], env, a.dry_run)
    run(PY + ["pipeline.mk_bounds"], env, a.dry_run)

    log("=== 7. pass B")
    # --keep-matching: if the entry list changed since pass B started (e.g. pass A was completed after an
    # interruption), keep the still-valid results, drop stale entries, do the new ones
    run(PY + ["pipeline.mk_fields", "--model", A, "--all", "--keep-matching", "--budget", str(a.budget_b),
              "--workers", w], env, a.dry_run)
    run(PY + ["pipeline.mk_fields", "--model", A, "--all", "--keep-matching", "--retry-empty", "--budget", "0.2"],
        env, a.dry_run)
    log(f"=== supplement {a.supp} done in {(time.time() - t0) / 60:.0f} min — push data/interim/*{sfx}*, runs/, "
        f"reports/costs.csv")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
