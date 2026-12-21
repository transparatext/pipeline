"""pipeline/persons.py: who is the translator, and what is kept from a GND record. No network."""
import xml.etree.ElementTree as ET

from pipeline import persons as P

M = "http://www.loc.gov/MARC21/slim"


def rec(fields: list[tuple[str, list[tuple[str, str]]]], ppn: str = "123") -> ET.Element:
    xml = [f'<record xmlns="{M}"><controlfield tag="001">{ppn}</controlfield>']
    for tag, subs in fields:
        xml.append(f'<datafield tag="{tag}" ind1=" " ind2=" ">'
                   + "".join(f'<subfield code="{c}">{v}</subfield>' for c, v in subs) + "</datafield>")
    return ET.fromstring("".join(xml) + "</record>")


CALVIN = [
    ("024", [("a", "VD17 1:049409Z"), ("2", "vd17")]),
    ("100", [("a", "Calvin, Jean"), ("d", "1509-1564"), ("0", "(DE-588)118518534"), ("4", "aut")]),
    ("245", [("a", "Les Lettres Choisies"), ("c", "Mises en François [...] Par Antoine Teissier, Conseiller")]),
    ("700", [("a", "Teissier, Antoine"), ("d", "1632-1715"), ("0", "(DE-588)129426024"), ("4", "oth")]),
    ("700", [("a", "Dona, Alexandre de"), ("e", "WidmungsempfängerIn"), ("4", "dte")]),
    ("700", [("a", "Calvin, Jean"), ("d", "1509-1564"), ("t", "Epistolae &lt;franz.&gt;")]),
    ("700", [("a", "Liebpert, Ulrich"), ("0", "(DE-588)1037501527"), ("4", "prt")]),
]


def test_years():
    assert P.years("1729-1796") == (1729, 1796)
    assert P.years("-1760") == (None, 1760)
    assert P.years("1700-") == (1700, None)
    assert P.years("ca. 1700-ca. 1760") == (1700, 1760)
    assert P.years("") == (None, None)


def test_a_700_with_t_is_a_work_and_roles_are_kept():
    d = P.from_record(rec(CALVIN))
    assert [p["name"] for p in d["authors"]] == ["Calvin, Jean"]
    assert [(p["name"], p["gnd"]) for p in d["translators"]] == [("Teissier, Antoine", "129426024")]
    assert d["translator_how"] == "named"             # "Mises en François … Par": no translation word we know
    assert {p["relator"] for p in d["others"]} == {"dte", "prt"}
    assert P._vd17(rec(CALVIN)) == {"1:049409Z"}


def test_translator_evidence_order():
    tietz = [("100", [("a", "Duhamel du Monceau, Henri Louis"), ("4", "aut")]),
             ("245", [("a", "T"), ("c", "Aus dem Französischen übersetzet von Johann Daniel Tietz der Naturl. Prof.")]),
             ("700", [("a", "Tietz, Johann Daniel"), ("0", "(DE-588)115648429"), ("4", "oth")])]
    d = P.from_record(rec(tietz))
    assert d["translator_how"] == "phrase" and d["translators"][0]["styled"].startswith("der Naturl. Prof")
    coded = tietz[:2] + [("700", [("a", "Tietz, Johann Daniel"), ("4", "trl")])]
    assert P.from_record(rec(coded))["translator_how"] == "coded"
    by_label = tietz[:2] + [("700", [("a", "Tietz, Johann Daniel"), ("e", "Übersetzer")])]
    assert P.from_record(rec(by_label))["translator_how"] == "coded"
    named = [tietz[0], ("245", [("a", "T"), ("b", "übersetzt"), ("c", "Johann Daniel Tietz, Prof.")]), tietz[2]]
    assert P.from_record(rec(named))["translator_how"] == "named"
    author = [tietz[0], ("245", [("a", "T"), ("c", "von Johann Daniel Tietz. Aus dem Französischen")]), tietz[2]]
    assert P.from_record(rec(author))["translators"] == []         # "von AUTHOR. Aus dem Französischen"
    only = [tietz[0], ("245", [("a", "T"), ("c", "Aus dem Engl. übers. von Carl Spohr")])]
    d = P.from_record(rec(only))
    assert d["translator_how"] == "name_only" and d["translators"][0]["name"] == "Carl Spohr"
    sole = [tietz[0], ("245", [("a", "T"), ("c", "Aus dem Englischen übersetzt")]),
            ("700", [("a", "Harrach, Karl Borromäus von"), ("4", "oth")])]
    d = P.from_record(rec(sole))
    assert d["translator_how"] == "sole_other" and not d["translators"] and d["candidates"][0]["name"].startswith("Harrach")
    two = sole + [("700", [("a", "Roberts, James"), ("4", "oth")])]
    assert P.from_record(rec(two))["translator_how"] == "unnamed"
    none = [tietz[0], ("245", [("a", "T"), ("c", "von einem Liebhaber")])]
    assert P.from_record(rec(none))["translator_how"] == "no_statement"


