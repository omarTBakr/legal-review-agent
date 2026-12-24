"""
Who is asking, and what they may see.

A project belongs to whoever created it, and a review to whoever submitted it.
An administrator sees everything, which includes what was made before there were
accounts. Somebody else's project is "not found", never "not allowed": the
second would confirm that it exists.
"""

import asyncio
import base64
import hashlib
import hmac
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from business.use_cases.projects import validate_email
from data.database.account_store import AccountStore
from shared.config import get_setting
from shared.exceptions.account import NotAllowedError, SignInError, TooManyAttemptsError
from shared.exceptions.request import NotFoundError
from shared.exceptions.validation import ValidationError
from shared.logger import get_logger
from shared.schemas.account import Account

logger = get_logger(__name__)

SHORTEST_PASSWORD = 10
LONGEST_PASSWORD = 200

# scrypt from the standard library, at the cost OWASP asks for: 128 MB and a few
# tenths of a second a try, which is nothing once and hopeless a billion times
_N, _R, _P = 2**17, 8, 1
_MAXMEM = 256 * 1024 * 1024
# two at a time: a flood of sign-ins may be slow, and may not take the machine's memory
_AT_ONCE = threading.BoundedSemaphore(2)

# wrong passwords allowed for one address from one place
MAX_ATTEMPTS = 5
ATTEMPT_WINDOW_SECONDS = 60.0
# past this many addresses the old ones are cleared out
MOST_REMEMBERED = 10_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)

    return f"scrypt${_N}${_R}${_P}${_text(salt)}${_text(_scrypt(password, salt, _N, _R, _P))}"


def password_matches(password: str, stored: str) -> bool:
    """The cost is read from the stored value, so raising it later does not lock anybody out."""
    _, n, r, p, salt, expected = stored.split("$")
    found = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))

    return hmac.compare_digest(found, base64.b64decode(expected))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _AT_ONCE:
        return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=32)


def _text(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


@lru_cache
def _nobody() -> str:
    """Checked when an address has no account, so that takes as long as a wrong password."""
    return hash_password(secrets.token_urlsafe(16))


class Attempts:
    """
    Counts wrong passwords. Kept in memory: a restart forgets them, and each API process counts its own.

    By address and by place together. By address alone, anybody could lock a
    colleague out by typing nonsense.
    """

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._failed: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, key: tuple[str, str]) -> None:
        failed = self._failed.get(key)
        while failed and failed[0] <= self._clock() - ATTEMPT_WINDOW_SECONDS:
            failed.popleft()
        if not failed:
            self._failed.pop(key, None)
        elif len(failed) >= MAX_ATTEMPTS:
            raise TooManyAttemptsError("too many wrong passwords: wait a minute and try again")

    def failed(self, key: tuple[str, str]) -> None:
        now = self._clock()
        if len(self._failed) >= MOST_REMEMBERED:
            self._failed = defaultdict(
                deque, {old: tries for old, tries in self._failed.items() if tries[-1] > now - ATTEMPT_WINDOW_SECONDS}
            )
        self._failed[key].append(now)

    def forget(self, key: tuple[str, str]) -> None:
        self._failed.pop(key, None)


attempts = Attempts()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _checked(email: str, password: str) -> str:
    email = validate_email(email or "").lower()
    if not email:
        raise ValidationError("an account needs an email address")
    _check_password(password)

    return email


def _check_password(password: str) -> None:
    if not SHORTEST_PASSWORD <= len(password or "") <= LONGEST_PASSWORD:
        raise ValidationError(f"a password is {SHORTEST_PASSWORD} to {LONGEST_PASSWORD} characters")


async def nobody_yet() -> bool:
    return await asyncio.to_thread(lambda: AccountStore().is_empty())


