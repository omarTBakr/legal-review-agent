# Tests, evaluation and code quality

## Tests

```bash
uv run pytest
```

The suite runs entirely offline — S3 is replaced with an in-memory fake, the
model with a scripted `FakeLLM`, and the scratch directories are redirected into
a temp dir, so no credentials, no `.env`, no buckets and no model calls are
needed.

```
tests/conftest.py        fixtures: fake settings, FakeS3Client, FakeLLM, sample PDFs
tests/shared/test_config.py     env loading, whitespace stripping, scratch paths
tests/data/test_s3.py    run-id generation, S3 upload/download helpers
tests/business/test_parser.py     pymupdf4llm parsing from bytes and from a path
tests/business/test_workflow_process_pdf.py
                         ProcessPdfWorkflow against a real in-process Temporal
                         server, with the activities hitting the S3 fake
tests/data/test_temporal_client.py
                         connection caching, timeouts and failure translation
tests/shared/test_enums.py      the retry policies and their relative tuning
tests/business/test_create_worker.py
                         worker wiring: task queue, client, registrations
tests/presentation/test_lifespan.py   the in-API worker starting, stopping and failing
tests/presentation/test_routes.py     /health and /process, including the 400/422/500 paths
tests/business/test_activities.py the five activities via Temporal's ActivityEnvironment
tests/shared/test_schemas.py    schemas survive Temporal's data converter round trip
tests/business/test_logging.py    every activity logs through activity.logger
tests/shared/test_exceptions.py the hierarchy, and that the code raises the right types
tests/presentation/test_routes_legal.py
                         /legal, its status and respond endpoints, via stubs
tests/business/test_workflow_legal_review.py
                         LegalReviewWorkflow on a real in-process Temporal
                         server with a FakeLLM: the concurrency cap, slots freed
                         during a human wait, the timeout, results as each
                         document finishes
tests/business/test_legal_activities.py
                         split, analyse, merge, follow-up and upload activities
tests/data/test_llm_interface.py
                         pulling JSON out of a reply, repair, what is rejected
tests/data/test_openrouter_llm.py
                         the OpenRouter client against httpx's MockTransport,
                         including 402s and replies cut off at the token limit
tests/business/test_evidence.py   finding quotes, fuzzy matches, carrying verification
                         through the merge and the follow-up
tests/data/test_llm_factory.py, test_prompts.py, test_batching.py,
test_risk_severity.py, test_review_decision.py
                         the LLM factory, prompts, batching and the legal enums
tests/data/test_projects.py   the project store: slugs, manifests, review records
tests/presentation/test_routes_projects.py
                         /projects, and a review read back from the bucket
tests/business/test_report.py     the emailed report, its subject, and the mailer
tests/business/test_retrieval.py  which pages a question selects, and the budget
tests/data/test_chat_store.py the chat thread in the bucket
tests/data/test_audio_store.py
                         where a recording is kept, and when it is not
tests/presentation/test_routes_chat.py
                         a question answered from the advice and the pages
tests/presentation/test_voice.py      the voice client against MockTransport, the factories,
                         and the two proxy routes
tests/presentation/test_ui.py         every module is served, its imports resolve, and the
                         endpoints it calls exist in the API
```

## Evaluating the review

The tests say the pipeline works. They cannot say whether a prompt change made
the reviews *better*. [`evaluation/`](../evaluation/README.md) does:

```bash
uv run python -m evaluation.fixtures.run      # every prompt change: seconds, cents
uv run python -m evaluation.run --limit 25    # periodically: CUAD, a fixed sample
uv run python -m evaluation.run --dry-run     # re-score after a metric change: free
```

Three layers, and **one model per level, none of them the same** — the run
refuses to start otherwise, because a model grading its own output agrees with
itself:

| Level | What it does | Sees |
| --- | --- | --- |
| Layer 1 | Span recall against CUAD's annotations, and a CUAD-shaped extraction task | everything |
| Layer 2 | A stronger model grades each matched finding on a four-part rubric | every matched finding |
| Layer 3 | The strongest model re-decides only what layer 2 escalated, and says which cases still need a lawyer | the escalations |

The headline is the **end-to-end miss rate**: risky clauses no layer caught.
Every other number is labelled for what it is *and is not* comparable to — the
suite's own README lists fourteen known weaknesses, including the ones that will
still get the numbers quoted wrongly.

The corpus is CUAD v1 (510 contracts, 13,823 annotated spans), downloaded on
demand with a pinned SHA-256 and never committed.

## Code quality

Formatting and linting are enforced by [black](https://black.readthedocs.io/)
and [ruff](https://docs.astral.sh/ruff/), both configured to a line length of
**130** in `pyproject.toml`.

Install the git hook once, and black, ruff and pytest then run automatically
before every commit:

```bash
uv run pre-commit install
```

To run the checks by hand:

```bash
uv run black .
uv run ruff check --fix .
uv run pytest
```

The same three checks run in GitHub Actions on every push and pull request
(`.github/workflows/lint.yml`).
