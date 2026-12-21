"""M2 boundary rules: correct the line range of each Messkatalog entry around a signal line.

    uv run python -m pipeline.mk_bounds            # data/interim/mk_decisions_v4.csv -> mk_entries_bounded_v1.csv
    uv run python -m pipeline.mk_bounds --score    # against David's range labels (all MK label sheets)

The models' ranges often swallow the neighbouring entry or start mid-entry. A catalogue entry ends with its
imprint (format, place, publisher, price) and the next one starts with a headword ("Herbst, J. F. W.",
"Voltaire's", "Geschichte des ...") or with a repeated-headword form ("Dessen", "das neue, ...").
A boundary is set between line k-1 and k when k-1 closes an imprint and k opens an entry; page numbers and OCR
noise lines are skipped. The entry is then the stretch between the boundaries around the signal line.
Rules only correct the models' ranges (clip at a clear boundary; move a start back only when it obviously
continues the line before). Open: descriptions that follow an entry in some catalogues (David, item 12 of the
tie-break sheet) are not joined — a rule for them misfired on old catalogues whose titles start "Der/Ein …".
"""
from __future__ import annotations

import argparse
import re
from functools import lru_cache

import pandas as pd

from pipeline.llm import ROOT
from pipeline.mk_segment import OCR, read_catalogue
from pipeline.mk_variant import SFX

D = ROOT / "data" / "interim"
GOLD = ROOT / "data" / "gold"
# label sheet -> the file whose (start_line, end_line) was shown on it as the proposed range
SHEETS = {"mk_labels_v1.csv": "mk_compare_pilot300.csv", "mk_labels_heldout_v1.csv": "mk_compare_heldout_v4.csv",
          "mk_labels_tiebreak_v1.csv": "mk_decisions_v4.csv"}
MAX_SPAN = 30  # never look further than this many lines from the signal line

_U = "A-ZÄÖÜ"
FORMAT = re.compile(r"(?:^|[\s(,;])(?:gr\.|kl\.|Roy\.|Lex\.-?|qu\.|Imp\.)?\s?(?:2|4|8|12|16|18|24|32)\s?[.º°⁰o]"
                    r"(?=$|[\s,;)\]])|\b[Ff]ol\b\.?|\bFolio\b|\bquart\b|\boct\b")
# a price needs a number before the unit ("1 Thlr. 4 gr."); "2r Thl." is a volume, not a price
PRICE = re.compile(r"\d\s?[½¼¾⅓⅔]?\s?(?:R?[Tt]hlr|Thir|Thl|Ggr|g?[Gg]r|Sgr|Ngr|Nar|Pf|fl|kr|Kr|Rthl|Mk|Rb|Re|Rg|Kgl)\b\.?|"
                   r"\bn\.\s?\d|à\s?\d|\d\s?[½¼¾⅓⅔]|\[\s?\*?\d+\s?B(?:og)?\.|\bR[ebg]\.?\s*$")
PUBL = re.compile(r"\b(?:bey|bei|ben|verl\.|verlegts?|[Vv]erlag|[Ii]n\s+Comm|[Ii]n\s+Kommiss|Buchh|Buchhdl|"
                  r"Verlagsbuchh|Verlagshandl|[Ss]ohn|Erben|[Ss]eel\.|Druckerey|Druckerei)\b")
FINISH = re.compile(r"(?:geh|brosch|cart|kart|geb|cartonn|Velinp|Pap|Fortsetzung folgt|fortgesetzt|"
                    r"Freyh|Privil\w*)\.?\s*$")
CLOSE = re.compile(rf"(?:^|[\s.;)])[{_U}][\w'’.\-]{{2,}},\s+(?:[{_U}]\.\s?){{0,3}}[{_U}][\w'’.\-]*"
                   rf"(?:\s(?:u\.|und|&|[{_U}][\w'’.\-]*)){{0,3}}\.\s*$")  # "Leipzig, Barth." / "Berlin, F. Nicolai."
HEAD = re.compile(rf"^(?:[{_U}][\wäöüßſ'’\-]+(?:'s|’s|s)?,\s|[{_U}][\wäöüßſ'’\-]{{2,}}\s|"
                  rf"\(?[{_U}][\w]+\.?\s?(?:u\.|und)\s|[{_U}][\wäöüßſ]+[.,]?\s?[{_U}]\.)")
# back-references that open their own entry; OCR often reads ſ/s as f ("Diefelbe", "Deffen")
REPEAT = re.compile(r"^(?:[Dd]e[sßſf]{1,2}en|[Dd]er[sſf]elbe[n]?|[Dd]ie[sſf]elbe[n]?|[Dd]a[sſf]elbe|"
                    r"[Ee]bende[sſf]{1,2}elben|[Ee]ju[sſf]d(?:em)?|der|die|das)\b[\s,.]")


