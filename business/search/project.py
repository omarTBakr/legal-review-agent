"""Searching a project's contracts, whatever state the index is in."""

import threading
from collections import defaultdict
from collections.abc import Callable

from business.search.chunking import chunk_document
from business.search.exact import named_exactly
from business.search.search import index_document, search_project, take_within
from business.search.words import rank_by_words
from data.clients.embedder import OllamaEmbedder
from data.clients.reranker import Reranker
from data.database.chunk_store import ChunkStore, StoredChunk
from shared.config import get_setting
from shared.exceptions.retrieval import RetrievalError
from shared.logger import get_logger

logger = get_logger(__name__)

# two questions at once must not index the same document side by side
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


def ensure_indexed(project_id: str, pdf_keys: list[str], text_of: Callable[[str], str | None]) -> None:
    """Indexes the documents that are not yet. Raises RetrievalError when the database or the model is away."""
    store, embedder = ChunkStore(), OllamaEmbedder()

    with _locks[project_id]:
        ready = store.indexed(project_id, embedder.index_name)
        for pdf_key in pdf_keys:
            text = None if pdf_key in ready else text_of(pdf_key)
            if text:
                count = index_document(project_id, pdf_key, text, embedder, store)
                logger.info("indexed %s: %d clauses", pdf_key, count)


def find_clauses(
    project_id: str, question: str, pdf_keys: list[str], text_of: Callable[[str], str | None], budget: int
) -> list[StoredChunk]:
    """
    The clauses of `pdf_keys` most likely to answer `question`, best first.

    A document nobody has searched before is indexed on the way, which is how
    contracts reviewed before there was an index become searchable. With no
    database or no embedding model the clauses are cut on the spot and ranked by
    their words: worse, and far better than no answer.
    """
    if not pdf_keys:
        return []

    try:
        ensure_indexed(project_id, pdf_keys, text_of)

        reranker = Reranker() if get_setting().reranker_enabled else None

        return search_project(project_id, question, OllamaEmbedder(), ChunkStore(), budget, pdf_keys, reranker)
    except RetrievalError as exc:
        logger.warning("searching by words only: %s", str(exc).splitlines()[0])

    return _by_words(question, pdf_keys, text_of, budget)


def _by_words(question: str, pdf_keys: list[str], text_of: Callable[[str], str | None], budget: int) -> list[StoredChunk]:
    chunks: list[StoredChunk] = []
    for pdf_key in pdf_keys:
        for chunk in chunk_document(text_of(pdf_key) or ""):
            chunks.append(StoredChunk(len(chunks), pdf_key, chunk.page, chunk.heading, chunk.text, chunk.index))

    ranked = rank_by_words([chunk.for_search for chunk in chunks], question)
    exact = named_exactly([chunk.text for chunk in chunks], question)

    return take_within([chunks[position] for position in dict.fromkeys([*exact, *ranked])], budget)
