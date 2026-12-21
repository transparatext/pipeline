"""resolver.mk_k10_search: matching rules for Messkatalog records against K10plus (no network)."""
from pipeline.mk_dedupe import stems
from resolver.k10plus import orig_year
from resolver.mk_k10_search import judge, queries, trunc


def mk(title, author="", translator="", year=1778, place=""):
    return {"rec_id": "x", "author": author, "translator": translator, "title": title, "stems": stems(title),
            "place": place, "year": year}


def rec(title, author="", resp="", year="1778", place=""):
    return {"ppn": "1", "title": title, "author": author, "resp": resp, "year": year, "orig_year": year,
            "place": place, "vol_n": "", "level": "BO"}


def test_genre_words_do_not_block_a_short_title():
    j = judge(mk("Der Verleumder. Ein Lustspiel", "Destouches"),
              rec("Der Verleumder Eine Comödie", resp="Nach dem Französischen des Herrn Destouches"))
    assert j and j["status"] == "probable"


def test_short_title_with_unconfirmed_translator_is_only_possible():
    j = judge(mk("Tragoedien", "Aeschylus", "Voss, Heinr.", 1826),
              rec("Tragoediae", "Aischylos", "Ex recensione Ricardi Porsoni", "1827"))
    assert j is None or j["status"] == "possible"


def test_another_translator_named_is_a_conflict():
    j = judge(mk("Geschichte von Indostan", "Dow, Alexander", "Schmidt", 1772),
              rec("Geschichte von Indostan", "Dow, Alexander", "aus dem Engl. übers. von J. Meyer", "1772"))
    assert j and j["translator_conflict"] and j["status"] == "possible"


def test_confirmed_translator_and_year_window():
    m = mk("geschichtliche Darstellung des Zustandes von Europa im Mittelalter", "Hallam, Henry", "Halem, B. J. F.", 1820)
    r = rec("Geschichte Darstellung des Zustandes von Europa im Mittelalter", "Hallam, Henry",
            "aus dem Engl. von B. J. F. von Halem", "1820")
    assert judge(m, r)["status"] == "probable"
    r["orig_year"] = r["year"] = "1830"                      # outside [catalogue year - 3, + 1]
    assert judge(m, r)["status"] == "possible"


def test_queries_truncate_and_use_the_translator():
    qs = queries(mk("poetische Uebersetzung von Miltons verlorenem Paradiese", "Milton", "Zachariä, Fried. W", 1761))
    assert any('pica.per="Zachariä"' in q for q in qs) and all("?" not in q for q in qs)
    assert trunc("Paradiese") == "Paradie*" and trunc("Lob") == "Lob"
    assert all("pica.jah=1758" in q and "pica.jah=1762" in q for q in qs)


def test_original_year_of_a_reproduction():
    assert orig_year("240801r20211768xx |||||o") == "1768"
    assert orig_year("220531s1768    xx |||||") == "1768" and orig_year("short") == ""


def test_ia_bsb_mirror_items_map_to_mdz():
    from resolver.mk_ia_fallback import as_rec, bsb_of
    assert bsb_of("11834236bsb") == "bsb11834236" and bsb_of("codenapolon08fran") == ""
    r = as_rec({"identifier": "11834236bsb", "title": ["Karamanien"], "creator": "Beaufort, Francis", "year": 1821})
    assert r["orig_year"] == "1821" and r["author"] == "Beaufort, Francis" and r["title"] == "Karamanien"
