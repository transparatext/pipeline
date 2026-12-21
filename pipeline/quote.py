"""Evidence-quote check (D6): is a model's quote really in the text it was given?

    status, score = check(quote, text, labels=[toc_label])

Status, strictest first (D41):
- `exact`       every part of the quote (split at "..." / "…" / "[…]"; parts of ≥ 8 characters) occurs, in order,
                after light normalization (`_norm`: line-end hyphens joined, ſ = s, spacing, case);
- `ocr_variant` every part has a close local match (parts under 25 folded characters: verbatim) after folding spelling and OCR noise (`fold`: umlauts and their
                old forms, ß, ſ/f, y/i, th/t, tz/z, doubled letters, punctuation) — the model quoted the passage but silently corrected
                the OCR (its usual habit: "feinem" -> "seinem"). Threshold calibrated on the dissertation's raw vs
                corrected texts (`scripts/quote_calibrate.py`, reports/quote_calibration.md);
- `label`       the quote is (close to) a label the model was shown beside the text — a table-of-contents section
                or METS label, often the heading the OCR missed;
- `unverified`  none of these: treat as possibly invented.
`score` is the weakest part's local similarity (0–1) against the text (1.0 for `exact`).
"""
from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

MIN_PART = 8
OCR_VARIANT = 0.90   # minimal local similarity per part (calibrated: see module doc)
FUZZY_MIN = 25       # folded parts shorter than this must occur verbatim in the folded text (calibration: chance
                     # matches at ≥ 0.90 are 3–5% for 8–12 characters, 0.5% at 20, none from 25)
SHORT = 20           # quotes under 20 folded characters get no fuzzy tier at all (12-character fragments of another
                     # text pass a folded verbatim match 2.3% of the time)
LABEL = 0.90
ELISION = re.compile(r"\.\.\.|…|\[…\]|\[\.\.\.\]")


def _norm(s: str) -> str:
    """Light normalization: join words split at line ends, ſ = s, one space, no space before punctuation."""
    s = re.sub(r"(\w)[-¬⸗=]\s+(\w)", r"\1\2", s.replace("ſ", "s"))
    s = re.sub(r"\s+", " ", s)
    return re.sub(r"\s+([,.;:!?)])", r"\1", s).strip().lower()


_FOLD = str.maketrans({"ſ": "s", "f": "s", "ß": "s", "y": "i", "j": "i", "v": "u", "w": "u", "c": "k", "z": "s",
                       "å": "a", "ů": "u", "æ": "a", "œ": "o"})


def fold(s: str) -> str:
    """Heavy folding for the fuzzy tier: both sides lose what 18th-c. spelling and Fraktur OCR vary on."""
    s = _norm(s)
    s = unicodedata.normalize("NFD", s)
    s = re.sub(r"([aou])ͤ", r"\1", s)                     # a/o/u with superscript e (old umlaut)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"([aou])e", r"\1", s)                          # ae/oe/ue = ä/ö/ü
    s = s.replace("th", "t").replace("tz", "z").replace("ck", "k").translate(_FOLD)
    s = re.sub(r"[^\w ]+", " ", s)
    s = re.sub(r"(\w)\1+", r"\1", s)                           # doubled letters (Uebersezzung, Hülffe)
    return re.sub(r"\s+", " ", s).strip()


def _exact(parts: list[str], text: str) -> bool:
    pos = 0
    for part in parts:
        i = text.find(part, pos)
        if i < 0:
            return False
        pos = i + len(part)
    return True


def fuzzy_score(quote: str, text: str) -> float:
    """Weakest part's best local similarity (0–1) on folded strings, parts in order (a part may start where the
    previous part's match starts, so overlapping OCR noise does not break the order)."""
    t = fold(text)
    parts = [fold(p) for p in ELISION.split(quote) if len(fold(p)) >= MIN_PART]
    if not parts or not t:
        return 0.0
    pos, worst = 0, 1.0
    for p in parts:
        if pos >= len(t):
            return 0.0
        if len(p) < FUZZY_MIN:                  # short parts match by chance (≈ 5% at 12 characters): verbatim only
            i = t.find(p, pos)
            if i < 0:
                return 0.0
            pos = i
            continue
        a = fuzz.partial_ratio_alignment(p, t[pos:])
        worst = min(worst, a.score / 100)
        pos += a.dest_start
    return round(worst, 3)


def check(quote: str, text: str, labels: list[str] | tuple[str, ...] = ()) -> tuple[str, float]:
    quote = str(quote or "")
    if len(_norm(quote)) < MIN_PART:
        return "unverified", 0.0
    parts = [x.strip() for x in ELISION.split(_norm(quote)) if len(x.strip()) >= MIN_PART]
    if parts and _exact(parts, _norm(text)):
        return "exact", 1.0
    score = fuzzy_score(quote, text)
    if score >= OCR_VARIANT and len(fold(quote)) >= SHORT:
        return "ocr_variant", score
    fq = fold(quote)
    for lab in labels:
        fl = fold(str(lab or ""))
        if len(fl) >= 4 and (fuzz.ratio(fq, fl) >= LABEL * 100
                             or (len(fq) >= len(fl) and fuzz.partial_ratio(fl, fq) >= 95 and len(fl) >= 0.6 * len(fq))):
            return "label", score
    return "unverified", score
