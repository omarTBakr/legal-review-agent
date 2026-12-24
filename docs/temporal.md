# Temporal workflows and workers

## Temporal activities

Every pipeline step is a Temporal activity, one per file. Each is a thin
wrapper: it takes a dataclass from `shared/schemas/`, performs one side effect, and
returns a dataclass. The real work stays in `business/documents/`, `business/review/`
and the data tier, so it stays testable without a Temporal server.

The PDF pipeline:

| Activity | Schema | Does |
| --- | --- | --- |
| `business/activities/upload_pdf.py` | `shared/schemas/upload_pdf.py` | Local PDF into `S3_PDF_BUCKET` |
| `business/activities/download_pdf.py` | `shared/schemas/download_pdf.py` | `S3_PDF_BUCKET` into `TEMP_PDF_FOLDER` |
| `business/activities/parse_pdf.py` | `shared/schemas/parse_pdf.py` | PDF into Markdown |
| `business/activities/upload_md.py` | `shared/schemas/upload_md.py` | Markdown into `S3_PARSED_MDS` |
| `business/activities/download_md.py` | `shared/schemas/download_md.py` | `S3_PARSED_MDS` into `TEMP_MD_FOLDER` |

The legal review, which reuses `download_pdf`:

| Activity | Schema | Does |
| --- | --- | --- |
| `business/activities/split_pages.py` | `shared/schemas/split_pages.py` | Local PDF into batches of pages |
| `business/activities/analyze_batch.py` | `shared/schemas/analyze_batch.py` | One batch through the model into validated advice |
| `business/activities/merge_advice.py` | `shared/schemas/merge_advice.py` | Per-batch advice into one review |
| `business/activities/second_look.py` | `shared/schemas/second_look.py` | The unquoted clauses read again, and missing facts |
| `business/activities/human_followup.py` | `shared/schemas/human_followup.py` | Advice revised with a human's answer |
| `business/activities/upload_advice.py` | `shared/schemas/upload_advice.py` | Advice JSON into `S3_LEGAL_ADVICE` |
| `business/activities/send_report.py` | `shared/schemas/send_report.py` | The finished review into an email |

`PDF_ACTIVITIES` and `LEGAL_ACTIVITIES` in `business/activities` are the two lists
to hand a `Worker(activities=...)`, and `ALL_ACTIVITIES` is both.

The schema folder is called `schemas/` rather than `dataclasses/` on purpose: a
top-level package named `dataclasses` would shadow the standard library module and
break pydantic, temporalio and fastapi on import.

### Logging

Every activity logs through `activity.logger`, so records carry Temporal
context (`activity_id`, `activity_type`, `attempt`, `workflow_id`) once a
worker is running:

```
INFO  temporalio.activity: uploading pdf /tmp/report.pdf -> temporalpdfs/report-a1b2c3d4.pdf
      ({'activity_id': '5', 'attempt': 1, 'workflow_id': '...', ...})
```

Each activity logs before the step, after it succeeds, and logs the exception
before re-raising on failure. Call `shared.logger.setup_logging()` from an
entrypoint to configure the root logger from `LOG_LEVEL`.

### The workflow

`business/workflows/workflow_process_pdf.py` defines `ProcessPdfWorkflow`, which chains
`download_pdf`, `parse_pdf`, `upload_md` and `download_md`. Activity modules are
imported under `workflow.unsafe.imports_passed_through()` so the workflow
sandbox does not re-execute them.

`upload_pdf` is registered on the worker but is not part of this workflow: the
API uploads the document itself, before the workflow starts. It is there for
flows that begin from a file already on a worker.

`business/workers/process_pdf_worker/process_pdf_worker.py` is the worker for this
pipeline. It registers `ALL_WORKFLOWS` and `ALL_ACTIVITIES` and polls
`TEMPORAL_TASK_QUEUE`, which defaults to `process_pdf_queue`.

