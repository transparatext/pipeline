"""Rights and attribution of a digitized copy, as its library states them (D60, 2026-12-10; PUBLIC.md §3, §4 C).

What may be shown, stored or redistributed depends on the holding library, per collection or per item. The statement
travels in the files the survey already reads:
- IIIF Presentation 2: `license` (URI or list), `attribution`, `logo`, sometimes `metadata` rows ("Rights", "Lizenz",
  "Nutzungsbedingungen" …);
- IIIF Presentation 3: `rights` (one URI), `requiredStatement` {label, value}, `provider`;
- METS (DFG-Viewer profile; Jena, Freiburg, SBB's METS): `dv:rights` (`dv:owner`, `dv:license`, `dv:ownerSiteURL`)
  and `mods:accessCondition` (text and `xlink:href`);
- HAB's TEI facsimile list: `<licence target=…>` / `<availability>`.

`from_raw` reads whichever it is given and returns one flat row. `rights_class` sorts the URI or text into a short,
comparable class; it is a reading, the raw statement is kept beside it.
"""
from __future__ import annotations

import html
import json
import re

FIELDS = ["rights_uri", "rights_class", "rights_text", "attribution", "owner", "rights_from"]

_CC = re.compile(r"creativecommons\.org/(licenses|publicdomain)/([a-z\-]+)/?([\d.]+)?", re.I)
_RS = re.compile(r"rightsstatements\.org/(?:vocab|page)/([A-Za-z\-]+)/", re.I)


def _flat(x) -> str:
    """A IIIF value (string, {"@value"}, language map, list) as plain text, tags removed."""
    if x is None:
        return ""
    if isinstance(x, str):
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()
    if isinstance(x, dict):
        if "@value" in x:
            return _flat(x["@value"])
        if "label" in x and isinstance(x.get("label"), (str, dict, list)) and ("id" in x or "@id" in x):
            return _flat(x["label"])
        return " | ".join(filter(None, (_flat(v) for v in x.values())))
    if isinstance(x, list):
        return " | ".join(dict.fromkeys(filter(None, (_flat(v) for v in x))))
    return str(x)


def _uris(x) -> list[str]:
    if isinstance(x, str):
        return [x] if x.startswith("http") else []
    if isinstance(x, dict):
        return _uris(x.get("@id") or x.get("id") or "")
    if isinstance(x, list):
        return [u for v in x for u in _uris(v)]
    return []


def _clean_uri(u: str) -> str:
    return u.strip().rstrip("\\").strip()          # SLUB's manifests end the URI with a stray backslash


def classify(uri: str, text: str = "") -> str:
    """cc0 / pdm / cc-by / cc-by-sa / cc-by-nc / cc-by-nc-sa / cc-by-nd / cc-by-nc-nd / rs-<statement> / stated (a
    text without a known URI) / unknown."""
    for s in (uri, text):
        if m := _CC.search(s or ""):
            kind, code = m.group(1).lower(), m.group(2).lower()
            if kind == "publicdomain":
                return "cc0" if code.startswith("zero") else "pdm" if code.startswith("mark") else f"pd-{code}"
            return f"cc-{code}"
        if m := _RS.search(s or ""):
            return f"rs-{m.group(1)}"
    t = (text or "").lower()
    if t.strip() in ("unknown", "unbekannt", "n/a"):  # SBB: "Lizenz: UNKNOWN" (the library says it does not know)
        return "unknown"
    if re.search(r"\bpublic domain\b|gemeinfrei|\bpdm\b", t):
        return "pdm"
    if re.search(r"\bcc0\b", t):
        return "cc0"
    if m := re.search(r"\bcc[ -]by(?:[ -](?:nc|sa|nd))*", t):
        return m.group(0).replace(" ", "-")
    return "stated" if t.strip() else "unknown"


# metadata labels that carry a rights statement: "Lizenz" (SBB), "MD_USEANDREPRODUCTIONLICENSE" (Greifswald, Goobi),
# "Rights", "Nutzungsbedingungen" … (checked on real manifests 2026-12-10)
RIGHTS_LABELS = re.compile(r"licen[cs]e|lizenz|rights?\b|rechte|nutzung|reproduction|copyright|terms of use|"
                           r"conditions of use", re.I)


