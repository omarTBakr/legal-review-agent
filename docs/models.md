# Models and providers

## Choosing a provider

`LLM_PROVIDER` picks where the reviewer runs. All three speak the same
interface, so nothing above `interfaces/llm/` knows the difference:

| Provider | Where it runs | What it costs |
| --- | --- | --- |
| `openrouter` | hosted, many vendors behind one key | per token, and it reserves credit per request in flight |
| `nvidia` | hosted, `integrate.api.nvidia.com` | free tier, no per-call billing |
| `ollama` | this machine | nothing, and it is slower |

OpenRouter and NVIDIA share `OpenAICompatibleLLM`, because they speak the same
protocol. The only difference worth encoding is that OpenRouter has a 402 for
credits and NVIDIA does not, so its advice is not inherited where it would be
wrong.

**Not every hosted model can do this job.** `z-ai/glm-5.3` returns a 504 from
NVIDIA's own gateway on a single 4,400-character batch — the smallest real one
there is — because it reasons at length before answering. Time a candidate on
one batch before pointing a sweep at it.

## Running on a local model

`LLM_PROVIDER=ollama` points the whole pipeline at a model on this machine. The
per-call cost goes to zero, which mostly matters for the evaluation: a sweep
stops being a budget decision.

```bash
ollama pull gemma4:e4b
LLM_PROVIDER=ollama OLLAMA_MODEL=gemma4:e4b uv run python main.py
```

Two things will otherwise produce a confident and wrong answer:

- **`OLLAMA_CONTEXT_TOKENS` must cover the batch.** Ollama does not use a
  model's full context by default — it truncates to its own much smaller one,
  silently. At `LEGAL_PAGES_PER_BATCH=30` a batch is ~21,000 tokens, so on the
  default the model reads the opening pages and reports no risks in the rest of
  a contract it never saw. On a consumer GPU, lower the batch size instead.
- **`OLLAMA_THINK` is off for a reason.** A reasoning model returns its
  reasoning in a separate field. Measured here, the same one-line answer took
  26.1s with thinking and 0.5s without, and on a long prompt the reasoning
  consumed the whole reply budget and the answer came back empty.

Local models get their own `OLLAMA_TIMEOUT_SECONDS` (900), because
`LLM_TIMEOUT_SECONDS` is tuned for a hosted API and an 8B on a laptop takes
minutes on a long contract.

The evaluation can mix the two: `EVAL_JUDGE_PROVIDER` and
`EVAL_ADJUDICATOR_PROVIDER` set the provider for one layer, so a hosted reviewer
can be graded by a local model for nothing. See
[`evaluation/README.md`](../evaluation/README.md) for what that number is and is not
worth.
