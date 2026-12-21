"""Boundary fixes after the bounds model (D69, pipeline.tp_refine). Pages are made-up but follow the 45 audited
sets (reports/tp_bounds_qc.md): catchwords, running heads, approbations, a translator's dedication."""
from pipeline import tp_refine as R


def blk(pages: dict[int, str], kind="preface", end="model", **kw) -> dict:
    ps = [{"page": p, "text": t} for p, t in sorted(pages.items())]
    return {"first_page": ps[0]["page"], "last_page": ps[-1]["page"], "detected": "", "paratext_type": kind,
            "writer_role": "translator", "tp_proper": True, "end": end, "pages": ps, **kw}


def getter(book: dict[int, str]):
    return lambda p: book.get(p)


BODY = "und so weiter mit vielen Worten die hier stehen " * 12


def test_catchword_continues():
    prev = BODY + "\nnach meinem Vermögen zu schaffen .\nDemnach"
    assert R.continues(prev, "Vorrede .\n1\nDemnach ich dann / in Lateinischer Spraach")
    assert R.continues(BODY + "\nmanchem Leſer zu\nmei-", "Vorrede des Ueberſetzers .\nmeiſten gelegen iſt")


def test_heading_catchword_is_a_boundary():
    prev = BODY + "\nGebohrnen Herrn unterthäniger Diener\nJohann Schenck .\nVorre"
    assert not R.continues(prev, "Vorrede an den günſtigen Leſer .\nEs wirdt nicht allein")
    assert not R.continues(BODY + "\nreyhen\nAPPRO-", "APPROBATIO .\nHistorica haec narratio")


def test_catchword_must_open_the_page():
    """A common word deep in the next page is no catchword match."""
    assert not R.continues(BODY + "\nende des Buchs\nwelche", "Erster Brief .\nMein Herr , ich habe Ihnen " + BODY +
                           " welche")


def test_signature_marks_are_skipped():
    assert R.catchword("so wenig gemeldet\nA 4\ndie") == "die"
    assert R.catchword("conculcatamque memi\nnit ,\nAz") == "nit"


def test_stop_heads():
    assert R.stop_head("PRIVILEGIUM CAESAREUM .\nWir Leopold")
    assert R.stop_head("Verzeichnuß aller Capitul .\nDas 1. Capitul")
    assert R.stop_head("APPROBATIO .\nHistorica")
    assert not R.stop_head("4 Inhalt der Vorrede .\naus dem Goldaſto genommen")
    assert not R.stop_head("Vorrede des Ueberſetzers .\nIch habe")


def test_title_running_head():
    tw = R.title_words("Historia von dem Process wider die Tempelherren")
    assert R.title_running_head("Historia Von dem Proceſs wider die Tempelherren\nnuiſſen nennen laſſen", tw)
    assert not R.title_running_head("Vorrede .\nHistoria von dem Proceſs wider die Tempelherren", tw)
    assert not R.title_running_head("Das iſt eine lange erſte Zeile mit Historia und dem Proceß und den Tempelherren",
                                    tw)


def test_look_back_moves_start_to_where_the_text_runs_on():
    book = {4: "Vorrede .\n" + BODY + "\ndas", 5: "Vorrede .\ndas iſt " + BODY + "\nund",
            6: "Vorrede .\nund ſo " + BODY}
    b = blk({6: book[6]})
    assert R.look_back(b, getter(book), barred=set(), floor=-1) == 2
    assert b["first_page"] == 4 and b["start"] == "looked_back"


def test_look_back_stops_at_title_page_and_other_blocks():
    book = {4: BODY + "\ndas", 5: "das " + BODY}
    assert R.look_back(blk({5: book[5]}), getter(book), barred=set(), floor=4) == 0
    assert R.look_back(blk({5: book[5]}), getter(book), barred={4}, floor=-1) == 0


def test_cut_stops_keeps_first_page():
    b = blk({14: "Geneigter Leſer .\n" + BODY, 15: "PRIVILEGIUM CAESAREUM .\nWir", 16: "Register der Predigten"})
    assert R.cut_stops(b, []) == 2
    assert [p["page"] for p in b["pages"]] == [14] and b["end"] == "stop_head"


def test_fill_gap_when_the_running_head_holds():
    a = blk({8: "Vorrede des Ueberſetzers .\n" + BODY})
    b = blk({10: "Vorrede des Ueberſetzers .\n" + BODY})
    book = {9: "Vorrede des Ueberſetzers .\n" + BODY}
    blocks = [a, b]
    assert R.fill_gaps(blocks, getter(book), [], __import__("pipeline.tp_texts", fromlist=["head_kws"]).head_kws) == 1
    assert len(blocks) == 1 and [p["page"] for p in blocks[0]["pages"]] == [8, 9, 10]


def test_no_gap_fill_across_an_approbation():
    from pipeline.tp_texts import head_kws
    blocks = [blk({8: "Vorrede .\n" + BODY}), blk({10: "Vorrede .\n" + BODY})]
    assert R.fill_gaps(blocks, getter({9: "APPROBATIO .\n" + BODY}), [], head_kws) == 0 and len(blocks) == 2


def test_run_on_only_for_uncertain_ends():
    from pipeline.tp_texts import head_kws
    book = {38: "Vorrede des Ueberſetzers .\n" + BODY, 39: "Vorrede des Ueberſetzers .\n" + BODY,
            40: "Erſtes Capitel .\n" + BODY}
    sure = blk({37: "Vorrede des Ueberſetzers .\n" + BODY}, end="signature")
    assert R.run_on(sure, getter(book), set(), [], head_kws) == 0
    cap = blk({37: "Vorrede des Ueberſetzers .\n" + BODY}, end="cap")
    assert R.run_on(cap, getter(book), set(), [], head_kws) == 2
    assert cap["last_page"] == 39 and cap["end"] == "run_on"


def test_translator_names():
    assert R.translator_names("Wetzel, J. L.", "") == {"wetzel"}
    assert "schenck" in R.translator_names("", "Colombo, Realdo ; Schenck, Johann Andreas | Sultz, Rudolff")
    assert "borheck" in R.translator_names("", "Neu übersetzt und erläutert von August Christian Borheck")


def test_join_dedication_signed_by_the_translator():
    book = {2: "Dem Hoch- vnd Wolgebohrnen\nGraffen / Herrn Rudolffen\n" + BODY,
            3: BODY + "\nE. G. Vnderthäniger\nIoannes Andreas Schenckius , der\nMedicin Studioſus ,\nVorre"}
    blocks = [blk({4: "Vorrede an den günſtigen Leſer .\n" + BODY})]
    assert R.join_dedication(blocks, getter(book), floor=-1, names={"schenck"}, tw=[]) == 2
    assert blocks[0]["paratext_type"] == "dedication" and blocks[0]["first_page"] == 2


def test_no_join_for_someone_elses_dedication():
    book = {2: "Dem Hochwohlgebohrnen Herrn\n" + BODY, 3: BODY + "\nIoannes Kinckes , Bibliopola"}
    blocks = [blk({4: "LECTORI .\n" + BODY})]
    assert R.join_dedication(blocks, getter(book), floor=-1, names={"schenck"}, tw=[]) == 0
