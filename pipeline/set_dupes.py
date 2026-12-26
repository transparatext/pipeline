"""Duplicate paratext-sets across catalogues: the same printed preface assembled under a VD and a Messkatalog record.

    uv run python -m pipeline.set_dupes      # -> data/interim/set_dupes.csv, set_dupe_pairs.csv, reports/set_dupes.md

`pipeline.tp_texts` builds one set per scan within a corpus (D63), but the corpora are built apart: an MK
translation that is a VD book can get its own set from the same scan, or from another copy of the same edition, and
the preface is then counted, and would be coded, twice. This finds such pairs among all set texts, $0, no network:

- `same_scan`: the two sets were read from the same scan (manifest; MDZ by its BSB number).
- `same_text`: the two set texts share most of their wording: containment ≥ 0.5 (word 4-grams that occur in at most
  20 sets, shared / the smaller set's) and at least 25 shared 4-grams. Different copies of one edition, or a
  later edition that reprints the preface.
  Both ways: the shared 4-grams are also ≥ 0.5 of the larger set's.
- `contained_text`: the smaller set's text is (≥ 0.5) in the larger one, but the larger has much more: a later
  edition that adds a preface, or a set that runs on into other text. Listed for review, not merged, so that the
  extra text is never lost by folding the larger set into the smaller.
- `partial_text`: containment 0.3–0.5: part of the text recurs (a revised edition, a new preface beside the old one,
  or two OCRs of one text that read differently). Listed for review, not merged.
- `catalogue`: an MK set and a VD set whose records are linked (title links, D34; exact links, #61; VD same-edition
  links) but whose texts share less than 0.3. Same translation by the catalogues, but not the same text as read:
  another edition, a wrong link, or set extents that differ. Listed for review, not merged.

Sets joined by `same_scan` or `same_text` form a group; one set in each keeps it (`keeper`), by the proposed rule:
(1) a VD record before an MK record (the VD record describes the printed edition and its copy was found by its VD
number; the MK record is an announcement matched by title); (2) then the earliest year (VD imprint year, MK fair);
(3) then the lowest record id. The others are listed with the keeper they fold into; nothing is deleted, no set file
is changed. Two runs over the same scan can cut different extents: `extent_differs` marks a folded set whose text is
less than half shared with the keeper's (a boundary question for `tp_texts`, not a reason to keep both). Downstream steps (coding, counts, the public site) read `keepers()`/`folded()` from here.

Run again after each `tp_texts` version (seconds); the result depends on the set texts, not on any model.
"""
from __future__ import annotations

import collections
import gzip
import json
import re
import time

import pandas as pd

from pipeline.llm import ROOT, progress

D = ROOT / "data" / "interim"
T = D / "tp_texts"
OUT = D / "set_dupes.csv"
PAIRS = D / "set_dupe_pairs.csv"
REPORT = ROOT / "reports" / "set_dupes.md"
CORPORA = ["vd18", "vd17", "mk"]       # VD first: the keeper rule prefers a VD record
N = 4                                  # word n-gram length
MAX_DF = 20                            # n-grams in more sets than this are boilerplate (Vorrede, Leser, …)
MIN_SHARED = 10                        # a candidate pair shares at least this many n-grams
SAME_TEXT, PARTIAL = 0.5, 0.3          # containment bands
MIN_SAME = 25                          # same_text also needs this many shared n-grams (short sets)
RANK = {"same_scan": 0, "same_text": 1, "contained_text": 2, "partial_text": 3, "catalogue": 4}


def csv(path, **kw) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False, low_memory=False, **kw)


def scan_key(url: str) -> str:
    u = str(url or "").strip()
    if m := re.search(r"bsb(\d{8})", u):
        return f"bsb{m.group(1)}"
    return re.sub(r"^https?://", "", u).rstrip("/").lower()


def words(text: str) -> list[str]:
    return re.findall(r"[a-zäöüß]{3,}", text.lower().replace("ſ", "s"))


def shingles(w: list[str]) -> set[str]:
    return {" ".join(w[i:i + N]) for i in range(len(w) - N + 1)}


def load_sets() -> pd.DataFrame:
    """All current sets (`<corpus>_sets.csv`), one row each, with all their records and the scan key."""
    out = []
    for c in CORPORA:
        f = T / f"{c}_sets.csv"
        if not f.exists():
            continue
        s = csv(f)
        s["corpus"] = c
        out.append(s)
    s = pd.concat(out, ignore_index=True)
    s["scan"] = s.manifest.map(scan_key)
    s["records"] = [[r] + [a for a in str(also).split() if a] for r, also in zip(s.record_id, s.also_records)]
    return s


