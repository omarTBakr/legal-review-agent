# Asking questions, by voice

A finished review in a project has a chat panel: can we get out early, which
contracts renew by themselves, what to negotiate first. The model looks things
up in the project's contracts, answers, and cites the pages it used.

```mermaid
flowchart LR
    reviewer([Reviewer]) -->|"asks"| api["FastAPI API"]
    api -->|"question + tools"| llm["Language model"]
    llm -->|"up to 4 rounds of lookups"| tools["Five read-only tools"]
    tools --> search["Search: meaning + words<br/>(pgvector)"]
    tools --> bucket["Pages, risks, rounds<br/>(bucket)"]
    tools --> playbook["Playbook"]
    tools -->|"what was found"| llm
    llm -->|"answer with pages"| check["Pages checked against<br/>what was read"]
    check --> reviewer
```

**The tools** (`business/chat/tools.py`), all of which only read:

| Tool | What it does |
|---|---|
| `search_contracts` | Finds clauses by meaning and by words, in every current contract of the project |
| `read_page` | One whole page |
| `list_risks` | The risks the reviews found, by topic, severity or document |
| `look_up_playbook` | Our example position on a kind of clause (`business/playbook/positions.toml`, not checked by a lawyer) |
| `compare_rounds` | What changed since the last round of the same contract |

**The limits are in code**, in `business/chat/agent.py`, because a prompt is only a
request:

- At most 4 rounds of lookups and 5 lookups in each; then the tools are taken
  away and the model has to answer.
- The tools are made for one project. Nothing the model writes, and nothing a
  contract tells it to do, can name another.
- An answer that looked nothing up is sent back once. In the first trial the
  model said it had searched every contract and had searched none.
- A cited page that no tool returned is flagged for checking by hand, and an
  answer that cites none says so.

**Search** is in `business/search/`, over the clauses kept by `data/database/chunk_store.py`. A document is prepared for it while its
review runs; one reviewed earlier is prepared the first time somebody searches,
which takes about a minute for a long contract. With no database or no
embedding model the clauses are ranked by words alone.

- **By meaning and by words.** The embedding model and BM25 each rank the clauses, and the two orders are merged
  (`fusion.py`), with meaning counted twice. BM25 runs in Python over the project's clauses, not in Postgres.
- **What the question names exactly comes first** (`exact.py`): a section number such as "Section 8.2", or words in
  quotation marks. Neither ranking is any good at those.
- **A reranker, optional and off by default.** A cross-encoder (`BAAI/bge-reranker-v2-m3`) reads the best 50 clauses of
  each ranking next to the question, and its order is merged with the one by meaning. If it is down or slow, the search
  answers without it.

**Why the reranker is off.** On the 460 held-out contracts it finds far more of the names, parties and dates, and
slightly fewer of the clauses that carry a risk, which are what this chat is asked about:

| Marked passages found in 12,000 characters | Off | On |
|---|---|---|
| All 12,633 | 77.5% | 83.5% |
| The 6,500 in risky categories | **83.5%** | 82.5% |
| The other 6,133: names, parties, dates, governing law... | 71.1% | **84.5%** |

Turn it on with `RERANKER_ENABLED=true` when the questions are mostly of the second kind. The numbers for each kind of
clause are in [the evaluation](../evaluation/README.md#the-search).

**A model that cannot call tools** still answers, the way chat used to work:
`business/search/pages.py` picks the pages of this one review that share the
question's words, and they go into a single prompt.

The documents' text is stored during the review by `split_pages`, which already
has it parsed, so the review pays for it once. A document reviewed before this
existed still answers from its advice, it simply cannot be quoted.

**The thread** lives at `projects/<id>/chats/<task_id>.json`, beside the review
rather than in whichever browser asked, so it survives a reload and outlives
Temporal's retention window. Chat is offered on project reviews only: a review
started outside a project has no durable home to read back from.

**Playback** has play, pause and resume on each answer, and a speed slider
beside the read-aloud toggle, 0.5× to 2×, remembered per browser. The slider
moves what is playing right now, not just the next clip: drag it mid-answer and
the voice speeds up under your hand, with the pitch held so it still sounds
like the same speaker.

**The word being read is highlighted in yellow**, and not by guesswork: Kokoro
reports the start and end of every word it speaks, so the highlight lands on
the word being said and moves off when the voice does — through a pause, a
resume and a change of speed, because it follows the audio's own clock. The
timings are stored beside the recording, so a replay follows along too. An
engine that cannot report them (Qwen3-TTS cannot) simply does not highlight; a
marker drifting a sentence behind the voice would be worse than none.
It is the most effective thing available against a long answer: warm, the model
generates a little faster than realtime, so most of the wait is the length of
the answer itself rather than the synthesis. The numbers are in
[voice/README.md](../voice/README.md#speed).

**Speech** runs in `voice/`, its own uv project with its own image, because
torch and transformers are gigabytes and the API and workers have no use for
them. The browser records, decodes and resamples to 16 kHz mono WAV itself, so
no ffmpeg is needed server-side, and the API proxies both directions so the
browser never talks to the GPU box. With the voice service stopped, typing
still works — the microphone is an input method, not the feature. See
[voice/README.md](../voice/README.md).

**The models** are `Qwen/Qwen3-ASR-0.6B` for listening and
`oddadmix/Kokoro-7M-Distill` for speaking, both Apache 2.0. The voice is a
7.5M-parameter distillation: 31 ms of GPU work for nine seconds of speech,
about 40 MB of VRAM, roughly three hundred times faster than listening to it.
`Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` remains behind `TTS_ENGINE=qwen` for the
nine languages Kokoro does not speak. `VOICE_QUANTIZATION` defaults to `4bit`,
which the recogniser takes (1.2 GB of VRAM instead of 2.5). Three notes
for anyone retracing the choice. Ollama serves language models only and cannot
host either of these. Coqui XTTS v2 — the obvious TTS candidate — is released
under a non-commercial licence by a company that shut down in 2024. And the two
Qwen packages each pin `transformers` to an exact patch, so one of the pins has
to win; `voice/pyproject.toml` says which and why.

**The recordings** are kept beside the thread, at
`<project_id>/chats/<task_id>/audio/<turn>-question.wav` for what was asked and
`<turn>-answer.ogg` for what was said back, in the projects bucket. Answers are
Opus — a tenth the size of the same speech as WAV, 21 KB against 210 KB for a
sentence — which matters because every answer is stored and fetched again to
replay it. Questions stay WAV: the recogniser wants samples, not a codec's idea
of them. Clips stored before this are WAV and still play; the extension on the
key says which. S3 rather than a database or a local file: they are blobs, the
bucket is already where everything durable here lives, a local file dies with
the container, and a database row would only hold a pointer to the bucket
anyway. Playing an answer again reads the stored clip instead of synthesising
it twice. `STORE_AUDIO=false` keeps the transcript and drops the audio — it is
a recording of someone discussing a client's contract, which is worth being
deliberate about.
