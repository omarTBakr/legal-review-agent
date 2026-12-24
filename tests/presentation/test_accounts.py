"""
Signing in, and never seeing somebody else's contracts.

Against a real PostgreSQL (TEST_DATABASE_URL), because the rules that matter
here, one first account and one owner per project, are the database's.
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import shared.config
from business.use_cases import accounts
from business.use_cases.accounts import MAX_ATTEMPTS, Attempts, hash_password, password_matches
from data.database.tables import metadata
from main import app
from presentation.auth import COOKIE
from shared.api_key import HEADER_NAME
from shared.exceptions.account import TooManyAttemptsError
from tests.presentation.test_routes_legal import submit, temporal  # noqa: F401 - the fake Temporal

PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def quick_hashing(monkeypatch):
    # the real cost is a third of a second and 128 MB a time
    monkeypatch.setattr(accounts, "_N", 2**4)
    monkeypatch.setattr(accounts, "attempts", Attempts())
    accounts._nobody.cache_clear()


def configure(monkeypatch, **env):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    shared.config._settings_instance = None


@pytest.fixture
def database(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a throwaway pgvector database")

    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        metadata.drop_all(connection)
        metadata.create_all(connection)
    configure(monkeypatch, ACCOUNTS_ENABLED="true", DATABASE_URL=url)
    yield engine
    engine.dispose()
    shared.config._settings_instance = None


@pytest.fixture
def admin(database, s3, temporal):  # noqa: F811
    client = TestClient(app)
    assert client.post("/account/first", json={"email": "Boss@Example.com", "password": PASSWORD}).status_code == 201

    return client


@pytest.fixture
def person(admin):
    """Signs somebody in, in a browser of their own."""

    def make(email):
        assert admin.post("/account/people", json={"email": email, "password": PASSWORD}).status_code == 201
        client = TestClient(app)
        assert client.post("/account/sign-in", json={"email": email, "password": PASSWORD}).status_code == 200
        return client

    return make


# --- signing in ----------------------------------------------------------


def test_the_first_account_is_the_administrator_s_and_the_only_one_made_freely(admin):
    assert admin.get("/account/me").json()["is_admin"] is True
    assert admin.get("/account/me").json()["email"] == "boss@example.com"

    again = TestClient(app).post("/account/first", json={"email": "me@example.com", "password": PASSWORD})
    assert again.status_code == 409


def test_a_wrong_password_and_an_unknown_address_look_the_same(admin):
    client = TestClient(app)
    wrong = client.post("/account/sign-in", json={"email": "boss@example.com", "password": "not the password"})
    unknown = client.post("/account/sign-in", json={"email": "nobody@example.com", "password": PASSWORD})

    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401
    assert not client.cookies


def test_guessing_is_stopped_even_with_the_right_password_in_the_end(admin):
    client = TestClient(app)
    for _ in range(MAX_ATTEMPTS):
        client.post("/account/sign-in", json={"email": "boss@example.com", "password": "guess guess guess"})

    assert client.post("/account/sign-in", json={"email": "boss@example.com", "password": PASSWORD}).status_code == 429


def test_attempts_are_forgotten_after_a_while():
    now = [0.0]
    counter = Attempts(clock=lambda: now[0])
    for _ in range(MAX_ATTEMPTS):
        counter.failed(("a", "b"))
    with pytest.raises(TooManyAttemptsError):
        counter.check(("a", "b"))
    counter.check(("a", "elsewhere"))

    now[0] = 61.0
    counter.check(("a", "b"))


def test_the_cookie_is_out_of_reach_of_scripts_and_of_other_sites(admin):
    answer = TestClient(app, base_url="https://testserver").post(
        "/account/sign-in", json={"email": "boss@example.com", "password": PASSWORD}
    )
    cookie = answer.headers["set-cookie"].lower()

    assert all(flag in cookie for flag in ("httponly", "samesite=strict", "secure"))


def test_signing_out_ends_the_session_on_the_server(admin):
    copied = admin.cookies[COOKIE]
    admin.post("/account/sign-out")

    assert TestClient(app, cookies={COOKIE: copied}).get("/account/me").status_code == 401


def test_an_expired_session_is_no_session(admin, database):
    with database.begin() as connection:
        connection.execute(text("UPDATE sessions SET expires_at = now() - interval '1 second'"))

    assert admin.get("/projects").status_code == 401


def test_neither_passwords_nor_cookies_can_be_read_from_the_database(admin, database):
    with database.begin() as connection:
        kept = str(
            connection.execute(text("SELECT * FROM users")).all() + connection.execute(text("SELECT * FROM sessions")).all()
        )

    assert PASSWORD not in kept
    assert admin.cookies[COOKIE] not in kept


def test_changing_a_password_needs_the_old_one_and_signs_out(admin):
    new = "another long password"
    assert admin.post("/account/password", json={"current": "wrong wrong wrong", "new": new}).status_code == 401
    assert admin.post("/account/password", json={"current": PASSWORD, "new": "short"}).status_code == 400
    assert admin.post("/account/password", json={"current": PASSWORD, "new": new}).status_code == 200

    assert admin.get("/account/me").status_code == 401
    assert admin.post("/account/sign-in", json={"email": "boss@example.com", "password": new}).status_code == 200


def test_hashing():
    stored = hash_password(PASSWORD)

    assert password_matches(PASSWORD, stored)
    assert not password_matches(PASSWORD + "x", stored)
    assert stored != hash_password(PASSWORD)


# --- who sees what -------------------------------------------------------


def test_nobody_gets_in_without_signing_in(admin):
    stranger = TestClient(app)

    open_paths = {"/account/state", "/account/first", "/account/sign-in", "/account/sign-out", "/health"}
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if path not in open_paths:
                concrete = path.replace("{turn}", "1").replace("{kind}", "answer").replace("{", "").replace("}", "")
                assert stranger.request(method.upper(), concrete).status_code == 401, f"{method} {path}"


def test_only_an_administrator_adds_people(person):
    ann = person("ann@example.com")

    assert ann.get("/account/people").status_code == 403
    assert ann.post("/account/people", json={"email": "x@example.com", "password": PASSWORD}).status_code == 403


def test_the_list_holds_your_own_projects_and_the_administrator_s_holds_all(admin, person):
    ann, bob = person("ann@example.com"), person("bob@example.com")
    mine = ann.post("/projects", json={"name": "Ann's"}).json()["id"]
    bob.post("/projects", json={"name": "Bob's"})

    assert [project["id"] for project in ann.get("/projects").json()["projects"]] == [mine]
    assert ann.get(f"/projects/{mine}").status_code == 200
    assert admin.get("/projects").json()["project_count"] == 2


@pytest.fixture
def anns(person, pdf_bytes):
    """Ann's browser, with a project, a review in it, and one outside any project."""
    ann = person("ann@example.com")
    project = ann.post("/projects", json={"name": "Secret merger"}).json()["id"]
    inside, outside = submit(ann, pdf_bytes, project_id=project).json(), submit(ann, pdf_bytes).json()

    return ann, project, inside, outside


