"""
Reflexion: the model writes, code checks, and the model corrects what failed.

After Shinn et al. (2023). The model is shown its own answers with what is wrong
with each, says in a sentence what it did wrong, and corrects only those. What
it said is kept for the next try. The critic is `checks.py`, not a model.
"""

import json
from dataclasses import dataclass, field, replace

from business.prompts import get_prompt
from business.review.citations.checks import ADVICE, NOT_FOUND, RESTATES, problems_of, same_passage
from business.review.evidence import verify_risks
from data.clients.llm.interface import LLMInterface
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import LLMConfigurationError, LLMError
from shared.logger import get_logger
from shared.schemas.key_risk import KeyRisk

logger = get_logger(__name__)


@dataclass
class Reflection:
    """What the tries did, for the log and for the evaluation."""

    flagged: int = 0
    corrected: int = 0
    refused: int = 0
    calls: int = 0
    looked_up: int = 0
    notes: list[str] = field(default_factory=list)

    def add(self, other: "Reflection") -> None:
        for name in ("flagged", "corrected", "refused", "calls", "looked_up"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.notes += other.notes


async def reflect(
    llm: LLMInterface, document: str, text: str, risks: list[KeyRisk], tries: int
) -> tuple[list[KeyRisk], Reflection]:
    """
    The same risks, in the same order, with better citations where that worked.

    Never returns fewer risks, and never a worse citation than it was given. A
    try that fails leaves things as they are.
    """
    risks = list(risks)
    done = Reflection(flagged=sum(bool(problems_of(risk, text)) for risk in risks))

    for _ in range(tries):
        wrong = {number: found for number, risk in enumerate(risks, 1) if (found := problems_of(risk, text))}
        if not wrong:
            break

        try:
            done.calls += 1
            raw = await llm.complete_json(
                get_prompt(PromptName.CITATION_REFLECT),
                pdf_key=document,
                notes="\n".join(f"- {note}" for note in done.notes) or "none, this is the first try",
                findings=_as_json(risks, wrong),
                markdown=text,
            )
        except LLMConfigurationError:
            raise
        except LLMError as exc:
            logger.warning("%s: could not correct the citations: %s", document, str(exc)[:200])
            break

        if note := str(raw.get("reflection") or "").strip():
            done.notes.append(note[:500])

        before = done.corrected
        corrections = raw.get("corrections")
        for correction in corrections if isinstance(corrections, list) else []:
            number = _number(correction)
            if number not in wrong:
                continue
            better = improved(risks[number - 1], correction, text)
            if better is None:
                done.refused += 1
            else:
                risks[number - 1] = better
                done.corrected += 1

        if done.corrected == before:
            # nothing it said was any better, so asking the same again is a waste
            break

    return risks, done


def improved(risk: KeyRisk, correction: dict, text: str) -> KeyRisk | None:
    """
    The risk with the parts of a correction that make it better, or None.

    The quote and the description are judged apart, so a good explanation is not
    lost because the quote beside it was wrong.
    """
    best = risk
    quote = str(correction.get("quote") or "").strip()
    description = str(correction.get("description") or "").strip()

    if quote and quote != risk.quote and same_passage(quote, risk.quote):
        (candidate,) = verify_risks([replace(risk, quote=quote)], text)
        before, after = (problems_of(item, text) - {RESTATES} for item in (risk, candidate))
        # found at last counts as better, even when there is still something to tidy
        if NOT_FOUND not in after and (after < before or NOT_FOUND in before):
            best = candidate

    if (
        description
        and RESTATES in problems_of(risk, text)
        and RESTATES not in problems_of(replace(best, description=description), text)
    ):
        best = replace(best, description=description)

    return best if best is not risk else None


def _as_json(risks: list[KeyRisk], wrong: dict[int, set[str]]) -> str:
    return json.dumps(
        [
            {
                "number": number,
                "category": risks[number - 1].category,
                "description": risks[number - 1].description,
                "page": risks[number - 1].page,
                "quote": risks[number - 1].quote,
                "wrong": [ADVICE[problem] for problem in sorted(found)],
            }
            for number, found in wrong.items()
        ],
        indent=1,
        ensure_ascii=False,
    )


def _number(correction) -> int:
    try:
        return int(correction["number"])
    except (KeyError, TypeError, ValueError):
        return 0
