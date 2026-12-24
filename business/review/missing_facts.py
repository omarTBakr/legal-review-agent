"""
Facts a contract should state and does not, found in code.

The model is told to ask when a fact is missing, and often forgets. Whether a
contract names its governing law, or leaves a party blank, can be checked by
reading for the words, so it is not left to the model.
"""

import re

_LAW = re.compile(
    r"govern(?:ed|ing|s)\b.{0,120}?\blaws?\b|\blaws?\b.{0,120}?\b(?:govern|appl(?:y|ies|icable))"
    r"|(?:construed|interpreted|enforced)\b.{0,120}?\blaws?\b|\blaws? of (?:the )?(?:State|Commonwealth|Province|England|People)",
    re.IGNORECASE | re.DOTALL,
)
_OPENING = 3000
_BLANK_PARTY = re.compile(
    r"\b(?:between|among|by and between)\b[^.]{0,200}?(?:_{4,}|\[\s*(?:name|party|company|client|●|•)?\s*\])", re.I | re.S
)

_ATTACHMENT = r"(?P<kind>Exhibit|Schedule|Annex|Appendix|Attachment)\s+(?P<name>[A-Z]\b|\d{1,2}\b)"
_REFERENCE = re.compile(_ATTACHMENT)
_HEADING = re.compile(r"^[ \t#*_>|]*" + _ATTACHMENT, re.MULTILINE | re.IGNORECASE)


def missing_question(markdown: str) -> str:
    """One question about what the advice depends on and the document lacks, or ""."""
    if not markdown.strip():
        return ""

    if _BLANK_PARTY.search(markdown[:_OPENING]):
        return "A party's name is left blank in this contract. Who are the parties, and which one is the client?"
    if not _LAW.search(markdown):
        return "The contract does not say which law governs it. Which country's or state's law applies?"

    return ""


def missing_attachments(markdown: str) -> list[str]:
    """The exhibits and schedules the text refers to that are not in the document."""
    attached = {_label(match) for match in _HEADING.finditer(markdown)}

    return sorted({_label(match) for match in _REFERENCE.finditer(markdown)} - attached)


def _label(match: re.Match) -> str:
    return f"{match['kind'].title()} {match['name'].upper()}"