def noise(t: str) -> bool:
    """Page numbers, column heads and OCR debris: ignored when looking for boundaries."""
    t = t.strip()
    return len(re.findall(r"[A-Za-zÄÖÜäöüßſ]", t)) < 4 or (len(t) < 12 and not t.endswith("-") and
                                                          not re.search(r"[a-zäöüß]{3}", t))


def imprint(t: str) -> bool:
    return bool(FORMAT.search(t) or PRICE.search(t) or PUBL.search(t) or CLOSE.search(t))


BOGEN_END = re.compile(r"\[\s?\*?\d+\s?B(?:og)?\.?\]?\s*$")  # "[22 B.]": sheet count, place follows
OLD_FORMAT_END = re.compile(r"\bin\s+(?:2|4|8|12|16|fol|folio|quarto|octavo)\b\.?\s*$", re.I)  # "... apud eundem in 8."
PROSE = re.compile(r"^(?:Der|Die|Das|Dies|Diese[rs]?|Ein|Eine|Man|Wir|Es|Hier|So|Gegenwärtige|Unter|Mit|In)\s"
                   r"[a-zäöüß]")


def ends_entry(t: str) -> bool:
    """The line closes an imprint (place/publisher, price, binding) — a format alone is not enough,
    since place and publisher usually follow it on the next line."""
    t = t.rstrip()
    if not t or t.endswith(("-", "=", "¬", ",", ":")) or re.search(r"u\.\s?d\.\s?T\.?:?\s*$", t):
        return False  # "... A. u. d. T.:" — the alternative title follows
    if re.search(r"\b(?:bey|bei|ben|apud|ap|verlegts|in|im|u|und|&)\.?\s*$", t):
        return False  # "Zürich, bey." / "Maler, Bildhauer u." — the name runs on
    if (PRICE.search(t[-25:]) and not BOGEN_END.search(t)) or FINISH.search(t) or OLD_FORMAT_END.search(t):
        return True
    if re.search(r"\b[A-ZÄÖÜ][a-zäöü]{0,2}\.\s*$", t):
        return False  # "Wien, Fr." / "verlegts Joh.": the publisher's name runs on
    return bool(CLOSE.search(t)
                or (t.endswith((".", "]", ")")) and PUBL.search(t[-45:])))


PLACES = ("Leipzig|Leipz|Lpz|Berlin|Stuttg|Frankf|Brem|Braunschw|Königsb|Magdeb|Wien|Frankfurt|Frankf|Frkft|Halle|Jena|Göttingen|Gött|Dresden|Hamburg|Nürnberg|"
          "Nürnb|Stuttgart|Tübingen|Weimar|München|Augsburg|Kiel|Breslau|Prag|Basel|Zürich|Mainz|Köln|Cöln|"
          "Regensburg|Magdeburg|Hannover|Bremen|Lübeck|Königsberg|Riga|Erlangen|Gotha|Darmstadt|Heidelberg|"
          "Karlsruhe|Carlsruhe|Freiburg|Bonn|Münster|Quedlinburg|Altona|Braunschweig|Kassel|Cassel|Marburg|"
          "Giessen|Gießen|Lemgo|Ulm|Mannheim|Pesth|Grätz|Gratz|Graz|Linz|Salzburg|Innsbruck|Bamberg|Würzburg|"
          "Rostock|Stettin|Danzig|Posen|Elberfeld|Essen|Düsseldorf|Aachen|Koblenz|Coblenz|Trier|Hildburghausen|"
          "Ilmenau|Erfurt|Zwickau|Chemnitz|Meißen|Meissen|Görlitz|Liegnitz|Glogau|Oldenburg|Celle|Lüneburg|"
          "Wolfenbüttel|Helmstädt|Helmst|Schleswig|Kopenhagen|Copenhagen|Amsterdam|Straßburg|Strasburg|Paris|"
          "London|Mitau|Reval|Dorpat|Schaffhausen|Bern|Aarau|Chur|Luzern|Sulzbach|Landshut|Passau|Kempten|"
          "Lindau|Reutlingen|Heilbronn|Wiesbaden|Hanau|Offenbach|Neuwied|Barmen|Crefeld|Krefeld|Osnabrück|"
          "Hildesheim|Goslar|Nordhausen|Eisenach|Rudolstadt|Arnstadt|Meiningen|Coburg|Bayreuth|Ansbach|Fürth|"
          "Altenburg|Zeitz|Naumburg|Merseburg|Dessau|Zerbst|Köthen|Potsdam|Stralsund|Greifswald|Schwerin|"
          "Flensburg|Grimma|Freiberg|Plauen|Wittenberg|Bielefeld|Minden|Detmold|Glückstadt|Neustadt|Ebend|"
          "Ebendaſ|Ebendas|Daselbst|Daſelbst|Ibid")
