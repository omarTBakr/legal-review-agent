# Tracing with Langfuse

Shows what each model call cost, how long it took and where a slow review spent its time. Off by default.

## Switch it on

**On this machine**, with its own Langfuse, in two commands:

```bash
uv run python scripts/setup_langfuse.py                      # makes the passwords and keys, and fills in .env
docker compose -f observability/docker-compose.yml up -d
```

Open <http://127.0.0.1:3100>. The login is `LOGIN_EMAIL` and `LOGIN_PASSWORD` in `observability/.env`, which git
ignores. It uses about 2.5 GB of memory; `down` stops it and keeps the traces.

**With a Langfuse you already have**, put its keys in `.env`:

```bash
LANGFUSE_ENABLED=true
LANGFUSE_HOST=http://localhost:3000     # your own Langfuse, or Langfuse Cloud
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
```

Restart the API and the legal review worker: both send traces.

## What is recorded

| Trace | Contains |
|---|---|
| **legal review**, one per task | `analyze_batch` per batch of pages, `merge_advice`, `second_look`, `human_followup`; each with its model call |
| **chat**, one per question | the model call, with the time to the first word when the answer is streamed |

- Each `analyze_batch` step names the prompt version it used.
- Each model call has the model, the provider's own token counts, the time, and the kind of error if it failed. A retry by
  Temporal is a new step in the same trace.
- The **score** `quotes_verified` is the share of a batch's quotes that were found in the document. A drop means the model
  has started to invent quotes.
- A review and the questions about it share a **session**, the task id.

Token counts of a streamed answer appear only when the provider sends them.

## What is not recorded

Contracts are confidential. Prompts and replies are replaced by their length, and errors by their type.
`LANGFUSE_RECORD_TEXT=true` records the full text: use it with invented contracts, or a Langfuse you run yourself.
The name of the document is recorded either way.

## How it works

- `data/clients/llm/traced.py` wraps whichever provider is configured, so no provider knows about tracing.
- One review runs in several activities, and possibly several workers. The trace id is derived from the task id
  (`shared/tracing.py`), so every process arrives at the same one.
- Langfuse sends in the background. If it can't be reached, the review carries on.

Tests: `tests/shared/test_tracing.py`.
