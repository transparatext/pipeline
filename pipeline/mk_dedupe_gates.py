"""M2 dedupe by explicit rules: a gate cascade written from David's margin notes (`reports/mk_dedupe_gates_draft.md`).

    uv run python -m pipeline.mk_dedupe_gates            # every uncertain pair -> data/interim/mk_dedupe_gates_v1.csv
    uv run python -m pipeline.mk_dedupe_gates --score    # the three label sheets -> reports/mk_dedupe_gates_score.md
    uv run python -m pipeline.mk_dedupe_gates --blind-sheet   # fresh random 40 pairs -> data/gold/mk_dedupe_check_v4.csv

Each pair of book records is described field by field (author, translator, title, publisher, years apart, edition,
volumes, target language), then gates run in order and the first that fires decides: A not one work (D), B other
translations of one work (W), C one translation (T), D one edition (E) — each with a confidence (high / medium / low)
and the rule's id. Low-confidence answers are meant for the model (the hybrid, D47); a high-confidence A or B gate
can veto a model's merge. No model calls; deterministic.
"""
from __future__ import annotations

import argparse
import difflib
import re

import pandas as pd

from pipeline.mk_dedupe import (
    PAIRS,
    ROOT,
    T_NEAR,
    T_SAME,
    fold,
    generic,
    load,
    name_key,
    names_compatible,
    title_sim,
)

OUT = ROOT / "data/interim/mk_dedupe_gates_v1.csv"
REPORT = ROOT / "reports/mk_dedupe_gates_score.md"
IMPRINT = ROOT / "data/interim/mk_imprint_v1.csv"
LEVEL = {"E": "same_edition", "T": "same_translation", "W": "same_work", "D": "different", "?": "unclear"}

# Q1 (David, 2026-12-07): continuing volumes are one edition up to ≈ 8 years apart, longer for works that are
# obviously many-volumed. Measured here as years per volume step.
PACE_E, PACE_LONG = 2.0, 4.0
SAME_FAIR_MAX_YEARS = 0
E_SHORT = 3            # continuing volumes this close: one edition, whatever the pace
E_MAX = 20             # never one edition beyond this
# Q2: same publisher, no translator to compare: T up to 15 years, unclear 15-25, W beyond
T_PUB, T_PUB_UNCLEAR = 15, 25
LONG_FORM = re.compile(r"geschicht|histori|welthist|weltgesch|worterb|lexic|encycl|enzykl|naturgesch|annal|"
                       r"handbuch|bibliothek|reise|commentar|kommentar|briefe")
COLLECTED = re.compile(r"(samm?tl|gesammelte|ausgewahlte|auserlesene)\w*\s+(werke|schriften|romane|novellen|"
                       r"gedichte|erzahlungen)|\bwerke\b|classiker|klassiker|prosaiker|dichter in|repertoir|"
                       r"bibliothek der (griech|rom|class|ausl|neuer)|klassischen werken|classischen werken")
SERIES_WORDS = set("prosaiker classiker klassiker dichter werke werken schriften sammlung uebersetzungen ubersetzungen "
                   "uebersetzung ubersetzung griechische romische griechischen romischen auslandes klassischen "
                   "classischen samtliche sammtliche sammtl gesammelte ausgewahlte auserlesene romane".split())
SERIAL = re.compile(r"abhandlungen der .*akad|akademie der wissenschaften|commentarien|jahresbericht|"
                    r"zeitschrift|journal|magazin fur|annalen der|verhandlungen|denkschriften|auf das jahr \d|"
                    r"mittheilungen|archiv fur")
STOP = {"der", "die", "das", "und", "des", "dem", "den", "von", "aus", "mit", "nebst", "oder", "ein", "eine", "einer",
        "eines", "einem", "einen", "zu", "zur", "zum", "in", "im", "auf", "uber", "fur", "nach", "durch", "u", "od", "le", "la", "les",
        "de", "du", "d", "et", "the", "of", "and", "an", "am", "bey", "bei", "seine", "seiner", "meine", "neue",
        "neuen", "neues", "etc", "ic", "c"}
