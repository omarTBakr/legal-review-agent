"""
Cutting a contract into the pieces a search can find.

A contract is already divided by the people who wrote it: into clauses. So a
chunk starts where a clause starts, and only a clause too long to be one result
is cut again, at a sentence end. Every chunk belongs to exactly one page, so an
answer built on it can cite that page without guessing.
"""

import re
from dataclasses import dataclass

from business.documents.batching import iter_batch_pages

# long enough to hold most clauses whole, short enough that ten fit in a prompt
MAX_CHARACTERS = 1200
# below this a piece is a heading or a stray line, and joins what follows it
MIN_CHARACTERS = 200

# "3.", "3.2", "(a)" on its own is left alone: a sub-item means little without its clause
_CLAUSE = re.compile(
    r"^[ \t#*_>-]*(?:(?:ARTICLE|Article|SECTION|Section|CLAUSE|Clause|SCHEDULE|Schedule|EXHIBIT|Exhibit)\s+[\dIVXLA-Z]+\b"
    r"|\d{1,2}(?:\.\d{1,2}){0,3}\.?[ \t*_]+(?=\S)"
    r"|#{1,6}\s+\S)",
    re.MULTILINE,
)
_PARAGRAPH = re.compile(r"\n[ \t]*\n\s*")
_SENTENCE = re.compile(r"(?<=[.;:])\s+")
_CONTENTS_LINE = re.compile(r"(?:\s{2,}|\.{3,}|\t)\s*\d{1,3}\b")
_HEADING_NOISE = re.compile(r"[#*_>]+")


@dataclass(frozen=True)
class Chunk:
    """One searchable piece of a document."""

    index: int
    page: int
    heading: str
    text: str
    # where the text sits on its page, so the evaluation can compare positions
    start: int = 0
    end: int = 0

    @property
    def for_embedding(self) -> str:
        """The text with its heading in front, when the heading is not already in it."""
        if not self.heading or self.heading in self.text:
            return self.text

        return f"{self.heading}\n{self.text}"


def split_spans(text: str, maximum: int = MAX_CHARACTERS, minimum: int = MIN_CHARACTERS) -> list[tuple[int, int, bool]]:
    """
    Cuts `text` into (start, end, starts_a_clause) spans that cover all of it.

    Works on positions, not on copies, so nothing between two chunks can be lost
    without a test noticing.
    """
    clauses = {match.start() for match in _CLAUSE.finditer(text)}
    cuts = sorted({0, len(text)} | clauses | {match.end() for match in _PARAGRAPH.finditer(text)})

    spans: list[tuple[int, int, bool]] = []
    start = 0
    opens_clause = 0 in clauses

    for left, right in zip(cuts, cuts[1:], strict=False):
        at_clause = left in clauses

        if left > start and ((at_clause and left - start >= minimum) or right - start > maximum):
            spans.append((start, left, opens_clause))
            start, opens_clause = left, at_clause
        elif left == start:
            opens_clause = at_clause

        # one paragraph longer than a chunk may be: cut it at sentence ends
        while right - start > maximum:
            cut = _sentence_cut(text, start, start + maximum)
            spans.append((start, cut, opens_clause))
            start, opens_clause = cut, False

    if start < len(text):
        spans.append((start, len(text), opens_clause))

    return spans


def _sentence_cut(text: str, start: int, limit: int) -> int:
    """The last sentence end in the second half of the window, or a space, or the limit."""
    floor = start + (limit - start) // 2
    ends = [match.end() for match in _SENTENCE.finditer(text, floor, limit)]
    if ends:
        return ends[-1]

    space = text.rfind(" ", floor, limit)

    return space + 1 if space > 0 else limit


def heading_of(text: str) -> str:
    """The first line of a clause, cleaned, when it is short enough to be a title."""
    line = next((line for line in text.splitlines() if line.strip()), "")
    line = _HEADING_NOISE.sub("", line).strip()
    if _CONTENTS_LINE.search(line):
        # "Section 9.01 Survival    38": a table of contents, not a clause
        return ""
    # "8.2 Termination for convenience. Either party may ..." -> its title only
    title = re.match(r"^((?:\w+\s+)?[\dIVX.]+\s*[^.:]{3,80})[.:]", line)
    if title:
        line = title.group(1).strip()

    return line if len(line) <= 90 else ""


def chunk_page(text: str, page: int, first_index: int = 0, heading: str = "") -> tuple[list[Chunk], str]:
    """One page's chunks, and the heading still open at the bottom of it."""
    chunks = []

    for start, end, opens_clause in split_spans(text):
        body = text[start:end].strip()
        if not body:
            continue
        if opens_clause:
            heading = heading_of(body)
        chunks.append(Chunk(index=first_index + len(chunks), page=page, heading=heading, text=body, start=start, end=end))

    return chunks, heading


def chunk_document(markdown: str) -> list[Chunk]:
    """
    Every chunk of a document stored with `<!-- page N -->` markers.

    A clause that runs over a page keeps its heading on the next one, which is
    what makes the second half of it findable at all.
    """
    chunks: list[Chunk] = []
    heading = ""

    for number, text in iter_batch_pages(markdown):
        found, heading = chunk_page(text, number, len(chunks), heading)
        chunks.extend(found)

    return chunks
