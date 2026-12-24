# Tests, evaluation and code quality

## Tests

```bash
uv run pytest
```

The suite runs entirely offline — S3 is replaced with an in-memory fake, the
model with a scripted `FakeLLM`, and the scratch directories are redirected into
a temp dir, so no credentials, no `.env`, no buckets and no model calls are
needed.

The tests are in the same folders as the code:

```
tests/conftest.py            fixtures: fake settings, FakeS3Client, FakeLLM, fake voice, sample PDFs
tests/test_architecture.py   the tiers only import downwards
tests/test_setup_langfuse.py the Langfuse setup script
tests/histories/             captured workflow histories, replayed below; never edited

tests/presentation/
    test_routes.py           /health and /process, including the 400/422/500 paths
    test_routes_legal.py     /legal, its status and respond endpoints, via stubs
    test_routes_projects.py  /projects, and a review read back from the bucket
    test_routes_chat.py      a question answered from the advice and the pages
    test_voice.py            the voice client, its factories, and the routes over them
    test_auth.py             every route but the open ones wants the key
    test_responses.py        the bodies of /process
    test_lifespan.py         the in-API worker starting, stopping and failing
    test_ui.py               every module is served, and the endpoints it calls exist

tests/business/
    test_activities.py, test_legal_activities.py, test_logging.py
                             each activity through Temporal's ActivityEnvironment
    test_workflow_process_pdf.py, test_workflow_legal_review.py
                             the workflows on a real in-process Temporal server: the concurrency
                             cap, slots freed during a human wait, the timeout
    test_workflow_replay.py  a review already in flight survives a code change
    test_create_worker.py    worker wiring: task queue, client, registrations
    test_store_upload.py, test_parser.py, test_batching.py
                             taking an upload, reading a PDF, cutting it into batches
    test_evidence.py, test_merge_risks.py, test_compare.py, test_register.py,
    test_report.py, test_annotate.py
                             the rules of a review
    test_search.py           clause search, against a real PostgreSQL (TEST_DATABASE_URL)
    test_retrieval.py        which pages a question selects, and the budget
    test_chat_agent.py, test_review_context.py
                             the tool-using chat, and what an answer is grounded in
    test_projects.py         creating, listing and recording into projects
    test_prompts.py          the prompts, and a fingerprint of every version

tests/data/
    test_s3.py               S3 upload and download helpers
    test_chat_store.py, test_audio_store.py
                             the thread and the recordings in the bucket
    test_llm_interface.py, test_llm_factory.py
                             pulling JSON out of a reply, and choosing a provider
    test_openrouter_llm.py, test_nvidia_llm.py, test_ollama_llm.py
                             each client against httpx's MockTransport
    test_temporal_client.py  connection caching, timeouts and failure translation

tests/shared/
    test_config.py           env loading, whitespace stripping, scratch paths
    test_schemas.py          schemas survive Temporal's data converter round trip
    test_enums.py, test_task_status.py, test_risk_severity.py, test_review_decision.py
    test_exceptions.py       the hierarchy, and that the code raises the right types
    test_risk_groups.py, test_tracing.py, test_workflow_ids.py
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
| Layer 2 | Another model, ideally a stronger one, grades each matched finding on a four-part rubric | every matched finding |
| Layer 3 | The strongest model re-decides only what layer 2 escalated, and says which cases still need a lawyer | the escalations |

The headline is the **end-to-end miss rate**: risky clauses no layer caught.
Every other number is labelled for what it is *and is not* comparable to — the
suite's own README lists fourteen known weaknesses, including the ones that will
still get the numbers quoted wrongly.

**Latest result:** 70.3% of the risky passages found on 460 held-out contracts, with
`nemotron-3.5-super-vl-120b` as the reviewer. The judge for it, `qwen4-35b`, is smaller than the
reviewer, so its grades are a second opinion and not proof. All the numbers are in
[prompts.md](prompts.md#what-was-measured).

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
