"""Alembic's entry point. The URL comes from DATABASE_URL, like the service's."""

from alembic import context

from data.database.engine import get_engine
from data.database.tables import metadata

with get_engine().connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
