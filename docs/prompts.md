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
| `legal_advice` | 8 | the wording of version 3, with only the sentence numbers and the schema of version 7 |
| `second_look` | 1 | reads the clauses no risk was quoted from |
| `second_look` | 2, 3, 4, 5, 6 | the same changes as `legal_advice` 4, 5, 6, 7 and 8 |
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

**Versions 4 to 8, on the same 50 contracts**

Tuning went on a smaller free model of the same family, `nemotron-3.5-lightning-30b`, and the survivors were tried on
the 120B. "Mostly quoted" counts a passage when most of its words are in some quote. The same prompt run twice gave
strict counts 3.8 points apart and "mostly quoted" 4.4 points apart, so smaller differences are chance.

| Small model, 48 contracts | Strict | Mostly quoted | Quotes verified | Risks per contract | Kept? |
|---|---|---|---|---|---|
| 3, first run | 55.0% | 72.1% | 93.8% | 49 | |
| 3, second run | 51.2% | 67.7% | 95.5% | 48 | |
| 4 | 54.8% | 67.9% | 95.9% | 48 | no: it invented consequences |
| 4, with the citation agent | 55.8% | 64.5% | 97.5% | 47 | no: it cut long quotes short |
| 5 | 55.6% | 67.4% | 96.3% | 45 | no: no gain |
| 6 | | | | | stopped after 11 contracts, for 7 |
| 7, first run | 60.2% | 86.5% | 99.7% | 69 | tried on the 120B |
| 7, second run | 61.5% | 84.3% | 99.6% | 69 | |

| 120B, 50 contracts | Strict | Mostly quoted | Quotes verified | Risks per contract | Useful findings | Too severe |
|---|---|---|---|---|---|---|
| 2 | 61.5% | 83.7% | 94.4% | 64 | | |
| 3, with the second look | 63.8% | 90.2% | 95.3% | 72 | 64% ± 8 | 16% |
| 7 | 69.2% | 96.9% | 99.8% | 88 | 49% ± 8 | 21% |
| **8** | 62.8% | 96.5% | 99.9% | 75 | **72% ± 7** | 25% |

Version 7 found the most and was still dropped. It reported routine steps ("send a list of programmes") as risks, so half
of what a client would read was not worth reading. Version 8 keeps what made its quotes reliable and goes back to the
wording before it. That fix was made after the five planned rounds, on the same 50 contracts, and before any held-out
contract was read with it. "Useful" is the judge model's opinion of 150 random findings from each version.

**The result, on the 460 contracts nothing was chosen on (6,500 passages)**

| | Found | Strict | Mostly quoted | Quotes verified | Risks per contract | Failed reviews |
|---|---|---|---|---|---|---|
| Prompt 1, 30 pages, merged by the model | 22.6% | 17.4% | | 87.6% | 12 | 5 |
| Prompt 2, 5 pages, merged by code | 65.9% | 55.4% | 78.5% | 94.9% | 68 | 0 |
| **Prompt 8, with the second look and sentence numbers** | **70.3%** | **60.0%** | **96.1%** | **99.9%** | 82 | 0 |

Prompt 8 was run once on all 510 contracts, after the code and prompts were frozen. "Found" needs a quote that closely
matches the passage, so a quote that is much longer fails it. "Mostly quoted" needs 60% of the passage inside a quote
and forgives length; prompt 8 quotes 59 words on average against 50, which helps the second and hurts the first.

| Found | All 510 (7,072 passages) | 460 held out | 50 used for tuning |
|---|---|---|---|
| Prompt 2 | 66.6% | 65.9% | 74.5% |
| Prompt 8 | 70.5% | 70.3% | 72.7% |

**Are the findings right?** The judge read every finding that matches a marked passage, in both versions.

| 460 held-out contracts | Prompt 2 | Prompt 8 |
|---|---|---|
| Findings read | 3,720 | 4,182 |
| **Passed** | **89.3%** | **83.7%** |
| Correct | 0.96 | 0.93 |
| Complete | 0.92 | 0.88 |
| Quote is the right length | 0.74 | 0.62 |
| Explanation says more than the clause | 0.74 | 0.75 |

**The pass rate went down.** Prompt 8 finds more passages, but its quotes are longer: they take whole sentences, often
with extra text around the words that matter, and the judge marks that down. On all 510 contracts it passes 83.8% of
4,563 findings, against 89.2% of 4,085. One finding couldn't be graded because the call failed.

**Are the other findings worth reading?** Nine in ten match no marked passage. A random 400 of them from the held-out
contracts, for each version (399 for prompt 2):

| Severity given | The quote supports it: prompt 2 | Prompt 8 | A client would want it: prompt 2 | Prompt 8 |
|---|---|---|---|---|
| high | 88% | 88% | 84% | 84% |
| medium | 83% | 92% | 69% | 75% |
| low | 89% | 93% | 34% | 28% |
| all | 86% ± 3 | 92% ± 3 | 62% ± 5 | 62% ± 5 |

The judge called 25% of prompt 8's too severe, against 27%. It accepted none of the 50 fakes mixed in, either time. The
72% in the tuning table came from 150 findings on the tuning contracts; the larger held-out sample gives 62%.

**What this doesn't show**

- That a lawyer agrees. The two checks above were made by a model, `qwen4-35b`, which is smaller than the reviewer.
- How they are ranked. Prompt 8's critical and high ones alone, 16 per contract, cover 22% of the passages. Many passages
  CUAD marks are ordinary terms, so that isn't an error in itself, but a reader who stops there misses most of them.
  The UI therefore lists a long review under ten topics with a count of each severity, and hides nothing.
