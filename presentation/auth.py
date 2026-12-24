"""
Who may use the API, checked before any route runs.

With `ACCOUNTS_ENABLED`, people sign in and a cookie says who they are. `let_in`
then checks every project, review and document a request names, wherever it names
it, so a route cannot forget to. A script still sends `API_KEY`, and sees all.

Without accounts there is one shared key on a header. It says nothing about who
you are, only that you were given the secret.

**An empty `API_KEY` leaves the API open**, which is what you want on a laptop
and is never what you want anywhere else. `warn_if_open` says so at startup,
once, at WARNING, because a deployment that quietly serves an open API is the
failure this module exists to prevent and a silent default would hide it.

The comparison is `hmac.compare_digest`, not `==`. String equality returns as
soon as two bytes differ, and the time it took says how much of the key was
right; a few thousand requests turn that into the key itself.
"""

import hmac

from fastapi import Header, HTTPException, Request, Response

from business.use_cases.accounts import check_access, nobody_yet, signed_in
from presentation.http_errors import http_errors
from shared.api_key import HEADER_NAME
from shared.config import Settings, get_setting
from shared.exceptions.account import AccountError
from shared.logger import get_logger
from shared.schemas.account import SERVICE, Account

logger = get_logger(__name__)

UNAUTHORIZED = 401

COOKIE = "legal_review_session"

# what a request can name that belongs to somebody
OWNED = ("project_id", "task_id", "pdf_key")


def is_open(settings: Settings | None = None) -> bool:
    """Whether the API is serving anyone who asks."""
    settings = settings or get_setting()

    return not settings.api_key and not settings.accounts_enabled


def warn_if_open(settings: Settings | None = None) -> bool:
    """
    Logs, once at startup, when there is no key set. Returns whether it warned.

    Deliberately loud and deliberately not fatal: refusing to start would break
    every local run, and saying nothing is how an open API reaches a network.
    """
    if not is_open(settings):
        return False

    logger.warning(
        "API_KEY is not set: every route is open to anyone who can reach %s. "
        "Set ACCOUNTS_ENABLED or API_KEY in .env before this is reachable from anywhere but this machine.",
        "this port",
    )

    return True


def key_matches(offered: str, expected: str) -> bool:
    """Constant-time comparison of the offered key against the configured one."""
    return hmac.compare_digest(offered.encode("utf-8"), expected.encode("utf-8"))


async def require_api_key(x_api_key: str = Header("", alias=HEADER_NAME)) -> None:
    """
    FastAPI dependency: rejects a request without the right key.

    Attached to each router in `presentation/app.py` rather than to every route, so a route
    added later is covered by having been added at all — the alternative is a
    decorator someone forgets on the one endpoint that uploads documents.

    `/health` and the static UI are mounted outside those routers and stay open:
    a monitor should not need the secret to see the process is alive, and the
    page has to load in order to ask for the key.
    """
    settings = get_setting()

    if is_open(settings):
        return

    if not key_matches(x_api_key or "", settings.api_key):
        # no detail about what was wrong with it; "wrong length" is a hint
        raise HTTPException(status_code=UNAUTHORIZED, detail=f"a valid {HEADER_NAME} header is required")


async def let_in(request: Request, x_api_key: str = Header("", alias=HEADER_NAME)) -> Account | None:
    """
    FastAPI dependency on every router: who is asking, or None when there are no accounts.

    Raises 401 when nobody is signed in, and 404 when the request names a
    project, a review or a document that belongs to somebody else.
    """
    settings = get_setting()
    if not settings.accounts_enabled:
        await require_api_key(x_api_key)
        return None

    if settings.api_key and key_matches(x_api_key or "", settings.api_key):
        return SERVICE

    with http_errors("signing in"):
        account = await signed_in(request.cookies.get(COOKIE, ""))
        named = await _named_in(request)
        await check_access(account, *(named[field] for field in OWNED))

    return account


async def _named_in(request: Request) -> dict[str, set[str]]:
    """
    Every value the request gives for each owned thing: in its path, its query and its body.

    All of them, not the first: a request that names two projects must not get
    one checked and the other served.
    """
    named: dict[str, set[str]] = {field: set() for field in OWNED}

    def note(field: str, value) -> None:
        # empty means "none", and a file is not a name
        if field in named and isinstance(value, str) and value:
            named[field].add(value)

    for field, value in [*request.path_params.items(), *request.query_params.multi_items()]:
        note(field, value)

    # FastAPI has read the body already, so this costs nothing
    if "form" in request.headers.get("content-type", ""):
        for field, value in (await request.form()).multi_items():
            note(field, value)
    elif await request.body():
        try:
            body = await request.json()
        except ValueError:
            body = None
        for field, value in body.items() if isinstance(body, dict) else ():
            note(field, value)

    return named


def own_key(account: Account | None, idempotency_key: str) -> str:
    """Two people may pick the same Idempotency-Key, and must not get each other's review for it."""
    return f"{account.id}:{idempotency_key}" if account and account.id and idempotency_key else idempotency_key


def keep_signed_in(request: Request, response: Response, token: str) -> None:
    """
    Out of reach of scripts, and never sent by another site's page, which is
    what stops that page from acting as whoever is signed in here.
    """
    response.set_cookie(
        COOKIE,
        token,
        max_age=get_setting().session_days * 24 * 3600,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )


async def warn_if_unclaimed() -> None:
    """The first account made is the administrator's, so until there is one, anyone could make it."""
    if not get_setting().accounts_enabled:
        return

    try:
        if await nobody_yet():
            logger.warning("there are no accounts yet: open the page and create yours, it will be the administrator's")
    except AccountError as exc:
        logger.error("accounts are on and their database is not ready (run: alembic upgrade head): %s", exc)
