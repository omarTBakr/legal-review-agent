"""A legal review: submitting it, following it, answering it, and marking up the PDF afterwards."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from business.documents.store_upload import store_uploads
from business.review.annotate import annotate
from business.use_cases.idempotency import claim_submission, released_on_failure
from business.use_cases.projects import open_project, validate_email
from business.use_cases.tasks import cancel_task, finding_task, status_of
from business.workflows.workflow_legal_review import LegalReviewWorkflow
from data.clients.temporal_client import get_temporal_client
from data.storage.advice_store import read_advice
from data.storage.projects import check_project_id, record_review
from data.storage.s3 import download_s3_bytes
from shared.config import Settings
from shared.enums.TaskStatus import TaskStatus
from shared.exceptions.request import NotFoundError
from shared.exceptions.storage import ObjectNotFoundError
from shared.exceptions.validation import TooManyFilesError, ValidationError
from shared.logger import get_logger
from shared.schemas.legal_review import DocumentAdvice, LegalReviewInput, LegalReviewResult
from shared.workflow_ids import legal_workflow_id_for

logger = get_logger(__name__)


@dataclass(frozen=True)
class SubmittedReview:
    """What was stored, and the id to follow it with."""

    task_id: str
    pdf_keys: list[str]
    pdf_bucket: str
    project_id: str = ""


async def submit_review(
    uploads: list,
    settings: Settings,
    project_id: str = "",
    email: str = "",
    supersedes: str = "",
    idempotency_key: str = "",
) -> SubmittedReview:
    """
    Stores the documents and starts the workflow that reviews them.

    An idempotency key that was used before returns what that request submitted,
    and starts nothing.
    """
    if len(uploads) > settings.legal_max_pdfs:
        raise TooManyFilesError(f"at most {settings.legal_max_pdfs} documents per request, got {len(uploads)}")

    project = await open_project(project_id, settings) if project_id else None
    report_email = validate_email(email) or (project.email if project else "")

    claim_store, claim = await claim_submission(
        idempotency_key,
        uploads,
        {"project_id": project_id, "email": report_email, "supersedes": supersedes},
        settings,
    )
    if claim and not claim.is_new:
        return SubmittedReview(claim.task_id, claim.pdf_keys, claim.pdf_bucket, claim.project_id)

    # everything from here is undone if it fails: a claim left behind would
    # answer the client's retry with a task id whose workflow never started,
    # and they would poll it for ever
    async with released_on_failure(claim_store, idempotency_key):
        bucket = settings.s3_projects if project else ""
        # the uploads are streamed to disk one at a time, not read into memory:
        # twenty documents at once is how an API falls over on a big submission
        task_id, pdf_keys = await store_uploads(
            uploads, settings, project.prefix if project else "", bucket, task_id=claim.task_id if claim else None
        )

        client = await get_temporal_client()
        handle = await client.start_workflow(
            LegalReviewWorkflow.run,
            LegalReviewInput(
                task_id=task_id,
                pdf_keys=pdf_keys,
                pages_per_batch=settings.legal_pages_per_batch,
                max_concurrent_pdfs=settings.legal_max_concurrent_pdfs,
                human_input_timeout_seconds=settings.human_input_timeout_seconds,
                report_email=report_email,
                project_id=project.id if project else "",
                project_name=project.name if project else "",
                bucket=bucket,
            ),
            id=legal_workflow_id_for(task_id),
            task_queue=settings.legal_task_queue,
        )

        logger.info("[task %s] started %s for %d document(s)", task_id, handle.id, len(pdf_keys))

        if project:
            # recorded after the workflow starts, so a record never points at a
            # review that was never begun
            await asyncio.to_thread(record_review, project.id, task_id, handle.id, pdf_keys, settings, supersedes)

        submitted = SubmittedReview(task_id, pdf_keys, bucket or settings.s3_pdf_bucket, project.id if project else "")

        if claim_store:
            # after the workflow starts, not before: a completed claim is a
            # promise that there is something to poll
            await asyncio.to_thread(claim_store.complete, idempotency_key, pdf_keys, submitted.pdf_bucket, submitted.project_id)

    return submitted


@dataclass
class ReviewState:
    """Where a review got to. Only the fields that belong to its status are filled in."""

    status: TaskStatus
    result: LegalReviewResult | None = None
    questions: list[dict] = field(default_factory=list)
    progress: dict = field(default_factory=dict)
    finished: list[DocumentAdvice] = field(default_factory=list)


async def review_state(task_id: str) -> ReviewState:
    """Asks Temporal, which holds the state, where a review is and what it is waiting for."""
    handle = await _handle(task_id)
    status = await status_of(handle, task_id)

    if status is TaskStatus.COMPLETED:
        return ReviewState(status, result=await handle.result())

    if status is TaskStatus.PROCESSING:
        # queries reach the running workflow, so the questions are live
        return ReviewState(
            status,
            questions=await handle.query(LegalReviewWorkflow.pending_questions),
            progress=await handle.query(LegalReviewWorkflow.progress),
            finished=await handle.query(LegalReviewWorkflow.finished_documents),
        )

    return ReviewState(status)


async def answer_reviewer(task_id: str, pdf_key: str, answer: str) -> None:
    """Delivers a person's answer to the workflow that is waiting for it."""
    handle = await _handle(task_id)

    with finding_task(task_id):
        await handle.signal(LegalReviewWorkflow.human_response, args=[pdf_key, answer])

    logger.info("[task %s] answer delivered for %s", task_id, pdf_key)


async def cancel_review(task_id: str) -> TaskStatus:
    return await cancel_task(await _handle(task_id), task_id)


async def annotated_pdf(task_id: str, pdf_key: str, project_id: str, settings: Settings) -> tuple[bytes, dict]:
    """The original PDF with its risks highlighted, and how many could be placed."""
    if project_id:
        project_id = check_project_id(project_id)
        # a key is pasted straight into a bucket read, so it has to be inside
        # the project it claims to be in — otherwise any project's documents
        # are one crafted query string away
        if not pdf_key.startswith(f"{project_id}/"):
            raise ValidationError(f"{pdf_key} is not in project {project_id}")

    bucket = settings.s3_projects if project_id else settings.s3_pdf_bucket
    advice_bucket = settings.s3_projects if project_id else settings.s3_legal_advice

    try:
        pdf = await asyncio.to_thread(download_s3_bytes, bucket, pdf_key)
        advice = await asyncio.to_thread(read_advice, pdf_key, settings, advice_bucket)
    except ObjectNotFoundError as exc:
        raise NotFoundError(f"no finished review for {pdf_key}") from exc

    marked, report = await asyncio.to_thread(annotate, pdf, advice.key_risks, Path(pdf_key).name)
    logger.info("[task %s] annotated %s: %s", task_id, pdf_key, report)

    return marked, report


async def _handle(task_id: str):
    client = await get_temporal_client()

    # the typed handle knows the workflow's return type, so result() decodes
    # into a LegalReviewResult instead of a plain dict
    return client.get_workflow_handle_for(LegalReviewWorkflow.run, legal_workflow_id_for(task_id))