def load_shingles(sets: pd.DataFrame) -> dict[str, set[str]]:
    keep = set(sets.record_id)
    sh = {}
    for c in CORPORA:
        f = T / f"{c}_texts.jsonl.gz"
        if not f.exists():
            continue
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                d = json.loads(line)
                if d["record_id"] not in keep:
                    continue
                w = []
                for b in d.get("blocks") or []:
                    for p in b.get("pages") or []:
                        w += words(p.get("text") or "")
                sh[d["record_id"]] = shingles(w)
    return sh


def text_pairs(sets: pd.DataFrame, sh: dict[str, set[str]]) -> dict[tuple[str, str], tuple[int, float]]:
    """(set_a, set_b) -> (shared n-grams, containment of the smaller, of the larger), for every pair of sets sharing
    ≥ MIN_SHARED rare n-grams."""
    df = collections.Counter(g for s in sh.values() for g in s)
    inv = collections.defaultdict(list)
    for k, s in sh.items():
        for g in s:
            if df[g] <= MAX_DF:
                inv[g].append(k)
    out = {}
    t0 = time.time()
    keys = sorted(sh)
    for i, k in enumerate(keys, 1):
        cnt = collections.Counter()
        for g in sh[k]:
            if df[g] <= MAX_DF:
                cnt.update(o for o in inv[g] if o > k)
        for o, n in cnt.items():
            if n >= MIN_SHARED:
                a, b = len(sh[k]), len(sh[o])
                out[(k, o)] = (n, n / max(1, min(a, b)), n / max(1, a, b))
        if i % 2000 == 0:
            print("  text pairs:", progress(i, len(keys), t0), flush=True)
    return out


def catalogue_pairs(sets: pd.DataFrame) -> dict[tuple[str, str], str]:
    """MK set ↔ VD set pairs whose records are linked in the catalogues: (set_a, set_b) -> evidence kinds."""
    dd = csv(D / "mk_dedupe_v1.csv", usecols=["rec_id", "translation_cluster"])
    rec2tr = dict(zip("mk:" + dd.rec_id, dd.translation_cluster))
    links = collections.defaultdict(set)                 # translation cluster -> {(vd record, evidence)}
    for r in csv(D / "mk_vd_links_v1.csv", usecols=["rec_id", "vd_record"]).itertuples():
        if t := rec2tr.get("mk:" + r.rec_id):
            links[t].add((r.vd_record, "title"))
    for r in csv(D / "mk_vd_links_exact.csv", usecols=["translation_cluster", "vd_record", "evidence"]).itertuples():
        for e in r.evidence.split():
            links[r.translation_cluster].add((r.vd_record, e))
    same = collections.defaultdict(set)
    for r in csv(D / "record_links_vd.csv", usecols=["record_a", "record_b"]).itertuples():
        same[r.record_a].add(r.record_b)
        same[r.record_b].add(r.record_a)
    vd = sets[sets.corpus != "mk"]
    vd_set = {rec: sid for sid, recs in zip(vd.record_id, vd.records) for rec in recs}
    out = collections.defaultdict(set)
    for sid, recs in zip(sets.record_id[sets.corpus == "mk"], sets.records[sets.corpus == "mk"]):
        for t in {rec2tr.get(r) for r in recs} - {None}:
            for v, ev in links.get(t, ()):
                for v2 in {v} | same.get(v, set()):
                    if o := vd_set.get(v2):
                        out[tuple(sorted((sid, o)))].add(ev if v2 == v else ev + "+vd_same_edition")
    return {k: " ".join(sorted(v)) for k, v in out.items()}


def set_years(sets: pd.DataFrame) -> dict[str, float]:
    rv = csv(D / "records_vd.csv", usecols=["record_id", "year"])
    dd = csv(D / "mk_dedupe_v1.csv", usecols=["rec_id", "cat_year"])
    y = dict(zip(rv.record_id, pd.to_numeric(rv.year, errors="coerce")))
    y |= dict(zip("mk:" + dd.rec_id, pd.to_numeric(dd.cat_year, errors="coerce")))
    out = {}
    for sid, recs in zip(sets.record_id, sets.records):
        ys = [y[r] for r in recs if pd.notna(y.get(r))]
        out[sid] = min(ys) if ys else float("inf")
    return out


