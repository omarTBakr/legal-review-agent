import asyncio

import pytest

from business.review.citations import cite_well
from business.review.citations.checks import NOT_FOUND, RESTATES, STITCHED, TOO_LONG, problems_of
from business.review.citations.look_up import MAX_STEPS, look_up, run
from business.review.citations.reflect import reflect
from data.clients.llm.interface import LLMInterface
from data.clients.llm.messages import ToolCall
from shared.exceptions.llm import LLMConfigurationError, LLMResponseError
from shared.schemas.key_risk import KeyRisk

ROOF = "Tenant shall keep the roof in good repair at its own expense."
NOTICE = "Either party may end this Agreement on five days written notice."
LAW = "This Agreement is governed by the laws of Ruritania."
PAGE = f"<!-- page 3 -->\n{ROOF} Landlord may inspect the roof yearly. {NOTICE}\n\n<!-- page 4 -->\n{LAW}\n"
WHY = "The client pays for a structural fault that owners normally cover, without any ceiling."


def risk(quote=ROOF, description=WHY, page=3):
    return KeyRisk(
        description=description, severity="high", quote=quote, page=page, category="repair", recommended_action="cap it"
    )


class Scripted(LLMInterface):
    """Answers with what it was given, in order; an exception is raised instead."""

    def __init__(self, replies=(), turns=()):
        self.replies, self.turns = list(replies), list(turns)
        self.asked, self.offered = [], []

    async def complete(self, prompt, **variables):
        raise NotImplementedError

    async def complete_json(self, prompt, **variables):
        self.asked.append(variables)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def converse(self, messages, tools=(), name="chat"):
        self.offered.append(tools)
        for piece in self.turns.pop(0):
            yield piece


def fixing(number=1, note="I paraphrased", **fields):
    return {"reflection": note, "corrections": [{"number": number, **fields}]}


# --- the checks ----------------------------------------------------------


def test_a_good_citation_has_no_problems():
    assert problems_of(risk(), PAGE) == set()


@pytest.mark.parametrize(
    ("quote", "problem"),
    [
        (f"{ROOF} ... {LAW}", STITCHED),
        (f"{ROOF} {LAW}", STITCHED),
        ("Tenant must always look after the building's roof and gutters.", NOT_FOUND),
        (f"{ROOF} ... Tenant must also repaint the building every single year.", NOT_FOUND),
    ],
)
def test_a_quote_that_is_not_one_passage(quote, problem):
    assert problem in problems_of(risk(quote), PAGE)


def test_a_long_quote_of_several_sentences():
    long = " ".join(f"The tenant shall pay charge number {number} without any delay." for number in range(12))

    assert TOO_LONG in problems_of(risk(long), f"<!-- page 1 -->\n{long}")


def test_a_description_that_repeats_the_clause():
    assert problems_of(risk(description="Tenant shall keep the roof in good repair."), PAGE) == {RESTATES}


# --- reflexion -----------------------------------------------------------


def test_nothing_wrong_costs_no_call():
    llm = Scripted()

    kept, done = asyncio.run(cite_well(llm, "a.pdf", PAGE, [risk()]))

    assert (len(kept), done.calls, llm.asked) == (1, 0, [])
    assert kept[0].quote_verified


def test_a_correction_is_checked_and_taken():
    llm = Scripted([fixing(quote=ROOF, description=WHY)])

    (fixed,), done = asyncio.run(reflect(llm, "a.pdf", PAGE, [risk(f"{ROOF} ... {LAW}")], tries=2))

    assert (fixed.quote, fixed.quote_verified, fixed.page) == (ROOF, True, 3)
    assert (done.flagged, done.corrected, done.calls) == (1, 1, 1)


def test_what_it_learned_goes_into_the_next_try():
    llm = Scripted(
        [
            {
                "reflection": "I joined clauses",
                "corrections": [
                    {"number": 1, "quote": ROOF, "description": WHY},
                    {"number": 2, "quote": "Either party may leave at any time whatsoever.", "description": WHY},
                ],
            },
            fixing(2, quote=NOTICE, description=WHY),
        ]
    )
    wrong = [risk(f"{ROOF} ... {LAW}"), risk(f"{NOTICE} ... {LAW}")]

    fixed, done = asyncio.run(reflect(llm, "a.pdf", PAGE, wrong, tries=2))

    assert [item.quote for item in fixed] == [ROOF, NOTICE]
    assert "I joined clauses" in llm.asked[1]["notes"]
    assert '"number": 1' not in llm.asked[1]["findings"]
    assert done.refused == 1


