"""
Putting the parts of a long contract back together, in code.

A model used to do this by writing every risk out again, which costs a second
full answer and can lose or reword a finding on the way. Nothing here needs
judgement: the parts share no pages, so the only true duplicate is the same
words reported as the same kind of risk.
"""

import json

from business.review.evidence import normalize
from shared.schemas.key_risk import KeyRisk
from shared.schemas.legal_advice import LegalAdvice


def merge_risks(parts: list[LegalAdvice]) -> list[KeyRisk]:
    """Every distinct risk of every part, worst first, in document order within a severity."""
    kept: dict[tuple[str, str], KeyRisk] = {}

    for part in parts:
        for risk in part.key_risks:
            key = (normalize(risk.quote), risk.category.lower())
            if key not in kept or risk.severity > kept[key].severity:
                kept[key] = risk

    return sorted(kept.values(), key=lambda risk: (risk.severity, -(risk.page or 0)), reverse=True)


def parts_for_summary(parts: list[LegalAdvice]) -> str:
    """What the summary is written from: no quotes, which it does not need."""
    return "\n\n".join(
        json.dumps(
            {
                "summary": part.summary,
                "risks": [f"{risk.severity.value}: {risk.description}" for risk in part.key_risks],
                "question": part.question if part.needs_human else "",
            },
            indent=2,
        )
        for part in parts
    )


def merged_advice(raw: dict, parts: list[LegalAdvice]) -> LegalAdvice:
    """The model's summary and question, with the risks of the parts. Raises ValueError as from_model does."""
    if not isinstance(raw, dict):
        raise ValueError(f"advice must be an object, got {type(raw).__name__}")

    advice = LegalAdvice.from_model({**raw, "key_risks": []})
    advice.key_risks = merge_risks(parts)
    advice.malformed_risks = sum(part.malformed_risks for part in parts)

    return advice
