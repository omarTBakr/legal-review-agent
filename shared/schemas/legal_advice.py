from dataclasses import dataclass, field

from shared.enums.ReviewDecision import ReviewDecision
from shared.logger import get_logger
from shared.schemas.key_risk import KeyRisk

logger = get_logger(__name__)


@dataclass
class LegalAdvice:
    """
    What the model produced for one document.

    `s3_path` is empty until the advice has been stored; the workflow fills it
    in on the way out.
    """

    summary: str
    key_risks: list[KeyRisk] = field(default_factory=list)
    needs_human: bool = False
    question: str = ""
    review_decision: ReviewDecision = ReviewDecision.AUTO_APPROVED
    s3_path: str = ""
    # risks the model returned that could not be read, and were dropped. Kept as
    # a number rather than discarded silently: "we found three risks" and "we
    # found three and lost one" are different claims about a document
    malformed_risks: int = 0
    # pages the model could not be made to review, such as "pages 6-10"
    unread_pages: list[str] = field(default_factory=list)
    # exhibits and schedules the document refers to and does not contain
    missing_attachments: list[str] = field(default_factory=list)
    # why there is no review of this document; empty when there is one
    error: str = ""

    @classmethod
    def from_model(cls, raw: dict) -> "LegalAdvice":
        """
        Validates a model reply into advice.

        This is the boundary where the LLM stops being trusted. A reply whose
        *shape* is wrong — not an object, no summary, key_risks not a list —
        raises ValueError, which the activity turns into an LLMResponseError and
        retries: the model did not follow the format and asking again is the
        right move.

        Every risk that is kept satisfies the complete evidence and review
        contract. A malformed one is dropped and counted in `malformed_risks`:
        one missing page number is no reason to throw away forty good findings
        and pay for them again. When more than half are malformed the model did
        not follow the format, and the reply is refused.
        """
        if not isinstance(raw, dict):
            raise ValueError(f"advice must be an object, got {type(raw).__name__}")

        summary = str(raw.get("summary", "")).strip()
        if not summary:
            raise ValueError("advice needs a summary")

        # a reply that stops after the summary is an unfinished answer. Read as
        # "no risks" it told the client a contract was clean that nobody checked
        if "key_risks" not in raw:
            raise ValueError("advice needs key_risks, even when it is empty")

        risks = raw["key_risks"] or []
        if not isinstance(risks, list):
            raise ValueError("key_risks must be a list")

        needs_human = bool(raw.get("needs_human", False))
        question = str(raw.get("question", "")).strip()
        if needs_human and not question:
            raise ValueError("needs_human is set but no question was asked")

        parsed, problems = [], []
        for risk in risks:
            try:
                parsed.append(KeyRisk.from_model(risk))
            except ValueError as exc:
                problems.append(str(exc))

        if len(problems) > len(parsed):
            raise ValueError(f"{len(problems)} of {len(risks)} risks are malformed, the first: {problems[0]}")
        if problems:
            logger.warning("dropped %d of %d risks as malformed, the first: %s", len(problems), len(risks), problems[0])

        return cls(
            summary=summary,
            key_risks=parsed,
            needs_human=needs_human,
            question=question,
            malformed_risks=len(problems),
        )

    @property
    def worst_severity(self):
        """The severity of the most serious risk, or None when there are none."""
        return max((risk.severity for risk in self.key_risks), default=None)
