"""Persons of the translations (VARIABLES.md §B source author, §C translators and other agents): who is named in the
catalogue, in which role, with which authority record (GND), and what the GND says about them. $0, no model calls.

Two steps:

    uv run python -m pipeline.persons catalogue --corpus vd18      # K10plus → persons per record (runs anywhere)
    uv run python -m pipeline.persons gnd                          # GND facts per person (lobid.org; run locally)
    uv run python -m pipeline.persons gnd --check                  # one known record, parsed: see the fields first

**catalogue**: for each record with a paratext-set (`data/interim/tp_texts/<corpus>_sets.csv`; `--all` for every record
of the corpus) the K10plus record(s) are read over SRU (MARCXML, cached in `cache/k10plus/`), batched: VD18 by K10plus
PPN (`vd18_resolve.k10plus_ppns`; a VD18 PPN is not a K10plus PPN), VD17 by VD17 number (MARC 024; VD17 PPNs are not
K10plus PPNs either). Of a record's K10plus records (print and online reproduction) the one naming most persons is used.
Persons: MARC 100 (author) and 700 without `$t` (a 700 with `$t` is a work); name `$a`, dates `$d`, GND `$0 (DE-588)`,
relator `$4`, role label `$e`. Corporate bodies (110/710) are left out.

The translator: K10plus seldom codes `trl`; translators are mostly `oth` or `edt`. A record's translator is, in order
of evidence (`translator_how`), read in the title, statement of responsibility, edition statement and the
cataloguers' notes on the translator (`statement`):
  `coded`       a 700 coded `trl` or labelled Übersetzer
  `phrase`      a catalogued person whose surname follows a translation word within 200 characters ("übersetzt
                von", "aus dem Engl. übers. und hrsg. von", "traduit par", "germanice reddita"), not inside a
                bracketed attribution ("[Verf.: …]")
  `named`       a catalogued person (oth/edt/none) named in the responsibility part (245 `$c`, 250, notes; not the
                title, where names are authors or subjects), not right after "herausgegeben", "Vorrede", "Präses" …,
                in a record that says it is a translation
  `name_only`   a name right after a translation verb and "von / durch" ("übersetzt von M. Joh. Daniel Heyden"),
                with no catalogued person (no GND)
  `sole_other`  the record says the book is translated but names no one, and lists exactly one person besides the
                author(s), without a role: kept as a *candidate* only (role `translator_candidate`), not as the
                translator (a 2026-12-10 sample: right about 3 times in 8; the others were subjects and editors)
  `unnamed`     the statement says the book is translated but names no one, and no such person
  `no_statement` nothing in the statement about translation
Two variables (D67): `translator_identified` (yes / candidate / no: we know who translated, from any of the above,
cataloguers' research included) and `title_page_names` (does the title page *as printed* name the translator, as the
dissertation's `Nymity`: `yes` / `initials` (only initials, which the dissertation counts as anonymous) / `no` / `unclear`
(a candidate's name is printed, its role unknown) / `unknown` (no translation statement or no record)). Printed = 245
`$a $b $c` and 250 with square-bracketed text removed; 500 notes ("Übers. ermittelt") are never printed text. The
preface's own signature comes later (issue #66).
Dedicatees (`dte`, "Widmungsempfänger"), printers and publishers (`prt`, `pbl`, `bsl`) keep their own roles.

**gnd**: every GND number found is looked up at lobid.org (the hbz's GND service; JSON, batched 50 a request, single
fallback), raw answers cached in `cache/gnd/` (so new fields can be read later without fetching again). Fields kept:
preferred name, dates of birth and death (and years), places of birth, death and activity, gender, occupations,
titles of nobility, academic degrees, country codes, a short biographical note, the Wikidata link. lobid.org is not
reachable from the cloud sessions (network policy, 2026-12-10), hence a local run.

Outputs (data/interim/):
    persons_<corpus>.csv          one row per person × record × role
    persons_<corpus>_records.csv  one row per record: K10plus PPN used, statement of responsibility, translator_how
    persons_gnd.csv               one row per GND number
Logs: runs/<timestamp>_persons_<step>/ (summary.json).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from pipeline.llm import progress
from resolver import net
from resolver.k10plus import NS, sru

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
RUNS = ROOT / "runs"
GND_CACHE = Path(os.environ.get("TRANSPARATEXT_CACHE", ROOT / "cache")) / "gnd"
LOBID = "https://lobid.org/gnd"
BATCH_PPN, BATCH_VD17, BATCH_GND = 20, 10, 50
CHECK_GND = "118540238"   # Goethe: a full record, to see the fields

VERB = (r"(?:[üu]e?bers(?:e?t?z|\.)|übertr|verdeutsch|verteutsch|traduit|translat|versio|reddit|vertirt|vertiert|"
        r"teutsch\w*\s+gegeben|deutsch\w*\s+gegeben|sprach\w?\s+gebracht|latinitate\s+donat|übergesetzt)")
TRANSL = (r"(?:[üu]e?bers(?:e?t?z|\.)|übertr|verdeutsch|verteutsch|ins\s+(?:hoch)?(?:t|d)eutsche|in\s+das\s+(?:hoch)?(?:t|d)eutsche|"
          r"(?:aus|nach)\s+de[mn]\s+\w+(?:ischen|schen)|(?:aus|nach)\s+dem\s+\w{3,6}\.|umgearbeitet|"
          r"in\s+\w+(?:ischer|scher)\s+sprache?|in\s+die\s+(?:hoch)?[td]eutsche\s+sprach|idiomate\s+\w+|"
          r"mis(?:es?)?\s+en\s+fran[cç]|"
          r"deutsch\s+(?:heraus|herausgegeben|bearbeitet)|traduit|traduct|translat|vers[aiu]s?\b|versio|reddit|"
          r"germanice|in\s+linguam)")
ROLES = {"aut": "author", "trl": "translator", "dte": "dedicatee", "prt": "printer_publisher",
         "pbl": "printer_publisher", "bsl": "printer_publisher", "edt": "editor"}
LABEL_ROLES = [(r"übersetz", "trl"), (r"widmung", "dte"), (r"herausgeb", "edt"), (r"verleg|verlag", "pbl"),
               (r"druck", "prt"), (r"verfasser", "aut")]
PERSON_COLS = ["record_id", "k10plus_ppn", "role", "name", "dates", "born", "died", "gnd", "relator",
               "relator_label", "evidence"]
RECORD_COLS = ["record_id", "k10plus_ppn", "n_k10plus", "statement", "translator_how", "translators",
               "translator_identified", "title_page_names"]
GND_COLS = ["gnd", "name", "birth_date", "death_date", "birth_year", "death_year", "birth_place", "death_place",
            "places_of_activity", "gender", "occupations", "nobility", "academic_degree", "country", "info",
            "wikidata", "found", "fetched", "dates_ok"]


# ---------------------------------------------------------------- MARC → persons

def _subs(df: ET.Element) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for s in df.findall("m:subfield", NS):
        out.setdefault(s.get("code") or "", []).append((s.text or "").strip())
    return out


def years(dates: str) -> tuple[int | None, int | None]:
    """'1729-1796' → (1729, 1796); '-1760' → (None, 1760); '1700-' → (1700, None); 'ca. 1700-ca. 1760' works too."""
    if not dates:
        return None, None
    a, _, b = dates.partition("-")
    ya, yb = re.search(r"\d{3,4}", a), re.search(r"\d{3,4}", b)
    return (int(ya.group()) if ya else None), (int(yb.group()) if yb else None)


def _gnd(s: dict) -> str:
    for v in s.get("0", []):
        if v.startswith("(DE-588)"):
            return v[8:]
    return ""


def person(s: dict) -> dict:
    name = s.get("a", [""])[0]
    if s.get("b"):                       # numeration: "Friedrich II."
        name += " " + s["b"][0]
    if s.get("c"):                       # titles: "König von Preußen"
        name += ", " + s["c"][0]
    dates = s.get("d", [""])[0]
    born, died = years(dates)
    label = "; ".join(s.get("e", []))
    rel = (s.get("4") or [""])[0]
    if rel in ("", "oth"):
        for pat, code in LABEL_ROLES:
            if re.search(pat, label, re.IGNORECASE):
                rel = code if rel == "" or code in ("trl", "dte") else rel
                break
    return {"name": name.strip(" ,"), "dates": dates, "born": born, "died": died, "gnd": _gnd(s), "relator": rel,
            "relator_label": label}


def statement(rec: ET.Element) -> str:
    t, r = parts(rec)
    return t + (" / " + r if r else "")


def _join(xs: list[str]) -> str:
    return " ; ".join(x.strip() for x in xs if x.strip())


def parts(rec: ET.Element) -> tuple[str, str]:
    """(title part, responsibility part) of where a record says who did what: title and subtitle (245 `$a $b`: "… Aus dem Englischen übersetzt"), the
    statement of responsibility (`$c`), the edition statement (250: "aus dem Französischen übersezt, durch …") and
    cataloguers' notes on the translator (500: "Übersetzer ist evtl. …", "Übers. ermittelt: …")."""
    title, resp = [], []
    for df in rec.findall("m:datafield[@tag='245']", NS):
        s = _subs(df)
        title += s.get("a", []) + s.get("b", [])
        resp += s.get("c", [])
        break
    for df in rec.findall("m:datafield[@tag='250']", NS):
        resp += _subs(df).get("a", [])
    for df in rec.findall("m:datafield[@tag='500']", NS):
        resp += [a for a in _subs(df).get("a", []) if re.search(r"[üu]e?bers", a, re.IGNORECASE)]
    return _join(title), _join(resp)


