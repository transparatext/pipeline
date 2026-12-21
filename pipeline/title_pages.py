"""The title page of a copy, told by its profile and by the record's own catalogue data (D76, 2026-12-14).

A title page names the work, its author and often the translator, and ends in an imprint: place, publisher, year
("Leipzig, bey Weidmanns Erben und Reich, 1772."). The catalogue record of the very copy we read gives the same facts,
so the title page is the front page that matches the record best. `score` gives each page points for:

- the catalogue title's words (its first ten content words; five-letter prefixes, for OCR) and the names in the
  record (author, translator: surnames of four letters or more);
- the catalogue's place and publisher;
- the record's year (Arabic or Roman, "M. DCC. LXXII."), any other printing year, or an OCR-damaged year
  ("179%", "17S2");
- an imprint word ("verlegt", "gedruckt", "bey", "zu finden") and a translation phrase ("aus dem Französischen",
  "übersetzt", "verdeutscht", "traduit");
- the shape: short lines (≤ 4.5 words a line: 90% of 1,854 VD18 title pages, 10% of preface pages); long lines,
  more than 150 words and above all more than 250 (running text) lose points, and on such a page title words,
  imprint and translation words count half (a preface names its work and says "übersetzt");

and loses points for a dedication's address ("Durchlauchtigster", "Ew. Hochwohlgeb."), a preface heading on the
first lines, and a library stamp. `choose` takes the best page above MIN_SCORE among the pages before the first
block (the earliest of equal ones); a half-title (title words only) loses to the full title page by its imprint.

Measured before use (2026-12-14, `scripts/title_page_eval.py`, $0): see `reports/title_pages.md`.
Pure functions; tests in tests/test_title_pages.py.
"""
from __future__ import annotations

import re
import unicodedata

MIN_SCORE = 6.0        # a page below this is not taken for the title page (the catalogue title stands in)
STRONG = 10.0          # a page at or above this ends a forward read early (`read_front`): the title page is found
MAX_WORDS = 250        # more words than this: a page of running text, not a title page
FRONT_MAX = 20         # pages read at most before the first block (and among the first pages of the scan)

TITLE_STOP = {
    "aber", "oder", "nebst", "sowohl", "auch", "dieser", "diese", "dieses", "einer", "eines", "einem", "welche",
    "welcher", "durch", "nach", "über", "uber", "unter", "einige", "einigen", "erster", "ersten", "zweyter", "theil",
    "band", "teil", "herrn", "herren", "nebst", "samt", "sammt", "aus", "dem", "den", "der", "die", "das", "und",
    "von", "zum", "zur", "with", "the", "les", "des", "par", "pour", "avec", "sive", "seu", "cum", "quae", "eine",
    "einen", "neue", "neuen", "auflage", "ausgabe", "vermehrt", "verbessert", "uebersetzt", "übersetzt", "aus",
    "französischen", "englischen", "lateinischen", "italienischen", "frantzösischen", "teutsche", "deutsche",
}
NAME_STOP = TITLE_STOP | {"johann", "johannes", "christian", "friedrich", "gottfried", "georg", "heinrich", "carl",
                          "karl", "jean", "jacques", "pierre", "ludwig", "wilhelm", "august", "christoph", "philipp",
                          "samuel", "daniel", "david", "jacob", "joseph", "franz", "anton", "peter", "paul", "andreas",
                          "michael", "ernst", "gottlieb", "gotthold", "traugott", "sigmund", "conrad", "adam",
                          "doctor", "magister", "professor", "prediger", "pfarrer", "herausgegeben", "übersetzt",
                          "uebersetzt", "verfasser", "anonym", "s.l", "sine", "loco"}

IMPRINT = re.compile(r"ge[dt]ru[ckd]|[bv]erleg|[bv]erlag|zu finden|auf kosten|buchhandl|handlung|druckerey|"
                     r"typis|apud|impensis|sumptibus|chez|imprim|libraire|printed|\bfor\b.{0,30}\bsold\b")
BEY = re.compile(r"^\W*(?:\w+\W+){0,3}be[yi]\b")    # "Leipzig, bey Weidmanns Erben": "bey" early in a short line
TRANSLATED = re.compile(r"aus dem \w+(?:schen|nischen)|\w+(?:sche[nr]?|nischen) (?:sprache|original)|[üu]e?ber[sſf]e[tzſ]+t|"
                        r"[üu]e?bertragen|verdeutscht|vert[eu]u?tscht|verdolmetscht|in das (?:teutsche|deutsche)|ins (?:teutsche|deutsche)|"
                        r"traduit|translated|übersetzung|uebersetzung")
