"""M2: deduplicate the pass-B book records into editions, translations and works (David's defaults, 2026-11-29).

    uv run python -m pipeline.mk_dedupe                # never replaces an existing label sheet
    uv run python -m pipeline.mk_dedupe --new-sheet    # draw a new 60-pair label sample

Levels (constrained union-find over candidate pairs, D42 / review F1; no model):
- **edition**: the same book announced again (Easter/Michaelmas, a later catalogue, further volumes): same author
  (or both anonymous), same title, compatible translator and place, same edition statement, catalogue years
  within 3 years. Volumes may differ (a multi-volume edition is one edition; D21 keeps the first volume).
- **translation**: the same work in the same translator's version, any edition or year (reprints, new editions).
  Different translator -> different translation. No translator on either side -> same translation only if the
  publisher agrees (or, with no publisher either, within 3 years and no conflicting place).
- **work**: the same source work (author + title), any translator.
Uncertain pairs (D35): where `mk_dedupe_judge_<v3|v2>_gpt-5.6-luna_uncertain.csv` exists (newest prompt version, or
`--adjudication=v2`), the model's verdict replaces the rules' level (column `decided_by`; `rule_level` keeps the rules'
proposal). "unclear" (D44) is merged at no level in the point estimate; the report gives the range with unclear pairs
merged at the rules' level. v3's `serial` / `aggregate` flags are carried to the records.
Clusters never chain (F1): pairs are merged strongest first (edition, translation, work; then title similarity),
and a union is refused when the two clusters hold authors (at the translation and edition levels also translators)
that the pair rule itself would call different — so A–X and X–B no longer merge Blair with Bourdaloue through an
anonymous "Predigten". Levels stay nested (edition ⊂ translation ⊂ work): a pair merges at a finer level only if
it merged at every coarser one. Generic titles ("Predigten", "Sämmtliche Werke", "Naturgeschichte", or fewer than
"Dasselbe" back-references) pair only when the same author is named on both sides (or, an author missing, the
same translator). The cluster check is looser than the pair rule (name similarity ≥ 0.70 counts as the same person),
so OCR variants of one name don't block a merge.
Series (D31, `pipeline.mk_series`): batch announcements of a series are never paired; records of different series
are never merged. Titles are compared by word stems as well as by spelling, because catalogues invert titles ("Geschichte,
philosophische, der Religion"). Pairs that are close but not clear are written to a label sheet for David.

Inputs: data/interim/mk_fields_v6_deepseek-v4-flash.csv (records with is_translation != no),
data/interim/mk_imprint_v1.csv (resolved places/publishers). Outputs: data/interim/mk_dedupe_v1.csv (one row per
record: cluster ids per level, first announcement), data/interim/mk_dedupe_pairs_v1.csv (all scored candidate
pairs), data/gold/mk_dedupe_todo.csv (uncertain pairs, for David), reports/mk_dedupe.md.
"""
from __future__ import annotations

import difflib
import random
import re
import sys
import unicodedata
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import title_key
from pipeline.mk_variant import pass_b_frame

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
FIELDS = ROOT / "data/interim/mk_fields_v6_deepseek-v4-flash.csv"
IMPRINT = ROOT / "data/interim/mk_imprint_v1.csv"
SERIES_TAGS = ROOT / "data/interim/mk_series_tags_v1.csv"   # pipeline.mk_series (D31); optional
ADJ_MODEL = "gpt-5.6-luna"                       # D35: the model's verdicts on uncertain pairs, if present
ADJ_VERSIONS = ("v3", "v2")                       # newest first (D44)
ADJ_VERSION = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--adjudication=")), None)
VERDICT_LEVEL = {"same_edition": "edition", "same_translation": "translation", "same_work": "work",
                 "different": "different"}
