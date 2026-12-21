"""What lies behind a survey's error rows (2026-12-14): for a few books per kind of error in `<corpus>_survey_books.csv`,
the survey is run again on that copy with the current code, and every answer it reads is shown (its first lines),
with the error's full traceback. For errors the cloud cannot see because it cannot reach the library (the Bavarian
digipool's METS, TU Darmstadt): paste the report to Claude.

Mostly read from cache/ (the survey keeps every answer); a few requests where something was not kept. Polite as the
survey (resolver.net). $0 (no model calls). Writes reports/survey_errors_<corpus>.md.

    uv run python scripts/show_survey_errors.py --corpus vd17 --per-kind 2
    uv run python scripts/show_survey_errors.py --corpus vd17 --match "junk after" --full   # whole answers too
"""
from __future__ import annotations

import argparse
import re
import sys
import traceback
from pathlib import Path

import pandas as pd

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)


def main() -> None:
    from resolver import net, survey, survey_all
    net.HOST_DOWN_AFTER = 3     # a host down while others answer is skipped at once, not retried for hours (D74)
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", choices=["vd17", "vd18", "mk"], default="vd17")
    ap.add_argument("--per-kind", type=int, default=2, help="books per kind of error")
    ap.add_argument("--match", default="error", help="regex on the status column")
    ap.add_argument("--full", action="store_true", help="also keep every answer whole, in reports/survey_errors_<corpus>/")
    a = ap.parse_args()
    books = pd.read_csv(ROOT / "data" / "interim" / f"{a.corpus}_survey_books.csv", dtype=str).fillna("")
    last = books.drop_duplicates("record_id", keep="last")
    bad = last[last.status.str.contains(a.match, regex=True)]
    kind = bad.status.str.replace(r"\d+", "N", regex=True).str[:60]
    picked = bad.groupby(kind, group_keys=False).head(a.per_kind)
    copies = {"vd17": survey_all.copies_vd17, "vd18": survey_all.copies_vd18, "mk": survey_all.copies_mk}[a.corpus]()
    seen: list[tuple[str, str, str]] = []
    real_get = survey.get

    def get(url, kind, cache=True):
        raw = real_get(url, kind, cache)
        seen.append((kind, url, raw or "(nothing: 404)"))
        return raw

    survey.get = get
    path = ROOT / "reports" / f"survey_errors_{a.corpus}.md"
    full = ROOT / "reports" / f"survey_errors_{a.corpus}"
    out = [f"# Survey errors behind `{a.corpus}_survey_books.csv`\n", f"{len(bad)} books with status ~ `{a.match}`; "
           f"{len(picked)} shown ({a.per_kind} per kind).\n"]
    for r in picked.itertuples():
        print(f"{r.record_id}  {r.status[:80]}", flush=True)
        same = copies[(copies.record_id == r.record_id) & (copies.provider == r.provider)]
        copy = {"record_id": r.record_id, "url": r.url, "provider": r.provider,
                "vd": same.vd.iloc[0] if len(same) and "vd" in same else re.sub(r"^vd1[78]:", "", r.record_id),
                "alt": [u for u in same.url if u != r.url]}   # as survey_all.pick gives them
        seen.clear()
        out.append(f"\n## `{r.record_id}` {r.provider}\n\nwas: `{r.status}`  \nlink: {r.url or '(empty)'}  \n"
                   f"alt: {copy.get('alt', '')}\n")
        try:
            info, _ = survey.survey(copy)
            out.append(f"now: `{info.get('status')}` manifest {info.get('manifest', '')} pages {info.get('n_pages', '')}\n")
        except Exception:  # noqa: BLE001
            out.append("now:\n```\n" + traceback.format_exc()[-2500:] + "```\n")
        for kind_, url, raw in seen:
            out.append(f"- `{kind_}` {url}\n```\n{raw[:600]}\n```\n")
            if a.full:
                full.mkdir(parents=True, exist_ok=True)
                slug = re.sub(r"\W+", "_", url.split("//")[-1])[:80]
                name = f"{len(list(full.iterdir())) + 1:03d}_{slug}.txt"
                (full / name).write_text(f"{url}\n\n{raw}", encoding="utf-8")
                out.append(f"  whole: `reports/survey_errors_{a.corpus}/{name}`\n")
        path.write_text("\n".join(out), encoding="utf-8")     # after each book: a stopped run keeps what it saw
    print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