PLACE_START = re.compile(rf"^\(?(?:{PLACES})\w*\.?(?:\s(?:a\.|am|an|u\.|und)\s[\w.]+)?[,.:;]?\s")


STRONG_HEAD = re.compile(r"^(?:(?:von|de|van|de la|du|le|la|d')\s)?(?=[A-ZÄÖÜ][a-zäöüßſ'’])[A-ZÄÖÜ][\wäöüßſ'’\-]+(?:'s|’s)?,\s+(?:Dr\.\s|M\.\s|[A-ZÄÖÜ][\wäöüßé]{0,10}[.,])")
NOT_HEAD = re.compile(r"^(?:Aus|Nach|Ins|In|Mit|Von|Vom|Neu|Nebst|Ueber[sſ]|Über[sſ]|Ue?berſ|[AU]\.\s?d\.|"
                      r"Jede|Jeder|Daraus|Auch|Ebend|Ebendaſ|Ebendas|Ibid|Apud)\b")
IMPRINT_START = re.compile(rf"^[{_U}][\w.]+,\s+[{_U}][\w.\-]*\.(?:\s|$)")  # "Freiburg, Wagner. [25]."


def starts_entry(t: str) -> bool:
    t = t.strip()
    if PLACE_START.match(t):
        return False  # "Kiel, Univers.-Buchh. ..." continues an imprint
    if re.match(r"^(?:[IVXLC]+[.,]|\d)", t):
        return False  # "XVIII, S. 1-144 ..." — pagination, volume numbers
    short_imprint = len(t) < 45 and bool(IMPRINT_START.match(t))
    if STRONG_HEAD.match(t) and not short_imprint:
        return True
    if len(t) < 20 or NOT_HEAD.match(t) or short_imprint:
        return False
    if len(t) < 50 and (CLOSE.search(t) or PUBL.search(t)):
        return False  # "Weimar, L. Ind. Compt." is the end of an imprint, not a new headword
    return bool(HEAD.match(t) or REPEAT.match(t))


def strong_head(t: str) -> bool:
    t = t.strip()
    return bool(STRONG_HEAD.match(t)) and not (len(t) < 45 and IMPRINT_START.match(t)) and len(t) >= 30


def continuation(t: str, prev: str) -> bool:
    """The line obviously continues an entry: it starts in lower case and the line before is unfinished
    (hyphenated or without closing punctuation). Lower-case lines after a finished line are often entries
    whose repeated headword was left out ("die corsischen Brüder", "französische Fibel")."""
    t, prev = t.strip(), prev.rstrip()
    return bool(t[:1].islower() and not STRONG_HEAD.match(t)
                and (prev.endswith(("-", "=", "¬", ",")) or not prev.endswith((".", ")", "]", ";", ":"))))


@lru_cache(maxsize=8)
def catalogue(name: str) -> tuple[list[int], list[str]]:
    lines = read_catalogue(OCR / f"{name}.txt")
    return [i for i, _, _ in lines], [t for _, _, t in lines]


def _helpers(cat: str):
    idx, txt = catalogue(cat)
    pos = {i: k for k, i in enumerate(idx)}

    def prev_real(k):
        k -= 1
        while k >= 0 and noise(txt[k]):
            k -= 1
        return k

    def boundary(k):  # does an entry start at position k?
        if k <= 0 or noise(txt[k]) or not starts_entry(txt[k]) or PROSE.match(txt[k].strip()):
            return False  # a prose line ("Der berühmte Verfasser ...") may be a description of the entry before
        p = prev_real(k)
        if p < 0 or ends_entry(txt[p]):
            return True
        # "Surname, Initials." is a head even when the previous imprint was not recognised
        return strong_head(txt[k]) and txt[p].rstrip().endswith((".", ")", "]"))
    return idx, txt, pos, prev_real, boundary


def bounds(cat: str, signal: int) -> tuple[int, int]:
    """Rules alone: (start, end) of the entry containing the signal line."""
    idx, txt, pos, prev_real, boundary = _helpers(cat)
    k0 = pos[signal]
    s = k0
    while s > max(0, k0 - MAX_SPAN) and not boundary(s):
        s -= 1
    e = k0
    while e + 1 < min(len(txt), k0 + MAX_SPAN) and not boundary(e + 1):
        e += 1
    return _trim(txt, idx, s, e)


