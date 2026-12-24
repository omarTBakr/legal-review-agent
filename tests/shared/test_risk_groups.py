"""The ten headings a long risk list is read under."""

import pytest

from shared.enums.RiskSeverity import RiskSeverity
from shared.risk_groups import GROUPS, OTHER, risk_group
from shared.schemas.key_risk import KeyRisk


@pytest.mark.parametrize(
    ("category", "group"),
    [
        ("termination", "Ending and renewing"),
        ("Automatic Renewal", "Ending and renewing"),
        ("undefined term", "Ending and renewing"),
        ("liability cap", "Liability and indemnity"),
        ("liability insurance", "Liability and indemnity"),
        ("licence fee", "Money and payment"),
        ("license scope", "Ownership and licences"),
        ("source_code", "Ownership and licences"),
        ("change of control", "Control and transfer"),
        ("non-compete", "Exclusivity and competition"),
        ("information", "Confidentiality, data and audit"),
        ("governing law", "Law and disputes"),
        ("service levels", "Delivery and performance"),
        ("procurement", OTHER),
        ("entire agreement", OTHER),
        ("contract formation", OTHER),
        ("", OTHER),
    ],
)
def test_a_category_lands_under_its_heading(category, group):
    assert risk_group(category) == group


def test_there_are_ten_headings_and_the_catch_all_is_last():
    assert len(set(GROUPS)) == 10
    assert GROUPS[-1] == OTHER


def test_a_risk_reports_its_group_and_keeps_the_models_own_words():
    risk = KeyRisk(description="x", severity=RiskSeverity.HIGH, category="early termination").to_dict()

    assert risk["category"] == "early termination"
    assert risk["group"] == "Ending and renewing"


def test_the_model_is_not_told_about_groups():
    assert "group" not in KeyRisk(description="x", severity=RiskSeverity.HIGH, category="term").to_prompt_dict()
