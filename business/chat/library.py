"""
The documents one conversation may look at: those of one project.

The tools are handed this and nothing else, so a document outside the project
cannot be named, whatever a question or a contract's text asks for.

Blocking bucket reads throughout; the tools run in a thread.
"""

import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from business.review.compare import _stem
from business.review.register import current_reviews
from data.storage.advice_store import read_advice, read_markdown
from shared.config import Settings
from shared.exceptions.storage import ObjectNotFoundError
from shared.exceptions.validation import ValidationError
from shared.schemas.legal_advice import LegalAdvice
from shared.schemas.project import ProjectReview

# a stored text and its advice do not change, but a review still running does
CACHE_SECONDS = 120
CACHE_DOCUMENTS = 64
READERS = 8

_cache: OrderedDict[tuple, tuple[float, object]] = OrderedDict()


def clear_cache() -> None:
    _cache.clear()


@dataclass(frozen=True)
class Document:
    """A contract under the name people and the model use for it."""

    name: str
    pdf_key: str
    task_id: str
    in_focus: bool


class Library:
    """A project's current documents, plus those of the review being asked about."""

    def __init__(self, project_id: str, reviews: list[ProjectReview], focus: str, settings: Settings) -> None:
        self.project_id = project_id
        self.reviews = {review.task_id: review for review in reviews}
        self.focus = focus
        self._settings = settings

        current = {review.task_id for review in current_reviews(reviews)}
        chosen = [review for review in reviews if review.task_id in current or review.task_id == focus]
        # the review being asked about comes first, everywhere
        chosen.sort(key=lambda review: review.task_id != focus)

        self.documents: list[Document] = []
        for review in chosen:
            for pdf_key in review.pdf_keys:
                name = self._name(pdf_key, earlier=review.task_id not in current)
                self.documents.append(Document(name, pdf_key, review.task_id, review.task_id == focus))

    def _name(self, pdf_key: str, earlier: bool) -> str:
        """The file's own name; two with the same one are told apart by a number."""
        base = _stem(pdf_key) + (" (earlier round)" if earlier else "")
        taken = {document.name for document in self.documents}
        name, count = f"{base}.pdf", 1
        while name in taken:
            count += 1
            name = f"{base} ({count}).pdf"

        return name

    def find(self, name: str) -> list[Document]:
        """
        The document called `name`, or every document when no name is given.

        Forgiving about how it is written, never about which one is meant: a name
        that fits two documents is refused rather than settled by order.
        """
        wanted = name.strip().lower()
        if not wanted:
            return self.documents

        exact = [document for document in self.documents if wanted in (document.name.lower(), document.pdf_key.lower())]
        matches = exact or [document for document in self.documents if wanted.removesuffix(".pdf") in document.name.lower()]
        if len(matches) == 1:
            return matches

        known = ", ".join(document.name for document in (matches or self.documents)[:20])
        raise ValidationError(f"{'more than one' if matches else 'no'} document matches {name!r}. Documents: {known}")

    def name_of(self, pdf_key: str) -> str:
        return next((document.name for document in self.documents if document.pdf_key == pdf_key), f"{_stem(pdf_key)}.pdf")

    def text(self, pdf_key: str) -> str | None:
        return self._read("text", pdf_key, read_markdown)

    def advice(self, pdf_key: str) -> LegalAdvice | None:
        return self._read("advice", pdf_key, read_advice)

    def advice_of(self, documents: list[Document]) -> list[tuple[Document, LegalAdvice | None]]:
        """Several documents' advice, read side by side."""
        with ThreadPoolExecutor(READERS) as pool:
            return list(zip(documents, pool.map(lambda document: self.advice(document.pdf_key), documents), strict=True))

    def _read(self, kind: str, pdf_key: str, read: Callable):
        """None when it was never stored, and that is not remembered: it may be a moment away."""
        key = (kind, pdf_key)
        held = _cache.get(key)
        if held and time.monotonic() - held[0] < CACHE_SECONDS:
            return held[1]

        try:
            value = read(pdf_key, self._settings, self._settings.s3_projects)
        except ObjectNotFoundError:
            return None

        _cache[key] = (time.monotonic(), value)
        while len(_cache) > CACHE_DOCUMENTS:
            _cache.popitem(last=False)

        return value
