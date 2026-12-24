import asyncio

from temporalio import activity

from business.search.project import ensure_indexed
from data.storage.advice_store import read_markdown
from shared.config import get_setting
from shared.exceptions.base import AIAgentError
from shared.schemas.index_document import IndexDocumentInput, IndexDocumentOutput


@activity.defn
async def index_document(payload: IndexDocumentInput) -> IndexDocumentOutput:
    """
    Makes a document searchable while its review is still running.

    A long contract takes about a minute to embed, and this is where nobody is
    waiting for it. Nothing here raises: with no database or no embedding model
    the review is still good, and the first question about it tries again.
    """
    settings = get_setting()
    project_id = payload.pdf_key.partition("/")[0]

    def index() -> None:
        ensure_indexed(project_id, [payload.pdf_key], lambda key: read_markdown(key, settings, settings.s3_projects))

    try:
        await asyncio.to_thread(index)
    except AIAgentError as exc:
        activity.logger.warning("[task %s] %s is not searchable yet: %s", payload.task_id, payload.pdf_key, exc)
        return IndexDocumentOutput(indexed=False)

    activity.logger.info("[task %s] %s is searchable", payload.task_id, payload.pdf_key)

    return IndexDocumentOutput(indexed=True)
