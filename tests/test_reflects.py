"""The reflects re-reading (D70) must never read a held-out TPDP test item (D8), and its pilot must stop on bad
answers."""
import pandas as pd
import pytest

from pipeline import reflects
from pipeline.llm import ROOT

SPLIT = ROOT / "data" / "gold" / "split_v0.csv"


@pytest.mark.skipif(not SPLIT.exists() or not (ROOT / "data" / "interim" / "tpdp_mdz_detect_blocks.csv").exists(),
                    reason="needs the split and TPDP detection")
def test_tpdp_items_never_test():
    s = pd.read_csv(SPLIT, dtype=str)
    test = set("tpdp:" + s[s.set == "test"].item_id)
    got = set(reflects.items("tpdp").record_id)
    assert got and not got & test


def test_items_order_fixed():
    if not (ROOT / "data" / "interim" / "tpdp_mdz_detect_blocks.csv").exists():
        pytest.skip("needs TPDP detection")
    a, b = reflects.items("tpdp"), reflects.items("tpdp")
    assert list(a.record_id) == list(b.record_id)


def test_pilot_stops_on_unverified_quotes():
    rows = [{"kind": "preface", "reflects": True, "evidence_status": "unverified"} for _ in range(10)]
    stop = [c for c in reflects.pilot_checks(rows) if not c.ok and c.level == "stop"]
    assert [c.name for c in stop] == ["quotes verified where it reflects"]


def test_pilot_passes_plain_run():
    rows = ([{"kind": "preface", "reflects": True, "evidence_status": "exact"}] * 3
            + [{"kind": "preface", "reflects": False, "evidence_status": "none"}] * 17)
    assert all(c.ok for c in reflects.pilot_checks(rows))


# Quotes from the TPDP check of 2026-12-14 (prompt v1), as the model gave them.
@pytest.mark.parametrize("writer,quote,want", [
    ("author", "Ich komme nun zur gegenwärtigen Arbeit, von deren Einrichtung ich etwas zu sagen habe.", False),
    ("author", "Indem ich diesen von der königlichen Geselschaft der Medizin zu Bordeaux mit ihrem von mir "
               "hochgeschäkten Beifalle beehrten Versuch öffentlich bekannt mache", False),
    ("author", "die erstere Ausgabe dieses im Jahre 1785 erschienenen Werks vergriffen war , bemühte ich mich", False),
    ("author", "ich weiß es auch zuverläßig, daß sie in der deutschen Uebersesung vielen Eingang gefunden haben", True),
    ("author", "da der gelehrte Herr Johann David Michaelis ... dieselbe ins Lateinische zu übersezzen angefangen", True),
    ("unknown", "Aus dem Engliſchen überſeßt", True),
    ("translator", "Einem jeden der zukünftigen Bände werde ich einen ahnlichen Vorbericht vorausschicken", True),
])
def test_others_must_name_the_translation(writer, quote, want):
    assert reflects.shown({"reflects_ok": "True", "writer_role": writer, "evidence": quote}) is want


def test_unverified_never_counts():
    assert not reflects.shown({"reflects_ok": "False", "writer_role": "translator", "evidence": "übersetzt"})


@pytest.mark.parametrize("quote", [   # OCR forms from the TPDP check v2 (2026-12-15)
    "daß ich den geschickten Herrn Dr. Tobiesen veranlaßt habe , gegenwärtige Feuerordnung ins Deutsche zu übersehen",
    "Der Ueberseker der Memoiren brachte bei seiner Arbeit verschiedene Verkürzungen da an",
    "einen so glüklichen Versuch in ihrer Dollmetschung zu wagen"])
def test_ocr_forms_of_translation_words(quote):
    assert reflects.shown({"reflects_ok": "True", "writer_role": "editor", "evidence": quote})


