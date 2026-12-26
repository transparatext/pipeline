"""Run tracker: every run says what it is when it starts, and `RUNS.md` lists what ran, runs and waits (David, 2026-12-10).

Two files, so that the laptop and the cloud never edit the same one (no merge conflicts on `git pull`):
- `runs/tracker.csv`, **the plan**, kept by Claude only: one row per planned run, what it does in one sentence, new or
  redo (of what, why), what it waits for, its cost, what comes next, and its planned status (waiting / done / superseded).
- `runs/status.csv`, **the log**, appended by the runs only: one line when a planned run starts (`running`) and one when it
  ends (`done`, or `stopped` on an error, Ctrl-C, a non-zero exit, a failed pilot). Merged line by line (`.gitattributes`).
A run's live status is its latest log line. Scripts run `with announce(__doc__): main()`: it prints the matching plan row
(matched on the module and its arguments) or, for an unplanned run, the docstring's first sentence.

    uv run python -m pipeline.runinfo            # print what is running, stopped and waiting (laptop)
    uv run python -m pipeline.runinfo --write    # rebuild RUNS.md (Claude, in the cloud)
"""
from __future__ import annotations

import atexit
import contextlib
import datetime as dt
import shlex
import signal
import sys
import threading
from pathlib import Path

import pandas as pd

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
TRACKER = ROOT / "runs" / "tracker.csv"
STATUS = ROOT / "runs" / "status.csv"
STATUS_COLS = ["time", "id", "event", "note"]
RUNS_MD = ROOT / "RUNS.md"
COLS = ["id", "status", "kind", "what", "command", "replaces", "why", "waits_for", "next", "cost", "started",
        "finished", "notes"]
STATUS_ORDER = ["running", "stopped", "waiting", "done", "superseded", "dropped"]
# words in a command that are not arguments of the script
_WRAP = {"caffeinate", "-i", "uv", "run", "python", "-m", "python3"}

_current: dict = {}
_stopped = False                                           # set_outcome("stopped"): exit 3 at the end


def plan() -> pd.DataFrame:
    if not TRACKER.exists():
        return pd.DataFrame(columns=COLS)
    return pd.read_csv(TRACKER, dtype=str, keep_default_na=False).reindex(columns=COLS, fill_value="")


def log_lines() -> pd.DataFrame:
    if not STATUS.exists():
        return pd.DataFrame(columns=STATUS_COLS)
    return pd.read_csv(STATUS, dtype=str, keep_default_na=False).reindex(columns=STATUS_COLS, fill_value="")


def load() -> pd.DataFrame:
    """The plan with each run's live status from the log (its latest line wins, unless the plan says superseded or
    dropped)."""
    t = plan()
    lg = log_lines().sort_values("time", kind="stable")
    for rid, g in lg.groupby("id", sort=False):
        hit = t.index[t.id == rid]
        if not len(hit) or t.at[hit[0], "status"] in ("superseded", "dropped"):
            continue
        i, last = hit[0], g.iloc[-1]
        t.at[i, "status"] = last.event
        starts = g[g.event == "running"]
        if len(starts):
            t.at[i, "started"] = starts.time.iloc[-1]
        t.at[i, "finished"] = last.time if last.event != "running" else ""
        if last.note:
            t.at[i, "notes"] = (t.at[i, "notes"] + " | " if t.at[i, "notes"] else "") + last.note
    return t


def _append(rid: str, event: str, note: str = "") -> None:
    with _locked():
        new = not STATUS.exists()
        pd.DataFrame([{"time": _now(), "id": rid, "event": event, "note": note}]).to_csv(
            STATUS, mode="a", header=new, index=False, lineterminator="\n")


@contextlib.contextmanager
def _locked():
    """Two runs in two tabs may change the tracker at once: hold a lock file while reading and writing it."""
    lock = TRACKER.with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w", encoding="utf-8") as fh:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
        except ImportError:                                    # Windows: no lock, the window is small
            pass
        yield