def from_iiif(m: dict) -> dict:
    uris = _uris(m.get("rights")) + _uris(m.get("license"))
    text = []
    if (req := m.get("requiredStatement")):
        text.append(_flat(req.get("value")))
    for row in m.get("metadata") or []:
        if isinstance(row, dict) and RIGHTS_LABELS.search(_flat(row.get("label"))):
            v = row.get("value")
            text.append(_flat(v))
            uris += re.findall(r"https?://(?:creativecommons|rightsstatements)\.org/[^\s\"'<>]+", json.dumps(v))
    lic = m.get("license")
    if isinstance(lic, str) and not lic.startswith("http"):
        text.append(lic)
    owner = _flat(m.get("provider")) if m.get("provider") else ""
    rights_text = " | ".join(dict.fromkeys(filter(None, text)))
    uris = [_clean_uri(u) for u in uris]
    uri = next((u for u in uris if _CC.search(u) or _RS.search(u)), uris[0] if uris else "")
    return {"rights_uri": uri, "rights_class": classify(uri, rights_text), "rights_text": rights_text[:500],
            "attribution": _flat(m.get("attribution"))[:300], "owner": owner[:200],
            "rights_from": "iiif3" if "items" in m and "sequences" not in m else "iiif2"}


def _tag_text(xml: str, tag: str) -> list[str]:
    return [_flat(t) for t in re.findall(rf"<(?:\w+:)?{tag}\b[^>]*>(.*?)</(?:\w+:)?{tag}>", xml, re.S)]


def from_mets(xml: str) -> dict:
    lic = _tag_text(xml, "license")
    acc = re.findall(r"<(?:\w+:)?accessCondition\b([^>]*)>(.*?)</(?:\w+:)?accessCondition>", xml, re.S)
    acc += [(a, "") for a in re.findall(r"<(?:\w+:)?accessCondition\b([^>]*)/>", xml)]
    uris = [u for u in lic if u.startswith("http")]
    uris += [h for a, _ in acc for h in re.findall(r'href="([^"]+)"', a)]
    text = [t for t in lic if not t.startswith("http")] + [_flat(t) for _, t in acc]
    uris += [u for t in text for u in re.findall(r"https?://(?:creativecommons|rightsstatements)\.org/\S+", t)]
    rights_text = " | ".join(dict.fromkeys(filter(None, text)))
    uris = [_clean_uri(u) for u in uris]
    uri = next((u for u in uris if _CC.search(u) or _RS.search(u)), uris[0] if uris else "")
    owner = next(iter(_tag_text(xml, "owner")), "")
    return {"rights_uri": uri, "rights_class": classify(uri, rights_text), "rights_text": rights_text[:500],
            "attribution": "", "owner": owner[:200], "rights_from": "mets"}


def from_facsimile(xml: str) -> dict:
    uris = re.findall(r'<licence\b[^>]*\btarget="([^"]+)"', xml)
    text = _tag_text(xml, "licence") + _tag_text(xml, "availability")
    rights_text = " | ".join(dict.fromkeys(filter(None, text)))
    uri = _clean_uri(uris[0]) if uris else ""
    return {"rights_uri": uri, "rights_class": classify(uri, rights_text), "rights_text": rights_text[:500],
            "attribution": "", "owner": "", "rights_from": "tei"}


def from_raw(raw: str, url: str = "") -> dict:
    """The rights row of a manifest / METS / facsimile file as cached by the survey."""
    s = raw.lstrip()
    if s.startswith("{"):
        try:
            return from_iiif(json.loads(s))
        except ValueError:
            return {f: "" for f in FIELDS} | {"rights_class": "unknown", "rights_from": "unreadable"}
    if url.endswith("facsimile.xml") or "<TEI" in s[:2000] or "<facsimile" in s[:5000]:
        return from_facsimile(raw)
    return from_mets(raw)


def merge(first: dict, second: dict) -> dict:
    """`first` (the manifest), with gaps filled from `second` (a METS file of the same copy)."""
    out = dict(first)
    for k in FIELDS:
        if not out.get(k) and second.get(k):
            out[k] = second[k]
    if first.get("rights_class") in ("", "unknown", "stated") and second.get("rights_class") not in ("", "unknown"):
        out["rights_class"], out["rights_from"] = second["rights_class"], first.get("rights_from", "") + "+mets"
    return out
