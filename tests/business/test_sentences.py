"""Quotes by sentence number: what the reader is shown is always the contract's own words."""

import asyncio

import pytest

from business.prompts import get_prompt
from business.review.evidence import find_quote, verify_risks
from business.review.sentences import MAX_SENTENCES, ask_for_risks, number_sentences
from data.clients.llm.interface import LLMInterface
from shared.enums.PromptName import PromptName
from shared.enums.RiskSeverity import RiskSeverity
from shared.schemas.legal_advice import LegalAdvice

ROOF = "Tenant shall keep the roof in good repair at its own expense, storm damage included."
PAY = "Autoliv, Inc. (the Tenant) shall pay A.M. Best for all of the repairs within ten days."
LAW = "This lease is governed by the laws of Ruritania, and its courts alone decide disputes."
TEXT = f"<!-- page 3 -->\n\n{ROOF} {PAY}\n\n<!-- page 4 -->\n\n{LAW}"


def test_every_sentence_gets_a_number_and_the_page_markers_stay():
    numbered = number_sentences(TEXT)

    assert numbered.text == f"<!-- page 3 -->\n[1] {ROOF}\n[2] {PAY}\n<!-- page 4 -->\n[3] {LAW}"


def test_a_range_is_the_contracts_own_words():
    numbered = number_sentences(TEXT)

    assert numbered.passage(3, 3) == (4, LAW)
    assert numbered.passage(2, 1) == (3, f"{ROOF} {PAY}")


@pytest.mark.parametrize("numbers", [(0, 1), (1, 4), (None, 1), ("two", 2)])
def test_numbers_that_do_not_exist_quote_nothing(numbers):
    assert number_sentences(TEXT).passage(*numbers) is None


def test_a_number_that_is_one_off_is_moved_to_the_sentence_that_was_meant():
    numbered = number_sentences(TEXT)

    assert numbered.passage(2, 2, "The laws of Ruritania govern this lease and its courts decide disputes.") == (4, LAW)
    # nothing near fits clearly better, so the model's own choice stands
    assert numbered.passage(2, 2, "This could become expensive.") == (3, PAY)
    assert numbered.passage(2, 2, "Tenant shall pay for repairs within ten days.") == (3, PAY)


def test_a_number_that_is_far_off_is_corrected_only_when_the_words_are_nearly_there():
    clauses = [
        f"Clause {word} binds the tenant to something that costs it money every single year." for word in ("one", "two", "three")
    ]
    numbered = number_sentences(" ".join([PAY, *clauses, ROOF]))

    assert numbered.passage(1, 2, "Tenant shall keep the roof in good repair, storm damage included") == (0, ROOF)
    assert numbered.passage(1, 1, "The roof needs expert attention quickly, whatever that means") == (0, PAY)


def test_a_lead_in_keeps_its_list():
    lead = "This Agreement may be terminated by Company immediately upon the occurrence of the following events:"
    listed = "(i) if Reseller ceases to do business, or (ii) if Reseller fails to cure a breach within fifteen days."

    _, words = number_sentences(f"{lead} {listed}").passage(1, 1, "Reseller ceases business or fails to cure a breach")

    assert words == f"{lead} {listed}"


def test_a_number_past_the_end_is_looked_up_by_what_it_is_said_to_mean():
    numbered = number_sentences(TEXT)

    assert numbered.passage(9, 9, "The laws of Ruritania govern this lease and its courts decide disputes.") == (4, LAW)
    assert numbered.passage(9, 9, "Interest runs at five percent.") is None


def test_a_page_number_cannot_be_quoted():
    numbered = number_sentences(f"<!-- page 1 -->\n\nPage 16 of 80\n\n<!-- page 2 -->\n\n{ROOF}")

    assert numbered.passage(1, 1) == (2, ROOF)
    assert "Page 16 of 80" in numbered.text


