from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, Form, Header, Query, Response, UploadFile

from business.use_cases.accounts import remember_task
from business.use_cases.legal_reviews import annotated_pdf, answer_reviewer, cancel_review, review_state, submit_review
from presentation.auth import let_in, own_key
from presentation.http_errors import http_errors
from presentation.responses.legal import (
    accepted_response,
    answer_accepted_response,
    completed_response,
    running_response,
    status_response,
)
from shared.config import get_setting
from shared.enums.TaskStatus import TaskStatus
from shared.schemas.account import Account

router = APIRouter(prefix="/legal", tags=["legal"])

ACCEPTED = 202


@router.post("")
async def submit(
    response: Response,
    files: list[UploadFile] = File(...),
    project_id: str = Form(""),
    email: str = Form(""),
    supersedes: str = Form(""),
    idempotency_key: str = Header("", alias="Idempotency-Key"),
    account: Account | None = Depends(let_in),
) -> dict:
    """
    Accepts several PDFs, stores them and starts the legal review workflow.

    Returns 202 and a task id straight away; poll GET /legal/{task_id}, which
    reports `awaiting_human` when the model has a question for you.

    With `project_id`, the documents are filed inside that project's folder and
    the review is recorded against it. `email` overrides the project's own
    address for this review; either way, an address means the finished report
    is emailed there.

    `supersedes` is the task id of an earlier review in the same project that
    this one is a new round of, which is what
    `GET /projects/{id}/compare` follows to say what the counterparty fixed.
    """
    settings = get_setting()

    with http_errors(f"{len(files)} document(s)"):
        submitted = await submit_review(files, settings, project_id, email, supersedes, own_key(account, idempotency_key))
        await remember_task(account, submitted.task_id, submitted.project_id, submitted.pdf_keys)

    response.status_code = ACCEPTED
    return accepted_response(submitted.task_id, submitted.pdf_keys, submitted.pdf_bucket, submitted.project_id)


@router.get("/{task_id}/annotated")
async def annotated(task_id: str, pdf_key: str = Query(...), project_id: str = Query("")) -> Response:
    """
    The original PDF with every risk highlighted where it was found.

    `project_id` says which buckets to read: a project's own, or the pipeline's
    default ones. The risks whose quotes could not be located in the page text
    are listed on an appendix page rather than left out.
    """
    settings = get_setting()

    with http_errors(f"annotating {pdf_key}"):
        marked, report = await annotated_pdf(task_id, pdf_key, project_id, settings)

    return Response(
        content=marked,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{Path(pdf_key).stem}-reviewed.pdf"',
            "X-Risks-Highlighted": str(report["highlighted"]),
            "X-Risks-Listed-Only": str(report["listed_only"]),
            "Cache-Control": "no-store",
        },
    )


@router.get("/{task_id}")
async def review_status(task_id: str) -> dict:
    """
    Reports where a review got to, and any question waiting on a human.

    Temporal holds the state, so nothing is stored here.
    """
    with http_errors(f"task {task_id}"):
        state = await review_state(task_id)

        if state.status is TaskStatus.COMPLETED:
            return completed_response(state.result)
        if state.status is TaskStatus.PROCESSING:
            return running_response(task_id, state.progress, state.questions, state.finished)

        return status_response(task_id, state.status)


@router.post("/{task_id}/respond")
async def respond(task_id: str, pdf_key: str = Body(..., embed=True), answer: str = Body(..., embed=True)) -> dict:
    """
    Answers the question the model raised about one document.

    The workflow is waiting on this signal; sending it releases that document
    and the advice is revised in light of the answer.
    """
    with http_errors(f"task {task_id}"):
        await answer_reviewer(task_id, pdf_key, answer)

    return answer_accepted_response(task_id, pdf_key)


@router.post("/{task_id}/cancel")
async def cancel(task_id: str) -> dict:
    """Requests graceful cancellation of a running legal review."""
    with http_errors(f"canceling task {task_id}"):
        status = await cancel_review(task_id)

    return status_response(task_id, status)
