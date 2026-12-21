"""Builds the public site (D79) from a site export (`public/export.py`) into a folder of static files: one page per
movement, paratext-set and person, a browse page, a reading view reached through one rewrite rule, and Pagefind's index.
Serves from any static host (Cloudflare Workers assets or Pages, memo O7). $0, no model calls.

    uv run python -m public.site.build                          # from public/export_build → public/site/dist
    uv run python -m public.site.build --export public/sample_export      # the committed sample (cloud sessions)
    uv run python -m public.site.build --pagefind               # also run Pagefind (needs Node: npx pagefind@1.6.0)
    uv run python -m public.site.build --serve                  # then look at it on http://localhost:8000

Addresses (stable, D60/D79): /m/<alias>/, /set/<P id>/, /set/<P id>/p<page>[/l<line>] (reading view), /person/<key>/,
/browse/, /methods/, /about/. Persons carry provisional keys until A IDs are minted at release (D60, D81).
The text a reader sees is the OCR as read; a hidden copy with long s folded (ſ→s) is indexed beside it in the same page
(D79), because Pagefind folds umlauts itself but not long s (knowledge/site_stack.md).
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
HERE = Path(__file__).resolve().parent
EXPORT = ROOT / "public" / "export_build"
DIST = HERE / "dist"
PAGEFIND = "pagefind@1.6.0"
CONTACT = "david.kretz@yale.edu"
SIGNS = "○ by our own rule or model · ◇ from a cited source (a catalogue, the GND, the literature) · ● checked by a person"
FLAG = {"may_continue": "? May continue", "title_page_probable": "? Title page probable",
        "title_page_not_found": "– Title page not found, catalogue title shown",
        "incomplete": "– Incomplete: {n} pages could not be loaded"}
PART = {"preface": "Preface", "dedication": "Dedication", "title_page": "Title page", "postface": "Postface",
        "notes": "Notes", "introduction": "Introduction", "other": "Other paratext"}
ROLE = {"translator": "Translator", "author": "Author", "editor": "Editor", "other": "Other"}
LANG = {"fre": "French", "lat": "Latin", "eng": "English", "ita": "Italian", "dut": "Dutch", "spa": "Spanish",
        "gre": "Greek", "grc": "Greek", "heb": "Hebrew", "und": "not determined", "mul": "several", "dan": "Danish", "swe": "Swedish", "por": "Portuguese",
        "pol": "Polish", "rus": "Russian", "ger": "German", "ara": "Arabic", "tur": "Turkish", "per": "Persian",
        "cze": "Czech", "hun": "Hungarian", "chi": "Chinese", "ice": "Icelandic", "nor": "Norwegian",
        # ISO 639-3 (movements.csv)
        "deu": "German", "fra": "French", "nld": "Dutch", "lzh": "Literary Chinese", "san": "Sanskrit",
        "pgd": "Gandhari", "arb": "Arabic", "syc": "Syriac", "pal": "Middle Persian", "xct": "Classical Tibetan",
        "ota": "Ottoman Turkish", "fas": "Persian", "jpn": "Japanese", "cmn": "Chinese", }
ROLE.update({"printer_publisher": "Printer or publisher", "dedicatee": "Dedicatee", "contributor": "Contributor"})

e = html.escape


def fold(s: str) -> str:
    return s.replace("ſ", "s").replace("ͤ", "e")


def person_slug(key: str) -> str:
    kind, _, v = key.partition(":")
    return f"gnd-{v}" if kind == "gnd" else "n-" + hashlib.sha1(v.encode()).hexdigest()[:10]


def lang(code) -> str:
    return LANG.get(code or "", code or "not given")


def langs(code) -> str:
    return ", ".join(lang(c.strip()) for c in str(code or "").split("|")) or "not given"


def flag_text(f: str) -> str:
    k, _, n = f.partition(":")
    return FLAG.get(k, f).format(n=n)


def shell(title: str, body: str, active: str = "", extra_head: str = "", index: bool = False) -> str:
    nav = "".join(f'<a href="{u}"{" aria-current=page" if k == active else ""}>{t}</a>'
                  for k, u, t in (("m", "/", "Movements"), ("b", "/browse/", "Browse"), ("map", "/m/de/#map", "Map"),
                                  ("me", "/methods/", "Methods"), ("a", "/about/", "About")))
    nav += ('<form class="navsearch" action="/browse/" role="search"><label class="vh" for="navq">Search</label>'
            '<input id="navq" name="q" type="search" placeholder="Search titles, names, places"></form>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · Transparatext</title>
<meta name="robots" content="noindex">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=EB+Garamond:ital,wght@0,400;0,500;0,600;1,400&family=Source+Sans+3:wght@400;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/site.css">{extra_head}</head>
<body><header class="top"><div class="wrap"><a class="brand" href="/">Transparatext</a>
<span class="tagline">A Global-Historical Atlas of Translation</span><span class="preview">private preview</span>
<nav class="main" aria-label="Site">{nav}</nav></div></header>
<main class="wrap"{' data-pagefind-body' if index else ''}>{body}</main>
<footer><div class="wrap">Transparatext · data CC BY 4.0, code MIT · contact <a href="mailto:{CONTACT}">{CONTACT}</a> ·
signs: {e(SIGNS)}</div></footer></body></html>"""


