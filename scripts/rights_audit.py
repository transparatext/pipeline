"""Rights self-audit: for every paratext-set we could publish, whose scan it is, what the library says we may do with
it, and which sources have no row in the rights register (`legal/sources.csv`). $0, no network, no model calls.

    uv run python scripts/rights_audit.py             # -> reports/rights_audit.md

Part of the re-audit routine (`legal/reaudit.md`): run it before every public release, after a new source or movement
is added, and at every scheduled re-audit. It does not decide anything legal; it shows where the facts are missing.

Reads: `data/interim/tp_texts/<corpus>_sets.csv` (the sets), `data/interim/*_survey_rights.csv` and, where it exists,
`data/interim/copy_rights.csv` (each copy's own rights statement, D60), and `legal/sources.csv` (the register).
A set whose copy has no statement of its own is counted under "not recorded", never under its host's usual statement:
the host's usual statement is shown beside it, so the gap stays visible (MDZ, 2026-12-21: 58 of 60 sampled copies
without a recorded statement said NoC-NC, two said PDM).
"""
from __future__ import annotations

import glob
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)
INTERIM = ROOT / "data" / "interim"
TEXTS = INTERIM / "tp_texts"
REGISTER = ROOT / "legal" / "sources.csv"
REPORT = ROOT / "reports" / "rights_audit.md"
CORPORA = ["vd18", "vd17", "mk", "tpdp"]
NOT_RECORDED = "not recorded"
# classes that limit what we may do beyond attribution (the site is non-commercial; a copy of the image would carry them)
LIMITING = ("nc", "sa", "nd")
FETCH_ROUTES = ["n_cache", "n_mdz", "n_ia", "n_tesseract", "n_failed"]


def host(url: str) -> str:
    return urlparse(str(url)).netloc.lower()


def copy_rights(interim: Path = INTERIM) -> dict[str, str]:
    """manifest → rights class, from the surveys' rights files and `copy_rights.csv` (first statement wins)."""
    out: dict[str, str] = {}
    files = sorted(glob.glob(str(interim / "*_survey_rights.csv")))
    if (interim / "copy_rights.csv").exists():
        files.append(str(interim / "copy_rights.csv"))
    for f in files:
        df = pd.read_csv(f, dtype=str).fillna("")
        if "manifest" not in df or "rights_class" not in df:
            continue
        for m, c in zip(df["manifest"], df["rights_class"]):
            if m and c and m not in out:
                out[m] = c
    return out


def register_hosts(path: Path = REGISTER) -> dict[str, str]:
    """host → register row (its `source`), from the `hosts` column (comma-separated)."""
    reg = pd.read_csv(path, dtype=str).fillna("")
    out = {}
    for src, hs in zip(reg["source"], reg["hosts"]):
        for h in hs.replace(" / ", ",").split(","):
            h = h.strip().lower()
            if h and h != "—":
                out[h] = src
    return out


def limiting(cls: str) -> bool:
    c = cls.lower()
    return any(f"-{k}" in c for k in LIMITING) or c == "rs-noc-nc"


def audit(sets: dict[str, pd.DataFrame], rights: dict[str, str], reg: dict[str, str]) -> dict:
    """Counts per corpus, host and rights class; hosts without a register row; text routes. Pure (tested)."""
    by = defaultdict(Counter)                        # (corpus, host) → Counter(rights class)
    usual = defaultdict(Counter)                     # host → classes its recorded copies state
    for m, c in rights.items():
        usual[host(m)][c] += 1
    routes = defaultdict(Counter)                    # corpus → pages by fetch route
    detect = defaultdict(Counter)                    # corpus → sets by detection source
    for corpus, df in sets.items():
        for r in df.itertuples(index=False):
            m = getattr(r, "manifest", "")
            by[(corpus, host(m))][rights.get(m, NOT_RECORDED)] += 1
            detect[corpus][getattr(r, "source", "") or "?"] += 1
            for k in FETCH_ROUTES:
                v = getattr(r, k, "")
                routes[corpus][k] += int(float(v)) if str(v).strip() not in ("", "nan") else 0
    hosts = Counter()
    for (corpus, h), cnt in by.items():
        hosts[h] += sum(cnt.values())
    missing = {h: n for h, n in hosts.items() if h not in reg}
    lim = Counter()
    for (corpus, h), cnt in by.items():
        for c, n in cnt.items():
            if c != NOT_RECORDED and limiting(c):
                lim[corpus] += n
    unrec = Counter()
    for (corpus, h), cnt in by.items():
        unrec[corpus] += cnt.get(NOT_RECORDED, 0)
    total = Counter()
    for (corpus, h), cnt in by.items():
        total[corpus] += sum(cnt.values())
    nc_host = Counter()                              # sets at a host whose most common statement limits reuse
    for (corpus, h), cnt in by.items():
        top = usual.get(h, Counter()).most_common(1)
        if top and limiting(top[0][0]):
            nc_host[corpus] += sum(cnt.values())
    return {"by": by, "usual": usual, "nc_host": nc_host, "missing": missing, "limiting": lim, "not_recorded": unrec, "total": total,
            "routes": routes, "detect": detect, "hosts": hosts}