def _args(words: list[str]) -> tuple[str, frozenset]:
    """A command's module and its arguments: `caffeinate -i uv run python -m pipeline.tp_texts --corpus vd17 --redo`
    → ("pipeline.tp_texts", {"--corpus", "vd17", "--redo"}). Flag values count; their order does not."""
    words = [w for w in words if w not in _WRAP]
    if not words:
        return "", frozenset()
    mod = words[0].removesuffix(".py").replace("/", ".")
    return mod, frozenset(words[1:])


def match(module: str, argv: list[str], t: pd.DataFrame | None = None) -> int | None:
    """The tracker row whose command is this module with these arguments (exactly; a row's command may hold several
    alternatives separated by " ; "). Rows still to run come first."""
    t = load() if t is None else t
    want = (module, frozenset(argv))
    order = sorted(t.index, key=lambda i: STATUS_ORDER.index(t.at[i, "status"])
                   if t.at[i, "status"] in STATUS_ORDER else 9)
    for i in order:
        for cmd in str(t.at[i, "command"]).split(" ; "):
            if cmd.strip() and _args(shlex.split(cmd.strip())) == want:
                return i
    return None


def first_sentence(doc: str | None) -> str:
    text = " ".join((doc or "").split())
    if not text:
        return "(this script has no description: Claude adds one)"
    end = next((k for k in range(len(text)) if text[k] == "." and (k + 1 == len(text) or text[k + 1] == " ")), None)
    return text if end is None else text[:end + 1]


def explain(row: dict) -> list[str]:
    """The lines a run prints about itself."""
    kind = row.get("kind") or "run"
    out = [f"WHAT THIS RUN IS [{row['id']}, {kind}]: {row['what']}"]
    if row.get("replaces"):
        out.append(f"  replaces: {row['replaces']}" + (f" (why: {row['why']})" if row.get("why") else ""))
    elif row.get("why"):
        out.append(f"  why: {row['why']}")
    if row.get("cost"):
        out.append(f"  expected cost: {row['cost']}")
    if row.get("next"):
        out.append(f"  next: {row['next']}")
    out.append("  (all runs: RUNS.md)")
    return out


def _err(line: str) -> None:
    print(line, file=sys.stderr, flush=True)                 # stderr: a script's own output stays clean for pipes


class Announced(dict):
    """The tracker row of a run (empty for an unplanned one); as a context manager (`with announce(__doc__): main()`) it
    sees how the run ends: an exception, Ctrl-C or a non-zero exit (argparse errors, a failed pilot) → `stopped`."""

    def __enter__(self):
        return self

    def __exit__(self, tp, val, tb) -> bool:
        if tp is None and _stopped:
            # a stopped pilot returns normally from main(): exit 3 so a chain (`a && b`) does not go on (2026-12-16)
            raise SystemExit(3)
        if tp is not None and _current and _current.get("outcome") != "stopped":
            code = getattr(val, "code", 1) if tp is SystemExit else 1
            if code not in (0, None):
                set_outcome("stopped", f"{tp.__name__}: {val}"[:120] if tp is not SystemExit else f"exit {code}")
        return False


def announce(doc: str | None, module: str | None = None, argv: list[str] | None = None,
             echo=_err) -> Announced:
    """Print what this run is (tracker row, else the docstring's first sentence) and mark its row running. Use it as
    `with announce(__doc__):` around `main()` under `if __name__ == "__main__":` (a test checks this). `--help` and a
    missing tracker change nothing. Never raises."""
    module = module or (getattr(sys.modules.get("__main__"), "__spec__", None) and sys.modules["__main__"].__spec__.name) \
        or Path(sys.argv[0]).stem
    argv = sys.argv[1:] if argv is None else argv
    if {"-h", "--help"} & set(argv):
        return Announced()
    try:
        t = load()
        i = match(module, argv, t)
        if i is None:
            echo(f"WHAT THIS IS [{module}, not a planned run in RUNS.md]: {first_sentence(doc)}")
            return Announced()
        row = t.loc[i].to_dict()
        for line in explain(row):
            echo(line)
        _append(row["id"], "running")
    except Exception as e:  # noqa: BLE001  (the tracker must never stop a run)
        echo(f"(run tracker unavailable: {e})")
        return Announced()
    _current.clear()
    _current.update(id=row["id"], outcome="done")
    _hook_exit()
    return Announced(row)