def val(f: dict | None, fmt=str) -> str:
    """A field with competing values (D78): the preferred one, its sign, and 'N readings' when there are more."""
    if not f or f.get("preferred") in (None, "", []):
        return '<span class="note">not known</span>'
    v = f["preferred"]
    shown = ", ".join(map(str, v)) if isinstance(v, list) else fmt(v)
    first = next((x for x in f["values"] if x["value"] == v), f["values"][0])
    more = len({json.dumps(x["value"], ensure_ascii=False) for x in f["values"]})
    title = "; ".join(f"{x['sign']} {x['value']} ({x['source']})" for x in f["values"])
    return (f'{e(shown)} <span class="sign" title="{e(title)}">{first["sign"]} {e(first["source"])}</span>'
            + (f' <span class="note">· {more} readings</span>' if more > 1 else ""))


# ------------------------------------------------------------------------------------------------------------ pages

def page_home(mv: list[dict], rel: dict) -> str:
    pins = []
    for m in mv:
        span = f'{m["span"]["start"]}–{m["span"]["end"]}' if m["span"]["start"] else \
            (f'records {m["coverage_span"]["start"]}–{m["coverage_span"]["end"]}' if m["coverage_span"] else "")
        pins.append({"name": m["name"], "lat": m["place"]["lat"], "lon": m["place"]["lon"], "open": m["status"] == "open",
                     "href": f'/m/{m["alias"]}/' if m["status"] == "open" else "#movements",
                     "label": f'{m["name"]}, {span} · {"open" if m["status"] == "open" else "planned"}'})
    rows = ""
    for m in mv:
        open_ = m["status"] == "open"
        s0, s1 = m["span"]["start"], m["span"]["end"]
        cov = m["coverage_span"]
        tl = '<div class="tl"><div class="axis"></div>'
        pos = lambda y: (y + 300) / 22.5        # −300 … 1950 → 0 … 100%
        if s0:
            tl += f'<div class="span" style="inset-inline-start:{pos(s0):.2f}%;inline-size:{(s1 - s0) / 22.5:.2f}%"></div>'
        if cov:
            tl += (f'<div class="cov" style="inset-inline-start:{pos(cov["start"]):.2f}%;'
                   f'inline-size:{max(0.8, (cov["end"] - cov["start"]) / 22.5):.2f}%" title="our records"></div>')
        tl += "</div>"
        est = m["estimate"]
        est_t = (f'{est["low"]:,}' + (f'–{est["high"]:,}' if est["high"] and est["high"] != est["low"] else "")
                 + ' <span class="sign">○</span>') if est["low"] else "–"
        span = f"{s0}–{s1}" if s0 else (f'records {cov["start"]}–{cov["end"]}' if cov else "–")
        name = f'<a href="/m/{m["alias"]}/">{e(m["name"])}</a>' if open_ else e(m["name"])
        sets_t = f'{m["sets"]:,}' if m["sets"] else "–"
        rows += (f'<tr class="{"" if open_ else "planned"}" data-start="{s0 or (cov or {}).get("start") or 0}" '
                 f'data-sets="{m["sets"] or 0}" data-est="{est["low"] or 0}" data-name="{e(m["name"])}">'
                 f'<td>{name}<div class="small">{"open" if open_ else "planned"}</div></td><td>{e(span)}</td>'
                 f'<td>{e(lang(m["target_lang"]))}</td><td>{e(", ".join(map(lang, m["source_langs"])) or "–")}</td><td>{tl}</td>'
                 f'<td class="num">{sets_t}</td><td class="num">{est_t}</td></tr>')
    body = f"""<h1>What translators said about translating</h1>
<p class="lede">Translation often comes in movements: long stretches when one language took in many books from others.
Transparatext gathers the prefaces and other <a href="/methods/#paratexts">paratexts</a> in which translators spoke about
their work, with the scans. Early Modern German is open now; the others follow.</p>
<h2>Where the movements were centred</h2>
<div class="legend"><span>● open now</span><span>○ planned</span><span>Places stand for a language's main centre, not one city. Map: Natural Earth.</span></div>
<div class="mapbox" id="home-map"></div>
<script>
addEventListener("DOMContentLoaded", () => {{
  const pins = {json.dumps(pins, ensure_ascii=False)};
  const [ax, ay] = TTMap.xy(-25, 68), [bx, by] = TTMap.xy(150, 2);
  let items = [];
  const map = TTMap.make(document.getElementById("home-map"), {{ view: [ax, ay, bx - ax, by - ay],
    label: "Map of Eurasia with the movements' centres", onview: (k) => items.forEach(([c, t, x, y, o]) => {{
      c.setAttribute("r", ((o ? 8 : 6) * k).toFixed(2)); c.setAttribute("stroke-width", (1.5 * k).toFixed(2));
      t.setAttribute("font-size", (13 * k).toFixed(2)); t.setAttribute("x", (x + 11 * k).toFixed(2)); t.setAttribute("y", (y + 4 * k).toFixed(2));
    }}) }});
  for (const p of pins.sort((a, b) => a.open - b.open)) {{
    const [x, y] = TTMap.xy(p.lon, p.lat);
    const a = map.el("a", {{ href: p.href, class: "mv" + (p.open ? " open" : "") }});
    const c = map.el("circle", {{ cx: x, cy: y, r: 6 }}), t = map.el("text", {{ x, y }});
    const ti = map.el("title"); ti.textContent = p.label; t.textContent = p.label;
    a.append(c, t, ti); map.marks.append(a); items.push([c, t, x, y, p.open]);
  }}
  map.redraw();
}});
</script>
<h2 id="movements">The movements</h2>
<p class="small">Click a column heading to sort. Movements are starting points from the literature, not a claim that
translation happens in movements; a translation can belong to several or to none, so counts do not add up across rows.
Span: the movement's span as the literature gives it (citations to add); for Early Modern German only the span of our
records until one is chosen. Timeline 300 BCE to 1950: the light bar is the span, the outlined box our records.
Estimated: all translations of the movement, from our planning estimates ○. Translations outside any movement:
<a href="/browse/">browse by language, place and date</a>.</p>
<div class="scroll"><table class="t" id="mvt"><thead><tr>
<th scope="col"><button data-k="name">Movement</button></th><th scope="col"><button data-k="start">Span</button></th>
<th scope="col">Into</th><th scope="col">From</th><th scope="col" style="inline-size:20%">Timeline</th>
<th scope="col" class="num"><button data-k="sets">Paratext-sets</button></th>
<th scope="col" class="num"><button data-k="est">Estimated</button></th></tr></thead><tbody>{rows}</tbody></table></div>
<script>
document.querySelectorAll('#mvt th button').forEach(b => b.addEventListener('click', () => {{
  const k = b.dataset.k, tb = document.querySelector('#mvt tbody'), num = k !== 'name';
  const dir = b.dataset.dir = b.dataset.dir === 'asc' ? 'desc' : 'asc';
  [...tb.rows].sort((x, y) => {{ const a = x.dataset[k], c = y.dataset[k];
    const r = num ? (+a) - (+c) : a.localeCompare(c); return dir === 'asc' ? r : -r; }}).forEach(r => tb.appendChild(r));
}}));
</script>"""
    return shell("Movements", body, "m", '<script src="/static/map.js"></script>')


