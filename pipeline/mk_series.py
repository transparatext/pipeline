"""M2 series records (D31): tag the Messkatalog records that belong to a translation series, and harvest the
series' volume records from K10plus.

    uv run python -m pipeline.mk_series              # tag MK records (no network)
    uv run python -m pipeline.mk_series --harvest    # + K10plus volume records (≈ 100 SRU requests, cached)

Series list: `SERIES` below, from `reports/mk_series.md` (types approved provisionally, D31 addendum; the Latin
series are in scope). Type A = author-work series (a work fills several Bändchen), B = one number one work,
C = anthology volumes.

1. **Tags.** A record belongs to a series when its entry text (OCR, folded: ſ→s, umlauts → base letters) matches
   the series' pattern. A **batch announcement** is a record whose title is little more than the series title
   ("Römische Prosaiker in neuen Uebersetzungen. 18 bis 68 Bdchen") — it names no work. Batch announcements
   become series records only: `pipeline.mk_dedupe` never pairs them with anything, and records of different
   series are never merged (D31).
2. **Harvest.** For every series: K10plus SRU `pica.ser=<series title>` (variants), all result pages; per volume
   record: PPN, title, author (100), translators and other contributors (700 with role), series numbering
   (490/830 $v), year, place, publisher, languages (041 $a/$h), digitized links (856). Only volumes printed by
   1860 (later reprints dropped). These are a ready-made list of translations for the copy funnel (resolve →
   survey → detect), like the VD records.

Outputs: data/interim/mk_series_tags_v1.csv (rec_id → series_id, batch), data/interim/series_volumes_v1.csv
(harvest), reports/mk_series_records.md.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from pipeline.mk_dedupe import fold, load, stems
from resolver import net
from resolver.k10plus import CACHE, NS, SRU, _sub

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
OUT_TAGS = ROOT / "data/interim/mk_series_tags_v1.csv"
OUT_VOL = ROOT / "data/interim/series_volumes_v1.csv"
REPORT = ROOT / "reports/mk_series_records.md"
PAGE = 100
LAST_YEAR = 1860

U = r"u(?:e|)ber[sf]e[a-z]{1,3}ungen"        # Uebersetzungen and its OCR forms (Uebersegungen, Uebersehungen)
# id, name, type, MK pattern (on folded text), K10plus series titles (pica.ser), earliest year[, last year]
SERIES = [
    ("roem_prosaiker_metzler", "Römische Prosaiker in neuen Uebersetzungen (Stuttgart, Metzler)", "A",
     r"(?<!der )(?:rom(?:i[sf]che[n]?|\.)\s+pro[sf]aiker|pro[sf]aiker,\s+rom(?:i[sf]che|\.)),?\s+in\s+neuen", ["Römische Prosaiker in neuen Übersetzungen",
                                                          "Römische Prosaiker in neuen Uebersetzungen"], 1826),
    ("griech_prosaiker_metzler", "Griechische Prosaiker in neuen Uebersetzungen (Stuttgart, Metzler)", "A",
     r"(?<!der )(?:griech(?:i[sf]che[n]?|\.)\s+pro[sf]aiker|pro[sf]aiker,\s+griech(?:i[sf]che|\.)),?\s+in\s+neuen", ["Griechische Prosaiker in neuen Übersetzungen",
                                                        "Griechische Prosaiker in neuen Uebersetzungen"], 1826),
    # review F1 (2026-11-30): Metzler's verse series, merged into one 113-record "work" before D42
    ("griech_dichter_metzler", "Griechische Dichter in neuen metrischen Uebersetzungen (Stuttgart, Metzler)", "A",
     r"griech(?:i[sf]che[n]?|\.)?,?\s+(?:dichter,?\s+)?in\s+neuen\s+metri[sf]chen",
     ["Griechische Dichter in neuen metrischen Übersetzungen", "Griechische Dichter in neuen metrischen Uebersetzungen"],
     1826),
    ("roem_dichter_metzler", "Römische Dichter in neuen metrischen Uebersetzungen (Stuttgart, Metzler)", "A",
     r"rom(?:i[sf]che[n]?|\.)?,?\s+(?:dichter,?\s+)?in\s+neuen\s+metri[sf]chen",
     ["Römische Dichter in neuen metrischen Übersetzungen", "Römische Dichter in neuen metrischen Uebersetzungen"],
     1826),
    ("roem_prosaiker_hermann", "Sammlung der neuesten Uebersetzungen der römischen Prosaiker (Frankfurt, Hermann)",
     "A", rf"neue[sf]ten\s+{U}\s+der\s+rom(?:i[sf]chen|\.)\s+pro[sf]",
     ["Sammlung der neuesten Übersetzungen der römischen Prosaiker",
      "Sammlung der neuesten Uebersetzungen der römischen Prosaiker"], 1780),
    ("griech_prosaiker_hermann", "Sammlung der neuesten Uebersetzungen der griechischen prosaischen Schriftsteller "
     "(Frankfurt, Hermann)", "A", rf"neue[sf]ten\s+{U}\s+der\s+griech(?:i[sf]chen|\.)\s+pro[sf]",
     ["Sammlung der neuesten Übersetzungen der griechischen prosaischen Schriftsteller",
      "Sammlung der neuesten Uebersetzungen der griechischen prosaischen Schriftsteller"], 1780),
    ("uebersetzungsbibliothek_prenzlau", "Uebersetzungsbibliothek der griechischen und römischen Klassiker "
     "(Prenzlau)", "A", r"u(?:e|)ber[sf]e[a-z]{1,3}ungs-?\s*bibliothek\s+der\s+griech",
     ["Übersetzungsbibliothek der griechischen und römischen Klassiker"], 1826),
    ("neueste_sammlung_hoffmann", "Neueste Sammlung ausgewählter griechischer und römischer Classiker, verdeutscht "
     "(Stuttgart, Hoffmann)", "A", r"neue[sf]te\s+sammlung\s+ausgew[a]?hlter\s+griech",
     ["Neueste Sammlung ausgewählter griechischer und römischer Classiker"], 1854),
    ("classiker_alterthums", "Classiker des Alterthums (Stuttgart)", "A", r"cla[sf]{2}iker\s+des\s+alterth",
     ["Classiker des Alterthums"], 1854),
    ("taschenbibliothek_auslaendische", "Taschenbibliothek der ausländischen Klassiker (Zwickau, Schumann)", "A",
     r"ta[sf]chenbibliothek\W*der\s+ausl[a]?ndi[sf]chen", ["Taschenbibliothek der ausländischen Klassiker"], 1821),
    ("klassisches_theater_auslandes", "Klassisches Theater des Auslandes (Gotha)", "A",
     r"kla[sf]{2}i[sf]ches\s+theater\s+des\s+ausl", ["Klassisches Theater des Auslandes"], 1825),
    ("buehnen_repertoir_auslandes", "Bühnen-Repertoir des Auslandes (Berlin)", "B",
     r"buhnen\s*-?\s*repertoi?r(?:\s+des\s+ausl|\s+frankreichs)", ["Bühnen-Repertoir des Auslandes"], 1835),
    ("neue_bibliothek_reisebeschreibungen", "Neue Bibliothek der wichtigsten Reisebeschreibungen (Weimar)", "B",
     r"(?:neue\s+bibliothek|bibliothek,\s+neue,)\s+der\s+wichtig[sf]ten\s+rei[sf]ebe", ["Neue Bibliothek der wichtigsten Reisebeschreibungen"],
     1814),
    ("reisen_orient_paulus", "Sammlung der merkwürdigsten Reisen in den Orient (Jena, Paulus)", "B",
     r"merkwurdig[sf]ten\s+rei[sf]en\s+in\s+den\s+orient", ["Sammlung der merkwürdigsten Reisen in den Orient"], 1792),
    ("theater_der_auslaender", "Theater der Ausländer (Gotha, Reichard)", "C", r"theater\s+der\s+ausl[a]?nder",
     ["Theater der Ausländer"], 1778),
    ("bibliothek_alten_aerzte", "Bibliothek der alten Aerzte in Uebersetzungen und Auszügen (Leipzig, Gruner)", "C",
     r"bibliothek\s+der\s+alten\s+a(?:e|)rzte", ["Bibliothek der alten Aerzte"], 1779),
    # two different series of one name (David, 2026-11-30: split): Augusti's first, its title is more specific
    ("bibliothek_kirchenvaeter_augusti", "Bibliothek der Kirchenväter, oder vollständige Uebersetzung sämmtlicher "
     "Schriften der Kirchenväter (Leipzig, Augusti, 1820s–30s)", "A",
     r"bibliothek der kirchenv[a]?(?:e|)ter\W*(?:oder\s+)?vollst", ["Bibliothek der Kirchenväter"], 1820, 1860),
    ("bibliothek_kirchenvaeter_roessler", "Bibliothek der Kirchenväter in Uebersetzungen und Auszügen (Leipzig, "
     "Rößler, 1776–86)", "C", r"bibliothek\s+der\s+kirchenv[a]?(?:e|)ter", ["Bibliothek der Kirchenväter"], 1776, 1800),
    ("werke_kirchenvaeter_kempten", "Sämmtliche Werke der Kirchenväter, aus dem Urtexte in das Teutsche übersetzt "
     "(Kempten, Kösel, 1830–54)", "A", r"(?:werke,?\s+(?:sammtliche,?\s+)?der\s+kirchenv|sammtliche\s+werke\s+der\s+"
     r"kirchenv)", ["Sämmtliche Werke der Kirchenväter"], 1830, 1860),
    ("belletristisches_lese_cabinet", "Belletristisches Lese-Cabinet der besten und interessantesten Romane aller "
     "Nationen in getreuen Uebersetzungen (1840s)", "B",
     r"(?:lese\s*-?\s*cabinet,?\s+(?:neues,?\s+|neuestes,?\s+)?belletri|belletri[sf]ti[sf]ches\s+lese\s*-?\s*cabinet)",
     ["Belletristisches Lese-Cabinet"], 1840),
    ("magazin_reisebeschreibungen", "Magazin von merkwürdigen neuen Reisebeschreibungen (Berlin, Voß, 1790–1839)",
     "B", r"magazin\s+von\s+merkwurdigen\s+neuen\s+rei[sf]ebe", ["Magazin von merkwürdigen neuen Reisebeschreibungen"],
     1790),
    ("bibliothek_neuesten_reisebeschreibungen", "Bibliothek der neuesten und wichtigsten Reisebeschreibungen "
     "(Weimar, 1800–1814)", "B", r"bibliothek\s+der\s+neue[sf]ten\s+und\s+wichtig[sf]ten\s+rei[sf]e",
     ["Bibliothek der neuesten und wichtigsten Reisebeschreibungen"], 1799),
    ("sammlung_neuer_reisebeschreibungen", "Sammlung neuer Reisebeschreibungen aus fremden Sprachen", "B",
     r"sammlung\s+neuer\s+rei[sf]ebe[sf]chreibungen\s+aus\s+fremden", ["Sammlung neuer Reisebeschreibungen"], 1780),
    ("belletristisches_ausland", "Belletristisches Ausland (Stuttgart, Franckh)", "B",
     r"belletri[sf]ti[sf]ches\s+ausland", ["Belletristisches Ausland"], 1843),
    ("collectio_selecta_patrum", "Collectio selecta SS. Ecclesiae Patrum (Paris, Caillau)", "A",
     r"collectio\s+selecta\s+(?:ss\.?\s*|sanctorum\s+)?eccle[sf]iae\s+patrum",
     ["Collectio selecta SS. Ecclesiae patrum"], 1829),
    ("corpus_byzantinae", "Corpus scriptorum historiae Byzantinae (Bonn, Weber)", "A",
     r"corpus\s+[sf]criptorum\s+hi[sf]toriae\s+byzantin", ["Corpus scriptorum historiae Byzantinae"], 1828),
]
SER_RX = [(sid, re.compile(rx)) for sid, _, _, rx, *_ in SERIES]
TYPE = {sid: typ for sid, _, typ, *_ in SERIES}
SER_STEMS = {sid: stems(name.split("(")[0]) for sid, name, *_ in SERIES}
GENERIC = stems("neuen neueste Uebersetzungen Uebersegungen Verdeutschungen verdeutscht Bändchen Bdchen Baendchen Band "
                "Bände Theil Theile Lieferung Lieferungen Heft Hefte Abtheilung Sammlung Ausgabe herausgegeben "
                "Aufsicht Professoren Herren")


def plain(s: str) -> str:
    """fold() + spaces normalized: the OCR's ſ, umlauts and line breaks out of the way."""
    return re.sub(r"\s+", " ", fold(s))


