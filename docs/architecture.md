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

## Layout

### Architecture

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

### Directory tree

```text
legal-review-agent/
├── main.py                         FastAPI app: routes, /health, the UI mount, uvicorn entrypoint
├── worker.py                       PDF worker entrypoint (uv run worker.py)
├── ui/                             browser UI served at /ui, ES modules, no build step
│   ├── index.html
│   ├── styles.css
│   └── js/
│       ├── main.js                 boot and routing between views
│       ├── router.js, sidebar.js, store.js
│       ├── api.js                  every call the page makes, paths in one table
│       ├── dom.js, format.js, labels.js
│       └── views/                  new-review, review, results, projects, project
├── routes/
│   ├── process.py                  POST /process, GET /process/{task_id}
│   ├── legal.py                    POST /legal, GET /legal/{task_id}, POST /legal/{task_id}/respond
│   ├── projects.py                 POST/GET /projects, GET /projects/{id}, and its stored reviews
│   ├── chat.py                     questions about a finished review
│   └── voice.py                    /voice/transcribe and /voice/speak, proxied to voice/
├── workflows/
│   ├── workflow_process_pdf.py     ProcessPdfWorkflow
│   └── workflow_legal_review.py    LegalReviewWorkflow: concurrency cap, human wait, queries
├── activities/                     one Temporal activity per file
│   ├── upload_pdf.py               PDF -> S3_PDF_BUCKET
│   ├── download_pdf.py             S3_PDF_BUCKET -> local scratch (both pipelines)
│   ├── parse_pdf.py                PDF -> Markdown
│   ├── upload_md.py                Markdown -> S3_PARSED_MDS
│   ├── download_md.py              S3_PARSED_MDS -> local scratch
│   ├── split_pages.py              pages -> batches of LEGAL_PAGES_PER_BATCH
│   ├── analyze_batch.py            one batch -> the model -> validated advice
│   ├── merge_advice.py             per-batch advice -> one review
│   ├── human_followup.py           revises advice with a human's answer
│   ├── upload_advice.py            advice JSON -> S3_LEGAL_ADVICE
│   └── send_report.py              the finished review -> an email
├── workers/
│   ├── process_pdf_worker/         the PDF -> Markdown worker
│   │   ├── process_pdf_worker.py
│   │   ├── __main__.py             uv run python -m business.workers.process_pdf_worker
│   │   └── Docker/                 Dockerfile, docker-compose.yml
│   └── legal_advice_worker/        the legal review worker
│       ├── legal_advice_worker.py
│       ├── __main__.py             uv run python -m business.workers.legal_advice_worker
│       └── Docker/                 Dockerfile, docker-compose.yml
├── interfaces/
│   ├── llm_interface.py            LLMInterface: JSON extraction, repair, validation
│   ├── openrouter_llm.py           the OpenRouter client
│   ├── llm_factory.py              get_llm(), chosen by LLM_PROVIDER
│   ├── asr_interface.py, tts_interface.py
│   ├── voice_service.py            the HTTP client for voice/
│   └── voice_factory.py            get_asr(), get_tts()
├── prompts/                        one prompt per file, looked up by PromptName
│   ├── prompt.py                   the Prompt dataclass
│   ├── legal_advice_v1.py, _v2.py   the review; the newest version is used, see prompts.md
│   ├── merge_advice_v1.py, _v2.py
│   ├── human_followup.py
│   └── review_chat.py              the only prompt whose reply is prose, not JSON
├── schemas/                        one dataclass file per activity and workflow input/output,
│                                   plus LegalAdvice, KeyRisk, PageBatch and Project
├── enums/                          TaskStatus, RiskSeverity, ReviewDecision, PromptName, LLMProvider
│   └── RetryPolicy/                StorageRetryPolicy, ParsingRetryPolicy, StrictRetryPolicy,
│                                   LLMRetryPolicy, RetryProfile
├── exceptions/                     AIAgentError and its config, llm, parsing, storage,
│                                   validation, workflow and notification families
├── parsers/
│   └── pymupdf_parser.py           parse_pdf, parse_pdf_pages, parse_pdf_to_file
├── utils/
│   ├── config.py                   pydantic-settings Settings, loaded from .env
│   ├── create_worker.py            create_worker() factory
│   ├── temporal_client.py          get_temporal_client
│   ├── utility.py                  get_s3_client, upload_s3_file, download_s3_file, build_run_artifacts
│   ├── store_upload.py             validate_upload, store_upload, store_uploads
│   ├── batching.py                 split_pages_into_batches, page markers
│   ├── evidence.py                 checks each risk's quote against its pages
│   ├── merge_risks.py              the risks of several batches -> one list
│   ├── projects.py                 projects as folders in the bucket
│   ├── advice_store.py             where advice lives, and reading it back
│   ├── mailer.py                   one email over SMTP
│   ├── report.py                   a finished review as HTML
│   ├── retrieval.py                which pages a question is about
│   ├── chat_store.py               the chat thread, stored beside its review
│   ├── audio_store.py              the recordings, stored beside the thread
│   ├── responses.py                the JSON bodies the /process endpoints return
│   ├── legal_responses.py          the JSON bodies the /legal endpoints return
│   ├── http_errors.py              exception -> HTTP status mapping
│   ├── workflow_ids.py             task id <-> workflow id
│   └── logger.py                   setup_logging, get_logger
├── tests/                          pytest suite, one file per module; offline, no credentials needed
├── voice/                          the speech service: its own uv project and image
│   ├── main.py                     /health, /transcribe, /speak
│   ├── asr.py, tts.py, audio.py    the models, and the WAV handling around them
│   ├── quantization.py             4-bit and 8-bit loading, with a fallback
│   └── Docker/                     Dockerfile and compose, with the GPU passed through
├── images/                         the logo and the walkthrough recording used in this README
├── .github/workflows/lint.yml      CI: black, ruff and pytest on every push
├── .pre-commit-config.yaml         the same checks before every commit
├── .env.example                    every setting, with its default
├── pyproject.toml, uv.lock         dependencies, managed with uv
├── LICENSE                         MIT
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
+-- ValidationError         UnsupportedFileTypeError, EmptyFileError, TooManyFilesError
+-- StorageError            StorageConnectionError, UploadError, DownloadError,
|                           ObjectNotFoundError, LocalFileNotFoundError
+-- ParsingError            PdfNotFoundError, InvalidPdfError
+-- LLMError                LLMConfigurationError, LLMTimeoutError,
|                           LLMRateLimitError, LLMResponseError
+-- WorkflowError           ActivityFailedError, TemporalConnectionError,
|                           WorkflowExecutionError
+-- NotificationError       EmailNotConfiguredError, EmailSendError
+-- VoiceError              VoiceConfigurationError, VoiceUnavailableError,
                            TranscriptionError, SynthesisError
```

Each domain lives in its own module (`shared/exceptions/storage.py` and so on) and is
re-exported from the package, so `from exceptions import UploadError` works.

Two of them deliberately inherit from a builtin as well —
`LocalFileNotFoundError` and `PdfNotFoundError` are both `FileNotFoundError` —
so code that only cares that a file is missing keeps working without knowing
about this hierarchy.

boto3 and pymupdf errors are translated at the boundary in `data/storage/s3.py`
and `business/documents/pymupdf_parser.py`, always with `raise ... from exc` so the
original error stays attached as `__cause__`. OpenRouter failures are
translated in `interfaces/openrouter_llm.py`: a timeout is `LLMTimeoutError`, a
429 is `LLMRateLimitError`, a 402 (not enough credits) or any other HTTP error
is `LLMError`, and an unusable or cut-off reply is `LLMResponseError`.
`presentation/http_errors.py` maps the domains onto HTTP status codes for both routers
(see the table above).
