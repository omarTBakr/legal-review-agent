"""The chat's grading: which questions are drawn, and what counts as found and cited."""

import asyncio

import pytest

from data.clients.llm.messages import ToolCall
from evaluation.chat.questions import QUESTIONS, draw
from evaluation.chat.run import ChatVerdict, CuadLibrary, RecordingToolbox, holds, pages_of, read_verdict, squash, summarize
from evaluation.cuad.loader import Clause, Contract, load_risk_categories
from shared.config import get_setting

PASSAGE = "Either party may end this Agreement at any time on thirty days written notice to the other party."
TEXT = f"<!-- page 1 -->\n\nThis is the first page.\n\n<!-- page 2 -->\n\n{PASSAGE}"


def contract(number: int, *categories: str) -> Contract:
    return Contract(f"contract-{number}", TEXT, tuple(Clause(name, "", (PASSAGE,), (0,)) for name in categories))


def test_every_risky_category_has_a_question():
    assert set(QUESTIONS) == set(load_risk_categories().risky)


def test_questions_are_about_different_contracts_and_know_whether_there_is_an_answer():
    contracts = [contract(number, *QUESTIONS) for number in range(6)] + [contract(number) for number in range(6, 12)]

    questions = draw(contracts, present=4, absent=2, per_project=3, seed=1)

    assert len({item.document for item in questions}) == 6
    assert sorted(bool(item.passages) for item in questions) == [False, False, True, True, True, True]
    assert len({item.project for item in questions}) == 2
    assert questions == draw(contracts, present=4, absent=2, per_project=3, seed=1)


def test_a_passage_counts_as_found_when_half_of_it_is_there():
    assert holds(PASSAGE, squash(f"Before. {PASSAGE.replace(' ', chr(10))} After."))
    assert not holds(PASSAGE, squash("Either party may end this Agreement."))
    assert not holds("", "anything")


def test_the_page_of_a_passage():
    assert pages_of(PASSAGE, TEXT) == {2}


def test_the_tools_read_the_contract_and_what_they_returned_is_kept():
    settings = get_setting()
    library = CuadLibrary("p", {"one": TEXT, "two": TEXT}, "two", settings)
    toolbox = RecordingToolbox(library, settings)

    asyncio.run(toolbox.run(ToolCall("1", "read_page", {"document": "two.pdf", "page": 2})))

    assert library.documents[0].name == "two.pdf"
    assert PASSAGE in toolbox.returned[0]


def test_a_verdict_that_is_not_true_or_false_is_refused():
    with pytest.raises(ValueError):
        read_verdict({"correct": "yes", "supported": True}, ChatVerdict("a", "b", "q", True))


def test_failed_questions_are_counted_and_left_out_of_the_rates():
    right = ChatVerdict("a", "b", "q", True, found=True, correct=True, supported=True)
    absent = ChatVerdict("c", "b", "q", False)

    report = summarize([right, absent, ChatVerdict("d", "b", "q", True, error="timeout")])

    assert report["errors"] == 1
    assert report["correct"]["rate"] == 0.5
    assert report["with_an_answer"]["passage_found"]["rate"] == 1.0
