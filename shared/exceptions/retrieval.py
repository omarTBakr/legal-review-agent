from shared.exceptions.base import AIAgentError


class RetrievalError(AIAgentError):
    """Searching the contracts did not work; callers fall back to word matching."""


class EmbeddingError(RetrievalError):
    """The embedding model could not be reached, or answered with something unusable."""


class RerankError(RetrievalError):
    """The reranker could not be reached, or did not score every clause; the search keeps its own order."""