VOLWORDS = {"th", "thl", "thle", "theil", "theile", "theilen", "theils", "band", "bande", "bde", "bd", "bdchn",
            "bandchen", "lief", "liefg", "lfg", "heft", "hefte", "abth", "abthl", "tom", "vol", "voll", "jahrg"}
FRAMING = {"wissenschaft", "system", "lehrbuch", "handbuch", "versuch", "abhandlung", "anleitung", "einleitung",
           "unterricht", "grundsatze", "grundriss", "anfangsgrunde", "lehrbegriff", "betrachtungen", "gedanken",
           "beschreibung", "darstellung", "uebersicht", "ubersicht", "abriss", "sammlung", "auszug", "kunst",
           "schafergedicht", "hirtengedicht", "gedicht", "roman", "erzahlung", "trauerspiel", "lustspiel",
           "schauspiel", "drama", "novelle", "tragodie", "leben", "lehre"}
ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


# --- fields ---------------------------------------------------------------------------------------------------

def tokens(title: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}", fold(title)) if w not in STOP and w not in VOLWORDS]


def capitalised(title: str) -> set[str]:
    """Folded forms of the words written with a capital (German nouns, names) after the title's first word."""
    words = re.findall(r"[^\W\d_]{3,}", str(title or ""))
    return {fold(w) for w in words[1:] if w[0].isupper()}


def word_same(a: str, b: str) -> bool:
    """One word, allowing abbreviation (prefix), inflection and OCR."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 3 and long_.startswith(short):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def title_conflict(a: str, b: str) -> str:
    """Gate A1: the titles share a frame and differ in one slot that names other matter ('Naturgeschichte der Vögel'
    / 'des Menschen'; 'jüdische / chinesische Briefe'; 'Differenzial- / Integralrechnung'). One title extending the
    other, two slots changed (a re-translated title), a shared compound head ('Reise-bilder / -skizzen') or framing
    words ('Wissenschaft / System der Gesetzgebung') are not a conflict. Returns '' (none), 'high' (the slot holds
    nouns or names on both sides) or 'medium'."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return ""
    tb2 = [next((x for x in ta if word_same(x, y)), y) for y in tb]
    codes = difflib.SequenceMatcher(None, ta, tb2).get_opcodes()
    ops = [o for o in codes if o[0] != "equal"]
    shared = sum(i2 - i1 for tag, i1, i2, _, _ in codes if tag == "equal")
    if shared == 0 or len(ops) != 1 or ops[0][0] != "replace":
        return ""
    _, i1, i2, j1, j2 = ops[0]
    wa, wb = ta[i1:i2], tb2[j1:j2]
    if len(wa) > 2 or len(wb) > 2 or any(x[:5] == y[:5] for x in wa for y in wb):
        return ""
    if set(wa) <= FRAMING or set(wb) <= FRAMING:
        return ""
    ca, cb = capitalised(a), capitalised(b)
    if any(w in ca for w in wa) and any(w in cb for w in wb):
        return "high"
    if any("isch" in w for w in wa) and any("isch" in w for w in wb):
        return "medium"           # 'jüdische / chinesische Briefe'
    return ""                     # other adjectives: a re-worded title ('andächtigen / frommen Leben')


def part_of_whole(a: str, b: str) -> bool:
    """Gate A5: the New Testament alone vs the whole Bible."""
    fa, fb = fold(a), fold(b)
    def whole(f): return bool(re.search(r"alten (u\.?|und) neuen|ganze heil|bibel", f))
    def nt(f): return bool(re.search(r"neue(n|s)? testament|testament,? das neue|das neue,? unser", f)) and not whole(f)
    return (whole(fa) and nt(fb)) or (whole(fb) and nt(fa))


