"""Boundary fixes after the rules and the bounds model (D69, 2026-12-14; `reports/tp_bounds_qc.md`). $0: page text
only, no model calls; the bounds model's inputs are unchanged, so a `tp_texts --redo` reuses its cached answers.

A random sample of 45 sets read with the pages around them found four kinds of error the earlier steps leave
(`data/interim/tp_bounds_audit_claude_v1.csv`). Each step here reads what an early-modern page already says:

1. **Start: look back** (`look_back`). The page before a block's first page continues into it: its last word, the
   catchword, is one of the first page's first words (or the page ends in a hyphen). The bounds model misses this
   because the continuation page carries a running head ("Vorrede.") that looks like a heading (9 of 45 late starts).
   A catchword that is a heading word ("Vorrede", "Lectori") marks the next section, not a continuation.
2. **Stop headings** (`cut_stops`). An approbation, imprimatur, privilege, protestation, index, register or table of
   contents at a page's top ends the block (VD17 above all); so does a running head that repeats the work's title
   (the main text). Applied after the model too: it extended past such pages (S29: contents and main text).
3. **Gaps and run-ons** (`fill_gaps`, `run_on`). A gap of up to GAP_MAX pages between two blocks is filled where
   every page break in it continues (catchword) or the gap pages carry the block's running head; a block whose end
   is uncertain (cap, kept, the model's unverified "runs on") goes on while pages continue, up to RUN_ON_MAX.
4. **The translator's dedication** (`join_dedication`). A dedication ending on the page before the first block, whose
   last lines name the translator (catalogue), is joined as its own block (D3: the translator's dedication belongs).

Every changed block says so: `start` = `looked_back`, `end` = `stop_head` / `run_on`, `gap_filled` pages, and a
joined dedication has `end` = `joined`, `detected` = "". Pure functions are tested in tests/test_tp_refine.py.
"""
from __future__ import annotations

import re
import unicodedata

LOOK_BACK_MAX = 8     # pages a start may move back
GAP_MAX = 4           # pages between two blocks that may be filled
RUN_ON_MAX = 40       # pages an uncertain end may run on
DEDICATION_MAX = 12   # pages a joined dedication may have

# a word that opens a new section: a catchword equal to it links a section's last page to the next section's
# heading ("PHARA-" / "PHARAMUNDUS", "Vorre" / "Vorrede"), so it is a boundary, not a continuation
HEADING_WORD = re.compile(
    r"^(vor|nach|zu[eo]?ig|zus?ch|dedic|epist|lector|leser|approb|censur|imprim|facult|privil|protest|inhalt|innhalt|"
    r"regist|index|verzei|einleit|anmerk|erkl|avert|prefa|pr[eé]f|praef|admon|monit|summar|errat|druckf|cap|kap|"
    r"erst|ander|theil|teil|buch|brief|gebet|gebett|sendschr|an$)")
STOP_HEAD = re.compile(
    r"(?i)^\W{0,6}(approbati|imprimatur|censura|facultas|privileg|protestati|register\b|index\b|verzeichn[iu]|"
    r"innhalt|inhalt(?!\s+(der|dieser|des)\s+vor)|errata|druckfehler|corrigenda|summarium|catalogus)")
AUTHOR_TOP = re.compile(r"(?i)(vorrede|vorbericht|vorerinnerung|vorwort|pr[eé]face|preface|einleitung)\W{0,3}"
                        r"(des|vom|von dem|de l)\W{1,3}(verfa[sſ][sſ]ers|autors|auteur|author)")
DEDICATION_TOP = re.compile(r"(?i)zu[eo]?ignung|zu[sſ]chri[fſ]t|dedicati|widmung|epistola|hoch\W?wohl|durchl[aeä]u|"
                            r"hochgeb|wo(h)?lgeb|edelgeb|hochw[uü]rd|hochedel|gn[aä]dig|allerdurch|"
                            r"hoch\W+(vnd|und)\W+wo|^\W*(dem|den|der|denen)\b.{0,50}(herrn|herren|frau|f[uü]rst|gra[fv])")
