"""
Finding the clauses a question is about, across a project's contracts.

Two rankings, merged. Meaning finds "terminate for convenience" when somebody
asks about getting out early; words find "Section 8.2" and a party's name, which
an embedding blurs. evaluation/retrieval measures the pair against each alone
and against the page search this replaced.
"""

from business.search.chunking import chunk_document
from business.search.fusion import reciprocal_rank_fusion
from business.search.words import rank_by_words
from data.clients.embedder import OllamaEmbedder
from data.database.chunk_store import ChunkStore, StoredChunk
from shared.exceptions.retrieval import EmbeddingError
from shared.logger import get_logger

logger = get_logger(__name__)

# meaning counts double: on the 50 tuning contracts it found far more than words
# did, and this mix was the best or second best at every amount of text
MEANING_WEIGHT = 2.0

# how deep each ranking is read before merging
CANDIDATES = 100


def index_document(project_id: str, pdf_key: str, markdown: str, embedder: OllamaEmbedder, store: ChunkStore) -> int:
    """Makes one document searchable. Returns how many clauses it was cut into."""
    chunks = chunk_document(markdown)
    vectors = embedder.embed_passages([chunk.for_embedding for chunk in chunks])
    store.replace(project_id, pdf_key, embedder.index_name, chunks, vectors)

    return len(chunks)


def search_project(
    project_id: str,
    question: str,
    embedder: OllamaEmbedder,
    store: ChunkStore,
    budget: int,
    pdf_keys: list[str] | None = None,
) -> list[StoredChunk]:
    """
    The clauses most likely to answer `question`, best first, within `budget` characters.

    With the embedding model down the words alone still answer: worse, and far
    better than an error.
    """
    chunks = store.load(project_id, embedder.index_name, pdf_keys)
    by_id = {chunk.id: chunk for chunk in chunks}
    words = [chunks[position].id for position in rank_by_words([chunk.for_search for chunk in chunks], question)]
    rankings, weights = [words[:CANDIDATES]], [1.0]

    try:
        vector = embedder.embed_question(question)
        rankings.insert(0, store.nearest(project_id, embedder.index_name, vector, CANDIDATES, pdf_keys))
        weights.insert(0, MEANING_WEIGHT)
    except EmbeddingError:
        logger.warning("searching by words only", exc_info=True)

    ranked = [by_id[item] for item in reciprocal_rank_fusion(rankings, weights=weights) if item in by_id]

    return take_within(ranked, budget)


def take_within(chunks: list[StoredChunk], budget: int) -> list[StoredChunk]:
    """The first chunks that fit; one always does, whatever its length."""
    chosen, used = [], 0

    for chunk in chunks:
        if chosen and used + len(chunk.text) > budget:
            break
        chosen.append(chunk)
        used += len(chunk.text)

    return chosen