OUT = ROOT / "data/interim/mk_dedupe_v1.csv"
PAIRS = ROOT / "data/interim/mk_dedupe_pairs_v1.csv"
TODO = ROOT / "data/gold/mk_dedupe_todo.csv"
TODO_KEY = ROOT / "data/interim/mk_dedupe_todo_key.csv"   # the rules' proposals, kept out of David's blind sheet
REPORT = ROOT / "reports/mk_dedupe.md"
SEED = 1750
NEW_SHEET = "--new-sheet" in sys.argv    # draw a new label sample (replaces data/gold/mk_dedupe_todo.csv)
YEARS = 3            # David's default: same edition only within 3 catalogue years
T_SAME, T_NEAR = 0.85, 0.70
MAX_BLOCK = 400      # larger blocks (very common stems) are skipped and reported
STOP = {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "eine", "einer",
        "eines", "zur", "zum", "uber", "ueber", "fur", "fuer", "nach", "durch", "einem", "sich", "auch", "neue",
        "neuer", "neues", "erster", "zweyter", "theil", "theile", "band", "bande", "werke", "sammtliche"}
GENERIC = {"predig", "werke", "schrif", "gedich", "briefe", "reisen", "reise", "abhand", "reden", "erzahl", "romane",
           "lustsp", "schaus", "theate", "sammlu", "auszug", "naturg", "geschi", "versuc", "anmerk", "betrac", "gesprac",
           "lieder", "fabeln", "novell", "erzaeh", "oeuvre", "opera", "abhan", "unters", "beschr", "lebens", "handbu",
           "lehrbu", "anleit", "magazi", "journa", "biblio", "beitra", "aufsat", "denkwu", "memoir", "samtli",
           "sammtl", "schrift", "oden", "romisc", "griech", "deutsc", "allgem", "kleine", "neuest", "vermis", "auserl",
           "ausgew", "gesamm", "lehrbuc", "predigt", "gedicht"}
BACKREF = re.compile(r"^\W*(?:(?:das|die|der|den)\s+)?(?:eben)?(?:da|die|der|de)s+elb|^\W*(?:dessen|deren)\b|^\W*(?:ders|dass|dies)\.?\W*$")
ORD = {"erst": 1, "zweyt": 2, "zweit": 2, "dritt": 3, "viert": 4, "funft": 5, "fünft": 5, "sechst": 6}


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").replace("ſ", "s").lower())
    return "".join(c for c in s if not unicodedata.combining(c)).replace("ß", "ss")


def stems(title: str) -> frozenset:
    return frozenset(w[:6] for w in re.findall(r"[a-z]{4,}", fold(title)) if w not in STOP)


def name_key(name: str) -> str:
    """'Locke, John' -> 'locke'; 'J. P. Desault's' -> 'desault'; genitive -s dropped for long names."""
    a = str(name or "").split(";")[0].split("/")[0]
    a = re.sub(r"\(.*?\)", " ", a)
    part = a.split(",")[0] if "," in a else a
    w = [x for x in re.findall(r"[a-z]{3,}", fold(part).replace("'s", "")) if x not in ("von", "van", "der", "des")]
    if not w:
        return ""
    k = w[0] if "," in a else w[-1]
    if re.match(r"^(?:de[sſf]{1,2}en|de[rsſ]{1,2}elb|ebend|eben?der|der[sſ]elb|die[sſ]elb|ders$|dens$)", k):
        return ""                               # "Dessen", "Derselbe": an unresolved back-reference, not a name
    return k[:-1] if len(k) > 5 and k.endswith("s") else k


def author_best(norm: str, inferred: str, raw: str) -> str:
    """The first of OCR-corrected, inferred and printed author that is a name, not a back-reference ("Dessen")."""
    return next((x for x in (norm, inferred, raw) if x and name_key(x)), norm or raw or "")


def author_shown(norm: str, raw: str, inferred: str, basis: str) -> str:
    """The author as shown to the dedupe model and on check sheets: as printed; where nothing usable is printed
    (blank or a back-reference such as "Dessen"), the author pass B inferred from the catalogue around the entry
    (`author_basis` = context), marked as such. Authors inferred from the model's own knowledge are not shown: a
    guess there invites over-merges (D28: a first guess for linking)."""
    printed = norm or raw
    if printed and name_key(printed):
        return printed
    if inferred and basis in ("context", "printed") and name_key(inferred):
        return f"{inferred} (from catalogue context)"
    return printed


