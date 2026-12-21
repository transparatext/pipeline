"""Public identifiers: minted once, never changed, never reused (D60, 2026-12-10; PUBLIC.md §2.7, §3).

    uv run python -m scripts.mint_ids             # mint IDs for anchors not yet in the register; report vanished ones
    uv run python -m scripts.mint_ids --check     # only check the register's rules (also a test)
    uv run python -m scripts.mint_ids --retire    # mark vanished anchors as retired (unreleased IDs only)

The register `data/ids/public_ids.csv` is append-only: one row per ID ever minted.

| Type | Prefix | Anchor (the internal key the ID is tied to) | Read from |
|---|---|---|---|
| catalogue record | R | `record_id` (`vd17:…`, `vd18:<PPN>`, `mk:<rec_id>`) | `records_vd.csv`, `mk_dedupe_v1.csv` |
| digitized copy | C | manifest URL | every `*survey_books.csv` / `*survey_copies.csv` |
| paratext-set | P | the `record_id` of the publication it is printed in (D45) | `tp_texts/*_sets.csv` |

Translations, works, publications across catalogues and persons are clusters that are still being settled (dedupe,
VD × MK links, GND): their IDs are minted at the first release, each taking over the ID of its earliest member where
one exists, so that the anchors registered now carry over (DECISIONS D60).

Format: prefix + six or more digits + "-" + an ISO 7064 MOD 11-2 check character (as ORCID): `R000123-4`. The
number is a plain sequence per prefix; it means nothing. New anchors are minted in sorted order, so a run is
reproducible from its inputs. Mint on one branch at a time (after merging), never on two at once.

Before the first release nothing is public: an anchor that disappears (a re-segmentation renames an MK record) is
retired with `--retire`, and gets its old ID back if it returns. After release (`released` set), a vanished anchor
needs a decided successor (`status` merged + `successor`), entered by hand; `--retire` refuses to touch it.
"""
from __future__ import annotations

import argparse
import glob
from datetime import date
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
REGISTER = ROOT / "data" / "ids" / "public_ids.csv"
COLS = ["public_id", "type", "anchor", "minted", "status", "successor", "released", "note"]
PREFIX = {"record": "R", "copy": "C", "paratext_set": "P"}
STATUSES = {"active", "retired", "merged"}


def check_char(digits: str) -> str:
    """ISO 7064 MOD 11-2 (ORCID's check character): 0-9 or X."""
    total = 0
    for d in digits:
        total = (total + int(d)) * 2
    r = (12 - total % 11) % 11
    return "X" if r == 10 else str(r)


def make_id(prefix: str, n: int) -> str:
    digits = f"{n:06d}"
    return f"{prefix}{digits}-{check_char(digits)}"


def valid(pid: str) -> bool:
    body, _, c = pid.partition("-")
    return len(body) >= 7 and body[0].isalpha() and body[1:].isdigit() and c == check_char(body[1:])


# ---------------------------------------------------------------- anchors from the current tables

def anchors() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {t: set() for t in PREFIX}
    rv = INTERIM / "records_vd.csv"
    if rv.exists():
        out["record"] |= set(pd.read_csv(rv, dtype=str, usecols=["record_id"]).record_id.dropna())
    mk = INTERIM / "mk_dedupe_v1.csv"
    if mk.exists():
        out["record"] |= {"mk:" + r for r in pd.read_csv(mk, dtype=str, usecols=["rec_id"]).rec_id.dropna()}
    for f in sorted(glob.glob(str(INTERIM / "*survey_books.csv")) + glob.glob(str(INTERIM / "*survey_copies.csv"))):
        d = pd.read_csv(f, dtype=str, usecols=lambda c: c == "manifest")
        if "manifest" in d:
            out["copy"] |= set(d.manifest.dropna()) - {""}
    for f in sorted(glob.glob(str(INTERIM / "tp_texts" / "*_sets.csv"))):
        out["paratext_set"] |= set(pd.read_csv(f, dtype=str, usecols=["record_id"]).record_id.dropna())
    return out


# ---------------------------------------------------------------- register

def load() -> pd.DataFrame:
    if REGISTER.exists():
        return pd.read_csv(REGISTER, dtype=str, keep_default_na=False).reindex(columns=COLS).fillna("")
    return pd.DataFrame(columns=COLS)


