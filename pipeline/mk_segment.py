"""M2 step 1: find translation signals in the Messkatalog page OCR and cut a window of lines
around each, for the model to segment (return the line range of the whole entry) and classify.

    uv run python -m pipeline.mk_segment            # writes cache/mk/windows.jsonl + a summary

Each window: catalogue, numbered lines (with page numbers), and which lines carry a signal.
Windows are regenerable in seconds, so they live in cache/ (git-ignored), not in git.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.llm import CACHE, ROOT

OCR = ROOT / "data" / "raw" / "messkataloge_ocr"
OUT = CACHE.parent / "mk" / "windows.jsonl"

BEFORE, AFTER = 10, 6   # lines of context around a signal line
MAX_WINDOW = 40         # longer merged windows are split

# --- translation signals, tolerant of Fraktur OCR (ſ/f/s, ß/ſ/g/h/k for t or z, Ue/Ü) ---------
_S = "[sſf]"
LANG = (r"(?:Fran[zſ]|Franz|Frz|Engl|Lat|Griech|Gr\.|Ital|Span|Holl|Niederl|Hol\.|Dän|Daen|Schwed|"
        r"Ruſſ|Russ|Poln|Pohl|Böhm|Hebr|Arab|Türk|Pers|Portug|Ungar|Isländ|Islaend|Sanskr|Chines|"
        r"Norweg|Altnord|Neugriech|Syr|Chald|Sclav|Slav|Wend|Lett|Litt|Finn|Ind|Altfranz|Altengl|Provenç|"
        r"Provenz|Catal|Orig|Urtext|Urſchrift)")
SIGNALS = [
    # no leading \b: also catches compounds (Bibelübersetzung); "ch" for OCR-garbled "Ueberschung"
    ("verb_uebersetzen", rf"(?i)(?:[üu]e?|ue)ber{_S}(?:e[tzßſfgkh]{{1,2}}|ch)(?:t|un|en|er|e|\b)"),
    ("verb_uebertragen", r"(?i)\b(?:[üu]e?|ue)bertr[aä]g"),
    ("verb_verdeutschen", rf"(?i)\bver[dt]eut{_S}?ch|\bverdolmet{_S}?ch"),
    ("ins_deutsche", rf"(?i)\bin['’]?{_S}\s+(?:das\s+|die\s+)?(?:hoch[\s-]?)?[dt]eut{_S}?ch"),
    ("aus_dem_sprache", rf"\b(?:[Aa]us|[Nn]ach)\s+(?:de[mnr]|d\.)\s+{LANG}"),
    ("a_d_sprache", rf"\b[AaUu]\.\s?d\.\s?{LANG}"),
    ("latin", r"(?i)\bgermanice\b|in\s+linguam\s+germ|\b(?:e|ex)\s+(?:gallico|anglico|graeco|italico|"
              r"hispanico|belgico)\b|latine\s+(?:versa|redd)|\bverſio|\bversio\b"),
    ("french_english", r"(?i)\btradui[tc]|\btraduction|\btranslat(?:ed|ion)\b"),
]
SIGNAL_RE = [(name, re.compile(p)) for name, p in SIGNALS]

# Supplement 2 (2026-11-29, session 6; David approved the list): signal families the v1 SIGNALS miss, from an audit
# of all 18 M words of the catalogue OCR (reports/mk_signal_audit.md). Kept separate so the v1 windows (and pass A
# on them) stay reproducible; the supplement windows cover only lines that are signals under these rules but not
# under SIGNALS and lie in no entry range pass A already decided (see --supplement). Recall over precision: every
# line still goes through pass A, which decides.
_W = r"[A-Za-zÄÖÜäöüßſ]"
LANG2 = (r"(?:Fran[tz]?[zſ]|Frantz|Franz|Frz|Fr\.(?!\s*-?\s*Wilh)|Engl|Eng[l!1]|Lat|Griech|Gr\.|[IJ]tal|Span|Holl|"
         r"Niederl|Dän|Daen|Schwed|Ru[sſ]{1,2}|Poln|Pohl|Böhm|Hebr|Arab|Türk|Pers|Portug|Ungar|Isl[äa]nd|Sanskr|"
         r"Chines|Norweg|Neugriech|Syr|Chald|Slav|Sclav|Wend|Lett|Litt|Finn|Indi[sſ]ch|W[äa]l[sſf]ch|Wel[sſf]ch|Japan|"
         r"Armen|[AÄ]e?thiop|Kopt|[CK]roat|Serb|Wal+ach|Schott|G[äa]l|Celt|Kelt|Mag[iy]ar|Estn|Altfranz|Altengl|"
         r"Provenz|Provenç|Catal|Orig|Ur[sſ]chr)")
LANGWORD = (r"(?:[dt]eut[sſf]ch|latein|lateini[sſ]ch|franz|frantz|frz|engl|[ij]tal|holl|niederl|dän|daen|[sſ]chwed|"
            r"ru[sſ]{1,2}|poln|pohln|böhm|griech|[sſ]pan|ungar|hebr|arab|türk|portug|wäl[sſ]ch|wel[sſ]ch)\w*")
VERB = (r"(?:gebracht|getragen|gesetzt|versetzt|übersetzt|überſetzt|uberſetzt|übertragen|gegeben|verdeutscht|"
        r"verteutscht|transferirt|translatirt)")
SIGNALS_SUPP2 = [
    # abbreviations: "übers. v.", OCR "überf.", "übs.", and without a period at a word start ("Uebers, u. erläutert")
    ("abbrev_uebers", rf"(?i)(?:[üu]e?|ue)ber{_S}\.|(?:[üu]e?|ue)ber{_S}e?[tzß]?\.\s*v(?:on|\.)|\b[üu]b{_S}\.|"
                      rf"(?:(?<=\s)|^)(?:[Üü]|Ue|ue)ber{_S}(?:[,;]|\s*$|\s+v(?:on|\.)\s|\s+u\.\s|\s+und\s)"),
    ("abbrev_uebertr", r"(?i)(?:(?<=\s)|^|(?<=[(,]))(?:[üÜ]|Ue|ue|U|N)e?bertr(?:\.|ag|äg|\s*$)"),
    ("deutsch_von", rf"(?i)\b[dt]eut{_S}ch\s+(?:v(?:on|\.)\s|bearb|herausg|mit\s+Anm|nach\s)|\bdeut{_S}che\s+(?:Ausg|"
                    rf"Bearb|Ueber|Über)|\bin\s+deut{_S}cher\s+(?:Ueber|Über|Sprache|Bearb|Nachbild|Prosa|Ver[sſ])"),
    ("ins_sprache", rf"(?i)\bin['’]?{_S}\s+(?:das\s+|die\s+|den\s+)?(?:hoch[\s-]?)?{LANGWORD}|"
                    rf"\bin\s+(?:das|die|den)\s+(?:hoch[\s-]?)?{LANGWORD}|"
                    rf"\bin\s+(?:[dt]eut{_S}che|lateini{_S}che|franzö{_S}i{_S}che)\s+(?:Ver{_S}e|Reime|Sprache|Prosa)"),
    ("lang_verb", rf"(?i)\b{LANGWORD}\s+(?:\w+\s+){{0,2}}{VERB}|\b{VERB}\s+(?:\w+\s+){{0,1}}(?:ins|in\s+das|in\s+die)\b"),
    ("adaptation", r"(?i)\bfre[iy]\s+(?:nach|bearb|übertr|übers|überſ|uebers)|\bnach\s+de[mnr]\s+\w+\.?\s+(?:frei|bearb)|"
                   r"\bnachgeahmt|\bnachahmung|\bnachgebildet|\bnachbildung|\bumgearbeitet\s+nach|\bbearbeitet\s+nach"),
    ("aus_dem_variants", rf"\b(?:[Aa]u[sſß]|[Aa]ns|[Nn]ach)\s+(?:de[mnr]|d\.|deni|bem|dein|dcm)\s*{LANG2}"),
    ("a_d_variants", rf"\b[AaUu]\.\s?[dbo]\.\s?{LANG2}"),
    ("verteutsch_ocr", r"(?i)\bver[dt]e[üuů]t[sſf]?ch|\bge?dolmet[sſf]ch(?:et|t)"),
    ("latin", r"(?i)latin[eè]\s+(?:reddit|vers|convers|translat|vertit|fecit|donat)|in\s+(?:linguam\s+)?latin(?:am|um)\s+"
              r"(?:sermonem\s+)?(?:translat|vers|convers|transtul)|(?:graec[eè]|gr\.)\s+(?:et|&|cum)\s+lat|"
              r"interpretatione\s+lat|cum\s+(?:versione|interpretatione)|\binterprete\s+[A-Z]|\b(?:e|ex)\s+(?:gallico|"
              r"anglico|graeco|italico|hispanico|belgico|germanico|hebraeo|hebraico|arabico|syriaco|danico|suecico|"
              r"polonico)|translat(?:us|a|um|ae|æ|i|io|ione)\b|germanic[eè]\s+(?:reddit|vers)|\bvertit\b|\btranstulit\b|"
              r"\bconversus\b|\bconversa\b"),
    ("other_languages", r"(?i)\bover[sſ]at|\böfver[sſ]att|\bofver[sſ]att|\bvertaald|\bvertaling|\bovergezet|\btradott|"
                        r"\btraduzion|\btraducid|\btraducci|\btraduct\.|\btrad\.\s|\bprzetłum|\bpřelož"),
]
SUPP2_RE = [(name, re.compile(p)) for name, p in SIGNALS_SUPP2]
SUPP_NAME, SUPP_RE = "supp2", SUPP2_RE
OUT_SUPP = CACHE.parent / "mk" / f"windows_{SUPP_NAME}.jsonl"
PAGE_RE = re.compile(r"^\{(\d+)\}\s*$")


@dataclass
class Window:
    catalogue: str
    start: int                      # index of the first line in the catalogue's line list
    lines: list = field(default_factory=list)   # (line_index, page, text)
    signal_lines: set = field(default_factory=set)

    def to_json(self) -> dict:
        return {"window_id": f"{self.catalogue}:{self.start}", "catalogue": self.catalogue,
                "lines": [{"i": i, "page": p, "text": t} for i, p, t in self.lines],
                "signal_lines": sorted(self.signal_lines)}


def read_catalogue(path: Path) -> list[tuple[int, int, str]]:
    """(line_index, page, text) for every text line; page markers are consumed."""
    out, page = [], 0
    for i, line in enumerate(path.read_text(encoding="utf-8").split("\n")):
        m = PAGE_RE.match(line)
        if m:
            page = int(m.group(1))
            continue
        if line.strip():
            out.append((i, page, line.rstrip()))
    return out


def signals(text: str) -> list[str]:
    return [name for name, rx in SIGNAL_RE if rx.search(text)]


def joined(a: str, b: str) -> str:
    """Two consecutive lines as one string: hyphenated breaks rejoined ("über-" + "setzt")."""
    a = a.rstrip()
    return a[:-1] + b.lstrip() if a.endswith(("-", "=", "¬")) else a + " " + b.lstrip()


def signal_line_indices(lines: list) -> list[int]:
    """Lines carrying a signal, including signals split across a line break
    ("Aus dem" | "Franzöſiſchen"): then both lines are marked."""
    hits = set()
    for k, (_, _, t) in enumerate(lines):
        if signals(t):
            hits.add(k)
        if k + 1 < len(lines):
            pair = signals(joined(t, lines[k + 1][2]))
            if pair and not signals(lines[k + 1][2]) and not signals(t):
                hits.update((k, k + 1))
    return sorted(hits)


def windows_for(catalogue: str, lines: list) -> list[Window]:
    hits = signal_line_indices(lines)
    spans = []
    for k in hits:
        a, b = max(0, k - BEFORE), min(len(lines), k + AFTER + 1)
        if spans and a <= spans[-1][1]:
            spans[-1][1] = b
            spans[-1][2].append(k)
        else:
            spans.append([a, b, [k]])
    out = []
    for a, b, ks in spans:
        for s in range(a, b, MAX_WINDOW):
            e = min(b, s + MAX_WINDOW)
            w = Window(catalogue, lines[s][0], lines[s:e])
            w.signal_lines = {lines[k][0] for k in ks if s <= k < e}
            if w.signal_lines:
                out.append(w)
    return out


def supp_signals(text: str) -> list[str]:
    return [name for name, rx in SUPP_RE if rx.search(text)]


def supplement() -> None:
    """Windows around lines that only the supplement rules catch (no v1 signal on the line or across its breaks)
    and that lie in no entry range pass A already decided (data/interim/mk_entries_bounded_v1.csv). Window ids are
    prefixed "s2:" so they never clash with v1 ids."""
    import pandas as pd
    bounded = ROOT / "data" / "interim" / "mk_entries_bounded_v1.csv"
    if not bounded.exists():
        raise SystemExit("run  uv run python -m pipeline.mk_bounds  first")
    b = pd.read_csv(bounded, dtype=str, usecols=["catalogue", "start_line", "end_line"], low_memory=False).dropna()
    decided: dict[str, set] = {}
    for c, s0, e0 in zip(b.catalogue, b.start_line.astype(int), b.end_line.astype(int)):
        decided.setdefault(c, set()).update(range(s0, e0 + 1))
    n_win = n_sig = 0
    by_dec: dict[str, int] = {}
    OUT_SUPP.parent.mkdir(parents=True, exist_ok=True)
    with OUT_SUPP.open("w", encoding="utf-8") as f:
        for path in sorted(OCR.glob("*.txt")):
            lines = read_catalogue(path)
            v1 = decided.get(path.stem, set())
            hits = []
            for k, (i, _, t) in enumerate(lines):
                if i in v1 or signals(t) or not supp_signals(t):
                    continue
                prev = lines[k - 1][2] if k else ""
                nxt = lines[k + 1][2] if k + 1 < len(lines) else ""
                if signals(joined(prev, t)) or signals(joined(t, nxt)):
                    continue
                hits.append(k)
            spans = []
            for k in hits:
                a, b = max(0, k - BEFORE), min(len(lines), k + AFTER + 1)
                if spans and a <= spans[-1][1] and b - spans[-1][0] <= MAX_WINDOW:
                    spans[-1][1] = b
                    spans[-1][2].add(k)
                else:
                    spans.append([a, b, {k}])
            for a, b, ks in spans:
                w = Window(path.stem, a, lines[a:b], {lines[k][0] for k in ks})
                js = w.to_json()
                js["window_id"] = "s2:" + js["window_id"]
                f.write(json.dumps(js, ensure_ascii=False) + "\n")
                n_win += 1
                n_sig += len(ks)
                by_dec[path.stem[:3] + "0s"] = by_dec.get(path.stem[:3] + "0s", 0) + len(ks)
    print(f"supplement {SUPP_NAME}: {n_sig} new signal lines in {n_win} windows -> {OUT_SUPP}")
    print("by decade:", dict(sorted(by_dec.items())))


def main() -> None:
    import sys
    if "--supplement" in sys.argv:
        return supplement()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    n_win = n_sig = n_lines = 0
    by_signal: dict[str, int] = {}
    with OUT.open("w", encoding="utf-8") as f:
        for path in sorted(OCR.glob("*.txt")):
            lines = read_catalogue(path)
            n_lines += len(lines)
            for w in windows_for(path.stem, lines):
                f.write(json.dumps(w.to_json(), ensure_ascii=False) + "\n")
                n_win += 1
                n_sig += len(w.signal_lines)
                for j, (i, _, t) in enumerate(w.lines):
                    if i in w.signal_lines:
                        nxt = w.lines[j + 1][2] if j + 1 < len(w.lines) else ""
                        for s in signals(t) or signals(joined(t, nxt)):
                            by_signal[s] = by_signal.get(s, 0) + 1
    print(f"{n_lines} text lines; {n_sig} signal lines in {n_win} windows -> {OUT}")
    print("signal lines by type (a line can have several):", by_signal)


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
