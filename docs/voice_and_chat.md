# Asking questions, by voice

A finished review in a project has a chat panel: ask what the liability cap is,
whether there is a non-compete, what to negotiate first. The answer comes from
the stored advice plus the pages of the documents that match the question, and
cites the page it used.

```mermaid
flowchart LR
    reviewer([Reviewer]) -->|"speaks"| ui["Browser UI"]
    ui -->|"16 kHz mono WAV"| api["FastAPI API"]
    api -->|"POST /transcribe"| voice["Voice service<br/>:8100"]
    voice -->|"text"| api
    api -->|"advice + matching pages"| llm["OpenRouter"]
    llm -->|"answer"| api
    api -->|"POST /speak"| voice
    voice -->|"WAV"| api
    api -->|"answer + audio"| ui
```

**Which pages.** `utils/retrieval.py` scores every page of every document in
the review against the question by term overlap and takes the best ones within
`CHAT_CONTEXT_CHARACTERS`. It rides on the `<!-- page N -->` markers the
batching already writes, so no index is built, nothing has to be kept in sync
with the bucket, and you can see why a page was chosen.

When nothing matches, the documents themselves are sent instead, from the
beginning, with the budget shared between them so a long contract cannot crowd
out the short one beside it — and the model is told that is what it is reading.
A question worded nothing like the contract ("is this worth signing?") would
otherwise be answered from the summary alone, which is thinner than the
document being asked about. A question that *did* match keeps just its pages,
and the citation stays honest.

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