def page_movement(m: dict, rel: dict) -> str:
    dec = {int(k): v for k, v in (m["sets_per_decade"] or {}).items()}
    lo, hi = (min(dec), max(dec)) if dec else (1600, 1860)
    top = max(dec.values()) if dec else 1
    W, H, n = 1000, 220, (hi - lo) // 10 + 1
    bw = W / n
    bars = "".join(f'<rect x="{(d - lo) / 10 * bw + 2:.1f}" y="{H - 20 - v / top * (H - 40):.1f}" width="{bw - 4:.1f}" '
                   f'height="{v / top * (H - 40):.1f}" fill="#8a2e1f" rx="2"><title>{d}s: {v:,} sets</title></rect>'
                   for d, v in sorted(dec.items()))
    ticks = "".join(f'<text x="{(d - lo) / 10 * bw + bw / 2:.1f}" y="{H - 4}" font-size="12" text-anchor="middle" '
                    f'fill="#5f5a52">{d}</text>' for d in range(lo, hi + 1, 50) if d in dec or True)
    cov = m["coverage_span"]
    body = f"""<div class="crumbs"><a href="/">All movements</a> › {e(m["name"])}</div>
<h1>{e(m["name"])}</h1>
<p class="lede">Translations into {e(lang(m["target_lang"]))}, chiefly from {e(", ".join(map(lang, m["source_langs"])))}. Our records
run {cov["start"]}–{cov["end"]}; the movement's own span, from the literature, is still to be chosen.</p>
<p><a href="/browse/?mv={e(m["alias"])}">Browse all {m["sets"]:,} paratext-sets</a> · <a href="#map">Where they were printed</a></p>
<h2>Paratext-sets per decade</h2>
<svg viewBox="0 0 {W} {H}" role="img" aria-label="Paratext-sets per decade" style="inline-size:100%;background:#fffdf8;border:1px solid #d9d2c3">{bars}{ticks}</svg>
<p class="small">Sets we hold now, by the year of the book (○ and ◇), not all translations: these are counts, not shares
of all output, so part of any rise is the growth of the book market. Peaks named in the literature will appear as
shaded bands with their citations. How many books we found, read and set out, decade by decade: <a href="/methods/">Methods</a>.</p>
<section id="map">
<div class="maphead"><h2>Where they were printed</h2>
<div class="mapform"><label>From <input type="number" id="pl-from" inputmode="numeric"></label>
<label>to <input type="number" id="pl-to" inputmode="numeric"></label><button type="button" id="pl-all">All years</button></div></div>
<div class="mapgrid"><div class="mapbox tall" id="de-map" data-movement="{e(m["alias"])}"></div><aside class="pl-panel" id="pl-panel" aria-live="polite"></aside></div>
<p class="small" id="pl-off"></p>
</section>"""
    return shell(m["name"], body, "m",
                 '<script src="/static/map.js"></script><script src="/static/places.js" defer></script>')


