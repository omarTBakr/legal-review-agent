import asyncio

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response

from business.review.compare import VERDICTS
from business.review.report import advice_body
from business.use_cases.accounts import remember_project, visible_projects
from business.use_cases.projects import (
    all_projects,
    compare_reviews,
    create_project,
    open_project,
    project_register,
    project_with_reviews,
    stored_review,
)
from presentation.auth import let_in
from presentation.http_errors import http_errors
from shared.config import get_setting
from shared.enums.RiskSeverity import RiskSeverity
from shared.schemas.account import Account
from shared.workflow_ids import legal_workflow_id_for

router = APIRouter(prefix="/projects", tags=["projects"])

CREATED = 201


@router.post("")
async def create(
    response: Response,
    name: str = Body(..., embed=True),
    description: str = Body("", embed=True),
    email: str = Body("", embed=True),
    account: Account | None = Depends(let_in),
) -> dict:
    """
    Creates a project: a folder in the bucket that reviews are filed under.

    `description` and `email` are optional. When an email is given, the report
    for every review in this project is sent there as it finishes.
    """
    settings = get_setting()

    with http_errors(f"project {name!r}"):
        # boto3 blocks; keep the event loop free
        project = await asyncio.to_thread(create_project, name, settings, description, email)
        await remember_project(account, project.id)

    response.status_code = CREATED
    return project.to_dict()


@router.get("")
async def index(account: Account | None = Depends(let_in)) -> dict:
    """Every project you may see, newest first."""
    settings = get_setting()

    with http_errors("projects"):
        projects = await all_projects(settings, await visible_projects(account))

    return {"projects": [project.to_dict() for project in projects], "project_count": len(projects)}


@router.get("/{project_id}")
async def detail(project_id: str) -> dict:
    """One project and the reviews submitted into it."""
    settings = get_setting()

    with http_errors(f"project {project_id}"):
        project, reviews = await project_with_reviews(project_id, settings)

    return {**project.to_dict(), "reviews": [review.to_dict() for review in reviews], "review_count": len(reviews)}


@router.get("/{project_id}/register")
async def register(
    project_id: str,
    minimum: str = Query("", description="Drop anything below this severity: low, medium, high or critical"),
    include_superseded: bool = Query(False, description="Include rounds that a later review replaced"),
) -> dict:
    """
    Every risk in the project, worst first.

    The advice is already in the bucket; this is a different way through it, so
    there is no model call. Superseded rounds are left out by default — four
    rounds of one contract would otherwise report the same cap four times.
    """
    settings = get_setting()

    with http_errors(f"register for {project_id}"):
        project = await open_project(project_id, settings)

        try:
            floor = RiskSeverity.parse(minimum) if minimum else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        built, review_count = await project_register(project_id, settings, include_superseded, floor)

    return {**built.to_dict(), "project_name": project.name, "review_count": review_count}


@router.get("/{project_id}/compare")
async def compare(project_id: str, base: str = Query(...), against: str = Query(...)) -> dict:
    """
    What changed between two reviews in this project.

    `base` is the earlier round and `against` the later one, both task ids. The
    answer is computed from the stored advice by matching each risk's quote —
    no model call, so it costs nothing and says the same thing every time.

    Documents are paired by name with the upload suffix removed, or one-to-one
    when each round is a single document. A document in one round that nothing
    in the other answers is reported in `unpaired` rather than being read as a
    contract where every risk was fixed.
    """
    settings = get_setting()

    with http_errors(f"comparing {base} with {against}"):
        compared = await compare_reviews(project_id, base, against, settings)
        comparisons = [comparison.to_dict() for comparison in compared.documents]

    return {
        "project_id": project_id,
        "base": base,
        "against": against,
        "documents": comparisons,
        "document_count": len(comparisons),
        "unpaired": compared.unpaired,
        "not_reviewed_yet": compared.not_reviewed_yet,
        "totals": _totals(comparisons),
    }


def _totals(comparisons: list[dict]) -> dict:
    """The whole comparison in one row, for a header line."""
    totals = {verdict: 0 for verdict in VERDICTS}
    net = 0

    for document in comparisons:
        for verdict, count in document["counts"].items():
            totals[verdict] += count
        net += document["net_severity_change"]

    return {**totals, "net_severity_change": net}


@router.get("/{project_id}/reviews/{task_id}")
async def review(project_id: str, task_id: str) -> dict:
    """
    A review read back from the bucket rather than from Temporal.

    `GET /legal/{task_id}` is the live view, and the one to use while a review
    is running. This one answers from the stored advice, so it still works
    after Temporal has dropped the workflow's history — and it reports which
    documents have no advice stored yet.
    """
    settings = get_setting()

    with http_errors(f"task {task_id}"):
        stored = await stored_review(project_id, task_id, settings)
        documents = [advice_body(pdf_key, advice) for pdf_key, advice in stored.advice]

    return {
        "task_id": task_id,
        "project_id": project_id,
        "workflow_id": legal_workflow_id_for(task_id),
        "submitted_at": stored.record.submitted_at,
        "documents": documents,
        "document_count": len(documents),
        "pending": stored.pending,
    }
