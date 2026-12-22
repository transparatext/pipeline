"""Model spend: where we stand, flags and budgets (D56). Read-only over reports/costs.csv (+ OpenRouter's own count).

    uv run python -m pipeline.costs          # -> reports/costs_summary.md, and a short status printed
    uv run python -m pipeline.costs --across ../movement-german ../movement-italian   # side by side, writes nothing

Every logged run (pipeline.llm.Run) prints `status_line()` when it starts and `flags_after()` when it ends:
- **a flag at every $10** of project spend crossed (FLAG_EVERY);
- **the week's spend against the aim** of $20 a week (WEEK_AIM; ISO weeks, Monday–Sunday, UTC): a warning when a
  run starts with the week at or over it, and when its own --budget would carry the week over;
- **OpenRouter's own figures** where reachable (the key's monthly limit and what is left of it, the account's
  credit): a warning under LOW_REMAINING dollars. The key's limit is the only *hard* stop; ours are flags.

**Each data folder sets its own budget** in `budget.toml` (who pays, the aim and its period, the experiment pot,
the flag step, the "ask first" line); without one, the defaults below hold. Each movement pays for its own key
(P-D1), so each gets its own figures. `--across DIR …` puts several data folders side by side (for the project lead).

Kinds (for the two pots of D56): a run is an *experiment* (pilots, samples, tuning, screening, probes: fewer than
EXPERIMENT_MAX items or such words in its notes) or a *production* run (a stage over the full data). Heuristic, from
the log as written; `kind_of` is the one place to change it.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import re
import sys
import tomllib
from pathlib import Path

import pandas as pd

from pipeline.paths import CODE, DATA as ROOT  # the data folder (pipeline.paths)
COSTS = ROOT / "reports" / "costs.csv"
EXPENSES = ROOT / "reports" / "expenses.csv"   # spend outside model calls (hosting, domain…), kept for reimbursement
SUMMARY = ROOT / "reports" / "costs_summary.md"
BUDGET = ROOT / "budget.toml"     # this data folder's own budget (P-D1); the defaults hold where it is missing
DEFAULTS = {
    "payer": "whoever pays for the key",  # named in warnings: the one who agrees to runs over the line
    "aim_usd": 20.0,                      # an aim per period, flagged, not enforced (German: David, 2026-12-08)
    "aim_per": "week",                    # "week" (ISO weeks, Monday–Sunday, UTC) or "month" (calendar, UTC)
    "experiment_pot_usd": 10.0,           # of the aim, for experiments (pilots, samples, probes)
    "flag_every_usd": 10.0,               # a flag each time the folder's total crosses a multiple of this
    "ask_over_usd": 5.0,                  # a production run over this needs the payer's OK first
}
EXPERIMENT_MAX = 500              # items: a run with fewer is an experiment unless its notes say otherwise
LOW_REMAINING = 5.0               # USD left on the key's limit or the account: warn
EXPERIMENT_WORDS = re.compile(r"(?i)\b(?:sample|test|testset|pilot|probe|tuning|screen\w*|calibrat\w*|tpdp_miss|"
                              r"ninecat|notfound)\b")
SCALE = {                         # denominators for "what would this cost at full scale" (D56), as of 2026-12-08
    "MK translations, all (dedupe v1)": 44_073,
    "MK translations 1750–1830 searched": 18_084,
    "VD17 + VD18 translation records": 21_872,
    "prefaces expected (middle estimate)": 11_800,
    "prefaces, dissertation corpus": 331,
}


def folder_budget(path: Path | None = None) -> dict:
    """This data folder's budget: DEFAULTS, overridden by `budget.toml` where present."""
    p = path or BUDGET
    b = dict(DEFAULTS)
    if p.exists():
        b |= tomllib.loads(p.read_text(encoding="utf-8"))
    if b["aim_per"] not in ("week", "month"):
        raise ValueError(f"{p}: aim_per must be 'week' or 'month', not {b['aim_per']!r}")
    for k in ("aim_usd", "experiment_pot_usd", "flag_every_usd", "ask_over_usd"):
        b[k] = float(b[k])
    return b


PERIOD_FMT = {"week": "%G-W%V", "month": "%Y-%m"}


def load(costs: Path | None = None, per: str | None = None) -> pd.DataFrame:
    c = pd.read_csv(costs or COSTS, dtype={"notes": str}, keep_default_na=False)
    c["cost"] = pd.to_numeric(c.cost_usd, errors="coerce").fillna(0.0)
    c["when"] = pd.to_datetime(c.date, format="%Y%m%dT%H%M%SZ", utc=True, errors="coerce")
    c["n"] = pd.to_numeric(c.n_items, errors="coerce").fillna(0).astype(int)
    c["kind"] = [kind_of(s, n, t) for s, n, t in zip(c.stage, c.n, c.notes)]
    c["week"] = c.when.dt.strftime("%G-W%V")
    c["period"] = c.when.dt.strftime(PERIOD_FMT[per or folder_budget()["aim_per"]])
    return c