async def create_account(email: str, password: str, name: str = "", first: bool = False, is_admin: bool = False) -> Account:
    """A new account. The first one is the administrator, and can only be made while there is none."""
    account = Account(uuid.uuid4().hex, _checked(email, password), (name or "").strip()[:120], first or is_admin)

    def store() -> None:
        AccountStore().add(account, hash_password(password), datetime.now(UTC), only_if_first=first)

    await asyncio.to_thread(store)
    logger.info("created account %s%s", account.id, " (administrator)" if account.is_admin else "")

    return account


async def sign_in(email: str, password: str, place: str = "") -> tuple[Account, str]:
    """The account and the token its browser keeps. Says only that it failed, never why."""
    email = (email or "").strip().lower()
    key = (email, place)
    attempts.check(key)
    # counted before the slow part, or a hundred tries at once all get through
    attempts.failed(key)

    def check() -> Account | None:
        found = AccountStore().with_password(email)
        right = password_matches((password or "")[:LONGEST_PASSWORD], found[1] if found else _nobody())
        return found[0] if found and right else None

    account = await asyncio.to_thread(check)
    if account is None:
        raise SignInError("wrong email or password")

    attempts.forget(key)
    token, now = secrets.token_urlsafe(32), datetime.now(UTC)
    expires = now + timedelta(days=get_setting().session_days)
    await asyncio.to_thread(lambda: AccountStore().open_session(_digest(token), account.id, expires, now))

    return account, token


async def signed_in(token: str) -> Account:
    """Whose session this is, or SignInError."""
    account = (
        await asyncio.to_thread(lambda: AccountStore().session_account(_digest(token), datetime.now(UTC))) if token else None
    )
    if account is None:
        raise SignInError("sign in first")

    return account


async def sign_out(token: str) -> None:
    if token:
        await asyncio.to_thread(lambda: AccountStore().close_session(_digest(token)))


async def change_password(account: Account, current: str, new: str, place: str = "") -> None:
    """Needs the current one, so an unlocked laptop is not enough. Signs the account out everywhere."""
    _check_password(new)
    await sign_in(account.email, current, place)
    await asyncio.to_thread(lambda: AccountStore().set_password(account.id, hash_password(new)))


async def everyone(account: Account) -> list[Account]:
    require_admin(account)

    return await asyncio.to_thread(lambda: AccountStore().everyone())


def require_admin(account: Account) -> None:
    if not account.is_admin:
        raise NotAllowedError("only an administrator can do this")


async def visible_projects(account: Account | None) -> set[str] | None:
    """The ids of the projects this account may see; None means all of them."""
    if account is None or account.is_admin:
        return None

    return await asyncio.to_thread(lambda: AccountStore().projects_of(account.id))


async def remember_project(account: Account | None, project_id: str) -> None:
    if account is not None and account.id:
        await asyncio.to_thread(lambda: AccountStore().own_project(project_id, account.id))


async def remember_task(account: Account | None, task_id: str, project_id: str, pdf_keys: list[str]) -> None:
    if account is not None and account.id:
        await asyncio.to_thread(lambda: AccountStore().own_task(task_id, account.id, project_id, pdf_keys))


async def check_access(account: Account, project_ids: set[str], task_ids: set[str], pdf_keys: set[str]) -> None:
    """
    Raises NotFoundError unless everything a request names belongs to this account.

    A document key counts too: outside a project it is read from a shared
    bucket, so it has to be one that was submitted with the review it is asked
    for with.
    """
    if account.is_admin or not (project_ids or task_ids or pdf_keys):
        return

    store = AccountStore()
    projects = await asyncio.to_thread(store.projects_of, account.id)
    if strangers := project_ids - projects:
        raise NotFoundError(f"no project {sorted(strangers)[0]}")

    submitted: set[str] = set()
    for task_id in task_ids:
        task = await asyncio.to_thread(store.task, task_id)
        if task is None or (task[0] != account.id and task[1] not in projects):
            raise NotFoundError(f"no task {task_id}")
        submitted.update(task[2])

    if strange := pdf_keys - submitted:
        raise NotFoundError(f"no document {sorted(strange)[0]}")
