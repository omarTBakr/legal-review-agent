"""Tracing: what is recorded, what is not, and that a review never depends on it."""

import json

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import shared.config
from data.clients.llm import get_llm, reset_llm_cache
from data.clients.llm.ollama import OllamaLLM
from data.clients.llm.traced import TracedLLM
from shared import tracing
from shared.enums.PromptName import PromptName
from shared.schemas.prompt import Prompt

PROMPT = Prompt(name=PromptName.REVIEW_CHAT, system="You read contracts.", user_template="{question}", expects_json=False)
CALL = PromptName.REVIEW_CHAT.value
SECRET = "The Supplier is Northwind."


@pytest.fixture
def spans(settings, monkeypatch):
    """Tracing switched on, with the spans kept in memory instead of sent."""
    from langfuse import Langfuse

    monkeypatch.setenv("LANGFUSE_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(shared.config, "_settings_instance", None)
    exporter = InMemorySpanExporter()
    # a key of its own: the SDK keeps one client per public key
    client = Langfuse(public_key=f"pk-{id(exporter)}", secret_key="sk", base_url="http://127.0.0.1:9", span_exporter=exporter)
    monkeypatch.setattr(tracing, "client", lambda: client)

    def finished() -> dict:
        client.flush()
        return {span.name: span for span in exporter.get_finished_spans()}

    yield finished
    reset_llm_cache()


def _llm(handler) -> TracedLLM:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://ollama")
    return TracedLLM(OllamaLLM(shared.config.get_setting(), http))


def _answer(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"message": {"content": SECRET}, "prompt_eval_count": 120, "eval_count": 9})


def _recorded(span) -> str:
    return str(dict(span.attributes))


def test_off_by_default():
    assert not isinstance(get_llm(), TracedLLM)
    with tracing.step("analyze_batch", "task-1"):
        tracing.score("task-1", "quotes_verified", 1.0)


def test_switched_on_it_wraps_the_configured_model(spans):
    reset_llm_cache()
    assert isinstance(get_llm(), TracedLLM)


async def test_the_steps_of_a_review_share_one_trace(spans):
    llm = _llm(_answer)
    for name in ("analyze_batch", "merge_advice"):
        with tracing.step(name, "task-1"):
            await llm.complete(PROMPT, question="Who?")

    found = spans()
    expected = int(tracing.trace_id("task-1"), 16)
    assert {found[name].context.trace_id for name in ("analyze_batch", "merge_advice", CALL)} == {expected}
    assert tracing.trace_id("task-1") != tracing.trace_id("task-2")


async def test_a_question_is_a_trace_of_its_own_in_the_same_session(spans):
    with tracing.step("question", "task-1", own_trace=True):
        await _llm(_answer).complete(PROMPT, question="Who?")

    question = spans()["question"]
    assert question.context.trace_id != int(tracing.trace_id("task-1"), 16)
    assert "task-1" in question.attributes.values()


async def test_tokens_are_recorded_and_the_contract_is_not(spans):
    await _llm(_answer).complete(PROMPT, question=f"Is this right: {SECRET}")

    recorded = _recorded(spans()[CALL])
    assert "Northwind" not in recorded and "characters, not recorded" in recorded
    assert "120" in recorded


async def test_the_text_is_recorded_when_asked_for(spans, monkeypatch):
    monkeypatch.setattr(shared.config.get_setting(), "langfuse_record_text", True)
    await _llm(_answer).complete(PROMPT, question="Who?")

    assert "Northwind" in _recorded(spans()[CALL])


async def test_a_streamed_answer_arrives_whole_and_is_recorded(spans):
    chunks = [
        {"message": {"content": "North"}},
        {"message": {"content": "wind"}, "done": True, "prompt_eval_count": 5150, "eval_count": 2},
    ]
    llm = _llm(lambda _: httpx.Response(200, text="\n".join(map(json.dumps, chunks))))

    assert [chunk async for chunk in llm.stream(PROMPT, question="Who?")] == ["North", "wind"]
    assert "5150" in _recorded(spans()[CALL])


async def test_a_failed_call_is_recorded_and_still_fails(spans):
    with pytest.raises(Exception, match="500"):
        await _llm(lambda _: httpx.Response(500, text=SECRET)).complete(PROMPT, question="Who?")

    recorded = _recorded(spans()[CALL])
    assert "ERROR" in recorded and "Northwind" not in recorded


def test_switched_on_without_keys_it_stays_off(monkeypatch):
    """Rather than logging a refused request for every model call."""
    monkeypatch.setenv("LANGFUSE_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")
    monkeypatch.setattr(shared.config, "_settings_instance", None)

    assert tracing.enabled() is False
