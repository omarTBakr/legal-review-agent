# How it works

### PDF to Markdown

`POST /process` stores the upload, then hands the work to Temporal:

1. The route writes the PDF into `TEMP_PDF_FOLDER` and uploads it to
   `S3_PDF_BUCKET`, then starts `ProcessPdfWorkflow` with just the two keys
2. `download_pdf` pulls the PDF onto whichever worker picked up the task
3. `parse_pdf` converts it to Markdown with pymupdf4llm
4. `upload_md` writes the Markdown to `S3_PARSED_MDS`
5. `download_md` pulls it back into `TEMP_MD_FOLDER`

The document itself never travels through the workflow history: the route
uploads it first and the workflow passes only keys, which is also why the
worker does not need to share a filesystem with the API.

Each run gets a short random id, so `report.pdf` uploaded twice becomes
`report-a1b2c3d4.pdf` and `report-9f8e7d6c.pdf` rather than overwriting itself.
Both the PDF and its Markdown share the same run id, and the workflow id is
derived from the PDF key so a retried upload deduplicates.

Retry behaviour comes from named policies in `shared/enums/RetryPolicy/` rather than
being spelled out at each call site: `StorageRetryPolicy()` retries three times
with a one-second initial backoff, `ParsingRetryPolicy()` twice with a
five-second one, and `StrictRetryPolicy()` does not retry at all. Storage steps
time out after a minute, parsing after ten.

### Legal review

`POST /legal` accepts up to `LEGAL_MAX_PDFS` documents in one request, stores
each in `S3_PDF_BUCKET` under its own key, and starts one `LegalReviewWorkflow`
(`legal-review-<task_id>`) on `LEGAL_TASK_QUEUE`. For every document it runs:

1. `download_pdf` pulls the PDF onto the worker (the same activity the other
   pipeline uses)
2. `split_pages` parses it page by page, stores the text in the bucket, and groups
   the pages into batches of `LEGAL_PAGES_PER_BATCH`. Only page numbers go through
   Temporal; the contract's text stays out of its history (the quotes on the risks
   are in it)
3. `analyze_batch` sends the batches to the model, four at a time, and validates
   each reply into a summary and a list of key risks. Each part comes with the
   definitions it uses that are written elsewhere in the contract
4. `merge_advice` puts the batches together: code merges the risks, so none is
   lost or reworded, and the model writes the summary of the whole; a document
   that fit in a single batch skips this call
5. `second_look` puts together the clauses that no risk was quoted from and has the
   model read those once more (`LEGAL_SECOND_LOOK`). Code then checks for missing
   facts: no governing law or a blank party name raises a question, and exhibits
   that are mentioned but not attached are listed
6. if there is a question, the document waits for
   `POST /legal/{task_id}/respond`, and `human_followup` revises the advice
   with the answer
7. `upload_advice` writes the advice JSON to `S3_LEGAL_ADVICE` as
   `<pdf key without .pdf>.advice.json`

**When something fails.** One PDF that can't be read gets an `error` in its place and
the others are still reviewed. A part that fails three times is left out and its
pages are named in `unread_pages`. If the second look fails, the first reading
stands. The review as a whole fails only when no document could be reviewed. A
refused API key is not tried again.

**The playbook.** Each risk is matched, in code, to one of the example positions in
`business/playbook/positions.toml`, and shows what to ask for and what to accept. No
lawyer has checked those positions, and the page says so. A risk that fits none
shows none.

**Concurrency.** At most `LEGAL_MAX_CONCURRENT_PDFS` documents (default 10) are
in flight at once. The limit is a semaphore inside the workflow rather than a
worker setting, so it holds however many worker processes are running. A
document waiting on a human is not in flight: it gives its slot back for the
wait and takes one again only to revise its advice, so open questions cannot
stall the rest of the review. On the worker, the blocking steps (the S3
download and upload, and parsing) run in threads, so one document's I/O does
not hold up the model calls of the others. PyMuPDF is not thread-safe, so
parsing goes through a lock and runs one document at a time.

**Human in the loop.** The model decides when it needs a human: it sets
`needs_human` and asks one question. The review then reports `awaiting_human`
and lists the question under `pending_questions`. If nobody answers within
`HUMAN_INPUT_TIMEOUT_SECONDS` (an hour by default), the document finishes
anyway with the draft advice, marked `unreviewed_timeout` and
`needs_attention`, so the work already done is not thrown away. Advice revised
with an answer is `human_approved`; advice that never needed a human is
`auto_approved`.

**Results as they finish.** The workflow publishes each document's advice the
moment it is stored, so `GET /legal/{task_id}` returns finished documents under
`results` while the rest of the review is still running.