DEDICATION = re.compile(r"durchl[aä]ucht|hochwohlgeb|hochgeb[oh]|hochedelgeb|hochwürd|hochwuerd|gnädig|gnaedig|"
                        r"\bew\s*\.|\beure?r?\b|allerunterth|unterth[aä]n|gehorsamst|magnific|excellenz|majest[aä]t")
PREFACE_HEAD = re.compile(r"^\W*(?:vorrede|vorbericht|vorerinnerung|vorwort|an den leser|zuschrift|zueignung|"
                          r"einleitung|nachricht|préface|preface|avertissement|dedication)\b")
STAMP = re.compile(r"bibliot|staatsbibl|sub g[oö]ttingen|\(c\) hab|digitized|digitalisiert|urn:nbn|dfg|"
                   r"ex bibliotheca|biblioth[eè]que")
ROMAN = re.compile(r"\bM[\s.,]*(?:[DCLXVIↃ][\s.,]*){2,14}", re.I)
YEAR = re.compile(r"(?<!\d)1[4-8]\d\d(?!\d)")
YEAR_OCR = re.compile(r"(?<![\w%])1[4-8][\dOoSl%§&ſI]{2}(?![\w%])")    # "179%", "17S2", "176o": a damaged year


def norm(t: str) -> str:
    t = unicodedata.normalize("NFC", t.replace("ͤ", "e")).replace("ſ", "s").replace("ß", "ss").lower()
    return t.replace("ue", "ü").replace("oe", "ö").replace("ae", "ä").replace("ů", "ü")


def toks(t: str, n: int = 4) -> list[str]:
    return re.findall(r"[^\W\d_]{%d,}" % n, norm(re.sub(r"-\s*\n\s*", "", t)))


