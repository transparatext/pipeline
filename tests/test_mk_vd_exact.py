from pipeline.mk_vd_exact import scan_keys


def test_scan_keys_bsb_and_urn_with_slash():
    assert scan_keys("https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb10123456/manifest") == {"bsb:10123456"}
    # Wolfenbüttel URNs carry a slash; cutting there made 143 records share one key
    a = scan_keys("https://nbn-resolving.org/urn:nbn:de:gbv:23-drucke/td-269s4")
    b = scan_keys("https://nbn-resolving.org/urn:nbn:de:gbv:23-drucke/xb-7107-1s")
    assert a and b and a != b


def test_scan_keys_ppn():
    assert "ppn:61234567X" in scan_keys("https://digital.staatsbibliothek-berlin.de/werkansicht?PPN61234567x")
