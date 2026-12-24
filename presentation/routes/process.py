from fastapi import APIRouter, Depends, File, Header, Response, UploadFile

from business.use_cases.accounts import remember_task
from business.use_cases.pdf_processing import cancel_pdf, pdf_status, submit_pdf
from presentation.auth import let_in, own_key
from presentation.http_errors import http_errors
from presentation.responses.process import accepted_response, completed_response, status_response
from shared.config import get_setting
from shared.enums.TaskStatus import TaskStatus
from shared.schemas.account import Account

router = APIRouter()

ACCEPTED = 202


@router.post("/process")
async def process(
    response: Response,
    file: UploadFile = File(...),
    wait: bool = False,
    idempotency_key: str = Header("", alias="Idempotency-Key"),
    account: Account | None = Depends(let_in),
) -> dict:
    """
    Accepts a PDF upload, stores it and starts the Temporal workflow.

    Returns 202 and a task id straight away; poll GET /process/{task_id} for
    the outcome. Pass `?wait=true` to hold the request open until the pipeline
    finishes and get the full result in one call instead.
    """
    settings = get_setting()

    with http_errors(file.filename or "<no filename>"):
        submitted = await submit_pdf(file, settings, wait, own_key(account, idempotency_key))
        await remember_task(account, submitted.task_id, "", [submitted.stored.pdf_key] if submitted.stored else [])

        if submitted.result:
            return completed_response(submitted.result)

    response.status_code = ACCEPTED
    if submitted.stored is None:
        return status_response(submitted.task_id, TaskStatus.PROCESSING)

    return accepted_response(submitted.stored, settings.s3_pdf_bucket)


@router.get("/process/{task_id}")
async def process_status(task_id: str) -> dict:
    """
    Reports where a task got to.

    Temporal holds the state, so nothing is stored here.
    """
    with http_errors(f"task {task_id}"):
        status, result = await pdf_status(task_id)

        return completed_response(result) if result else status_response(task_id, status)


@router.post("/process/{task_id}/cancel")
async def process_cancel(task_id: str) -> dict:
    """Requests graceful cancellation of a running PDF processing workflow."""
    with http_errors(f"canceling task {task_id}"):
        status = await cancel_pdf(task_id)

    return status_response(task_id, status)
