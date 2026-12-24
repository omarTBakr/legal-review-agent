"""Retry policies, one per kind of work, one per file.

    from shared.enums.RetryPolicy import StorageRetryPolicy

    execute_activity(..., retry_policy=StorageRetryPolicy())

`RetryProfile` resolves the same policies by name, for tuning that comes from
configuration rather than from the call site.
"""

from shared.enums.RetryPolicy.LLMRetryPolicy import LLMRetryPolicy
from shared.enums.RetryPolicy.ParsingRetryPolicy import ParsingRetryPolicy
from shared.enums.RetryPolicy.RetryProfile import RetryProfile, get_retry_policy
from shared.enums.RetryPolicy.StorageRetryPolicy import StorageRetryPolicy
from shared.enums.RetryPolicy.StrictRetryPolicy import StrictRetryPolicy

__all__ = [
    "LLMRetryPolicy",
    "ParsingRetryPolicy",
    "RetryProfile",
    "StorageRetryPolicy",
    "StrictRetryPolicy",
    "get_retry_policy",
]
