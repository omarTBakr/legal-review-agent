from business.review.merge_risks import merge_risks
from shared.enums.RiskSeverity import RiskSeverity
from shared.schemas.key_risk import KeyRisk
from shared.schemas.legal_advice import LegalAdvice

QUOTE = "Neither party may assign this Agreement."


def part(*risks):
    return LegalAdvice(summary="Part.", key_risks=list(risks))


def risk(quote=QUOTE, severity=RiskSeverity.LOW, page=1, category="assignment"):
    return KeyRisk(description="d", severity=severity, quote=quote, page=page, category=category)


def test_the_same_words_twice_are_one_risk_at_the_higher_severity():
    merged = merge_risks([part(risk()), part(risk(quote=QUOTE.upper(), severity=RiskSeverity.HIGH, page=12))])

    assert [(found.severity, found.page) for found in merged] == [(RiskSeverity.HIGH, 12)]


def test_one_clause_can_be_two_kinds_of_risk():
    assert len(merge_risks([part(risk(), risk(category="change of control"))])) == 2


def test_a_similar_clause_elsewhere_is_its_own_risk():
    assert len(merge_risks([part(risk()), part(risk(quote="Neither party may assign this Agreement or any Order."))])) == 2


def test_worst_first_and_then_in_document_order():
    merged = merge_risks([part(risk("a", page=2), risk("b", page=1)), part(risk("c", RiskSeverity.CRITICAL, page=30))])

    assert [found.quote for found in merged] == ["c", "b", "a"]