def persons_of(rec: ET.Element) -> list[dict]:
    out = []
    for df in rec.findall("m:datafield", NS):
        tag = df.get("tag")
        s = _subs(df)
        if tag == "100" or (tag == "700" and "t" not in s):
            p = person(s)
            if tag == "100" and p["relator"] in ("", "oth"):
                p["relator"] = "aut"
            if p["name"]:
                out.append(p)
    return out


def _surname(name: str) -> str:
    return name.split(",")[0].strip()


def _all(sur: str, text: str) -> list[re.Match]:
    """Every place a surname stands in a text: also inflected ("durch Johann Langen", "Böhmen", Latin "a Thoma Draxo")
    and a double name by its first part ("Stolberg-Stolberg" → "Stolberg")."""
    for s in dict.fromkeys([sur, sur.split("-")[0], sur.split(" ")[-1]]):
        if len(s) > 2:
            ms = list(re.finditer(r"(?<!\w)" + re.escape(s) + r"(?:n|en|s|ens|o|um|i|ii|ius|ae)?(?!\w)", text, re.IGNORECASE))
            if ms:
                return ms
    return []


def _in(sur: str, text: str) -> re.Match | None:
    ms = _all(sur, text)
    return ms[0] if ms else None


def _attributed(text: str, pos: int) -> bool:
    """Is position `pos` inside a bracketed attribution without a translation word ("[Verf.: …]", "[Collin
    d'Harleville]")? Cataloguers bracket authors they identified; such a name is not the translator's."""
    a, b = text.rfind("[", 0, pos), text.find("]", pos)
    if a < 0 or b < 0 or "]" in text[a:pos]:
        return False
    if re.search(VERB + r"\w*\W*$", text[max(0, a - 30):a], re.IGNORECASE):   # "übersetzt [von X]": supplied translator
        return False
    return not re.search(VERB, text[a:b], re.IGNORECASE)


