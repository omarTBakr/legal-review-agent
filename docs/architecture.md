# Architecture

## Stage by stage

Blue is data, green is a model call, amber is a decision, grey is stored, and white is plain code. The text on each arrow is what moves to the next box.
The sizes come from the two sample contracts in [`testingDocs/`](../testingDocs/); the Graphviz sources
are next to the pictures in [`images/stages/`](../images/stages/).

**Upload.** The API stores the files, starts the workflow and answers at once.

![Upload: two PDFs are checked and stored, the workflow starts with two keys, and the API answers 202](../images/stages/upload.png)

**One document.** What goes into and comes out of every step of the review.

![The review of one contract: 9,529 bytes, 4 pages, one batch of 4,437 characters, then risks, checked quotes and stored advice](../images/stages/review.png)

**The quote check.** Plain code decides whether a quoted passage is really in the document.

![The quote check: normalise, minimum length, exact match, fuzzy match, then verified or flagged](../images/stages/quote.png)

**Waiting for a person.** No worker is held while the question is open.

![The human wait: the slot is given back, then the draft is revised, or kept and flagged when nobody answers](../images/stages/human.png)

**Asking about a finished review.** Typed and spoken questions share one path.

![A question: transcribed if spoken, pages scored by shared words, page 2 selected, answer streamed and optionally read aloud](../images/stages/chat.png)

**Comparing two rounds.** Risks are paired by the passages they quote, without a model call.

![Comparing rounds: risks matched by word overlap are fixed, new, or the same, better or worse](../images/stages/compare.png)

**Evaluation.** Each layer that uses a model uses a different one.

![The evaluation: metrics against CUAD, a judge model, and an expert model for doubtful cases](../images/stages/evals.png)

## The complete workflow

End to end, from a PDF nobody has read to something a lawyer can act on. Every
stage is optional except the first three — a review with no project, no email,
no questions and no export is still a review.

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant API as FastAPI
    participant S3 as Bucket
    participant T as Temporal
    participant W as Legal worker
    participant M as Model

    You->>API: POST /legal (files, project_id, email, supersedes)
    API->>API: stream to disk, check %PDF-, bound the size
    API->>S3: store the PDFs, delete the local copies
    API->>T: start LegalReviewWorkflow (keys, never bytes)
    API-->>You: 202 + task_id

    loop each document, LEGAL_MAX_CONCURRENT_PDFS at a time
        T->>W: download_pdf, split_pages
        loop each batch of LEGAL_PAGES_PER_BATCH pages
            W->>M: analyze_batch
            M-->>W: risks, each with a quote
            W->>W: check every quote against the page
        end
        W->>M: merge_advice
        M-->>W: one review for the document
        W->>M: second_look: the clauses nothing was quoted from
        M-->>W: what was missed

        alt the model needs a fact the document lacks
            W-->>You: needs_human + the question
            Note over W: gives up its concurrency slot and waits<br/>HUMAN_INPUT_TIMEOUT_SECONDS
            You->>API: POST /legal/{task_id}/respond
            API->>T: human_response signal
            T->>W: the answer
            W->>M: human_followup
            M-->>W: the revised review
        else nobody answered in time
            Note over W: the draft is kept and flagged unreviewed
        end

        W->>S3: upload_advice
        W->>W: cleanup_scratch
    end

    W-->>You: the emailed report, if an address was given
    You->>API: read it, ask about it, compare it, export it
