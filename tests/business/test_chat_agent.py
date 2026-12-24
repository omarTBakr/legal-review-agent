"""The chat that looks things up: its tools, its limits, and what it may claim."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from business import playbook
from business.chat.agent import ANSWER_NOW, LOOK_FIRST, MAX_CALLS_PER_STEP, MAX_STEPS, Answer, pages_named
from business.chat.library import Library
from business.chat.tools import SPECS, Toolbox
from business.documents.batching import split_pages_into_batches
from business.use_cases.projects import create_project
from data.clients.llm.factory import build_llm
from data.clients.llm.interface import LLMInterface
from data.clients.llm.messages import ChatMessage, ToolCall
from data.storage.advice_store import advice_key, markdown_key
from data.storage.projects import list_reviews, record_review
from main import app
from shared.enums.LLMProvider import LLMProvider
from shared.exceptions.llm import LLMRateLimitError, ToolsNotSupportedError

SUPPLY = ["This supply agreement is between Acme and Beta.", "The Customer may terminate on thirty days written notice."]
LEASE = ["This lease is between Acme and Gamma.", "The lease renews automatically each year.", "Rent is due monthly."]


def risk(description, severity="high", page=2, category="termination", quote="on thirty days written notice"):
    return {
        "description": description,
        "severity": severity,
        "location": "clause 2",
        "quote": quote,
        "page": page,
        "confidence": 0.9,
        "category": category,
        "recommended_action": "Negotiate it.",
        "quote_verified": True,
    }


def put(s3, settings, pdf_key, pages, risks):
    advice = {"schema_version": 2, "pdf_key": pdf_key, "summary": f"About {pdf_key}", "key_risks": risks}
    s3.objects[(settings.s3_projects, advice_key(pdf_key))] = json.dumps(advice).encode()
    s3.objects[(settings.s3_projects, markdown_key(pdf_key))] = split_pages_into_batches(pages, 9)[0].markdown.encode()


@pytest.fixture
def project(s3, settings):
    """Two contracts, reviewed separately: a question about one may look at both."""
    made = create_project("Acme", settings)
    supply, lease = f"{made.prefix}supply-agreement-0000000a.pdf", f"{made.prefix}office-lease-0000000b.pdf"
    put(s3, settings, supply, SUPPLY, [risk("Short notice"), risk("Slow payment", "low", 1, "payment", "between Acme")])
    put(s3, settings, lease, LEASE, [risk("Renews by itself", "critical", 2, "renewal", "renews automatically")])
    record_review(made.id, "t1", "w1", [supply], settings)
    record_review(made.id, "t2", "w2", [lease], settings)

    return made


@pytest.fixture
def toolbox(project, settings):
    return Toolbox(Library(project.id, list_reviews(project.id, settings), "t1", settings), settings)


async def use(toolbox, name, **arguments):
    return await toolbox.run(ToolCall("1", name, arguments))


# --- the tools -----------------------------------------------------------


async def test_search_reaches_every_contract_of_the_project(toolbox):
    result = await use(toolbox, "search_contracts", query="what renews automatically")

    assert "renews automatically" in result.text
    assert "[office-lease.pdf, p. 2" in result.text


async def test_search_can_be_kept_to_one_contract(toolbox):
    result = await use(toolbox, "search_contracts", query="agreement notice lease", document="supply-agreement.pdf")

    assert {key.rsplit("/", 1)[-1] for key, _ in result.pages} == {"supply-agreement-0000000a.pdf"}


async def test_a_document_of_another_project_cannot_be_named(toolbox, s3, settings):
    other = create_project("Rival", settings)
    secret = f"{other.prefix}secret-0000000c.pdf"
    put(s3, settings, secret, ["The secret price is 5 dollars."], [])
    record_review(other.id, "t9", "w9", [secret], settings)

    for name in ("secret.pdf", secret):
        assert "5 dollars" not in (await use(toolbox, "read_page", document=name, page=1)).text
    assert "5 dollars" not in (await use(toolbox, "search_contracts", query="secret price")).text


async def test_the_model_cannot_choose_the_project(toolbox):
    """An argument no tool declares is dropped rather than passed on."""
    result = await use(toolbox, "search_contracts", query="renews", project_id="rival-1")

    assert "renews automatically" in result.text


async def test_a_page_is_read_whole_and_a_missing_one_is_explained(toolbox):
    assert "Rent is due" in (await use(toolbox, "read_page", document="office-lease", page=3)).text
    assert "pages 1 to 3" in (await use(toolbox, "read_page", document="office-lease", page=9)).text


async def test_risks_come_worst_first_and_can_be_narrowed(toolbox):
    everything = (await use(toolbox, "list_risks")).text
    assert everything.index("Renews by itself") < everything.index("Short notice") < everything.index("Slow payment")

    serious = (await use(toolbox, "list_risks", minimum_severity="critical")).text
    assert "Renews by itself" in serious and "Short notice" not in serious

    money = await use(toolbox, "list_risks", topic="Money and payment")
    assert "Slow payment" in money.text and money.label == "Listed the “Money and payment” risks: 1"


async def test_the_playbook_says_no_lawyer_checked_it(toolbox):
    result = await use(toolbox, "look_up_playbook", topic="can we get out early")

    assert "Termination for convenience" in result.text
    assert playbook.NOTICE in result.text


def test_every_position_is_complete():
    positions = playbook.positions()

    assert len(positions) >= 25
    assert len({position.title for position in positions}) == len(positions)
    assert all(position.prefer and position.fallback and position.refuse for position in positions)


async def test_one_round_has_nothing_to_compare(toolbox):
    assert "only one round" in (await use(toolbox, "compare_rounds")).text


async def test_two_rounds_are_compared_from_either_side(project, s3, settings):
    second = f"{project.prefix}supply-agreement-0000000d.pdf"
    put(s3, settings, second, SUPPLY, [risk("Short notice", "low")])
    record_review(project.id, "t3", "w3", [second], settings, supersedes="t1")

    for focus in ("t1", "t3"):
        toolbox = Toolbox(Library(project.id, list_reviews(project.id, settings), focus, settings), settings)
        text = (await use(toolbox, "compare_rounds")).text
        assert "better: [low, was high] Short notice" in text
        assert "fixed: [low] Slow payment" in text


async def test_an_earlier_round_is_not_searched_with_the_current_ones(project, s3, settings):
    second = f"{project.prefix}supply-agreement-0000000d.pdf"
    put(s3, settings, second, SUPPLY, [])
    record_review(project.id, "t3", "w3", [second], settings, supersedes="t1")

    names = [document.name for document in Library(project.id, list_reviews(project.id, settings), "t3", settings).documents]
    assert sorted(names) == ["office-lease.pdf", "supply-agreement.pdf"]


async def test_a_bad_call_is_answered_not_raised(toolbox):
    assert "no tool called" in (await toolbox.run(ToolCall("1", "delete_everything", {}))).text
    assert "not a JSON object" in (await toolbox.run(ToolCall("1", "read_page", None))).text
    assert "did not work" in (await use(toolbox, "search_contracts")).text
    assert "did not work" in (await use(toolbox, "list_risks", minimum_severity="scary")).text


# --- the loop ------------------------------------------------------------


class ScriptedLLM(LLMInterface):
    """Plays back turns: a string is text, a (name, arguments) pair is a tool call."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.seen = []

    async def complete(self, prompt, **variables):
        raise AssertionError("the chat should have used converse")

    async def converse(self, messages, tools=(), name="chat"):
        self.seen.append((list(messages), tuple(tools)))
        turn = self.turns.pop(0) if self.turns else ["again", ("list_risks", {})]
        for number, piece in enumerate(turn):
            yield piece if isinstance(piece, str) else ToolCall(f"c{len(self.seen)}-{number}", *piece)


