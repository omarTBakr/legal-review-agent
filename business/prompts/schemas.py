"""
What a reply may look like, for providers that enforce a schema.

A schema stops a reply without a page or a severity from being written at all.
It says nothing about whether the reply is true. The fields are in the order the
model should think in: which sentences, then what they say, then how bad it is.
"""

from shared.enums.RiskSeverity import RiskSeverity

_RISK = {
    "first_sentence": {"type": "integer"},
    "last_sentence": {"type": "integer"},
    "description": {"type": "string"},
    "category": {"type": "string"},
    "severity": {"type": "string", "enum": [severity.value for severity in RiskSeverity]},
    "location": {"type": "string"},
    "recommended_action": {"type": "string"},
    "confidence": {"type": "number"},
}


def _exactly(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_RISKS = {"type": "array", "items": _exactly(_RISK)}

RISKS_ONLY = _exactly({"key_risks": _RISKS})
ADVICE = _exactly(
    {
        "key_risks": _RISKS,
        "needs_human": {"type": "boolean"},
        "question": {"type": "string"},
        "summary": {"type": "string"},
    }
)
