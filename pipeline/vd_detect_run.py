"""Detection on the VD survey (D29, D33) in one resumable command for David's laptop:
fetch the MDZ block pages, classify the candidate blocks, write the 40-book check sheet.

    caffeinate -i uv run python -m pipeline.vd_detect_run              # VD18 + VD17, MDZ + SBB
    caffeinate -i uv run python -m pipeline.vd_detect_run --dry-run    # print the steps only

Steps (each one resumes on its own: finished books are skipped, model calls are cached):
  0. M1 funnel test first (review F5): resolver.survey_all --source tpdp (the 473's 154 MDZ copies), resolver.mdz_pages
     --source tpdp, pipeline.detect on them, pipeline.m1_detect_eval --funnel -> reports/m1_funnel_test.md
     (≈ 2,500 MDZ requests, half a day of MDZ's allowance)
  1. per source (vd18, then vd17):
     a. resolver.ia_text --source s                   (D36: the MDZ books on the Internet Archive's mirror of BSB
                                                       scans — about half of them; three IA requests a book, no MDZ
                                                       request; ≈ 1–2 h for VD18)
     b. resolver.ia_text --source s --check           -> reports/ia_text_check_<s>.md: IA vs MDZ text on pages MDZ
                                                       gave before; IA text is used only if this passes
     c. resolver.mdz_pages --source s                 (v2: extra search per book, second tier; books matched to
                                                       the 473 first, then books on IA (no MDZ requests), then the
                                                       rest at MDZ's ≈ 5,000 requests a day; v1 books upgraded from
                                                       the page cache)
  2. pipeline.detect on the MDZ pages                 -> <source>_detect_blocks.csv / _books.csv
  3. pipeline.detect on the SBB pages of the survey   -> <source>_sbb_detect_*  (VD18 SBB: whatever the survey
                                                         has done so far; re-run when it is finished)
  4. scripts.detect_check_sheet                       -> data/gold/todo/vd_detect_check.csv (40 books, for David)
Cost: ≈ $0.0002 per block with DeepSeek V4 Flash (test of 2026-11-29: 45 blocks, $0.008) → ≈ $2–3 in all;
hard stop per step with --budget (default $3), within D29's $15.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time

from pipeline.llm import ROOT, log

PY = [sys.executable, "-m"]
D = ROOT / "data" / "interim"


def run(cmd: list[str], dry: bool) -> None:
    log("$ " + " ".join(cmd))
    if dry:
        return
    r = subprocess.run(cmd, cwd=CODE)
    if r.returncode != 0:
        raise SystemExit(f"step failed (exit {r.returncode}); fix and re-run the same command to continue")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="vd18,vd17")
    ap.add_argument("--model", default="deepseek/deepseek-v4-flash")
    ap.add_argument("--budget", type=float, default=3.0, help="per detection step")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-tpdp", action="store_true", help="skip step 0 (the M1 funnel test)")
    ap.add_argument("--no-ia", action="store_true", help="MDZ only, no Internet Archive text (D36)")
    a = ap.parse_args()
    t0 = time.time()
    srcs = a.sources.split(",")
    det = ["--model", a.model, "--budget", str(a.budget), "--workers", str(a.workers)]

    if not a.skip_tpdp:
        log("=== 0. M1 funnel test: the dissertation's MDZ copies")
        run(PY + ["resolver.survey_all", "--source", "tpdp", "--providers", "BSB München (MDZ)"], a.dry_run)
        run(PY + ["resolver.mdz_pages", "--source", "tpdp"], a.dry_run)
        run(PY + ["pipeline.detect", "--pages", str(D / "tpdp_mdz_pages.csv"), "--out-prefix", "tpdp_mdz_detect",
                  *det], a.dry_run)
        run(PY + ["pipeline.m1_detect_eval", "--funnel"], a.dry_run)
        log("    M1 funnel test written: reports/m1_funnel_test.md — worth pushing now (see the end of this file)")
    log("=== 1. MDZ block pages (Internet Archive text first, D36)")
    for s in srcs:
        if not a.no_ia:
            run(PY + ["resolver.ia_text", "--source", s], a.dry_run)
            run(PY + ["resolver.ia_text", "--source", s, "--check"], a.dry_run)
        run(PY + ["resolver.mdz_pages", "--source", s] + (["--no-ia"] if a.no_ia else []), a.dry_run)
    log("=== 2. detection on the MDZ pages")
    for s in srcs:
        run(PY + ["pipeline.detect", "--pages", str(D / f"{s}_mdz_pages.csv"), "--out-prefix", f"{s}_detect",
                  *det], a.dry_run)
    log("=== 3. detection on the SBB pages of the survey")
    for s in srcs:
        p = D / f"{s}_survey_pages.csv"
        if a.dry_run or (p.exists() and p.stat().st_size):
            run(PY + ["pipeline.detect", "--pages", str(p), "--out-prefix", f"{s}_sbb_detect", *det], a.dry_run)
    log("=== 4. check sheet")
    run(PY + ["scripts.detect_check_sheet"], a.dry_run)
    log(f"=== done in {(time.time() - t0) / 3600:.1f} h — push data/interim/*_mdz_*.csv, *_detect_*.csv, "
        f"tpdp_mdz_survey_*.csv, *_ia_copies.csv, *_ia_check.json, reports/ia_text_check_*.md, reports/m1_funnel_test.md, data/gold/todo/vd_detect_check.csv, runs/, reports/costs.csv")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