EDIT = (r"herausgegeben|hrsg|hg\.|vorrede|anhang|abhandlung|anmerkung|zusätz|zusaetz|schreiben|tractat|traktat|"
        r"präses|praeses|respond|beschrieben|verfasst|\bmit\b|\bnebst\b|\bsamt\b|\bdes\b")
AGENT = r"\b(?:von|vom|durch|by|par|per|a|ab)\W+(?:[\w.'-]+\W+){0,5}$"   # "übersetzt von [D. Johann Daniel] Tietz"


def _after_translation(before: str) -> bool:
    """Does the text before a name end in a translation phrase, rather than in an editor's or author's ("aus dem
    Engl. übers. und hrsg. von X": yes; "Aus dem Französischen. Herausgegeben von X": no)?"""
    tr = list(re.finditer(VERB + r"\w*|(?:aus|nach)\s+de[mn]\s+\w+(?:ischen|schen)", before, re.IGNORECASE))
    if not tr or not re.search(AGENT, before[-60:], re.IGNORECASE):
        return False
    ed = [m for m in re.finditer(EDIT, before, re.IGNORECASE) if m.start() > tr[-1].end()]
    if not ed:
        return True
    return bool(re.fullmatch(r"\W*(?:und|u\.|&|et)\W*", before[tr[-1].end():ed[0].start()], re.IGNORECASE))


