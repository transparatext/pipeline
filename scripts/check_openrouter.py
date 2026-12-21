"""Diagnose the OpenRouter key without revealing it.

    uv run python -m scripts.check_openrouter

Prints: whether .env was found, the key's length and first 3 characters, whether it contains spaces/quotes/
line breaks, whether the shell also sets the variable, and OpenRouter's verdict on the key (label, usage, limit;
never the key itself).
"""
import os
from pathlib import Path

import requests
from dotenv import dotenv_values

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import CODE, DATA as ROOT  # the data folder (pipeline.paths)


def main() -> None:
    env = CODE / ".env"
    print("code version:", (CODE / ".git" / "HEAD").exists() and os.popen(f"git -C {CODE} log --oneline -1").read().strip())
    print(".env found:", env.exists(), "| other .env* files:", [p.name for p in CODE.glob(".env*")])
    file_key = (dotenv_values(env).get("OPENROUTER_API_KEY") or "") if env.exists() else ""
    shell_key = os.environ.get("OPENROUTER_API_KEY")
    print("shell also sets OPENROUTER_API_KEY:", shell_key is not None,
          "| same as .env:", shell_key == file_key if shell_key is not None else "-")
    k = file_key
    print(f"key in .env: length {len(k)}, starts with {k[:3]!r}, "
          f"spaces/line breaks inside: {any(c.isspace() for c in k)}, quotes: {any(c in chr(34) + chr(39) for c in k)}")
    if not k:
        print("-> no key read from .env; check the line reads OPENROUTER_API_KEY=<key>")
        return
    r = requests.get("https://openrouter.ai/api/v1/auth/key", headers={"Authorization": f"Bearer {k.strip()}"},
                     timeout=30)
    print("OpenRouter says:", r.status_code, r.text[:300].replace(k, "<key>"))


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
