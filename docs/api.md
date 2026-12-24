# API reference

### The same thing as a script

```bash
KEY="$API_KEY"                      # empty if API_KEY is not set
API=http://localhost:8000

# 1. a folder for this client
project=$(curl -s -X POST $API/projects -H "X-API-Key: $KEY" \
  -H 'Content-Type: application/json' \
  -d '{"name":"Northwind","email":"counsel@example.com"}' | jq -r .id)

# 2. the contracts
task=$(curl -s -X POST $API/legal -H "X-API-Key: $KEY" \
  -F files=@services-agreement.pdf -F files=@mutual-nda.pdf \
  -F project_id="$project" | jq -r .task_id)

# 3. follow it; it reports awaiting_human when the model has a question
curl -s $API/legal/$task -H "X-API-Key: $KEY" | jq '{status, documents}'

# 4. answer the question, if it asked one
curl -s -X POST $API/legal/$task/respond -H "X-API-Key: $KEY" \
  -H 'Content-Type: application/json' \
  -d '{"pdf_key":"'"$project"'/services-agreement-a1b2c3d4.pdf",
       "answer":"The client is Northwind; treat them as the customer."}'

# 5. the whole client in one list, criticals only
curl -s "$API/projects/$project/register?minimum=critical" -H "X-API-Key: $KEY" | jq .counts

# 6. the marked-up contract
curl -s -H "X-API-Key: $KEY" \
  "$API/legal/$task/annotated?pdf_key=$project/services-agreement-a1b2c3d4.pdf&project_id=$project" \
  -o services-agreement-reviewed.pdf

# 7. when they send round two, upload it with --form supersedes="$task", then
curl -s "$API/projects/$project/compare?base=$task&against=$round2" -H "X-API-Key: $KEY" | jq .totals
```

## API

### `GET /health`

```json
{ "status": "ok" }
```

### `POST /process`

Accepts `multipart/form-data` with a single field named `file` containing a
`.pdf`. Stores the PDF, starts the workflow and returns **202 straight away** —
it does not wait for the pipeline to finish.

```bash
curl -F "file=@report.pdf" http://127.0.0.1:8000/process
```

```json
{
  "status": "processing",
  "task_id": "a1b2c3d4",
  "workflow_id": "process-pdf-a1b2c3d4",
  "pdf_bucket": "temporalpdfs",
  "pdf_key": "report-a1b2c3d4.pdf",
  "md_key": "report-a1b2c3d4.md"
}
```

Add `?wait=true` to hold the request open until the pipeline finishes and get
the full result in one call (HTTP 200). Convenient for small documents; a large
PDF will outlast most proxy timeouts.

### `GET /process/{task_id}`

Reports where a task got to. Temporal holds the state, so nothing is stored
here.

```json
{ "status": "processing", "task_id": "a1b2c3d4", "workflow_id": "process-pdf-a1b2c3d4" }
```

Once finished:

```json
{
  "status": "completed",
  "task_id": "a1b2c3d4",
  "workflow_id": "process-pdf-a1b2c3d4",
  "pdf_bucket": "temporalpdfs",
  "pdf_key": "report-a1b2c3d4.pdf",
  "md_bucket": "parsedmds",
  "md_key": "report-a1b2c3d4.md",
  "local_pdf": "/path/to/legal-review-agent/assets/TEMP_PDF/report-a1b2c3d4.pdf",
  "local_md": "/path/to/legal-review-agent/assets/TEMP_MD/report-a1b2c3d4.md",
  "markdown_characters": 1843
}
```

A task that ended badly reports the terminal state's name: `failed`,
`terminated`, `timed_out` or `canceled`. An unknown id is a 404.

Because the work is durable, a dropped connection costs you the response but
never the run: the `task_id` fetches it afterwards.

### `POST /projects`

Creates a project. `description` and `email` are optional; the email is where
every review in the project sends its report.

```bash
curl -X POST http://127.0.0.1:8000/projects \
  -H "Content-Type: application/json" \
  -d '{"name": "Acme — NDAs", "description": "Standard NDAs", "email": "legal@acme.test"}'
```

```json
{
  "id": "acme-ndas-b4b731b4",
  "name": "Acme — NDAs",
  "description": "Standard NDAs",
  "email": "legal@acme.test",
  "created_at": "2026-09-22T20:41:03+00:00",
  "prefix": "projects/acme-ndas-b4b731b4/"
}
```

A project with no name, or an address that is not one, is a 400.

### `GET /projects`

Every project, newest first: `{"projects": [...], "project_count": 2}`.

### `GET /projects/{project_id}`

One project, plus the reviews filed in it:

