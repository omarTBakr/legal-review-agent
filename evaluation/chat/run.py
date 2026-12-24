"""
Asks the chat 40 questions about contracts whose answers are known, and grades it.

    uv run python -m evaluation.chat.run                          # search as configured
    RERANKER_ENABLED=true uv run python -m evaluation.chat.run    # the same questions, with the reranker

The agent, its tools and the search are the product's own. Only the bucket is
replaced: the contracts come from CUAD, four to a project. No review is given to
the chat, so every answer has to come from the contracts' text.

Two things are checked in code: did the marked passage reach the model, and does
the answer cite its page. The judge model decides whether the answer is right and
whether it says anything the looked-up text does not.

The contracts are indexed in DATABASE_URL, under project ids that start with
"eval-chat-". Point it at a database that is not the app's.
"""

import argparse
import asyncio
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from business.chat.agent import Answer, answer_with_tools, opening, pages_named
from business.chat.library import Library
from business.chat.tools import Toolbox, ToolResult
from business.documents.batching import iter_batch_pages, split_pages_into_batches
from data.clients.llm.interface import LLMInterface
from data.clients.llm.messages import ToolCall
from evaluation.chat.questions import Question, draw
from evaluation.common.meter import TokenMeter
from evaluation.common.pipeline import paginate
from evaluation.common.progress import run_saved
from evaluation.common.prompts import CHAT_PROMPT
from evaluation.common.retry import with_backoff
from evaluation.config import RESULTS_DIR, get_eval_settings
from evaluation.cuad.download import ensure_dataset
from evaluation.cuad.loader import load_contracts, load_risk_categories
from evaluation.cuad.sampling import tuning_titles
from evaluation.layer2_judge.usefulness import share
from shared.config import Settings, get_setting
from shared.schemas.project import ProjectReview

# as much of what was looked up as the judge is shown
JUDGE_CHARACTERS = 60000


@dataclass
class ChatVerdict:
    """One question, the answer it got, and how that did."""

    document: str
    category: str
    question: str
    has_answer: bool
    answer: str = ""
    steps: list[str] = field(default_factory=list)
    # was a marked passage in what the tools returned, and is its page cited?
    found: bool = False
    cited: bool = False
    unread_pages: list[int] = field(default_factory=list)
    correct: bool = False
    supported: bool = False
    reason: str = ""
    error: str = ""

    @property
    def key(self) -> tuple:
        return (self.document, self.category)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, record: dict) -> "ChatVerdict":
        return cls(**record)


class CuadLibrary(Library):
    """A project's documents, read from CUAD in place of the bucket."""

    def __init__(self, project: str, texts: dict[str, str], focus: str, settings: Settings) -> None:
        self._texts = {f"{project}/{title}.pdf": text for title, text in texts.items()}
        reviews = [ProjectReview(key, key, [key]) for key in self._texts]
        super().__init__(project, reviews, f"{project}/{focus}.pdf", settings)

    def _read(self, kind: str, pdf_key: str, read):
        return self._texts.get(pdf_key) if kind == "text" else None


class RecordingToolbox(Toolbox):
    """The product's tools, keeping what they returned so it can be graded."""

    def __init__(self, library: Library, settings: Settings) -> None:
        super().__init__(library, settings)
        self.returned: list[str] = []

    async def run(self, call: ToolCall) -> ToolResult:
        result = await super().run(call)
        self.returned.append(result.text)

        return result


def squash(text: str) -> str:
    """The words alone: spacing differs between CUAD's text and the clauses cut from it."""
    return " ".join(re.findall(r"\w+", text.lower()))


def holds(passage: str, text: str) -> bool:
    """Whether at least half of a passage, in runs of eight words, is in an already squashed text."""
    words = squash(passage).split()
    runs = [" ".join(words[start : start + 8]) for start in range(0, len(words), 8)]

    return bool(runs) and 2 * sum(run in text for run in runs) >= len(runs)


def pages_of(passage: str, text: str) -> set[int]:
    """The pages a passage is on; none when a page break cuts it in two."""
    return {number for number, page in iter_batch_pages(text) if holds(passage, squash(page))}


def read_verdict(raw: dict, verdict: ChatVerdict) -> ChatVerdict:
    """Fills a verdict in. An answer that is not a plain true or false is an error, never a guess."""
    if not isinstance(raw.get("correct"), bool) or not isinstance(raw.get("supported"), bool):
        raise ValueError("correct and supported must be true or false")

    verdict.correct, verdict.supported = raw["correct"], raw["supported"]
    verdict.reason = str(raw.get("reason", "")).strip()

    return verdict