def roman(s: str) -> int | None:
    s = s.lower()
    if not s or any(c not in ROMAN for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        v = ROMAN[c]
        total += -v if i + 1 < len(s) and ROMAN[s[i + 1]] > v else v
    return total


UNITS = [("band", r"b(?:an)?de?s?\b|bd\w*|vol\w*|tom\w*|t\.|th(?:ei)?l\w*|th\b|theil\w*|abth\w*"),
         ("lief", r"l(?:ie)?f(?:er|g|\.)\w*|lief\w*|heft\w*|hft|stuck\w*|b[do]chn\w*|bdch\w*|bandchen\w*|"
                     r"no\.?|nr\.?")]
NUM = r"(\d{1,3}|[ivxlc]{1,6})\s*(?:te[nrs]?|ten|ter|tes|r|n|s|e|st|sten|ste)?\.?"


def _num(x: str) -> int | None:
    return int(x) if x.isdigit() else roman(x)


def volumes(v: str) -> tuple[str, set[int], bool]:
    """The volume scheme a record names: (unit 'band' / 'lief' / '', numbers, is_count). The outer unit wins
    ('VIII. Bd., 3. Hft.' -> band {8}); ranges are expanded ('6-14. Liefg.'); a plural count ('2 Bde.', '4 Bände')
    means the whole work in N volumes."""
    f = fold(v)
    if not f.strip():
        return "", set(), False
    m = re.fullmatch(r"\s*(?:in\s*)?(\d{1,3})\s*(bde|bande|banden|bdn|thle|theile|theilen|thln|voll?s?|lfgn|"
                     r"lieferungen|hefte|bdchne?)\.?\s*", f)
    if m:
        n = int(m.group(1))
        unit = "lief" if m.group(2).startswith(("l", "h")) else "band"
        return unit, (set(range(1, n + 1)) if n <= 60 and not f.strip().startswith("in") else set()), True
    g = re.search(r"\b" + NUM + r"\s*(theiles|theils|bandes|bdes|bds)\b", f)
    if g and _num(g.group(1)):        # nested: '6ten Theiles 2 Band', 'IIIn Bds. 2e Lief.' -> the outer number
        return "band", {_num(g.group(1))}, False
    for unit, pat in UNITS:
        nums: set[int] = set()
        for rng in re.finditer(r"(\d{1,3})\s*\.?\s*(?:[-–—]|bis)\s*(\d{1,3})\.?\s*(?:" + pat + ")", f):
            lo, hi = int(rng.group(1)), int(rng.group(2))
            if lo < hi <= lo + 200:
                nums |= set(range(lo, hi + 1))
        for x in re.finditer(r"\b" + NUM + r"\s*(?:u\.|und|,)?\s*(?:" + NUM + r"\s*)?(?:" + pat + ")", f):
            for g in (x.group(1), x.group(2)):
                if g and _num(g):
                    nums.add(_num(g))
        if not nums:                  # the unit first: 'Tom. XXVI', 'Bd. IX', 'Band 3'
            for x in re.finditer(r"(?:" + pat + r")\s*\.?\s*" + NUM, f):
                if _num(x.group(1)):
                    nums.add(_num(x.group(1)))
        if nums:
            return unit, nums, False
    return "", set(), False


def translator_same(a: str, b: str) -> bool | None:
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return None
    if names_compatible(ka, kb):
        return True
    return difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.7 and ka[-3:] == kb[-3:]


def publisher_same(a, b) -> bool | None:
    pa, pb = fold(a.publisher_resolved), fold(b.publisher_resolved)
    pa, pb = re.sub(r"[^a-z]", "", pa)[:10], re.sub(r"[^a-z]", "", pb)[:10]
    if not pa or not pb:
        return None
    return pa[:6] == pb[:6] or difflib.SequenceMatcher(None, pa, pb).ratio() >= 0.75


def edition_differs(a, b) -> bool:
    ea, eb = a.ed or "", b.ed or ""
    wa = bool(re.search(r"neue|verb|verm|umgearb|stereot|abdruck|ausg|aufl", fold(a.edition)))
    wb = bool(re.search(r"neue|verb|verm|umgearb|stereot|abdruck|ausg|aufl", fold(b.edition)))
    if ea and eb:
        return ea != eb
    if ea or eb:
        return (ea or eb) not in ("1",) or (wa != wb)
    return False


def features(a, b) -> dict:
    ts = title_sim(a.t, b.t, a.stems, b.stems)
    ua, va, ca = volumes(a.volumes)
    ub, vb, cb = volumes(b.volumes)
    early = a if a.cat_order <= b.cat_order else b
    ve, vl = (va, vb) if early is a else (vb, va)
    dy = abs(a.cat_year - b.cat_year)
    step = None
    if va and vb and ua == ub:
        if va & vb:
            vol = "overlap"
        elif min(vl) > max(ve):
            vol, step = "continue", min(vl) - max(ve)
        else:
            vol = "backwards"          # the later record names lower volumes: a new edition starting again
    elif va and vb:
        vol = "other_units"            # Bände on one side, Lieferungen on the other: not comparable
    else:
        vol = "one_side" if va or vb else "none"
    named_a, named_b = set(tokens(a.t)) - SERIES_WORDS, set(tokens(b.t)) - SERIES_WORDS
    coll_a, coll_b = COLLECTED.search(fold(a.t)), COLLECTED.search(fold(b.t))
    anonymous_sammlung = (not a.akey and not b.akey) and ("sammlung" in fold(a.t) or "sammlung" in fold(b.t))
    return {
        "title_sim": round(ts, 3),
        "title": "same" if ts >= T_SAME else "close" if ts >= T_NEAR else "differs",
        "title_conflict": title_conflict(a.t, b.t),
        "part_of_whole": part_of_whole(a.t, b.t),
        "author": names_compatible(a.akey, b.akey),
        "translator": translator_same(a.translator_norm, b.translator_norm),
        "publisher": publisher_same(a, b),
        "place": None if not a.place_norm or not b.place_norm else a.place_norm == b.place_norm,
        "years": dy,
        "same_fair": a.catalogue == b.catalogue,
        "edition_differs": edition_differs(a, b),
        "same_edition_stmt": bool(a.ed and a.ed == b.ed),
        "volumes": vol,
        "pace": round(dy / step, 2) if step else None,
        "collected": bool(coll_a or coll_b) or anonymous_sammlung,
        # one named work on both sides, and one title is that work alone (Dickens's 'Martin Chuzzlewit' inside
        # 'sämmtl. Werke'): the same content, not other volumes of the series
        "same_content": (len({x for x in named_a if any(word_same(x, y) for y in named_b)}) >= 2
                         and not (coll_a and coll_b)),
        "count": ca or cb,
        "serial": bool(SERIAL.search(fold(a.t)) or SERIAL.search(fold(b.t))),
        "long_form": bool(LONG_FORM.search(fold(a.t)) or LONG_FORM.search(fold(b.t))),
        "generic": generic(a.stems, a.t) or generic(b.stems, b.t),
        "luther": a.tkey.startswith("luther") and b.tkey.startswith("luther"),
        "lang_differs": bool(a.lang and b.lang and a.lang != "und" and b.lang != "und" and a.lang != b.lang),
    }


# --- gates ----------------------------------------------------------------------------------------------------

def decide(f: dict) -> tuple[str, str, str]:
    """(level E/T/W/D/?, confidence, rule id)"""
    one_work = f["title"] in ("same", "close") and f["author"] is not False
    tr, pub, dy = f["translator"], f["publisher"], f["years"]
    # A: not one work
    if f["part_of_whole"]:
        return "D", "high", "A5 part printed separately"
    if f["luther"]:
        return "T", "high", "C1 Luther"
    if f["title_conflict"] and tr is not True:
        return "D", f["title_conflict"], "A1 titles name other matter"
    if (f["collected"] and not f["same_content"] and not f["same_fair"]
            and f["volumes"] in ("continue", "backwards", "one_side", "other_units")):
        return "D", "high", "A2 collected works / series, other volumes"
    if f["serial"] and (dy >= 1 or f["volumes"] == "continue"):
        return "D", "high", "A3 serial"
    if f["author"] is False:
        return "D", "medium", "A0 authors differ"
    if f["title"] == "differs" and not any(x is True for x in (f["author"], tr, pub)):
        return "D", "medium", "A6 titles differ, nothing else shared"
    if f["generic"] and f["author"] is not True:
        return "?", "low", "A7 generic title, no shared author"
    if not one_work:
        return "?", "low", "A8 titles only loosely alike"
    # B: other translations of one work
    if f["lang_differs"]:
        return "W", "high", "B0 other target language"
    if tr is False:
        return "W", "high", "B1 translators differ"
    if tr is not True and pub is not True:
        if dy == 0 and pub is False:
            return "?", "low", "B4 two publishers, same fair"
        if dy > 2:
            return "W", "medium", "B2 nothing ties the translation"
        return "?", "low", "B2b nothing ties the translation, close in time"
    if tr is not True and pub is True and dy > T_PUB_UNCLEAR:
        return "W", "low", "B3 same publisher, no translator, > 25 years"
    if tr is not True and pub is True and dy > T_PUB and not f["edition_differs"]:
        return "?", "low", "B3b same publisher, no translator, 15-25 years"
    # C / D: one translation; is it one edition?
    if tr is True and pub is False:
        return "T", "high", "C2 same translator, other publisher"
    if f["edition_differs"]:
        return "T", "high", "C3 edition statements differ"
    if f["same_fair"] and (pub is True or tr is True):
        return "E", "high", "D1 same fair"
    vol = f["volumes"]
    if vol == "continue":
        if dy <= E_SHORT:
            return "E", "high", "D2 continuing volumes, <= 3 years"
        if dy <= E_MAX and f["pace"] is not None and f["pace"] <= PACE_E:
            return "E", "medium", "D3 continuing volumes at a steady pace"
        if dy <= E_MAX and f["pace"] is not None and f["pace"] <= PACE_LONG and f["long_form"]:
            return "E", "low", "D3b slow pace, long-form work"
        return "T", "medium", "D4 continuing volumes, too slow for one edition"
    if f["same_edition_stmt"] and dy <= 1:
        return "E", "high", "D5 same edition statement"
    if vol == "overlap" and dy <= 1 and not (f["count"] and dy >= 1):
        return "E", "medium", "D6b the same volumes announced twice"
    if vol in ("overlap", "backwards"):
        return "T", "medium", "D6 same volumes again: a new edition"
    if vol == "one_side" and dy <= E_SHORT:
        return "E", "low", "D7 volumes on one side, close in time"
    if vol in ("none", "other_units") and dy <= 2:
        return "E", "low", "D8 no comparable volumes, close in time"
    return "T", "medium" if pub is True or tr is True else "low", "C4 one translation"


def t_basis(lv: str, f: dict) -> str:
    """D49: what a same-translation answer rests on (as `mk_dedupe.link_basis`)."""
    if lv == "E":
        return "edition"
    if lv != "T":
        return ""
    if f["translator"] is True or f["luther"]:
        return "translator"
    if f["publisher"] is True and f["edition_differs"]:
        return "edition_statement"
    return "publisher_only" if f["publisher"] is True else "none"


# --- runs -----------------------------------------------------------------------------------------------------

def records() -> pd.DataFrame:
    d = load()
    im = pd.read_csv(IMPRINT, dtype=str, keep_default_na=False)
    im["rec_id"] = im.entry_id + "#" + im.book_no.str.replace(r"\.0$", "", regex=True)
    d = d.merge(im[["rec_id", "target_language_final"]], on="rec_id", how="left").fillna("")
    d["lang"] = d.target_language_final
    return d.set_index("rec_id", drop=False)


def judge_pairs(d: pd.DataFrame, pairs: list[tuple[str, str]]) -> pd.DataFrame:
    rows = []
    for a, b in pairs:
        if a not in d.index or b not in d.index:
            rows.append({"a": a, "b": b, "gate_level": "", "confidence": "", "rule": "record missing"})
            continue
        f = features(d.loc[a], d.loc[b])
        lv, conf, rule = decide(f)
        rows.append({"a": a, "b": b, "gate_level": LEVEL[lv], "confidence": conf, "rule": rule,
                     "t_basis": t_basis(lv, f), **f})
    return pd.DataFrame(rows)


SHEETS = {"S1": ROOT / "data/gold/mk_dedupe_todo.csv", "S2": ROOT / "data/gold/mk_dedupe_check_v2.csv",
          "S3": ROOT / "data/gold/mk_dedupe_check_v3.csv"}
CODE = {"E": "same_edition", "T": "same_translation", "W": "same_work", "D": "different", "?": "unclear"}
RANK = {"same_edition": 3, "same_translation": 2, "same_work": 1, "different": 0}


def _md(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    return "\n".join(lines + ["| " + " | ".join(str(x) for x in r) + " |" for r in df.itertuples(index=False)])


def score(d: pd.DataFrame) -> str:
    """Gates vs David on the three sheets (in-sample: the gates were written from these notes). Accepted levels:
    David's label; on S1 his answers of 2026-12-07 (`mk_dedupe_todo_reading.csv`); on S3 the levels his notes allow
    and the confirmed rule readings (`mk_dedupe_check_v3_reading.csv`)."""
    reading = pd.read_csv(ROOT / "data/gold/mk_dedupe_check_v3_reading.csv", dtype=str, keep_default_na=False)
    reading = reading.set_index("pair")
    confirmed = pd.read_csv(ROOT / "data/gold/mk_dedupe_todo_reading.csv", dtype=str, keep_default_na=False)
    confirmed = dict(zip(confirmed.pair, confirmed.confirmed))
    out, rows, detail = [], [], []
    for name, path in SHEETS.items():
        s = pd.read_csv(path, dtype=str, keep_default_na=False)
        s["label"] = s.david.str.strip().map(lambda v: CODE.get(v.upper(), v) if len(v) <= 1 else v)
        g = judge_pairs(d, list(zip(s.a, s.b)))
        s = s.join(g[["gate_level", "confidence", "rule"]])
        for r in s.itertuples():
            acc = {r.label} if r.label in RANK else set()
            if name == "S1" and r.pair in confirmed:
                acc = {CODE[confirmed[r.pair]]}
            if name == "S3" and r.pair in reading.index:
                rr = reading.loc[r.pair]
                acc = {CODE[t] for t in rr.david_also.split()} - {"unclear"} or acc
                if rr.rule_suggests:
                    acc = acc | {CODE[rr.rule_suggests]}
            detail.append({"sheet": name, "pair": r.pair, "david": r.label, "accepted": " ".join(
                sorted(x.split("_")[-1] for x in acc)), "gates": r.gate_level, "conf": r.confidence, "rule": r.rule})
        sub = [x for x in detail if x["sheet"] == name and x["accepted"]]
        for conf in ("high", "medium", "low", "all"):
            z = [x for x in sub if conf == "all" or x["conf"] == conf]
            if not z:
                continue
            ex = sum(x["gates"].split("_")[-1] in x["accepted"].split() for x in z)
            tr = over = undecided = 0
            for x in z:
                acc = [{"edition": "same_edition", "translation": "same_translation", "work": "same_work",
                        "different": "different"}[k] for k in x["accepted"].split()]
                if x["gates"] not in RANK:
                    undecided += 1
                    continue
                vt, gt = RANK[x["gates"]] >= 2, {RANK[k] >= 2 for k in acc}
                tr += vt in gt
                over += vt and gt == {False}
            rows.append({"sheet": name, "confidence": conf, "pairs": len(z), "exact": ex,
                         "translation-or-closer agrees": tr, "over-merges": over, "left unclear": undecided})
    out += ["# Mechanical dedupe (gates) vs David's sheets", "",
            "In-sample: the gates were written from these sheets' notes (`reports/mk_dedupe_gates_draft.md`), so "
            "this flatters them; a fresh blind sheet is the fair test. Accepted = David's label (S1: with his answers of 2026-12-07); on S3 also every "
            "level his note allows and the confirmed rule readings.", "", _md(pd.DataFrame(rows)), "",
            "## Pair by pair", "", _md(pd.DataFrame(detail)), ""]
    return "\n".join(out)


BLIND = ROOT / "data/gold/mk_dedupe_check_v4.csv"
BLIND_KEY = ROOT / "data/interim/mk_dedupe_check_v4_key.csv"


def blind_sheet(d: pd.DataFrame, n: int = 40, seed: int = 1207) -> None:
    """A fresh simple random sample of uncertain pairs, none on the earlier sheets, shown as on those sheets (with the
    context author, D47) for David to label blind. The gates' answer goes to the key file only. Never overwrites."""
    from pipeline.mk_dedupe import author_shown
    if BLIND.exists():
        print(f"{BLIND.name} exists: not overwritten")
        return
    p = pd.read_csv(PAIRS, dtype=str, keep_default_na=False)
    p = p[p.uncertain == "True"]
    seen = set()
    for path in SHEETS.values():
        s = pd.read_csv(path, dtype=str, keep_default_na=False)
        seen |= set(zip(s.a, s.b)) | set(zip(s.b, s.a))
    p = p[[k not in seen for k in zip(p.a, p.b)]].sample(n, random_state=seed).reset_index(drop=True)

    def show(rid: str) -> str:
        r = d.loc[rid]
        au = author_shown(r.author_norm, r.author, r.author_inferred, r.author_basis)
        return (f"[{r.catalogue}] {au or '-'} | {(r.title_norm or r.title)[:160]} | transl.: {r.translator_norm or '-'}"
                f" | {r.place_norm or r.place or '-'}, {r.publisher_resolved or '-'} | ed. {r.edition or '-'}"
                f" | vol. {r.volumes or '-'}")
    out = pd.DataFrame({"pair": range(1, n + 1), "a": p.a, "b": p.b, "a_text": p.a.map(show),
                        "b_text": p.b.map(show), "david": "", "note": ""})
    out.to_csv(BLIND, index=False, lineterminator="\n")
    g = judge_pairs(d, list(zip(p.a, p.b)))
    g.insert(0, "pair", range(1, n + 1))
    g.to_csv(BLIND_KEY, index=False, lineterminator="\n")
    print(f"{BLIND.name}: {n} pairs; gates' answers in {BLIND_KEY.name}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--score", action="store_true", help="score on the three label sheets")
    ap.add_argument("--blind-sheet", action="store_true", help="draw the fresh blind 40-pair sheet (v4)")
    a = ap.parse_args()
    d = records()
    if a.blind_sheet:
        blind_sheet(d)
        return
    if a.score:
        REPORT.write_text(score(d), encoding="utf-8")
        print(REPORT.read_text(encoding="utf-8").split("## Pair by pair")[0])
        return
    p = pd.read_csv(PAIRS, dtype=str, keep_default_na=False)
    p = p[p.uncertain == "True"]
    g = judge_pairs(d, list(zip(p.a, p.b)))
    g.to_csv(OUT, index=False, lineterminator="\n")
    print(g.groupby(["gate_level", "confidence"]).size().to_string())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
