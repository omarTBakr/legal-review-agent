"""Cutting contracts into clauses, ranking them, and finding them again."""

import os

import httpx
import pytest
from sqlalchemy import create_engine, text

from business.search.chunking import MAX_CHARACTERS, chunk_document, heading_of, split_spans
from business.search.fusion import reciprocal_rank_fusion
from business.search.search import index_document, search_project, take_within
from business.search.words import rank_by_words
from data.clients.embedder import OllamaEmbedder, prefixes
from data.database.chunk_store import ChunkStore, StoredChunk
from data.database.tables import metadata
from shared.exceptions.retrieval import EmbeddingError, RetrievalError

FILLER = " The parties shall act in good faith and keep written records of every notice they send." * 3

CONTRACT = f"""<!-- page 1 -->

1. Definitions. "Fees" means the amounts in Schedule 1.{FILLER}

2. Termination for convenience. The Customer may end this Agreement on thirty days written notice.{FILLER}

<!-- page 2 -->

which must be sent by courier.{FILLER}

3. Liability. The Supplier's total liability is capped at twelve months of Fees.{FILLER}"""


# --- cutting -------------------------------------------------------------


@pytest.mark.parametrize("body", [CONTRACT, "word " * 2000, "x" * 5000, "\n\n\n", "a", "1. A\n2. B\n3. C"])
def test_the_pieces_cover_the_whole_text(body):
    spans = split_spans(body)

    assert "".join(body[start:end] for start, end, _ in spans) == body
    assert all(0 < end - start <= MAX_CHARACTERS for start, end, _ in spans)


def test_an_empty_page_has_no_pieces():
    assert split_spans("") == []


def test_a_clause_is_one_chunk_with_its_title_and_page():
    chunks = chunk_document(CONTRACT)

    [termination] = [chunk for chunk in chunks if "thirty days" in chunk.text]
    assert termination.heading == "2. Termination for convenience"
    assert termination.page == 1
    assert "Definitions" not in termination.text


def test_a_clause_running_over_the_page_keeps_its_title():
    [rest] = [chunk for chunk in chunk_document(CONTRACT) if "by courier" in chunk.text]

    assert (rest.page, rest.heading) == (2, "2. Termination for convenience")
    assert rest.for_embedding.startswith("2. Termination for convenience\n")


def test_chunks_are_numbered_across_pages():
    assert [chunk.index for chunk in chunk_document(CONTRACT)] == list(range(len(chunk_document(CONTRACT))))


def test_a_contents_line_is_not_a_title():
    assert heading_of("Section 9.01 Survival    38") == ""
    assert heading_of("**9.01 Survival.** The obligations survive.") == "9.01 Survival"


# --- ranking -------------------------------------------------------------


def test_words_meet_across_their_endings():
    texts = ["Notices go to Schedule 2.", "This Agreement may be terminated by the Customer."]

    assert rank_by_words(texts, "termination?") == [1]


def test_a_rare_word_outweighs_a_common_one():
    texts = ["supplier supplier supplier", "supplier indemnity", "supplier", "supplier notices"]

    assert rank_by_words(texts, "supplier indemnity")[0] == 1


def test_nothing_to_rank():
    assert rank_by_words([], "liability") == []
    assert rank_by_words(["some text"], "the of and") == []


def test_agreement_between_rankings_wins():
    assert reciprocal_rank_fusion([[1, 2, 3], [4, 2, 5]])[0] == 2
    assert reciprocal_rank_fusion([[7, 8], []]) == [7, 8]


def test_the_budget_holds_but_never_returns_nothing():
    chunks = [StoredChunk(n, "a.pdf", 1, "", "x" * 60) for n in range(3)]

    assert len(take_within(chunks, 130)) == 2
    assert len(take_within(chunks, 10)) == 1
    assert take_within([], 10) == []


# --- the embedding model -------------------------------------------------


def embedder(settings, handler, **changes):
    client = httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(handler))

    return OllamaEmbedder(settings.model_copy(update=changes), client)


def test_questions_and_passages_get_the_model_s_own_prefix(settings):
    sent = []

    def handler(request):
        import json

        body = json.loads(request.content)
        sent.append(body)
        return httpx.Response(200, json={"embeddings": [[1.0, 0.0]] * len(body["input"])})

    model = embedder(settings, handler, embedding_model="embeddinggemma-2:x", embedding_batch_size=2)
    assert len(model.embed_passages(["a", "b", "c"])) == 3
    model.embed_question("q")

    question, passage = prefixes("embeddinggemma-2:x")
    assert [body["input"] for body in sent] == [[passage + "a", passage + "b"], [passage + "c"], [question + "q"]]
    assert prefixes("something-else") == ("", "")


