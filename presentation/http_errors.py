from contextlib import contextmanager

from fastapi import HTTPException
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.service import RPCError

from shared.exceptions import (
    AIAgentError,
    ConflictError,
    NotFoundError,
    ParsingError,
    StorageError,
    UploadTooLargeError,
    ValidationError,
)
from shared.exceptions.account import AccountStoreError, NotAllowedError, SignInError, TooManyAttemptsError
from shared.exceptions.voice import VoiceError, VoiceUnavailableError
from shared.exceptions.workflow import TemporalConnectionError, WorkflowExecutionError
from shared.logger import get_logger

logger = get_logger(__name__)


@contextmanager
def http_errors(context: str):
    """
    Maps the project's exceptions onto HTTP status codes.

    Shared by every endpoint so the mapping cannot drift between them, and so
    a route reads as what it does rather than as a wall of except clauses.

        with http_errors(f"task {task_id}"):
            ...
    """
    try:
        yield
    except UploadTooLargeError as exc:
        # its own status: "too big" is a different fix from "not a PDF"
        logger.warning("upload refused for %s: %s", context, exc)
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValidationError as exc:
        # the caller sent something unusable
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SignInError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except NotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TooManyAttemptsError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except AccountStoreError as exc:
        logger.error("accounts unavailable for %s: %s", context, exc)
        raise HTTPException(status_code=503, detail="accounts are unavailable: the database did not answer") from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ParsingError as exc:
        # a real PDF was sent but could not be read: unprocessable, not a server fault
        logger.warning("could not parse %s: %s", context, exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StorageError as exc:
        logger.error("storage failed for %s: %s", context, exc)
        raise HTTPException(status_code=502, detail=f"storage error: {exc}") from exc
    except VoiceUnavailableError as exc:
        # the voice service is a separate process; it being down is not a bug here
        logger.error("voice service unavailable for %s: %s", context, exc)
        raise HTTPException(status_code=503, detail=f"voice service unavailable: {exc}") from exc
    except VoiceError as exc:
        logger.warning("voice failed for %s: %s", context, exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (TemporalConnectionError, RPCError) as exc:
        logger.error("temporal unreachable for %s: %s", context, exc)
        raise HTTPException(
            status_code=503, detail=f"Temporal did not answer: it is down, or no worker is running ({exc})"
        ) from exc
    except (WorkflowExecutionError, WorkflowFailureError, ApplicationError) as exc:
        logger.exception("workflow failed for %s", context)
        raise HTTPException(status_code=500, detail=f"workflow failed: {exc}") from exc
    except AIAgentError as exc:
        logger.exception("pipeline failed for %s", context)
        raise HTTPException(status_code=500, detail=f"processing failed: {exc}") from exc
    except HTTPException:
        # already mapped: a 404 raised inside the block must stay a 404
        raise
    except Exception as exc:
        # anything unplanned is a bug; log it with a traceback
        logger.exception("unexpected failure for %s", context)
        raise HTTPException(status_code=500, detail=f"processing failed: {exc}") from exc
