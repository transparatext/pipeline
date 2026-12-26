"""M2: classify and parse Messkatalog entries with a cheap LLM (OpenRouter).

    # pilot (stratified sample), here or locally:
    uv run python -m pipeline.mk_classify --model anthropic/claude-haiku-5.5 --sample 60
    # full run (locally, D13): resumable; re-running skips entries already done
    uv run python -m pipeline.mk_classify --model anthropic/claude-haiku-5.5 --all

Input:  data/raw/new_master_translations.csv (one row = one extracted entry; `mk_id` = row number)
Output: runs/<run_id>/outputs.jsonl (one JSON per entry, with mk_id) + meta.json; cost in reports/costs.csv
        data/interim/mk_classified_<model-slug>.csv (all outputs of this model and prompt version, merged)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from pipeline.llm import ROOT, Run, call, load_prompt, sha256

SRC = ROOT / "data" / "raw" / "new_master_translations.csv"
PROMPT, PROMPT_VERSION = "mk_classify", "v1"
BATCH = 20
SEED = 1750
MAX_ENTRY_CHARS = 1500  # a few entries are whole OCR pages (max 8,696 chars); truncated for the model

KINDS = ["translation", "bilingual", "exercise_book", "about_translation", "not_translation",
         "noise", "unclear"]
FIELDS = ["author", "title", "translator", "place", "publisher", "format", "volumes", "edition",
          "signal", "note"]
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["entries"],
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["id", "kind", "segmentation", "target_language", "source_language",
                     "certainty", *FIELDS],
        "properties": {
            "id": {"type": "integer"},
            "kind": {"type": "string", "enum": KINDS},
            "segmentation": {"type": "string", "enum": ["complete", "fragment", "merged"]},
            "target_language": {"type": "string"},
            "source_language": {"type": "string"},
            "certainty": {"type": "string", "enum": ["certain", "likely", "unsure"]},
            **{f: {"type": "string"} for f in FIELDS},
        }}}},
}


def load_entries() -> pd.DataFrame:
    df = pd.read_csv(SRC, dtype=str)
    df.insert(0, "mk_id", range(2, len(df) + 2))  # = row in the raw CSV (header = row 1)
    return df


def stratified_sample(df: pd.DataFrame, n: int, seed: int = SEED) -> pd.DataFrame:
    """Equal draws per (confidence × era) cell, so rare low-confidence and early entries show up."""
    era = pd.cut(df.year.astype(int), [1500, 1700, 1750, 1800, 1830, 1900],
                 labels=["<1700", "1700-49", "1750-99", "1800-30", ">1830"])
    cells = df.groupby([df.confidence, era], observed=True)
    k = max(1, n // cells.ngroups)
    return (cells.apply(lambda g: g.sample(min(k, len(g)), random_state=seed), include_groups=False)
            .reset_index(level=[0, 1], drop=True).loc[lambda x: ~x.index.duplicated()]
            .pipe(lambda x: df.loc[x.index]).head(n))


def done_ids(model: str) -> set[int]:
    out = merged_path(model)
    return set(pd.read_csv(out).mk_id) if out.exists() else set()


def merged_path(model: str) -> Path:
    slug = model.split("/")[-1].replace(":", "-")
    return ROOT / "data" / "interim" / f"mk_classified_{PROMPT_VERSION}_{slug}.csv"


def user_message(batch: pd.DataFrame) -> str:
    lines = [f"[{r.mk_id}] ({r.catalogue_id}) {str(r.entry_raw)[:MAX_ENTRY_CHARS]}"
             for r in batch.itertuples()]
    return "Entries:\n\n" + "\n\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--sample", type=int, help="stratified pilot sample of this size")
    g.add_argument("--all", action="store_true")
    g.add_argument("--ids", help="file with one mk_id per line")
    ap.add_argument("--limit", type=int, help="stop after this many entries (cost guard)")
    a = ap.parse_args()

    df = load_entries()
    if a.sample:
        todo = stratified_sample(df, a.sample)
    elif a.ids:
        ids = {int(x) for x in Path(a.ids).read_text(encoding="utf-8").split()}
        todo = df[df.mk_id.isin(ids)]
    else:
        todo = df
    todo = todo[~todo.mk_id.isin(done_ids(a.model))]
    if a.limit:
        todo = todo.head(a.limit)
    if todo.empty:
        print("nothing to do")
        return

    system, _ = load_prompt(PROMPT, PROMPT_VERSION)
    run = Run("mk_classify", a.model, PROMPT, PROMPT_VERSION,
              budget=getattr(a, "budget", None), input_checksum=sha256(SRC.read_bytes()),
              notes=f"{'sample ' + str(a.sample) if a.sample else 'ids/all'}; {len(todo)} entries")
    results = []
    try:
        for start in range(0, len(todo), BATCH):
            batch = todo.iloc[start:start + BATCH]
            res = call(a.model, system, user_message(batch), SCHEMA, seed=SEED)
            got = {e["id"]: e for e in res["content"]["entries"]}
            items = []
            for r in batch.itertuples():
                e = got.get(r.mk_id)
                if e is None:
                    continue  # model skipped it; picked up on the next run
                e = {"mk_id": r.mk_id, **{k: v for k, v in e.items() if k != "id"}}
                e["signal_verified"] = int(bool(e["signal"]) and e["signal"] in str(r.entry_raw))
                e["model"], e["prompt_version"], e["run_id"] = a.model, PROMPT_VERSION, run.id
                items.append(e)
            run.record(res, items)
            results += items
            print(f"  {start + len(batch)}/{len(todo)}  cost so far ${run.meta['cost_usd']:.4f}",
                  flush=True)
    finally:
        run.close()
        if results:
            out = merged_path(a.model)
            new = pd.DataFrame(results)
            if out.exists():
                new = pd.concat([pd.read_csv(out), new]).drop_duplicates("mk_id", keep="last")
            new.sort_values("mk_id").to_csv(out, index=False, lineterminator="\n")
        print(json.dumps({k: run.meta[k] for k in ("run_id", "n_items", "input_tokens",
                                                     "output_tokens", "cost_usd")}))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