def test_an_editor_named_without_a_translation_word_is_not_a_phrase_translator():
    r = [("100", [("a", "Ellis, John"), ("4", "aut")]),
         ("245", [("a", "T"), ("c", "hrsg. von Gustav Trautner; aus dem Engl. übers. von J. C. D. Schreber")]),
         ("700", [("a", "Trautner, Gustav Philipp"), ("4", "edt")]),
         ("700", [("a", "Schreber, Johann Christian Daniel"), ("4", "oth")])]
    d = P.from_record(rec(r))
    assert [p["name"] for p in d["translators"]] == ["Schreber, Johann Christian Daniel"]


def test_best_record_names_most_persons():
    thin = rec([("245", [("a", "T")])], ppn="9")
    full = rec(CALVIN, ppn="8")
    assert P._ppn(P.best([thin, full])) == "8"
    assert P.best([]) is None


def test_gnd_row_reads_labels_lists_and_strings():
    j = {"gndIdentifier": "118540238", "preferredName": "Goethe, Johann Wolfgang von",
         "dateOfBirth": ["28.08.1749"], "dateOfDeath": ["22.03.1832"],
         "placeOfBirth": [{"id": "https://d-nb.info/gnd/4018118-2", "label": "Frankfurt am Main"}],
         "placeOfDeath": [{"id": "x", "label": "Weimar"}],
         "gender": [{"id": "https://d-nb.info/standards/vocab/gnd/gender#male", "label": "Männlich"}],
         "professionOrOccupation": [{"label": "Schriftsteller"}, {"label": "Minister"}],
         "titleOfNobility": ["Adliger"], "academicDegree": "Dr. jur.",
         "geographicAreaCode": [{"label": "Deutschland (XA-DE)"}],
         "sameAs": [{"id": "http://www.wikidata.org/entity/Q5879"}, {"id": "https://viaf.org/viaf/24602065"}]}
    g = P.gnd_row(j)
    assert (g["birth_year"], g["death_year"], g["birth_place"], g["gender"]) == (1749, 1832, "Frankfurt am Main",
                                                                               "Männlich")
    assert g["occupations"] == "Schriftsteller | Minister" and g["nobility"] == "Adliger"
    assert g["academic_degree"] == "Dr. jur." and g["wikidata"].endswith("Q5879")
    assert P.gnd_row({"gndIdentifier": "1"})["birth_year"] is None


def test_title_subjects_attributions_and_editors_are_not_translators():
    grotius = [("100", [("a", "Burigny, Jean Lévesque de"), ("4", "aut")]),
               ("245", [("a", "Hugo Grotius Historie seiner Schriften"), ("c", "Aus dem Französischen übersetzet")]),
               ("700", [("a", "Grotius, Hugo"), ("4", "oth")])]
    assert P.from_record(rec(grotius))["translators"] == []                 # the subject, named in the title
    collin = [("245", [("a", "Die Hirngespinste"), ("c", "von Lambrecht. [Collin d'Harleville]")]),
              ("700", [("a", "Collin d'Harleville, Jean F."), ("4", "oth")])]
    assert P.from_record(rec(collin))["translators"] == []                  # bracketed author attribution
    muenter = [("245", [("a", "T"), ("b", "Aus dem Französischen"),
                        ("c", "herausgegeben und erläutert von D. Friedrich Münter")]),
               ("700", [("a", "Münter, Friedrich"), ("4", "oth")])]
    assert P.from_record(rec(muenter))["translators"] == []                 # the editor
    faesch = [("245", [("a", "Grund Regeln"), ("b", "Auffs neue übersehen")]), ("700", [("a", "Faesch, J. R.")])]
    assert P.from_record(rec(faesch))["translator_how"] == "no_statement"   # "übersehen" is not "übersetzt"
    stolberg = [("245", [("a", "Gedichte"), ("b", "aus dem Griechischen übersetzt"), ("c", "von Christian Graf zu Stolberg")]),
                ("700", [("a", "Stolberg-Stolberg, Christian zu"), ("4", "oth")])]
    assert P.from_record(rec(stolberg))["translator_how"] == "phrase"       # double name, first part
    author = [("100", [("a", "Chénier, Marie-Joseph"), ("4", "aut")]),
              ("245", [("a", "Karl der Neunte"), ("c", "aus dem Französischen des Herrn von Chenier übersezt")])]
    assert P.from_record(rec(author))["translator_how"] == "unnamed"        # the author's name is not a translator's