def page_browse() -> str:
    body = """<h1>Browse and search</h1>
<form class="search" id="sform" role="search">
<label class="vh" for="q">Search</label>
<input type="search" id="q" name="q" placeholder="Titles, translators, places, publishers or IDs">
<label><input type="checkbox" id="full"> also search the prefaces' text</label>
<span id="status" class="note"></span></form>
<details class="adv" id="adv"><summary>Advanced search</summary>
<div id="conds"></div>
<p><button type="button" id="addc">+ Add a condition</button></p>
<div class="advrow"><span>Years <label class="vh" for="yfrom">From year</label><input type="number" id="yfrom" placeholder="from">
– <label class="vh" for="yto">To year</label><input type="number" id="yto" placeholder="to"></span>
<label>Sort by <select id="sort"><option value="year">year, oldest first</option><option value="-year">year, newest first</option>
<option value="title">title</option><option value="-words">longest first</option><option value="id">ID</option></select></label>
<button type="button" id="reset">Clear all</button></div>
<p class="small">Conditions all apply together. Full text searches the prefaces as printed, with long s, umlauts and
endings folded (Uebersetzung finds Übersetzung and Uebersetzungen).</p>
</details>
<p id="count" class="small"></p>
<div class="browse"><aside class="facets" id="facets" aria-label="Filters"></aside>
<div><ol class="results" id="results"></ol><button id="more" hidden>Show more</button></div></div>"""
    return shell("Browse", body, "b", '<script src="/static/browse.js" defer></script>')