def render(a: dict, reg: dict[str, str]) -> str:
    L = [f"# Rights audit of the paratext-sets ({date.today().isoformat()})", "",
         "_Built by `scripts/rights_audit.py` ($0). Not legal advice: it shows what each library states and where the "
         "statement is missing. The routine and the reasoning are in `legal/` (audit, register, re-audit)._", "",
         "## Totals", "",
         "| Corpus | Sets | Copy's own statement not recorded | Statement limits reuse (NC / SA / ND) | At a host whose "
         "usual statement is non-commercial |",
         "|---|---:|---:|---:|---:|"]
    for c in CORPORA:
        if a["total"][c]:
            L.append(f"| {c} | {a['total'][c]:,} | {a['not_recorded'][c]:,} | {a['limiting'][c]:,} | "
                     f"{a['nc_host'][c]:,} |")
    L += ["", "Sets are those in the current set files, before duplicate folding (D73) and the confidence filter "
          "for the first release (D84).", "", "\"Not recorded\" means the survey did not keep the manifest's statement; `scripts/copy_rights.py "
          "--fetch` reads it (laptop; MDZ ≈ 1 s a manifest, and it counts against MDZ's daily allowance).", "",
          "## Hosts without a row in `legal/sources.csv`", ""]
    if a["missing"]:
        L += ["| Host | Sets |", "|---|---:|"] + [f"| {h} | {n:,} |" for h, n in sorted(a["missing"].items(),
                                                                                     key=lambda x: -x[1])]
    else:
        L.append("None: every host that carries a set has a register row.")
    L += ["", "## Sets per host and stated rights", "",
          "| Corpus | Host | Register row | Sets | Stated rights of the set copies | Usual statement at this host |",
          "|---|---|---|---:|---|---|"]
    for (c, h), cnt in sorted(a["by"].items(), key=lambda x: (CORPORA.index(x[0][0]) if x[0][0] in CORPORA else 9,
                                                              -sum(x[1].values()))):
        stated = ", ".join(f"{k} {v:,}" for k, v in cnt.most_common())
        us = ", ".join(f"{k} {v:,}" for k, v in a["usual"].get(h, Counter()).most_common(3)) or "—"
        L.append(f"| {c} | {h or '?'} | {reg.get(h, '**none**')} | {sum(cnt.values()):,} | {stated} | {us} |")
    L += ["", "## Whose text: pages by the route that read them", "",
          "Counted per set from `tp_texts` (`n_*` columns). `n_cache` pages were read earlier by one of the other "
          "routes (library OCR, the Internet Archive or our Tesseract), and which one is not recorded per page: a "
          "gap for crediting the OCR on the site (audit §3.4).", "",
          "| Corpus | " + " | ".join(FETCH_ROUTES) + " | Sets by detection source |",
          "|---|" + "---:|" * len(FETCH_ROUTES) + "---|"]
    for c in CORPORA:
        if a["total"][c]:
            det = ", ".join(f"{k} {v:,}" for k, v in a["detect"][c].most_common())
            L.append(f"| {c} | " + " | ".join(f"{a['routes'][c][k]:,}" for k in FETCH_ROUTES) + f" | {det} |")
    return "\n".join(L) + "\n"


def main() -> None:
    print("$0 (no model calls, no network)")
    sets = {}
    for c in CORPORA:
        p = TEXTS / f"{c}_sets.csv"
        if p.exists():
            sets[c] = pd.read_csv(p, dtype=str).fillna("")
    reg = register_hosts()
    a = audit(sets, copy_rights(), reg)
    REPORT.write_text(render(a, reg), encoding="utf-8")
    n = sum(a["total"].values())
    print(f"{n:,} sets; copy statement not recorded for {sum(a['not_recorded'].values()):,}; "
          f"NC/SA/ND {sum(a['limiting'].values()):,}; hosts without a register row: {len(a['missing'])}")
    print(f"written {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(CODE))
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
