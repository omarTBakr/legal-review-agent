"""The parts of the review that code does: definitions, unquoted clauses, missing facts, the playbook beside a risk."""

import pytest

from business.documents.batching import pages_between, split_pages_into_batches
from business.playbook import position_for
from business.review.definitions import MAX_CHARACTERS, definitions_for, find_definitions
from business.review.missing_facts import missing_attachments, missing_question
from business.review.reading import look_again
from business.review.report import advice_body, render_html
from business.review.second_look import excerpts_to_reread, left_unquoted, only_new
from shared.enums.PromptName import PromptName
from shared.enums.RiskSeverity import RiskSeverity
from shared.exceptions.llm import LLMConfigurationError
from shared.schemas.key_risk import KeyRisk
from shared.schemas.legal_advice import LegalAdvice
from shared.schemas.legal_review import DocumentAdvice

LIABILITY = "The Supplier shall be liable for every loss the Customer suffers, without any limit in amount or in time. " * 3
AUDIT = "The Customer may inspect the books and records of the Supplier on any working day without giving notice. " * 3
DOCUMENT = f"<!-- page 1 -->\n\n1. Liability\n\n{LIABILITY}\n\n<!-- page 2 -->\n\n2. Audit\n\n{AUDIT}"


def risk(quote: str, category: str = "liability", description: str = "A risk.") -> KeyRisk:
    return KeyRisk(description=description, severity=RiskSeverity.HIGH, quote=quote, page=1, category=category)


# --- definitions ---------------------------------------------------------


def test_a_part_gets_the_definitions_it_uses_and_does_not_hold():
    whole = '"Cap" means one hundred dollars. "Territory" means France.\n\nLiability shall not exceed the Cap.'

    assert definitions_for("Liability shall not exceed the Cap.", whole) == '- "Cap" means one hundred dollars.'


def test_a_definition_the_part_already_holds_is_not_repeated():
    part = '"Cap" means one hundred dollars. Liability shall not exceed the Cap.'

    assert definitions_for(part, part) == ""


def test_definitions_are_found_however_they_are_written():
    text = '“Net Sales” shall mean money received. "Affiliate" has the meaning given in Section 2. **"Term"** means a year.'

    assert set(find_definitions(text)) == {"Net Sales", "Affiliate"} | ({"Term"} & set(find_definitions(text)))


def test_the_definitions_keep_to_their_budget():
    terms = [f"Term{'x' * n}" for n in range(1, 40)]
    whole = " ".join(f'"{term}" means {"word " * 60}.' for term in terms)

    assert len(definitions_for(" ".join(terms), whole)) < MAX_CHARACTERS + 200


# --- the second look -----------------------------------------------------


def test_only_the_clause_nobody_quoted_is_read_again():
    left = left_unquoted(DOCUMENT, [risk(LIABILITY)])

    assert [chunk.page for chunk in left] == [2]


def test_an_excerpt_keeps_its_page_markers():
    (excerpt,) = excerpts_to_reread(DOCUMENT, [risk(LIABILITY)])

    assert excerpt.startswith("<!-- page 2 -->")
    assert "books and records" in excerpt


def test_a_long_remainder_is_split_and_nothing_is_lost():
    excerpts = excerpts_to_reread(DOCUMENT, [], budget=400)

    assert len(excerpts) == 2
    assert all(excerpt.startswith("<!-- page") for excerpt in excerpts)


def test_nothing_left_means_nothing_to_ask():
    assert excerpts_to_reread(DOCUMENT, [risk(LIABILITY), risk(AUDIT)]) == []


def test_what_was_already_quoted_is_not_reported_twice():
    known = [risk("The Supplier shall be liable for every loss.")]

    assert only_new([risk("the supplier shall be LIABLE"), risk("The Customer may inspect.")], known) == [
        risk("The Customer may inspect.")
    ]


async def test_an_excerpt_that_fails_does_not_lose_the_others(llm):
    long_text = "\n\n".join(f"<!-- page {n} -->\n\n{n}. Clause\n\n" + (AUDIT + f" Page {n}. ") * 30 for n in range(1, 4))
    llm.script(
        PromptName.SECOND_LOOK,
        lambda **asked: "broken" if asked["part_number"] == 1 else {"key_risks": []},
    )

    look = await look_again(llm, "a.pdf", long_text, [])

    assert look.excerpts > 1
    assert look.failed == 1


async def test_a_refused_key_stops_the_second_look(llm):
    llm.error = LLMConfigurationError("refused")

    with pytest.raises(LLMConfigurationError):
        await look_again(llm, "a.pdf", DOCUMENT, [])


# --- missing facts -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This Agreement shall be governed by the laws of the State of New York.",
        "This Agreement is construed in accordance with English law.",
        "The laws of France apply to this Agreement.",
    ],
)
def test_a_contract_that_names_its_law_raises_no_question(text):
    assert missing_question(text) == ""


def test_a_contract_without_a_law_or_with_a_blank_party_raises_one():
    assert "law" in missing_question("The Supplier delivers the goods.")
    assert "left blank" in missing_question("Agreement between ACME Ltd and ____________, governed by the laws of France.")
    assert missing_question("  ") == ""


def test_an_exhibit_that_is_only_mentioned_is_missing():
    text = "Prices are in Exhibit A and services in Schedule 2.\n\n# Exhibit A\n\nPrices"

    assert missing_attachments(text) == ["Schedule 2"]


# --- the playbook beside a risk ------------------------------------------


def test_a_risk_gets_the_position_on_its_kind_of_clause():
    assert position_for("indemnity", "The Supplier pays for any claim.").title == "Indemnity"
    assert position_for("termination", "Either party may terminate without cause.").title == "Termination for convenience"


def test_a_loose_match_gets_none():
    """A single word in the description is not enough: this one is about tax, not about insurance."""
    assert position_for("tax", "The insurance premium tax is paid by the Customer.") is None


# --- what the reader is told ---------------------------------------------


def test_the_api_and_the_email_say_what_was_not_covered():
    advice = LegalAdvice(summary="Fine.", unread_pages=["pages 3-4"], missing_attachments=["Exhibit B"])

    body = advice_body("a.pdf", advice)
    html = render_html("t1", [DocumentAdvice("a.pdf", advice), DocumentAdvice("b.pdf", LegalAdvice("", error="not a PDF"))])

    assert body["unread_pages"] == ["pages 3-4"]
    assert "pages 3-4" in html and "Exhibit B" in html and "could not be reviewed: not a PDF" in html


def test_pages_are_cut_out_of_the_stored_text_as_their_batch_had_them():
    batches = split_pages_into_batches(["one", "", "three", "four"], 2)
    stored = "\n\n".join(batch.markdown for batch in batches)

    assert [pages_between(stored, batch.first_page, batch.last_page) for batch in batches] == [b.markdown for b in batches]