def kind_of(stage: str, n_items: int, notes: str) -> str:
    if n_items < EXPERIMENT_MAX:
        return "experiment"
    if EXPERIMENT_WORDS.search(notes or "") and not re.search(r"(?i)_all|full|set missing", notes):
        return "experiment"
    return "production"


def this_week() -> str:
    return dt.datetime.now(dt.UTC).strftime("%G-W%V")


def this_period(per: str) -> str:
    return dt.datetime.now(dt.UTC).strftime(PERIOD_FMT[per])


def openrouter() -> dict:
    """The key's limit / usage and the account's credit from OpenRouter (5 s timeout; {} when unreachable)."""
    import requests
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        try:
            from dotenv import load_dotenv
            load_dotenv(CODE / ".env")
            key = os.environ.get("OPENROUTER_API_KEY", "")
        except ImportError:
            pass
    h = {"Authorization": f"Bearer {key or 'sk-or-proxy'}"}
    out: dict = {}
    try:
        k = requests.get("https://openrouter.ai/api/v1/key", headers=h, timeout=5).json().get("data", {})
        out |= {"key_usage": k.get("usage"), "key_week": k.get("usage_weekly"), "key_limit": k.get("limit"),
                "key_remaining": k.get("limit_remaining"), "key_reset": k.get("limit_reset")}
        cr = requests.get("https://openrouter.ai/api/v1/credits", headers=h, timeout=5).json().get("data", {})
        if cr.get("total_credits") is not None:
            out["account_left"] = float(cr["total_credits"]) - float(cr.get("total_usage") or 0)
    except Exception:  # noqa: BLE001, S110 — a status line must never stop a run
        pass
    return out


def status_line(budget: float | None = None, remote: bool = True) -> list[str]:
    """Lines a run prints when it starts: project total, the week against the aim, the next flag, OpenRouter."""
    b = folder_budget()
    aim, per, flag = b["aim_usd"], b["aim_per"], b["flag_every_usd"]
    c = load() if COSTS.exists() else pd.DataFrame(columns=["cost", "period", "kind"])
    total, now = float(c.cost.sum()), this_period(per)
    spent = float(c[c.period == now].cost.sum())
    exp = float(c[(c.period == now) & (c.kind == "experiment")].cost.sum())
    nxt = (math.floor(total / flag) + 1) * flag
    lines = [(f"spend: in all ${total:.2f} (next flag at ${nxt:.0f}); {per} {now} ${spent:.2f} of the "
              f"${aim:.0f} aim (experiments ${exp:.2f} of ${b['experiment_pot_usd']:.0f}); paid by {b['payer']}")]
    if spent >= aim:
        lines.append(f"COST WARNING: this {per}'s spend ${spent:.2f} is at or over the ${aim:.0f} aim: "
                     f"go ahead only if {b['payer']} agreed to this run")
    elif budget and spent + budget > aim:
        lines.append(f"COST NOTE: this run's budget ${budget:.2f} could carry the {per} to ${spent + budget:.2f}, "
                     f"over the ${aim:.0f} aim")
    if budget and budget > b["ask_over_usd"]:
        lines.append(f"COST NOTE: this run's budget ${budget:.2f} is over ${b['ask_over_usd']:.0f}: "
                     f"{b['payer']} agrees to it first")
    if remote and (o := openrouter()):
        if o.get("key_remaining") is not None:
            lines.append(f"OpenRouter: key ${o['key_usage']:.2f} in all, limit ${o['key_limit']:.0f}/"
                         f"{o.get('key_reset') or 'total'}, ${o['key_remaining']:.2f} left"
                         + (f"; account credit ${o['account_left']:.2f} left" if "account_left" in o else ""))
        low = [v for v in (o.get("key_remaining"), o.get("account_left")) if v is not None and v < LOW_REMAINING]
        if low:
            lines.append(f"COST WARNING: only ${min(low):.2f} left on the OpenRouter key limit or account: "
                         "calls will fail when it runs out (top up / raise the limit)")
    return lines


def flags_after(cost_before: float, cost_run: float) -> list[str]:
    """Lines a run prints when it ends: every multiple of FLAG_EVERY the project total crossed."""
    step = folder_budget()["flag_every_usd"]
    before, after = cost_before, cost_before + cost_run
    marks = range(math.floor(before / step) + 1, math.floor(after / step) + 1)
    return [f"COST FLAG: spend passed ${m * step:.0f} (now ${after:.2f}) — look at "
            "reports/costs_summary.md (`uv run python -m pipeline.costs`)" for m in marks]