def set_outcome(outcome: str, note: str = "") -> None:
    """What the tracker will say when this run ends: `done` (default), `stopped` (an error, Ctrl-C, a failed pilot).
    `stopped` also makes the run exit with code 3 at the end of `with announce(...)`, tracked or not."""
    global _stopped
    _stopped = outcome == "stopped"
    if _current:
        _current["outcome"], _current["note"] = outcome, note


def _now() -> str:
    return dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")


def _hook_exit() -> None:
    prev = sys.excepthook

    def hook(tp, val, tb):
        set_outcome("stopped", f"{tp.__name__}: {val}"[:120])
        prev(tp, val, tb)

    sys.excepthook = hook
    atexit.register(_finish)
    _hook_term()


def _on_term(signum, frame) -> None:
    """`pkill -f` sends SIGTERM, which ends Python without its exit hooks: the run stayed `running` in RUNS.md
    for ever (the VD17/VD18 generic surveys, 2026-12-14). Mark it stopped and exit (128 + signal, like the shell)."""
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):  # `uv run` passes the same signal on: a second
        if sig is not None:                                          # one must not cut the exit hooks short
            signal.signal(sig, signal.SIG_IGN)
    set_outcome("stopped", f"killed ({signal.Signals(signum).name})")
    raise SystemExit(128 + signum)


def _hook_term() -> None:
    """Catch SIGTERM and SIGHUP where the script has not set its own handler (main thread only, as Python requires)."""
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None and signal.getsignal(sig) is signal.SIG_DFL:
            signal.signal(sig, _on_term)


def _finish() -> None:
    if not _current.get("id"):
        return
    with contextlib.suppress(Exception):
        _append(_current["id"], _current.get("outcome", "done"), _current.get("note", ""))
    _current.clear()


def render(t: pd.DataFrame | None = None, write: bool = True) -> str:
    """RUNS.md: running and stopped runs, then the queue in order, then what is done (newest first)."""
    t = load() if t is None else t
    lines = ["# Runs: what is running, what waits, what is done",
             "",
             ("_Built by Claude from the plan (`runs/tracker.csv`) and the runs' log (`runs/status.csv`) with "
              "`uv run python -m pipeline.runinfo --write`; on the laptop, `uv run python -m pipeline.runinfo` prints the "
              "live state. Every planned run gets a row before David is given its command. `kind`: new / redo "
              "(the same step again after a fix: `replaces` names the run, `why` the fix) / retry (only what failed) / "
              "pilot._"),
             ""]

    def table(rows: pd.DataFrame, cols: list[str]) -> list[str]:
        if rows.empty:
            return ["_none_", ""]
        out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for _, r in rows.iterrows():
            cells = [f"`{r[c]}`" if c == "command" and r[c] else str(r[c]).replace("|", "/") for c in cols]
            out.append("| " + " | ".join(cells) + " |")
        return [*out, ""]

    for title, sts, cols in [("Running or stopped (look here first)", ["running", "stopped"],
                              ["id", "status", "kind", "what", "started", "notes", "next"]),
                             ("Waiting, in order", ["waiting"],
                              ["id", "kind", "what", "replaces", "why", "waits_for", "cost", "command", "next"]),
                             ("Done", ["done"], ["id", "kind", "what", "replaces", "finished", "notes"]),
                             ("Superseded or dropped", ["superseded", "dropped"], ["id", "status", "what", "notes"])]:
        rows = t[t.status.isin(sts)]
        if title == "Done":
            rows = rows.sort_values("finished", ascending=False)
        lines += [f"## {title}", "", *table(rows, cols)]
    text = "\n".join(lines)
    if write:
        RUNS_MD.write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    if "--write" in sys.argv:
        render()
        print(f"written {RUNS_MD.relative_to(ROOT)} from {TRACKER.relative_to(ROOT)} and {STATUS.relative_to(ROOT)}")
    else:
        text = render(write=False)
        print(text.split("## Done")[0].rstrip())
