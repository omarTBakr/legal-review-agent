"""
Quotes by number: the model points at sentences, and code copies them.

A model asked to copy a passage sometimes rewords it, joins two, or makes one up.
Asked for sentence numbers it can still point at the wrong sentence, but what is
shown to the reader is always the contract's own words.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from business.documents.batching import PAGE_MARKER_PATTERN
from data.clients.llm.interface import LLMInterface
from shared.schemas.prompt import Prompt

# below this a piece is a heading or a clause number and joins what follows it: given
# a number of its own, a heading was often all the model pointed at
MIN_CHARACTERS = 70
# a range longer than this is the model pointing at a page, not at a clause
MAX_SENTENCES = 15

# how far off a number may be, and how clearly another sentence has to fit better
NEAR = 2
POOR_FIT, GOOD_FIT, CLEARLY_BETTER = 0.3, 0.5, 0.3
# a sentence further away has to say it nearly outright
FAR_FIT = 0.6

# "19" and "Page 16 of 80" are not sentences
_PAGE_NUMBER = re.compile(r"\W*(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?\W*", re.IGNORECASE)
_WORD = re.compile(r"[a-z]{4,}|\d+")
# "Autoliv, Inc. (the Company)" and "A.M. Best" are not sentence ends, and a blank
# line before a small letter is a line break inside a sentence
_CUT = re.compile(
    r"(?<=[.?!:])(?<!\bInc\.)(?<!\bLtd\.)(?<!\bCo\.)(?<!\bCorp\.)(?<!\bNo\.)(?<!\b[A-Z]\.)\s+(?=[A-Z(\[“\"])"
    r"|\n[ \t]*\n\s*(?![a-z\s])"
)


@dataclass(frozen=True)
class Numbered:
    """An excerpt with its sentences numbered from 1, and where each one is."""

    text: str
    source: str
    # (page, start, end) of each sentence in `source`
    sentences: list[tuple[int, int, int]]

    def passage(self, first, last, about: str = "") -> tuple[int, str] | None:
        """
        The page and the words of a range of sentences; None when there is no such sentence.

        `about` is what the model says the sentence means. When a neighbour says
        that and this one does not, the number was off by one or two.
        """
        try:
            first, last = sorted((int(first), int(last)))
        except (TypeError, ValueError):
            return None
        if not 1 <= first <= last <= len(self.sentences):
            # in a long paragraph the model may count on past the last number
            meant = self._meant(about, GOOD_FIT)
            if meant is None:
                return None
            first = last = meant

        elif about:
            first, last = self._aimed(first, last, about)
        last = min(last, first + MAX_SENTENCES - 1)
        page, start, _ = self.sentences[first - 1]
        words = PAGE_MARKER_PATTERN.sub(" ", self.source[start : self.sentences[last - 1][2]])

        return page, words.strip()

    def _fitting(self, about: str) -> Callable[[int, int], float]:
        """How much of `about` is in a range of sentences."""
        wanted = set(_WORD.findall(about.lower()))

        def fit(first: int, last: int) -> float:
            start, end = self.sentences[first - 1][1], self.sentences[last - 1][2]
            return len(wanted & set(_WORD.findall(self.source[start:end].lower()))) / max(1, len(wanted))

        return fit

    def _meant(self, about: str, enough: float) -> int | None:
        """The sentence that says what `about` says, when there is one."""
        fit = self._fitting(about)
        best = max(range(1, len(self.sentences) + 1), key=lambda place: fit(place, place), default=0)

        return best if best and fit(best, best) >= enough else None

    def _aimed(self, first: int, last: int, about: str) -> tuple[int, int]:
        """The range that was meant: the one given, a neighbour, both when it introduces a list, or one far away."""
        fit = self._fitting(about)
        here = fit(first, last)
        if here >= POOR_FIT:
            return first, last

        around = [
            place
            for place in range(max(1, first - NEAR), min(len(self.sentences), last + NEAR) + 1)
            if not first <= place <= last
        ]
        near = max(around, key=lambda place: (fit(place, place), -abs(place - first)), default=0)
        if near and fit(near, near) >= max(GOOD_FIT, here + CLEARLY_BETTER):
            introduces = near > last and self.source[: self.sentences[last - 1][2]].endswith(":")
            return (first, near) if introduces else (near, near)

        far = self._meant(about, max(FAR_FIT, here + CLEARLY_BETTER))
        return (far, far) if far else (first, last)


def number_sentences(markdown: str) -> Numbered:
    """Puts "[n] " before every sentence, and leaves the page markers where they are."""
    sentences: list[tuple[int, int, int]] = []
    shown: list[str] = []
    markers = list(PAGE_MARKER_PATTERN.finditer(markdown))
    # text before the first marker belongs to no page
    parts = [(0, 0, markers[0].start() if markers else len(markdown))]
    for position, marker in enumerate(markers, start=1):
        end = markers[position].start() if position < len(markers) else len(markdown)
        parts.append((int(marker.group(1)), marker.end(), end))

    for position, (page, start, end) in enumerate(parts):
        if position:
            shown.append(markers[position - 1].group(0))
        for left, right in _spans(markdown, start, end):
            if _PAGE_NUMBER.fullmatch(markdown, left, right):
                shown.append(markdown[left:right])
                continue
            sentences.append((page, left, right))
            shown.append(f"[{len(sentences)}] {markdown[left:right]}")

    return Numbered("\n".join(shown), markdown, sentences)


def _spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    left = start

    for cut in [*_CUT.finditer(text, start, end), None]:
        stop = cut.start() if cut else end
        piece = text[left:stop]
        if cut and len(piece.strip()) < MIN_CHARACTERS:
            continue
        if piece.strip():
            spans.append((left + len(piece) - len(piece.lstrip()), left + len(piece.rstrip())))
        left = cut.end() if cut else end

    # nothing follows the last piece, so a short one ("19", a page number) joins the one before
    if len(spans) > 1 and spans[-1][1] - spans[-1][0] < MIN_CHARACTERS:
        spans[-2:] = [(spans[-2][0], spans[-1][1])]

    return spans


async def ask_for_risks(llm: LLMInterface, prompt: Prompt, markdown: str, **variables) -> dict:
    """The model's reply about an excerpt, with every risk's quote and page, whichever way the prompt asks for them."""
    if not prompt.cites_by_number:
        return await llm.complete_json(prompt, markdown=markdown, **variables)

    numbered = number_sentences(markdown)
    raw = await llm.complete_json(prompt, markdown=numbered.text, **variables)
    risks = raw.get("key_risks")

    for risk in risks if isinstance(risks, list) else []:
        if not isinstance(risk, dict):
            continue
        about = str(risk.get("description") or "")
        if found := numbered.passage(risk.get("first_sentence"), risk.get("last_sentence"), about):
            risk["page"], risk["quote"] = found

    return raw