```json
{
  "id": "acme-ndas-b4b731b4",
  "name": "Acme — NDAs",
  "prefix": "projects/acme-ndas-b4b731b4/",
  "reviews": [
    {
      "task_id": "a1b2c3d4",
      "workflow_id": "legal-review-a1b2c3d4",
      "pdf_keys": ["projects/acme-ndas-b4b731b4/contract-a1b2c3d4.pdf"],
      "submitted_at": "2026-09-22T20:44:10+00:00",
      "document_count": 1
    }
  ],
  "review_count": 1
}
```

### `GET /projects/{project_id}/reviews/{task_id}`

The same review read from the bucket rather than from Temporal, so it still
answers after the workflow's history is gone. Documents whose advice is not
stored yet are listed under `pending` instead of `documents`.

```json
{
  "task_id": "a1b2c3d4",
  "project_id": "acme-ndas-b4b731b4",
  "workflow_id": "legal-review-a1b2c3d4",
  "submitted_at": "2026-09-22T20:44:10+00:00",
  "documents": [{ "pdf_key": "...", "summary": "...", "key_risks": [] }],
  "document_count": 1,
  "pending": []
}
```

Use `GET /legal/{task_id}` while a review is running: it is the live view, with
progress and pending questions. This one is the durable one.

### `GET /projects/{project_id}/register`

Every risk in the project, worst first — the answer to "what is the worst thing
across this client's contracts" without opening each review.

| Parameter | Meaning |
| --- | --- |
| `minimum` | Drop anything below this severity: `low`, `medium`, `high`, `critical` |
| `include_superseded` | Include rounds a later review replaced (default `false`) |

No model call: the advice is already in the bucket and this is a different way
through it. Superseded rounds are left out by default, or four rounds of one
contract would report the same liability cap four times.

```json
{
  "project_id": "northwind-a1b2c3d4",
  "risk_count": 43,
  "documents": 5,
  "counts": { "critical": 15, "high": 19, "medium": 9, "low": 0 },
  "unverified": 0,
  "superseded_reviews": 0,
  "risks": [
    {
      "task_id": "b860079c",
      "pdf_key": "northwind-a1b2c3d4/services-agreement-b860079c.pdf",
      "description": "Client's liability is unlimited while the Supplier's is capped at 10%.",
      "severity": "critical",
      "location": "Clauses 6.1 and 6.2",
      "page": 2,
      "quote_verified": true
    }
  ]
}
```

### `GET /projects/{project_id}/compare`

What changed between two rounds of the same contract. `base` is the earlier
review's task id, `against` the later one.

Risks are paired on their quotes and each is `fixed`, `new`, `unchanged`,
`worse` or `better`. **No model call** — it is string matching, so it costs
nothing and gives the same answer every time it is asked. A clause reworded past
the matching threshold reads as one risk gone and another arrived, which is the
honest answer: at that point it is not the same sentence.

Documents pair on the filename with the upload suffix stripped, or one-to-one
when each round is a single file, so re-uploading round two under a tidier name
does not read as "everything fixed, everything new". Anything unpaired is
reported rather than counted.

```json
{
  "base": "round1", "against": "round2",
  "totals": { "fixed": 1, "better": 1, "unchanged": 1, "worse": 3, "new": 4,
              "net_severity_change": 10 },
  "unpaired": [], "not_reviewed_yet": [],
  "documents": [ { "document": "...", "base_document": "...", "changes": [ ... ] } ]
}
```

`net_severity_change` is one number for "is this draft better or worse": a fixed
critical is −4 against a new medium at +2. It is a summary and nothing more — a
single new critical outweighs six fixed lows, and should.

### `GET /legal/{task_id}/annotated`

The original PDF with every verified risk highlighted in its severity's colour
and the finding attached as a popup note. Takes `pdf_key`, and `project_id` when
the document lives in a project.

Only verified quotes can be highlighted — an unverified quote is one the evidence
check could not find, so there is nothing to draw a box around. Those risks go on
an appendix page rather than being dropped. The reply carries
`X-Risks-Highlighted` and `X-Risks-Listed-Only` so a caller can tell the
difference between a clean contract and a failed search.

### `POST /legal`

Accepts `multipart/form-data` with one field named `files` per document, each a
`.pdf`, up to `LEGAL_MAX_PDFS` per request. Stores them, starts one review and
returns **202** straight away.

Two optional form fields come with it: `project_id` files the documents in that
project's folder and records the review against it, and `email` overrides the
project's address for this one review.

```bash
curl -F "files=@contract.pdf" -F "files=@nda.pdf" http://127.0.0.1:8000/legal
```

```json
{
  "status": "processing",
  "task_id": "a1b2c3d4",
  "workflow_id": "legal-review-a1b2c3d4",
  "pdf_bucket": "temporalpdfs",
  "pdf_keys": ["contract-a1b2c3d4.pdf", "nda-9f8e7d6c.pdf"],
  "pdf_count": 2,
  "project_id": ""
}
```