@pytest.fixture
def ask(project, monkeypatch):
    """Asks through the route, and returns the turn, the events and what the model saw."""

    def run(*turns, question="Can we get out early?"):
        model = ScriptedLLM(*turns)
        monkeypatch.setattr("business.use_cases.chat.get_llm", lambda: model)
        response = TestClient(app).post(f"/projects/{project.id}/reviews/t1/chat/stream", json={"question": question})
        events = [
            (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
            for lines in (block.splitlines() for block in response.text.split("\n\n") if block.strip())
        ]
        turn = events[-1][1].get("turn")
        return turn, events, model

    return run


SEARCH = ("search_contracts", {"query": "terminate notice"})


def test_it_looks_things_up_then_answers_with_checked_pages(ask):
    turn, events, model = ask([SEARCH], ["Yes, on thirty days notice (p. 2)."])

    assert turn["answer"] == "Yes, on thirty days notice (p. 2)."
    assert [citation.split("/")[-1] for citation in turn["citations"]] == ["supply-agreement-0000000a.pdf p. 2"]
    assert turn["steps"] == [payload["text"] for name, payload in events if name == "step"]
    assert [name for name, _ in events] == ["status", "step", "delta", "turn"]
    reply = model.seen[1][0][-1]
    assert reply.role == "tool" and "thirty days" in reply.content


def test_a_page_nobody_read_is_flagged(ask):
    turn, _, _ = ask([SEARCH], ["Yes (p. 44)."])

    assert turn["citations"] == []
    assert turn["unread_pages"] == [44]


def test_an_answer_that_looked_nothing_up_is_sent_back_once(ask):
    turn, events, model = ask(["I searched and found nothing."], [SEARCH], ["Yes (p. 2)."])

    assert turn["answer"] == "Yes (p. 2)."
    assert model.seen[1][0][-1].content == LOOK_FIRST


def test_small_talk_needs_no_lookup(ask):
    turn, _, model = ask(["You're welcome."], ["You're welcome."], question="Thanks!")

    assert turn["answer"] == "You're welcome."
    assert len(model.seen) == 2


def test_it_stops_after_the_last_step_and_must_answer(ask):
    steps = [[("read_page", {"document": "office-lease", "page": number})] for number in range(1, MAX_STEPS + 1)]
    turn, _, model = ask(*steps, ["It renews (p. 2)."])

    assert turn["answer"] == "It renews (p. 2)."
    messages, tools = model.seen[-1]
    assert messages[-1].content == ANSWER_NOW and tools == ()
    assert len(model.seen) == MAX_STEPS + 1


def test_an_empty_final_answer_is_an_error_not_a_blank(ask):
    _, events, _ = ask([SEARCH], [], [])

    assert events[-1][0] == "error"


def test_the_same_lookup_is_not_run_twice(ask):
    turn, _, model = ask([SEARCH, SEARCH], ["Yes (p. 2)."])

    assert len(turn["steps"]) == 1
    assert "already have" in model.seen[1][0][-1].content


def test_too_many_calls_at_once_each_get_a_reply(ask):
    many = [("read_page", {"document": "office-lease", "page": number}) for number in range(1, MAX_CALLS_PER_STEP + 3)]
    _, _, model = ask(many, ["Done (p. 1)."])

    messages = model.seen[1][0]
    replies = {message.tool_call_id for message in messages if message.role == "tool"}
    assert replies == {call.id for call in messages[-len(many) - 1].tool_calls}


def test_the_model_is_told_the_documents_and_the_conversation(ask):
    ask([SEARCH], ["Yes (p. 2)."])
    _, _, model = ask([SEARCH], ["Thirty days (p. 2)."], question="How much notice?")

    messages, tools = model.seen[0]
    assert [message.role for message in messages] == ["system", "user", "assistant", "user"]
    assert "supply-agreement.pdf (the review being asked about)" in messages[-1].content
    assert "office-lease.pdf" in messages[-1].content
    assert tools == SPECS


def test_page_numbers_are_read_however_they_are_written():
    assert pages_named("See p. 7, pp. 2 and 9, and pages 3-5. Clause 8 pays 40.") == {2, 3, 4, 5, 7, 9}


def test_a_shared_page_number_goes_to_the_contract_the_sentence_is_about(project, settings):
    library = Library(project.id, list_reviews(project.id, settings), "t1", settings)
    [supply, lease] = [document.pdf_key for document in library.documents]
    answer = Answer("The supply contract ends on notice (p. 2). The lease is monthly (p. 3).", ["x"])
    answer.pages = [(supply, 2), (supply, 3), (lease, 2), (lease, 3)]

    assert answer.citations(library) == [f"{lease} p. 3", f"{supply} p. 2"]


# --- the providers -------------------------------------------------------

TOOL = SPECS[0]
HISTORY = [
    ChatMessage("user", "Can we leave?"),
    ChatMessage("assistant", "", (ToolCall("c1", "search_contracts", {"query": "exit"}),)),
    ChatMessage("tool", "p. 2: thirty days", tool_call_id="c1", tool_name="search_contracts"),
]


def model_for(settings, provider, handler):
    chosen = settings.model_copy(update={"llm_provider": provider.value, "nvidia_api_key": "k"})
    built = build_llm(provider, chosen)
    built._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://llm.example")
    return built


async def test_a_call_streamed_in_pieces_is_put_together(settings):
    pieces = [
        {"content": "Let me look."},
        {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "search_contracts", "arguments": '{"que'}}]},
        {"tool_calls": [{"index": 0, "function": {"arguments": 'ry": "exit"}'}}]},
        {"tool_calls": [{"index": 1, "id": "b", "function": {"name": "list_risks", "arguments": "not json"}}]},
    ]
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        lines = [f"data: {json.dumps({'choices': [{'delta': piece}]})}" for piece in pieces]
        return httpx.Response(200, text="\n\n".join([*lines, "data: [DONE]"]))

    got = [piece async for piece in model_for(settings, LLMProvider.OPENROUTER, handler).converse(HISTORY, [TOOL])]

    assert got == ["Let me look.", ToolCall("a", "search_contracts", {"query": "exit"}), ToolCall("b", "list_risks", None)]
    assert sent["tools"][0]["function"]["name"] == "search_contracts"
    assert json.loads(sent["messages"][1]["tool_calls"][0]["function"]["arguments"]) == {"query": "exit"}
    assert sent["messages"][2] == {"role": "tool", "content": "p. 2: thirty days", "tool_call_id": "c1"}