```

### What you can do with a finished review

Everything below reads the advice back out of the bucket, so it keeps working
after Temporal has dropped the workflow's history.

| | |
| --- | --- |
| Follow it while it runs | `GET /legal/{task_id}` |
| Read it ever after | `GET /projects/{id}/reviews/{task_id}` |
| Ask about it | `POST .../chat`, `POST .../chat/stream` — text or voice |
| Hear it | `POST /voice/speak` — with word timings, so the page highlights each word as it is read |
| See the whole client | `GET /projects/{id}/register` — every risk, worst first |
| Compare round two | `GET /projects/{id}/compare` — fixed / new / worse |
| Hand it over | `GET /legal/{task_id}/annotated` — the PDF, highlighted |

### What guards what

| Stage | What protects it |
| --- | --- |
| Upload | `%PDF-` magic bytes, per-file and per-request size limits, all-or-nothing storage |
| Every route | `X-API-Key` (`presentation/auth.py`); `/health` and the UI stay open |
| Model replies | `LegalAdvice.from_model` — a malformed reply, or one malformed risk in it, fails the whole reply and the model is asked again |
| Every quote | `business/review/evidence.py` checks it against the page; unverified quotes are flagged everywhere they appear |
| Workflow changes | `tests/business/test_workflow_replay.py` replays captured histories, so a change cannot break a review already in flight |
| Prompt changes | `evaluation/` — the fixture suite on every change, CUAD periodically |
| Scratch files | `cleanup_scratch` in a `finally`, so a failed review cleans up too |

### Measuring it

The pipeline above is the product. [`evaluation/`](../evaluation/README.md) is how
you find out whether a change to it helped: three layers over CUAD, a fast
fixture suite over invented contracts, and one model per level so nothing grades
its own output. It can run entirely on a local model, for nothing — see
[Running on a local model](models.md#running-on-a-local-model).

## The running system

```mermaid
flowchart LR
    reviewer([Reviewer]) --> ui["Browser UI<br/>/ui"]
    ui -->|"POST /projects<br/>POST /legal<br/>GET /legal/{task_id}<br/>POST /legal/{task_id}/respond"| api["FastAPI API<br/>:8000"]
    scripts([Scripts]) -->|"POST /process<br/>GET /process/{task_id}"| api
    api -->|"store uploads"| s3[("S3-compatible storage<br/>PDFs, Markdown, advice JSON")]
    api -->|"start, query, signal"| temporal[("Temporal<br/>:7233")]
    temporal <-->|"process_pdf_queue"| pdfworker["PDF worker<br/>ProcessPdfWorkflow"]
    temporal <-->|"legal_advice_queue"| legalworker["Legal worker<br/>LegalReviewWorkflow"]
    pdfworker -->|"download PDF, store Markdown"| s3
    legalworker -->|"download PDFs, store advice"| s3
    legalworker -->|"analyze, merge, follow up"| llm["OpenRouter<br/>OPENROUTER_MODEL"]
    legalworker -->|"the finished report"| smtp["SMTP<br/>SMTP_HOST"]
```

The API never does the heavy work itself. It stores each upload in S3, starts
a workflow on the right task queue, and from then on only talks to Temporal:
it queries a running review for its progress, pending questions and finished
results, and turns an answer from the UI into the `human_response` signal. Each
worker polls its own queue, so the two pipelines scale and fail independently,
and only the legal worker talks to the model. The queue names shown are the
defaults (`TEMPORAL_TASK_QUEUE`, `LEGAL_TASK_QUEUE`).

## The three tiers

```mermaid
flowchart TD
    presentation["<b>presentation</b><br/>what faces the user<br/>routes, auth, HTTP errors, response bodies, ui/"]
    business["<b>business</b><br/>what the product does<br/>use cases, workflows, review rules, search, chat, prompts"]
    data["<b>data</b><br/>what reaches outside<br/>bucket, databases, models, voice, mail, Temporal"]
    shared["<b>shared</b><br/>used by every tier<br/>settings, logging, tracing, enums, exceptions, dataclasses"]
    presentation --> business --> data
    presentation --> shared
    business --> shared
    data --> shared