def page_set(s: dict, t: dict, persons: dict) -> str:
    rec = s["record_entity"]
    people = "".join(
        f'<li><a href="/person/{person_slug(p["person"])}/">{e(p["name_as_found"])}</a> · {e(ROLE.get(p["role"], p["role"]))} '
        f'<span class="sign" title="{e(p.get("source", ""))}">{p["sign"]} {e(p.get("source", ""))}</span></li>'
        for p in s["persons"] if p["person"] in persons) or '<li class="note">No persons named in the record.</li>'
    flags = "".join(f'<span class="flag">{e(flag_text(f))}</span>' for f in s["flags"])
    em = s["emic_term"]
    emic = (f'“{e(em["term"])}” on the {e(em["where"])} <span class="sign">○ rule</span>' if em["status"] == "found"
            else f'{e(em["status"])}' + (f' (on the {e(em["where"])})' if em.get("where") else ""))
    same = "".join(f'<li>{e(x["id"] or x["anchor"])} ({e(x["relation"].replace("_", " "))}) '
                   f'<span class="sign">{x["sign"]}</span></li>' for x in s["same_preface_in"])
    first = next((p["page"] for b in t["blocks"] for p in b["pages"]), None)
    text = ""
    tp = t["title_page"]
    if tp.get("text") and tp.get("found_by") != "catalogue":
        text += f'<div class="part-h">Title page</div>' + page_text(s["id"], tp["page"], tp["text"])
    for b in t["blocks"]:
        text += f'<div class="part-h">{e(PART.get(b["type"], b["type"] or "Paratext"))}</div>'
        for p in b["pages"]:
            text += page_text(s["id"], p["page"], p["text"])
    norm = fold(" ".join([tp.get("text") or ""] + [p["text"] for b in t["blocks"] for p in b["pages"]]))
    strip = page_strip(s["id"], t)
    wdw = who_did_what(s.get("who_did_what") or [])
    body = f"""<div class="crumbs"><a href="/m/de/">Early Modern German</a> › <a href="/browse/">Paratext-sets</a> › {s["id"]}</div>
<h1 data-pagefind-meta="title">{e(s["title"] or "(no title)")}</h1>
<p class="small">{s["year"] or "no year"} · {e(s["catalogue"])} · {s["words"]:,} words on {s["pages"]} pages ·
cite as <code>{s["id"]}</code></p>
<div>{flags}</div>
{wdw}
<div class="grid2"><div>
{f'<p><a href="/set/{s["id"]}/p{first}">Read beside the scan →</a></p>' if first is not None else ""}
{strip}
<div class="text">{text}</div><div class="norm" aria-hidden="true">{e(norm)}</div>
</div><aside>
<div class="card"><h3>The book</h3><dl class="facts">
<dt>Title</dt><dd>{val(rec.get("title"))}</dd><dt>Year</dt><dd>{val(rec.get("year"))}</dd>
<dt>Place</dt><dd>{val(rec.get("place"))}</dd><dt>Publisher</dt><dd>{val(rec.get("publisher"))}</dd>
<dt>Translated from</dt><dd>{val(rec.get("original_language"), langs)}</dd>
<dt>Word for translation</dt><dd>{emic}</dd>
<dt>Record</dt><dd>{e(rec.get("vd_number") or rec.get("entry") or rec.get("anchor", ""))} <span class="sign">{e(rec["id"])}</span></dd>
</dl></div>
<div class="card" style="margin-block-start:14px"><h3>Persons</h3><ul>{people}</ul></div>
<div class="card" style="margin-block-start:14px"><h3>The scan</h3><p>Scanned by {e(s["copy"]["library"])}{', ' + e(s["copy"]["volume"]) if s["copy"]["volume"] else ''}.
{f'“{e(s["copy"]["attribution"])}”. ' if s["copy"].get("attribution") else ''}{rights(s["copy"])}
Shown from the library's server, not copied here. <a href="{e(s["copy"]["manifest"])}">IIIF manifest</a> <span class="sign">{e(s["copy"]["id"])}</span></p>
<h3>Parts</h3><ul>{''.join(f'<li>{e(PART.get(p["type"], p["type"]))}, pages {p["first_page"]}–{p["last_page"]}, by the {e(p["writer_role"] or "?")} <span class="sign">{p["sign"]}</span></li>' for p in s["parts"])}</ul>
{f'<h3>The same preface in</h3><ul>{same}</ul>' if same else ''}
</div></aside></div>"""
    return shell(s["title"] or s["id"], body, "b", index=True)


