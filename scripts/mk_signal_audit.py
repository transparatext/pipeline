"""M2 signal audit (session 6, 2026-11-29): which translation signals does the v1 segmenter miss?

    uv run python -m scripts.mk_signal_audit

For every family of supplement-2 signals (pipeline/mk_segment.SIGNALS_SUPP2) count the catalogue lines it catches
that carry no v1 signal (on the line or across its line breaks), by decade, with seeded random samples for judging
precision. Writes reports/mk_signal_audit.md. (The word-form audit behind the families — every OCR form near the
translation vocabulary with counts — was done ad hoc in the session; its findings are in the report.)
"""
import collections
import random
from pathlib import Path

from pipeline.mk_segment import OCR, SUPP_RE, joined, read_catalogue, signals

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)


def main() -> None:
    hits = collections.defaultdict(list)
    total, n_lines = set(), 0
    for f in sorted(OCR.glob("*.txt")):
        L = read_catalogue(f)
        for k, (i, _, t) in enumerate(L):
            n_lines += 1
            names = [n for n, rx in SUPP_RE if rx.search(t)]
            if not names or signals(t):
                continue
            prev = L[k - 1][2] if k else ""
            nxt = L[k + 1][2] if k + 1 < len(L) else ""
            if signals(joined(prev, t)) or signals(joined(t, nxt)):
                continue
            total.add((f.stem, i))
            for n in names:
                hits[n].append((f.stem, t))
    rng = random.Random(1750)
    out = ["# M2 signal audit: what the v1 segmenter misses (`scripts/mk_signal_audit.py`)", "",
           f"{n_lines} OCR text lines in 534 catalogues. Lines with a supplement-2 signal and no v1 signal: "
           f"**{len(total)}** (before excluding lines inside entries pass A already decided; "
           f"`mk_segment --supplement` windows the rest).", "",
           "Word-form audit (all 1.6 M distinct OCR forms near the translation vocabulary): v1 missed the abbreviations "
           "`übers.`/`überf.`/`Uebers` (with and without period), `übertr.`; other languages' words (Danish `oversat`, "
           "Italian `tradotto/a`, Latin `translatus/a/um`, Dutch `vertaald`, Swedish `öfversatt`); Latin formulas "
           "(`cum interpretatione latina`, `Graece et Latine`, `latine reddita`, `vertit`); `verteütscht`/`gedolmetscht`; "
           "language-name variants (`Frantzös…`, `Jtaliän…`, `Wälsch`, `Eng!.`) and `auß dem`, `aus deni`. "
           "Noise seen and excluded: names ending in `-ubers` (Grubers), `Elberfeld`, `Bersuch` (Versuch), `Bertram`, "
           "`Auszug aus dem Tagebuche`, `auf dem Fr.-Wilh.-Theater`.", "",
           "| family | new lines | by decade (top) |", "|---|---|---|"]
    for n, _ in SUPP_RE:
        dec = collections.Counter(c[:3] + "0s" for c, _ in hits[n])
        out.append(f"| `{n}` | {len(hits[n])} | " + ", ".join(f"{k} {v}" for k, v in dec.most_common(4)) + " |")
    out += ["", "## Samples (seeded, for judging precision)", ""]
    for n, _ in SUPP_RE:
        out.append(f"**{n}**")
        out += [f"- [{c}] {t[:120]}" for c, t in rng.sample(hits[n], min(5, len(hits[n])))]
        out.append("")
    (ROOT / "reports" / "mk_signal_audit.md").write_text("\n".join(out), encoding="utf-8")
    print(len(total), "lines")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