SIGNATURE_MARK = re.compile(r"^([a-z]{1,2}\d*|[a-z]\d+|\d+|[)(*]+.*)$", re.I)   # "A2", "Az", "X3", ")(", page numbers
CATCH_WINDOW = 8      # the catchword must be among the next page's first words (running head and page number first)


def norm(w: str) -> str:
    w = unicodedata.normalize("NFKC", w).lower().replace("ſ", "s").replace("ͤ", "e")
    return re.sub(r"[^a-zäöüß]", "", w)


def tokens(text: str) -> list[str]:
    return [t for t in (norm(w) for w in (text or "").split()) if t]


def catchword(text: str) -> str:
    """The page's last real word (signature marks and numbers skipped): in these books, the catchword."""
    for w in reversed((text or "").split()):
        t = norm(w)
        if len(t) >= 2 and not SIGNATURE_MARK.match(w.strip(".,;:")):
            return t
    return ""


def continues(prev: str, cur: str) -> bool:
    """Does the text run on from page `prev` to page `cur`? The catchword is among cur's first 15 words (OCR: a
    prefix of four letters is enough) and is no heading word; or prev ends in a hyphen."""
    if not (prev or "").strip() or not (cur or "").strip():
        return False
    last = prev.split()[-1]
    hyphen = last.endswith(("-", "⸗", "=", "¬"))
    cw = catchword(prev)
    if len(cw) < 3:
        return hyphen and len(norm(last)) >= 2
    if HEADING_WORD.match(cw):
        return False
    for x in tokens(cur)[:CATCH_WINDOW]:
        if len(x) < 3:
            continue
        if x == cw or ((len(cw) >= 4 or hyphen) and x.startswith(cw)) or (len(cw) >= 4 and len(x) >= 4
                                                                         and cw[:4] == x[:4]):
            return not HEADING_WORD.match(x)
    return False


def top_lines(text: str, n: int = 3) -> list[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()][:n]


def stop_head(text: str) -> bool:
    """An approbation, privilege, index, contents … heading in the page's first three lines."""
    return any(STOP_HEAD.search(ln[:60]) for ln in top_lines(text))


def title_words(title: str) -> list[str]:
    return [w for w in dict.fromkeys(tokens(title)) if len(w) >= 5][:10]


def title_running_head(text: str, tw: list[str]) -> bool:
    """The page's first line (a running head: eight words at most) repeats at least two of the work's title words,
    and no paratext keyword is at the top: the main text's running head."""
    from pipeline.tp_texts import head_kws
    lines = top_lines(text, 2)
    if len(tw) < 2 or not lines or len(lines[0].split()) > 8 or head_kws("\n".join(lines)):
        return False
    head = tokens(lines[0])
    hit = sum(1 for w in tw if any(h[:5] == w[:5] for h in head if len(h) >= 5))
    return hit >= 2


def names_in(text: str, names: set[str]) -> bool:
    """One of the names (folded surnames) in the page's last six lines."""
    tail = tokens(" ".join([ln for ln in (text or "").splitlines() if ln.strip()][-6:]))
    return any(len(n) >= 4 and any(t[:5] == n[:5] and abs(len(t) - len(n)) <= 3 for t in tail) for n in names)


def translator_names(translators: str, resp: str) -> set[str]:
    """Surnames of the translator: the persons table's `translators` ("Wetzel, J. L."; several by " | ") and, where
    the catalogue statement says so, the name after "übersetzt von" / "durch"; for VD17 / MK records ("Author ;
    Contributor | …") the contributors. Dedicatees may be among the contributors: they appear at a dedication's top,
    not in its last lines, so they do no harm there."""
    out = set()
    for part in re.split(r"\s*[|;]\s*", translators or ""):
        if part.strip():
            out.add(norm(part.split(",")[0].split()[-1] if "," not in part else part.split(",")[0]))
    m = re.search(r"(?i)(?:[üu]e?ber[sſ]etzt|verdeutscht|[üu]bertragen|übers\.)(?:\s+\S+){0,4}?\s+(?:von|durch)\s+([^.;,]+)", resp or "")
    if m:
        out |= {norm(w) for w in m.group(1).split() if w[:1].isupper() and len(norm(w)) >= 4}
    if ";" in (resp or ""):
        for part in resp.split(";", 1)[1].split("|"):
            s = part.strip().split(",")[0]
            if s:
                out.add(norm(s.split()[-1]))
    return {n for n in out if len(n) >= 4}