def _trim(txt, idx, s, e):
    while e > s and noise(txt[e]):
        e -= 1
    while s < e and noise(txt[s]):
        s += 1
    return idx[s], idx[e]


BACK = 12  # how far back a start that begins mid-entry may be moved


def correct(cat: str, signal: int, start: int | None, end: int | None) -> tuple[int, int, str]:
    """Correct a model's range with the boundary rules. Returns (start, end, what was changed)."""
    idx, txt, pos, prev_real, boundary = _helpers(cat)
    k0 = pos[signal]
    ks = pos.get(start, k0) if start is not None else k0
    ke = pos.get(end, k0) if end is not None else k0
    ks, ke = min(ks, k0), max(ke, k0)
    fix = []
    # 1. the range swallows the previous entry: start at the last boundary at or before the signal line
    for k in range(k0, ks, -1):
        if boundary(k):
            ks = k
            fix.append("start_clipped")
            break
    else:
        # 2. the range starts mid-entry (lower-case continuation, or only noise before the head):
        #    move back to the boundary, if one is near. A start that looks like a headword is trusted.
        while ks < k0 and noise(txt[ks]):
            ks += 1
        p = prev_real(ks)
        if p >= 0 and continuation(txt[ks], txt[p]) and not boundary(ks):
            for k in range(ks - 1, max(0, ks - BACK) - 1, -1):
                if boundary(k):
                    ks = k
                    fix.append("start_extended")
                    break
    # 3. the range runs into the next entry: end before the first boundary after the signal line
    for k in range(k0 + 1, ke + 1):
        if boundary(k):
            ke = k - 1
            fix.append("end_clipped")
            break
    s, e = _trim(txt, idx, ks, ke)
    return s, e, "+".join(fix)


def canon(cat: str, s: int, e: int) -> tuple[int, int]:
    """For scoring: ignore noise lines and trailing price-only lines at the edges."""
    idx, txt, pos, *_ = _helpers(cat)
    ks, ke = pos.get(int(s)), pos.get(int(e))
    if ks is None or ke is None:
        return int(s), int(e)
    while ke > ks and (noise(txt[ke]) or (len(txt[ke].strip()) < 30 and PRICE.search(txt[ke])
                                         and not re.search(r"[a-zäöüß]{5}", txt[ke]))):
        ke -= 1
    while ks < ke and noise(txt[ks]):
        ks += 1
    return idx[ks], idx[ke]


# --- scoring against David's labels -------------------------------------------------------------------
NUM = re.compile(r"(\d{3,6})")


def gold_ranges() -> pd.DataFrame:
    """Per labelled line: the range shown on the sheet, David's verdict, and any line numbers in his note."""
    rows = []
    for f, shown in SHEETS.items():
        g = pd.read_csv(GOLD / f, dtype=str).fillna("")
        c = pd.read_csv(D / shown, dtype=str, low_memory=False).fillna("")
        c = c.drop_duplicates(["window", "signal_line"]).set_index(["window", "signal_line"])
        for r in g.itertuples():
            x = c.loc[(r.window, r.signal_line)] if (r.window, r.signal_line) in c.index else None
            lo = int(float(x.start_line or r.signal_line)) if x is not None else int(r.signal_line)
            hi = int(float(x.end_line or r.signal_line)) if x is not None else int(r.signal_line)
            marked = [lo, hi]
            ok = r.label_range_ok.strip().lower()
            note = r.note.lower()
            row = {"sheet": f, "item": r.item, "window": r.window, "catalogue": r.catalogue,
                   "signal_line": int(r.signal_line), "ok": ok, "note": r.note,
                   "shown_start": min(marked) if marked else None, "shown_end": max(marked) if marked else None,
                   "gold_start": None, "gold_end": None}
            if ok == "y" and marked:
                row["gold_start"], row["gold_end"] = min(marked), max(marked)
            nums = [int(x) for x in NUM.findall(note)]
            if nums and re.search(r"start|begin|run from", note):
                row["gold_start"] = nums[0]
                if re.search(r"run from|to \d", note) and len(nums) > 1:
                    row["gold_end"] = nums[1]
            elif nums and "end" in note:
                row["gold_end"] = nums[0]
            if ok == "start" and row["gold_end"] is None and marked:
                row["gold_end"] = max(marked)  # only the start was wrong
            if ok == "end" and row["gold_start"] is None and marked:
                row["gold_start"] = min(marked)
            rows.append(row)
    return pd.DataFrame(rows)


