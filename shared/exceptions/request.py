from shared.exceptions.base import AIAgentError


class NotFoundError(AIAgentError):
    """The project, review or task that was asked about does not exist."""


class ConflictError(AIAgentError):
    """The request makes sense, but not in the state things are in."""


class IdempotencyConflict(ConflictError):
    """Raised when a key is reused for a different request."""
