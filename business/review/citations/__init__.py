"""
The citation agent: every risk's quote and explanation, checked and corrected.

Reflexion first (`reflect.py`), for everything the checks find wrong in one
part of a contract, in one call per try. Then ReAct (`look_up.py`), only for the
quotes that are still not in the contract. ReAct for every risk would take over
a hundred thousand calls for the evaluation's 510 contracts.
"""

import asyncio

from business.review.citations.checks import NOT_FOUND, problem_of
from business.review.citations.look_up import look_up
from business.review.citations.reflect import Reflection, reflect
from business.review.evidence import verify_risks
from data.clients.llm.interface import LLMInterface
from shared.config import get_setting
from shared.logger import get_logger
from shared.schemas.key_risk import KeyRisk

logger = get_logger(__name__)

__all__ = ["Reflection", "cite_well"]


async def cite_well(llm: LLMInterface, document: str, text: str, risks: list[KeyRisk]) -> tuple[list[KeyRisk], Reflection]:
    """
    The risks with their citations checked against `text` and, where it worked, corrected.

    Every risk comes back. One whose quote was never found stays unverified, so a
    person knows to look: dropping it could hide a real risk behind a bad quote.
    """
    settings = get_setting()
    risks = verify_risks(risks, text)
    risks, done = await reflect(llm, document, text, risks, settings.legal_citation_tries)

    if settings.legal_citation_look_up:
        missing = [index for index, risk in enumerate(risks) if problem_of(risk.quote, text) == NOT_FOUND]
        found = await asyncio.gather(*(look_up(llm, document, text, risks[index]) for index in missing))
        for index, better in zip(missing, found, strict=True):
            if better is not None:
                risks[index] = better
                done.looked_up += 1

    if done.flagged:
        logger.info(
            "%s: %d citation(s) flagged, %d corrected, %d refused, %d looked up",
            document,
            done.flagged,
            done.corrected,
            done.refused,
            done.looked_up,
        )

    return risks, done
