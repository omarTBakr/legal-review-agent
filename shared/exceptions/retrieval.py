from shared.exceptions.base import AIAgentError


class RetrievalError(AIAgentError):
    """Searching the contracts did not work; callers fall back to word matching."""


class EmbeddingError(RetrievalError):
    """The embedding model could not be reached, or answered with something unusable."""