def tag(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for r in d.itertuples(index=False):
        txt = plain(" ".join((r.t, r.entry_text)))
        for sid, rx in SER_RX:
            if rx.search(txt):
                st = r.stems
                ser = SER_STEMS[sid]
                extra = st - ser - GENERIC
                # a batch announcement names no work: (almost) nothing besides the series title, or most of the
                # series title with descriptive additions ("hrsg. v. Tafel, Osiander u. Schwab") and no author.
                # Type C volumes are the unit themselves (D23 §4), so they stay pairable.
                batch = (TYPE[sid] in ("A", "B") and bool(st) and not r.akey
                         and (len(extra) <= 1 or len(st & ser) / max(len(ser), 1) >= 0.6))
                rows.append({"rec_id": r.rec_id, "catalogue": r.catalogue, "series_id": sid, "batch": batch,
                             "title": r.t[:140], "author_key": r.akey, "translator_key": r.tkey})
                break
    return pd.DataFrame(rows, columns=["rec_id", "catalogue", "series_id", "batch", "title", "author_key",
                                       "translator_key"])


# ----------------------------------------------------------------------------- K10plus harvest

def sru_page(query: str, start: int) -> str:
    url = (f"{SRU}?version=1.1&operation=searchRetrieve&recordSchema=marcxml&maximumRecords={PAGE}"
           f"&startRecord={start}&query={quote(query)}")
    text = net.get_text(url, CACHE / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".xml"))
    return text or ""


