"""resolver.k10plus.is_free: which K10plus links count as a free digitized copy."""
from resolver.k10plus import is_free


def test_kostenfrei_and_online_reproduction():
    assert is_free("https://example.org/x", "Kostenfrei | Digitalisierung")
    assert is_free("https://example.org/x", "", "776$o")


def test_open_libraries_without_a_note():
    assert is_free("https://resolver.sub.uni-goettingen.de/purl?PPN505425467", "")
    assert is_free("https://nbn-resolving.de/urn:nbn:de:gbv:3:1-799120", "")
    assert is_free("https://dx.doi.org/10.25673/32187", "")


def test_licensed_never():
    assert not is_free("https://nl.sub.uni-goettingen.de/id/0737500400?origin=/collection/nlh-ecc",
                       "Full text online | Deutschlandweit zugänglich")
    assert not is_free("https://www.degruyterbrill.com/document/doi/10.1515/x/html", "")
    assert not is_free("https://go.gale.com/ps/i.do?id=GALE", "")
    assert not is_free("https://www.gbv.de/dms/belser/aszese/72628-1.pdf", "Deutschlandweit zugänglich")
    assert not is_free("https://nbn-resolving.de/urn:nbn:de:gbv:3:1-1", "lizenzpflichtig")
