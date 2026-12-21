"""Public IDs (D60): check character, minting order, never reused, retire / return, and the committed register."""
import pandas as pd

from scripts import mint_ids as m


def test_check_char_is_orcids():
    assert m.check_char("000000021825009") == "7"          # ORCID's documented example 0000-0002-1825-0097
    assert m.check_char("000000021694233") == "X"          # 0000-0002-1694-233X
    assert m.valid(m.make_id("R", 123)) and not m.valid("R000123-0" if m.check_char("000123") != "0" else "R000123-1")


def test_mint_sorted_never_reused_and_retired_ids_return():
    reg = m.load().iloc[0:0]
    cur = {"record": {"vd18:2", "vd18:1"}, "copy": set(), "paratext_set": set()}
    reg, c = m.mint(reg, cur, "2026-12-10")
    assert list(reg.anchor) == ["vd18:1", "vd18:2"] and c["record"]["new"] == 2
    first = dict(zip(reg.anchor, reg.public_id))
    cur2 = {"record": {"vd18:1", "vd18:3"}, "copy": set(), "paratext_set": set()}
    reg, _ = m.mint(reg, cur2, "2026-12-11")
    reg = m.retire(reg, cur2, "2026-12-11")
    st = dict(zip(reg.anchor, reg.status))
    assert st == {"vd18:1": "active", "vd18:2": "retired", "vd18:3": "active"}
    assert reg.set_index("anchor").public_id["vd18:3"] not in first.values()      # numbers are never reused
    reg, c = m.mint(reg, {"record": {"vd18:1", "vd18:2", "vd18:3"}, "copy": set(), "paratext_set": set()}, "x")
    assert dict(zip(reg.anchor, reg.status))["vd18:2"] == "active" and c["record"]["reactivated"] == 1
    assert reg.set_index("anchor").public_id["vd18:2"] == first["vd18:2"]
    assert m.check(reg) == []


def test_released_ids_are_never_retired_silently():
    reg, _ = m.mint(m.load().iloc[0:0], {"record": {"a"}, "copy": set(), "paratext_set": set()}, "d")
    reg.loc[:, "released"] = "v1"
    reg = m.retire(reg, {"record": set(), "copy": set(), "paratext_set": set()}, "d")
    assert reg.status.tolist() == ["active"]


def test_check_finds_broken_registers():
    reg, _ = m.mint(m.load().iloc[0:0], {"record": {"a", "b"}, "copy": set(), "paratext_set": set()}, "d")
    dup = pd.concat([reg, reg.iloc[[0]]])
    assert m.check(dup)
    bad = reg.copy()
    bad.loc[0, "status"], bad.loc[0, "successor"] = "merged", "R999999-9"
    assert m.check(bad)


def test_committed_register_keeps_its_rules():
    assert m.check(m.load()) == []
