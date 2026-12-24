"""Turning one PDF into Markdown: starting the workflow, and asking how it is going."""

import asyncio
from dataclasses import dataclass

from business.documents.store_upload import StoredUpload, store_upload
from business.use_cases.idempotency import claim_submission, released_on_failure
from business.use_cases.tasks import cancel_task, status_of
from business.workflows.workflow_process_pdf import ProcessPdfWorkflow
from data.clients.temporal_client import get_temporal_client
from shared.config import Settings
from shared.enums.TaskStatus import TaskStatus
from shared.logger import get_logger
from shared.schemas.process_pdf import ProcessPdfInput
from shared.schemas.process_pdf_result import ProcessPdfResult
from shared.workflow_ids import workflow_id_for

logger = get_logger(__name__)


@dataclass(frozen=True)
class SubmittedPdf:
    """A submission. `stored` is None when an earlier request with the same key already made it."""

    task_id: str
    stored: StoredUpload | None = None
    # only when the caller chose to wait for it
    result: ProcessPdfResult | None = None


async def submit_pdf(upload, settings: Settings, wait: bool = False, idempotency_key: str = "") -> SubmittedPdf:
    """Stores the PDF and starts its workflow; with `wait`, returns once the workflow has finished."""
    claim_store, claim = await claim_submission(idempotency_key, [upload], {"wait": str(wait)}, settings)
    if claim and not claim.is_new:
        return SubmittedPdf(claim.task_id)

    # released if anything below fails, or the client's retry is answered
    # with a task id whose workflow was never started
    async with released_on_failure(claim_store, idempotency_key):
        stored = await store_upload(upload, settings, task_id=claim.task_id if claim else None)

        client = await get_temporal_client()
        handle = await client.start_workflow(
            ProcessPdfWorkflow.run,
            ProcessPdfInput(task_id=stored.task_id, pdf_key=stored.pdf_key, md_key=stored.md_key),
            id=workflow_id_for(stored.task_id),
            task_queue=settings.temporal_task_queue,
        )

        if claim_store:
            # after the workflow starts: a completed claim promises there is
            # something to poll
            await asyncio.to_thread(claim_store.complete, idempotency_key, [stored.pdf_key], settings.s3_pdf_bucket, "")

    logger.info("[task %s] started %s", stored.task_id, handle.id)

    return SubmittedPdf(stored.task_id, stored, await handle.result() if wait else None)


async def pdf_status(task_id: str) -> tuple[TaskStatus, ProcessPdfResult | None]:
    """Where a task got to, with its result once it has one."""
    handle = await _handle(task_id)
    status = await status_of(handle, task_id)

    return status, await handle.result() if status is TaskStatus.COMPLETED else None


async def cancel_pdf(task_id: str) -> TaskStatus:
    return await cancel_task(await _handle(task_id), task_id)


async def _handle(task_id: str):
    client = await get_temporal_client()

    # the typed handle knows the workflow's return type, so result() decodes
    # into a ProcessPdfResult instead of a plain dict
    return client.get_workflow_handle_for(ProcessPdfWorkflow.run, workflow_id_for(task_id))