def parse_volumes(xml: str) -> tuple[list[dict], int]:
    root = ET.fromstring(xml)
    n = root.find("{http://www.loc.gov/zing/srw/}numberOfRecords")
    total = int(n.text) if n is not None and n.text else 0
    out = []
    for rec in root.iter("{http://www.loc.gov/MARC21/slim}record"):
        cf = {c.get("tag"): c.text or "" for c in rec.findall("m:controlfield", NS)}
        d = {"ppn": cf.get("001", ""), "title": "", "resp": "", "author": "", "contributors": [], "series": [],
             "year": "", "place": "", "publisher": "", "lang": "", "orig_lang": "", "links": []}
        for df in rec.findall("m:datafield", NS):
            tag_ = df.get("tag")
            if tag_ == "245":
                d["title"] = " ".join(_sub(df, "a") + _sub(df, "b") + _sub(df, "n") + _sub(df, "p")).strip()
                d["resp"] = " ".join(_sub(df, "c"))
            elif tag_ == "100":
                d["author"] = d["author"] or (_sub(df, "a") or [""])[0]
            elif tag_ == "700":
                role = " ".join(_sub(df, "e") + _sub(df, "4"))
                d["contributors"].append(f"{(_sub(df, 'a') or [''])[0]} [{role}]" if role else (_sub(df, "a") or [""])[0])
            elif tag_ in ("490", "830"):
                d["series"].append(" ; ".join(_sub(df, "a") + _sub(df, "v")))
            elif tag_ == "264":
                d["place"] = d["place"] or "; ".join(_sub(df, "a"))
                d["publisher"] = d["publisher"] or "; ".join(_sub(df, "b"))
                d["year"] = d["year"] or "; ".join(_sub(df, "c"))
            elif tag_ == "041":
                d["lang"] = d["lang"] or " ".join(_sub(df, "a"))
                d["orig_lang"] = d["orig_lang"] or " ".join(_sub(df, "h"))
            elif tag_ == "856":
                d["links"] += _sub(df, "u")
        if not d["year"]:
            d["year"] = cf.get("008", "")[7:11]
        out.append(d)
    return out, total


