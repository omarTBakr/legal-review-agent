"""The clauses of every contract, with their vectors."""

import sqlalchemy as sa
from alembic import op

from data.database.tables import Vector

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "contract_chunks",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("project_id", sa.Text, nullable=False),
        sa.Column("pdf_key", sa.Text, nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("heading", sa.Text, nullable=False, server_default=""),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("embedding_model", sa.Text, nullable=False),
        sa.Column("embedding", Vector, nullable=False),
        sa.UniqueConstraint("pdf_key", "embedding_model", "chunk_index", name="uq_contract_chunks_position"),
    )
    op.create_index("ix_contract_chunks_project_id", "contract_chunks", ["project_id"])


def downgrade() -> None:
    op.drop_table("contract_chunks")
