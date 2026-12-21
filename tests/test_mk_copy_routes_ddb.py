"""DDB copies: the library's own link from DDB's provider_item_id (zvdd object ids)."""
from resolver.mk_copy_routes import ddb_library_link


def test_ddb_library_link():
    assert ddb_library_link("http://www.zvdd.de/object/DE-7/PPN655936262") == \
        "https://resolver.sub.uni-goettingen.de/purl?PPN655936262"
    assert ddb_library_link("http://www.zvdd.de/object/DE-1/PPN1662892845/LOG_0009") == \
        "https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN1662892845"
    assert ddb_library_link("http://www.zvdd.de/object/DE-14/oai:de:slub-dresden:db:id-353711101/LOG_0009") == \
        "http://digital.slub-dresden.de/id353711101"
    assert ddb_library_link("http://www.zvdd.de/object/DE-32/3786432252/LOG_0035") == ""
