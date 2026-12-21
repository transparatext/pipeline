"""M2 ↔ VD (D34): link the Messkatalog book records to the VD17 / VD18 translation records, both ways.

    uv run python -m pipeline.mk_link_vd

What the links give: an MK record gets the VD record's original language, its catalogue data and its digitized
copies (the copy funnel, stage 3); a VD record gets its fair announcement(s); the VD records that the MK pipeline
did *not* find point at translations the catalogues announce without any translation wording (the "implicit"
ones, D30's limit) — part 2 looks for them in the catalogue OCR.

Part 1 — record links (no model). Candidates: VD records sharing a title word stem with the MK record, printed
between 3 years before and 1 year after the catalogue; targets are monographs and multi-part works (parent records) (books dated forward, late announcements). Score:
title similarity (`mk_dedupe.title_sim`, or — for MK titles with ≥ 3 word stems — the share of the MK title's
stems found in the VD title, since the catalogues shorten titles), checked against author, translator (VD contributors) and place:
- link if title ≥ 0.85 and no conflicting author, or title ≥ 0.70 with a matching author or translator;
- a conflicting place needs a matching author or translator.
The best VD record per MK record is kept (several MK records may link to one VD record: re-announcements).

Part 2 — implicit translations. Each VD record with no link is looked for in the OCR of the catalogues of its
year and the year after (Easter and Michaelmas): a window of three lines holding ≥ 75% of the main title's word
stems (and the author's surname, where the VD names one) is a **located** announcement; if no pass-A decision lies
within it, it is `implicit` — a translation the signal search could not see.

Outputs: data/interim/mk_vd_links_v1.csv (MK record → VD record, with the evidence),
data/interim/vd_in_mk_v1.csv (VD record → status: linked / implicit / located_decided / not_located),
reports/mk_vd_links.md.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import title_key
from pipeline.mk_bounds import catalogue
from pipeline.mk_dedupe import fold, load, name_key, names_compatible, stems, title_sim
from pipeline.mk_segment import OCR as OCR_DIR, joined

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
VD = ROOT / "data/interim/records_vd.csv"
DECISIONS = [ROOT / "data/interim/mk_decisions_v4.csv", ROOT / "data/interim/mk_decisions_v4_supp2.csv"]
OUT = ROOT / "data/interim/mk_vd_links_v1.csv"
OUT_VD = ROOT / "data/interim/vd_in_mk_v1.csv"
REPORT = ROOT / "reports/mk_vd_links.md"
BEFORE, AFTER = 3, 1           # VD year in [catalogue year - 3, catalogue year + 1] ...
LATE = 40                      # ... or up to 40 years earlier (re-announcements of old stock, later editions) with a
                               # near-exact title (>= 0.92) and a confirmed author or translator
MAX_CAND = 300                 # a stem shared by more VD records is not used for candidates
LOCATE_SHARE = 0.75


def place_key(p: str) -> str:
    w = re.findall(r"[a-z]+", fold(re.split(r"[,;(\[|]", str(p or ""))[0]))
    return w[0][:5] if w else ""


def places_conflict(a: str, b: str) -> bool:
    """Both known and clearly different: OCR ("Gena"/"Jena") and abbreviations ("Frf."/"Frankfurt") are not."""
    if not a or not b or a == b:
        return False
    return a[0] != b[0] and difflib.SequenceMatcher(None, a, b).ratio() < 0.6


def load_vd() -> pd.DataFrame:
    v = pd.read_csv(VD, dtype=str, low_memory=False).fillna("")
    # units = monographs + multi-part works (their parent record carries the title); volume records are left out
    # (their titles are often bare: "Theil 2"); D21 first volume
    v = v[v.record_type != "volume"].copy()
    v["y"] = pd.to_numeric(v.year.str[:4], errors="coerce")
    v = v[v.y.notna()].reset_index(drop=True)
    v["y"] = v.y.astype(int)
    v["stems"] = v.title.map(stems)
    v["akey"] = v.authors.map(lambda a: name_key(a.split("|")[0]))
    v["ckeys"] = v.contributors.map(lambda c: {k for k in (name_key(x) for x in c.split("|")) if k})
    v["pkey"] = v.place.map(place_key)
    v["tfold"] = v.title.map(lambda t: fold(t)[:160])
    v["tkey_full"] = v.title.map(title_key)
    v["twords"] = v.tfold.map(lambda t: re.findall(r"[a-z]{4,}", t))
    return v


def link(d: pd.DataFrame, v: pd.DataFrame) -> pd.DataFrame:
    index: dict[str, list[int]] = defaultdict(list)
    for j, st in enumerate(v.stems):
        for w in st:
            index[w].append(j)
    vy, vt, vs = v.y.tolist(), v.title.tolist(), v.stems.tolist()
    va, vc, vp, vf = v.akey.tolist(), v.ckeys.tolist(), v.pkey.tolist(), v.tfold.tolist()
    vk, vw = v.tkey_full.tolist(), v.twords.tolist()
    rows = []
    for r in d.itertuples(index=False):
        if not (1598 <= r.cat_year <= 1802) or not r.stems:
            continue
        cand = set()
        for w in r.stems:
            ids = index.get(w, [])
            if len(ids) <= MAX_CAND:
                cand.update(ids)
        best = None
        mpk = place_key(r.place_norm or r.place)
        mkey = title_key(r.t)
        for j in sorted(cand):                  # sorted: ties resolve the same way in every run
            dy = vy[j] - r.cat_year
            if not -LATE <= dy <= AFTER:
                continue
            ts = title_sim(r.t, vt[j], r.stems, vs[j])
            if len(mkey) >= 15 and mkey[:20] in vk[j]:
                ts = max(ts, 0.92)      # the MK title inside a VD title that opens with "Des Herrn X, …"
            cov = len(r.stems & vs[j]) / len(r.stems)
            a_ok = names_compatible(r.akey, va[j])
            if a_ok is None and len(r.akey) >= 4 and (r.akey[:5] in vf[j] or any(
                    w[0] == r.akey[0] or w[1:5] == r.akey[1:5] for w in vw[j][:12]
                    if difflib.SequenceMatcher(None, w[:len(r.akey) + 1], r.akey).ratio() >= 0.8)):
                a_ok = True             # VD18 titles often open with the author ("Joh. Gottschalk Wallerius …");
                                        # OCR-tolerant ("Collet" ~ Nollet, "Beaufobre" ~ Beausobre)
            if len(r.stems) >= 3:
                t = max(ts, cov)
            elif r.stems <= vs[j]:      # short titles: every word must be there, and the strings agree or the
                t = max(ts, 0.85) if a_ok is True else ts    # author is confirmed
            else:
                t = 0.0
            if t < 0.7:
                continue
            tr_ok = bool(r.tkey) and any(names_compatible(r.tkey, c) for c in vc[j])
            name_ok = a_ok is True or tr_ok
            p_conf = places_conflict(mpk, vp[j])
            if a_ok is False and not tr_ok:
                continue
            if not (t >= 0.85 or name_ok) or (p_conf and not name_ok):
                continue
            if dy < -BEFORE and not (t >= 0.92 and name_ok):
                continue                # late re-announcement: only with a near-exact title and a confirmed name
            s = round(t + 0.1 * (a_ok is True) + 0.1 * tr_ok - 0.05 * p_conf - 0.02 * min(abs(dy), 5), 3)
            if best is None or s > best["score"]:
                best = {"rec_id": r.rec_id, "catalogue": r.catalogue, "vd_record": v.record_id[j], "score": s,
                        "title_sim": round(t, 3), "author_ok": a_ok, "translator_ok": tr_ok, "place_conflict": p_conf,
                        "year_diff": dy, "mk_title": r.t[:120], "vd_title": vt[j][:120],
                        "vd_orig_lang": v.orig_lang[j], "mk_source_language": r.source_language}
        if best:
            rows.append(best)
    return pd.DataFrame(rows)


def decided_lines() -> dict[str, list[tuple[int, int]]]:
    out: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for f in DECISIONS:
        dec = pd.read_csv(f, dtype=str, keep_default_na=False, usecols=["catalogue", "start_line", "end_line",
                                                                         "signal_line"])
        for c, a, b, s in dec.itertuples(index=False):
            lo = int(float(a or s)) if (a or s) else -1
            hi = int(float(b or s)) if (b or s) else -1
            out[c].append((lo, hi))
    return out


def locate_unlinked(v: pd.DataFrame, linked: set[str]) -> pd.DataFrame:
    """Part 2: look for the unlinked VD records in the catalogue OCR of their year and the year after."""
    from scripts.mk_tpdp_recall import main_words, stems as stems5, surname, words
    cats_avail = {p.stem for p in OCR_DIR.glob("*.txt")}
    dec = decided_lines()
    todo = v[~v.record_id.isin(linked)]
    by_cat: dict[str, list[int]] = defaultdict(list)
    for j, y in zip(todo.index, todo.y):
        for yy in (y, y + 1):
            for fair in ("Oster", "Michaelis"):
                if f"{yy}_{fair}" in cats_avail:
                    by_cat[f"{yy}_{fair}"].append(j)
    best: dict[int, tuple] = {}
    for cat, js in sorted(by_cat.items()):
        idx, txt = catalogue(cat)
        win = [stems5(words(joined(joined(txt[k], txt[k + 1]), txt[k + 2]))) for k in range(len(txt) - 2)]
        inv: dict[str, list[int]] = defaultdict(list)
        for k, st in enumerate(win):
            for w in st:
                inv[w].append(k)
        for j in js:
            tw = stems5(main_words(v.title[j]))
            if len(tw) < 2:
                continue
            sn = surname(v.authors[j].split("|")[0])
            rare = sorted(tw, key=lambda w: (len(inv.get(w, [])), w))[:2]
            ks = set(inv.get(rare[0], [])) | set(inv.get(rare[1], []))
            for k in sorted(ks):
                share = len(tw & win[k]) / len(tw)
                if sn and sn[:5] not in win[k]:
                    share -= 0.25
                if share >= LOCATE_SHARE and share > best.get(j, ("", -1, 0.0))[2]:
                    line = idx[k]
                    decided = any(lo - 2 <= line <= hi + 2 for lo, hi in dec.get(cat, []))
                    best[j] = (cat, line, share, decided, " / ".join(txt[k:k + 3])[:200])
    rows = []
    for j in todo.index:
        if j in best:
            cat, line, share, decided, text = best[j]
            rows.append({"vd_record": v.record_id[j], "status": "located_decided" if decided else "implicit",
                         "catalogue": cat, "line": line, "share": round(share, 2), "text": text})
        else:
            rows.append({"vd_record": v.record_id[j], "status": "not_located"})
    return pd.DataFrame(rows)


def md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(x) for x in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(lines)


def report(d: pd.DataFrame, v: pd.DataFrame, L: pd.DataFrame, S: pd.DataFrame) -> None:
    mk = d[(d.cat_year >= 1601) & (d.cat_year <= 1801)]
    vv = v.merge(S[["vd_record", "status"]], left_on="record_id", right_on="vd_record", how="left")
    vv["dec"] = (vv.y // 10) * 10
    tab = vv.pivot_table(index="dec", columns="status", values="record_id", aggfunc="count", fill_value=0)
    tab["total"] = tab.sum(axis=1)
    lang = vv.assign(l=vv.orig_lang.str.split(" | ").str[0]).pivot_table(
        index="l", columns="status", values="record_id", aggfunc="count", fill_value=0)
    lang["total"] = lang.sum(axis=1)
    lang = lang.sort_values("total", ascending=False).head(10)
    agree = L[(L.vd_orig_lang != "") & (L.mk_source_language.isin(["", "und"]) == False)]   # noqa: E712
    same = (agree.apply(lambda r: r.mk_source_language in r.vd_orig_lang, axis=1)).mean() if len(agree) else 0
    imp = S[S.status == "implicit"].sample(min(15, (S.status == "implicit").sum()), random_state=1750)
    lines = [
        "# MK ↔ VD links v1 (`pipeline/mk_link_vd.py`, D34)", "",
        f"MK book records announced 1601–1801: **{len(mk)}**; linked to a VD17/VD18 record: **{L.rec_id.nunique()}** "
        f"({L.rec_id.nunique() / max(len(mk), 1):.0%}). VD records (monographs + volumes): **{len(v)}**; "
        f"announced in a linked MK record: **{(S.status == 'linked').sum()}**.", "",
        "Rules: see the module docstring. Links by score: "
        + ", ".join(f"{k} {n}" for k, n in pd.cut(L.score, [0, 0.85, 0.95, 2]).value_counts().sort_index().items())
        + f". Source language, where both sides give one: MK pass B agrees with the VD's original language in "
          f"**{same:.0%}** of {len(agree)} links.", "",
        "Status of every VD record: `linked` (an MK record links to it), `implicit` (found in the OCR of its year's"
        " catalogues, with no pass-A decision there — announced without translation wording), `located_decided` (found"
        " where pass A decided a line: a pass-B title or author too different to link), `not_located`.", "",
        "## VD records by decade", "", md(tab.reset_index()), "",
        "## VD records by original language", "", md(lang.reset_index()), "",
        "## Implicit translations: a sample (check)", "",
        md(imp[["vd_record", "catalogue", "line", "share", "text"]].assign(
            title=imp.vd_record.map(dict(zip(v.record_id, v.title.str[:70]))))), "",
        "_Caveats:_ catalogue years without OCR are not searched; VD titles are long and modern-normalized, catalogue"
        " titles short and inverted, so a located window can still be the wrong book (the sample is the check);"
        " multi-part works are linked through their parent record (volume records are not targets).",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    d = load()
    v = load_vd()
    L = link(d, v)
    L.to_csv(OUT, index=False, lineterminator="\n")
    linked = set(L.vd_record)
    S = locate_unlinked(v, linked)
    S = pd.concat([pd.DataFrame({"vd_record": sorted(linked), "status": "linked"}), S], ignore_index=True)
    S.to_csv(OUT_VD, index=False, lineterminator="\n")
    report(d, v, L, S)
    print(f"{len(L)} MK records linked to {len(linked)} VD records;", S.status.value_counts().to_dict())


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
