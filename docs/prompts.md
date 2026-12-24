# Prompts and their versions

Each prompt is a file in [`business/prompts/`](../business/prompts). One that changes gets a **new file and a higher version**; the old
file stays as it was.

```python
get_prompt(PromptName.LEGAL_ADVICE)             # the newest
get_prompt(PromptName.LEGAL_ADVICE, version=1)  # an older one, to compare or to reproduce a result
```

- `LEGAL_PROMPT_VERSION` picks the review prompt; `0`, the default, is the newest.
- `tests/business/test_prompts.py` holds a fingerprint of every version, and fails if one is edited.
- The version is in each Langfuse trace, and in the `run.json` of each evaluation run. A run can't be resumed with
  another one.

## What changed

| Prompt | Version | Change |
|---|---|---|
| `legal_advice` | 1 | the first one: "report the risks", with no word on which |
| `legal_advice` | 2 | a checklist of what to look for, one risk per clause, no upper limit, the list **before** the summary |
| `legal_advice` | 3 | version 2, with the definitions a part of a long contract uses but does not contain |
| `legal_advice` | 4 | quote one sentence, never join two; say what a clause costs the client, with two invented examples |
| `legal_advice` | 5 | the sentence left out of a quote is a risk of its own; severity spelled out, because 27% were too severe |
| `legal_advice` | 6 | get the clause right first, and give a consequence only when the clause shows it |
| `legal_advice` | 7 | sentence numbers in place of copied quotes, under a schema |
| `second_look` | 1 | reads the clauses no risk was quoted from |
| `second_look` | 2, 3, 4, 5 | the same changes as `legal_advice` 4, 5, 6 and 7 |
| `citation_reflect` | 1 | shows the model its citations that failed a check and asks for corrections |
| `citation_reflect` | 2 | corrects the quote only, no longer the description |
| `citation_look_up` | 1 | searches the contract for a quote that is not in it |
| `merge_advice` | 1 | the model wrote every risk out again |
| `merge_advice` | 2 | the model writes only the summary; code merges the risks (`business/review/merge_risks.py`) |

**Why the list comes first.** With the summary first, about one reply in ten stopped after it. The code read the missing
list as "no risks". Such a reply is now refused and asked for again.

**What the checklist means for the evaluation.** CUAD's risk types are the usual ones in commercial contracts, so the
checklist names most of them, and that is part of why the score rises. It also names what CUAD doesn't mark:
indemnities, warranties, insurance, confidentiality, data protection, payment, disputes and force majeure.

**Why the model gives numbers and not quotes.** Asked to copy a sentence, a model sometimes rewords it, joins two or
makes one up. Now every sentence of the text has a number, the model answers with numbers, and code copies the words
(`business/review/sentences.py`). It can still point at the wrong sentence, so "verified" means the words are in the
contract, not that they prove the risk.

**What the schema does.** `business/prompts/schemas.py` is sent with the prompt, and NVIDIA and Ollama then let the model
write nothing that breaks it: no risk without a page, no severity outside the list. A hosted model that refuses schemas is
asked for plain JSON instead. Every reply is still checked field by field.

## Changing one

1. Copy the newest file, raise `version`, edit, and register it in `business/prompts/__init__.py`.
2. Add its fingerprint to `tests/business/test_prompts.py`.
3. Compare the two on the 50 tuning contracts, never on the held-out ones:

```bash
LEGAL_PROMPT_VERSION=1 uv run python -m evaluation.run --split tuning --no-extraction --no-judge
LEGAL_PROMPT_VERSION=2 uv run python -m evaluation.run --split tuning --no-extraction --no-judge
```

## What was measured

`nemotron-3.5-super-vl-120b` as the reviewer. "Found" counts every risky passage marked by lawyers that some quote
matches. The strict count credits a risk with one passage only, although lawyers often mark one clause under two types.

**Choosing, on the 50 tuning contracts (572 passages)**

| Review prompt | Pages per part | Found | Strict | Risks per contract | Failed reviews |
|---|---|---|---|---|---|
| 1 | 10 | 34.4% | 27.6% | 21 | 2 |
| 2 | 10 | 66.6% | 54.7% | 56 | 0 |
| 2 | 5 | 74.0% | 59.8% | 66 | 0 |

**The result, on the 460 contracts nothing was chosen on (6,500 passages)**

| | Found | Strict | Risks per contract | Quotes verified | Failed reviews |
|---|---|---|---|---|---|
| Before: prompt 1, 30 pages, merged by the model | 22.6% | 17.4% | 12 | 87.6% | 5 |
| After: prompt 2, 5 pages, merged by code | **65.9%** | **55.4%** | 68 | 94.9% | 0 |

On all 510 contracts (7,072 passages) the new version finds 66.6%, or 55.9% by the strict count.

**Are the findings right?** The judge read the 4,085 findings that match a marked passage and passed 89.2%. Its lowest
marks went to the quotes, usually too long (0.74), and to explanations that only repeat the clause (0.75).

**Are the other findings worth reading?** Nine in ten match no marked passage. Of a random 399 from the held-out
contracts:

| Severity given | The quote supports it | A client would want it |
|---|---|---|
| high | 88% | 84% |
| medium | 83% | 69% |
| low | 89% | 34% |
| all | 86% ± 3 | 62% ± 5 |

The judge called 27% of them too severe and none too mild. It accepted none of the 50 fakes mixed in.

**What this doesn't show**

- That a lawyer agrees. The two checks below were made by a model, `qwen4-35b`, which is smaller than the reviewer.
- How they are ranked. The critical and high ones alone, 13 per contract, cover 24% of the passages. Many passages CUAD
  marks are ordinary terms, so that isn't an error in itself, but a reader who stops there sees no more of them than before.
  The UI therefore lists a long review under ten topics with a count of each severity, and hides nothing.
