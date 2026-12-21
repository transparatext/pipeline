"""Which M2 windows set the pass-A/B scripts work on: the original run, or a supplement (D30).

    MK_SUPP=supp2 uv run python -m pipeline.mk_entries ...      # every input/output switches to the *_supp2 files

Unset (default): the original files (windows.jsonl, mk_entries_v4_<model>.csv, mk_compare_full_v4.csv,
mk_decisions_v4.csv, mk_entries_bounded_v1.csv, mk_fields_v6_<model>.csv), byte for byte as before.
Set: windows_<supp>.jsonl and the same names with "_<supp>" before ".csv". Supplement window ids and pass-B
entry ids carry the prefix "<s2>:" so they never collide with the original ones.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from pipeline.paths import DATA

SUPP = os.environ.get("MK_SUPP", "").strip()
if SUPP and not re.fullmatch(r"supp\d+", SUPP):
    raise SystemExit(f"MK_SUPP must look like 'supp2', not {SUPP!r}")
SFX = f"_{SUPP}" if SUPP else ""
PREFIX = f"s{SUPP[4:]}:" if SUPP else ""


def windows_path() -> Path:
    from pipeline.mk_segment import OUT
    return OUT.with_name(f"windows{SFX}.jsonl")


def with_sfx(p: Path) -> Path:
    """data/interim/x.csv -> data/interim/x_supp2.csv when a supplement is selected."""
    return p.with_name(f"{p.stem}{SFX}{p.suffix}") if SFX else p


def catalogue_of(window_id: str) -> str:
    """'s2:1840_Oster:123' -> '1840_Oster'."""
    return re.sub(r"^s\d+:", "", window_id).split(":")[0]


def pass_b_frame(columns: list[str] | None = None):
    """All pass-B records: the original run plus every supplement run present (mk_fields_v6_*_supp*.csv)."""
    import pandas as pd
    d = DATA / "data" / "interim"
    files = [d / "mk_fields_v6_deepseek-v4-flash.csv", *sorted(d.glob("mk_fields_v6_deepseek-v4-flash_supp*.csv"))]
    frames = [pd.read_csv(f, dtype=str, keep_default_na=False, low_memory=False, usecols=columns) for f in files
              if f.exists()]
    return pd.concat(frames, ignore_index=True)