@pytest.mark.parametrize(
    "reply", [httpx.Response(500), httpx.Response(200, text="<html>"), httpx.Response(200, json={"embeddings": []})]
)
def test_an_unusable_reply_is_an_error(settings, reply):
    with pytest.raises(EmbeddingError):
        embedder(settings, lambda request: reply).embed_question("q")


def test_a_shortened_vector_is_a_separate_index(settings):
    full = embedder(settings, lambda request: httpx.Response(500), embedding_model="m", embedding_dimensions=0)
    short = embedder(settings, lambda request: httpx.Response(500), embedding_model="m", embedding_dimensions=256)

    assert (full.index_name, short.index_name) == ("m", "m@256")


# --- PostgreSQL ----------------------------------------------------------


class FakeEmbedder:
    """Two numbers per text: how much it is about ending the contract, and about money."""

    index_name = "fake"

    def __init__(self):
        self.down = False

    def _vector(self, words):
        words = words.lower()
        return [1.0 if "terminat" in words or "get out" in words else 0.1, 1.0 if "liab" in words or "pay" in words else 0.1]

    def embed_passages(self, texts):
        return [self._vector(item) for item in texts]

    def embed_question(self, question):
        if self.down:
            raise EmbeddingError("down")
        return self._vector(question)


@pytest.fixture
def store():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a throwaway pgvector database")

    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        metadata.drop_all(connection)
        metadata.create_all(connection)
    yield ChunkStore(engine)
    engine.dispose()


def test_a_question_finds_a_clause_that_shares_no_word_with_it(store):
    model = FakeEmbedder()
    index_document("acme", "acme/a.pdf", CONTRACT, model, store)

    best = search_project("acme", "can we get out early?", model, store, budget=300)[0]

    assert best.heading == "2. Termination for convenience"
    assert (best.pdf_key, best.page) == ("acme/a.pdf", 1)


def test_another_project_s_contracts_are_never_returned(store):
    model = FakeEmbedder()
    index_document("acme", "acme/a.pdf", CONTRACT, model, store)
    index_document("rival", "rival/b.pdf", CONTRACT, model, store)

    found = search_project("acme", "liability cap", model, store, budget=100_000)

    assert {chunk.pdf_key for chunk in found} == {"acme/a.pdf"}
    # nor when the other project's document is asked for by name
    assert search_project("acme", "liability cap", model, store, 100_000, pdf_keys=["rival/b.pdf"]) == []


def test_indexing_twice_leaves_one_copy(store):
    model = FakeEmbedder()
    count = index_document("acme", "acme/a.pdf", CONTRACT, model, store)
    index_document("acme", "acme/a.pdf", CONTRACT, model, store)

    assert len(store.load("acme", "fake")) == count
    assert store.indexed("acme", "fake") == {"acme/a.pdf"}
    assert store.indexed("acme", "another-model") == set()


def test_words_still_answer_when_the_embedding_model_is_down(store):
    model = FakeEmbedder()
    index_document("acme", "acme/a.pdf", CONTRACT, model, store)
    model.down = True

    assert "capped at twelve months" in search_project("acme", "liability capped", model, store, 300)[0].text


def test_a_document_with_a_nul_character_is_stored(store):
    assert index_document("acme", "acme/a.pdf", "<!-- page 1 -->\n\nBroken\0 text", FakeEmbedder(), store) == 1


def test_no_database_is_one_known_error():
    unreachable = ChunkStore(create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x", connect_args={"connect_timeout": 1}))

    with pytest.raises(RetrievalError):
        unreachable.load("acme", "fake")


def test_the_migration_builds_what_the_code_expects(store, monkeypatch):
    """The tables are written down twice, in tables.py and in the migrations."""
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.config import Config
    from alembic.migration import MigrationContext

    import shared.config

    engine = store._engine
    with engine.begin() as connection:
        metadata.drop_all(connection)
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setattr(shared.config, "_settings_instance", None)

    command.upgrade(Config("alembic.ini"), "head")
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), metadata) == []
    command.downgrade(Config("alembic.ini"), "base")
