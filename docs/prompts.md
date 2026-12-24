# Prompts and their versions

Each prompt is a file in [`prompts/`](../prompts). One that changes gets a **new file and a higher version**; the old
file stays as it was.

```python
get_prompt(PromptName.LEGAL_ADVICE)             # the newest
get_prompt(PromptName.LEGAL_ADVICE, version=1)  # an older one, to compare or to reproduce a result
```

- `LEGAL_PROMPT_VERSION` picks the review prompt; `0`, the default, is the newest.
- `tests/test_prompts.py` holds a fingerprint of every version, and fails if one is edited.
- The version is in each Langfuse trace, and in the `run.json` of each evaluation run. A run can't be resumed with
  another one.

## What changed

| Prompt | Version | Change |
|---|---|---|
| `legal_advice` | 1 | the first one: "report the risks", with no word on which |
| `legal_advice` | 2 | a checklist of what to look for, one risk per clause, no upper limit, the list **before** the summary |
| `merge_advice` | 1 | the model wrote every risk out again |
| `merge_advice` | 2 | the model writes only the summary; code merges the risks (`utils/merge_risks.py`) |

**Why the list comes first.** With the summary first, about one reply in ten stopped after it. The code read the missing
list as "no risks". Such a reply is now refused and asked for again.

**What the checklist means for the evaluation.** CUAD's risk types are the usual ones in commercial contracts, so the
checklist names most of them, and that is part of why the score rises. It also names what CUAD doesn't mark:
indemnities, warranties, insurance, confidentiality, data protection, payment, disputes and force majeure.

## Changing one

1. Copy the newest file, raise `version`, edit, and register it in `prompts/__init__.py`.
2. Add its fingerprint to `tests/test_prompts.py`.
3. Compare the two on the 50 tuning contracts, never on the held-out ones:

```bash
LEGAL_PROMPT_VERSION=1 uv run python -m evaluation.run --split tuning --no-extraction --no-judge
LEGAL_PROMPT_VERSION=2 uv run python -m evaluation.run --split tuning --no-extraction --no-judge
```

## What was measured

The 50 tuning contracts, 572 risky passages marked by lawyers, `nemotron-3.5-super-vl-120b` as the reviewer.

| Review prompt | Pages per part | Passages some quote matches | Strict count | Risks per contract | Failed reviews |
|---|---|---|---|---|---|
| 1 | 10 | 34.4% | 27.6% | 21 | 2 |
| 2 | 10 | 66.6% | 54.7% | 56 | 0 |

The strict count credits a risk with one passage only, although lawyers often mark one clause under two types. On the
contracts finished so far, 5-page parts find more again, and 5 is the default. **These are the contracts the prompt was
chosen on.** The number to quote is the one on the other 460.
