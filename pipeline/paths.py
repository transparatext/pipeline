"""Where the code and the data live: one setting, `TRANSPARATEXT_DATA`.

The code can sit in its own folder (the public code repository), apart from a movement's data (a private data
repository). `DATA` is the folder that holds `data/`, `runs/`, `reports/`, `codebook/`, the docs about a movement's
state (`RUNS.md`, `PIPELINE.md`) and, unless `TRANSPARATEXT_CACHE` says otherwise, `cache/`. `CODE` is this code's
own folder: `pipeline/`, `resolver/`, `scripts/`, `prompts/`, and the `.env` with the keys.

Set it in the shell or in the code folder's `.env`, e.g. `TRANSPARATEXT_DATA=~/transparatext-italian`. Left unset,
the data sit in the code's own folder, as in the German repository; nothing changes there.
"""
from __future__ import annotations

import os
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]


def _setting() -> str:
    v = os.environ.get("TRANSPARATEXT_DATA", "").strip()
    if v:
        return v
    env = CODE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            k, sep, val = line.strip().partition("=")
            if sep and k.strip().removeprefix("export ").strip() == "TRANSPARATEXT_DATA":
                return val.split(" #")[0].strip().strip("'\"")
    return ""


def data_root() -> Path:
    """The data folder: `TRANSPARATEXT_DATA` if set (shell first, then the code's `.env`), else the code folder."""
    v = _setting()
    if not v:
        return CODE
    p = Path(v).expanduser().resolve()
    if not p.is_dir():
        raise SystemExit(f"TRANSPARATEXT_DATA={v} is not a folder. Point it at the data repository "
                         f"(the folder that holds data/, runs/, reports/), or leave it unset.")
    return p


DATA = data_root()