```

**The rule:** an import may only point down.

| Tier | May import |
| --- | --- |
| `presentation` | `business`, `shared` |
| `business` | `data`, `shared` |
| `data` | `shared` |
| `shared` | none of them |

`tests/test_architecture.py` reads every import in the four folders, also the ones inside functions and
`TYPE_CHECKING` blocks, and fails when one breaks the rule. There are no exceptions today; one would have to be
listed there with its reason.

What follows from it:

- **A route has no logic.** It reads the request, calls one function of `business/use_cases/`, and shapes the reply.
- **A use case knows nothing about HTTP.** It raises `NotFoundError`, `ConflictError` or `ValidationError`, and
  `presentation/http_errors.py` turns them into 404, 409 and 400.
- **Models sit behind an interface.** `LLMInterface` is in `data/clients/llm/`, and business code asks `get_llm()` for
  "the model". The `Prompt` dataclass is in `shared/schemas/`, because the clients take one; the prompt texts are in
  `business/prompts/`.
- `main.py` and `worker.py` at the root only start things. `evaluation/`, `scripts/` and `tests/` are clients of the
  app and may import any tier; nothing in a tier imports them. `voice/` is a separate project.

### I want to change X, look in Y

| I want to change | Look in |
| --- | --- |
| An endpoint, its parameters or its reply | `presentation/routes/`, `presentation/responses/` |
| The web page | `presentation/ui/` |
| Which error gives which status code | `presentation/http_errors.py` |
| What happens when a review is submitted, answered or cancelled | `business/use_cases/legal_reviews.py` |
| The order of the review's steps, timeouts, the wait for a person | `business/workflows/workflow_legal_review.py` |
| One step of the review | `business/activities/` |
| What the model is told | `business/prompts/`, and read [prompts.md](prompts.md) first |
| How a quote is checked, risks are merged or rounds are compared | `business/review/` |
| What the emailed report looks like | `business/review/report.py` |
| What the chat can look up, and its limits | `business/chat/tools.py`, `business/chat/agent.py` |
| Our position on a kind of clause | `business/playbook/positions.toml` |
| How a clause is found | `business/search/` |
| How a PDF is read, or cut into batches | `business/documents/` |
| Where something is kept in the bucket | `data/storage/` |
| A table, or a query | `data/database/`, with a new Alembic migration |
| A model provider, the voice client, the mail server | `data/clients/` |
| A setting | `shared/config.py`, and `.env.example` |
| Which topic a risk is listed under | `shared/risk_groups.py` |

### Directory tree

```text
legal-review-agent/
├── main.py                         starts the API (uv run main.py)
├── worker.py                       starts the PDF worker (uv run worker.py)
├── presentation/
│   ├── app.py                      the FastAPI app: routers, /health, the UI mount, the optional in-process worker
│   ├── auth.py                     the X-API-Key check
│   ├── http_errors.py              exception -> HTTP status
│   ├── routes/                     process, legal, projects, chat, voice
│   ├── responses/                  the JSON bodies of /process and /legal
│   └── ui/                         browser UI served at /ui, ES modules, no build step
│       └── js/                     main, router, store, api (every call the page makes), views/
├── business/
│   ├── use_cases/                  one function per thing a user can ask for
│   │   ├── legal_reviews.py        submit, follow, answer, cancel, mark up the PDF
│   │   ├── pdf_processing.py       PDF -> Markdown: submit, follow, cancel
│   │   ├── projects.py             create, open, register, compare, read a stored review
│   │   ├── chat.py                 prepare a question, answer it, store the turn
│   │   ├── voice.py                transcribe a question, read an answer aloud
│   │   ├── idempotency.py          one submission per Idempotency-Key
│   │   └── tasks.py                status and cancellation, for both pipelines
│   ├── workflows/                  ProcessPdfWorkflow, LegalReviewWorkflow
│   ├── activities/                 one Temporal activity per file
│   ├── workers/                    create_worker(), and one folder per worker with its Docker/ files
│   ├── documents/                  store_upload, pymupdf_parser, batching (page markers)
│   ├── review/                     evidence, merge_risks, spans, compare, register, report, annotate
│   ├── search/                     chunking, words (BM25), exact, fusion, search, project (indexing), pages
│   ├── chat/                       agent (the loop), tools, library, review_context
│   ├── playbook/                   positions.toml and its lookup
│   └── prompts/                    one prompt per file, looked up by PromptName
├── data/
│   ├── storage/                    s3 (the client), projects, advice_store, chat_store, audio_store
│   ├── database/                   engine, tables, chunk_store, submission_claims (SQLite), migrations/
│   └── clients/                    llm/, voice/, embedder, mailer, temporal_client
├── shared/
│   ├── config.py                   Settings, loaded from .env
│   ├── logger.py, tracing.py       logging, and Langfuse
│   ├── api_key.py                  the name of the key's header
│   ├── workflow_ids.py             task id <-> workflow id
│   ├── risk_groups.py              which topic a risk belongs to
│   ├── enums/                      TaskStatus, RiskSeverity, ReviewDecision, PromptName, providers, RetryPolicy/
│   ├── exceptions/                 AIAgentError and its families
│   └── schemas/                    dataclasses: activity inputs and outputs, LegalAdvice, KeyRisk, Project, Prompt, Chunk
├── tests/                          pytest suite, in the same four folders, plus test_architecture.py; offline
├── evaluation/                     measures the review, see evaluation/README.md
├── voice/                          the speech service: its own uv project and image
├── scripts/                        capture a workflow history, set up Langfuse
├── software_engineering/           user stories and UML diagrams, PlantUML with rendered PNGs
├── docs/                           this documentation, and slides/
├── observability/                  Langfuse in Docker
├── images/, testingDocs/           pictures, and the two sample contracts
├── docker-compose.yml, alembic.ini PostgreSQL with pgvector, and its migrations
├── .github/workflows/lint.yml      CI: black, ruff and pytest on every push
├── .pre-commit-config.yaml         the same checks before every commit
├── .env.example                    every setting, with its default
├── pyproject.toml, uv.lock         dependencies, managed with uv
├── assets/                         local scratch space (gitignored)
└── setup/                          Temporal server samples, cloned separately (gitignored)
```

## Exceptions

Everything the project raises on purpose descends from `AIAgentError`, so
`except AIAgentError` catches deliberate failures while letting real bugs
escape uncaught.

```
AIAgentError
+-- ConfigurationError      MissingSettingError, InvalidSettingError
+-- ValidationError         UnsupportedFileTypeError, EmptyFileError, TooManyFilesError,
|                           UploadTooLargeError
+-- NotFoundError
+-- ConflictError           IdempotencyConflict
+-- StorageError            StorageConnectionError, UploadError, DownloadError,
|                           ObjectNotFoundError, LocalFileNotFoundError
+-- ParsingError            PdfNotFoundError, InvalidPdfError
+-- RetrievalError          EmbeddingError
+-- LLMError                LLMConfigurationError, LLMTimeoutError,
|                           LLMRateLimitError, LLMResponseError
+-- WorkflowError           ActivityFailedError, TemporalConnectionError,
|                           WorkflowExecutionError
+-- NotificationError       EmailNotConfiguredError, EmailSendError
+-- VoiceError              VoiceConfigurationError, VoiceUnavailableError,
                            TranscriptionError, SynthesisError
```

Each domain lives in its own module (`shared/exceptions/storage.py` and so on) and is
re-exported from the package, so `from shared.exceptions import UploadError` works.

Two of them deliberately inherit from a builtin as well —
`LocalFileNotFoundError` and `PdfNotFoundError` are both `FileNotFoundError` —
so code that only cares that a file is missing keeps working without knowing
about this hierarchy.

boto3 and pymupdf errors are translated at the boundary in `data/storage/s3.py`
and `business/documents/pymupdf_parser.py`, always with `raise ... from exc` so the
original error stays attached as `__cause__`. OpenRouter failures are
translated in `data/clients/llm/openai_compatible.py` and `openrouter.py`: a timeout is `LLMTimeoutError`, a
429 is `LLMRateLimitError`, a 402 (not enough credits) or any other HTTP error
is `LLMError`, and an unusable or cut-off reply is `LLMResponseError`.
`presentation/http_errors.py` maps the domains onto HTTP status codes for every router.