async def test_ollama_speaks_its_own_dialect(settings):
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        call = {"function": {"name": "search_contracts", "arguments": {"query": "exit"}}}
        lines = [{"message": {"content": "", "tool_calls": [call]}}, {"message": {"content": ""}, "done": True}]
        return httpx.Response(200, text="\n".join(map(json.dumps, lines)))

    [call] = [piece async for piece in model_for(settings, LLMProvider.OLLAMA, handler).converse(HISTORY, [TOOL])]

    assert (call.name, call.arguments) == ("search_contracts", {"query": "exit"}) and call.id
    assert sent["messages"][1]["tool_calls"][0]["function"]["arguments"] == {"query": "exit"}
    assert sent["messages"][2]["tool_name"] == "search_contracts"


@pytest.mark.parametrize(
    ("provider", "status", "body"),
    [
        (LLMProvider.OPENROUTER, 404, "No endpoints found that support tool use"),
        (LLMProvider.NVIDIA, 400, "tools are not supported by this model"),
        (LLMProvider.OLLAMA, 400, "gemma does not support tools"),
    ],
)
async def test_a_model_without_tools_says_so(settings, provider, status, body):
    model = model_for(settings, provider, lambda request: httpx.Response(status, text=body))

    with pytest.raises(ToolsNotSupportedError):
        [piece async for piece in model.converse(HISTORY, [TOOL])]


async def test_throttling_is_not_mistaken_for_a_missing_feature(settings):
    model = model_for(settings, LLMProvider.NVIDIA, lambda request: httpx.Response(429, text="too many tool calls"))

    with pytest.raises(LLMRateLimitError):
        [piece async for piece in model.converse(HISTORY, [TOOL])]


async def test_with_no_database_a_search_still_answers_quickly(toolbox):
    began = time.monotonic()

    assert (await use(toolbox, "search_contracts", query="rent")).pages
    assert time.monotonic() - began < 5
