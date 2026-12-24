"""Worker for the PDF processing pipeline.

Run it with the root entrypoint:

    uv run worker.py

as a module:

    uv run python -m business.workers.process_pdf_worker.process_pdf_worker

or as a container, standalone (see Docker/Dockerfile):

    docker build -f business/workers/process_pdf_worker/Docker/Dockerfile -t legal-review-agent-process-pdf-worker .
    docker run --rm --env-file .env legal-review-agent-process-pdf-worker
"""

import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from business.activities import ALL_ACTIVITIES
from business.workers.create_worker import create_worker
from business.workflows import ALL_WORKFLOWS
from shared.logger import get_logger, setup_logging

logger = get_logger(__name__)


async def create_process_pdf_worker(task_queue: str | None = None, client: Client | None = None) -> Worker:
    """
    Builds the worker that serves ProcessPdfWorkflow and its activities.

    Defaults to TEMPORAL_TASK_QUEUE, which is `process_pdf_queue`.
    """
    return await create_worker(
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
        task_queue=task_queue,
        client=client,
    )


async def run_process_pdf_worker() -> None:
    """Builds the worker and polls until the process is stopped."""
    setup_logging()

    worker = await create_process_pdf_worker()

    logger.info("pdf worker polling %r", worker.task_queue)

    await worker.run()


if __name__ == "__main__":
    asyncio.run(run_process_pdf_worker())