def names_compatible(a: str, b: str) -> bool | None:
    """True / False when both known; None when either is unknown."""
    if not a or not b:
        return None
    return a == b or a[:5] == b[:5] or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def edition_no(s: str) -> str:
    f = fold(s)
    if not f.strip():
        return ""
    m = re.search(r"(\d+)", f)
    if m:
        return m.group(1)
    for k, v in ORD.items():
        if k in f:
            return str(v)
    return "neu" if "neu" in f else "?"


def generic(st: frozenset, title: str = "") -> bool:
    """A title that cannot identify a work without its author: only words of the generic list ("Predigten",
    "Sämmtliche Werke", "Römische Geschichte", "Oden"), or a back-reference the catalogue resolves by position
    ("Dasselbe", "Derselben Werk"). (A rule "fewer than 3 stems" was tried and dropped: it split "Numa Pompilius",
    "die Trojanerinnen", "Tausend und Eine"; the cluster constraint already stops the chaining.)"""
    return st <= GENERIC or bool(BACKREF.search(fold(title)))


def title_sim(a: str, b: str, sa: frozenset, sb: frozenset) -> float:
    ka, kb = title_key(a)[:60], title_key(b)[:60]
    seq = difflib.SequenceMatcher(None, ka, kb).ratio() if ka and kb else 0.0
    jac = len(sa & sb) / len(sa | sb) if sa and sb else 0.0
    short, long_ = sorted((ka, kb), key=len)
    cont = 0.92 if len(short) >= 15 and short[:20] in long_ else 0.0
    return max(seq, jac, cont)


def clearly_different(a: str, b: str) -> bool:
    """For the cluster constraint: looser than the pair rule, so that OCR variants of one name inside a cluster
    (eichstadt / lichstadr, 0.78) don't block a merge, while different people (blair / bourdaloue) still do."""
    return names_compatible(a, b) is False and difflib.SequenceMatcher(None, a, b).ratio() < 0.7


class UF:
    """Union-find; with `keys`, each cluster keeps its set of known keys (authors, translators) and `union` refuses to
    join clusters holding keys the pair rule would call different (F1: no chaining)."""
    def __init__(self, n: int, keys: list[tuple[str, ...]] | None = None):
        self.p = list(range(n))
        self.keys = [[{k} if k else set() for k in ks] for ks in keys] if keys else None
        self.refused = 0

    def compatible(self, a: int, b: int) -> bool:
        if self.keys is None:
            return True
        for ka, kb in zip(self.keys[self.find(a)], self.keys[self.find(b)]):
            if any(clearly_different(x, y) for x in ka for y in kb):
                return False
        return True

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if not self.compatible(ra, rb):
            self.refused += 1
            return False
        lo, hi = min(ra, rb), max(ra, rb)
        self.p[hi] = lo
        if self.keys is not None:
            for k_lo, k_hi in zip(self.keys[lo], self.keys[hi]):
                k_lo |= k_hi
            self.keys[hi] = []
        return True