_PERSONS: dict[str, dict[str, str]] = {}


def names_for(corpus: str, rid: str, resp: str) -> set[str]:
    """The translator's surnames for a record: the persons table (`pipeline.persons`, VD17 / VD18) and the
    catalogue statement (`translator_names`)."""
    if corpus not in _PERSONS:
        from pipeline.tp_texts import INTERIM
        f = INTERIM / f"persons_{corpus}_records.csv"
        if f.exists():
            import pandas as pd
            d = pd.read_csv(f, dtype=str, usecols=["record_id", "translators"]).fillna("")
            _PERSONS[corpus] = dict(zip(d.record_id, d.translators))
        else:
            _PERSONS[corpus] = {}
    return translator_names(_PERSONS[corpus].get(rid, ""), resp)


# ---------------------------------------------------------------- steps on an assembled set (in place)

def _page(get, p: int) -> str | None:
    try:
        return get(p) if p >= 0 else None
    except Exception:  # noqa: BLE001 — a page that cannot be read ends the step
        return None


def look_back(block: dict, get, barred: set[int], floor: int) -> int:
    """Move the block's start back while the page before continues into it. Returns pages added."""
    added = 0
    while added < LOOK_BACK_MAX:
        p = block["pages"][0]["page"]
        q = p - 1
        if q <= floor or q in barred:
            break
        prev = _page(get, q)
        if not prev or not continues(prev, block["pages"][0]["text"]):
            break
        block["pages"].insert(0, {"page": q, "text": prev})
        added += 1
    if added:
        block["first_page"] = block["pages"][0]["page"]
        block["start"] = "looked_back"
    return added


def cut_stops(block: dict, tw: list[str]) -> int:
    """Cut the block before its first stop page (not its first page). Returns pages removed."""
    pages = block["pages"]
    for k in range(1, len(pages)):
        t = pages[k]["text"]
        if stop_head(t) or AUTHOR_TOP.search(" ".join(top_lines(t))) or title_running_head(t, tw):
            removed = len(pages) - k
            block["pages"] = pages[:k]
            block["last_page"] = block["pages"][-1]["page"]
            block["end"] = "stop_head"
            return removed
    return 0


def _block_ok(text: str | None, tw: list[str]) -> bool:
    return bool(text and text.strip()) and not stop_head(text) and not AUTHOR_TOP.search(
        " ".join(top_lines(text))) and not title_running_head(text, tw)


def run_on(block: dict, get, barred: set[int], tw: list[str], head_kw) -> int:
    """Extend a block with an uncertain end while the text continues. Returns pages added."""
    uncertain = block.get("end") in ("cap", "kept", "model_runs_on") or (
        block.get("bounds") == "unverified" and block.get("model_end") == "runs_on"
        and block.get("end") not in ("signature",))
    if not uncertain:
        return 0
    from pipeline.tp_texts import signed
    kw = head_kw(block["pages"][0]["text"])
    added = 0
    while added < RUN_ON_MAX:
        q = block["pages"][-1]["page"] + 1
        if q in barred:
            break
        t = _page(get, q)
        if not _block_ok(t, tw):
            break
        if not (continues(block["pages"][-1]["text"], t) or (kw and head_kw("\n".join(top_lines(t, 2))) & kw)):
            break
        block["pages"].append({"page": q, "text": t})
        added += 1
        if signed(t):
            break
    if added:
        block["last_page"] = block["pages"][-1]["page"]
        block["end"] = "run_on"
    return added


