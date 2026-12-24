"""
The definitions a part of a contract relies on but does not contain.

A long contract is read a few pages at a time, and "the Fee shall not exceed the
Cap" means nothing to someone who has not seen page 2. The sentences that define
the terms a part uses are found here, in code, and sent along with it.
"""

import re

from business.documents.batching import PAGE_MARKER_PATTERN

MAX_CHARACTERS = 4000
MAX_ONE_DEFINITION = 500

_QUOTED_TERM = r"[\"“]\**(?P<term>[A-Z][\w&'’/ -]{1,60}?)\**[\"”]"
_DEFINITION = re.compile(
    _QUOTED_TERM
    + r"(?:\s*\([^)]{0,80}\))?\s*(?:shall\s+|will\s+)?(?:mean|have\s+the\s+meaning|has\s+the\s+meaning|refer|include)s?\b"
)
# the end of the sentence, or of the paragraph, whichever comes first
_END = re.compile(r"[.;](?=\s|$)|\n\s*\n")


def find_definitions(markdown: str) -> dict[str, str]:
    """Every defined term of a document, with the sentence that defines it. The first definition wins."""
    text = PAGE_MARKER_PATTERN.sub("", markdown)
    found: dict[str, str] = {}

    for match in _DEFINITION.finditer(text):
        term = " ".join(match["term"].split())
        end = _END.search(text, match.end())
        sentence = text[match.start() : end.end() if end else len(text)]
        found.setdefault(term, " ".join(sentence.split())[:MAX_ONE_DEFINITION])

    return found


def definitions_for(part: str, document: str, budget: int = MAX_CHARACTERS) -> str:
    """
    The definitions `part` needs and does not already hold, as a list for the prompt.

    The terms it uses most come first, so what the budget cuts matters least.
    """
    known = find_definitions(part)
    needed = []

    for term, sentence in find_definitions(document).items():
        if term in known:
            continue
        uses = len(re.findall(rf"\b{re.escape(term)}\b", part))
        if uses:
            needed.append((-uses, term, sentence))

    lines, used = [], 0
    for _, _, sentence in sorted(needed):
        if used + len(sentence) > budget:
            continue
        lines.append(f"- {sentence}")
        used += len(sentence)

    return "\n".join(lines)