def load() -> pd.DataFrame:
    d = pass_b_frame()                       # original run + supplement runs
    d = d[(d.certainty != "none_returned") & (d.is_translation != "no")].copy()
    d["book_no"] = d.book_no.str.replace(r"\.0$", "", regex=True)
    im = pd.read_csv(IMPRINT, dtype=str, keep_default_na=False)
    im["book_no"] = im.book_no.str.replace(r"\.0$", "", regex=True)
    d = d.merge(im[["entry_id", "book_no", "place_norm", "publisher_resolved"]], on=["entry_id", "book_no"], how="left")
    d = d.fillna("").reset_index(drop=True)
    d["rec_id"] = d.entry_id + "#" + d.book_no
    d["cat_year"] = d.catalogue.str[:4].astype(int)
    d["cat_order"] = d.cat_year * 2 + d.catalogue.str.contains("Michaelis").astype(int)
    d["t"] = [x or y for x, y in zip(d.title_norm, d.title)]
    d["stems"] = d.t.map(stems)
    d["akey"] = [name_key(author_best(a, b, c)) for a, b, c in zip(d.author_norm, d.author_inferred, d.author)]
    d["tkey"] = d.translator_norm.map(name_key)
    d["pkey"] = d.publisher_resolved.map(lambda p: fold(p)[:6])
    d["ed"] = d.edition.map(edition_no)
    d["series_id"], d["series_batch"] = "", False
    if SERIES_TAGS.exists():                  # D31: series records
        tg = pd.read_csv(SERIES_TAGS, dtype=str, keep_default_na=False).set_index("rec_id")
        d["series_id"] = d.rec_id.map(tg.series_id).fillna("")
        d["series_batch"] = d.rec_id.map(tg.batch).fillna("False") == "True"
    return d


def candidate_pairs(d: pd.DataFrame) -> tuple[set[tuple[int, int]], list[str]]:
    blocks: dict[str, list[int]] = defaultdict(list)
    for i, (ak, st) in enumerate(zip(d.akey, d.stems)):
        longest = sorted(st, key=lambda w: (-len(w), w))[:2]   # ties by spelling: reproducible (set order is not)
        if ak:
            blocks["a:" + ak[:5]].append(i)
        for w in longest:                      # also by title stems: catches author spelled differently or absent
            blocks["t:" + w].append(i)
    pairs, skipped = set(), []
    for k, ids in blocks.items():
        if len(ids) > MAX_BLOCK:
            skipped.append(f"{k} ({len(ids)})")
            continue
        pairs.update(combinations(sorted(ids), 2))
    return pairs, skipped


def judge(a, b) -> dict:
    ts = title_sim(a.t, b.t, a.stems, b.stems)
    au = names_compatible(a.akey, b.akey)
    tr = names_compatible(a.tkey, b.tkey)
    pl = None if not a.place_norm or not b.place_norm else a.place_norm == b.place_norm
    pub = None if not a.pkey or not b.pkey else a.pkey == b.pkey
    dy = abs(a.cat_year - b.cat_year)
    same_ed = (a.ed == b.ed) or (not a.ed and b.ed in ("", "1")) or (not b.ed and a.ed in ("", "1"))
    author_ok = au is not False and (au is True or (not a.akey and not b.akey))
    level, why = "different", ""
    if (generic(a.stems, a.t) or generic(b.stems, b.t)) and not (au is True or (au is None and tr is True)):
        return {"title_sim": round(ts, 3), "author": au, "translator": tr, "place": pl, "publisher": pub,
                "years_apart": dy, "same_edition_statement": same_ed, "level": "different",
                "why": "generic title, no shared author (or translator, an author missing)", "uncertain": False}
    if ts >= T_SAME and au is not False:
        if tr is False:
            level, why = "work", "other translator"
        else:
            # without a named translator, only the same publisher is evidence (a common place like Leipzig is not)
            translation = tr is True or pub is True or (tr is None and pub is None and pl is not False and dy <= YEARS)
            if translation and same_ed and dy <= YEARS and pl is not False:
                level = "edition"
            elif translation:
                level, why = "translation", ("other edition" if not same_ed else f"{dy} years apart"
                                             if dy > YEARS else "other place")
            else:
                level, why = "work", "translator unknown, publisher differs or years apart"
        if not author_ok and au is None and (a.akey or b.akey):
            why = (why + "; " if why else "") + "author on one side only"
    elif ts >= T_NEAR and au is True:
        level, why = "near", "titles close, same author"
    uncertain = bool(level == "near" or (level in ("edition", "translation") and (
        ts < 0.9 or (tr is None and (a.tkey or b.tkey)) or (au is None and (a.akey or b.akey)))))
    return {"title_sim": round(ts, 3), "author": au, "translator": tr, "place": pl, "publisher": pub,
            "years_apart": dy, "same_edition_statement": same_ed, "level": level, "why": why,
            "uncertain": uncertain}


