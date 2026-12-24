"""
What is wrong with a citation, decided in code.

This is the critic of the citation agent. A model asked whether its own quotes
are right tends to say yes; whether a sentence is in the contract can simply be
looked at.

Two things are deliberately not checked, because correcting them made reviews
worse on the tuning contracts:

- Long quotes. The agent cut them to one sentence and nothing reported the
  sentences it dropped: the share of marked text quoted fell from 70% to 65%.
- Descriptions that share most of their words with the clause. The judge marks
  those among the best (0.78 for the explanation, over 1,131 of them) and the
  freest rewordings lowest (0.45).
"""

from business.review.evidence import find_pieces, find_quote, normalize

NOT_FOUND = "not found"
STITCHED = "stitched"

# what the model is told about each, in the words it can act on
ADVICE = {
    NOT_FOUND: "This quote is not in the text. Copy the sentence that creates the risk, word for word.",
    STITCHED: "This quote joins sentences that are not next to each other. Quote only the one that creates the risk.",
}


def problem_of(quote: str, text: str) -> str:
    """What is wrong with one quote, or "" when it is a passage of the text."""
    if find_quote(quote, text) is not None:
        return ""

    return NOT_FOUND if find_pieces(quote, text) is None else STITCHED


def better(new: str, old: str, text: str) -> bool:
    """Whether a corrected quote is nearer to being a passage of the text. A stitched one beats one not found."""
    order = ("", STITCHED, NOT_FOUND)

    return order.index(problem_of(new, text)) < order.index(problem_of(old, text))


def same_passage(new: str, old: str) -> bool:
    """
    Whether a corrected quote is still about what the old one was about.

    Most of its words have to come from the old quote. Without this, the easy way
    to a quote that is in the contract is to quote some other sentence of it.
    """
    words, before = set(normalize(new).split()), set(normalize(old).split())

    return bool(words) and len(words & before) / len(words) >= 0.5