def fill_gaps(blocks: list[dict], get, tw: list[str], head_kw) -> int:
    """Fill a gap of up to GAP_MAX pages between consecutive blocks where the text runs through it. Returns pages
    added. Blocks of one kind that become adjacent are merged."""
    added = 0
    k = 0
    while k < len(blocks) - 1:
        a, b = blocks[k], blocks[k + 1]
        lo, hi = a["pages"][-1]["page"], b["pages"][0]["page"]
        gap = list(range(lo + 1, hi))
        if 1 <= len(gap) <= GAP_MAX:
            texts = [_page(get, p) for p in gap]
            kw = head_kw(a["pages"][0]["text"])
            chain = [a["pages"][-1]["text"], *texts, b["pages"][0]["text"]]
            ok = all(_block_ok(t, tw) for t in texts) and all(
                continues(x, y) or bool(kw and head_kw("\n".join(top_lines(y, 2))) & kw)
                for x, y in zip(chain, chain[1:]))
            if ok:
                a["pages"] += [{"page": p, "text": t} for p, t in zip(gap, texts)]
                a["gap_filled"] = a.get("gap_filled", []) + gap
                added += len(gap)
                if a["paratext_type"] == b["paratext_type"]:
                    a["pages"] += b["pages"]
                    a["end"] = b["end"]
                    for key in ("bounds", "model_end", "model_next"):
                        if key in b:
                            a[key] = b[key]
                    blocks.pop(k + 1)
                a["last_page"] = a["pages"][-1]["page"]
                continue
        k += 1
    return added


def join_dedication(blocks: list[dict], get, floor: int, names: set[str], tw: list[str]) -> int:
    """Join the translator's dedication that ends just before the first block. Returns pages added."""
    if not names or not blocks:
        return 0
    from pipeline.tp_texts import signed
    first = blocks[0]["pages"][0]["page"]
    if blocks[0]["paratext_type"] == "dedication":
        return 0
    last = _page(get, first - 1)
    if first - 1 <= floor or not last or not (names_in(last, names) or signed(last)) or not names_in(last, names):
        return 0
    pages = [(first - 1, last)]
    while len(pages) < DEDICATION_MAX:
        p = pages[0][0]
        if DEDICATION_TOP.search(" ".join(top_lines(pages[0][1], 2))):
            break
        q = p - 1
        t = _page(get, q)
        if q <= floor or not t or not _block_ok(t, tw):
            return 0
        pages.insert(0, (q, t))
    else:
        return 0
    if not DEDICATION_TOP.search(" ".join(top_lines(pages[0][1], 2))):
        return 0
    blocks.insert(0, {"first_page": pages[0][0], "last_page": pages[-1][0], "detected": "",
                      "paratext_type": "dedication", "writer_role": "translator", "tp_proper": False,
                      "end": "joined", "start": "joined", "pages": [{"page": p, "text": t} for p, t in pages]})
    back = look_back(blocks[0], get, set(), floor)     # an address term inside the text is not its top
    if back:
        blocks[0]["start"] = "joined"
    return len(pages) + back


def refine(s: dict, get, title: str = "", names: set[str] | None = None) -> dict:
    """Apply the four steps to an assembled set (in place) and return counts. `get(p)` -> page text or None."""
    from pipeline.tp_texts import head_kws
    blocks = s["blocks"]
    if not blocks:
        return {}
    tw = title_words(title)
    tp = (s.get("title_page") or {}).get("page")
    floor = tp if tp is not None and tp < blocks[0]["pages"][0]["page"] else -1
    n = {"looked_back": 0, "stop_head": 0, "gap": 0, "run_on": 0, "dedication": 0}
    for b in blocks:
        n["stop_head"] += cut_stops(b, tw)
    n["gap"] += fill_gaps(blocks, get, tw, head_kws)
    for i, b in enumerate(blocks):
        mine = {x["page"] for x in b["pages"]}
        barred = {x["page"] for c in blocks for x in c["pages"]} - mine
        n["looked_back"] += look_back(b, get, barred, floor)
        barred = {x["page"] for c in blocks for x in c["pages"]} - {x["page"] for x in b["pages"]}
        n["run_on"] += run_on(b, get, barred, tw, head_kws)
    n["dedication"] += join_dedication(blocks, get, floor, names or set(), tw)
    s["blocks"] = [b for b in blocks if b["pages"]]
    return n
