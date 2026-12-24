"""The tables, as SQLAlchemy sees them. Alembic owns creating and changing them."""

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, MetaData, Table, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.types import UserDefinedType

metadata = MetaData()


class Vector(UserDefinedType):
    """
    pgvector's column type, with no fixed width.

    The width belongs to the embedding model, and the model can be changed. No
    index is lost by it: every search is limited to one project, a few thousand
    clauses at most, and comparing with all of those exactly is quicker than
    filtering the results of an approximate index, and never misses one.
    """

    cache_ok = True

    def get_col_spec(self, **_) -> str:
        return "vector"

    def bind_processor(self, dialect):
        return lambda value: None if value is None else "[" + ",".join(map(repr, map(float, value))) + "]"


contract_chunks = Table(
    "contract_chunks",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("project_id", Text, nullable=False, index=True),
    Column("pdf_key", Text, nullable=False),
    Column("chunk_index", Integer, nullable=False),
    Column("page", Integer, nullable=False),
    Column("heading", Text, nullable=False, server_default=""),
    Column("content", Text, nullable=False),
    # vectors of two models cannot be compared, so every search names its model
    Column("embedding_model", Text, nullable=False),
    Column("embedding", Vector, nullable=False),
    UniqueConstraint("pdf_key", "embedding_model", "chunk_index", name="uq_contract_chunks_position"),
)

users = Table(
    "users",
    metadata,
    Column("id", Text, primary_key=True),
    # stored in lower case, so one address is one account
    Column("email", Text, nullable=False, unique=True),
    Column("name", Text, nullable=False, server_default=""),
    Column("password_hash", Text, nullable=False),
    Column("is_admin", Boolean, nullable=False, server_default="false"),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

sessions = Table(
    "sessions",
    metadata,
    # a hash of the cookie: reading this table does not let anyone sign in
    Column("token_hash", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

project_owners = Table(
    "project_owners",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.id"), nullable=False, index=True),
)

task_owners = Table(
    "task_owners",
    metadata,
    Column("task_id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.id"), nullable=False),
    # empty for a review that belongs to no project
    Column("project_id", Text, nullable=False, server_default=""),
    Column("pdf_keys", ARRAY(Text), nullable=False),
)
