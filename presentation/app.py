from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from business.workers.process_pdf_worker import create_process_pdf_worker
from presentation.auth import let_in, warn_if_open, warn_if_unclaimed
from presentation.routes.accounts import router as accounts_router
from presentation.routes.chat import router as chat_router
from presentation.routes.legal import router as legal_router
from presentation.routes.process import router as process_router
from presentation.routes.projects import router as projects_router
from presentation.routes.voice import router as voice_router
from shared import tracing
from shared.config import get_setting
from shared.logger import get_logger, setup_logging

logger = get_logger(__name__)

# the browser UI: static files, no build step
UI_DIR = Path(__file__).parent / "ui"


class FreshStaticFiles(StaticFiles):
    """
    Serves the UI with `Cache-Control: no-cache`.

    Not "do not cache": the browser keeps the file and asks whether it changed,
    which is a 304 and costs nothing. Without it a changed module can sit in
    the memory cache behind an unchanged `index.html`, and the page runs half
    the old code — a confusing way to lose an afternoon, and the files here are
    a few kilobytes each.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"

        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Optionally runs the Temporal worker alongside the API.

    With RUN_WORKER_IN_API set, one process serves requests and executes
    workflows, which is convenient locally. In production leave it off and run
    worker.py separately: a slow parse then cannot starve request handling, and
    in-flight work survives an API restart.
    """
    settings = get_setting()
    warn_if_open(settings)
    await warn_if_unclaimed()

    if not settings.run_worker_in_api:
        logger.info("worker not started in-process; run worker.py separately")
        yield
        tracing.flush()
        return

    # Failing here is deliberate: an API that was asked to host the worker but
    # has none would accept uploads that nothing ever picks up.
    worker = await create_process_pdf_worker()

    logger.info("worker running inside the API on %r", worker.task_queue)

    async with worker:
        yield

    tracing.flush()


app = FastAPI(title="Legal Review Agent", description="PDF to Markdown and LLM legal review pipelines", lifespan=lifespan)

# who is asking is checked at the router, not the route: an endpoint added later is
# covered by having been added at all, rather than by someone remembering a
# decorator on the one that uploads documents
protected = [Depends(let_in)]

app.include_router(process_router, dependencies=protected)
app.include_router(legal_router, dependencies=protected)
app.include_router(projects_router, dependencies=protected)
app.include_router(chat_router, dependencies=protected)
app.include_router(voice_router, dependencies=protected)
# signing in cannot ask for a session; its other routes ask for one themselves
app.include_router(accounts_router)


@app.get("/health")
async def health() -> dict:
    """Open on purpose: a monitor should not need the secret to see we are alive."""
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def index() -> RedirectResponse:
    """The browser UI lives under /ui."""
    return RedirectResponse(url="/ui/")


app.mount("/ui", FreshStaticFiles(directory=UI_DIR, html=True), name="ui")


def main():
    setup_logging()
    settings = get_setting()
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)


if __name__ == "__main__":
    main()