def rights(copy: dict) -> str:
    """The library's terms for its scan, as its IIIF manifest gives them (linked; the label is ours)."""
    if not copy.get("rights"):
        return "Terms: see the library's manifest."
    label = copy.get("rights_label") or copy["rights"]
    return f'Terms: <a href="{e(copy["rights"])}">{e(label)}</a>.'


IMAGES = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".jp2", ".webp", ".gif")


def no_hosted_images(out: Path) -> None:
    """The site links the libraries' scans and never serves copies of them (David, 2026-12-21; legal audit): the
    build stops if any image file is in the output (our own drawings are SVG)."""
    found = [f for f in out.rglob("*") if f.suffix.lower() in IMAGES]
    if found:
        raise SystemExit(f"{len(found)} image files in {out} (e.g. {found[0]}): the site must link scans, not host "
                         "them")


def page_strip(sid: str, t: dict, at: int | None = None) -> str:
    """The set's pages by part, each a link to the reading view (the page navigation bar)."""
    parts = []
    tp = t.get("title_page") or {}
    if tp.get("page") is not None and tp.get("found_by") != "catalogue":
        parts.append(("Title page", [tp["page"]]))
    for b in t["blocks"]:
        parts.append((PART.get(b["type"], b["type"] or "Paratext"), [p["page"] for p in b["pages"]]))
    if not parts:
        return ""
    out = '<nav class="pstrip" aria-label="Pages of this set">'
    for name, pages in parts:
        out += f'<span class="pgrp"><span class="plab">{e(name)}</span>' + "".join(
            f'<a href="/set/{sid}/p{n}"{" aria-current=page" if n == at else ""}>{n}</a>' for n in pages) + "</span>"
    return out + "</nav>"


def who_did_what(steps: list[dict]) -> str:
    """The collapsible record of each step that built the set: what was done, by whom or what, and its sign."""
    if not steps:
        return ""
    rows = "".join(f'<tr><th scope="row">{e(x["step"])}</th><td>{e(x["what"])}</td>'
                   f'<td class="by">{e(x["by"])}</td><td class="sg">{e(x["sign"])}</td></tr>' for x in steps)
    return (f'<details class="wdw"><summary>Who did what</summary><p class="small">Every step that built this '
            f'paratext-set, and who or what took it. {e(SIGNS)}.</p><div class="scroll"><table class="t"><thead><tr>'
            f'<th scope="col">Step</th><th scope="col">What was done</th><th scope="col">By</th><th scope="col"></th>'
            f'</tr></thead><tbody>{rows}</tbody></table></div></details>')


def page_text(sid: str, page: int, text: str) -> str:
    lines = [ln for ln in (text or "").split("\n") if ln.strip()]
    out = f'<div class="pg"><a href="/set/{sid}/p{page}">p. {page}</a></div><p>'
    out += "".join(f'<span class="ln" id="p{page}-l{k}">{e(ln)}</span>' for k, ln in enumerate(lines, 1))
    return out + "</p>"


