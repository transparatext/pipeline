"""Boundary rules for Messkatalog entries (pipeline/mk_bounds.py): line classifiers on real OCR lines."""
from pipeline.mk_bounds import continuation, ends_entry, starts_entry


def test_imprint_ends():
    assert ends_entry("8. Berlin, bey C. F. Himburgen.")
    assert ends_entry("Kupferberg. à [6 B.] geh.")
    assert ends_entry("Joh. Wilh. Harpetern. 1 Thlr. 4 gr.")
    assert ends_entry("lae, apud eundem. in 8.")


def test_not_ends():
    assert not ends_entry("chäologie für Nichtgelehrte. 2r Thl. Aus dem Franz. des")  # volume, not a price
    assert not ends_entry("Grammar des Lindley Murrey deutsch bearb. gr. 12. Wien, Fr.")  # name runs on
    assert not ends_entry("Die Tageszeiten aus dem Italienischen des Abbate Parini. 8. Zürich, bey.")
    assert not ends_entry("Vasari, Giorgio, Leben der ausgezeichnetsten Maler, Bildhauer u.")
    assert not ends_entry("Wwe. Berger-Levrault et fils. (1 Bl., 108 S. 12.) cart. 5 Sgr. A. u. d. T.:")
    assert not ends_entry("Jahrh. Aus d. Franz. von Dr. M. Runkel. 2. Bd. 8. [22 B.]")  # place follows


def test_heads():
    assert starts_entry("Herbst, J. F. W. Bersuch einer Naturgeschichte der Krabben und Krebse.")
    assert starts_entry("Voltaire's komische Romane u. Erzählungen. Neu überſeßt.")
    assert starts_entry("Derselbe, die Denksprüche Salomo's, übersetzt und für")
    assert starts_entry("Diefelbe. 25. Aufl. Ebend. geh. weiß Pap. n. - 22½; Velinpap. n. 1. 10.")  # OCR f for s
    assert starts_entry("von Steinwehr, W. B. A. Rede zur Vertheidigung des Wißes der Deut-")


def test_not_heads():
    assert not starts_entry("Weimar, L. Ind. Compt. [33]. 3.")
    assert not starts_entry("Kiel, Univers.-Buchh. [171 B. u. ill. Bilder.] geb. 1 Thlr.")
    assert not starts_entry("Aus dem Englischen. VII Th. in zwoen Abtheilungen, welcher die indianis")
    assert not starts_entry("XVIII, S. 1-144 u. 4 lith. Taff. gr. 8°) geh.")
    assert not starts_entry("gart, Megler. geh. 3 Bde. vollst.")


def test_continuation():
    assert continuation("tiones, miracul. SS. Angelorum continens", "beneficia,appari-")
    assert not continuation("die corsischen Brüder. Aus dem Franz. von W. L. Wesché.", "Bochn. gr. 12. Leipzig, Kollmann.")
