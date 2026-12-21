# ruff: noqa: ISC004
"""Who translated? Translators against authors, from the catalogue (pipeline.persons) and the GND: gender, age at the
translation, occupation, nobility, the most prolific. Writes reports/translator_profile.md; $0 (no model calls).

Only translators we can identify (D67 `translator_identified = yes`) and only those with a GND record carry GND facts;
both shares are printed first, because they bound everything after them.

    uv run python -m scripts.translator_profile
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
INTERIM = ROOT / "data" / "interim"
OUT = ROOT / "reports" / "translator_profile.md"

GROUPS = {  # occupation group: GND occupation words (lower case, prefix match)
    "clergy": ["theolog", "pfarrer", "prediger", "geistlich", "pastor", "superintendent", "pietist", "jesuit", "kapuziner",
               "benediktiner", "franziskaner", "ordensgeistlich", "priester", "mönch", "abt", "bischof", "hofprediger",
               "diakon", "kaplan", "missionar", "katechet"],
    "university teacher": ["hochschullehrer", "professor"],
    "physician, natural science": ["arzt", "mediziner", "chirurg", "naturforscher", "botaniker", "chemiker", "apotheker",
                                   "zoologe", "mineraloge", "physiker", "mathematiker", "astronom", "geologe"],
    "writer": ["schriftsteller", "dichter", "lyriker", "dramatiker", "romanautor", "erzähler", "publizist",
               "journalist", "herausgeber", "kritiker", "literaturkritiker"],
    "translator (named so)": ["übersetzer"],
    "law, administration": ["jurist", "rechtswissenschaftler", "beamter", "verwaltungsjurist", "diplomat", "politiker",
                            "kameralist", "rat", "hofrat", "staatsmann", "richter", "advokat", "rechtsanwalt"],
    "school teacher": ["lehrer", "pädagoge", "gymnasiallehrer", "rektor", "konrektor", "erzieher", "hofmeister",
                       "schulmann"],
    "philologist, historian, philosopher": ["philologe", "historiker", "philosoph", "orientalist", "altphilologe",
                                            "bibliothekar", "geograph", "sprachwissenschaftler", "germanist"],
    "military": ["offizier", "militär", "soldat", "general"],
    "book trade, printing": ["buchhändler", "verleger", "buchdrucker", "drucker"],
    "ruler, nobleman": ["fürst", "herzog", "graf", "könig", "kurfürst", "landgraf", "markgraf"],
}


def group_of(occ: str) -> list[str]:
    words = [w.strip().lower() for w in occ.split("|") if w.strip()]
    return sorted({g for g, keys in GROUPS.items() for w in words if any(w.startswith(k) for k in keys)}) or (
        ["other"] if words else [])


def load() -> pd.DataFrame:
    vd = pd.read_csv(INTERIM / "records_vd.csv", dtype=str, usecols=["record_id", "year"], keep_default_na=False)
    vd["year"] = pd.to_numeric(vd.year.str.extract(r"(\d{4})")[0], errors="coerce")
    G = pd.read_csv(INTERIM / "persons_gnd.csv", dtype=str, keep_default_na=False)
    G["birth_year"] = pd.to_numeric(G.birth_year, errors="coerce")
    G["death_year"] = pd.to_numeric(G.death_year, errors="coerce")
    G["dates_ok"] = G.get("dates_ok", "True").astype(str).ne("False")
    out = []
    for c in ("vd18", "vd17"):
        p = pd.read_csv(INTERIM / f"persons_{c}.csv", dtype=str, keep_default_na=False)
        p = p[p.role.isin(["translator", "author"])].assign(corpus=c.upper())
        out.append(p)
    P = pd.concat(out).merge(vd, on="record_id", how="left").merge(
        G[["gnd", "gender", "birth_year", "death_year", "dates_ok", "occupations", "nobility", "birth_place", "country"]],
        on="gnd", how="left")
    P["has_gnd"] = P.gnd.ne("")
    P["posthumous"] = (P.year > P.death_year + 1) & P.dates_ok.fillna(False)   # a reprint after the person's death
    P["age"] = (P.year - P.birth_year).where(P.dates_ok.fillna(False) & P.birth_year.notna() & ~P.posthumous)
    P.loc[(P.age < 10) | (P.age > 95), "age"] = pd.NA       # a posthumous edition or a wrong match, not an age
    P["period"] = pd.cut(P.year, [1599, 1649, 1699, 1749, 1774, 1799, 1830],
                         labels=["1600–1649", "1650–1699", "1700–1749", "1750–1774", "1775–1799", "1800–"])
    return P


def pct(n: float, d: float) -> str:
    return f"{n / d:.0%}" if d else "–"


def table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *["| " + " | ".join(str(x) for x in r) + " |" for r in rows], ""]


def main() -> None:
    P = load()
    T, A = P[P.role == "translator"], P[P.role == "author"]
    L = ["# Who translated? Translators and authors from the catalogue and the GND (2026-12-11)", "",
         "_`uv run python -m scripts.translator_profile`; $0. Books with a translator's paratext only (the flagged "
         "paratext-sets), VD18 and VD17. A person counts once per book. GND facts only where the catalogue links the "
         "person to a GND record._", "",
         "## 1. What the numbers rest on", ""]
    rows = []
    for c in ("VD18", "VD17"):
        recs = pd.read_csv(INTERIM / f"persons_{c.lower()}_records.csv", dtype=str, keep_default_na=False)
        t = T[T.corpus == c]
        rows.append([c, len(recs), f"{(recs.translator_identified == 'yes').sum()} "
                     f"({pct((recs.translator_identified == 'yes').sum(), len(recs))})",
                     f"{t.has_gnd.sum()} of {len(t)} ({pct(t.has_gnd.sum(), len(t))})",
                     f"{t[t.has_gnd].gnd.nunique()}"])
    L += table(["corpus", "paratext-sets", "translator identified", "translator rows with a GND record",
                "distinct translators (GND)"], rows)
    L += ["So the GND facts below describe the identified translators with an authority record: in VD18 about a third "
          "of all books. Anonymous translators are missing from them by definition; if they differ (younger, more "
          "often women, lower in status), these figures are biased towards the known.", "",
          "## 2. Gender", ""]
    rows = []
    for who, D in (("translators", T), ("authors", A)):
        for c in ("VD18", "VD17"):
            d = D[(D.corpus == c) & D.has_gnd]
            known = d[d.gender.isin(["Männlich", "Weiblich"])]
            w = (known.gender == "Weiblich").sum()
            rows.append([who, c, len(d), f"{len(known)} ({pct(len(known), len(d))})", w, pct(w, len(known))])
    L += table(["", "corpus", "with GND", "gender recorded", "women", "women, of recorded"], rows)
    women = T[T.gender == "Weiblich"].groupby(["name"]).agg(n=("record_id", "nunique"), first=("year", "min"),
                                                          last=("year", "max")).sort_values("n", ascending=False)
    L += ["**Women translators** (GND gender, books in the sets): " + "; ".join(
        f"{n} ({int(r.n)}, {int(r.first) if pd.notna(r.first) else '?'}–{int(r.last) if pd.notna(r.last) else '?'})"
        for n, r in women.head(20).iterrows()) + (" …" if len(women) > 20 else ""), ""]
    by = T[T.has_gnd & T.gender.isin(["Männlich", "Weiblich"])].groupby("period", observed=True)
    L += table(["period", "translators with gender", "women"],
               [[k, len(g), pct((g.gender == "Weiblich").sum(), len(g))] for k, g in by])
    L += ["## 3. Age at the translation", "",
          "Year of the edition minus year of birth (GND; implausible lives left out; editions printed after the "
          "translator's death left out; ages under 10 or over 95 left out). A reprint in the translator's lifetime still "
          "makes the age too high.", ""]
    rows = []
    for k, g in T.groupby("period", observed=True):
        a, au = g.age.dropna(), A[A.period == k].age.dropna()
        if len(a) >= 10:
            rows.append([k, len(a), f"{a.median():.0f}", f"{a.quantile(.25):.0f}–{a.quantile(.75):.0f}",
                         pct((a < 30).sum(), len(a)), pct((a >= 50).sum(), len(a)),
                         f"{au.median():.0f}" if len(au) >= 10 else "–"])
    L += table(["period", "translators with an age", "median age", "middle half", "under 30", "50 and over",
                "authors' median age"], rows)
    post = T[T.has_gnd & T.death_year.notna()]
    L += [f"**Posthumous editions:** {post.posthumous.sum()} of {len(post)} translator-book pairs with a death year "
          f"({pct(post.posthumous.sum(), len(post))}) were printed after the translator's death: reprints of older "
          "translations (Luther's Bible, Warbeck's *Magelone*). By period: " + ", ".join(
              f"{k} {pct(g.posthumous.sum(), len(g))}" for k, g in post.groupby("period", observed=True)) + ".", "",
          "## 4. Occupations (GND)", "",
          "A person can be in several groups (a theologian and university teacher counts in both). Shares of the persons "
          "with any occupation recorded.", ""]
    rows = []
    for who, D in (("translators", T), ("authors", A)):
        for c in ("VD18", "VD17"):
            d = D[(D.corpus == c) & D.has_gnd].drop_duplicates("gnd")
            d = d[d.occupations.ne("")]
            gs = d.occupations.map(group_of)
            counts = pd.Series([g for x in gs for g in x]).value_counts()
            rows.append([who, c, len(d), *[pct(counts.get(g, 0), len(d)) for g in [*GROUPS, "other"]]])
    L += table(["", "corpus", "persons", *GROUPS, "other"], rows)
    top = T[T.has_gnd].drop_duplicates(["gnd", "record_id"]).occupations.str.split(r"\s*\|\s*").explode()
    top = top[top.ne("")].value_counts().head(20)
    L += ["**Most frequent GND occupations of translators** (per book): " + ", ".join(f"{k} {v}" for k, v in
                                                                                    top.items()), ""]
    L += ["## 5. Nobility (GND title of nobility)", ""]
    rows = []
    for who, D in (("translators", T), ("authors", A)):
        for c in ("VD18", "VD17"):
            d = D[(D.corpus == c) & D.has_gnd].drop_duplicates("gnd")
            rows.append([who, c, len(d), (d.nobility.ne("")).sum(), pct(d.nobility.ne("").sum(), len(d))])
    L += table(["", "corpus", "persons", "with a title of nobility", "share"], rows)
    L += ["The GND records titles of nobility for high nobility mostly; a \"von\" in the name is not counted.", "",
          "## 6. The most prolific translators (books with a translator's paratext)", ""]
    pro = T.groupby(["gnd", "name"]).agg(n=("record_id", "nunique"), first=("year", "min"), last=("year", "max"),
                                         occ=("occupations", "first")).reset_index()
    pro = pro.sort_values("n", ascending=False).head(25)
    L += table(["translator", "books", "years", "GND occupations"],
               [[r["name"], r.n, f"{int(r['first']) if pd.notna(r['first']) else '?'}–"
                 f"{int(r['last']) if pd.notna(r['last']) else '?'}", re.sub(r"\s*\|\s*", ", ", r.occ)[:70]]
                for _, r in pro.iterrows()])
    one = T.groupby("gnd").record_id.nunique()
    one = one[one.index != ""]
    L += [f"Of {len(one)} distinct translators with a GND record, {(one == 1).sum()} ({pct((one == 1).sum(), len(one))}) "
          f"appear with one book only; {(one >= 5).sum()} with five or more.", ""]
    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"written {OUT.relative_to(ROOT)}; $0 (no model calls)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