def adjudication_file(version: str | None = None) -> Path | None:
    """The model's verdicts on the uncertain pairs: the given prompt version, else the newest that exists."""
    for v in ([version] if version else ADJ_VERSIONS):
        f = ROOT / f"data/interim/mk_dedupe_judge_{v}_{ADJ_MODEL}_uncertain.csv"
        if f.exists() and f.stat().st_size:
            return f
    return None


def apply_verdicts(p: pd.DataFrame, adj: pd.DataFrame) -> None:
    """In place: the model's verdict replaces the rules' level on uncertain pairs (D35). `unclear` (D44) becomes level
    "unclear": not merged at any level in the point estimate; `cluster(..., merge_unclear=True)` merges it at the
    rules' level for the other end of the range. Replaces D35's "unclear merges at most as work"."""
    verdict = dict(zip(zip(adj.a, adj.b), adj.verdict))
    for k in p.index[p.uncertain.astype(str) == "True"]:
        v = verdict.get((p.at[k, "a"], p.at[k, "b"]))
        if v in VERDICT_LEVEL:
            p.at[k, "level"], p.at[k, "decided_by"] = VERDICT_LEVEL[v], "model"
        elif v == "unclear":
            p.at[k, "level"], p.at[k, "decided_by"] = "unclear", "model_unclear"