def summary(remote: bool = True) -> str:
    b = folder_budget()
    aim, per = b["aim_usd"], b["aim_per"]
    c = load()
    total = c.cost.sum()
    lines = ["# Model spend (D56)", "",
             (f"_Written by `pipeline.costs` from `reports/costs.csv` ({len(c)} runs) on "
              f"{dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC._"), "",
             (f"**Total ${total:.2f}, paid by {b['payer']}.** Aim: ${aim:.0f} a {per} (experiments "
              f"${b['experiment_pot_usd']:.0f} of it); a flag every ${b['flag_every_usd']:.0f}; production runs over "
              f"${b['ask_over_usd']:.0f} agreed with {b['payer']} in advance, with their cost at scale"
              + ("" if BUDGET.exists() else " (defaults: no `budget.toml` in the data folder)") + "."), ""]
    if remote and (o := openrouter()):
        lines += ["**OpenRouter's own count:** "
                  + (f"key ${o['key_usage']:.2f} in all (our log ${total:.2f}; the difference is calls outside "
                     f"logged runs), ${o['key_week']:.2f} in the last week; limit ${o['key_limit']:.0f} "
                     f"({o.get('key_reset') or 'total'}), ${o['key_remaining']:.2f} left"
                     if o.get("key_remaining") is not None else "")
                  + (f"; account credit ${o['account_left']:.2f} left." if "account_left" in o else "."), ""]
    w = c.groupby("period").agg(runs=("cost", "size"), total=("cost", "sum"),
                                experiment=("cost", lambda s: s[c.loc[s.index, "kind"] == "experiment"].sum()))
    w["production"] = w.total - w.experiment
    lines += [f"## By {per}", "", f"| {per} | runs | total | experiments | production | vs aim |",
              "|---|---|---|---|---|---|"]
    for k, r in w.iterrows():
        flag = "over" if r.total > aim else ""
        lines.append(f"| {k} | {int(r.runs)} | ${r.total:.2f} | ${r.experiment:.2f} | ${r.production:.2f} | {flag} |")
    s = c.groupby(["stage", "model"]).agg(runs=("cost", "size"), total=("cost", "sum"), items=("n", "sum"))
    lines += ["", "## By stage and model (cost per item: the basis for a cost-at-scale check)", "",
              "| stage | model | runs | total | items | per 1,000 items |", "|---|---|---|---|---|---|"]
    for (st, mo), r in s.sort_values("total", ascending=False).iterrows():
        per = f"${r.total / r['items'] * 1000:.3f}" if r["items"] else "–"
        lines.append(f"| {st} | {mo.split('/')[-1]} | {int(r.runs)} | ${r.total:.2f} | {int(r['items']):,} | {per} |")
    lines += ["", "Scale denominators (D56): " + "; ".join(f"{k} {v:,}" for k, v in SCALE.items()) + ".", "",
              "## Largest runs", "", "| run | kind | items | cost |", "|---|---|---|---|"]
    for _, r in c.sort_values("cost", ascending=False).head(10).iterrows():
        lines.append(f"| `{r.run_id}` | {r.kind} | {r.n:,} | ${r.cost:.2f} |")
    lines += expenses()
    return "\n".join(lines) + "\n"


def expenses() -> list[str]:
    """Other project expenses (`reports/expenses.csv`): hosting, domain and the like, with what they have cost so far
    (recurring items count whole months from `start`). Kept apart from model spend and its weekly aim."""
    if not EXPENSES.exists():
        return []
    e = pd.read_csv(EXPENSES, dtype=str, keep_default_na=False)
    out = ["", "## Other expenses (`reports/expenses.csv`, for reimbursement)", "",
           "| item | amount | status | since | to date |", "|---|---|---|---|---|"]
    today, total = dt.date.today(), 0.0
    for r in e.itertuples():
        amt = float(r.amount_usd or 0)
        to_date = 0.0
        if r.start and r.status != "planned":
            start = dt.date.fromisoformat(r.start)
            end = dt.date.fromisoformat(r.end) if r.end else today
            months = (end.year - start.year) * 12 + end.month - start.month + 1 if r.kind == "recurring" else 1
            to_date = amt * max(months, 0)
        total += to_date
        out.append(f"| {r.item} | ${amt:.2f}{' a ' + r.per if r.kind == 'recurring' else ''} | {r.status} | "
                   f"{r.start or '–'} | ${to_date:.2f} |")
    out += ["", f"**Other expenses to date: ${total:.2f}.**"]
    return out


def across(folders: list[Path]) -> str:
    """Several data folders side by side (the project lead's view, P-D1): who pays, in all, this period, the aim.
    Reads each folder's `reports/costs.csv` and `budget.toml`; writes nothing."""
    rows = ["| data folder | paid by | in all | this period | aim | runs |", "|---|---|---|---|---|---|"]
    for f in folders:
        f = f.expanduser().resolve()
        b = folder_budget(f / "budget.toml")
        p = f / "reports" / "costs.csv"
        c = load(p, b["aim_per"]) if p.exists() else pd.DataFrame(columns=["cost", "period"])
        now = this_period(b["aim_per"])
        spent = float(c[c.period == now].cost.sum())
        over = " (over)" if spent > b["aim_usd"] else ""
        rows.append(f"| {f.name} | {b['payer']} | ${float(c.cost.sum()):.2f} | {now} ${spent:.2f}{over} | "
                    f"${b['aim_usd']:.0f} a {b['aim_per']} | {len(c)} |")
    return "\n".join(rows)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--across":
        print(across([Path(a) for a in sys.argv[2:]]))
        return
    SUMMARY.write_text(summary(), encoding="utf-8")
    for line in status_line():
        print(line)
    print(f"written {SUMMARY.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
