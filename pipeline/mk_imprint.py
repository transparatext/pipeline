"""M2 after pass B: resolve imprint back-references from the catalogue order (D28), normalize places, and fill
the target language by D28's fallback (stated -> title language -> ger).

    uv run python -m pipeline.mk_imprint

"Ebend.", "ibid.", "daselbst", "ap. eund.", "bey Ebendemselben" … point to the imprint of the entry before, which
is usually *not* a translation (no pass-B record). So imprints are read from the OCR of the whole catalogue:
every imprint event (explicit place, or a back-reference) is found by rule, anchored on the format statement
("8. Leipzig, bey …", "4. Havniæ & Lipsiæ, apud …") or on "bey/bei/apud"; places come from a gazetteer built
from pass B's explicit (printed) places. A record's back-reference is resolved by walking back from its own
imprint over further back-references (chains) to the nearest explicit place / publisher.

Input: data/interim/mk_fields_v6_deepseek-v4-flash.csv (never modified), data/raw/messkataloge_ocr/.
Output: data/interim/mk_imprint_v1.csv — one row per pass-B record (entry_id, book_no) with
place_resolved, publisher_resolved, place_norm, imprint_resolved_from (printed / catalogue_order / unresolved /
none), imprint_antecedent_line, imprint_distance (lines), target_language_final, target_language_from;
reports/mk_imprint.md (extractor check on explicit imprints, resolution counts).
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path

import pandas as pd

from pipeline.llm import ROOT
from pipeline.mk_bounds import catalogue
from pipeline.mk_segment import joined
from pipeline.mk_variant import pass_b_frame

FIELDS = ROOT / "data" / "interim" / "mk_fields_v6_deepseek-v4-flash.csv"
OUT = ROOT / "data" / "interim" / "mk_imprint_v1.csv"
REPORT = ROOT / "reports" / "mk_imprint.md"
FAR = 150   # antecedents further back than this many lines are flagged (section breaks, OCR gaps)


def fold(s: str) -> str:
    """Lower case, ſ -> s, accents off: for matching only."""
    s = unicodedata.normalize("NFKD", str(s).replace("ſ", "s").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


BACK_PLACE = re.compile(r"^\W*(?:eben?d(?:a[sf]|\.|e?s?\b|$)|ebd\b|ibid|ib\.|da[sf]e[l1]b|eod(?:em)?\b|ibidem)")
BACK_PUB = re.compile(r"^\W*(?:(?:ap(?:ud)?\.?|bey|bei|ben|chez|in)\s*)?(?:[ec]und|[ec]osd|[ec]and|eod\b|ejusd|eben?de[mnr]|"
                      r"ebenders|ebendens|ebd\b|de[mn]?selb|dens\.|ders\.|ebend\.?$)")


def is_back_place(s: str) -> bool:
    return bool(s) and bool(BACK_PLACE.match(fold(s)))


def is_back_pub(s: str) -> bool:
    return bool(s) and bool(BACK_PUB.match(fold(s)))


# --------------------------------------------------------------------------- place normalization

LATIN = {"lipsiae": "Leipzig", "lipsiæ": "Leipzig", "lipsia": "Leipzig", "berolini": "Berlin", "halae": "Halle",
         "halæ": "Halle", "vindobonae": "Wien", "viennae": "Wien", "norimbergae": "Nürnberg",
         "noribergae": "Nürnberg", "augustae vindelicorum": "Augsburg", "amstelodami": "Amsterdam",
         "parisiis": "Paris", "londini": "London", "jenae": "Jena", "ienae": "Jena", "gottingae": "Göttingen",
         "goettingae": "Göttingen", "hamburgi": "Hamburg", "francofurti": "Frankfurt", "lugduni batavorum": "Leiden",
         "basileae": "Basel", "tubingae": "Tübingen", "coloniae": "Köln", "dresdae": "Dresden", "hafniae": "Kopenhagen",
         "havniae": "Kopenhagen", "havniæ": "Kopenhagen", "holmiae": "Stockholm", "lemgoviae": "Lemgo",
         "ratisbonae": "Regensburg", "moguntiae": "Mainz", "erfordiae": "Erfurt", "helmstadii": "Helmstedt",
         "brunsvigae": "Braunschweig", "hannoverae": "Hannover", "bremae": "Bremen", "lubecae": "Lübeck",
         "rostochii": "Rostock", "gryphiswaldiae": "Greifswald", "regiomonti": "Königsberg",
         "vratislaviae": "Breslau", "pragae": "Prag", "tiguri": "Zürich", "bernae": "Bern", "venetiis": "Venedig",
         "romae": "Rom", "argentorati": "Straßburg", "ulmae": "Ulm", "marburgi": "Marburg", "giessae": "Gießen",
         "wittebergae": "Wittenberg", "vitembergae": "Wittenberg", "lugduni": "Lyon", "antverpiae": "Antwerpen",
         "traiecti ad rhenum": "Utrecht", "ultrajecti": "Utrecht", "hagae comitum": "Den Haag", "duisburgi": "Duisburg",
         "altdorfii": "Altdorf", "rintelii": "Rinteln", "kiliae": "Kiel", "regiomonti borussorum": "Königsberg",
         "dusseldorpii": "Düsseldorf", "monachii": "München", "francofurti ad moenum": "Frankfurt",
         "francofurti ad viadrum": "Frankfurt (Oder)", "lugd. bat.": "Leiden", "gothae": "Gotha", "vinariae": "Weimar",
         "coburgi": "Coburg", "lipsiae et dresdae": "Leipzig", "brem.": "Bremen"}
ABBR = {"leipz": "Leipzig", "lpz": "Leipzig", "lpzg": "Leipzig", "leipzig": "Leipzig", "berl": "Berlin",
        "frankf": "Frankfurt", "franckf": "Frankfurt", "franckfurt": "Frankfurt", "frankfurt": "Frankfurt",
        "franckfurth": "Frankfurt", "frft": "Frankfurt", "frkf": "Frankfurt", "nurnberg": "Nürnberg",
        "nürnb": "Nürnberg", "nurnb": "Nürnberg", "stuttg": "Stuttgart", "hamb": "Hamburg", "braunschw": "Braunschweig",
        "dreßden": "Dresden", "dresd": "Dresden", "götting": "Göttingen", "gotting": "Göttingen", "regensb": "Regensburg",
        "augsp": "Augsburg", "augspurg": "Augsburg", "coppenhagen": "Kopenhagen", "copenhagen": "Kopenhagen",
        "wien": "Wien", "vienne": "Wien", "leipsic": "Leipzig", "leipfic": "Leipzig", "strasbourg": "Straßburg",
        "strasburg": "Straßburg", "londres": "London", "nachen": "Aachen", "zurich": "Zürich", "zuerich": "Zürich", "cölln": "Köln", "colln": "Köln", "cöln": "Köln"}


def place_norm(p: str) -> str:
    """First place of an imprint, OCR-cleaned and in its modern German form where we know it."""
    if not p or is_back_place(p):
        return ""
    s = re.sub(r"\s+", " ", str(p).replace("ſ", "s").replace("æ", "ae")).strip(" .,;:/")
    s = re.sub(r"^(?:[àa]|zu|in|bey|bei)\s+(?=[A-ZÄÖÜ])", "", s)          # "à Vienne", "zu Leipzig"
    first = re.split(r"\s+(?:u\.|und|&|et|and)\s+|\s*[,/;]\s*", s)[0].strip(" .")
    f = fold(first).replace("æ", "ae")
    f_s = re.sub(r"f(?=[aeiouy])|(?<=[aeiou])f", "s", f)          # OCR long s read as f: "Lipfiae"
    for k, v in LATIN.items():
        if fold(k).replace("æ", "ae") in (f, f_s):
            return v
    key = re.sub(r"[^a-zäöüß]", "", f)
    for k, v in ABBR.items():
        if key == fold(k).replace(".", ""):
            return v
    if f.startswith(("frankfurt", "franckfurt", "francofurt", "frankf", "franckf")):
        return "Frankfurt (Oder)" if re.search(r"oder|viadr|a\.?\s*d\.?\s*o\b", fold(s)) else "Frankfurt"
    head = f.split()[0] if f.split() else ""
    for k, v in LATIN.items():                                        # "Halae Magdeburgicae" -> Halle
        if " " not in k and fold(k) in (head, re.sub(r"f(?=[aeiouy])|(?<=[aeiou])f", "s", head)):
            return v
    return first[:1].upper() + first[1:] if first else ""


# --------------------------------------------------------------------------- imprint events in the OCR

FMT = (r"(?:\b(?:in\s+)?(?:fol(?:io)?|4to|8vo|12mo|(?:gr|kl|Lex)\.?\s*-?\s*(?:[48S]|8vo|fol)|"
       r"(?<![\d.])(?:2|4|8|12|16|24|32)(?![\d]))\s*[.,°]+)")
PREP = (r"(?:bey|bei|ben|apud|ap\.|chez|by|verlegts?|druckts|gedruckt|in\s+Verlegung|zu\s+finden\s+(?:bey|bei)|"
        r"impensis|sumptibus|typis|in\s+Comm(?:ission)?\.?\s*(?:bey|bei)?)")
BACK_TOKEN = (r"(?:[EeB]ben?d(?:a[sſf]e?[l1]b[sſf]?t?|a[sſf]\.?|\.)?|[Ii]bid(?:em)?\.?|[Ii]b\.|[Dd]a[sſf]e[l1]b[sſf]t|"
              r"[Ee]od(?:em)?\.?|ap\.?\s*[ec](?:und|osd|and)\w*\.?|apud\s+[ec](?:und|osd|and)\w*\.?)")


def gazetteer(d: pd.DataFrame) -> list[str]:
    """Explicit printed places from pass B (as OCR'd, so variants are included), seen at least twice."""
    c = Counter(p.strip(" .,") for p in d.place if p and not is_back_place(p) and not is_back_pub(p))
    places = [p for p, n in c.items() if 3 <= len(p) <= 40 and re.match(r"[A-ZÄÖÜ]", p)
              and not re.search(r"\d", p)]
    return sorted(places, key=len, reverse=True)


def events_for(cat: str, place_rx: re.Pattern) -> list[dict]:
    """Imprint events of one catalogue, in order: line, kind (explicit/back), place, publisher (raw)."""
    idx, txt = catalogue(cat)
    text, starts = "", []
    for k, t in enumerate(txt):
        starts.append(len(text) + (1 if text else 0))
        text = joined(text, t) if text else t
    import bisect

    def line_at(pos: int) -> int:
        return idx[max(0, bisect.bisect_right(starts, pos) - 1)]

    ev = []
    rx = re.compile(rf"(?:{FMT}\s*(?:\([^)]{{0,30}}\)\s*)?(?:[àa]\s+|zu\s+|in\s+)?)(?P<place>{BACK_TOKEN}|{place_rx.pattern})"
                    rf"(?P<rest>[^\n]{{0,80}})")
    rx2 = re.compile(rf"(?P<place>{place_rx.pattern})\s*[,/]?\s*{PREP}\s+(?P<rest>[^\n]{{0,70}})")
    rx3 = re.compile(rf"(?<![\w.])(?P<place>[A-ZÄÖÜ][a-zäöüßſæ]{{3,}}\.?)\s*[,/]\s*{PREP}\s+(?P<rest>[^\n]{{0,70}})")
    seen = set()
    for r in (rx, rx2, rx3):
        for m in r.finditer(text):
            if m.start("place") in seen:
                continue
            seen.add(m.start("place"))
            place, rest = m.group("place"), m.group("rest")
            pub = publisher_from(rest if r is not rx2 else " bey " + rest)
            back_place = bool(re.fullmatch(BACK_TOKEN, place.strip())) and not re.match(r"ap", place.strip())
            back_pub_only = bool(re.match(r"ap\.?\s*[ec]|apud\s+[ec]", place.strip()))
            ev.append({"catalogue": cat, "line": line_at(m.start("place")), "pos": m.start("place"),
                       "place": "" if back_place or back_pub_only else place.strip(),
                       "place_back": back_place or back_pub_only,
                       "pub": "" if back_pub_only else pub,
                       "pub_back": back_pub_only or is_back_pub(pub)})
    ev.sort(key=lambda e: e["pos"])
    return ev


PUB_STOP = re.compile(r"[.:]\s*(?=$|\d|\[|\(|Mit\b|geh\b|cart|Subscr|Velin|Schreib|Druck|in\s+(?:fol|\d))|"
                      r"[.:]\s+(?=[A-ZÄÖÜ][a-zäöüßſ]{1,}['’]?s?(?![a-zäöüßſ]*[.:])\b)|;|/|\s+in\s+(?:fol|\d)|\s+\d|"
                      r",\s+(?=De[rsnm]|Da[sſ]|Ebend|Ibid)")


ABBREV = {"friedr", "christ", "christn", "wilh", "gottl", "gottfr", "heinr", "bernh", "andr", "ludw", "joach",
          "leop", "georg", "nicol", "matth", "jacob", "conr", "philipp", "sel"}


def publisher_from(rest: str) -> str:
    """Publisher after a place: skip the preposition, keep initials/abbreviations ("bei T. Göbhardt"), stop at
    the next entry, a price, a format statement or 60 characters."""
    m = re.match(rf"\s*[,/]?\s*(?:{PREP}\s+)?", rest)
    t = rest[m.end():] if m else rest
    if not t or re.match(r"\s*\d", t):
        return ""
    end = 50
    for stop in PUB_STOP.finditer(t):
        before = re.search(r"([A-Za-zÄÖÜäöüßſ]+)$", t[: stop.start()])
        w = before.group(1) if before else ""
        if stop.group(0)[:1] in ".:" and (len(w) <= 4 or w.lower() in ABBREV) and not stop.group(0).strip(".: ") \
                and re.match(r"[.:]\s+[A-ZÄÖÜ]", t[stop.start():]):
            continue   # "Joh. Balthasar", "M. G. Weidmann": an abbreviated first name, not the end
        end = stop.start()
        break
    return t[:end][:50].strip(" ,./:")


def resolve_record(r, ev: list[dict], lines: list[int]) -> dict:
    """Resolve place/publisher of one pass-B record from the events of its catalogue."""
    s, e = int(r.start_line), int(r.end_line)
    own = [x for x in ev if s <= x["line"] <= e]
    # start walking back from the record's own back-reference event, else from its first line
    k = ev.index(own[0]) if own else next((i for i, x in enumerate(ev) if x["line"] >= s), len(ev))
    out = {}
    place_is_pubref = is_back_pub(r.place) and not is_back_place(r.place)
    need_place = is_back_place(r.place) or place_is_pubref
    need_pub = is_back_pub(r.publisher) or place_is_pubref or (is_back_place(r.place) and not r.publisher)
    if need_place or is_back_pub(r.publisher):
        place, pub, ante = "", "", None
        for x in reversed(ev[:k]):
            if not place and x["place"] and not x["place_back"]:
                place, ante = x["place"], ante or x
            if need_pub and not pub and x["pub"] and not x["pub_back"]:
                pub = x["pub"]
            if (place or not need_place) and (pub or not need_pub):
                ante = ante or x
                break
        out["place_resolved"] = place if need_place else r.place
        out["publisher_resolved"] = pub if need_pub and pub else ("" if is_back_pub(r.publisher) else r.publisher)
        ok = (place or not need_place) and (pub or not (is_back_pub(r.publisher) or place_is_pubref))
        out["imprint_resolved_from"] = "catalogue_order" if ok else "unresolved"
        if ante is not None:
            out["imprint_antecedent_line"] = ante["line"]
            out["imprint_distance"] = s - ante["line"]
    else:
        out["place_resolved"], out["publisher_resolved"] = r.place, r.publisher
        out["imprint_resolved_from"] = "printed" if r.place else "none"
    return out


# --------------------------------------------------------------------------- target language (D28)

LANG_WORDS = {
    "lat": {"et", "de", "cum", "ex", "ad", "in", "libri", "liber", "opera", "omnia", "editio", "accedunt",
            "quae", "ac", "sive", "seu", "vita", "historia", "tomus", "pars", "commentarius", "adjecta"},
    "fre": {"le", "la", "les", "des", "du", "et", "par", "pour", "dans", "sur", "avec", "une", "nouvelle",
            "oeuvres", "histoire", "traduit", "traduction", "lettres", "en"},
    "eng": {"the", "of", "and", "with", "by", "in", "an", "to", "from", "translated", "history", "works"},
    "ita": {"il", "di", "della", "delle", "del", "e", "con", "per", "opere", "tradotto", "lettere", "storia"},
    "ger": {"der", "die", "das", "und", "des", "von", "mit", "aus", "für", "über", "ein", "eine", "nebst",
            "oder", "zur", "zum", "dem", "den", "uebersetzt", "übersetzt", "theil", "band"},
}
CODE = re.compile(r"^[a-z]{3}$")


def title_language(title: str) -> str:
    words = re.findall(r"[a-zäöüéèàç]+", fold(title))
    if len(words) < 2:
        return ""
    score = {k: sum(w in v for w in words) for k, v in LANG_WORDS.items()}
    best = max(score, key=score.get)
    tie = sorted(score.values())[-2] == score[best]
    return "" if score[best] == 0 or tie else best


def target_language(r) -> tuple[str, str]:
    t = str(r.target_language or "").strip().lower()
    if CODE.match(t):
        return t, "stated"
    tl = title_language(r.title_norm or r.title)
    return (tl, "title_language") if tl else ("ger", "default")


# --------------------------------------------------------------------------- main

def main() -> None:
    d = pass_b_frame()                       # original run + supplement runs
    d = d[d.certainty != "none_returned"].copy()
    for c in ("start_line", "end_line", "book_no"):     # some batches were written as floats ("1302.0")
        d[c] = d[c].str.replace(r"\.0$", "", regex=True)
    gaz = gazetteer(d)
    place_rx = re.compile("|".join(re.escape(p).replace(r"\ ", r"\s+") for p in gaz))
    rows, check = [], []
    for cat, g in d.groupby("catalogue", sort=True):
        ev = events_for(cat, place_rx)
        idx, _ = catalogue(cat)
        for r in g.itertuples():
            res = resolve_record(r, ev, idx)
            tl, tl_from = target_language(r)
            rows.append({"entry_id": r.entry_id, "book_no": r.book_no, "catalogue": cat,
                         "place": r.place, "publisher": r.publisher, **res,
                         "place_norm": place_norm(res.get("place_resolved", "")),
                         "target_language_final": tl, "target_language_from": tl_from})
            # extractor check: does an explicit event inside the record's lines carry the place pass B read?
            if r.place and not is_back_place(r.place) and not is_back_pub(r.place):
                inside = [x for x in ev if int(r.start_line) <= x["line"] <= int(r.end_line) + 1 and x["place"]]
                want = place_norm(r.place)
                check.append(any(place_norm(x["place"]) == want or fold(x["place"]) in fold(r.place)
                                 for x in inside))
    out = pd.DataFrame(rows)
    cols = ["entry_id", "book_no", "catalogue", "place", "publisher", "place_resolved", "publisher_resolved",
            "place_norm", "imprint_resolved_from", "imprint_antecedent_line", "imprint_distance",
            "target_language_final", "target_language_from"]
    out = out.reindex(columns=cols)
    for c in ("imprint_antecedent_line", "imprint_distance"):
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("Int64")
    out.to_csv(OUT, index=False, lineterminator="\n")
    report(out, check, len(gaz))
    print(out.imprint_resolved_from.value_counts().to_dict())


def report(out: pd.DataFrame, check: list[bool], n_gaz: int) -> None:
    br = out[out.imprint_resolved_from.isin(["catalogue_order", "unresolved"])]
    dist = pd.to_numeric(br.imprint_distance, errors="coerce")
    lines = [
        "# M2: imprint back-references and target language (`pipeline/mk_imprint.py`)",
        "",
        f"Records: {len(out)}. Gazetteer: {n_gaz} printed place forms (every explicit place pass B read).",
        "",
        f"**Extractor check** (records with an explicit printed place: does the rule-based extractor find that place"
        f" — same normalized place, or part of it — in the record's own lines?): {sum(check)} of {len(check)} ({sum(check) / max(1, len(check)):.1%}).",
        "",
        "## Resolution",
        "",
        "| imprint_resolved_from | records |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in out.imprint_resolved_from.value_counts().items()],
        "",
        f"Back-references: {len(br)}; distance to the antecedent imprint (lines): median {dist.median():.0f}, "
        f"90th percentile {dist.quantile(.9):.0f}; further than {FAR} lines: {(dist > FAR).sum()} (flag for review).",
        "",
        "## Target language (D28: stated → title language → ger)",
        "",
        "| from | records |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in out.target_language_from.value_counts().items()],
        "",
        "## Most frequent normalized places",
        "",
        "| place_norm | records |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in out.place_norm.replace("", "(none)").value_counts().head(25).items()],
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