@pytest.mark.parametrize("quote", [   # VD17 and MK quotes the first filter missed (2026-12-15)
    "durch Johann Sandel Zluticenſem in die Teutsche Sprach transf",
    "Interpretationem fuam Latinam recognouit, ac multis locis correxit",
    "Cum in linguam Latinam conversus, à GOTHOFREDO SCHULTZIO, ederetur.",
    "ut laborem in Latinum idioma eas convertendi ante biennium inchoatum",
    "Aus welcher auch / als der beste / die se Verſion mit ſonderbahrem Fleiß gezogen worden",
    "durch eine wohlgerathne deutſche Meberfegung unter ung befannt",
    "Le traducteur des Georgiques de Virgile, en composant les siennes",
    "auß dem Niderländiſchen unverdächtigen O- riginal Abtruck / in unſere Hoch-teutſche Nutter-Sprach öberſeßen",
    "Die dutſche Peberſeßung iſt von dem Freiherrn von Fahnberg ... Anm des Ueberſ"])
def test_older_and_foreign_translation_words(quote):
    assert reflects.shown({"reflects_ok": "True", "writer_role": "editor", "evidence": quote})


@pytest.mark.parametrize("quote", [
    "Hanc profeßionem augent Jefuita , & fic accipiunt",
    "Im Sommer 1824 hatte ich eine neue Ausgabe des W. angekündigt",
    "Bei der Herausgabe dieſes kleinen Werkes hat der Ver- faſſer blos zu bemerken"])
def test_no_translation_word(quote):
    assert not reflects.shown({"reflects_ok": "True", "writer_role": "author", "evidence": quote})


def test_title_page_never_counts():
    assert not reflects.shown({"reflects_ok": "True", "writer_role": "translator", "kind": "title_page",
                               "evidence": "Aus dem Engliſchen überſeßt"})


def _blocks(rows):
    cols = ["record_id", "manifest", "first_page", "last_page", "is_paratext", "paratext_type", "writer_role",
            "tp_broad", "tp_proper", "evidence"]
    return pd.DataFrame(rows, columns=cols)


def test_d70_select(monkeypatch):
    """D70: reflects (any writer), the translator's paratexts, never approbations; old sets without either go to
    out-of-scope with a reason; blocks never asked keep the old rule."""
    B = _blocks([
        ("r1", "m1", 3, 5, True, "preface", "editor", True, False, ""),        # editor, does not reflect: out
        ("r2", "m2", 3, 5, True, "preface", "author", False, False, ""),       # author, names the translation: in
        ("r3", "m3", 3, 4, True, "dedication", "other", True, False, ""),      # translator's dedication: in
        ("r4", "m4", 2, 2, True, "other", "unknown", False, False, ""),        # approbation that reflects: never
        ("r5", "m5", 3, 9, True, "preface", "translator", True, True, "x"),    # tp_proper: in without asking
        ("r6", "m6", 3, 4, True, "preface", "editor", True, False, ""),        # not asked yet: old rule
    ])
    A = pd.DataFrame([
        {"record_id": "r1", "manifest": "m1", "first_page": "3", "last_page": "5", "kind": "preface",
         "writer_role": "editor", "reflects_ok": "False", "evidence": "", "no_text": ""},
        {"record_id": "r2", "manifest": "m2", "first_page": "3", "last_page": "5", "kind": "preface",
         "writer_role": "author", "reflects_ok": "True", "evidence": "in die deutsche Sprache übersetzt", "no_text": ""},
        {"record_id": "r3", "manifest": "m3", "first_page": "3", "last_page": "4", "kind": "dedication",
         "writer_role": "translator", "reflects_ok": "False", "evidence": "", "no_text": ""},
        {"record_id": "r4", "manifest": "m4", "first_page": "2", "last_page": "2", "kind": "approbation",
         "writer_role": "censor", "reflects_ok": "True", "evidence": "hanc versionem", "no_text": ""}])
    monkeypatch.setattr(reflects, "answers", lambda corpus: A)
    keep, out = reflects.d70_select(B, "vd18")
    assert dict(zip(keep.record_id, keep.d70)) == {"r2": "reflects", "r3": "translator", "r5": "reflects_detection",
                                                   "r6": "unasked"}
    assert list(out.record_id) == ["r1"] and "editor" in out.blocks.iloc[0]
    assert keep.set_index("record_id").evidence["r2"] == "in die deutsche Sprache übersetzt"
