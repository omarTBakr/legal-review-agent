"""
What is wrong with a citation, decided in code.

This is the critic of the citation agent. A model asked whether its own quotes
are right tends to say yes; whether a sentence is in the contract, how long it
is, and whether an explanation only repeats it can simply be looked at.
"""

import re

from business.review.evidence import find_pieces, find_quote, normalize
from shared.schemas.key_risk import KeyRisk

NOT_FOUND = "not found"
STITCHED = "stitched"
TOO_LONG = "too long"
RESTATES = "restates"

# what the model is told about each, in the words it can act on
ADVICE = {
    NOT_FOUND: "This quote is not in the text. Copy the sentence that creates the risk, word for word.",
    STITCHED: "This quote joins sentences that are not next to each other. Quote only the one that creates the risk.",
    TOO_LONG: "This quote is too long. Keep only the sentence that creates the risk, and drop the ones about something else.",
    RESTATES: "The description only repeats the clause. Say what it does and what it costs or prevents, in one sentence.",
}

LONG_WORDS = 80
# share of the description's words that are already in the quote
RESTATED = 0.8

_SENTENCE_END = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")
_WORD = re.compile(r"[a-z]{4,}")


def problems_of(risk: KeyRisk, text: str) -> set[str]:
    """Everything wrong with one risk's citation; empty when there is nothing to fix."""
    found = set()

    if find_quote(risk.quote, text) is None:
        found.add(NOT_FOUND if find_pieces(risk.quote, text) is None else STITCHED)

    if len(risk.quote.split()) > LONG_WORDS and len(_SENTENCE_END.split(risk.quote)) > 1:
        found.add(TOO_LONG)
    if restates(risk.description, risk.quote):
        found.add(RESTATES)

    return found


def restates(description: str, quote: str) -> bool:
    """Whether a description says next to nothing that the quote does not."""
    said = set(_WORD.findall(description.lower()))

    return bool(said) and len(said & set(_WORD.findall(quote.lower()))) / len(said) >= RESTATED


def same_passage(new: str, old: str) -> bool:
    """
    Whether a corrected quote is still about what the old one was about.

    Most of its words have to come from the old quote. Without this, the easy way
    to a quote that is in the contract is to quote some other sentence of it.
    """
    words, before = set(normalize(new).split()), set(normalize(old).split())

    return bool(words) and len(words & before) / len(words) >= 0.5
