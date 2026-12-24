import json

import httpx
import pytest

from business.search.exact import MOST, named_exactly
from business.search.search import search_project
from data.clients.reranker import MAX_CHARACTERS, Reranker
from data.database.chunk_store import StoredChunk
from shared.exceptions.retrieval import RerankError

CLAUSES = [
    "Fees are paid monthly.",
    "Liability is capped at the fees paid.",
    "The roof is painted green.",
    "Either party may leave.",
]


class Store:
    """The four clauses, nearest first as listed."""

    def load(self, project_id, index_name, pdf_keys=None):
        return [StoredChunk(number, "a.pdf", 1, "", text, number) for number, text in enumerate(CLAUSES)]

    def nearest(self, project_id, index_name, vector, limit, pdf_keys=None):
        return [0, 1, 2, 3]


class Embedder:
    index_name = "fake"

    def embed_question(self, question):
        return [1.0]


def reranker(settings, handler):
    return Reranker(settings, httpx.Client(base_url="http://rerank", transport=httpx.MockTransport(handler)))


def scoring(wanted):
    def handler(request):
        texts = json.loads(request.content)["documents"]
        # out of order on purpose: the index is what counts
        found = [{"index": index, "relevance_score": 9.0 if wanted in text else -9.0} for index, text in enumerate(texts)]
        return httpx.Response(200, json={"results": found[::-1]})

    return handler


def order(model=None, question="can we get out?"):
    return [chunk.text for chunk in search_project("p", question, Embedder(), Store(), 10_000, reranker=model)]


def test_the_reranker_lifts_the_best_clause_and_loses_none(settings):
    """A vote, not a verdict: last by meaning and first here is second overall."""
    found = order(reranker(settings, scoring("may leave")))

    assert order().index(CLAUSES[3]) == 3
    assert found.index(CLAUSES[3]) == 1
    assert sorted(found) == sorted(CLAUSES)


def slow(request):
    raise httpx.ReadTimeout("slow")


@pytest.mark.parametrize(
    "handler",
    [
        slow,
        lambda request: httpx.Response(503),
        lambda request: httpx.Response(200, text="<html>"),
        lambda request: httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 1.0}]}),
        lambda request: httpx.Response(200, json={"results": None}),
    ],
)
def test_a_reranker_that_is_down_slow_or_wrong_changes_nothing(settings, handler):
    assert order(reranker(settings, handler)) == order()

    with pytest.raises(RerankError):
        reranker(settings, handler).score("q", ["a", "b"])


def test_a_clause_is_cut_to_what_the_model_can_read(settings):
    sent = []

    def handler(request):
        sent.extend(json.loads(request.content)["documents"])
        return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 1.0}]})

    reranker(settings, handler).score("q", ["x" * 20_000])

    assert len(sent[0]) == MAX_CHARACTERS
    assert reranker(settings, handler).score("q", []) == []


TEXTS = [
    "Payment is due as Section 8.2 says.",
    "8.2 Termination. Either party may leave.",
    "8.21 Notices go by post.",
    "**Section 9** Governing law of Ruritania.",
    'The "Effective Date" is 1 May.',
    "18.2 Insurance.",
]


@pytest.mark.parametrize(
    ("question", "found"),
    [
        ("What does Section 8.2 say?", [1, 0]),
        ("explain 8.2", [1, 0]),
        ("what is in clause 9?", [3]),
        ('what is the "effective date"?', [4]),
        ("can we leave within 30 days?", []),
        ("what is section 7?", []),
    ],
)
def test_a_clause_named_in_the_question_is_found(question, found):
    assert named_exactly(TEXTS, question) == found


def test_mentions_do_not_fill_the_answer():
    assert len(named_exactly(["see Section 4.1"] * 50, "Section 4.1?")) == MOST
