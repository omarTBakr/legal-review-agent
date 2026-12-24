"""
Reflexion: the model writes, code checks, and the model corrects what failed.

After Shinn et al. (2023). The model is shown its own answers with what is wrong
with each, says in a sentence what it did wrong, and corrects only those. What
it said is kept for the next try. The critic is `checks.py`, not a model.
"""

import json
from dataclasses import dataclass, field, replace

from business.prompts import get_prompt
from business.review.citations.checks import ADVICE, better, problem_of, same_passage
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
    done = Reflection(flagged=sum(bool(problem_of(risk.quote, text)) for risk in risks))

    for _ in range(tries):
        wrong = {number: found for number, risk in enumerate(risks, 1) if (found := problem_of(risk.quote, text))}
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
            fixed = improved(risks[number - 1], correction, text)
            if fixed is None:
                done.refused += 1
            else:
                risks[number - 1] = fixed
                done.corrected += 1

        if done.corrected == before:
            # nothing it said was any better, so asking the same again is a waste
            break

    return risks, done


def improved(risk: KeyRisk, correction: dict, text: str) -> KeyRisk | None:
    """The risk with the corrected quote, or None when that is no better than the one it has."""
    quote = str(correction.get("quote") or "").strip()
    if not same_passage(quote, risk.quote) or not better(quote, risk.quote, text):
        return None

    return verify_risks([replace(risk, quote=quote)], text)[0]


def _as_json(risks: list[KeyRisk], wrong: dict[int, str]) -> str:
    return json.dumps(
        [
            {
                "number": number,
                "category": risks[number - 1].category,
                "description": risks[number - 1].description,
                "page": risks[number - 1].page,
                "quote": risks[number - 1].quote,
                "wrong": ADVICE[found],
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
