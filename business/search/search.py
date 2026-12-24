"""
Finding the clauses a question is about, across a project's contracts.

Two rankings, merged. Meaning finds "terminate for convenience" when somebody
asks about getting out early; words find a party's name or a defined term, which
an embedding blurs. A cross-encoder may then read the best of both next to the
question and put them in order. A clause the question names, "Section 8.2",
comes first whatever the rankings say. evaluation/retrieval measures each part.
"""

from business.search.chunking import chunk_document
from business.search.exact import named_exactly
from business.search.fusion import reciprocal_rank_fusion
from business.search.words import rank_by_words
from data.clients.embedder import OllamaEmbedder
from data.clients.reranker import Reranker
from data.database.chunk_store import ChunkStore, StoredChunk
from shared.exceptions.retrieval import EmbeddingError, RerankError
from shared.logger import get_logger

logger = get_logger(__name__)

# meaning counts double: on the 50 tuning contracts it found far more than words
# did, and this mix was the best or second best at every amount of text
MEANING_WEIGHT = 2.0

# how deep each ranking is read before merging
CANDIDATES = 100

# how many of each the reranker reads: it is the slow part
PER_RANKING = 50

# With the reranker, its order is merged with the order by meaning, and words
# only choose what it gets to read. The small constant lets a first place count.
# Best of ten mixes on the tuning contracts; evaluation/README.md has the held-out result.
RERANK_K = 10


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
    reranker: Reranker | None = None,
) -> list[StoredChunk]:
    """
    The clauses most likely to answer `question`, best first, within `budget` characters.

    With the embedding model down the words alone still answer, and with the
    reranker down the merged order stands: worse, and far better than an error.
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

    order = [item for item in reciprocal_rank_fusion(rankings, weights=weights) if item in by_id]
    if reranker is not None:
        order = reranked(reranker, question, order, rankings, by_id)

    exact = [chunks[position].id for position in named_exactly([chunk.text for chunk in chunks], question)]

    return take_within([by_id[item] for item in dict.fromkeys([*exact, *order])], budget)


def reranked(
    reranker: Reranker, question: str, order: list[int], rankings: list[list[int]], by_id: dict[int, StoredChunk]
) -> list[int]:
    """The best clauses of each ranking in the cross-encoder's order, merged with the first ranking; then the rest."""
    candidates = {item for ranking in rankings for item in ranking[:PER_RANKING]}
    pool = [item for item in order if item in candidates]

    try:
        scores = dict(zip(pool, reranker.score(question, [by_id[item].for_search for item in pool]), strict=True))
    except RerankError:
        logger.warning("searching without the reranker", exc_info=True)
        return order

    # sorted is stable, so a tie keeps the merged order
    best = sorted(pool, key=lambda item: -scores[item])
    merged = [item for item in reciprocal_rank_fusion([best, rankings[0]], k=RERANK_K) if item in by_id]

    return list(dict.fromkeys([*merged, *order]))


def take_within(chunks: list[StoredChunk], budget: int) -> list[StoredChunk]:
    """The first chunks that fit; one always does, whatever its length."""
    chosen, used = [], 0

    for chunk in chunks:
        if chosen and used + len(chunk.text) > budget:
            break
        chosen.append(chunk)
        used += len(chunk.text)

    return chosen
