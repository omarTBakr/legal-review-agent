"""
What a question names outright: "Section 8.2", or words it puts in quotation marks.

Neither ranking handles these. An embedding blurs a clause number, and the word
ranking drops single digits, because "8" is on every page. A clause somebody
asks for by its number is not a matter of ranking at all.
"""

import re

from business.review.evidence import normalize

# a clause that is only mentioned a hundred times should not fill the answer
MOST = 4

_NUMBER = r"\d{1,2}(?:\.\d{1,2}){0,3}"
_NAMED = re.compile(
    rf"\b(?:section|clause|article|paragraph|sec\.|§)\s*({_NUMBER})\b|\b(\d{{1,2}}(?:\.\d{{1,2}}){{1,3}})\b", re.IGNORECASE
)
_QUOTED = re.compile(r"[\"“]([^\"“”]{3,80})[\"”]")


def named_exactly(texts: list[str], question: str) -> list[int]:
    """Indices of the clauses a question names, the clause itself before those that mention it."""
    numbers = {first or second for first, second in _NAMED.findall(question)}
    phrases = {normalize(phrase) for phrase in _QUOTED.findall(question)}
    if not numbers and not phrases:
        return []

    found = []
    for index, text in enumerate(texts):
        flat = normalize(text)
        if any(_opens(flat, number) for number in numbers):
            found.append((0, index))
        elif any(phrase in flat for phrase in phrases) or any(_mentions(flat, number) for number in numbers):
            found.append((1, index))

    return [index for _, index in sorted(found)[:MOST]]


def _opens(text: str, number: str) -> bool:
    return re.match(rf"(?:section|clause|article|paragraph)?\s*{re.escape(number)}(?![\d.]*\d)", text) is not None


def _mentions(text: str, number: str) -> bool:
    return re.search(rf"(?:section|clause|article|paragraph)s?\s+{re.escape(number)}(?![\d.]*\d)", text) is not None
