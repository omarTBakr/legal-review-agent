from fastapi import APIRouter, Body, Depends, Request, Response

from business.use_cases.accounts import change_password, create_account, everyone, nobody_yet, require_admin, sign_in, sign_out
from presentation.auth import COOKIE, keep_signed_in, let_in
from presentation.http_errors import http_errors
from shared.config import get_setting
from shared.exceptions.account import SignInError
from shared.exceptions.request import NotFoundError
from shared.schemas.account import Account

router = APIRouter(prefix="/account", tags=["account"])

CREATED = 201


def _need_accounts() -> None:
    if not get_setting().accounts_enabled:
        raise NotFoundError("accounts are switched off: set ACCOUNTS_ENABLED=true")


def _place(request: Request) -> str:
    return request.client.host if request.client else ""


@router.get("/state")
async def state() -> dict:
    """Whether people sign in here, and whether the first account is still to be made. Open: the page asks it first."""
    enabled = get_setting().accounts_enabled

    with http_errors("accounts"):
        return {"accounts": enabled, "first": enabled and await nobody_yet()}


@router.post("/first")
async def first(
    request: Request,
    response: Response,
    email: str = Body(..., embed=True),
    password: str = Body(..., embed=True),
    name: str = Body("", embed=True),
) -> dict:
    """Creates the first account, the administrator's, and signs it in. 409 once there is any account."""
    with http_errors("the first account"):
        _need_accounts()
        await create_account(email, password, name, first=True)
        account, token = await sign_in(email, password, _place(request))

    keep_signed_in(request, response, token)
    response.status_code = CREATED
    return account.to_dict()


@router.post("/sign-in")
async def enter(
    request: Request, response: Response, email: str = Body(..., embed=True), password: str = Body(..., embed=True)
) -> dict:
    with http_errors("signing in"):
        _need_accounts()
        account, token = await sign_in(email, password, _place(request))

    keep_signed_in(request, response, token)
    return account.to_dict()


@router.post("/sign-out")
async def leave(request: Request, response: Response) -> dict:
    """Ends the session on the server too, so a copied cookie stops working."""
    with http_errors("signing out"):
        _need_accounts()
        await sign_out(request.cookies.get(COOKIE, ""))

    response.delete_cookie(COOKIE)
    return {"signed_out": True}


@router.get("/me")
async def me(account: Account | None = Depends(let_in)) -> dict:
    with http_errors("your account"):
        _need_accounts()

    return account.to_dict()


@router.post("/password")
async def password(
    request: Request,
    response: Response,
    current: str = Body(..., embed=True),
    new: str = Body(..., embed=True),
    account: Account | None = Depends(let_in),
) -> dict:
    """Changes your own password, and signs you out everywhere, here included."""
    with http_errors("changing a password"):
        _need_accounts()
        if not account.id:
            raise SignInError("an API key has no password")
        await change_password(account, current, new, _place(request))

    response.delete_cookie(COOKIE)
    return {"changed": True}


@router.get("/people")
async def people(account: Account | None = Depends(let_in)) -> dict:
    """Everybody with an account. Administrators only."""
    with http_errors("the accounts"):
        _need_accounts()
        return {"people": [person.to_dict() for person in await everyone(account)]}


@router.post("/people")
async def add_person(
    response: Response,
    email: str = Body(..., embed=True),
    password: str = Body(..., embed=True),
    name: str = Body("", embed=True),
    is_admin: bool = Body(False, embed=True),
    account: Account | None = Depends(let_in),
) -> dict:
    """Creates an account for somebody else. Administrators only: nobody signs themselves up."""
    with http_errors("a new account"):
        _need_accounts()
        require_admin(account)
        created = await create_account(email, password, name, is_admin=is_admin)

    response.status_code = CREATED
    return created.to_dict()