def score() -> pd.DataFrame:
    g = gold_ranges()
    d = pd.read_csv(D / "mk_decisions_v4.csv", dtype=str, low_memory=False).fillna("")
    d["signal_line"] = d.signal_line.astype(int)
    g = g.merge(d[["window", "signal_line", "start_line", "end_line"]], on=["window", "signal_line"], how="left")
    r = g.apply(lambda x: pd.Series(bounds(x.catalogue, x.signal_line), index=["rule_start", "rule_end"]), axis=1)
    g = pd.concat([g, r], axis=1)
    g["v4_start"] = pd.to_numeric(g.start_line, errors="coerce")
    g["v4_end"] = pd.to_numeric(g.end_line, errors="coerce")
    num = lambda v: None if pd.isna(v) else int(v)
    c = g.apply(lambda x: pd.Series(correct(x.catalogue, x.signal_line, num(x.v4_start), num(x.v4_end)),
                                    index=["fix_start", "fix_end", "fix"]), axis=1)
    g = pd.concat([g, c], axis=1)
    out = []
    hs, he = g.gold_start.notna(), g.gold_end.notna()
    for name, s, e in (("shown on sheet", "shown_start", "shown_end"), ("models (v4)", "v4_start", "v4_end"),
                       ("rules alone", "rule_start", "rule_end"), ("models + rules", "fix_start", "fix_end")):
        def ok(x, which):
            if pd.isna(x[s]) or pd.isna(x[e]):
                return False
            p = canon(x.catalogue, x[s], x[e])
            gs = x.gold_start if not pd.isna(x.gold_start) else x[s]
            ge = x.gold_end if not pd.isna(x.gold_end) else x[e]
            q = canon(x.catalogue, gs, ge)
            return p[0] == q[0] if which == "s" else p[1] == q[1] if which == "e" else p == q
        g[f"ok_{name}"] = g.apply(lambda x: ok(x, "b"), axis=1)
        out.append({"ranges": name,
                    "start right": f"{g[hs].apply(lambda x: ok(x, 's'), axis=1).sum()}/{hs.sum()}",
                    "end right": f"{g[he].apply(lambda x: ok(x, 'e'), axis=1).sum()}/{he.sum()}",
                    "both right": f"{g[hs & he][f'ok_{name}'].sum()}/{(hs & he).sum()}"})
    return g, pd.DataFrame(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--show", type=int, default=0, help="with --score: print N rule errors")
    a = ap.parse_args()
    if a.score:
        g, s = score()
        print(s.to_string(index=False))
        bad = g[g.gold_start.notna() & g.gold_end.notna() &
                ((g.rule_start != g.gold_start) | (g.rule_end != g.gold_end))]
        for x in bad.head(a.show).itertuples():
            idx, txt = catalogue(x.catalogue)
            pos = {i: k for k, i in enumerate(idx)}
            lo = min(x.gold_start, x.rule_start) - 3
            hi = max(x.gold_end, x.rule_end) + 3
            print(f"\n# {x.sheet} item {x.item} ({x.catalogue}) gold {x.gold_start}-{x.gold_end} "
                  f"rule {x.rule_start}-{x.rule_end} | {x.note[:80]}")
            for i in idx[max(0, pos[x.signal_line] - 40):pos[x.signal_line] + 40]:
                if lo <= i <= hi:
                    t = txt[pos[i]]
                    g_ = "G" if x.gold_start <= i <= x.gold_end else " "
                    r_ = "R" if x.rule_start <= i <= x.rule_end else " "
                    print(f"{g_}{r_}{'>' if i == x.signal_line else ' '} {i} {t[:95]}")
        return
    d = pd.read_csv(D / f"mk_decisions_v4{SFX}.csv", dtype=str, low_memory=False).fillna("")
    d["signal_line"] = d.signal_line.astype(int)
    num = lambda v: int(float(v)) if v else None
    r = [correct(c, s_, num(a_), num(b_)) for c, s_, a_, b_ in zip(d.catalogue, d.signal_line, d.start_line, d.end_line)]
    d["model_start"], d["model_end"] = d.start_line, d.end_line
    d["start_line"], d["end_line"], d["bounds_fix"] = zip(*r)
    d.to_csv(D / f"mk_entries_bounded_v1{SFX}.csv", index=False, lineterminator="\n")
    print(f"{len(d)} lines -> {D / f'mk_entries_bounded_v1{SFX}.csv'}")
    print("changes:", d.bounds_fix.replace("", "none").value_counts().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
