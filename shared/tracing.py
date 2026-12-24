"""
Tracing with Langfuse: what each model call cost, how long it took, what it answered.

One review is one trace, although several activities in several workers produce
it: the trace id is derived from the task id, so no process has to hand it to
the next. A chat answer is a trace of its own. Both carry the task id as their
session, which is how Langfuse shows a review and its questions together.

Contracts are confidential, so by default only sizes, token counts and timings
are recorded. LANGFUSE_RECORD_TEXT=true adds the prompts and the replies.

Off by default, and never in the way: a review does not fail because Langfuse is
down or misconfigured.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from shared.config import get_setting
from shared.logger import get_logger

logger = get_logger(__name__)

# filled by a client while its reply is being read, see note_usage
_usage: ContextVar[dict | None] = ContextVar("llm_usage", default=None)


def enabled() -> bool:
    """Switched on, and able to work: without keys every call would only log an error."""
    settings = get_setting()
    if not settings.langfuse_enabled:
        return False
    if settings.langfuse_public_key and settings.langfuse_secret_key:
        return True

    _warn_without_keys()

    return False


@lru_cache
def _warn_without_keys() -> None:
    """Once per process."""
    logger.warning("LANGFUSE_ENABLED is true but the project's keys are empty: nothing is traced")


@lru_cache
def client():
    """The process-wide Langfuse client."""
    # imported here so a deployment without tracing does not pay for it
    from langfuse import Langfuse

    settings = get_setting()

    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        base_url=settings.langfuse_host,
        environment=settings.langfuse_environment,
    )


def trace_id(task_id: str) -> str:
    """The same id in every process, for everything that belongs to one review."""
    from langfuse import Langfuse

    return Langfuse.create_trace_id(seed=task_id)


@contextmanager
def step(name: str, task_id: str, *, own_trace: bool = False, trace_name: str = "", **metadata) -> Iterator[None]:
    """
    One step of a review; the model calls inside it are shown under it.

    With `own_trace` the step starts a trace of its own in the review's session
    rather than joining the review's trace.
    """
    if not enabled():
        yield
        return

    from langfuse import propagate_attributes

    context = None if own_trace else {"trace_id": trace_id(task_id)}
    details = {key: str(value) for key, value in metadata.items()}

    with client().start_as_current_observation(name=name, trace_context=context, metadata=details):
        with propagate_attributes(session_id=task_id, trace_name=trace_name or ("chat" if own_trace else "legal review")):
            yield


def score(task_id: str, name: str, value: float, comment: str = "") -> None:
    """Attaches a number to a review's trace. Never raises."""
    if not enabled():
        return

    try:
        client().create_score(trace_id=trace_id(task_id), name=name, value=value, comment=comment or None)
    except Exception as exc:
        logger.warning("[task %s] score %s was not recorded: %s", task_id, name, exc)


def start_usage() -> dict:
    """Begins collecting the token counts of the next reply."""
    counted: dict = {}
    _usage.set(counted)

    return counted


def note_usage(input_tokens: int | None, output_tokens: int | None) -> None:
    """Called by a client with the provider's own count; does nothing when nobody is tracing."""
    counted = _usage.get()
    if counted is not None and input_tokens is not None and output_tokens is not None:
        counted.update(input=int(input_tokens), output=int(output_tokens))


def shown(text: str) -> str:
    """The text itself, or only its size unless LANGFUSE_RECORD_TEXT allows more."""
    return text if get_setting().langfuse_record_text else f"({len(text)} characters, not recorded)"


def flush() -> None:
    """Sends what is still buffered, before the process ends."""
    if enabled():
        client().flush()
