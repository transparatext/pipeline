"""The edit gate for model OCR cleanup (D53 (4)): the model rewrites, code vetoes ("rewrite, then veto").

    text, stats, edits = gate(raw, cleaned)

`raw` is the input the model was given (already through `m1_texts.normalize`), `cleaned` its output. Both are split
into tokens (words with their punctuation, and line breaks) and aligned. Then, per aligned stretch:

- **same** — kept;
- **inserted** words — more than `max_insert` in a row are removed (framing, invented text: "Here is the corrected
  text", a summary); shorter insertions are kept and counted;
- **deleted** words — more than `max_delete` in a row are restored from the input (dropped text, rule 8); shorter
  deletions are accepted and counted;
- **changed** words, one for one — a change that is only a spelling variant is **reverted** (`spelling_fold` equal: the
  model modernized *bey* -> *bei*, *daß* -> *dass*, *Uebersetzung* -> *Übersetzung*, *Critik* -> *Kritik*, *seyn*,
  *-niß*, *th*, *-iren*, *dt*, *y*, letter case); a change of more than `max_run` consecutive letters breaks
  rule 7 and is flagged (`rule7="flag"`, kept) or reverted (`rule7="revert"`); everything else (an OCR fix such as
  *feinem* -> *seinem*) is kept;
- **changed** stretches of unequal length (a word joined or split) are kept when the letters agree closely
  (`JOIN_SIM`), else the input is restored and counted as a rewrite.

Known gap: modernizations that add or drop letters outside the folded classes (*Hofnung* -> *Hoffnung*,
*giebt* -> *gibt*) pass as small OCR fixes; rule 7 and the counts make them visible.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

NL = "\n"
JOIN_SIM = 0.85
EN_STOP = {"the", "and", "of", "to", "is", "in", "that", "it", "for", "with", "as", "was", "this", "be", "by", "on", "not", "are", "have", "which", "you", "from", "at", "or", "but", "we", "they", "an", "my", "your", "has", "were", "their", "there", "been", "would", "will", "can", "these", "here", "please", "note", "text", "corrected", "correction", "ocr", "original", "i"}


def tokens(text: str) -> list[str]:
    return [nl or w for nl, w in re.findall(r"(\n)|(\S+)", text)]


def detok(toks: list[str]) -> str:
    out = " ".join(toks)
    return re.sub(r" ?\n ?", "\n", out)


def core(tok: str) -> str:
    """The word without the punctuation around it."""
    return re.sub(r"^[^\w]+|[^\w]+$", "", tok)


def spelling_fold(w: str) -> str:
    """One form for the spellings the gate treats as the same word: old vs modern orthography and letter case."""
    w = w.lower()
    w = w.replace("ü", "ue").replace("ä", "ae").replace("ö", "oe")
    w = w.replace("ß", "ss").replace("niss", "nis")
    w = w.replace("ey", "ei").replace("ay", "ai").replace("th", "t").replace("dt", "t")
    w = re.sub(r"c(?=[ei])", "z", w)
    w = re.sub(r"c(?![hkz])", "k", w)
    w = re.sub(r"iren$", "ieren", w)
    return w.replace("y", "i")


OLD = [r"ß", r"[eE]y", r"[aA]y", r"[tT]h", r"^(Ue|Ae|Oe)", r"[cC](?![hkz])", r"iren$", r"dt", r"y"]


def old_score(w: str) -> int:
    return sum(len(re.findall(p, w)) for p in OLD)


def changed_run(a: str, b: str) -> int:
    """Longest stretch of consecutive letters changed between two words (rule 7: at most 2)."""
    ops = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    return max([max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in ops if op != "equal"] or [0])


def _words(toks: list[str]) -> list[str]:
    return [t for t in toks if t != NL]


def gate(raw: str, cleaned: str, *, rule7: str = "flag", max_run: int = 2, max_insert: int = 3,
         max_delete: int = 4) -> tuple[str, dict, list[dict]]:
    a, b = tokens(raw), tokens(cleaned)
    st = dict.fromkeys(["kept_changes", "punct_changes", "spelling_reverted", "modernized_reverted", "rule7",
                        "rule7_reverted", "insert_kept", "insert_removed", "delete_accepted", "delete_restored",
                        "join_split", "rewrite_restored"], 0)
    edits: list[dict] = []
    res: list[str] = []

    def note(kind: str, r: list[str], o: list[str]) -> None:
        edits.append({"kind": kind, "raw": " ".join(r).replace(NL, "⏎"), "model": " ".join(o).replace(NL, "⏎")})

    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        ra, rb = a[i1:i2], b[j1:j2]
        if op == "equal":
            res += ra
        elif op == "insert":
            if len(_words(rb)) > max_insert:
                st["insert_removed"] += len(_words(rb))
                note("insert_removed", [], rb)
            else:
                st["insert_kept"] += len(_words(rb))
                res += rb
        elif op == "delete":
            if len(_words(ra)) > max_delete:
                st["delete_restored"] += len(_words(ra))
                note("delete_restored", ra, [])
                res += ra
            else:
                st["delete_accepted"] += len(_words(ra))
                if _words(ra):
                    note("delete_accepted", ra, [])
                res += [t for t in ra if t == NL]
        elif len(_words(ra)) == len(_words(rb)) and _words(ra):
            wb = iter(_words(rb))
            for t in ra:
                res.append(NL if t == NL else _word(t, next(wb), st, note, rule7, max_run))
        else:
            ja, jb = "".join(core(t) for t in _words(ra)), "".join(core(t) for t in _words(rb))
            if ja and jb and SequenceMatcher(None, ja.lower(), jb.lower(), autojunk=False).ratio() >= JOIN_SIM:
                st["join_split"] += 1
                res += rb
            else:
                st["rewrite_restored"] += 1
                note("rewrite_restored", ra, rb)
                res += ra
    return detok(res), st, edits


def _word(r: str, o: str, st: dict, note, rule7: str, max_run: int) -> str:
    cr, co = core(r), core(o)
    if cr == co:
        if r != o:
            st["punct_changes"] += 1
        return o
    if spelling_fold(cr) == spelling_fold(co):
        st["modernized_reverted" if old_score(co) < old_score(cr) else "spelling_reverted"] += 1
        note("spelling_reverted", [r], [o])
        return r
    if changed_run(cr, co) > max_run:
        st["rule7"] += 1
        note("rule7", [r], [o])
        if rule7 == "revert":
            st["rule7_reverted"] += 1
            return r
    st["kept_changes"] += 1
    return o


def english_sentences(text: str) -> int:
    """Sentences of ≥ 6 words, more than half of them English function words (framing that slipped through)."""
    n = 0
    for s in re.split(r"(?<=[.!?])\s+", text):
        w = re.findall(r"[A-Za-z']+", s.lower())
        if len(w) >= 6 and sum(x in EN_STOP for x in w) > len(w) / 2:
            n += 1
    return n
