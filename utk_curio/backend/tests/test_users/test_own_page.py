"""Which pages a Curio without accounts signs in with no password
(``users/own_page.py``), asked as a browser and a program ask: a browser names
the page in the request's ``Origin`` header, a program sends none. A real
browser asks in ``test_frontend/test_own_page_sign_in_e2e.py``."""

import ast
from pathlib import Path

import pytest

import utk_curio.backend.app
from utk_curio.backend import config
from utk_curio.backend.app.users import routes

APP = Path(utk_curio.backend.app.__file__).parent
SIGN_IN = "/api/auth/signin/auto-guest"
#: A page at an address that no option names.
UNNAMED = "http://192.168.1.5:8080"


@pytest.fixture(autouse=True)
def _a_start_without_accounts(monkeypatch):
    """Curio's settings as ``curio start`` leaves them with no option."""
    monkeypatch.setattr(routes, "CURIO_NO_AUTH", True)
    monkeypatch.setattr(config, "COLLAB_CORS_ORIGINS", "*")
    monkeypatch.setattr(config, "BACKEND_URL", "http://localhost:5002", raising=False)
    monkeypatch.setattr(config, "CURIO_FRONTEND_HOST", "localhost", raising=False)


def _ask(client, origin):
    return client.post(SIGN_IN, headers={"Origin": origin})


def _assert_signed_in(answer):
    assert answer.status_code == 200, answer.get_json()
    assert answer.get_json()["token"]
    assert answer.get_json()["user"]["is_guest"] is True


def _refusal(answer) -> str:
    """The words of *answer*, which must sign nobody in."""
    assert answer.status_code == 403, sorted(answer.get_json())
    assert set(answer.get_json()) == {"error"}
    return answer.get_json()["error"]


@pytest.mark.parametrize("origin", [
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "http://[::1]:8080",
    "http://localhost:9000",
    "https://localhost",
    # What the launcher's log prints for a page served on every address.
    "http://0.0.0.0:8080",
    "http://[::]:8080",
])
def test_a_page_on_this_computer_signs_in(client, origin):
    _assert_signed_in(_ask(client, origin))


def test_a_program_signs_in(client):
    _assert_signed_in(client.post(SIGN_IN))


@pytest.mark.parametrize("origin", [
    UNNAMED,
    "http://curio.example:8080",
    "https://curio.example",
    "http://localhost.curio.example:8080",
    "http://127.0.0.1.curio.example:8080",
])
def test_a_page_at_an_address_no_option_names_is_told_the_option_that_names_it(client, origin):
    words = _refusal(_ask(client, origin))
    assert f"--collab-origins {origin}," in words
    # The option also says which pages the room's connection opens for, so a
    # start that named this address alone would leave the others out.
    assert "every other address you open it at" in words


@pytest.mark.parametrize("frontend_host, where", [
    ("localhost", "On the computer it runs on, you can open it at localhost instead."),
    ("0.0.0.0", "On the computer it runs on, you can open it at localhost instead."),
    ("", "On the computer it runs on, you can open it at localhost instead."),
    ("192.168.1.7", "You can open it at 192.168.1.7 instead."),
    ("[fd00::7]", "You can open it at [fd00::7] instead."),
])
def test_the_words_end_with_where_the_page_opens_already(client, monkeypatch, frontend_host, where):
    monkeypatch.setattr(config, "CURIO_FRONTEND_HOST", frontend_host, raising=False)
    assert _refusal(_ask(client, UNNAMED)).endswith(where)


@pytest.mark.parametrize("setting, value, origin", [
    pytest.param("CURIO_FRONTEND_HOST", "192.168.1.5", UNNAMED, id="frontend-host"),
    pytest.param("CURIO_FRONTEND_HOST", "GPU-Box", "http://gpu-box:8080", id="frontend-host-in-capitals"),
    pytest.param("CURIO_FRONTEND_HOST", "[fd00::5]", "http://[fd00::5]:8080", id="frontend-host-in-brackets"),
    pytest.param("BACKEND_URL", "http://192.168.1.5:5002", UNNAMED, id="backend-url"),
    pytest.param("BACKEND_URL", "https://lab.example/curio/api", "https://lab.example", id="backend-url-with-a-path"),
    pytest.param("COLLAB_CORS_ORIGINS", UNNAMED, UNNAMED, id="collab-origins"),
    pytest.param("COLLAB_CORS_ORIGINS", f"http://localhost:8080, {UNNAMED}", UNNAMED, id="several-collab-origins"),
])
def test_a_page_at_an_address_an_option_names_signs_in(client, monkeypatch, setting, value, origin):
    _refusal(_ask(client, origin))
    monkeypatch.setattr(config, setting, value)
    _assert_signed_in(_ask(client, origin))