def harvest() -> pd.DataFrame:
    rows = []
    for sid, name, typ, _, sers, first, *rest in SERIES:
        last = rest[0] if rest else LAST_YEAR
        q = " or ".join(f'pica.ser="{s}"' for s in sers)
        start, total, got = 1, None, []
        while total is None or start <= total:
            xml = sru_page(q, start)
            if not xml:
                break
            recs, total = parse_volumes(xml)
            got += recs
            if not recs:
                break
            start += PAGE
        for d in got:
            y = re.search(r"1[5-9]\d\d", d["year"])
            year = int(y.group(0)) if y else None
            rows.append({"series_id": sid, "series_type": typ, "ppn": d["ppn"], "title": d["title"][:200],
                         "resp": d["resp"][:200], "author": d["author"], "contributors": " | ".join(d["contributors"]),
                         "series_statement": " || ".join(d["series"])[:200], "year": year or "",
                         "place": d["place"], "publisher": d["publisher"], "lang": d["lang"],
                         "orig_lang": d["orig_lang"], "links": " ".join(d["links"])[:500],
                         "in_period": bool(year and year <= LAST_YEAR),
                         "in_series_years": bool(year and first - 1 <= year <= last),
                         # the record's own series statement names this series (pica.ser matches words, so
                         # "Neue Bibliothek der wichtigsten Reisebeschreibungen" also answers another series' query)
                         "statement_match": any(plain(x)[:22] in plain(" || ".join(d["series"]) + " " + d["title"])
                                                for x in sers)})
        print(f"{sid}: {len(got)} records", flush=True)
    v = pd.DataFrame(rows).drop_duplicates(["series_id", "ppn"])
    return v