def test_annotators_and_initials():
    kirwan = [("245", [("a", "T"), ("c", ("Aus dem Engl. übersetzt: mit einigen, von Hrn. R. Kirwan erhaltenen Anmerkungen "
                                          "herausgegeben von D. Lorenz Crell"))]),
              ("700", [("a", "Kirwan, Richard"), ("4", "oth")]), ("700", [("a", "Crell, Lorenz"), ("4", "oth")])]
    assert [p["name"] for p in P.from_record(rec(kirwan))["translators"]] != ["Kirwan, Richard"]
    hlw = [("245", [("a", "Tempel zu Gnidus"), ("c", "Aus dem Französischen übersetzt von H. L. W. [i.e. Heinrich Leopold Wagner]")])]
    d = P.from_record(rec(hlw))
    assert d["translator_how"] == "name_only" and d["translators"][0]["name"] == "H. L. W"
    hvb = [("245", [("a", "T"), ("c", "Aus dem Englischen übersezt und herausgegeben von H. von B.")])]
    assert P.from_record(rec(hvb))["translators"][0]["name"] == "H. von B"


def test_supplied_translators_inflected_names_and_authors_after_the_title():
    got = [("245", [("a", "T"), ("b", "Aus dem Englischen übersetzet [von Luise Adelgunde Victorie Gottsched]")]),
           ("700", [("a", "Gottsched, Luise Adelgunde Victorie"), ("4", "oth")])]
    assert P.from_record(rec(got))["translator_how"] == "phrase"
    lange = [("245", [("a", "T"), ("b", "Aus dem Lateinischen übersetzet"), ("c", "durch Johann Langen")]),
             ("700", [("a", "Lange, Johann"), ("4", "oth")])]
    assert P.from_record(rec(lange))["translator_how"] == "phrase"
    paine = [("100", [("a", "Paine, Thomas"), ("4", "aut")]),
             ("245", [("a", "Gesunder Menschenverstand"), ("b", "Aus dem Englischen übersetzt"), ("c", "von Thomas Paine")])]
    assert P.from_record(rec(paine))["translators"] == []                 # $c "von AUTHOR" after the title


def test_seventeenth_century_phrasing():
    serre = [("100", [("a", "Serre, Jean Puget de"), ("4", "aut")]),
             ("245", [("a", "Stunden-Buch der Hoff-Leute"), ("c", ("Aus den Frantzösischen des Herrn von Serre Teutsch gegeben "
                                                                  "Durch Johann Moritz Friedrichen"))]),
             ("700", [("a", "Friedrich, Johann Moritz"), ("4", "oth")])]
    assert [p["name"] for p in P.from_record(rec(serre))["translators"]] == ["Friedrich, Johann Moritz"]
    perkins = [("245", [("a", "Tractatus De Linguae Regimine"), ("c", "Latinitate Donatus a Thoma Draxo ; Aus dem engl. übers")]),
               ("700", [("a", "Drax, Thomas"), ("4", "oth")])]
    assert P.from_record(rec(perkins))["translator_how"] == "phrase"


def test_title_page_names_split_from_identified():
    """D67: a cataloguer-supplied name ([…], 500 note) identifies the translator but is not printed on the title page;
    initials are not a name (the dissertation counts them as anonymous)."""
    supplied = [("100", [("a", "Mosheim, Johann Lorenz von"), ("4", "aut")]),
                ("245", [("a", "Kirchengeschichte"), ("c", "aus dem Lateinischen übersetzt [von Johann August Einem]")]),
                ("700", [("a", "Einem, Johann August"), ("4", "oth")])]
    d = P.from_record(rec(supplied))
    assert d["translator_identified"] == "yes" and d["title_page_names"] == "no"
    printed = [("245", [("a", "Reise"), ("c", "aus dem Englischen übersetzt von Johann Reinhold Forster")]),
               ("700", [("a", "Forster, Johann Reinhold"), ("4", "oth")])]
    assert P.from_record(rec(printed))["title_page_names"] == "yes"
    initials = [("245", [("a", "Briefe"), ("c", "aus dem Französischen übersetzt von G. G.")])]
    d = P.from_record(rec(initials))
    assert d["translator_how"] == "name_only" and d["title_page_names"] == "initials"
    nothing = [("245", [("a", "Predigten"), ("c", "von Jacob Saurin")]), ("100", [("a", "Saurin, Jacob"), ("4", "aut")])]
    assert P.from_record(rec(nothing))["title_page_names"] == "unknown"


def test_gnd_years_and_implausible_lives():
    assert [P._year(x) for x in ("1753-11-03", "[157X]", "-0525", "1517-01", "")] == [1753, 1570, -525, 1517, None]
    assert P.plausible_life(1723, 1786) and not P.plausible_life(1810, 1788) and not P.plausible_life(1723, 1983)
    assert P.plausible_life(None, 1788) and P.plausible_life(-525, -456)
