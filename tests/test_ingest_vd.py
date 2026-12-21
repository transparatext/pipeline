"""Stage 1 (VD ingest) must keep every source row and normalize years/titles predictably."""
import pytest
from pathlib import Path

import pandas as pd

from pipeline.ingest_vd import RAW, ingest_vd17, ingest_vd18, parse_year, title_key


def test_parse_year():
    assert parse_year("1785") == (1785, "")
    assert parse_year(5785) == (1785, "anno_lucis")     # Masonic year in the VD18 export
    assert parse_year("1900") == (None, "implausible")  # "Polyeuct der Märtyrer" in the VD18 export
    assert parse_year("3000") == (None, "implausible")
    assert parse_year(None) == (None, "missing")


def test_title_key_unifies_period_spellings():
    assert title_key("Uebersetzung") == title_key("Übersetzung")
    assert title_key("Geſchichte") == title_key("Geschichte")
    assert title_key("Schrifft, Altes und Neues") == title_key("schrifft altes und neues")
    assert title_key("Theil") == title_key("Teil")


@pytest.mark.needs_data('data/raw/VD17_translations.xlsx', 'data/raw/VD18_translations.xlsx')
def test_every_source_row_becomes_exactly_one_record():
    for fn, name in ((ingest_vd17, "VD17_translations.xlsx"), (ingest_vd18, "VD18_translations.xlsx")):
        src = pd.read_excel(RAW / name, dtype=str)
        rec = fn(RAW / name)
        assert len(rec) == len(src)
        assert rec.record_id.is_unique
        assert sorted(rec.source_row) == list(range(2, len(src) + 2))
