"""
What deserves a second look: the text no risk was quoted from.

Reading a contract once, a model skips clauses, and it cannot say which. Code
can: it has every clause and every quote. So whatever was left unquoted is put
together again and read once more, and the clauses already covered are not paid
for twice.

Choosing clauses by topic words was tried first. On the 50 tuning contracts it
brought back 14 of the 59 passages the review had never quoted; everything left
unquoted brings back 50, for about half the text.
"""

import re

from business.documents.batching import PAGE_MARKER
from business.review.evidence import normalize
from business.search.chunking import chunk_document
from shared.schemas.chunk import Chunk
from shared.schemas.key_risk import KeyRisk

# less unquoted text than this in a clause is a heading, a date or a tail
MIN_UNQUOTED = 200
# one model call's worth: about five pages
MAX_CHARACTERS = 15000

_SENTENCE = re.compile(r"(?<=[.;:])\s+|\n\s*\n")
_SHORTEST = 25
# a quote may start or stop in the middle of a sentence
_EDGE = 50


def _is_quoted(sentence: str, quotes: list[str]) -> bool:
    for quote in quotes:
        if sentence in quote or quote in sentence:
            return True
        if len(sentence) > _EDGE and (sentence[:_EDGE] in quote or sentence[-_EDGE:] in quote):
            return True

    return False


def left_unquoted(markdown: str, risks: list[KeyRisk], minimum: int = MIN_UNQUOTED) -> list[Chunk]:
    """The clauses with at least `minimum` characters that no risk quotes, in document order."""
    quotes = [quote for risk in risks if (quote := normalize(risk.quote))]
    left = []

    for chunk in chunk_document(markdown):
        unquoted = 0
        for sentence in _SENTENCE.split(chunk.text):
            words = normalize(sentence)
            if len(words) >= _SHORTEST and not _is_quoted(words, quotes):
                unquoted += len(sentence)
        if unquoted >= minimum:
            left.append(chunk)

    return left


def excerpts_to_reread(markdown: str, risks: list[KeyRisk], budget: int = MAX_CHARACTERS) -> list[str]:
    """Those clauses as excerpts for the model, each with its page markers and small enough for one call."""
    excerpts: list[str] = []
    parts: list[str] = []
    page, used = None, 0

    for chunk in left_unquoted(markdown, risks):
        if parts and used + len(chunk.text) > budget:
            excerpts.append("\n\n".join(parts))
            parts, page, used = [], None, 0
        if chunk.page != page:
            page = chunk.page
            parts.append(PAGE_MARKER.format(number=page))
        parts.append(chunk.text)
        used += len(chunk.text)

    if parts:
        excerpts.append("\n\n".join(parts))

    return excerpts


def only_new(found: list[KeyRisk], known: list[KeyRisk]) -> list[KeyRisk]:
    """What the second look adds: a passage that was already quoted is not reported twice."""
    quotes = [normalize(risk.quote) for risk in known]

    return [
        risk
        for risk in found
        if (words := normalize(risk.quote)) and not any(quote and (words in quote or quote in words) for quote in quotes)
    ]
