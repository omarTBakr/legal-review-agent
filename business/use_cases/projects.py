"""Projects: creating one, listing them, and what is asked across the reviews inside one."""

import asyncio
import re
import unicodedata
import uuid
from dataclasses import dataclass, field

from business.review.compare import Comparison, compare_advice, pair_documents
from business.review.register import Register, build_register
from data.storage.advice_store import read_advice
from data.storage.projects import get_project, list_projects, list_reviews, now, read_review, save_project
from shared.config import Settings
from shared.enums.RiskSeverity import RiskSeverity
from shared.exceptions.request import NotFoundError
from shared.exceptions.storage import ObjectNotFoundError
from shared.exceptions.validation import ValidationError
from shared.logger import get_logger
from shared.schemas.legal_advice import LegalAdvice
from shared.schemas.project import Project, ProjectReview

logger = get_logger(__name__)

MAX_NAME_LENGTH = 120
MAX_DESCRIPTION_LENGTH = 2000
MAX_SLUG_LENGTH = 40

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def slugify(name: str) -> str:
    """
    Turns a project name into something safe to use as a folder name.

    Accents are folded rather than dropped, so "Café" stays "cafe" instead of
    becoming an empty slug.
    """
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")

    return slug[:MAX_SLUG_LENGTH].strip("-") or "project"


def validate_email(email: str) -> str:
    """Rejects an address the report could never be delivered to."""
    email = email.strip()

    if email and not EMAIL_PATTERN.match(email):
        raise ValidationError(f"{email!r} is not an email address")

    return email


def create_project(name: str, settings: Settings, description: str = "", email: str = "") -> Project:
    """Checks what was typed, gives the project its id and stores it. Blocking: call it in a thread."""
    name = (name or "").strip()

    if not name:
        raise ValidationError("a project needs a name")
    if len(name) > MAX_NAME_LENGTH:
        raise ValidationError(f"a project name is at most {MAX_NAME_LENGTH} characters")

    description = (description or "").strip()
    if len(description) > MAX_DESCRIPTION_LENGTH:
        raise ValidationError(f"a project description is at most {MAX_DESCRIPTION_LENGTH} characters")

    project = Project(
        id=f"{slugify(name)}-{uuid.uuid4().hex[:8]}",
        name=name,
        description=description,
        email=validate_email(email),
        created_at=now(),
    )

    save_project(project, settings)

    logger.info("created project %s (%r)", project.id, project.name)

    return project


async def all_projects(settings: Settings, only: set[str] | None = None) -> list[Project]:
    """Every project, or those in `only`; newest first."""
    # boto3 blocks; keep the event loop free
    projects = await asyncio.to_thread(list_projects, settings)

    return projects if only is None else [project for project in projects if project.id in only]


async def open_project(project_id: str, settings: Settings) -> Project:
    """The project, or NotFoundError."""
    try:
        return await asyncio.to_thread(get_project, project_id, settings)
    except ObjectNotFoundError as exc:
        raise NotFoundError(f"no such project: {project_id}") from exc


async def project_with_reviews(project_id: str, settings: Settings) -> tuple[Project, list[ProjectReview]]:
    """One project and the reviews submitted into it."""
    project = await open_project(project_id, settings)

    return project, await asyncio.to_thread(list_reviews, project_id, settings)


async def open_review(project_id: str, task_id: str, settings: Settings) -> ProjectReview:
    """
    The review record, or NotFoundError saying which of the two does not exist.

    Fetched by key rather than by listing the project's reviews and searching
    them: this runs on every question, and listing costs a request per review.
    """
    review = await asyncio.to_thread(read_review, project_id, task_id, settings)

    if review is not None:
        return review

    # no record: either the project does not exist, or the review does not
    await open_project(project_id, settings)

    raise NotFoundError(f"no such review in {project_id}: {task_id}")


async def project_register(
    project_id: str, settings: Settings, include_superseded: bool = False, minimum: RiskSeverity | None = None
) -> tuple[Register, int]:
    """Every risk in the project, worst first, and how many reviews there are."""
    reviews = await asyncio.to_thread(list_reviews, project_id, settings)

    return await build_register(project_id, reviews, settings, include_superseded, minimum), len(reviews)


@dataclass
class RoundComparison:
    """What changed between two reviews, document by document."""

    documents: list[Comparison] = field(default_factory=list)
    # documents of one round that nothing in the other answers
    unpaired: list[str] = field(default_factory=list)
    # paired, but one of the two has no advice stored: still running, or it failed
    not_reviewed_yet: list[str] = field(default_factory=list)


async def compare_reviews(project_id: str, base: str, against: str, settings: Settings) -> RoundComparison:
    """Compares the stored advice of two rounds. `base` is the earlier one; both are task ids."""
    await open_project(project_id, settings)

    earlier = (await open_review(project_id, base, settings)).pdf_keys
    later = (await open_review(project_id, against, settings)).pdf_keys

    pairs = pair_documents(earlier, later)
    paired = {key for pair in pairs for key in pair}
    compared = RoundComparison(unpaired=sorted(key for key in earlier + later if key not in paired))

    for base_key, against_key in pairs:
        try:
            before = await asyncio.to_thread(read_advice, base_key, settings, settings.s3_projects)
            after = await asyncio.to_thread(read_advice, against_key, settings, settings.s3_projects)
        except ObjectNotFoundError:
            compared.not_reviewed_yet.append(against_key)
            continue

        compared.documents.append(compare_advice(against_key, before, after, base_key))

    return compared


@dataclass
class StoredReview:
    """A review as the bucket remembers it."""

    record: ProjectReview
    advice: list[tuple[str, LegalAdvice]] = field(default_factory=list)
    # still being reviewed, or their review failed
    pending: list[str] = field(default_factory=list)


async def stored_review(project_id: str, task_id: str, settings: Settings) -> StoredReview:
    """A review read back from the bucket, so it outlives the workflow's history."""
    _, reviews = await project_with_reviews(project_id, settings)
    record = next((review for review in reviews if review.task_id == task_id), None)

    if record is None:
        raise NotFoundError(f"no such review in {project_id}: {task_id}")

    stored = StoredReview(record)

    for pdf_key in record.pdf_keys:
        try:
            advice = await asyncio.to_thread(read_advice, pdf_key, settings, settings.s3_projects)
        except ObjectNotFoundError:
            stored.pending.append(pdf_key)
            continue

        stored.advice.append((pdf_key, advice))

    return stored