def page_person(p: dict) -> str:
    rows = ""
    for k, label in (("birth_year", "Born"), ("birth_place", "Birthplace"), ("death_year", "Died"),
                     ("death_place", "Place of death"), ("gender", "Gender"), ("nobility", "Nobility"),
                     ("academic_degree", "Degree"), ("occupations", "Occupations as found"),
                     ("places_of_activity", "Places of activity"), ("confession", "Confession")):
        if k in p:
            rows += f"<tr><th scope=row style='inline-size:30%'>{label}</th><td>{val(p[k])}</td></tr>"
    sets = "".join(f'<li>{x["year"] or "no year"}{f" ({x[chr(97) + "ge"]})" if x.get("age") else ""} · '
                   f'<a href="/set/{x["set"]}/">{e(x.get("title") or x["set"])}</a> · {e(ROLE.get(x["role"], x["role"]))} '
                   f'<span class="sign">{x["set"]}</span></li>'
                   for x in p["sets"])
    links = ""
    if p.get("gnd"):
        links += f'<a href="https://d-nb.info/gnd/{e(p["gnd"])}">GND</a> · <a href="https://www.deutsche-biographie.de/pnd{e(p["gnd"])}.html">Deutsche Biographie</a>'
    if p.get("wikidata"):
        links += f' · <a href="{e(p["wikidata"])}">Wikidata</a>'
    body = f"""<div class="crumbs"><a href="/browse/">Paratext-sets</a> › Person</div>
<h1>{e(str(p["name"]["preferred"]))}</h1>
<p class="small">{e(" / ".join(p["names_as_found"]))} · key <code>{e(p["key"])}</code> (provisional until release) {('· ' + links) if links else ''}</p>
{''.join(f'<p class="flag">{e(w)}</p>' for w in p.get("warnings", []))}
{f'<table class="t"><tbody>{rows}</tbody></table>' if rows else '<p class="note">No authority record linked: only the names as the catalogues give them.</p>'}
<h2>Paratext-sets</h2><p class="small">Year of the book, and in brackets the person's age that year where the birth year is known.</p>
<ul>{sets}</ul>"""
    return shell(str(p["name"]["preferred"]), body, "b", index=True)


def page_read() -> str:
    body = """<div class="crumbs"><a href="/browse/">Paratext-sets</a> › Reading view</div>
<h1 id="title" style="font-size:30px">Loading…</h1><p id="nav" class="small"></p>
<nav class="pstrip" id="strip" aria-label="Pages of this set"></nav><p class="small note">← and → keys turn the page.</p>
<div class="reader"><div class="scan" id="scan"></div><div><div class="text" id="text"></div><p id="src" class="small"></p></div></div>"""
    return shell("Reading view", body, "b", '<script src="/static/read.js" defer></script>')


def page_methods(rel: dict) -> str:
    c = rel["counts"]
    legend = "".join(f"<li>{e(v.format(n='N'))}</li>" for v in FLAG.values())
    body = f"""<h1>Methods</h1>
<h2 id="paratexts">Paratext-sets</h2>
<p>A paratext-set is everything printed around a translated text in which the translation is reflected on: the title
page, dedications, prefaces in the broad sense (Vorrede, Vorwort, Einleitung, An den Leser), and notes or postfaces
gathered at the end. A translator's own preface is always kept; anyone else's only where it speaks of the translation.</p>
<h2>How sure is a record?</h2><p>{e(SIGNS)}. Flags on a set:</p><ul>{legend}<li>? A reader reported a problem</li><li>● Checked by [name], [date]</li></ul>
<p>Where sources disagree, every reading is kept with its sign and source; the page shows one by a fixed rule
(● before ◇ before ○, then the newest) and says how many readings there are.</p>
<h2>What is here</h2><p>{c["sets"]:,} paratext-sets: {", ".join(f"{k} {v:,}" for k, v in c["sets_by_catalogue"].items())}.
Built {e(rel["built"])} from the inputs listed in the <a href="/data/release.json">release file</a>.</p>
<h2 id="places">Places of printing</h2><p>The map takes the place of printing from the catalogue record (for the
Messkataloge, a language model's reading of the entry ○) and matches it to our gazetteer of {rel["counts"].get("places", 0):,}
places, drafted by hand with approximate coordinates and not yet checked against GeoNames or the World Historical
Gazetteer ○. A book with several places counts at the first. A false imprint with the real place given counts at the
real place; one without it, the formula “Frankfurt und Leipzig” (often used for books printed elsewhere), places we
have not identified (often misread in our OCR of the Messkataloge) and records with no place stay off the map and are
counted beneath it. {rel["counts"].get("sets_on_map", 0):,} of the {c["sets"]:,} sets are on the map now.</p>
<h2 id="who">Who did what</h2><p>Each set page has a “Who did what” panel: the record, the copy, whose OCR the text is
(the library's, the Internet Archive's, or ours), which model found each part and with which prompt and run, whether
its quote was found in the text, how each part's start and end were set (by the rules or by a model whose limits passed
the quote check), why the part is kept, how the title page was found, and whether a person has checked the set.</p>
<h2>Indigenous data</h2><p>Where movements involve Indigenous languages, above all in missionary translation, we follow
the CARE principles: records can be withheld from display, and communities' wishes come before completeness.</p>"""
    return shell("Methods", body, "me")


