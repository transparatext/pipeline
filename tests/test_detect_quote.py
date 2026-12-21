"""Evidence-quote check (pipeline.quote, D41): real quotes pass despite elisions, line-end hyphens, spacing and
silently corrected OCR; labels the model was shown count as such; invented, reordered or short-and-fuzzy ones don't."""
from pipeline.detect import quote_check
from pipeline.quote import check, fold

TEXT = ("Vorrede des Ueberſetzers . Ich wage es , ungeachtet so mancher im Drucke ſchon erſchienenen Ueber- "
        "ſehung der Aeneis , auch die meine in die Hande des deutſchen Publikums zu übergeben . Sollte meine "
        "Uebersehung dem Hrn. Hofrath Frank zu Gesichte kommen , so wird er mir es verzeihen . Es hatte dieſer "
        "Hochwürdige P. Bellecius in feinem Werk die Sache ſo vorgetragen , daß ein Ueberſezzer wenig thun kann .")


def test_exact():
    assert check("Ich wage es, ungeachtet so mancher im Drucke schon erschienenen Uebersehung der Aeneis", TEXT)[0] == "exact"
    assert check("Sollte meine Uebersehung dem Hrn. Hofrath ... so wird er mir es verzeihen", TEXT)[0] == "exact"
    assert check("Vorrede des Ueberſetzers", TEXT) == ("exact", 1.0)


def test_ocr_corrected_quote_is_an_ocr_variant():
    st, score = check("Es hatte dieser Hochwürdige P. Bellecius in seinem Werk die Sache so vorgetragen", TEXT)
    assert st == "ocr_variant" and score >= 0.9
    st, _ = check("Ich wage es, ungeachtet so mancher im Drucke schon erschienenen Übersetzung", TEXT)
    assert st == "ocr_variant"
    assert fold("Ueberſezzung") == fold("Übersetzung")


def test_invented_reordered_and_short_fuzzy_fail():
    assert check("so wird er mir es verzeihen ... Ich wage es, ungeachtet", TEXT)[0] == "unverified"
    st, score = check("Ich habe diese Uebersetzung aus Liebe zum Vaterlande unternommen", TEXT)
    assert st == "unverified" and score < 0.9
    assert check("seinem Werk", TEXT)[0] == "unverified"        # short: exact or nothing
    assert check("", TEXT) == ("unverified", 0.0)


def test_label_the_model_was_shown():
    assert check("Vorrede des Verfassers", TEXT, ("Vorrede des Verfaßers", ""))[0] == "label"
    assert check("Vorrede des Verfassers", TEXT, ("Widmung",))[0] == "unverified"


def test_detect_wrapper():
    assert quote_check("Vorrede des Verfassers", TEXT, ("Vorrede des Verfassers",))[:2] == ("label", 1)
    assert quote_check("Ich habe diese Uebersetzung aus Liebe zum Vaterlande unternommen", TEXT)[1] == 0
