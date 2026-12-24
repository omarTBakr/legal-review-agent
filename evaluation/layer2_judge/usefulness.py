"""
Are the findings CUAD never annotated worth reading?

Nine findings in ten match no annotated passage. That does not make them wrong
(CUAD has no category for indemnities, for one), but recall says nothing about
them, and a review could raise its recall by reporting every sentence. This
draws a random sample from the held-out contracts and asks the judge model two
things: do the quoted words support the finding, and would a client want it.

Some of the sample is a control: a finding paired with another contract's
passage, which a judge that is really reading has to call unsupported.

    python -m evaluation.layer2_judge.usefulness evaluation/results/cuad-...
"""

import argparse
import asyncio
import json
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from data.clients.llm.interface import LLMInterface
from evaluation.common.meter import TokenMeter
from evaluation.common.progress import read_jsonl, run_saved
from evaluation.common.prompts import USEFULNESS_PROMPT
from evaluation.common.retry import with_backoff
from evaluation.config import DATA_DIR, get_eval_settings
from evaluation.cuad.download import ensure_dataset
from evaluation.cuad.loader import load_contracts, load_risk_categories
from evaluation.cuad.sampling import tuning_titles
from shared import tracing
from shared.config import get_setting

SEVERITY_ANSWERS = ("correct", "overstated", "understated")


@dataclass
class UsefulnessVerdict:
    """One finding, and what the judge made of it."""

    document: str
    description: str
    severity: str
    quote: str
    control: bool = False
    supported: bool = False
    useful: bool = False
    severity_was: str = ""
    reason: str = ""
    error: str = ""

    @property
    def key(self) -> tuple:
        return (self.document, self.description, self.quote, self.control)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, record: dict) -> "UsefulnessVerdict":
        return cls(**record)


def draw_sample(records: list[dict], size: int, controls: int, seed: int) -> list[UsefulnessVerdict]:
    """`size` unmatched findings at random, plus `controls` more with a passage from another contract."""
    unmatched = [record for record in records if not record["covered_category"]]
    chosen = random.Random(seed).sample(unmatched, min(size + controls, len(unmatched)))

    def item(record: dict, quote: str, control: bool) -> UsefulnessVerdict:
        return UsefulnessVerdict(record["document"], record["description"], record["severity"], quote, control)

    real, spare = chosen[:size], chosen[size:]
    items = [item(record, record["quote"], False) for record in real]
    for record in spare:
        other = next((one for one in real if one["document"] != record["document"]), None)
        if other:
            items.append(item(record, other["quote"], True))
            # each passage is used for one control only
            real = [one for one in real if one is not other]

    return items


def read_verdict(raw: dict, verdict: UsefulnessVerdict) -> UsefulnessVerdict:
    """Fills a verdict in. An answer that is not a plain true or false is an error, never a guess."""
    if not isinstance(raw.get("supported"), bool) or not isinstance(raw.get("useful"), bool):
        raise ValueError("supported and useful must be true or false")

    verdict.supported, verdict.useful = raw["supported"], raw["useful"]
    severity = str(raw.get("severity_was", "")).strip().lower()
    verdict.severity_was = severity if severity in SEVERITY_ANSWERS else ""
    verdict.reason = str(raw.get("reason", "")).strip()

    return verdict


async def grade(llm: LLMInterface, item: UsefulnessVerdict) -> UsefulnessVerdict:
    try:
        reply = await with_backoff(
            lambda: llm.complete(
                USEFULNESS_PROMPT,
                document=item.document,
                quote=item.quote,
                description=item.description,
                severity=item.severity,
            ),
            what=f"the usefulness check on {item.document}",
        )
        return read_verdict(LLMInterface.parse_json_object(reply, prompt_name="usefulness"), item)
    except Exception as exc:
        item.error = f"{type(exc).__name__}: {exc}"
        return item


def share(count: int, total: int) -> dict:
    """A proportion with the margin a sample of this size carries (95%)."""
    rate = count / total if total else 0.0
    return {
        "count": count,
        "of": total,
        "rate": round(rate, 4),
        "margin": round(1.96 * math.sqrt(rate * (1 - rate) / total), 4) if total else 0.0,
    }


def summarize(verdicts: list[UsefulnessVerdict]) -> dict:
    graded = [verdict for verdict in verdicts if not verdict.error]
    real = [verdict for verdict in graded if not verdict.control]
    controls = [verdict for verdict in graded if verdict.control]

    def scores(group: list[UsefulnessVerdict]) -> dict:
        return {
            "supported": share(sum(verdict.supported for verdict in group), len(group)),
            "useful": share(sum(verdict.supported and verdict.useful for verdict in group), len(group)),
        }

    return {
        "errors": len(verdicts) - len(graded),
        **scores(real),
        "by_severity": {
            severity: scores([verdict for verdict in real if verdict.severity == severity])
            for severity in ("critical", "high", "medium", "low")
        },
        "severity_was": dict(Counter(verdict.severity_was or "unclear" for verdict in real)),
        "controls_wrongly_supported": share(sum(verdict.supported for verdict in controls), len(controls)),
    }


async def main_async(arguments) -> dict:
    settings, eval_settings = get_setting(), get_eval_settings()
    tuning = tuning_titles(load_contracts(ensure_dataset(DATA_DIR)), load_risk_categories())
    records = [record for record in read_jsonl(arguments.run / "risks.jsonl") if record["document"] not in tuning]
    items = draw_sample(records, arguments.size, arguments.controls, eval_settings.sample_seed)

    llm = TokenMeter().llm(
        settings,
        model=eval_settings.judge_model,
        temperature=eval_settings.judge_temperature,
        max_tokens=eval_settings.judge_max_tokens,
        provider=eval_settings.judge_provider,
    )

    async def one(item: UsefulnessVerdict) -> UsefulnessVerdict:
        with tracing.step(
            "usefulness", arguments.run.name, own_trace=True, trace_name="evaluation: usefulness", document=item.document
        ):
            return await grade(llm, item)

    try:
        verdicts = await run_saved(
            items,
            lambda item: item.key,
            one,
            arguments.run / "usefulness.jsonl",
            UsefulnessVerdict.from_dict,
            lambda verdict: verdict.key,
            arguments.concurrency or eval_settings.request_concurrency,
        )
    finally:
        await llm.aclose()

    report = {"judge_model": eval_settings.judge_model, "split": "held-out", **summarize(verdicts)}
    (arguments.run / "usefulness.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    tracing.flush()

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Grade a random sample of the findings CUAD does not annotate.")
    parser.add_argument("run", type=Path, help="a results directory with risks.jsonl")
    parser.add_argument("--size", type=int, default=400)
    parser.add_argument("--controls", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=0)
    print(json.dumps(asyncio.run(main_async(parser.parse_args())), indent=2))


if __name__ == "__main__":
    main()