def translators(ps: list[dict], text: str, resp: str | None = None) -> tuple[list[dict], str, list[dict]]:
    """(the record's translators, how they are known, candidates): see the module docstring for the order of
    evidence. `text` = title and responsibility (`statement`); `resp` = the responsibility part only (245 `$c`, 250,
    notes), where a bare name counts (a name in the title is mostly the author or the subject)."""
    resp = text if resp is None else resp
    coded = [p for p in ps if p["relator"] == "trl"]
    if coded:
        return coded, "coded", []
    cand = [p for p in ps if p["relator"] in ("oth", "edt", "")]
    phrase, named = [], []
    for p in cand:
        if any(not _attributed(text, m.start()) and _after_translation(text[max(0, m.start() - 200):m.start()])
               for m in _all(_surname(p["name"]), text)):
            phrase.append(p)
            continue
        m = _in(_surname(p["name"]), resp)
        if m and not _attributed(resp, m.start()):
            mt = _in(_surname(p["name"]), text)
            at = mt.start() if mt else 0
            if (not re.search(r"(?:" + EDIT + r")\W+(?:[\w.'-]+\W+){0,6}$", text[max(0, at - 80):at], re.IGNORECASE)
                    and not re.search(TRANSL, text[at:at + 150], re.IGNORECASE)):   # "von AUTHOR. Aus dem Französischen"
                named.append(p)
    if phrase:
        return phrase, "phrase", []
    if named and re.search(TRANSL, text, re.IGNORECASE):
        return named, "named", []
    m = re.search(VERB + r"\w*\.?\s+(?:[\w.]+\s+){0,4}?(?:von|durch|by|par)\s+"
                  r"((?:(?:[A-ZÄÖÜ][\w'.-]*\.?|von|van|de|du|zu|der)\s*){1,6})", text)
    if m and m.group(1).strip():
        nm = re.sub(r"(?:\s+(?:von|van|de|du|zu|der))+$", "", m.group(1).strip(" ,.")).strip(" ,.")
        if nm and nm[0].isupper() and not re.match(r"^(?:Dem|Der|Den|Einem|Einer|Herrn?|M\.|Mr\.)$", nm):
            return [{"name": nm, "dates": "", "born": None, "died": None, "gnd": "", "relator": "",
                     "relator_label": ""}], "name_only", []
    if re.search(TRANSL, text, re.IGNORECASE):
        if len(cand) == 1 and cand[0]["relator"] in ("oth", ""):   # a candidate only: right about 3 times in 8
            return [], "sole_other", cand                          # (2026-12-10 sample: subjects, editors)
        return [], "unnamed", []
    return [], "no_statement", []


def printed(rec: ET.Element) -> str:
    """The title page as the catalogue transcribes it: 245 `$a $b $c` and 250, without the cataloguers' square-bracketed
    additions ("[Übers.: …]", "[Johann Christoph Gottsched]"); 500 notes are not printed text."""
    out = []
    for df in rec.findall("m:datafield[@tag='245']", NS):
        s = _subs(df)
        out += s.get("a", []) + s.get("b", []) + s.get("c", [])
        break
    for df in rec.findall("m:datafield[@tag='250']", NS):
        out += _subs(df).get("a", [])
    return re.sub(r"\[[^\]]*\]?", " ", _join(out))


INITIALS = re.compile(r"(?:[A-ZÄÖÜ]\.?\s*,?\s*(?:v\.|von|de)?\s*){1,6}")


def title_page_names(trans: list[dict], how: str, cands: list[dict], text: str) -> str:
    """Does the title page as printed (`printed`) name the translator? (D67; see the module docstring.)"""
    if how in ("no_statement", "no_record"):
        return "unknown"
    for p in trans:
        nm = p["name"].strip(" ,.")
        if INITIALS.fullmatch(nm.replace(",", " ")):
            letters = re.sub(r"[^A-ZÄÖÜ]", "", nm)
            if letters and re.search(r"\W*".join(re.escape(c) for c in letters), text):
                return "initials"
            continue
        if _in(_surname(nm), text):
            return "yes"
    if any(_in(_surname(p["name"]), text) for p in cands):
        return "unclear"
    return "no"