def test_nobody_else_reaches_a_project_or_a_review_by_any_route(anns, person):
    """Walks the app's own schema, so a route added later is checked by having been added."""
    ann, project, inside, _ = anns
    bob = person("bob@example.com")
    checked = 0

    for path, methods in app.openapi()["paths"].items():
        if "{project_id}" not in path and "{task_id}" not in path:
            continue
        concrete = path.replace("{project_id}", project).replace("{task_id}", inside["task_id"])
        concrete = concrete.replace("{turn}", "1").replace("{kind}", "answer")
        for method in methods:
            answer = bob.request(method.upper(), concrete, params={"pdf_key": inside["pdf_keys"][0], "base": "a", "against": "b"})
            assert answer.status_code == 404, f"{method} {path} -> {answer.status_code}"
            assert "Secret merger" not in answer.text
            checked += 1

    assert checked > 10
    assert ann.get(f"/legal/{inside['task_id']}").status_code == 200


def test_naming_a_project_in_the_body_or_the_form_is_checked_too(anns, person, pdf_bytes):
    _, project, inside, _ = anns
    bob = person("bob@example.com")
    own = bob.post("/projects", json={"name": "Bob's"}).json()["id"]

    assert submit(bob, pdf_bytes, project_id=project).status_code == 404
    spoken = {"text": "hello", "project_id": project, "task_id": inside["task_id"], "turn": 1}
    assert bob.post("/voice/speak", json=spoken).status_code == 404
    # a body sent under another name is still a body
    assert bob.post("/voice/speak", content=str(spoken).replace("'", '"'), headers={"content-type": "text/x"}).status_code in (
        404,
        422,
    )
    # one of his own beside it does not help
    task = inside["task_id"]
    assert bob.get(f"/legal/{task}?project_id={own}").status_code == 404
    key = inside["pdf_keys"][0]
    assert bob.get(f"/legal/x/annotated?project_id={own}&project_id={project}&pdf_key={key}").status_code == 404


def test_a_document_outside_a_project_is_only_read_with_the_review_it_belongs_to(anns, person, pdf_bytes):
    _, _, _, outside = anns
    bob = person("bob@example.com")
    his = submit(bob, pdf_bytes).json()

    answer = bob.get(f"/legal/{his['task_id']}/annotated", params={"pdf_key": outside["pdf_keys"][0]})

    assert answer.status_code == 404


def test_two_people_may_use_the_same_idempotency_key(person, pdf_bytes):
    ann, bob = person("ann@example.com"), person("bob@example.com")
    header = {"Idempotency-Key": "review-1"}
    first = submit(ann, pdf_bytes, headers=header).json()["task_id"]

    assert submit(ann, pdf_bytes, headers=header).json()["task_id"] == first
    assert submit(bob, pdf_bytes, headers=header).json()["task_id"] != first


def test_a_script_with_the_key_sees_everything(anns, monkeypatch):
    _, project, _, _ = anns
    configure(monkeypatch, API_KEY="script-key")

    assert TestClient(app).get(f"/projects/{project}", headers={HEADER_NAME: "script-key"}).status_code == 200
    assert TestClient(app).get(f"/projects/{project}", headers={HEADER_NAME: "wrong"}).status_code == 401


def test_a_database_that_is_down_lets_nobody_in(monkeypatch, s3):
    configure(monkeypatch, ACCOUNTS_ENABLED="true")
    client = TestClient(app, cookies={COOKIE: "anything"})

    assert client.get("/projects").status_code == 503
    assert client.post("/account/sign-in", json={"email": "a@example.com", "password": PASSWORD}).status_code == 503


def test_without_accounts_nothing_changes(client_without_accounts):
    assert client_without_accounts.get("/account/state").json() == {"accounts": False, "first": False}
    assert client_without_accounts.get("/projects").status_code == 200
    assert client_without_accounts.get("/account/me").status_code == 404


@pytest.fixture
def client_without_accounts(s3):
    return TestClient(app)