def test_a_range_cannot_be_the_whole_page():
    text = "\n\n".join(
        f"Clause {number} binds the tenant to something that costs it money every single year." for number in range(40)
    )

    _, words = number_sentences(text).passage(1, 40)

    assert words.count("binds") == MAX_SENTENCES


def test_a_heading_belongs_to_its_clause():
    numbered = number_sentences(f"5.3 REPAIRS.\n\n{ROOF}\n\n{LAW}\n\n19")

    assert [numbered.source[start:end] for _, start, end in numbered.sentences] == [f"5.3 REPAIRS.\n\n{ROOF}", f"{LAW}\n\n19"]


def test_a_blank_line_inside_a_sentence_does_not_cut_it():
    text = "The Company may pay no dividend that would trigger the extraordinary dividend\n\nprovisions of the insurance law."

    assert len(number_sentences(text).sentences) == 1


def test_text_without_page_markers_is_page_zero():
    assert number_sentences(LAW).passage(1, 1) == (0, LAW)
    assert number_sentences("").sentences == []


def test_no_word_of_the_text_is_lost():
    text = "<!-- page 1 -->\nA.\n\n1.\n\nFee: ten. No. 5 applies! \n\n  (a) one; (b) two\nEnd"
    numbered = number_sentences(text)
    shown = " ".join(text[start:end] for _, start, end in numbered.sentences)

    assert shown.split() == text.replace("<!-- page 1 -->", "").split()


def test_a_sentence_over_a_page_break_is_found():
    broken = f"<!-- page 3 -->\n\n{ROOF[:40]}\n\n<!-- page 4 -->\n\n{ROOF[40:]}"

    _, words = number_sentences(broken).passage(1, 2)

    assert find_quote(words, broken) == 3


class Pointing(LLMInterface):
    def __init__(self, reply):
        self.reply = reply

    async def complete(self, prompt, **variables):
        raise NotImplementedError

    async def complete_json(self, prompt, **variables):
        self.seen = variables["markdown"]
        return self.reply


def pointing(first, last, description="Tenant must repair the roof."):
    return {
        "first_sentence": first,
        "last_sentence": last,
        "description": description,
        "severity": "medium",
        "confidence": 0.9,
        "category": "repair",
        "recommended_action": "cap it",
    }


def test_the_reply_comes_back_with_quotes_that_are_in_the_contract():
    llm = Pointing(
        {
            "summary": "a lease",
            "key_risks": [
                pointing(1, 1),
                pointing(3, 3, "Ruritania's laws govern."),
                pointing(9, 9, "Interest runs at five percent."),
            ],
        }
    )

    raw = asyncio.run(ask_for_risks(llm, get_prompt(PromptName.LEGAL_ADVICE, 7), TEXT))
    advice = LegalAdvice.from_model(raw)

    assert "[1] Tenant" in llm.seen
    # a number that is no sentence is a risk without a quote, and is counted
    assert advice.malformed_risks == 1
    assert [(risk.page, risk.quote) for risk in advice.key_risks] == [(3, ROOF), (4, LAW)]
    assert all(risk.quote_verified for risk in verify_risks(advice.key_risks, TEXT))


def test_an_older_prompt_still_copies_its_quotes():
    llm = Pointing({"key_risks": [{"quote": ROOF, "page": 3}]})

    raw = asyncio.run(ask_for_risks(llm, get_prompt(PromptName.LEGAL_ADVICE, 6), TEXT))

    assert (llm.seen, raw["key_risks"][0]["quote"]) == (TEXT, ROOF)


@pytest.mark.parametrize("name", [PromptName.LEGAL_ADVICE, PromptName.SECOND_LOOK])
def test_the_schema_asks_for_everything_a_risk_needs(name):
    prompt = get_prompt(name)
    risk = prompt.schema["properties"]["key_risks"]["items"]

    assert set(risk["required"]) >= set(pointing(1, 1))
    assert risk["properties"]["severity"]["enum"] == [severity.value for severity in RiskSeverity]
    assert prompt.cites_by_number
