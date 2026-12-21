"""Duplicate sets across catalogues (pipeline.set_dupes): scan keys, and the keeper rule (VD before MK)."""
import pytest
import pandas as pd

from pipeline import set_dupes as sd


def test_scan_key_mdz_by_bsb_number():
    a = "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10707876/manifest"
    b = "https://www.digitale-sammlungen.de/view/bsb10707876"
    assert sd.scan_key(a) == sd.scan_key(b) == "bsb10707876"


def test_shingles_ignore_long_s_and_case():
    assert sd.shingles(sd.words("Die Vorrede des Ueberſetzers an den Leser")) == \
        sd.shingles(sd.words("die vorrede des uebersetzers an den leser"))


@pytest.mark.needs_data('data/interim/records_vd.csv')
def test_keeper_is_the_vd_set_and_review_bands_are_not_merged():
    sets = pd.DataFrame(dict(record_id=["mk:x#1", "vd18:zz1", "vd18:zz2"], corpus=["mk", "vd18", "vd18"],
                             manifest=["m1", "m1", "m3"], words=["500", "480", "300"], n_failed=["0", "0", "0"],
                             also_records=["", "", ""]))
    sets["records"] = [[r] for r in sets.record_id]
    P = pd.DataFrame(dict(set_a=["mk:x#1", "vd18:zz1"], set_b=["vd18:zz1", "vd18:zz2"],
                          relation=["same_scan", "partial_text"], containment=[1.0, 0.4], of_larger=[0.9, 0.3]))
    G = sd.groups(sets, P)
    assert set(G.set_id) == {"mk:x#1", "vd18:zz1"}
    k = G[G.keeper]
    assert list(k.set_id) == ["vd18:zz1"]
    assert G.set_index("set_id").at["mk:x#1", "folds_into"] == "vd18:zz1"
