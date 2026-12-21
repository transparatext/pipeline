"""A check sheet for David on the VD detection run (D29): is the model's verdict per book right?

    uv run python -m scripts.detect_check_sheet          # after pipeline.detect on the MDZ / SBB pages
    uv run python -m scripts.detect_check_sheet --design-only   # only the pool sizes (data/gold/vd_detect_check_design.csv)

One part per library copy set with detection results — VD18 at MDZ, VD18 at SBB, VD17 at MDZ (once detected) —
each with fixed-seed strata (one random stream per part): 10 books the model calls a translator's preface (tp_broad;
VD17: 20), 6 with paratext but no translator's preface, 4 books without any candidate block (recall: prefaces the
survey or the block rules missed). VD18 MDZ + SBB + VD17 MDZ: 70 books. Each row links to the library's viewer at the first page of the book's blocks
(or the title page) and lists the blocks with the model's answers — consecutive blocks of one table-of-contents
section merged into one line (SBB, where each page of a section is a block of its own) — and leaves
`david_tp_broad` (yes / no / ?), `david_tp_proper` and `note` empty. The answers are facts about the books, so they
score any later detector version too. Won't overwrite a sheet that already holds answers.

"No block" books: MDZ books the fetch found no start page in (`n_fetched` 0: no pages, so no block, whatever has been
detected so far); SBB books with OCR that the detection run (over the whole survey) gave no block. SBB books without
OCR are left out (detection cannot see them). Output: data/gold/todo/vd_detect_check.csv
"""
from __future__ import annotations

import random
import re

import pandas as pd

from pipeline.llm import ROOT

INTERIM = ROOT / "data" / "interim"
OUT = ROOT / "data" / "gold" / "todo" / "vd_detect_check.csv"
DESIGN = ROOT / "data" / "gold" / "vd_detect_check_design.csv"   # stratum sizes the sheet was drawn from
SEED = 1750
STRATA = {"tp_broad": 10, "paratext_only": 6, "no_block": 4}
MORE = {"vd17 MDZ": {"tp_broad": 20}}      # VD17: precision unmeasured, 21% of its flagged books are dedication-only
VIEW_MDZ = "https://www.digitale-sammlungen.de/de/view/{bsb}?page={n}"
VIEW_SBB = "https://digital.staatsbibliothek-berlin.de/werkansicht?PPN={ppn}&PHYSID=PHYS_{n:04d}"


def link(manifest: str, page0: int) -> str:
    if m := re.search(r"bsb\d{8}", manifest):
        return VIEW_MDZ.format(bsb=m.group(0), n=page0 + 1)
    if m := re.search(r"(PPN[\dX]+)", manifest):
        return VIEW_SBB.format(ppn=m.group(1), n=page0 + 1)
    return manifest


def describe(g: pd.DataFrame) -> str:
    """Blocks of one book, one line per block — consecutive blocks of the same TOC section merged."""
    g = g.assign(fp=g.first_page.astype(int), lp=g.last_page.astype(int)).sort_values("fp")
    groups: list[list] = []
    for b in g.itertuples():
        if groups and b.toc and b.toc == groups[-1][-1].toc and b.fp - groups[-1][-1].lp <= 2:
            groups[-1].append(b)
        else:
            groups.append([b])
    out = []
    for grp in groups:
        tp = [b for b in grp if b.tp_broad == "True"]
        show = tp[0] if tp else grp[0]
        toc = f" [{grp[0].toc[:40]}]" if grp[0].toc else ""
        n = f" ({len(grp)} blocks)" if len(grp) > 1 else ""
        out.append(f"p. {grp[0].fp}-{grp[-1].lp}{toc}{n}: {show.paratext_type}/{show.writer_role}"
                   f"{' TP' if tp else ''} «{show.evidence[:80]}»")
    return " || ".join(out)