Each document gets its own key; the first document's id names the review.

### `GET /legal/{task_id}`

While the review runs, reports each document's state, any question waiting on
a human, and the advice for documents that have already finished:

```json
{
  "status": "awaiting_human",
  "task_id": "a1b2c3d4",
  "workflow_id": "legal-review-a1b2c3d4",
  "documents": {
    "contract-a1b2c3d4.pdf": "completed",
    "nda-9f8e7d6c.pdf": "awaiting_human"
  },
  "pending_questions": [
    { "pdf_key": "nda-9f8e7d6c.pdf", "question": "Which jurisdiction governs this agreement?" }
  ],
  "results": [
    {
      "pdf_key": "contract-a1b2c3d4.pdf",
      "s3_path": "s3://legaladvice/contract-a1b2c3d4.advice.json",
      "summary": "A services agreement for software consulting ...",
      "key_risks": [
        {
          "description": "The supplier's liability is unlimited.",
          "severity": "high",
          "location": "Clause 9",
          "quote": "The Supplier's aggregate liability under this Agreement shall be unlimited.",
          "page": 7,
          "quote_verified": true
        }
      ],
      "review_decision": "auto_approved",
      "needs_attention": false
    }
  ]
}
```

`status` is `awaiting_human` while at least one question is open, otherwise
`processing`. A document's state is `processing`, `awaiting_human`,
`completed` or `failed`. Severities are `low`, `medium`, `high` and `critical`.
Each risk carries the `quote` it rests on and the `page` it is on;
`quote_verified` says whether that quote was found in the document (see
[Legal review](how_it_works.md#legal-review)). `position` is the playbook's
example position on that kind of clause (`title`, `prefer`, `fallback`, `notice`), or
`null`. Each document also has `error` (why it could not be reviewed, else empty),
`unread_pages`, `missing_attachments` and `malformed_risks`. `review_decision` is `auto_approved`, `human_approved` or `unreviewed_timeout`,
and `needs_attention` is true for advice nobody answered in time.

`group` is one of ten fixed headings worked out from `category`, which is the
model's own words (`shared/risk_groups.py`); the UI lists long reviews under them.

Once every document is done, `status` is `completed`, `documents` becomes the
list of advice in the order the documents were submitted, and
`document_count` is added. A review that ended badly reports `failed`,
`terminated`, `timed_out` or `canceled`; an unknown id is a 404. A running
review is read by querying its workflow, which needs the legal worker to
answer, so without one this endpoint returns 503.

### `POST /legal/{task_id}/respond`

Answers the question a document is waiting on, with a JSON body:

```bash
curl -X POST http://127.0.0.1:8000/legal/a1b2c3d4/respond \
  -H "Content-Type: application/json" \
  -d '{"pdf_key": "nda-9f8e7d6c.pdf", "answer": "Delaware law governs it."}'
```

```json
{ "status": "accepted", "task_id": "a1b2c3d4", "pdf_key": "nda-9f8e7d6c.pdf", "workflow_id": "legal-review-a1b2c3d4" }
```

The document is released and its advice is revised with the answer. An answer
for a key that is not part of the review is ignored.

### `POST /projects/{project_id}/reviews/{task_id}/chat`

Asks a question about a finished review. `spoken` records that it arrived as
speech, which is worth knowing when a transcription turns out to have misheard
something.

```bash
curl -X POST http://127.0.0.1:8000/projects/acme-ndas-b4b731b4/reviews/a1b2c3d4/chat \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the liability cap?"}'
```

```json
{
  "task_id": "a1b2c3d4",
  "project_id": "acme-ndas-b4b731b4",
  "turn": {
    "question": "What is the liability cap?",
    "answer": "Liability is capped at twelve months of fees (p. 7).",
    "citations": ["projects/acme-ndas-b4b731b4/contract-a1b2c3d4.pdf p. 7"],
    "asked_at": "2026-09-23T09:12:44+00:00",
    "spoken": false
  },
  "turn_count": 1
}
```

`GET` on the same path returns the whole thread. A review whose advice is not
stored yet answers 409 rather than guessing.

### `POST /voice/transcribe`

`multipart/form-data` with `audio` — 16 kHz mono WAV, which is what the browser
sends — and an optional `language`. Returns `{"text": "...", "audio_key": "..."}`.
503 when the voice service is not running.

Add `project_id`, `task_id` and `turn` and the recording is kept beside that
thread, and `audio_key` says where; without them it is transcribed and dropped.

### `POST /voice/speak`

`{"text", "voice", "language"}` in, `audio/wav` out. `voice` defaults to
`TTS_VOICE`. With `project_id`, `task_id` and `turn`, the audio is kept and
noted on that turn, so playing it again costs nothing.

### `GET /projects/{project_id}/reviews/{task_id}/audio/{turn}/{kind}`

Plays back a stored recording; `kind` is `question` or `answer`. 404 when that
clip was never kept.

### Errors

| Status | Cause |
| --- | --- |
| `400` | An upload is not a `.pdf`, a file is empty, or more than `LEGAL_MAX_PDFS` documents were sent (`ValidationError`) |
| `404` | No task or project with that id |
| `422` | No form field named `file` (`/process`) or `files` (`/legal`), a `/respond` body without `pdf_key` or `answer`, or a PDF that could not be parsed (`ParsingError`) |
| `502` | The object store could not be reached or refused the request (`StorageError`) |
| `409` | A review has no stored advice to answer questions from yet |
| `503` | Temporal is unreachable (`TemporalConnectionError`), a running workflow could not be queried, or the voice service is down (`VoiceUnavailableError`) |
| `500` | The workflow failed, or anything else |

The PDF workflow returns a `ProcessPdfResult` (`shared/schemas/process_pdf_result.py`),
which both `/process` endpoints pass straight through; the legal review returns
a `LegalReviewResult` (`shared/schemas/legal_review.py`). `workflow_id` is what you look
up in the Temporal UI.

### Task ids

Every upload gets a `task_id`, generated once in `build_run_artifacts`. It is
the thread that ties one run together: it names the workflow
(`process-pdf-<task_id>`, or `legal-review-<task_id>` for a review), appears in
the object keys, is carried in every activity's input, and prefixes every log
line the run produces.

That is what makes concurrent runs readable. Two uploads at the same time
interleave in the log, but each stays separable:

```
[task f54f498f] parsing pdf ...
[task e296b2ea] parsing pdf ...
[task f54f498f] uploaded markdown parsedmds/...
[task e296b2ea] uploaded markdown parsedmds/...
```

Grepping one task id gives you that run and nothing else.

## Authentication

There are two ways to protect the API: accounts for people, and a key for scripts. They can be used together.

### Accounts

```bash
uv run alembic upgrade head      # creates the tables
ACCOUNTS_ENABLED=true            # in .env
```

Open the page and create the first account **straight away**: it is the administrator's, and until it exists, anyone who
can reach the page could make it. After that only an administrator adds people, on the account page.

| Endpoint | What it does |
| --- | --- |
| `GET /account/state` | whether people sign in here, and whether the first account is still to be made |
| `POST /account/first` | creates the first account; `409` once there is one |
| `POST /account/sign-in`, `POST /account/sign-out` | opens and ends a session |
| `GET /account/me` | who is signed in |
| `POST /account/password` | changes your password and signs you out everywhere |
| `GET /account/people`, `POST /account/people` | lists and adds people; administrators only |

- **You see only what is yours.** A project belongs to whoever created it, a review to whoever submitted it. Anybody
  else's is a `404`, the same as one that does not exist. An administrator sees everything, including what was made
  before there were accounts.
- **One check covers every route.** `let_in` in `presentation/auth.py` looks at every project, review and document a
  request names, in its path, its query and its body. `tests/presentation/test_accounts.py` walks the API's own schema
  as a stranger and expects `404` from every route.
- **Passwords** are hashed with scrypt. Five wrong ones in a minute, for one address from one place, and the next is
  refused. That count is kept in memory, so each API process has its own.
- **The session** is a random token in an `HttpOnly`, `SameSite=Strict` cookie. The database holds only its hash.
  Behind HTTPS the cookie is also `Secure`; a proxy has to pass on `X-Forwarded-Proto`.
- If the database is down, nobody gets in.

There is no "forgot my password" yet: an administrator cannot reset one from the page.

### The key

One shared secret on an `X-API-Key` header, checked before any route runs. Not a
user model: there is nothing here about who you are, only that you were given
the key — the difference between "anyone who can reach the port owns every
client's contracts" and "you need the secret".

```bash
API_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
curl -H "X-API-Key: $API_KEY" http://localhost:8000/projects
```

- **An empty `API_KEY` leaves every route open**, which is right on a laptop and
  wrong anywhere else. Both the API and the voice service say so at startup, at
  `WARNING`.
- `/health` stays open, so a monitor does not need the secret to see the process
  is alive, and so does the static UI, because the page has to load before it can
  ask for the key.
- The browser keeps it in `sessionStorage` — it goes when the tab does — and a
  `401` raises an inline form rather than a modal dialog.
- The dependency hangs off the routers in `presentation/app.py` rather than off each route,
  so an endpoint added later is covered by having been added at all.
  `tests/presentation/test_auth.py` walks the app's own OpenAPI schema and asserts every
  operation answers `401` without the key.
- The comparison is `hmac.compare_digest`: `==` returns as soon as two bytes
  differ, and how long it took says how much of the key was right.

The voice service checks the same key, because it holds no documents but will
run two models on a GPU for anyone who can reach the port.