def page_about() -> str:
    body = f"""<h1>About</h1><p class="lede">Transparatext is a research resource on what translators said about
translating, built by David Kretz. This is a private preview: the data are still being checked and will change.</p>
<p>Contact: <a href="mailto:{CONTACT}">{CONTACT}</a>. Data CC BY 4.0, code MIT.</p>"""
    return shell("About", body, "a")


# ------------------------------------------------------------------------------------------------------------- main

def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def load_shards(d: Path) -> list:
    out = []
    for f in sorted(d.glob("[0-9][0-9][0-9].json")):
        x = json.loads(f.read_text(encoding="utf-8"))
        out.extend(x if isinstance(x, list) else x.items())
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", type=Path, default=EXPORT)
    ap.add_argument("--out", type=Path, default=DIST)
    ap.add_argument("--pagefind", action="store_true", help="run Pagefind on the result (npx)")
    ap.add_argument("--serve", action="store_true", help="serve the result on localhost:8000 afterwards")
    a = ap.parse_args()
    t0 = time.time()
    print("$0 (no model calls)")
    X = a.export
    rel = json.loads((X / "release.json").read_text(encoding="utf-8"))
    mv = json.loads((X / "movements.json").read_text(encoding="utf-8"))
    sets = load_shards(X / "sets")
    texts = dict(load_shards(X / "texts"))
    persons = {p["key"]: p for p in load_shards(X / "persons")}
    if a.out.exists():
        shutil.rmtree(a.out)
    out = a.out
    shutil.copytree(HERE / "static", out / "static")
    shutil.copytree(X, out / "data")
    write(out / "index.html", page_home(mv, rel))
    for m in mv:
        if m["status"] == "open":
            write(out / "m" / m["alias"] / "index.html", page_movement(m, rel))
    write(out / "browse" / "index.html", page_browse())
    write(out / "read" / "index.html", page_read())
    write(out / "methods" / "index.html", page_methods(rel))
    write(out / "about" / "index.html", page_about())
    write(out / "404.html", shell("Not found", "<h1>Not found</h1><p><a href='/'>Home</a></p>"))
    for i, s in enumerate(sets, 1):
        write(out / "set" / s["id"] / "index.html", page_set(s, texts[s["id"]], persons))
        if i % 2000 == 0:
            print(f"  {i:,}/{len(sets):,} set pages")
    for p in persons.values():
        write(out / "person" / person_slug(p["key"]) / "index.html", page_person(p))
    # one rewrite rule: every page and line address of a set → the reading view (Cloudflare _redirects, 200 = rewrite)
    write(out / "_redirects", "/set/:id/:page/:line /read/ 200\n/set/:id/:page /read/ 200\n")
    write(out / "_headers", "/*\n  X-Robots-Tag: noindex\n")
    no_hosted_images(out)
    if a.pagefind:
        subprocess.run(["npx", "-y", PAGEFIND, "--site", str(out), "--force-language", "de"], check=True)   # one index: German texts, English pages
    files = sum(1 for f in out.rglob("*") if f.is_file())
    kinds = Counter(f.relative_to(out).parts[0] for f in out.rglob("*") if f.is_file())
    print(f"{files:,} files ({', '.join(f'{k} {v:,}' for k, v in kinds.most_common())}) → "
          f"{out} in {time.time() - t0:.0f} s")
    if a.serve:
        serve(out)


def serve(out: Path, port: int = 8000) -> None:
    """A local server that applies the reading view's rewrite rule as the host does."""
    import functools
    import http.server
    import re

    class H(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path):
            if re.match(r"^/set/[^/]+/p\d+(/l\d+)?/?$", path.split("?")[0]):
                path = "/read/index.html"
            return super().translate_path(path)

        def log_message(self, *a):
            pass

    print(f"http://localhost:{port}")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(H, directory=str(out))).serve_forever()


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