def record_flags(rec_ids: pd.Series, p: pd.DataFrame, adj: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """D44 / D45 flags from prompt v3: a record is `serial` (a translated periodical: counted on its own line) or an
    `aggregate` (several works in one publication) when the model flagged a pair holding it. v2 has no flags."""
    out = []
    for col in ("serial", "aggregate"):
        if col not in adj:
            out.append(pd.Series(False, index=rec_ids.index))
            continue
        hit = adj[adj[col].astype(str) == "True"]
        flagged = set(hit.a) | set(hit.b)
        out.append(rec_ids.isin(flagged))
    return out[0], out[1]


def cluster(d: pd.DataFrame, p: pd.DataFrame, merge_unclear: bool = False) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Constrained union-find over the pairs (F1): strongest first, a finer level only if every coarser one merged.
    Pairs at level "unclear" stay apart, or (merge_unclear) merge at the rules' level. Returns cluster ids per level
    and the refused unions."""
    authors = list(zip(d.akey))
    both = list(zip(d.akey, d.tkey))
    uf = {"work": UF(len(d), authors), "translation": UF(len(d), both), "edition": UF(len(d), both)}
    depth = {"work": ["work"], "translation": ["work", "translation"], "edition": ["work", "translation", "edition"]}
    strength = {"edition": 0, "translation": 1, "work": 2}
    lv = p.level.where(~(merge_unclear & (p.level == "unclear")), p.rule_level)
    q = p.assign(_lv=lv, _s=lv.map(strength).fillna(9)).sort_values(["_s", "title_sim", "a", "b"],
                                                                     ascending=[True, False, True, True])
    for i, j, level in zip(q.i, q.j, q._lv):
        for x in depth.get(level, []):
            if not uf[x].union(i, j):
                break
    ids = {x: [f"{x[0]}{uf[x].find(k)}" for k in range(len(d))] for x in uf}
    return ids, {x: u.refused for x, u in uf.items()}


WEAK_BASIS = ("publisher_only", "place_only", "none")


def link_basis(p: pd.DataFrame) -> pd.Series:
    """D49: what a 'same translation' link rests on. `translator` (named on both sides and compatible; Luther
    included), `edition_statement` (same publisher, and the title page states another edition: '2. verb. Aufl.'),
    `publisher_only` (same publisher, no translator to compare: D35's assumption), `place_only`, `none` (the model's
    verdict without a shared field); `edition` for same-edition links, '' for the rest. Questions about
    re-translation, re-commissioning or translator continuity may use only the first two (D49)."""
    def one(lv, tr, pub, pl, same_ed) -> str:
        if lv == "edition":
            return "edition"
        if lv != "translation":
            return ""
        if tr is True or str(tr) == "True":
            return "translator"
        pub_t, pl_t = pub is True or str(pub) == "True", pl is True or str(pl) == "True"
        if pub_t and not (same_ed is True or str(same_ed) == "True"):
            return "edition_statement"
        return "publisher_only" if pub_t else "place_only" if pl_t else "none"
    return pd.Series([one(*x) for x in zip(p.level, p.translator, p.publisher, p.place, p.same_edition_statement)],
                     index=p.index)


def main() -> None:
    d = load()
    pairs, skipped = candidate_pairs(d)
    rows = []
    recs = list(d.itertuples(index=False))
    for i, j in pairs:
        a, b = recs[i], recs[j]
        if a.entry_id == b.entry_id:
            continue                            # several books of one entry are different books
        if a.series_batch or b.series_batch:
            continue                            # D31: a batch announcement names no work: a series record only
        if a.series_id and b.series_id and a.series_id != b.series_id:
            continue                            # D31: never merged across series
        sa, sb = a.stems, b.stems
        jac = len(sa & sb) / len(sa | sb) if sa and sb else 0.0
        if jac < 0.3 and not (a.akey and a.akey == b.akey and title_key(a.t)[:12] == title_key(b.t)[:12]):
            continue                            # cheap prefilter before the slow string comparison
        r = judge(a, b)
        if r["level"] != "different":
            rows.append({"i": i, "j": j, "a": a.rec_id, "b": b.rec_id, **r})
    p = pd.DataFrame(rows)
    p["rule_level"], p["decided_by"] = p.level, "rules"
    adj_file = adjudication_file(ADJ_VERSION)
    if adj_file:                              # D35 / D44: the model's verdict replaces the rules' level on uncertain pairs
        adj = pd.read_csv(adj_file, dtype=str, keep_default_na=False)
        apply_verdicts(p, adj)
        d["serial"], d["aggregate"] = record_flags(d.rec_id, p, adj)
        print(f"{adj_file.name}: adjudicated uncertain pairs: {(p.decided_by != 'rules').sum()} of "
              f"{int(p.uncertain.sum())}; unclear {int((p.level == 'unclear').sum())}")
    else:
        d["serial"], d["aggregate"] = False, False
    ids, refused = cluster(d, p)
    print("unions refused (would chain clusters with different authors/translators):", refused)
    for lv in ids:
        d[f"{lv}_cluster"] = ids[lv]
        d[f"{lv}_size"] = d.groupby(f"{lv}_cluster").rec_id.transform("size")
    merged, _ = cluster(d, p, merge_unclear=True)   # D44: the other end of the range
    # D49: a second translation clustering from links with direct evidence only (publisher-only links count as work)
    p["t_basis"] = link_basis(p)
    att, _ = cluster(d, p.assign(level=p.level.where(~((p.level == "translation") & p.t_basis.isin(WEAK_BASIS)),
                                                     "work")))
    d["translation_cluster_attested"] = att["translation"]
    d["translation_weak"] = (d.groupby("translation_cluster_attested").rec_id.transform("size")
                             < d.translation_size)
    bounds = {lv: (len(set(merged[lv])), len(set(ids[lv]))) for lv in ids}
    first = d.sort_values(["cat_order", "rec_id"]).drop_duplicates("edition_cluster").set_index("edition_cluster")
    d["first_announced"] = d.edition_cluster.map(first.catalogue)
    d["is_first_announcement"] = d.rec_id.isin(set(first.rec_id))
    cols = ["rec_id", "entry_id", "book_no", "catalogue", "cat_year", "akey", "tkey", "place_norm", "ed", "t", "series_id",
            "edition_cluster", "edition_size", "translation_cluster", "translation_size", "work_cluster", "work_size",
            "first_announced", "is_first_announcement", "serial", "aggregate", "translation_cluster_attested",
            "translation_weak"]
    d[cols].rename(columns={"t": "title", "akey": "author_key", "tkey": "translator_key", "ed": "edition_no"}
                   ).to_csv(OUT, index=False, lineterminator="\n")
    p.drop(columns=["i", "j"]).to_csv(PAIRS, index=False, lineterminator="\n")
    todo = label_sheet(d, p)
    report(d, p, skipped, len(todo), refused, bounds, adj_file)
    print({lv: d[f"{lv}_cluster"].nunique() for lv in ids}, "records", len(d), "uncertain", int(p.uncertain.sum()),
          "range (unclear merged / apart):", bounds)


def label_sheet(d: pd.DataFrame, p: pd.DataFrame, n: int = 60) -> pd.DataFrame:
    """A blind sample of uncertain pairs, stratified by proposed level, for David's verdicts."""
    u = p[p.uncertain]
    rng = random.Random(SEED)
    picks = []
    for lv, g in u.groupby("level"):
        k = min(len(g), max(10, round(n * len(g) / max(1, len(u)))))
        picks.append(g.sample(k, random_state=rng.randint(0, 10**6)))
    s = pd.concat(picks).sample(frac=1, random_state=SEED).head(n) if picks else u.head(0)
    by = d.set_index("rec_id")

    def show(rid: str) -> str:
        r = by.loc[rid]
        au = author_shown(r.author_norm, r.author, r.author_inferred, r.author_basis)
        return (f"[{r.catalogue}] {au or '-'} | {r.t[:140]} | transl.: "
                f"{r.translator_norm or '-'} | {r.place_norm or '-'}, {r.publisher_resolved or '-'} | "
                f"ed. {r.edition or '-'} | vol. {r.volumes or '-'}")
    out = pd.DataFrame({"pair": range(1, len(s) + 1), "a": s.a.values, "b": s.b.values,
                        "a_text": [show(x) for x in s.a], "b_text": [show(x) for x in s.b],
                        "david": "", "note": ""})
    TODO.parent.mkdir(parents=True, exist_ok=True)
    if TODO.exists() and not NEW_SHEET:
        # never replace a sheet David may be labelling (even one without verdicts yet: his copy may be local);
        # a new sample needs --new-sheet
        print(f"{TODO.name} exists: not overwritten (use --new-sheet for a new sample)")
        return out
    out.to_csv(TODO, index=False, lineterminator="\n")
    pd.DataFrame({"pair": out.pair, "a": out.a, "b": out.b, "proposed": s.level.values, "why": s.why.values}
                 ).to_csv(TODO_KEY, index=False, lineterminator="\n")
    return out


def conflicts(d: pd.DataFrame, lv: str) -> int:
    """Clusters holding two clearly different authors (0 by construction since F1; a regression check)."""
    n = 0
    for ks in d[d.author_key != ""].groupby(f"{lv}_cluster").author_key.agg(lambda s: sorted(set(s))):
        n += any(clearly_different(a, b) for i, a in enumerate(ks) for b in ks[i + 1:])
    return n


def report(d: pd.DataFrame, p: pd.DataFrame, skipped: list[str], n_todo: int, refused: dict[str, int],
           bounds: dict[str, tuple[int, int]], adj_file: Path | None) -> None:
    lv = {k: d[f"{k}_cluster"].nunique() for k in ("edition", "translation", "work")}
    by_dec = d.assign(dec=(d.cat_year // 10) * 10).groupby("dec").agg(
        records=("rec_id", "size"), editions=("edition_cluster", "nunique"),
        translations=("translation_cluster", "nunique"), works=("work_cluster", "nunique"))
    lines = [
        "# M2 dedupe v1 (`pipeline/mk_dedupe.py`, David's defaults of 2026-11-29)",
        "",
        f"Book records (is_translation ≠ no): **{len(d)}** → editions **{lv['edition']}** → translations "
        f"**{lv['translation']}** → works **{lv['work']}**.",
        "",
        f"Model verdicts on uncertain pairs: `{adj_file.name if adj_file else 'none'}`; "
        f"{int((p.decided_by != 'rules').sum())} of {int(p.uncertain.sum())} uncertain pairs adjudicated, "
        f"{int((p.level == 'unclear').sum())} unclear. **Range (D44)**, unclear pairs merged at the rules' level / kept "
        "apart (the point estimate above keeps them apart): "
        + "; ".join(f"{k}s {lo}–{hi}" for k, (lo, hi) in bounds.items()) + ".",
        f"**Attested translations (D49):** {d.translation_cluster_attested.nunique()} when only links with direct "
        f"evidence count (translator named on both sides, or an edition statement at the same publisher); "
        f"{int(d.translation_weak.sum())} records belong to a translation only through a publisher-only (or place-only) "
        f"link (`translation_weak`). Links by basis: {p.t_basis[p.t_basis != ''].value_counts().to_dict()}. "
        "Questions about re-translation, re-commissioning or translator continuity use the attested clustering; "
        "publisher-only links are 'unknown' there, never 'same translation'.",
        f"Flagged by the model (v3): serial records {int(d["serial"].sum())} (translated periodicals, counted on their own "
        f"line, D44), aggregates {int(d["aggregate"].sum())} (several works in one publication, D45). Translations without "
        f"serial records: {d[~d["serial"]].translation_cluster.nunique()}.",
        "",
        f"Candidate pairs judged non-different: {len(p)}; by level: {p.level.value_counts().to_dict()}; "
        f"uncertain: {int(p.uncertain.sum())} → label sheet `data/gold/mk_dedupe_todo.csv` ({n_todo} pairs, blind,"
        " stratified by proposed level).",
        "",
        "Rules: same edition = same author (or both anonymous), title similarity ≥ 0.85 (spelling or word stems),",
        "compatible translator and place, same edition statement, ≤ 3 catalogue years apart; same translation = same",
        "work and translator (or same place/publisher when no translator is named); work = author + title.",
        "Clusters are built by constrained union-find (F1, D42): strongest pairs first, and no union joins clusters",
        "whose authors (translators, at the translation and edition levels) the pair rule would call different;",
        "generic titles pair only with the same known author on both sides.",
        f"Unions refused: {refused}. Clusters with conflicting authors (should be 0): "
        + ", ".join(f"{lv} {conflicts(d.rename(columns={'akey': 'author_key'}), lv)}" for lv in ("edition", "translation", "work")) + ".",
        "",
        "## By catalogue decade (editions counted where first announced… and later; a cluster spanning decades is",
        "counted in each)",
        "",
        "| decade | records | editions | translations | works |",
        "|---|---|---|---|---|",
        *[f"| {k} | {r.records} | {r.editions} | {r.translations} | {r.works} |" for k, r in by_dec.iterrows()],
        "",
        "## Largest clusters (check for over-merging)",
        "",
        "| level | size | example title |",
        "|---|---|---|",
    ]
    for lvl in ("edition", "translation", "work"):
        top = d.drop_duplicates(f"{lvl}_cluster").nlargest(3, f"{lvl}_size")
        lines += [f"| {lvl} | {r[f'{lvl}_size']} | {r.t[:80]} |" for _, r in top.iterrows()]
    rng = random.Random(SEED)
    multi = sorted(d[d.work_size > 2].work_cluster.unique())
    lines += ["", "## 20 random work clusters of 3+ records (read by eye)", "", "| work | records | authors | translators | titles |",
              "|---|---|---|---|---|"]
    for c in rng.sample(multi, min(20, len(multi))):
        g = d[d.work_cluster == c]
        lines.append(f"| {c} | {len(g)} | {', '.join(sorted(set(g.akey) - {''}))[:40]} | "
                     f"{', '.join(sorted(set(g.tkey) - {''}))[:40]} | {' / '.join(sorted(set(g.t.str[:40])))[:160]} |")
    if skipped:
        lines += ["", f"Blocks skipped as too large (> {MAX_BLOCK} records): {', '.join(skipped[:20])}"]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
