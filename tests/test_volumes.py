from resolver.volumes import manifest_volume, parse_volume, rank


def test_parse_volume_shapes():
    assert parse_volume("3.1781") == ((3,), 1781)
    assert parse_volume("7,1") == ((7, 1), None)
    assert parse_volume("Fünfter Theil")[0] == (5,)
    assert parse_volume("Tome sixième")[0] == (6,)
    assert parse_volume("VII. Band")[0] == (7,)
    assert parse_volume("Anderer Theil")[0] == (2,)
    assert parse_volume("Tome Dix-Neuvieme")[0] is None     # a compound ordinal: unknown, never 9
    assert parse_volume("")[0] is None


def test_manifest_volume():
    assert manifest_volume("Allgemeine Weltgeschichte … Zeit. 10,1, ... welcher die Geschichte") == "10,1"
    assert manifest_volume("Rondelet, Jean Baptiste: Theoretisch-praktische Anleitung zur Kunst zu bauen. 3") == "3"
    assert manifest_volume("Briefe an einen Freund. Leipzig 1770") == ""


def test_rank_year_then_first_volume():
    # 1772_002: David transcribed volume 7,1 of 1772; volume 10,1 (1771) was taken before D58
    copies = {"10,1": 1771, "7,1": 1772, "5,2": 1770, "11": 1773}
    best = min(copies, key=lambda v: rank(v, copies[v], 1772))
    assert best == "7,1"
    # no year match: the first volume
    assert min(["3", "1", "2"], key=lambda v: rank(v, None, 1800)) == "1"
    # a copy without a volume label comes last
    assert rank("", None, 1800) > rank("4", None, 1800)
