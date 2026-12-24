<p align="center">
  <img src="images/logo/icon.svg" alt="Legal Review Agent icon: a contract with eyes, a highlighted clause and a check" width="128" height="128">
</p>

<h1 align="center">Legal Review Agent</h1>

<p align="center">
  Contract risk review with a human in the loop
</p>

<p align="center">
  <i>My final project from a project-based internship at D-HUB.</i>
</p>

Upload contracts and get the legal risks in each one, worst first, with the passage each risk rests on. Plain code
checks every quote against the document, and when the model needs a fact only you know, the review pauses and asks.

## Demo

[![A project is created, two contracts are reviewed, a question is answered by voice, the risks are read, and a revised draft is compared with round one](images/walkthrough.gif)](https://omartbakr.github.io/demos/legal-review-agent.mp4)

**▶ [Watch it with sound](https://omartbakr.github.io/demos/legal-review-agent.mp4)** (3 minutes). A real review on a real Temporal server; only the
waits for the model are fast-forwarded. [What it shows, step by step](docs/demo.md).

## What it does

- **Reviews several PDFs at once.** Each gets a summary and its key risks with severity, clause and page.
- **Checks the model.** A quote that isn't in the document is flagged as unverified everywhere it appears.
- **Asks a person.** The question is answered by typing or by voice, and the review continues from there.
- **Answers questions** about a finished review, typed or spoken, with the pages it read.
- **Compares rounds.** Upload the revised draft to see what was fixed, what is new and what got worse.
- **Hands over.** A marked-up PDF, a risk register per client, JSON, or an emailed report.
- **Survives restarts.** Every review is a Temporal workflow, so a crash continues where it stopped.
- **Traces every model call** in Langfuse, without the contract text unless you ask for it.

## Results

Measured on [CUAD](https://www.atticusprojectai.org/cuad), 510 real commercial contracts in which lawyers marked the
risky passages. These are the 460 that no prompt or setting was chosen on, reviewed by `nemotron-3.5-super-vl-120b`:

| 460 held-out contracts, 6,500 passages | |
|---|---|
| Risky passages found: a quote closely matches what the lawyers marked | **70.3%** |
| Risky passages with at least 60% of their text quoted | **96.1%** |
| Quotes that are really in the contract | **99.9%** |
| Reviews that failed | 0 |

It lists about 82 risks per contract, most of them ordinary terms rated low or medium. How this was measured, every
prompt that was tried and what the numbers don't show: [docs/prompts.md](docs/prompts.md).

## How it works

```mermaid
flowchart TD
    start(["Upload PDFs<br/>browser UI or POST /legal"]) --> intake["API checks each file<br/>is a PDF and within the size limit"]
    intake --> store[("Object storage<br/>PDFs stored by key")]
    intake --> run["Start LegalReviewWorkflow on Temporal<br/>answer 202 with a task id"]

    subgraph review["Legal review worker, one run per document"]
        direction TB
        split["Download the PDF and split it into pages"] --> batch["Analyse each batch of pages<br/>the model returns risks, each with a quote"]
        batch --> verify["Check every quote against the page text"]
        verify --> merge["Merge the batches into one review<br/>summary and risks, worst first"]
        merge --> need{"Does the model need a fact<br/>only the client knows?"}
        need -- "yes" --> ask["Pause and ask the human<br/>question shown in the UI"]
        ask --> answer["Answer by typing or by voice<br/>sent as a Temporal signal"]
        answer --> revise["Revise the review<br/>with the answer"]
        need -- "no" --> save
        revise --> save["Store the advice as JSON"]
        ask -. "no answer in time" .-> unreviewed["Keep the draft and flag it unreviewed"] --> save
    end

    run --> split
    save --> advice[("Advice stored per document")]
    save --> mail["Email the report<br/>if an address was given"]

    advice --> read["Read the results<br/>risks by severity, each quoting its passage"]
    read --> export["Take the JSON<br/>or the PDF marked up with the quotes"]
    read --> project["Project views<br/>risk register, and compare a revised round two"]
    read --> chat["Chat about the risks"]

    chat --> q{"Typed or spoken?"}
    q -- "typed" --> ctx
    q -- "spoken" --> asr["Speech to text"] --> ctx
    ctx["Answer from the stored advice<br/>and the document pages"] --> reply["Reply with the pages it read"]
    reply --> tts["Read the answer aloud<br/>each word highlighted as it is said"]
```

Built with **Temporal**, **FastAPI**, S3-compatible storage, and models from **OpenRouter**, **NVIDIA** or a local
**Ollama**. The code is three tiers, `presentation`, `business` and `data`, over a `shared` base, and a test keeps imports
pointing down. Every stage with real data sizes: [docs/architecture.md](docs/architecture.md).

## Quick start

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), the [Temporal CLI](https://docs.temporal.io/cli), four S3-compatible buckets, and a model:
an API key, or Ollama.

```bash
git clone https://github.com/omarTBakr/legal-review-agent.git && cd legal-review-agent
uv sync
cp .env.example .env                            # storage keys, buckets and the model

temporal server start-dev                       # 1. Temporal
uv run python -m business.workers.legal_advice_worker    # 2. the review worker
uv run main.py                                  # 3. API and web app on http://localhost:8000
```

`worker.py` adds the PDF to Markdown pipeline and `uv run --directory voice main.py` the voice service; both are optional.
Every setting, and the Docker setup: [docs/setup.md](docs/setup.md).

## Documentation

| | |
|---|---|
| [Architecture](docs/architecture.md) | stages, the complete workflow, the three tiers and where to change what |
| [Diagrams](software_engineering/README.md) | user stories, use cases, sequence and class diagrams |
| [How it works](docs/how_it_works.md) | parsing, review, projects, the emailed report |
| [Questions and voice](docs/voice_and_chat.md) | chat about a review, speech in and out |
| [Setup and running](docs/setup.md) | requirements, every environment variable, ports |
| [API reference](docs/api.md) | every endpoint, authentication, a full script |
| [Models](docs/models.md) | choosing a provider, running locally |
| [Temporal](docs/temporal.md) | activities, workers, Docker, scratch space |
| [Tracing](docs/observability.md) | Langfuse: what is recorded and what is not |
| [Tests and evaluation](docs/tests_and_evaluation.md) | test suite, [evaluation on CUAD](evaluation/README.md), code quality |

## Limits

- It finds risks for a lawyer to judge. It isn't legal advice.
- A checked quote proves the passage exists, not that the risk is right.
- It rates some risks more severe than they are, and three in ten passages marked by lawyers have no closely matching quote.
- Its quotes tend to be longer than needed. A judge model passed 84% of the findings that match a marked passage; an
  earlier version, which found fewer, passed 89%.
- Accounts are off until you set `ACCOUNTS_ENABLED=true`. A project has one owner; it cannot be shared with a colleague yet.

## License

Released under the [MIT License](LICENSE).