async def ask(llm: LLMInterface, judge: LLMInterface, item: Question, texts: dict[str, str], settings: Settings) -> ChatVerdict:
    question = f'In "{item.document}", {item.text}'
    verdict = ChatVerdict(item.document, item.category, question, bool(item.passages))
    library = CuadLibrary(item.project, texts, item.document, settings)

    async def converse() -> tuple[Answer, RecordingToolbox]:
        toolbox, answer = RecordingToolbox(library, settings), Answer()
        async for _ in answer_with_tools(llm, toolbox, opening(library, [], question), answer, item.project):
            pass
        return answer, toolbox

    try:
        answer, toolbox = await with_backoff(converse, what=f"the question on {item.document}")
        looked_up = "\n\n".join(toolbox.returned)
        verdict.answer, verdict.steps, verdict.unread_pages = answer.text, answer.steps, answer.unread_pages()
        verdict.found = any(holds(passage, squash(looked_up)) for passage in item.passages)
        on = set().union(*(pages_of(passage, texts[item.document]) for passage in item.passages))
        verdict.cited = bool(on & pages_named(answer.text))

        reply = await with_backoff(
            lambda: judge.complete(
                CHAT_PROMPT,
                question=question,
                marked="\n---\n".join(item.passages) or "(nothing: the lawyers found no such clause in this contract)",
                looked_up=looked_up[:JUDGE_CHARACTERS],
                answer=answer.text,
            ),
            what=f"the verdict on {item.document}",
        )
        return read_verdict(LLMInterface.parse_json_object(reply, prompt_name="chat"), verdict)
    except Exception as exc:
        verdict.error = f"{type(exc).__name__}: {exc}"
        return verdict


def summarize(verdicts: list[ChatVerdict]) -> dict:
    graded = [verdict for verdict in verdicts if not verdict.error]
    present = [verdict for verdict in graded if verdict.has_answer]
    absent = [verdict for verdict in graded if not verdict.has_answer]

    return {
        "questions": len(verdicts),
        "errors": len(verdicts) - len(graded),
        "correct": share(sum(verdict.correct for verdict in graded), len(graded)),
        "supported": share(sum(verdict.supported for verdict in graded), len(graded)),
        "with_an_answer": {
            "correct": share(sum(verdict.correct for verdict in present), len(present)),
            "passage_found": share(sum(verdict.found for verdict in present), len(present)),
            "page_cited": share(sum(verdict.cited for verdict in present), len(present)),
        },
        "without_an_answer": {"correct": share(sum(verdict.correct for verdict in absent), len(absent))},
        "cites_a_page_it_never_read": sum(bool(verdict.unread_pages) for verdict in graded),
        "lookups": round(sum(len(verdict.steps) for verdict in graded) / max(1, len(graded)), 2),
    }


async def main_async(arguments) -> dict:
    settings, eval_settings = get_setting(), get_eval_settings()
    contracts, categories = load_contracts(ensure_dataset()), load_risk_categories()
    tuning = tuning_titles(contracts, categories)
    held_out = [contract for contract in contracts if contract.title not in tuning]
    questions = draw(held_out, arguments.present, arguments.absent, arguments.per_project, eval_settings.sample_seed)

    text_of = {contract.title: contract.text for contract in held_out}
    projects: dict[str, dict[str, str]] = {}
    for item in questions:
        pages = paginate(text_of[item.document], eval_settings.page_characters)
        projects.setdefault(item.project, {})[item.document] = split_pages_into_batches(pages, len(pages))[0].markdown

    meter = TokenMeter()
    llm = meter.llm(settings)
    judge = meter.llm(
        settings,
        model=eval_settings.judge_model,
        temperature=eval_settings.judge_temperature,
        max_tokens=eval_settings.judge_max_tokens,
        provider=eval_settings.judge_provider,
    )

    try:
        verdicts = await run_saved(
            questions,
            lambda item: (item.document, item.category),
            lambda item: ask(llm, judge, item, projects[item.project], settings),
            arguments.run / "chat.jsonl",
            ChatVerdict.from_dict,
            lambda verdict: verdict.key,
            arguments.concurrency or eval_settings.request_concurrency,
        )
    finally:
        await llm.aclose()
        await judge.aclose()

    report = {
        "suite": "chat",
        "reviewer_provider": settings.llm_provider,
        "judge_model": eval_settings.judge_model,
        "reranker": settings.reranker_enabled,
        "split": "held-out",
        **summarize(verdicts),
        "usage": {model: usage.to_dict() for model, usage in meter.usage.items()},
    }
    (arguments.run / "scorecard.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("run", nargs="?", type=Path, help="a results folder to continue; a new one by default")
    parser.add_argument("--present", type=int, default=30, help="questions the contract answers")
    parser.add_argument("--absent", type=int, default=10, help="questions about a clause the contract does not have")
    parser.add_argument("--per-project", type=int, default=4)
    parser.add_argument("--concurrency", type=int, default=0)
    arguments = parser.parse_args()
    arguments.run = arguments.run or Path(RESULTS_DIR) / f"chat-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"

    print(json.dumps(asyncio.run(main_async(arguments)), indent=2))
    print(f"saved to {arguments.run}")


if __name__ == "__main__":
    main()