`business/workflows/workflow_legal_review.py` defines `LegalReviewWorkflow`, described
under [Legal review](how_it_works.md#legal-review). Besides its run method it has a
`human_response` signal and three queries, `pending_questions`, `progress` and
`finished_documents`, which are how `GET /legal/{task_id}` reads a review that
is still running. `business/workers/legal_advice_worker/legal_advice_worker.py` serves
it: it registers `LEGAL_WORKFLOWS` and `LEGAL_ACTIVITIES` and polls
`LEGAL_TASK_QUEUE` (default `legal_advice_queue`), so model calls never compete
with the PDF pipeline for a worker. Run it with
`uv run python -m business.workers.legal_advice_worker`.

It is built by `business/workers/create_worker.py`, a small factory that connects a client
and applies the configured task queue when none is passed:

```python
worker = await create_worker(workflows=ALL_WORKFLOWS, activities=ALL_ACTIVITIES)
await worker.run()
```

`create_worker` returns the worker rather than running it, so a caller can pick
between `await worker.run()` and `async with worker:` (which is what the tests
use). Both the task queue and the client can be overridden, which is how the
tests point a worker at a throwaway queue.

`worker.py` at the project root is only an entrypoint; it exists so that
`uv run worker.py` puts the project directory on `sys.path`. Running the module
directly also works: `uv run python -m business.workers.process_pdf_worker`.

### One directory per worker

Each worker is self-contained, so a new one is a new directory rather than an
edit to a shared file:

```
business/workers/process_pdf_worker/
    __init__.py                re-exports create_/run_process_pdf_worker
    __main__.py                so `python -m business.workers.process_pdf_worker` runs it
    process_pdf_worker.py      the worker itself
    Docker/Dockerfile          runs it as a standalone container
    Docker/docker-compose.yml  same, with a persistent volume

business/workers/legal_advice_worker/
    __init__.py                re-exports create_/run_legal_advice_worker
    __main__.py                so `python -m business.workers.legal_advice_worker` runs it
    legal_advice_worker.py     the worker itself
    Docker/Dockerfile          runs it as a standalone container
    Docker/docker-compose.yml  same, with a persistent volume
```

### Running a worker in Docker

The build context is the **project root**, not the Docker directory, because
the image needs `business/`, `data/` and `shared/`. It leaves `presentation/` out:

```bash
docker build -f business/workers/process_pdf_worker/Docker/Dockerfile -t legal-review-agent-process-pdf-worker .
docker build -f business/workers/legal_advice_worker/Docker/Dockerfile -t legal-review-agent-legal-advice-worker .
```

Each image is only a worker: it polls its task queue (`TEMPORAL_TASK_QUEUE` or
`LEGAL_TASK_QUEUE`), serves no HTTP and exposes no port. Point it at wherever Temporal actually is, because inside
a container `localhost` means the container:

```bash
# Temporal running in Docker (compose network)
docker run --rm --network temporal-network \
  --env-file .env -e TEMPORAL_HOST=temporal:7233 \
  legal-review-agent-process-pdf-worker

# Temporal on the host
docker run --rm --add-host=host.docker.internal:host-gateway \
  --env-file .env -e TEMPORAL_HOST=host.docker.internal:7233 \
  legal-review-agent-process-pdf-worker
```

Set `RUN_WORKER_IN_API=false` when a container is doing the work, or you will
be running two workers.

`.env` is written as `KEY=value` with no spaces or quotes, because docker's
`--env-file` rejects `KEY = value` and passes quotes through literally.
Settings strips both anyway, but the file has to parse first.

### Persistent scratch space

The activities write PDFs and Markdown to `/app/assets` inside the container.
Without a volume those files die with the container, so the compose file mounts
a named volume:

```bash
docker compose -f business/workers/process_pdf_worker/Docker/docker-compose.yml up -d --build
docker compose -f business/workers/process_pdf_worker/Docker/docker-compose.yml logs -f
docker compose -f business/workers/process_pdf_worker/Docker/docker-compose.yml down
```

The legal review worker's compose file works the same way:

```bash
docker compose -f business/workers/legal_advice_worker/Docker/docker-compose.yml up -d --build
```

The volumes are `aiagent_assets` for the PDF worker and
`aiagent-legal_legal_assets` for the legal review worker. `down` keeps them;
only `down -v` deletes them, so rebuilding or replacing a container leaves the
files intact.

Both compose files expect the external `temporal-network` to exist already,
read `.env` from the project root, and override `TEMPORAL_HOST` to
`temporal:7233` and `RUN_WORKER_IN_API` to `false`. A container reads `.env`
when it is created, so after changing `LLM_*` or `OPENROUTER_*` values
recreate the legal review worker (`up -d --force-recreate`), and rebuild it
(`up -d --build`) when the code changed.

With `docker run` instead of compose:

```bash
docker run -d --name legal-review-agent-worker --network temporal-network \
  -v aiagent_assets:/app/assets \
  --env-file .env -e TEMPORAL_HOST=temporal:7233 -e RUN_WORKER_IN_API=false \
  legal-review-agent-process-pdf-worker
```

To read the files from the host instead, bind-mount the project's own `assets/`
directory in place of the named volume — `-v "$PWD/assets:/app/assets"` — and
the paths in an API response then point at real files on your machine.

Worth knowing: the `local_pdf` and `local_md` in a response are paths **inside
the worker**. With a named volume they are real and durable but not directly
visible on the host; the copies in S3 are the ones any other process can read.

The compose service sets `restart: unless-stopped`, so a crashed worker comes
back on its own. An explicit `docker stop` or `docker kill` is treated as
deliberate and is not undone.

Retry policies live under `shared/enums/RetryPolicy/`, one per file:

```
shared/enums/RetryPolicy/StorageRetryPolicy.py   3 attempts, 1s backoff, 30s cap
shared/enums/RetryPolicy/ParsingRetryPolicy.py   2 attempts, 5s backoff, 1m cap
shared/enums/RetryPolicy/StrictRetryPolicy.py    1 attempt, no retry
shared/enums/RetryPolicy/LLMRetryPolicy.py       3 attempts, 10s backoff, 2m cap (model calls)
shared/enums/RetryPolicy/RetryProfile.py         the enum + get_retry_policy()
```

They are re-exported from both packages, so either import works:

```python
from shared.enums import StorageRetryPolicy
from shared.enums.RetryPolicy.StorageRetryPolicy import StorageRetryPolicy
```


```python
from shared.enums.RetryPolicy import StorageRetryPolicy, ParsingRetryPolicy, StrictRetryPolicy

execute_activity(..., retry_policy=StorageRetryPolicy())
```

Each returns a fresh `temporalio.common.RetryPolicy`, so a caller that mutates
one cannot affect anybody else's. `RetryProfile` is the matching enum for
picking a policy by name (`get_retry_policy("storage")`), which is what keeps
the tuning selectable from configuration.

One limit worth knowing: `parse_pdf` returns the Markdown through the workflow,
so a very large document can bump into Temporal's payload size limit. If that
happens, have the activity write to the bucket and pass the key instead.

The server samples are a separate upstream repository and are not tracked here.
To fetch them:

```bash
git clone https://github.com/temporalio/samples-server.git setup/samples-server
```
