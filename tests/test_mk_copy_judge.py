"""The accepted copies must reach survey_all under the provider names it picks by."""
from resolver.mk_copy_judge import provider_of


def test_mdz_copies_are_named_as_survey_all_expects():
    assert provider_of("https://www.digitale-sammlungen.de/view/bsb11760085", "MDZ (Bamberg)") == "BSB München (MDZ)"


def test_k10plus_provider_unwrapped():
    assert provider_of("https://digital.slub-dresden.de/ppn325854351", "K10plus (SLUB Dresden)") == "SLUB Dresden"
    assert provider_of("https://play.google.com/store/books/details?id=x", "Google Books") == "Google Books"


def test_provider_of_ddb():
    assert provider_of("https://nbn-resolving.org/urn:nbn:de:gbv:3:3-34619", "DDB (ULB Sachsen-Anhalt)") == "ULB Halle"
    assert provider_of("http://digital.slub-dresden.de/id330730231", "DDB (SLUB)") == "SLUB Dresden"
    assert provider_of("https://www.digitale-sammlungen.de/view/bsb11450187", "DDB (BSB)") == "BSB München (MDZ)"