def md(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    return "\n".join(lines + ["| " + " | ".join(str(x) for x in r) + " |" for r in df.itertuples(index=False)])


def report(T: pd.DataFrame, V: pd.DataFrame | None) -> None:
    meta = pd.DataFrame([(sid, name, typ) for sid, name, typ, *_ in SERIES], columns=["series_id", "series", "type"])
    g = T.groupby("series_id").agg(mk_records=("rec_id", "size"), batch=("batch", "sum"),
                                   first=("catalogue", "min"), last=("catalogue", "max")).reset_index()
    tab = meta.merge(g, on="series_id", how="left").fillna({"mk_records": 0, "batch": 0})
    if V is not None and len(V):
        vv = V[V.in_period & V.in_series_years & V.statement_match].groupby("series_id").agg(k10_volumes=("ppn", "size"),
                                                     with_link=("links", lambda s: (s.fillna("") != "").sum()),
                                                     translators=("contributors", lambda s: s.str.contains(
                                                         r"Übers|Uebers|trl|translator", regex=True, na=False).sum()))
        tab = tab.merge(vv.reset_index(), on="series_id", how="left")
    for c in ("mk_records", "batch", "k10_volumes", "with_link", "translators"):
        if c in tab:
            tab[c] = pd.to_numeric(tab[c], errors="coerce").fillna(0).astype(int)
    tab = tab.astype(object).where(tab.notna(), "")
    lines = ["# Series records (D31; `pipeline/mk_series.py`)", "",
             f"MK records tagged with a series: **{len(T)}**, of which batch announcements (no work named): "
             f"**{int(T.batch.sum())}** — these are series records only and are never paired by the dedupe.", "",
             md(tab), "",
             "Corpus scriptorum historiae Byzantinae: the harvest also finds volumes of the older Paris corpus (1640s–1740s)"
             " under the same series title; the Bonn volumes are those from 1828.", "",
             "Added 2026-11-30 (David): the Belletristisches Lese-Cabinet, three travel series and the Kempten"
             " Kirchenväter; the two \"Bibliothek der Kirchenväter\" are split (Augusti by title wording and years;"
             " Rößler 1776–1800). Still a candidate: Taschenbibliothek der neuesten classischen Literatur.", "",
             "`k10_volumes`: K10plus records found by series title, printed by 1860; `with_link`: with a digitized "
             "copy link (856); `translators`: with a contributor whose role is translator. Counts depend on how "
             "libraries catalogued the series statement (490/830); missing series titles in K10plus mean the "
             "volumes are catalogued under other forms — see `reports/mk_series.md`.", ""]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--harvest", action="store_true")
    a = ap.parse_args()
    d = load()
    T = tag(d)
    T.to_csv(OUT_TAGS, index=False, lineterminator="\n")
    print(f"{len(T)} MK records in a series; batch: {int(T.batch.sum())};", T.series_id.value_counts().to_dict())
    V = None
    if a.harvest:
        V = harvest()
        V.to_csv(OUT_VOL, index=False, lineterminator="\n")
        print(f"{len(V)} K10plus series volume records, {int(V.in_period.sum())} by {LAST_YEAR}")
    elif OUT_VOL.exists():
        V = pd.read_csv(OUT_VOL, dtype=str, keep_default_na=False)
        V["in_period"] = V.in_period.astype(str) == "True"
        V["in_series_years"] = V.get("in_series_years", V.in_period).astype(str) == "True"
        V["statement_match"] = V.get("statement_match", V.in_period).astype(str) == "True"
    report(T, V)


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
