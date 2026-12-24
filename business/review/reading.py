"""
The parts of a review that need the whole document, in one place.

Shared by the activities and by the evaluation, so what is measured is what runs.
"""

import asyncio
from dataclasses import dataclass, field, replace

from business.prompts import get_prompt
from business.review.citations import Reflection, cite_well
from business.review.evidence import verify_risks
from business.review.merge_risks import merge_risks
from business.review.missing_facts import missing_attachments, missing_question
from business.review.second_look import excerpts_to_reread, only_new
from business.review.sentences import ask_for_risks
from data.clients.llm.interface import LLMInterface
from shared.config import get_setting
from shared.enums.PromptName import PromptName
from shared.exceptions.llm import LLMConfigurationError, LLMError, LLMResponseError
from shared.logger import get_logger
from shared.schemas.key_risk import KeyRisk
from shared.schemas.legal_advice import LegalAdvice

logger = get_logger(__name__)

# excerpts of one document sent to the model together
AT_ONCE = 4


@dataclass
class SecondLook:
    """What reading the unquoted clauses again added, and what of it failed."""

    risks: list[KeyRisk] = field(default_factory=list)
    malformed: int = 0
    excerpts: int = 0
    failed: int = 0
    replies: list[dict] = field(default_factory=list)
    reflection: Reflection = field(default_factory=Reflection)


async def look_again(llm: LLMInterface, document: str, markdown: str, risks: list[KeyRisk]) -> SecondLook:
    """
    Asks about every clause no risk was quoted from.

    An excerpt that fails is counted and passed over: the first reading is
    already a complete review, and this only adds to it. A wrong key or an
    unknown provider still raises, because every excerpt would fail the same way.
    """
    excerpts = excerpts_to_reread(markdown, risks)
    gate = asyncio.Semaphore(AT_ONCE)
    reflection = Reflection()

    async def read(number: int, excerpt: str) -> tuple[LegalAdvice, dict] | None:
        async with gate:
            try:
                raw = await ask_for_risks(
                    llm,
                    get_prompt(PromptName.SECOND_LOOK, get_setting().legal_second_look_version),
                    excerpt,
                    pdf_key=document,
                    part_number=number,
                    part_count=len(excerpts),
                )
                advice = _parsed(raw)
                advice.key_risks, done = await cite_well(llm, document, excerpt, advice.key_risks)
                # text is missing between the passages of an excerpt, so a quote can be
                # in the excerpt and still join two places of the contract
                advice.key_risks = verify_risks(advice.key_risks, markdown)
            except LLMConfigurationError:
                raise
            except LLMError as exc:
                logger.warning("%s: second look %d of %d failed: %s", document, number, len(excerpts), str(exc)[:200])
                return None

        reflection.add(done)
        return advice, raw

    answers = await asyncio.gather(*(read(number, excerpt) for number, excerpt in enumerate(excerpts, start=1)))
    read_well = [answer for answer in answers if answer is not None]

    return SecondLook(
        risks=only_new([risk for advice, _ in read_well for risk in advice.key_risks], risks),
        malformed=sum(advice.malformed_risks for advice, _ in read_well),
        excerpts=len(excerpts),
        failed=len(excerpts) - len(read_well),
        replies=[raw for _, raw in read_well],
        reflection=reflection,
    )


def _parsed(raw: dict) -> LegalAdvice:
    try:
        # the prompt asks for no summary; everything else is held to the usual rules
        return LegalAdvice.from_model({**raw, "summary": "second look"} if isinstance(raw, dict) else raw)
    except ValueError as exc:
        raise LLMResponseError(f"unusable second look: {exc}") from exc


def with_second_look(advice: LegalAdvice, look: SecondLook) -> LegalAdvice:
    """The advice with what the second look found, worst first."""
    return replace(
        advice,
        key_risks=merge_risks([advice, LegalAdvice(summary="", key_risks=look.risks)]),
        malformed_risks=advice.malformed_risks + look.malformed,
    )


def with_missing_facts(advice: LegalAdvice, markdown: str) -> LegalAdvice:
    """
    The advice with what code found to be missing from the document.

    The model's own question is kept: it read the clauses, and one question at a
    time is what the person answering sees.
    """
    question = "" if advice.needs_human else missing_question(markdown)

    return replace(
        advice,
        needs_human=advice.needs_human or bool(question),
        question=advice.question or question,
        missing_attachments=missing_attachments(markdown),
    )