def check(reg: pd.DataFrame) -> list[str]:
    """The register's rules; an empty list means all hold."""
    problems = []
    if reg.public_id.duplicated().any():
        problems.append(f"duplicate IDs: {sorted(reg.public_id[reg.public_id.duplicated()])[:5]}")
    if (bad := [p for p in reg.public_id if not valid(p)]):
        problems.append(f"invalid IDs (format or check character): {bad[:5]}")
    if reg.duplicated(["type", "anchor"]).any():
        problems.append(f"anchor with two IDs: {reg[reg.duplicated(['type', 'anchor'])].anchor.tolist()[:5]}")
    wrong = reg[reg.apply(lambda r: PREFIX.get(r["type"], "?") != r["public_id"][:1], axis=1)] if len(reg) else reg
    if len(wrong):
        problems.append(f"prefix does not match type: {wrong.public_id.tolist()[:5]}")
    if (st := set(reg.status) - STATUSES):
        problems.append(f"unknown status: {st}")
    merged = reg[reg.status == "merged"]
    if len(merged) and not merged.successor.isin(reg.public_id).all():
        problems.append("a merged ID's successor is not in the register")
    return problems


def mint(reg: pd.DataFrame, current: dict[str, set[str]], today: str) -> tuple[pd.DataFrame, dict]:
    """Register with IDs for new anchors (sorted, numbered after the highest ever used) and returning anchors
    reactivated. Returns (register, counts)."""
    reg = reg.copy()
    counts = {}
    for typ, prefix in PREFIX.items():
        mine = reg[reg.type == typ]
        known = dict(zip(mine.anchor, mine.index))
        back = [known[a] for a in current[typ] if a in known and reg.at[known[a], "status"] == "retired"]
        reg.loc[back, "status"] = "active"
        new = sorted(current[typ] - set(known))
        start = max((int(p[1:].split("-")[0]) for p in mine.public_id), default=0) + 1
        rows = [{"public_id": make_id(prefix, start + i), "type": typ, "anchor": a, "minted": today,
                 "status": "active", "successor": "", "released": "", "note": ""} for i, a in enumerate(new)]
        reg = pd.concat([reg, pd.DataFrame(rows, columns=COLS)], ignore_index=True)
        gone = mine[(mine.status == "active") & ~mine.anchor.isin(current[typ])]
        counts[typ] = {"new": len(new), "reactivated": len(back), "vanished": len(gone),
                       "vanished_released": int((gone.released != "").sum())}
    return reg, counts


def retire(reg: pd.DataFrame, current: dict[str, set[str]], today: str) -> pd.DataFrame:
    reg = reg.copy()
    gone = (reg.status == "active") & (reg.released == "") & ~reg.apply(
        lambda r: r["anchor"] in current.get(r["type"], set()), axis=1)
    reg.loc[gone, "status"] = "retired"
    reg.loc[gone, "note"] = (reg.loc[gone, "note"] + f" retired {today}: anchor no longer in the tables").str.strip()
    return reg


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--retire", action="store_true", help="retire vanished anchors (unreleased IDs only)")
    a = ap.parse_args()
    reg = load()
    if a.check:
        problems = check(reg)
        print("\n".join(problems) or f"register ok: {len(reg)} IDs")
        raise SystemExit(1 if problems else 0)
    today = date.today().isoformat()
    cur = anchors()
    reg, counts = mint(reg, cur, today)
    if a.retire:
        reg = retire(reg, cur, today)
    if problems := check(reg):
        raise SystemExit("not written: " + "; ".join(problems))
    REGISTER.parent.mkdir(parents=True, exist_ok=True)
    reg.to_csv(REGISTER, index=False, lineterminator="\n")
    for typ, c in counts.items():
        print(f"{typ:13s} new {c['new']:6d} | back {c['reactivated']:4d} | vanished {c['vanished']:5d}"
              + (f" (released: {c['vanished_released']}, need a successor by hand)" if c["vanished_released"] else "")
              + (" → retired" if a.retire and c["vanished"] else ""))
    print(f"→ {REGISTER.relative_to(ROOT)} ({len(reg)} IDs; $0, no network)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