def roman(s: str) -> int | None:
    """The value of a Roman numeral ("M. DCC. LXXII." → 1772); None if it is not one."""
    s = re.sub(r"[\s.,]", "", s.upper()).replace("Ↄ", "D")
    val = {"M": 1000, "D": 500, "C": 100, "L": 50, "X": 10, "V": 5, "I": 1}
    if not s or any(c not in val for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        v = val[c]
        total += -v if i + 1 < len(s) and val[s[i + 1]] > v else v
    return total


def years(text: str) -> set[int]:
    """Printing years on a page: Arabic and Roman (1450–1899)."""
    out = {int(y) for y in YEAR.findall(text)}
    for m in ROMAN.finditer(text):
        v = roman(m.group(0))
        if v and 1450 <= v <= 1899:
            out.add(v)
    return {y for y in out if 1450 <= y <= 1899}


def imprint_parts(imprint: str) -> tuple[list[str], list[str]]:
    """Place and publisher words of a catalogue imprint ("Leipzig; Altenburg: Grosse, Johann, 1765")."""
    head = re.sub(r",?\s*1[4-9]\d\d\s*$", "", imprint or "")
    place, _, pub = head.partition(":")
    pw = [w for w in toks(place) if w not in {"s.l", "sine", "loco", "und"}]
    uw = [w for w in toks(pub) if w not in NAME_STOP and w not in {"erben", "witwe", "wittwe", "sohn", "buchhandlung",
                                                                   "verlag", "handlung", "compagnie", "comp"}]
    return pw, uw


def names(resp: str, extra: str = "") -> list[str]:
    """Surnames from the responsibility statement and the record's persons ("Saurin, Jacques | Mosheim, J. L.")."""
    out = []
    for part in re.split(r"[|;]", extra or ""):
        sur = part.split(",")[0]
        out += [w for w in toks(sur) if w not in NAME_STOP]
    for m in re.finditer(r"(?:von|by|par|durch)\s+(?:[A-Z][\w.]*\s+){0,3}([A-ZÄÖÜ][\wäöüſ]{3,})", resp or ""):
        w = norm(m.group(1))
        if w not in NAME_STOP:
            out.append(w)
    return list(dict.fromkeys(out))[:6]


def hit(words: list[str], page: set[str]) -> int:
    return sum(1 for w in words if w in page or (len(w) > 5 and any(p[:5] == w[:5] for p in page)))


def score(text: str, cat: dict) -> tuple[float, list[str]]:
    """Points for one page as the title page of the record `cat` (title, resp, imprint, year, names); with reasons."""
    if not text or not text.strip():
        return -99.0, ["empty"]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    n = len(text.split())
    if n < 6:
        return -99.0, ["too_few_words"]
    low = norm(text)
    page = set(toks(text))
    s, why = 0.0, []

    wpl = n / max(len(lines), 1)
    long_ = n > 150 or wpl > 7         # running text: words that a title page has can be there by chance
    tw = [w for w in dict.fromkeys(toks(cat.get("title") or "")) if w not in TITLE_STOP][:10]
    if tw:
        h = hit(tw, page)
        pts = min(6.0, 2.0 * h) if h >= 2 or h / len(tw) >= 0.5 else (1.0 if h else 0.0)
        pts = pts / 2 if long_ else pts
        s += pts
        if pts:
            why.append(f"title {h}/{len(tw)}")
    nm = names(cat.get("resp") or "", cat.get("names") or "")
    if nm and (h := hit(nm, page)):
        s += min(3.0, 2.0 * h)
        why.append(f"names {h}")
    pw, uw = imprint_parts(cat.get("imprint") or "")
    if pw and hit(pw, page):
        s += 2.0
        why.append("place")
    if uw and hit(uw, page):
        s += 1.5
        why.append("publisher")
    ys, y = years(text), cat.get("year")
    if y and any(abs(v - int(y)) <= 1 for v in ys):
        s += 3.0
        why.append("year")
    elif ys:
        s += 1.5
        why.append("a_year")
    elif YEAR_OCR.search(text):
        s += 1.0
        why.append("damaged_year")
    if IMPRINT.search(low) or any(BEY.search(norm(ln)) and len(ln.split()) <= 8 for ln in lines):
        s += 1.0 if long_ else 2.0
        why.append("imprint_word")
    if TRANSLATED.search(low):
        s += 1.0 if long_ else 2.0
        why.append("translated")

    if n > MAX_WORDS:
        s -= 5.0
        why.append("running_text")
    elif wpl <= 4.5:
        s += 2.0
        why.append("short_lines")
    elif wpl <= 6:
        s += 0.5
        why.append("shortish_lines")
    elif wpl > 7:
        s -= 2.0
        why.append("long_lines")
    if 150 < n <= MAX_WORDS:
        s -= 2.0
        why.append("many_words")
    ded = {m.group(0)[:6] for m in DEDICATION.finditer(low)}
    if len(ded) >= 2:                  # an address ("Ew. Hochwohlgeb. … unterthänigster"); one such word is often an
        s -= 3.0                       # office on the title page ("Hochfürstl. … Leib-Medici", "Königl. Majestät")
        why.append("dedication")
    elif ded:
        s -= 1.0
        why.append("dedication_word")
    if any(PREFACE_HEAD.search(norm(ln)) for ln in lines[:2]):
        s -= 4.0
        why.append("preface_head")
    if STAMP.search(low) and n < 30 and not tw:
        s -= 2.0
        why.append("stamp")
    return s, why


def choose(texts: dict[int, str], cat: dict) -> tuple[int | None, float, list[str]]:
    """The title page among `texts` (page → text): the best score at or above MIN_SCORE, the earliest of equals."""
    best = (None, MIN_SCORE - 1e-9, [])
    for p in sorted(texts):
        sc, why = score(texts[p] or "", cat)
        if sc > best[1]:
            best = (p, sc, why)
    return best if best[0] is not None else (None, 0.0, [])


def front_pages(first_block: int) -> list[int]:
    """The pages a title page is looked for on: the FRONT_MAX pages before the first block, then (for a block deep
    in the scan: a second volume bound in) the scan's first FRONT_MAX pages."""
    hi = max(first_block, 0)
    near = list(range(max(0, hi - FRONT_MAX), hi))
    return near + [p for p in range(0, min(hi, FRONT_MAX)) if p not in near]   # in reading order: near the block first


def read_front(get, first_block: int, cat: dict, have: set[int] | None = None,
               stop_early: bool = False) -> tuple[int | None, float, list[str], int]:
    """Read the front pages in order (`get(page)` → text; pages in `have` cost nothing) and choose the title page.
    With `stop_early`, a page scoring STRONG ends the read once the page after it is read too (a half-title before
    the full title page): saves MDZ requests. Returns (page, score, reasons, pages read that were not in `have`)."""
    have, texts, new = have or set(), {}, 0
    strong_at = None
    for p in front_pages(first_block):
        if strong_at is not None and p > strong_at + 1:
            break
        texts[p] = get(p) or ""
        new += p not in have
        if stop_early and strong_at is None and score(texts[p], cat)[0] >= STRONG:
            strong_at = p
    page, sc, why = choose(texts, cat)
    return page, sc, why, new
