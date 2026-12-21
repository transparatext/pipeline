"""Back-references ("Dessen", "Deffen", "Ejusd.") are not author names: the author pass B inferred from the
catalogue context is used instead (dedupe keys, the model's input, the K10plus search); knowledge guesses are not
shown to the model."""
from pipeline.mk_dedupe import author_best, author_shown, name_key


def test_backref_has_no_key():
    for b in ("Dessen", "Deffen", "Desselben", "Derselbe"):
        assert name_key(b) == ""


def test_author_best_skips_backrefs():
    assert author_best("Dessen", "Livius, Titus", "Dessen") == "Livius, Titus"
    assert author_best("Cuvier, G.", "Cuvier, Georges", "Cuvier, G.") == "Cuvier, G."
    assert author_best("", "", "") == ""


def test_author_shown():
    assert author_shown("Dessen", "Dessen", "Livius, Titus", "context") == "Livius, Titus (from catalogue context)"
    assert author_shown("", "", "Dumas, Alexandre", "context") == "Dumas, Alexandre (from catalogue context)"
    assert author_shown("", "", "Dumas, Alexandre", "knowledge") == ""      # a guess: not shown
    assert author_shown("Dessen", "Dessen", "Livius", "knowledge") == "Dessen"  # left as printed
    assert author_shown("Bancroft, G.", "Bancroft, G.", "Bancroft, George", "printed") == "Bancroft, G."