**Evidence.** Every risk must rest on a passage of the contract. The model never
copies that passage: every sentence it reads has a number, it answers with the
numbers, and code takes the words and the page from there
(`business/review/sentences.py`). When a number is off by one or two and a
neighbour clearly says what the description says, the neighbour is quoted.
Quotes are still checked in code (`business/review/evidence.py`), because an
answer to a question, a hosted model that ignores the format or an older prompt
can still bring a written one. A quote counts as verified only if it
appears in the batch it came from, after both sides are normalized (case,
whitespace, curly quotes, Markdown), or if a close fuzzy match covers 90% of
it. The page where it was found replaces the page the model claimed. Quotes
under 15 characters never count. A quote that can't be found keeps its risk
but is marked `quote_verified: false`, and the UI flags it as an "Unverified
quote". The merge and the human follow-up never see the pages, so a risk stays
verified after them only if its quote is one that was already verified, or
part of one.

**Batching and the model.** Each batch of up to `LEGAL_PAGES_PER_BATCH` pages
(default 5) is one model call, plus one merge call per document with more
than one batch. A reply may be up to `LLM_MAX_TOKENS` long (default 16000),
which leaves room for a batch with many risks,
and a call may take up to `LLM_TIMEOUT_SECONDS` (default 300).

The reply has to fit a schema (`business/prompts/schemas.py`), which NVIDIA and
Ollama enforce while the model writes. A hosted model that refuses schemas is
asked for plain JSON instead.

A reply cut off at the token limit is an error, not something to salvage:
repairing it would silently drop every risk the model had not written yet.
Raise `LLM_MAX_TOKENS` or lower `LEGAL_PAGES_PER_BATCH` if it happens. A reply
that is complete but malformed (wrapped in a code fence or prose, a trailing
comma, unquoted keys) is repaired with
[json-repair](https://github.com/mangiucugna/json_repair) and the repair is
logged; one that still is not a JSON object is rejected. Every reply is then
validated before it is trusted: an unknown severity, a missing summary, or
`needs_human` without a question fails the activity, and `LLMRetryPolicy()`
gives model calls three attempts, backing off from ten seconds.

The model is whatever `OPENROUTER_MODEL` names. The client asks for JSON output
and validates the reply either way, so choose a model that follows JSON
instructions reliably. Activities ask `data.clients.llm.get_llm()` for the model and
never import a vendor client, so another provider is one more `LLMInterface`
implementation registered in `data/clients/llm/factory.py`.

### Projects

A project is a folder in `S3_PROJECTS` that a client's reviews are filed
under. `POST /projects` takes a name, an optional description and an optional
email address, and writes the manifest that brings the folder into being — S3
has no directories, so a prefix exists because objects use it:

```text
projects/                               the bucket
└── acme-ndas-b4b731b4/
    ├── project.json                    name, description, email, created_at
    ├── contract-a1b2c3d4.pdf           the documents uploaded into it
    ├── contract-a1b2c3d4.md            their parsed text
    ├── contract-a1b2c3d4.advice.json   and their advice
    ├── reviews/
    │   └── a1b2c3d4.json               task id, workflow id, pdf keys, when
    └── chats/
        ├── a1b2c3d4.json               the questions asked about that review
        └── a1b2c3d4/audio/0-question.wav
```

Everything a project owns is in that one bucket, so a single lifecycle rule
covers it and removing a client is one prefix to delete. The documents of a
review outside a project still go to `S3_PDF_BUCKET`, `S3_PARSED_MDS` and
`S3_LEGAL_ADVICE`, as does the PDF-to-Markdown pipeline, which has no project.
Which bucket to read or write is passed to each activity rather than assumed,
so a worker never has to guess from the shape of a key.

The id is the name's slug plus a short random suffix, so two projects called
"NDAs" cannot share a folder. Each review is its own object rather than a list
inside the manifest, so two submissions at the same moment cannot overwrite
each other's record.

`POST /legal` takes an optional `project_id`: the documents are stored under
that prefix in the projects bucket, their text and advice follow them there,
and the review is recorded against the project.

The bucket is what remembers a project, and that matters beyond tidiness.
Temporal deletes a closed workflow's history when its retention period passes,
after which `GET /legal/{task_id}` reports 404 —
`GET /projects/{project_id}/reviews/{task_id}` still answers, because it reads
the stored advice rather than the workflow. The browser UI falls back to it
automatically for a review it knows the project of.

### The emailed report

A review with an address — the project's, or one given for that review — emails
its report as the last step of the workflow: the totals by severity, then each
document with its decision, summary and risks, each risk quoting the passage it
rests on, with the full advice JSON attached. Every value the model produced is
escaped before it goes in.

`business/activities/send_report.py` sends it, so Temporal retries a mail server that is
briefly unreachable. Two failures are deliberately not the same:

- **no SMTP configured** is reported, not raised. The review succeeded, and
  retrying cannot conjure a mail server.
- **a server that refuses the message** raises, and `StorageRetryPolicy()`
  gives it three attempts.

Either way the review still completes. The advice is in the bucket and the API
serves it; losing a finished review over an email would be absurd.
