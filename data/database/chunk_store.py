"""The clauses in PostgreSQL. Every query names a project: there is no way to
ask this module about contracts across projects."""

from dataclasses import dataclass

from sqlalchemy import Engine, bindparam, delete, insert, select
from sqlalchemy.exc import SQLAlchemyError

from business.search.chunking import Chunk
from data.database.engine import get_engine
from data.database.tables import Vector, contract_chunks
from shared.exceptions.retrieval import RetrievalError


@dataclass(frozen=True)
class StoredChunk:
    """A clause as it is searched: what it says and where it is."""

    id: int
    pdf_key: str
    page: int
    heading: str
    text: str
    chunk_index: int = 0

    @property
    def for_search(self) -> str:
        return self.text if not self.heading or self.heading in self.text else f"{self.heading}\n{self.text}"


class ChunkStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def replace(self, project_id: str, pdf_key: str, model: str, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """
        Stores a document's clauses in place of any it had.

        One transaction, so an activity Temporal runs twice leaves one copy and
        a search during it sees the old set or the new one, never half of each.
        """
        rows = [
            {
                "project_id": project_id,
                "pdf_key": pdf_key,
                "chunk_index": chunk.index,
                "page": chunk.page,
                "heading": chunk.heading,
                # PostgreSQL text cannot hold NUL, and a broken PDF can contain one
                "content": chunk.text.replace("\0", ""),
                "embedding_model": model,
                "embedding": vector,
            }
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]

        try:
            with self._engine.begin() as connection:
                connection.execute(delete(contract_chunks).where(contract_chunks.c.pdf_key == pdf_key))
                if rows:
                    connection.execute(insert(contract_chunks), rows)
        except SQLAlchemyError as exc:
            raise RetrievalError(f"could not store the clauses of {pdf_key}: {exc}") from exc

    def indexed(self, project_id: str, model: str) -> set[str]:
        """Which documents of a project are searchable with this model."""
        query = select(contract_chunks.c.pdf_key).where(*self._scope(project_id, model, None)).distinct()

        return set(self._read(query, scalars=True))

    def load(self, project_id: str, model: str, pdf_keys: list[str] | None = None) -> list[StoredChunk]:
        """Every clause in scope, in reading order."""
        columns = contract_chunks.c
        query = (
            select(columns.id, columns.pdf_key, columns.page, columns.heading, columns.content, columns.chunk_index)
            .where(*self._scope(project_id, model, pdf_keys))
            .order_by(columns.pdf_key, columns.chunk_index)
        )

        return [StoredChunk(*row) for row in self._read(query)]

    def nearest(
        self, project_id: str, model: str, vector: list[float], limit: int, pdf_keys: list[str] | None = None
    ) -> list[int]:
        """Clause ids by cosine distance to the question, nearest first."""
        distance = contract_chunks.c.embedding.op("<=>")(bindparam("question", vector, type_=Vector))
        query = (
            select(contract_chunks.c.id)
            .where(*self._scope(project_id, model, pdf_keys))
            .order_by(distance, contract_chunks.c.id)
            .limit(limit)
        )

        return list(self._read(query, scalars=True))

    @staticmethod
    def _scope(project_id: str, model: str, pdf_keys: list[str] | None) -> list:
        conditions = [contract_chunks.c.project_id == project_id, contract_chunks.c.embedding_model == model]
        if pdf_keys is not None:
            conditions.append(contract_chunks.c.pdf_key.in_(pdf_keys))

        return conditions

    def _read(self, query, scalars: bool = False):
        try:
            with self._engine.connect() as connection:
                result = connection.execute(query)
                return result.scalars().all() if scalars else result.all()
        except SQLAlchemyError as exc:
            raise RetrievalError(f"could not search the contracts: {exc}") from exc