@pytest.mark.parametrize(
    "correction",
    [
        {"quote": LAW, "description": WHY},  # in the contract, and about something else
        {"quote": "Tenant shall keep the roof in very fine shape at own expense.", "description": WHY},
        {"quote": "", "description": ""},
        {},
    ],
)
def test_a_worse_correction_changes_nothing(correction):
    original = risk("Tenant shall always keep the roof in great shape and good repair.")
    llm = Scripted([fixing(**correction)])

    (kept,), done = asyncio.run(reflect(llm, "a.pdf", PAGE, [original], tries=2))

    assert kept == original
    assert (done.corrected, done.calls) == (0, 1)


@pytest.mark.parametrize(
    "reply",
    [{}, {"corrections": "none"}, {"corrections": [None, 3, {"number": 9}, {"number": "x"}]}, LLMResponseError("no JSON")],
)
def test_a_useless_reply_loses_no_risk(reply):
    wrong = [risk(f"{ROOF} ... {LAW}"), risk()]

    kept, _ = asyncio.run(reflect(Scripted([reply]), "a.pdf", PAGE, wrong, tries=2))

    assert [item.quote for item in kept] == [item.quote for item in wrong]


def test_it_stops_after_its_last_try():
    # each try fixes one thing and leaves another, so only the limit ends it
    llm = Scripted([fixing(number, quote=ROOF, description=WHY) for number in (1, 2, 3)])

    _, done = asyncio.run(reflect(llm, "a.pdf", PAGE, [risk(f"{ROOF} ... {LAW}")] * 3, tries=2))

    assert (done.calls, done.corrected, len(llm.replies)) == (2, 2, 1)


def test_a_wrong_key_is_not_swallowed():
    with pytest.raises(LLMConfigurationError):
        asyncio.run(reflect(Scripted([LLMConfigurationError("401")]), "a.pdf", PAGE, [risk(LAW + " ... " + ROOF)], tries=1))


# --- looking it up -------------------------------------------------------

BADLY = risk("Tenant shall always keep the roof in great shape and good repair.")


def test_it_searches_and_the_answer_is_checked():
    llm = Scripted(turns=[[ToolCall("1", "search_text", {"words": "roof repair"})], [f'{{"quote": "{ROOF}"}}']])

    found = asyncio.run(look_up(llm, "a.pdf", PAGE, BADLY))

    assert (found.quote, found.quote_verified) == (ROOF, True)


def test_an_invented_answer_is_refused():
    llm = Scripted(turns=[['{"quote": "Tenant shall keep the roof in perfect shape and good repair."}']])

    assert asyncio.run(look_up(llm, "a.pdf", PAGE, BADLY)) is None


def test_the_tools_are_taken_away_in_the_end():
    call = [ToolCall("1", "read_page", {"page": 3})]
    llm = Scripted(turns=[call] * MAX_STEPS + [['{"quote": ""}']])

    assert asyncio.run(look_up(llm, "a.pdf", PAGE, BADLY)) is None
    assert [bool(tools) for tools in llm.offered] == [True] * MAX_STEPS + [False]


def test_a_model_without_tools_leaves_the_quote_unverified():
    class Plain(Scripted):
        converse = LLMInterface.converse

    assert asyncio.run(look_up(Plain(), "a.pdf", PAGE, BADLY)) is None


def test_the_tools_answer_what_they_are_asked():
    assert ROOF in run(ToolCall("1", "search_text", {"words": "roof repair"}), PAGE)
    assert LAW in run(ToolCall("1", "read_page", {"page": "4"}), PAGE)
    assert run(ToolCall("1", "read_page", {"page": 40}), PAGE) == "There is no such page."
    assert run(ToolCall("1", "delete", None), PAGE).startswith("Not understood")


def test_a_quote_never_found_keeps_its_risk_unverified():
    llm = Scripted([{}], turns=[['{"quote": ""}']])

    kept, _ = asyncio.run(cite_well(llm, "a.pdf", PAGE, [risk(), risk("No indemnity clause appears in pages 1-5.")]))

    assert [item.quote_verified for item in kept] == [True, False]