def build() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    t0 = time.time()
    sets = load_sets()
    print(f"sets: {len(sets):,} ({', '.join(f'{c} {n:,}' for c, n in sets.corpus.value_counts().items())})", flush=True)
    sh = load_shingles(sets)
    print(f"texts read: {len(sh):,} | {time.time() - t0:.0f} s | $0 (no model calls)", flush=True)
    tp = text_pairs(sets, sh)
    cat = catalogue_pairs(sets)
    scan = collections.defaultdict(list)
    for sid, k in zip(sets.record_id, sets.scan):
        scan[k].append(sid)
    same_scan = {tuple(sorted((a, b))) for ids in scan.values() for i, a in enumerate(ids) for b in ids[i + 1:]}
    corpus = dict(zip(sets.record_id, sets.corpus))
    rows = []
    for a, b in sorted(set(tp) | set(cat) | same_scan):
        n, c, cmax = tp.get((a, b), (0, 0.0, 0.0))
        if (a, b) in same_scan:
            rel = "same_scan"
        elif c >= SAME_TEXT and n >= MIN_SAME:
            rel = "same_text" if cmax >= SAME_TEXT else "contained_text"
        elif c >= PARTIAL and n >= MIN_SAME:
            rel = "partial_text"
        elif (a, b) in cat:
            rel = "catalogue"
        else:
            continue
        rows.append(dict(set_a=a, set_b=b, corpus_a=corpus[a], corpus_b=corpus[b], relation=rel,
                         containment=round(c, 3), of_larger=round(cmax, 3), shared=n, n_a=len(sh.get(a, ())), n_b=len(sh.get(b, ())),
                         catalogue=cat.get((a, b), "")))
    P = pd.DataFrame(rows, columns=["set_a", "set_b", "corpus_a", "corpus_b", "relation", "containment", "of_larger",
                                    "shared",
                                    "n_a", "n_b", "catalogue"])
    G = groups(sets, P)
    return sets, P, G


