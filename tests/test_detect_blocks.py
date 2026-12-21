"""pipeline.detect block building: a table-of-contents section is one block (D41); without sections, running heads
and METS types decide as before."""
import pandas as pd

from pipeline.detect import blocks_for_book


def book(rows):
    cols = ["page", "toc_section", "mets_type", "n_words", "kw_head", "head"]
    return pd.DataFrame([dict(zip(cols, r)) for r in rows])


def spans(pages):
    return [(b["pages"][0], b["pages"][-1], b["toc"]) for b in blocks_for_book(pages)]


def test_toc_section_is_one_block_and_ends_with_the_section():
    p = book([(4, "Titelblatt", "", 20, "", ""),
              (5, "Erinnerung.", "", 200, "", ""),
              (6, "Erinnerung.", "", 210, "", ""),
              (7, "Erinnerung.", "", 0, "", ""),          # an empty page inside the section does not end it
              (8, "Erinnerung.", "", 190, "", ""),
              (9, "Erster Theil. Von der Chemie", "", 250, "", ""),
              (10, "Erster Theil. Von der Chemie", "", 250, "", "")])
    assert spans(p) == [(5, 8, "Erinnerung.")]


def test_two_prefaces_in_a_row_stay_apart():
    p = book([(6, "Vorrede des Uebersetzers", "", 200, "", ""),
              (7, "Vorrede des Uebersetzers", "", 200, "", ""),
              (8, "Vorrede", "", 200, "", ""),
              (9, "Vorrede", "", 200, "", ""),
              (10, "Inhaltsverzeichnis", "", 100, "", "")])
    assert spans(p) == [(6, 7, "Vorrede des Uebersetzers"), (8, 9, "Vorrede")]


def test_without_sections_running_heads_decide():
    p = book([(3, "", "", 200, "vorrede", "Vorrede."),
              (4, "", "", 200, "vorrede", "Vorrede."),
              (5, "", "", 200, "", "Vorrede"),
              (6, "", "", 200, "", "Erstes Capitel. Von"),
              (7, "", "", 200, "", "")])
    assert spans(p) == [(3, 5, "")]
