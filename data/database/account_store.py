"""Accounts, sessions, and which project or review belongs to whom. Blocking, like the other stores."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import Connection, Engine, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from data.database.engine import get_engine
from data.database.tables import project_owners, sessions, task_owners, users
from shared.exceptions.account import AccountStoreError
from shared.exceptions.request import ConflictError
from shared.schemas.account import Account

_ACCOUNT = (users.c.id, users.c.email, users.c.name, users.c.is_admin)


class AccountStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        """A transaction. Any database failure becomes one that keeps people out, never one that lets them in."""
        try:
            with self._engine.begin() as connection:
                yield connection
        except IntegrityError:
            raise
        except SQLAlchemyError as exc:
            raise AccountStoreError(f"the accounts database failed: {str(exc).splitlines()[0]}") from exc

    def is_empty(self) -> bool:
        with self._connection() as connection:
            return connection.scalar(select(func.count()).select_from(users)) == 0

    def add(self, account: Account, password_hash: str, created_at: datetime, only_if_first: bool = False) -> None:
        """Stores a new account. `only_if_first` holds even when two people try at the same moment."""
        try:
            with self._connection() as connection:
                if only_if_first:
                    connection.execute(text("LOCK TABLE users IN EXCLUSIVE MODE"))
                    if connection.scalar(select(func.count()).select_from(users)):
                        raise ConflictError("there is an account already: sign in, or ask an administrator for one")
                connection.execute(insert(users).values(**account.to_dict(), password_hash=password_hash, created_at=created_at))
        except IntegrityError as exc:
            raise ConflictError(f"{account.email} has an account already") from exc

    def everyone(self) -> list[Account]:
        with self._connection() as connection:
            return [Account(*row) for row in connection.execute(select(*_ACCOUNT).order_by(users.c.created_at))]

    def with_password(self, email: str) -> tuple[Account, str] | None:
        with self._connection() as connection:
            row = connection.execute(select(*_ACCOUNT, users.c.password_hash).where(users.c.email == email)).first()

        return (Account(*row[:4]), row[4]) if row else None

    def set_password(self, user_id: str, password_hash: str) -> None:
        """Changes it, and signs the account out everywhere."""
        with self._connection() as connection:
            connection.execute(update(users).where(users.c.id == user_id).values(password_hash=password_hash))
            connection.execute(delete(sessions).where(sessions.c.user_id == user_id))

    # --- sessions ---

    def open_session(self, token_hash: str, user_id: str, expires_at: datetime, now: datetime) -> None:
        with self._connection() as connection:
            connection.execute(delete(sessions).where(sessions.c.expires_at <= now))
            connection.execute(insert(sessions).values(token_hash=token_hash, user_id=user_id, expires_at=expires_at))

    def session_account(self, token_hash: str, now: datetime) -> Account | None:
        query = (
            select(*_ACCOUNT)
            .join(sessions, sessions.c.user_id == users.c.id)
            .where(sessions.c.token_hash == token_hash, sessions.c.expires_at > now)
        )
        with self._connection() as connection:
            row = connection.execute(query).first()

        return Account(*row) if row else None

    def close_session(self, token_hash: str) -> None:
        with self._connection() as connection:
            connection.execute(delete(sessions).where(sessions.c.token_hash == token_hash))

    # --- what belongs to whom ---

    def own_project(self, project_id: str, user_id: str) -> None:
        with self._connection() as connection:
            connection.execute(insert(project_owners).values(project_id=project_id, user_id=user_id))

    def own_task(self, task_id: str, user_id: str, project_id: str, pdf_keys: list[str]) -> None:
        """Remembers who submitted a task. A repeated request leaves the first answer in place."""
        row = {"task_id": task_id, "user_id": user_id, "project_id": project_id, "pdf_keys": pdf_keys}
        with self._connection() as connection:
            connection.execute(upsert(task_owners).values(**row).on_conflict_do_nothing())

    def projects_of(self, user_id: str) -> set[str]:
        with self._connection() as connection:
            return set(connection.scalars(select(project_owners.c.project_id).where(project_owners.c.user_id == user_id)))

    def task(self, task_id: str) -> tuple[str, str, list[str]] | None:
        """(user id, project id, document keys) of a task, or None when nobody is recorded for it."""
        query = select(task_owners.c.user_id, task_owners.c.project_id, task_owners.c.pdf_keys)
        with self._connection() as connection:
            row = connection.execute(query.where(task_owners.c.task_id == task_id)).first()

        return (row[0], row[1], list(row[2])) if row else None
