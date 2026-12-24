# Demo

One real project, end to end: file two contracts under a project, follow the
workflow on Temporal, answer the model's questions (one of them by voice), read
the risks, take the JSON and the marked-up PDF, ask about what was found, then
file a revised draft as round two and see what changed.

![The Legal Review Agent end to end: a project is created, two contracts are reviewed, the model's questions are answered by voice and by typing, the risks are read and exported, questions are asked by typing and by voice, a revised draft is reviewed as round two and compared, and the workflow is inspected in Temporal](../images/walkthrough.gif)

The GIF is silent. [The video](https://omartbakr.github.io/demos/legal-review-agent.mp4) (also in [`images/`](../images/walkthrough.mp4)) is the same recording **with sound**: the spoken answer to the model's question, the spoken chat question, and the agent reading its answer aloud, with each word highlighted as it is said.

It was recorded on an earlier version, before the severity bar, the light/dark button, user accounts and the chat across all contracts. The only edit since is the logo: the current icon replaces the old one in the opening and the top bar.

Nothing here is staged: it is a recording of a real review through the browser
UI (in its dark theme), run by `LegalReviewWorkflow` on a real Temporal server,
with `nvidia/nemotron-3-super-120b-a12b` through NVIDIA's hosted API and the
voice service (Qwen3-ASR to listen, Kokoro to speak) on a laptop GPU. The
microphone is a recorded clip fed to the browser, so the "voice" is synthetic,
but it is transcribed by the real speech-to-text. The two contracts are the
fixtures in [`testingDocs/`](../testingDocs/). Stretches that are only waiting for
the model are fast-forwarded and labelled. In order:

1. **A project** — a name, a description and an address for the emailed report.
2. **A review** — both PDFs at once; each document is its own run, shown with its own progress.
3. **The human in the loop** — the model asks which party the client is; the answer is spoken, transcribed into the box, checked, and sent.
4. **The results** — a summary and the risks worst first, each quoting the passage it rests on; the JSON and the marked-up PDF are downloaded.
5. **Asking** — a typed question and a spoken one, answered from the advice and the pages, with the pages it read.
6. **Round two** — a revised draft filed as a new round of the earlier review, then **compared**: what was fixed, what is new, what got worse.
7. **Temporal** — the same review as a workflow: its timeline, the human-answer signals and every activity in the event history.