def styled(name: str, resp: str) -> str:
    """How the statement styles a person: the words after the surname ("der Naturl. ordentl. Prof. zu Wittenberg")."""
    m = _in(_surname(name), resp)
    if not m:
        return ""
    rest = resp[m.end():m.end() + 200]
    rest = re.sub(r"^[\w.'-]*", "", rest)                 # the rest of the surname token
    return rest.strip(" ,.;")[:160]


def from_record(rec: ET.Element) -> dict:
    """Persons, translators and imprint of one K10plus MARC record (the prototype uses this too)."""
    ps = persons_of(rec)
    _, rp = parts(rec)
    resp = statement(rec)
    trans, how, cands = translators(ps, resp, rp)
    for p in trans:
        p["styled"] = styled(p["name"], resp)
    tids = {id(p) for p in trans}
    publisher, places, src, tgt = "", [], [], []
    for df in rec.findall("m:datafield", NS):
        tag, s = df.get("tag"), _subs(df)
        if tag == "264" and s.get("b") and not publisher:
            publisher = s["b"][0]
        elif tag == "751" and "pup" in s.get("4", []):
            places.append(s["a"][0])
        elif tag == "041":
            src += s.get("h", [])
            tgt += s.get("a", [])
    named = title_page_names(trans, how, cands, printed(rec))
    ident = "yes" if trans else "candidate" if cands else "no"
    return {"statement": resp, "persons": ps, "translators": trans, "translator_how": how, "candidates": cands,
            "translator_identified": ident, "title_page_names": named,
            "authors": [p for p in ps if p["relator"] == "aut" and id(p) not in tids],
            "others": [p for p in ps if p["relator"] != "aut" and id(p) not in tids],
            "publisher": publisher, "places": places, "src": src, "tgt": tgt}


HOW_LABEL = {
    "coded": "coded as translator in the catalogue",
    "phrase": "named after “übersetzt von” (or the like) in the statement of responsibility; the catalogue lists "
              "the person without the translator role",
    "named": "named in the statement of responsibility, without a translation word before the name; the catalogue "
             "lists the person without the translator role",
    "name_only": "named in the statement of responsibility only; not linked to an authority record yet",
    "sole_other": "the catalogue says the book is translated but names no one; the only other person in the "
                  "record (listed without a role) may be the translator — not assumed",
    "unnamed": "the statement of responsibility says the book is translated, without a name",
    "no_statement": "the catalogue's statement of responsibility says nothing about a translation",
}


def _ppn(rec: ET.Element) -> str:
    c = rec.find("m:controlfield[@tag='001']", NS)
    return c.text.strip() if c is not None and c.text else ""


def _vd17(rec: ET.Element) -> set[str]:
    out = set()
    for df in rec.findall("m:datafield[@tag='024']", NS):
        s = _subs(df)
        if "vd17" in s.get("2", []):
            for a in s.get("a", []):
                out.add(re.sub(r"^VD17\s*", "", a).strip())
    return out


def _records(xml: str) -> list[ET.Element]:
    return ET.fromstring(xml).findall(".//m:record", NS)


def best(recs: list[ET.Element]) -> ET.Element | None:
    """Of a work's K10plus records (print, online reproduction), the one naming most persons, then with a statement."""
    if not recs:
        return None
    return max(recs, key=lambda r: (len(persons_of(r)), bool(statement(r)), -len(_ppn(r))))


# ---------------------------------------------------------------- catalogue step

def _record_ids(corpus: str, every: bool) -> list[str]:
    if every:
        v = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, usecols=["record_id", "source"])
        return sorted(v[v.source == corpus.upper()].record_id)
    s = pd.read_csv(INTERIM / "tp_texts" / f"{corpus}_sets.csv", dtype=str, usecols=["record_id"])
    return sorted(s.record_id.unique())


