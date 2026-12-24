"""A run that is stopped continues; it does not start over or mix two models."""

import json
from dataclasses import asdict, dataclass
from types import SimpleNamespace

import pytest

from evaluation.common.progress import read_jsonl, run_saved
from evaluation.common.retry import as_the_product_retries
from evaluation.run import check_same_run
from shared.exceptions.llm import LLMResponseError


@dataclass
class Result:
    name: str
    value: int = 0
    error: str = ""

    def to_dict(self):
        return asdict(self)


async def run(names, work, path, concurrency=2):
    return await run_saved(names, lambda name: name, work, path, lambda r: Result(**r), lambda r: r.name, concurrency)


async def test_a_second_run_does_only_what_is_missing(tmp_path):
    path, asked = tmp_path / "out.jsonl", []

    async def work(name):
        asked.append(name)
        return Result(name, len(name))

    await run(["a", "bb"], work, path)
    results = await run(["a", "bb", "ccc"], work, path)

    assert asked == ["a", "bb", "ccc"]
    assert [result.value for result in results] == [1, 2, 3]


async def test_what_finished_before_a_crash_is_kept(tmp_path):
    path = tmp_path / "out.jsonl"

    async def dies_on_b(name):
        if name == "b":
            raise RuntimeError("the laptop was closed")
        return Result(name)

    with pytest.raises(RuntimeError):
        await run(["a", "b"], dies_on_b, path, concurrency=1)

    assert [record["name"] for record in read_jsonl(path)] == ["a"]


async def test_a_failed_result_is_tried_again_and_a_torn_line_ignored(tmp_path):
    path = tmp_path / "out.jsonl"
    path.write_text(json.dumps(asdict(Result("a", error="timeout"))) + "\n" + '{"name": "b", "va')

    async def work(name):
        return Result(name, 7)

    assert [result.value for result in await run(["a", "b"], work, path)] == [7, 7]
    assert len(read_jsonl(path)) == 2


async def test_an_unusable_reply_is_asked_for_again_and_counted():
    replies = iter([LLMResponseError("not JSON"), "advice"])

    async def call():
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    assert await as_the_product_retries(call, "a contract") == ("advice", 1)


async def test_three_unusable_replies_are_a_failure():
    async def call():
        raise LLMResponseError("not JSON")

    with pytest.raises(LLMResponseError):
        await as_the_product_retries(call, "a contract")


def test_a_run_is_not_continued_with_another_model(tmp_path):
    def settings(model):
        return SimpleNamespace(
            llm_provider="openrouter",
            openrouter_model=model,
            llm_temperature=0.2,
            legal_pages_per_batch=30,
            legal_second_look=True,
            legal_second_look_version=0,
            legal_citation_tries=2,
            legal_citation_look_up=True,
            legal_prompt_version=0,
            nvidia_think=False,
            ollama_think=False,
        )

    check_same_run(tmp_path, settings("one"))
    check_same_run(tmp_path, settings("one"))
    with pytest.raises(SystemExit):
        check_same_run(tmp_path, settings("two"))
