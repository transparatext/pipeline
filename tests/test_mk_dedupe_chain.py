"""pipeline.mk_dedupe, review F1 / D42: clusters never chain different authors; generic titles need a shared name."""
from pipeline.mk_dedupe import UF, clearly_different, generic, stems


def test_no_chaining_through_an_anonymous_record():
    # 0 Blair "Predigten", 1 anonymous "Predigten", 2 Bourdaloue "Predigten": 0–1 merges, 1–2 is refused
    uf = UF(3, [("blair",), ("",), ("bourdaloue",)])
    assert uf.union(0, 1) is True
    assert uf.union(1, 2) is False and uf.refused == 1
    assert uf.find(0) == uf.find(1) != uf.find(2)


def test_ocr_variants_of_one_name_do_merge():
    uf = UF(3, [("eichstadt",), ("lichstadr",), ("eichstadi",)])
    assert uf.union(1, 2) and uf.union(0, 1)
    # known limit: a badly garbled variant (0.63) still counts as another person
    assert clearly_different("eichstadt", "lichysiadr")
    assert not clearly_different("muller", "moller") and clearly_different("dumas", "duval")


def test_generic_titles_and_back_references():
    assert generic(stems("sämmtliche Predigten"), "sämmtliche Predigten")
    assert generic(stems("Römische Geschichte"), "Römische Geschichte")
    assert generic(stems("Dasselbe."), "Dasselbe.") and generic(stems("Dessen Leben"), "Dessen Leben")
    for t in ("Numa Pompilius", "die Trojanerinnen", "Denkwürdigkeiten eines Arztes", "Dessauer Chronik"):
        assert not generic(stems(t), t)


def test_unclear_pairs_stay_apart_and_give_a_range():
    # D44: an unclear verdict merges at no level in the point estimate; merged at the rules' level for the range
    import pandas as pd
    from pipeline.mk_dedupe import apply_verdicts, cluster, record_flags
    d = pd.DataFrame({"rec_id": ["r0", "r1", "r2", "r3"], "akey": ["blair"] * 3 + ["sterne"], "tkey": [""] * 4})
    p = pd.DataFrame({"i": [0, 1, 2], "j": [1, 2, 3], "a": ["r0", "r1", "r2"], "b": ["r1", "r2", "r3"],
                      "level": ["translation", "edition", "work"], "title_sim": [0.9, 0.9, 0.5],
                      "uncertain": [True, True, False]})
    p["rule_level"], p["decided_by"] = p.level, "rules"
    adj = pd.DataFrame({"a": ["r0", "r1"], "b": ["r1", "r2"], "verdict": ["same_translation", "unclear"],
                        "serial": ["False", "True"], "aggregate": ["False", "False"]})
    apply_verdicts(p, adj)
    assert list(p.level) == ["translation", "unclear", "work"] and p.decided_by[1] == "model_unclear"
    apart, _ = cluster(d, p)
    merged, _ = cluster(d, p, merge_unclear=True)
    assert len(set(apart["translation"])) == 3 and len(set(merged["translation"])) == 2
    assert len(set(merged["edition"])) == 3          # r1–r2 at the rules' level "edition"
    assert apart["work"][2] != apart["work"][1]       # unclear: not even the same work
    serial, aggregate = record_flags(d.rec_id, p, adj)
    assert list(serial) == [False, True, True, False] and not aggregate.any()
