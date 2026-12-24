# Setup and running

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- A Temporal server: the [Temporal CLI](https://docs.temporal.io/cli)
  (`temporal server start-dev`) or Temporal's Docker Compose stack
- Three S3-compatible buckets, for PDFs, Markdown and legal advice (this
  project is developed against [IDrive e2](https://www.idrive.com/e2/), but
  plain AWS S3 works too)
- An [OpenRouter](https://openrouter.ai/) API key with credits, for the legal
  review
- Docker, to run the workers as containers

## Setup

```bash
git clone https://github.com/omarTBakr/legal-review-agent.git
cd legal-review-agent
uv sync
```

Copy the example environment file and fill in your credentials:

```bash
cp .env.example .env
```

`.env` is gitignored — keep your real keys out of version control. The same goes for SSH and AWS key files (`private_ssh_aws/`, `aws/`, `*.pem`); [`.example/`](../.example/) holds placeholders to copy from.

### Environment variables

| Variable | Description |
| --- | --- |
| `AWS_ACCESS_KEY_ID` | Access key for the object store |
| `AWS_SECRET_ACCESS_KEY` | Secret key for the object store |
| `AWS_REGION` | Region code, e.g. `us-west-4` |
| `AWS_ENDPOINT_URL` | S3 endpoint, e.g. `https://s3.us-west-4.idrivee2.com` |
| `S3_PDF_BUCKET` | Bucket the uploaded PDFs land in |
| `S3_PARSED_MDS` | Bucket the parsed Markdown lands in |
| `TEMP_PD_DIR` | Local scratch root, relative to the project root |
| `TEMP_PDF_FOLDER` | Sub-folder of `TEMP_PD_DIR` holding PDFs |
| `TEMP_MD_FOLDER` | Sub-folder of `TEMP_PD_DIR` holding Markdown |
| `API_HOST` | Host uvicorn binds to (default `0.0.0.0`) |
| `API_PORT` | Port uvicorn listens on (default `8000`) |
| `TEMPORAL_HOST` | `host:port` of the Temporal frontend (default `localhost:7233`) |
| `TEMPORAL_NAMESPACE` | Temporal namespace (default `default`) |
| `TEMPORAL_TASK_QUEUE` | Task queue for the workflow and activities (default `process_pdf_queue`) |
| `LOG_LEVEL` | Root log level (default `INFO`) |
| `RUN_WORKER_IN_API` | Run the PDF worker inside the API process (default `false`) |
| `ACCOUNTS_ENABLED` | People sign in and see only their own projects (default `false`). See [Authentication](api.md#accounts) |
| `SESSION_DAYS` | How long a sign-in lasts (default `7`) |
| `RERANKER_ENABLED` | Let a cross-encoder put the found clauses in order (default `false`, and [why](voice_and_chat.md)). Start it with `docker compose --profile rerank up -d --wait` |
| `RERANKER_URL` | Where it runs (default `http://127.0.0.1:8083`) |
| `RERANKER_TIMEOUT_SECONDS` | Past this the search answers in its own order (default `20`) |
| `API_KEY` | Shared secret required on the `X-API-Key` header. **Empty leaves every route open**, which is right on a laptop and nowhere else; the API and the voice service both read it and warn at startup when it is unset |
| `OPENROUTER_API_KEY` | OpenRouter API key, needed by the legal review worker |
| `OPENROUTER_MODEL` | OpenRouter model id the legal review uses |
| `OPENROUTER_BASE_URL` | OpenRouter API base URL (default `https://openrouter.ai/api/v1`) |
| `LLM_PROVIDER` | `openrouter`, `nvidia` (both hosted) or `ollama` (a model on this machine) |
| `NVIDIA_API_KEY` | NVIDIA API key (`nvapi-…`), for `LLM_PROVIDER=nvidia` |
| `NVIDIA_BASE_URL` | NVIDIA API base URL (default `https://integrate.api.nvidia.com/v1`) |
| `NVIDIA_MODEL` | Which NVIDIA-hosted model answers |
| `LEGAL_CITATION_TRIES` | How often the model may correct citations that failed a check (default `2`; `0` switches it off) |
| `LEGAL_CITATION_LOOK_UP` | Search the contract for quotes that are still not in it (default `true`) |
| `LEGAL_PROMPT_VERSION` | Which version of the review prompt to use; `0`, the default, is the newest. See [prompts.md](prompts.md) |
| `NVIDIA_THINK` | Let a reasoning model think first (default `false`; one contract took 37s without, and gave no reply in 105s with) |
| `EVAL_JUDGE_PROVIDER` / `EVAL_ADJUDICATOR_PROVIDER` | Override the provider for one evaluation layer, so a hosted reviewer can be graded by a local model for nothing |
| `OLLAMA_BASE_URL` | Local Ollama server (default `http://localhost:11434`) |
| `OLLAMA_MODEL` | Which `ollama list` model answers (default `gemma4:e4b`) |
| `OLLAMA_CONTEXT_TOKENS` | `num_ctx`, the context actually used (default `32768`). **Ollama truncates to its own much smaller default otherwise**, so the model would read half a contract and report no risks in the half it never saw |
| `OLLAMA_THINK` | Let a reasoning model think first (default `false`; measured here at 26.1s with, 0.5s without, same answer) |
| `LLM_PROVIDER` | Which `LLMInterface` implementation `get_llm()` returns (default `openrouter`) |
| `LANGFUSE_ENABLED`, `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_ENVIRONMENT`, `LANGFUSE_RECORD_TEXT` | Tracing, off by default: see [observability.md](observability.md) |
| `LLM_MAX_TOKENS` | Longest reply the model may write (default `16000`) |
| `LLM_TIMEOUT_SECONDS` | Timeout for one model call (default `300`) |
| `LLM_TEMPERATURE` | Sampling temperature (default `0.2`) |
| `S3_LEGAL_ADVICE` | Bucket the advice JSON lands in (default `legaladvice`) |
| `S3_PROJECTS` | Bucket holding everything a project owns (default `projects`) |
| `LEGAL_TASK_QUEUE` | Task queue for the legal review (default `legal_advice_queue`) |
| `LEGAL_MAX_CONCURRENT_PDFS` | Documents in flight at once within one review, and model calls too (default `10`) |
| `LEGAL_PAGES_PER_BATCH` | Pages per model call (default `5`). Smaller parts find more risks and cost more calls: see [prompts.md](prompts.md) |
| `LEGAL_SECOND_LOOK` | Read the clauses no risk was quoted from a second time (default `true`) |
| `LEGAL_MAX_PDFS` | Most documents accepted in one request (default `20`) |
| `HUMAN_INPUT_TIMEOUT_SECONDS` | How long a document waits for an answer before finishing unreviewed (default `3600`) |
| `SMTP_HOST` | Mail server the report is sent through; empty means no report is emailed |
| `SMTP_PORT` | SMTP port (default `587`, STARTTLS) |
| `SMTP_USERNAME` | SMTP username; empty for a relay that needs no login |
| `SMTP_PASSWORD` | SMTP password |
| `SMTP_FROM` | Address the report is sent from |
| `SMTP_USE_TLS` | Upgrade the connection with STARTTLS (default `true`) |
| `SMTP_TIMEOUT_SECONDS` | Timeout for the SMTP conversation (default `30`) |
| `VOICE_SERVICE_URL` | Where the voice service listens (default `http://127.0.0.1:8100`) |
| `VOICE_TIMEOUT_SECONDS` | Timeout for a transcription or a synthesis (default `120`) |
| `ASR_PROVIDER`, `TTS_PROVIDER` | Which implementations the voice factories return (default `voice_service`) |
| `TTS_VOICE` | Which voice reads the answers (default `Ryan`) |
| `TTS_LANGUAGE` | Language hint for both halves (default `English`) |
| `CHAT_CONTEXT_CHARACTERS` | How much document text one answer may be given (default `12000`) |
| `STORE_AUDIO` | Keep the recordings in the bucket beside the thread (default `true`) |

All four buckets must already exist; the service does not create them.

`LEGAL_PAGES_PER_BATCH`, `LEGAL_MAX_CONCURRENT_PDFS` and
`HUMAN_INPUT_TIMEOUT_SECONDS` are read by the API when a review is submitted and
travel with the workflow: changing them needs an API restart but no new worker,
and reviews already running keep the values they started with. The `LLM_*` and
`OPENROUTER_*` values are read by the legal worker, so restart it after
changing them.

## Running

The API, the PDF worker and the legal review worker are separate processes,
all pointed at the same Temporal server.

### Locally

```bash
temporal server start-dev                       # 1. Temporal
uv run worker.py                                # 2. PDF worker
uv run python -m business.workers.legal_advice_worker    # 3. legal review worker
uv run main.py                                  # 4. API and browser UI
uv run --directory voice main.py                # 5. voice service, for chat
```

The voice service is optional: without it a review still runs, and questions
can still be typed. Only the microphone and the spoken answers need it.

For the PDF pipeline alone, `RUN_WORKER_IN_API=true` has the API host the PDF
worker, so Temporal and `uv run main.py` are enough. That setting covers only
the PDF worker; the legal review always needs its own. In production leave
`RUN_WORKER_IN_API` off, so a slow parse cannot starve request handling and
in-flight work survives an API restart.

Startup fails loudly if `RUN_WORKER_IN_API` is set and Temporal cannot be
reached: an API that was asked to host a worker but has none would accept
uploads that nothing ever picks up.

### With the workers in Docker

Each worker has a compose file that joins the external `temporal-network`, the
network a Docker Compose Temporal stack runs on, and reaches Temporal there as
`temporal:7233`:

```bash
docker compose -f business/workers/process_pdf_worker/Docker/docker-compose.yml up -d --build
docker compose -f business/workers/legal_advice_worker/Docker/docker-compose.yml up -d --build
RUN_WORKER_IN_API=false uv run main.py
```

Keep `RUN_WORKER_IN_API=false` for the API while the PDF worker runs in a
container, or two workers poll the same queue. More under
[Running a worker in Docker](temporal.md#running-a-worker-in-docker).

### Ports

| Port | What |
| --- | --- |
| `8000` | The API (`API_PORT`): the endpoints below, interactive docs at `/docs`, the browser UI at `/` and `/ui` |
| `7233` | The Temporal frontend (`TEMPORAL_HOST`), which the API and the workers connect to |
| `8100` | The voice service (`VOICE_SERVICE_URL`), which only the API calls |
| `8233` | The Temporal web UI, with `temporal server start-dev` |
| `8080` | The Temporal web UI, in Temporal's Docker Compose stack |

The workers serve no HTTP and need no port.

`POST /process` and `POST /legal` return 503 if Temporal is unreachable. If the
server is up but no worker is polling the queue, the upload is still accepted
with a 202 and the task simply stays `processing` until a worker appears.

### Browser UI

`http://127.0.0.1:8000/` opens a UI for the legal review pipeline (see
[Demo](demo.md#demo)). It lives in `presentation/ui/` as plain HTML, CSS and
JavaScript with no build step, and the API serves it at `/ui`. Upload several
PDFs, watch each document's progress, answer the model's questions as they
come up, and read each document's results as soon as it finishes, without
waiting for the rest: a summary, its key risks worst first, and whether a human
answered its question. When the whole review is done it adds the totals by
severity and a JSON download. A bar over each document's risks shows how serious they are,
and a click on a severity shows only those. The button at the top switches between light and dark. Recent reviews are remembered in the browser,
and any review can be reopened by its task id or its `legal-review-<task_id>`
workflow id.

The UI is a client of `/legal` like any other, so the legal review worker has to
be running too.

To test it with other people on your network, start the API with
`API_HOST=0.0.0.0` and share `http://<your-ip>:8000/`. There is no login:
anyone who can reach the port can upload documents and spend model credits.