def groups(sets: pd.DataFrame, P: pd.DataFrame) -> pd.DataFrame:
    """Union of same_scan / same_text pairs; one keeper per group by the rule in the docstring."""
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    merge = P[P.relation.isin(["same_scan", "same_text"])]
    for a, b in zip(merge.set_a, merge.set_b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    members = collections.defaultdict(list)
    for x in set(merge.set_a) | set(merge.set_b):
        members[find(x)].append(x)
    year = set_years(sets)
    info = sets.set_index("record_id")
    pid = ids()
    best = {}                                    # strongest pair evidence per set, towards anyone in its group
    for r in merge.sort_values("relation", key=lambda s: s.map(RANK)).itertuples():
        for x in (r.set_a, r.set_b):
            best.setdefault(x, (r.relation, r.containment))
    cover = {frozenset((a, b)): v for a, b, v in zip(merge.set_a, merge.set_b, merge.of_larger)}
    rows = []
    for gi, (_, m) in enumerate(sorted(members.items(), key=lambda kv: min(kv[1])), 1):
        order = sorted(m, key=lambda s: (info.at[s, "corpus"] == "mk", year[s], s))
        keeper = order[0]
        for s in order:
            rel, c = best[s]
            rows.append(dict(group=f"g{gi:04d}", set_id=s, corpus=info.at[s, "corpus"], keeper=s == keeper,
                             folds_into="" if s == keeper else keeper, public_id=pid.get(s, ""),
                             keeper_public_id=pid.get(keeper, ""), year=None if year[s] == float("inf") else int(year[s]),
                             evidence=rel, containment=c,
                             extent_differs=s != keeper and float(cover.get(frozenset((s, keeper)), 1.0)) < SAME_TEXT,
                             words=info.at[s, "words"], n_failed=info.at[s, "n_failed"],
                             scan=info.at[s, "manifest"]))
    G = pd.DataFrame(rows)
    if len(G):
        # the keeper's text is incomplete where a folded copy is complete and longer: worth a look, not switched
        w = pd.to_numeric(G.words, errors="coerce").fillna(0)
        f = pd.to_numeric(G.n_failed, errors="coerce").fillna(0)
        G["better_text_elsewhere"] = False
        for g, idx in G.groupby("group").groups.items():
            k = [i for i in idx if G.at[i, "keeper"]][0]
            others = [i for i in idx if i != k and f[i] == 0 and w[i] > 1.2 * w[k]]
            if others and (f[k] > 0 or w[k] < 0.8 * max(w[i] for i in others)):
                G.loc[k, "better_text_elsewhere"] = True
    return G


def ids() -> dict[str, str]:
    f = ROOT / "data" / "ids" / "public_ids.csv"
    if not f.exists():
        return {}
    r = csv(f, usecols=["public_id", "type", "anchor"])
    r = r[r.type == "paratext_set"]
    return dict(zip(r.anchor, r.public_id))


def folded() -> dict[str, str]:
    """Set id -> the keeper it folds into, for every set that is a duplicate (read by coding, counts, the site)."""
    if not OUT.exists():
        return {}
    G = csv(OUT)
    G = G[G.keeper != "True"]
    return dict(zip(G.set_id, G.folds_into))


def keepers(sets_ids) -> list[str]:
    """The set ids to work on: those given, less every duplicate folded into another set."""
    f = folded()
    return [s for s in sets_ids if s not in f]


def report(sets: pd.DataFrame, P: pd.DataFrame, G: pd.DataFrame) -> str:
    L = ["# Duplicate paratext-sets across catalogues", "",
         f"_Built by `pipeline/set_dupes.py` on {time.strftime('%Y-%m-%d')} from the current set files "
         f"(`data/interim/tp_texts/<corpus>_sets.csv`). $0, no model calls._", "",
         "Relations and the keeper rule: see the module's docstring. Only `same_scan` and `same_text` pairs are "
         "merged; `partial_text` and `catalogue` pairs are listed for review.", "",
         "## Pairs, by corpora and relation", "",
         "| corpora | same_scan | same_text | contained_text | partial_text | catalogue |", "|---|---|---|---|---|---|"]
    P = P.copy()
    P["pair"] = [" × ".join(sorted((a, b))) for a, b in zip(P.corpus_a, P.corpus_b)]
    t = pd.crosstab(P.pair, P.relation).reindex(columns=list(RANK), fill_value=0)
    for k, r in t.iterrows():
        L.append(f"| {k} | " + " | ".join(f"{v:,}" for v in r) + " |")
    L += ["", "## Sets after folding duplicates", "",
          "| corpus | sets | folded into another set | of them into a VD set | kept |", "|---|---|---|---|---|"]
    kc = dict(zip(G.set_id, G.folds_into)) if len(G) else {}
    corp = dict(zip(sets.record_id, sets.corpus))
    for c in CORPORA:
        ids_c = sets.record_id[sets.corpus == c]
        f = [s for s in ids_c if kc.get(s)]
        fv = [s for s in f if corp.get(kc[s]) != "mk"]
        L.append(f"| {c} | {len(ids_c):,} | {len(f):,} | {len(fv):,} | {len(ids_c) - len(f):,} |")
    n = len(sets)
    nf = sum(1 for s in sets.record_id if kc.get(s))
    L.append(f"| all | {n:,} | {nf:,} | | {n - nf:,} |")
    if len(G):
        L += ["", f"Groups: {G.group.nunique():,} (sizes: "
              + ", ".join(f"{k}: {v}" for k, v in G.groupby("group").size().value_counts().sort_index().items())
              + f"). Keepers whose text looks less complete than a folded copy's: {int(G.better_text_elsewhere.sum())}; "
              f"folded sets on the same scan whose extent differs from the keeper's (less than half shared): "
              f"{int(G.extent_differs.sum())}."]
    mkf = G[(G.corpus == "mk") & ~G.keeper] if len(G) else G
    L += ["", "## MK sets folded into another set (VD or MK), by evidence", ""]
    if len(mkf):
        L += [f"- {k}: {v:,}" for k, v in mkf.evidence.value_counts().items()]
    rev = P[P.relation.isin(["contained_text", "partial_text", "catalogue"]) & ((P.corpus_a == "mk") != (P.corpus_b == "mk"))]
    L += ["", "## For review (MK × VD, not merged)", "",
          f"- `contained_text` (the smaller in the larger, the larger much longer): "
          f"{int((rev.relation == 'contained_text').sum()):,} pairs",
          f"- `partial_text` (0.3 ≤ containment < 0.5): {int((rev.relation == 'partial_text').sum()):,} pairs",
          f"- `catalogue` (records linked, texts share < 0.3): {int((rev.relation == 'catalogue').sum()):,} pairs; "
          f"of them sharing no text at all: {int(((rev.relation == 'catalogue') & (rev.shared == 0)).sum()):,}", ""]
    return "\n".join(L) + "\n"


def main() -> None:
    sets, P, G = build()
    P.to_csv(PAIRS, index=False, lineterminator="\n")
    G.to_csv(OUT, index=False, lineterminator="\n")
    REPORT.write_text(report(sets, P, G), encoding="utf-8")
    print(f"-> {OUT.relative_to(ROOT)} ({len(G):,} sets in {G.group.nunique() if len(G) else 0:,} groups), "
          f"{PAIRS.relative_to(ROOT)} ({len(P):,} pairs), {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