def parts() -> list[tuple[str, pd.DataFrame, pd.DataFrame, set[str]]]:
    """(label, blocks, books with manifest, no-block pool) per copy set that has detection results."""
    out = []
    for src in ("vd18", "vd17"):
        f = INTERIM / f"{src}_detect_blocks.csv"
        if f.exists():
            blocks = pd.read_csv(f, dtype=str).fillna("")
            books = pd.read_csv(INTERIM / f"{src}_mdz_pages_books.csv", dtype=str).fillna("")
            books = books[books.status == "ok"].drop_duplicates("record_id", keep="last")
            none = set(books[pd.to_numeric(books.n_fetched, errors="coerce") == 0].record_id) - set(blocks.record_id)
            out.append((f"{src} MDZ", blocks, books[["record_id", "manifest"]], none))
        else:
            print(f"{src} MDZ: no detection results yet — skipped")
    f = INTERIM / "vd18_sbb_detect_blocks.csv"
    if f.exists():
        blocks = pd.read_csv(f, dtype=str).fillna("")
        sv = pd.read_csv(INTERIM / "vd18_survey_books.csv", dtype=str).fillna("")
        sv = sv[(sv.provider == "SBB Berlin") & (sv.status == "ok") & (sv.has_ocr == "True")]
        out.append(("vd18 SBB", blocks, sv[["record_id", "manifest"]], set(sv.record_id) - set(blocks.record_id)))
    return out


def write_design(prts) -> None:
    """Pool sizes per part and stratum at sampling time: the scorer weights by them (scripts/detect_score.py), and the
    pools change once detection is re-run (D41: SBB)."""
    rows = []
    for label, blocks, books, none in prts:
        per = blocks.groupby("record_id")
        broad = {r for r, g in per if (g.tp_broad == "True").any()}
        para = {r for r, g in per if (g.is_paratext == "True").any()} - broad
        run = blocks.run_id.iloc[0] if "run_id" in blocks and len(blocks) else ""
        for name, pool in (("tp_broad", broad), ("paratext_only", para), ("no_block", none)):
            rows.append({"source": label, "model_says": name, "pool_size": len(pool), "detect_run": run})
    pd.DataFrame(rows).to_csv(DESIGN, index=False, lineterminator="\n")
    print(f"design -> {DESIGN.relative_to(ROOT)}")


def main() -> None:
    import sys
    if "--design-only" in sys.argv:          # record the pools of the sheet as built (it must match the files)
        write_design(parts())
        return
    if OUT.exists() and (pd.read_csv(OUT, dtype=str).fillna("")[["david_tp_broad", "note"]] != "").any().any():
        raise SystemExit(f"{OUT.name} already holds answers: not overwritten")
    recs = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, low_memory=False).fillna("").set_index("record_id")
    rows, prts = [], parts()
    write_design(prts)
    for label, blocks, books, none in prts:
        rng = random.Random(f"{SEED} {label}")          # one stream per part: adding a part leaves the others as they are
        per = blocks.groupby("record_id")
        broad = {r for r, g in per if (g.tp_broad == "True").any()}
        para = {r for r, g in per if (g.is_paratext == "True").any()} - broad
        manifests = dict(zip(books.record_id, books.manifest))
        for name, pool in (("tp_broad", broad), ("paratext_only", para), ("no_block", none)):
            for rid in rng.sample(sorted(pool), min(len(pool), MORE.get(label, {}).get(name, STRATA[name]))):
                g = per.get_group(rid) if rid in broad | para else pd.DataFrame()
                manifest = manifests.get(rid) or (g.manifest.iloc[0] if len(g) else "")
                first = int(g.first_page.astype(int).min()) if len(g) else 0
                r = recs.loc[rid] if rid in recs.index else None
                rows.append({"source": label, "record_id": rid, "title": (r.title if r is not None else "")[:120],
                             "year": r.year if r is not None else "", "link": link(manifest, first),
                             "model_says": name, "blocks": describe(g) if len(g) else "", "david_tp_broad": "",
                             "david_tp_proper": "", "note": ""})
    out = pd.DataFrame(rows).sample(frac=1, random_state=SEED)   # strata mixed; `model_says` stays visible
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False, lineterminator="\n")
    print(f"{len(out)} books -> {OUT.relative_to(ROOT)}", out.groupby(["source", "model_says"]).size().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