@pytest.mark.parametrize("setting, value", [
    pytest.param("COLLAB_CORS_ORIGINS", "http://192.168.1.5:9000,https://192.168.1.5:8080", id="other-origins-of-its-host"),
    pytest.param("CURIO_FRONTEND_HOST", "0.0.0.0", id="a-page-served-on-every-address"),
    pytest.param("CURIO_FRONTEND_HOST", "", id="no-frontend-host"),
    pytest.param("BACKEND_URL", "/api", id="a-backend-url-that-is-a-path"),
    pytest.param("BACKEND_URL", "", id="no-backend-url"),
])
def test_an_option_that_names_no_such_address_changes_nothing(client, monkeypatch, setting, value):
    monkeypatch.setattr(config, setting, value)
    _refusal(_ask(client, UNNAMED))
    _assert_signed_in(_ask(client, "http://localhost:8080"))


@pytest.mark.parametrize("origin", ["null", "", "*", "localhost:8080", "http://[::1", "file://"])
def test_a_page_that_names_no_address_is_told_to_open_at_one(client, monkeypatch, origin):
    """Listed or not: the option takes addresses, and these are none."""
    monkeypatch.setattr(config, "COLLAB_CORS_ORIGINS", f"*,{origin}")
    words = _refusal(_ask(client, origin))
    assert "Open Curio at its own address" in words
    assert "--collab-origins" not in words


def test_with_accounts_a_page_signs_in_wherever_it_is_opened(client, monkeypatch):
    monkeypatch.setattr(routes, "CURIO_NO_AUTH", False)
    monkeypatch.setattr(routes, "ALLOW_GUEST_LOGIN", True)
    answer = client.post("/api/auth/signin/guest", headers={"Origin": "https://curio.example"})
    _assert_signed_in(answer)


#: What holds, makes or hands on a sign-in, and what uses it, down to the
#: routes. On a Curio without accounts, signin_auto_guest_route asks own_page
#: first; signup_route, signin_route and signin_guest_route refuse everyone
#: (test_routes.py); and only a test rig has stub_login.
USES = {
    "UserSession": {
        "users/repositories.py::create_session",
        # By the sign-in the asker holds.
        "users/repositories.py::session_by_token",
        "users/repositories.py::touch_session",
        "users/repositories.py::invalidate_session",
        "collaboration/auth.py::authenticate_handshake",
        "collaboration/events.py::_sign_in",
        # Counted, or read for the server's own reads of an account's outputs.
        "monitor/stats.py::accounts",
        "monitor/usage.py::_seen_since",
        "runs/kept.py::account_sign_ins",
    },
    "account_sign_ins": {"runs/kept.py::readable_by_account"},
    "create_session": {"users/services.py::_auth_out", "testing/routes.py::stub_login"},
    "_auth_out": {
        "users/services.py::signup",
        "users/services.py::signin_password",
        "users/services.py::signin_shared_guest",
    },
    "_auth_out_with_token": {"users/services.py::signin_shared_guest"},
    "signup": {"users/routes.py::signup_route"},
    "signin_password": {"users/routes.py::signin_route"},
    "signin_guest": {"users/routes.py::signin_guest_route"},
    "signin_shared_guest": {"users/services.py::signin_guest", "users/routes.py::signin_auto_guest_route"},
}


def _name_used(node: ast.AST) -> str | None:
    """The name *node* calls, passes on or imports under another name."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.alias) and node.asname:
        return node.name
    return None


def _uses() -> dict[str, set[str]]:
    """What uses each name of ``USES`` in the backend's app, as
    ``<file>::<function or class>``."""
    found = {name: set() for name in USES}
    for path in sorted(APP.rglob("*.py")):
        for part in ast.parse(path.read_text(encoding="utf-8")).body:
            where = f"{path.relative_to(APP).as_posix()}::{getattr(part, 'name', '<module>')}"
            for node in ast.walk(part):
                if _name_used(node) in found:
                    found[_name_used(node)].add(where)
    return found


def test_nothing_else_hands_out_a_sign_in():
    """A route added here answers a Curio without accounts only after
    ``own_page.check``, or refuses there."""
    assert _uses() == USES