def _fetch_vd18(ids: list[str], say) -> dict[str, list[ET.Element]]:
    res = pd.read_csv(INTERIM / "vd18_resolve.csv", dtype=str).set_index("record_id")
    want = {rid: str(res.at[rid, "k10plus_ppns"]).split() for rid in ids
            if rid in res.index and isinstance(res.at[rid, "k10plus_ppns"], str)}
    ppns = sorted({p for ps in want.values() for p in ps})
    got: dict[str, ET.Element] = {}
    t0 = time.time()
    for i in range(0, len(ppns), BATCH_PPN):
        chunk = ppns[i:i + BATCH_PPN]
        for rec in _records(sru(" or ".join(f"pica.ppn={p}" for p in chunk), len(chunk))):
            got[_ppn(rec)] = rec
        if (i // BATCH_PPN) % 10 == 0 or i + BATCH_PPN >= len(ppns):
            say(f"  K10plus records {progress(min(i + BATCH_PPN, len(ppns)), len(ppns), t0)}")
    return {rid: [got[p] for p in ps if p in got] for rid, ps in want.items()}


def _fetch_vd17(ids: list[str], say) -> dict[str, list[ET.Element]]:
    nums = {rid: rid.split(":", 1)[1] for rid in ids}           # vd17:1:049409Z → 1:049409Z
    by_num: dict[str, list[ET.Element]] = {}
    items = sorted(nums.values())
    t0 = time.time()

    def take(xml: str) -> None:
        for rec in _records(xml):
            for n in _vd17(rec):
                by_num.setdefault(n, []).append(rec)

    for i in range(0, len(items), BATCH_VD17):
        chunk = items[i:i + BATCH_VD17]
        take(sru(" or ".join(f'pica.all="{n}"' for n in chunk), 100))
        for n in chunk:                                         # a batch can be truncated: ask alone
            if n not in by_num:
                take(sru(f'pica.all="{n}"', 25))
        if (i // BATCH_VD17) % 10 == 0 or i + BATCH_VD17 >= len(items):
            say(f"  K10plus records {progress(min(i + BATCH_VD17, len(items)), len(items), t0)}")
    return {rid: by_num.get(n, []) for rid, n in nums.items()}


def catalogue(corpus: str, every: bool, say=print) -> dict:
    ids = _record_ids(corpus, every)
    say(f"persons, catalogue step: {corpus}, {len(ids)} records ({'all' if every else 'with a paratext-set'}); "
        f"$0 (no model calls)")
    recs = (_fetch_vd18 if corpus == "vd18" else _fetch_vd17)(ids, say)
    prow, rrow = [], []
    for rid in ids:
        cands = recs.get(rid, [])
        rec = best(cands)
        if rec is None:
            rrow.append({"record_id": rid, "k10plus_ppn": "", "n_k10plus": 0, "statement": "",
                         "translator_how": "no_record", "translators": "", "translator_identified": "no",
                         "title_page_names": "unknown"})
            continue
        d = from_record(rec)
        ppn = _ppn(rec)
        for role, ps in (("author", d["authors"]), ("translator", d["translators"])):
            for p in ps:
                prow.append({"record_id": rid, "k10plus_ppn": ppn, "role": role, **_row(p),
                             "evidence": d["translator_how"] if role == "translator" else "catalogue"})
        cid = {id(p) for p in d["candidates"]}
        for p in d["others"]:
            role = "translator_candidate" if id(p) in cid else ROLES.get(p["relator"], "other")
            prow.append({"record_id": rid, "k10plus_ppn": ppn, "role": role, **_row(p),
                         "evidence": "sole_other" if id(p) in cid else "catalogue"})
        rrow.append({"record_id": rid, "k10plus_ppn": ppn, "n_k10plus": len(cands), "statement": d["statement"],
                     "translator_how": d["translator_how"],
                     "translators": " | ".join(p["name"] for p in d["translators"]),
                     "translator_identified": d["translator_identified"], "title_page_names": d["title_page_names"]})
    P = pd.DataFrame(prow, columns=PERSON_COLS)
    R = pd.DataFrame(rrow, columns=RECORD_COLS)
    P.to_csv(INTERIM / f"persons_{corpus}.csv", index=False)
    R.to_csv(INTERIM / f"persons_{corpus}_records.csv", index=False)
    how = R.translator_how.value_counts().to_dict()
    gnd = P[P.gnd.fillna("") != ""]
    summary = {"step": "catalogue", "corpus": corpus, "records": len(ids), "with_k10plus": int((R.n_k10plus > 0).sum()),
               "persons_rows": len(P), "roles": P.role.value_counts().to_dict(), "translator_how": how,
               "translators_with_gnd": int(((P.role == "translator") & (P.gnd.fillna("") != "")).sum()),
               "distinct_gnd": int(gnd.gnd.nunique()), "cost_usd": 0}
    say(f"  {summary['with_k10plus']}/{len(ids)} records found in K10plus; {len(P)} person rows; "
        f"{summary['distinct_gnd']} distinct GND numbers")
    say(f"  translator evidence: {how}")
    summary["translator_identified"] = R.translator_identified.value_counts().to_dict()
    summary["title_page_names"] = R.title_page_names.value_counts().to_dict()
    say(f"  identified: {summary['translator_identified']}; title page names: {summary['title_page_names']}")
    return summary


def _row(p: dict) -> dict:
    return {k: p.get(k, "") if p.get(k) is not None else "" for k in
            ("name", "dates", "born", "died", "gnd", "relator", "relator_label")}


# ---------------------------------------------------------------- GND step

def _labels(v) -> list[str]:
    """lobid values come as strings, or as objects with a label; lists or single."""
    if v is None:
        return []
    if not isinstance(v, list):
        v = [v]
    out = []
    for x in v:
        if isinstance(x, dict):
            lab = x.get("label") or x.get("preferredName") or ""
            if lab:
                out.append(str(lab))
        elif x not in (None, ""):
            out.append(str(x))
    return out


def _year(d: str) -> int | None:
    """The year of a GND date: "1753-11-03" → 1753, "[157X]" → 1570 (decade), "-0525" → -525 (before Christ)."""
    m = re.search(r"(?<![\dX])(-?)(\d{3,4}|\d{2,3}X)(?![\dX])", (d or "").strip("[]"))
    if not m:
        return None
    return int(m.group(1) + m.group(2).replace("X", "0"))


def plausible_life(born: int | None, died: int | None) -> bool:
    """False for dates that cannot both be right (born after death, a life over 105 years): errors in the GND
    itself (2026-12-11: Lindemayr 1723–"1983", Ancher "1810"–1788); such years are not used for ages."""
    return born is None or died is None or 0 <= died - born <= 105


def years_of(G: pd.DataFrame) -> pd.DataFrame:
    """Birth and death years from the GND date strings, and whether they can both be right (`dates_ok`)."""
    G = G.copy()
    G["birth_year"] = G.birth_date.fillna("").astype(str).map(_year).astype("Int64")
    G["death_year"] = G.death_date.fillna("").astype(str).map(_year).astype("Int64")
    G["dates_ok"] = [plausible_life(None if pd.isna(b) else int(b), None if pd.isna(d) else int(d))
                     for b, d in zip(G.birth_year, G.death_year, strict=True)]
    return G


def gnd_row(j: dict) -> dict:
    """The fields kept from one lobid GND record (JSON)."""
    first = lambda k: (_labels(j.get(k)) or [""])[0]
    nob = []
    for k, v in j.items():
        if "nobility" in k.lower():
            nob += _labels(v)
    wd = [x.get("id", "") if isinstance(x, dict) else str(x) for x in j.get("sameAs", []) or []]
    wd = [w for w in wd if "wikidata.org" in w]
    bd, dd = first("dateOfBirth"), first("dateOfDeath")
    return {"gnd": str(j.get("gndIdentifier", "")), "name": str(j.get("preferredName", "")),
            "birth_date": bd, "death_date": dd, "birth_year": _year(bd), "death_year": _year(dd),
            "birth_place": first("placeOfBirth"), "death_place": first("placeOfDeath"),
            "places_of_activity": " | ".join(_labels(j.get("placeOfActivity"))),
            "gender": first("gender"), "occupations": " | ".join(_labels(j.get("professionOrOccupation"))),
            "nobility": " | ".join(nob), "academic_degree": " | ".join(_labels(j.get("academicDegree"))),
            "country": " | ".join(_labels(j.get("geographicAreaCode"))),
            "info": " ".join(_labels(j.get("biographicalOrHistoricalInformation")))[:300],
            "wikidata": wd[0] if wd else "", "found": True}


def _cache(gid: str) -> Path:
    return GND_CACHE / f"{gid}.json"


def _one(gid: str) -> dict | None:
    t = net.get_text(f"{LOBID}/{quote(gid)}.json", _cache(gid))
    return json.loads(t) if t else None


def _batch(ids: list[str]) -> dict[str, dict]:
    q = " OR ".join(f'gndIdentifier:"{g}"' for g in ids)
    r = net.fetch(f"{LOBID}/search", params={"q": q, "format": "json", "size": str(len(ids))})
    out = {}
    if r is None:
        return out
    try:
        members = r.json().get("member", [])
    except ValueError:
        return out
    for m in members:
        gid = str(m.get("gndIdentifier", ""))
        if gid in ids:
            net.write_cached(_cache(gid), json.dumps(m, ensure_ascii=False))
            out[gid] = m
    return out


def gnd(check: bool = False, say=print) -> dict:
    if check:
        j = _one(CHECK_GND)
        if j is None:
            say(f"lobid.org gave nothing for {CHECK_GND}: is lobid.org reachable from here?")
            sys.exit(1)
        say("fields in the lobid record: " + ", ".join(sorted(j)))
        for k, v in gnd_row(j).items():
            say(f"  {k:20} {v}")
        return {"step": "gnd_check", "cost_usd": 0}
    ids: set[str] = set()
    used = []
    for f in sorted(INTERIM.glob("persons_*.csv")):
        if f.name.endswith("_records.csv") or f.name == "persons_gnd.csv":
            continue
        used.append(f.name)
        ids |= set(pd.read_csv(f, dtype=str).gnd.dropna())
    ids = sorted(i for i in ids if i)
    say(f"persons, GND step: {len(ids)} GND numbers from {', '.join(used)}"
        f"; $0 (no model calls)")
    todo = [g for g in ids if net.read_cached(_cache(g)) is None]
    say(f"  {len(ids) - len(todo)} already cached, {len(todo)} to fetch")
    t0 = time.time()
    batch_ok = True
    for i in range(0, len(todo), BATCH_GND):
        chunk = todo[i:i + BATCH_GND]
        got = _batch(chunk) if batch_ok else {}
        if batch_ok and not got and chunk:
            batch_ok = False
            say("  lobid search answered nothing for a batch: asking one by one from here on")
        for g in chunk:
            if g not in got:
                try:
                    _one(g)
                except net.Busy as e:
                    say(f"  busy, left for the next run: {e}")
        say(f"  GND {progress(min(i + BATCH_GND, len(todo)), len(todo), t0)}")
    rows, today = [], datetime.now(UTC).date().isoformat()
    for g in ids:
        t = net.read_cached(_cache(g))
        if t is None:
            continue
        if t == "\0404":
            rows.append({"gnd": g, "found": False, "fetched": today})
            continue
        rows.append({**gnd_row(json.loads(t)), "gnd": g, "fetched": today})
    G = years_of(pd.DataFrame(rows, columns=GND_COLS))
    G.to_csv(INTERIM / "persons_gnd.csv", index=False)
    summary = {"step": "gnd", "gnd_ids": len(ids), "rows": len(G), "found": int(G.found.fillna(False).sum()),
               "with_birth_year": int(G.birth_year.notna().sum()), "with_gender": int((~G.gender.fillna("").isin(["", "Unbekannt"])).sum()),
               "with_birth_place": int((G.birth_place.fillna("") != "").sum()),
               "with_occupation": int((G.occupations.fillna("") != "").sum()), "cost_usd": 0}
    say(f"  {summary['found']}/{len(ids)} found; birth year {summary['with_birth_year']}, gender "
        f"{summary['with_gender']}, birthplace {summary['with_birth_place']}, occupation {summary['with_occupation']}")
    return summary


# ---------------------------------------------------------------- run

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="step", required=True)
    c = sub.add_parser("catalogue")
    c.add_argument("--corpus", choices=["vd18", "vd17"], required=True)
    c.add_argument("--all", action="store_true", help="every record of the corpus, not only those with a set")
    g = sub.add_parser("gnd")
    g.add_argument("--check", action="store_true", help="fetch one known record and show the parsed fields")
    a = ap.parse_args()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run = RUNS / f"{stamp}_persons_{a.step}"
    lines: list[str] = []

    def say(msg: str) -> None:
        print(msg, flush=True)
        lines.append(msg)

    net.set_logger(say)
    t0 = time.time()
    s = catalogue(a.corpus, a.all, say) if a.step == "catalogue" else gnd(a.check, say)
    if a.step == "gnd" and a.check:
        return
    s["seconds"] = round(time.time() - t0)
    run.mkdir(parents=True, exist_ok=True)
    (run / "summary.json").write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (run / "log.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say(f"→ {run.relative_to(ROOT)}")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
