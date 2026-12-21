"""The rights audit never hides a missing statement behind its host's usual one, and finds hosts without a register row."""
import pytest
import pandas as pd

from scripts import rights_audit as ra


def test_missing_statement_is_counted_as_not_recorded():
    sets = {"vd18": pd.DataFrame([
        {"manifest": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb1/manifest", "source": "d",
         "n_mdz": "3"},
        {"manifest": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb2/manifest", "source": "d",
         "n_mdz": "2"},
        {"manifest": "https://new.host.example/m.json", "source": "d", "n_tesseract": "1"},
    ])}
    rights = {"https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb1/manifest": "rs-NoC-NC"}
    reg = {"api.digitale-sammlungen.de": "MDZ"}
    a = ra.audit(sets, rights, reg)
    assert a["by"][("vd18", "api.digitale-sammlungen.de")] == {"rs-NoC-NC": 1, ra.NOT_RECORDED: 1}
    assert a["not_recorded"]["vd18"] == 2
    assert a["limiting"]["vd18"] == 1
    assert a["missing"] == {"new.host.example": 1}
    assert a["routes"]["vd18"]["n_mdz"] == 5
    out = ra.render(a, reg)
    assert "new.host.example" in out and "**none**" in out


def test_limiting_classes():
    assert ra.limiting("rs-NoC-NC") and ra.limiting("cc-by-nc-sa") and ra.limiting("cc-by-sa")
    assert not ra.limiting("pdm") and not ra.limiting("cc0") and not ra.limiting("cc-by")


@pytest.mark.needs_data('legal/sources.csv')
def test_register_covers_its_hosts():
    reg = ra.register_hosts()
    for h in ("api.digitale-sammlungen.de", "iiif.onb.ac.at", "opendata.uni-halle.de", "archive.org"):
        assert h in reg
