"""Integration tests for /api/auth/* routes via Flask test client."""

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.projects import tasks
from utk_curio.backend.app.users import routes
from utk_curio.backend.app.users.rate_limit import MAX_FAILURES
from utk_curio.backend.tests._unit_fixtures import tmp_curio  # noqa: F401 - a fixture

#: The Discovery Catalog's shipped sources, which declare the keys an account saves.
SHIPPED_SOURCES = Path(__file__).resolve().parents[4] / "discovery"
#: The key both Hugging Face sources send.
HF_KEY = "huggingface.token"

def _post(client, path, data=None):
    return client.post(
        path,
        data=json.dumps(data or {}),
        content_type="application/json",
    )


def _get(client, path, token=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return client.get(path, headers=headers)


def _signup(client, **kwargs):
    defaults = {
        "name": "Alice",
        "username": "alice",
        "password": "password123",
    }
    defaults.update(kwargs)
    return _post(client, "/api/auth/signup", defaults)


class TestSignupRoute:
    def test_signup_returns_201(self, client):
        resp = _signup(client)
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["user"]["username"] == "alice"
        assert data["token"]

    def test_duplicate_username_409(self, client):
        _signup(client)
        resp = _signup(client, name="Alice2")
        assert resp.status_code == 409


class TestSigninRoute:
    def test_signin_returns_200(self, client):
        _signup(client)
        resp = _post(
            client,
            "/api/auth/signin",
            {"identifier": "alice", "password": "password123"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["token"]

    def test_wrong_password_401(self, client):
        _signup(client)
        resp = _post(
            client,
            "/api/auth/signin",
            {"identifier": "alice", "password": "wrong"},
        )
        assert resp.status_code == 401

    def test_spaces_around_the_identifier_are_dropped(self, client):
        _signup(client)
        resp = _post(
            client,
            "/api/auth/signin",
            {"identifier": "  alice ", "password": "password123"},
        )
        assert resp.status_code == 200
        assert resp.get_json()["token"]

    def test_a_locked_name_is_refused_even_with_its_password(self, client):
        # Failures typed with spaces around the name count against the name.
        _signup(client)
        for i in range(MAX_FAILURES):
            _post(
                client,
                "/api/auth/signin",
                {"identifier": ["alice", " alice", "alice "][i % 3], "password": "wrong"},
            )
        resp = _post(
            client,
            "/api/auth/signin",
            {"identifier": "alice", "password": "password123"},
        )
        assert resp.status_code == 429
        assert "token" not in resp.get_json()

    @pytest.mark.parametrize("identifier, username", [(None, "None"), (123, "123")])
    def test_an_identifier_that_is_not_text_names_no_account(self, client, identifier, username):
        # JSON null or a number is no identifier, never the text it prints
        # as, which a username can be.
        _signup(client, username=username)
        resp = _post(
            client,
            "/api/auth/signin",
            {"identifier": identifier, "password": "password123"},
        )
        assert resp.status_code == 400
        assert "token" not in resp.get_json()


class TestMeRoute:
    def test_me_requires_auth(self, client):
        resp = _get(client, "/api/auth/me")
        assert resp.status_code == 401

    def test_me_with_valid_token(self, client):
        signup_resp = _signup(client)
        token = signup_resp.get_json()["token"]
        resp = _get(client, "/api/auth/me", token=token)
        assert resp.status_code == 200
        assert resp.get_json()["username"] == "alice"


class TestProfileEmailRoute:
    def _patch_email(self, client, token, email):
        return client.patch(
            "/api/auth/me",
            data=json.dumps({"email": email}),
            content_type="application/json",
            headers={"Authorization": f"Bearer {token}"},
        )

    @pytest.mark.parametrize("email", ["a@b.com", " a@b.com "])
    def test_an_email_another_account_holds_is_409(self, client, email):
        _signup(client, email="a@b.com")
        token = _signup(client, name="Bob", username="bob").get_json()["token"]
        resp = self._patch_email(client, token, email)
        assert resp.status_code == 409
        assert resp.get_json()["error"] == "Email already registered."
        assert _get(client, "/api/auth/me", token=token).get_json()["email"] is None

    def test_saving_ones_own_email_again_is_fine(self, client):
        token = _signup(client, email="a@b.com").get_json()["token"]
        resp = self._patch_email(client, token, " a@b.com ")
        assert resp.status_code == 200
        assert resp.get_json()["email"] == "a@b.com"


class TestHuggingFaceToken:
    """The HuggingFace token is an account setting, not an operator secret.

    It gates *gated* models, which are unlocked per HuggingFace account by
    accepting a licence, so one shared deployment token could not represent
    what each user is entitled to download. It used to be read from a bare
    ``HUGGINGFACE_TOKEN`` env var and was invisible to the people it applied
    to; it is now edited in API Settings, and nothing else supplies one.
    """

    @pytest.fixture(autouse=True)
    def _own_key_files(self, tmp_curio, monkeypatch):
        """Keys live in a file under ``.curio/users/<id>/``, and this suite's
        in-memory database gives each test's first account id 1 again, so each
        test gets its own ``.curio``. The shipped sources declare the key."""
        monkeypatch.delenv("CURIO_STATE_DIR", raising=False)
        monkeypatch.setenv("CURIO_DISCOVERY_ROOT", str(SHIPPED_SOURCES))

    def _patch(self, client, token, body):
        return client.patch(
            "/api/auth/me",
            data=json.dumps(body),
            content_type="application/json",
            headers={"Authorization": f"Bearer {token}"},
        )

    def _save(self, client, token, value):
        return self._patch(client, token, {"source_keys": {HF_KEY: value}})

    def test_absent_by_default(self, client):
        token = _signup(client).get_json()["token"]
        assert _get(client, "/api/auth/me", token=token).get_json()["has_source_keys"] == {}

    def test_saved_and_reported_as_a_boolean_only(self, client):
        token = _signup(client).get_json()["token"]
        r = self._save(client, token, "hf_secret")
        assert r.status_code == 200
        assert r.get_json()["has_source_keys"] == {HF_KEY: True}
        # The value itself never leaves the server, exactly as the LLM key does
        # not, which is also why neither has a launcher flag.
        raw = _get(client, "/api/auth/me", token=token).get_data(as_text=True)
        assert "hf_secret" not in raw

    def test_empty_string_clears_it(self, client):
        token = _signup(client).get_json()["token"]
        self._save(client, token, "hf_secret")
        r = self._save(client, token, "")
        assert r.get_json()["has_source_keys"] == {}

    def test_a_hosted_guest_is_refused_out_loud(self, client):
        guest = _post(client, "/api/auth/signin/guest").get_json()["token"]
        r = self._save(client, guest, "hf_secret")
        assert r.status_code == 403
        assert "Hugging Face token" in r.get_json()["error"]
        assert _get(client, "/api/auth/me", token=guest).get_json()["has_source_keys"] == {}

    def test_the_local_guest_saves_its_own(self, client, monkeypatch):
        # Without --deploy the shared guest is the one local user, so API
        # Settings is where it sets the token.
        from utk_curio.backend import config

        monkeypatch.setattr(routes, "CURIO_NO_AUTH", True)
        monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
        guest = _post(client, "/api/auth/signin/auto-guest").get_json()["token"]
        r = self._save(client, guest, "hf_secret")
        assert r.status_code == 200
        assert r.get_json()["has_source_keys"] == {HF_KEY: True}

    def test_omitting_it_leaves_it_alone(self, client):
        # API Settings sends the field only when the user typed something, so a
        # save that changes another field must not wipe a stored token.
        token = _signup(client).get_json()["token"]
        self._save(client, token, "hf_secret")
        r = self._patch(client, token, {"name": "Renamed"})
        assert r.get_json()["has_source_keys"] == {HF_KEY: True}


class TestSignoutRoute:
    def test_signout_invalidates_token(self, client):
        signup_resp = _signup(client)
        token = signup_resp.get_json()["token"]
        resp = client.post(
            "/api/auth/signout",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        # token should no longer work
        resp = _get(client, "/api/auth/me", token=token)
        assert resp.status_code == 401

    def test_signout_disabled_when_auth_off(self, client, monkeypatch):
        monkeypatch.setattr(routes, "CURIO_NO_AUTH", True)
        signin = _post(client, "/api/auth/signin/auto-guest")
        token = signin.get_json()["token"]
        resp = client.post(
            "/api/auth/signout",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403


class TestGuestRoute:
    def test_guest_login(self, client):
        resp = _post(client, "/api/auth/signin/guest")
        assert resp.status_code == 200
        assert resp.get_json()["user"]["is_guest"] is True

    def test_guest_login_uses_shared_user(self, client):
        first = _post(client, "/api/auth/signin/guest").get_json()
        second = _post(client, "/api/auth/signin/guest").get_json()
        assert first["user"]["id"] == second["user"]["id"]

    def test_auto_guest_forbidden_when_auth_enabled(self, client):
        first = _post(client, "/api/auth/signin/auto-guest")
        assert first.status_code == 403

    def test_auto_guest_when_auth_disabled(self, client, monkeypatch):
        monkeypatch.setattr(routes, "CURIO_NO_AUTH", True)
        first = _post(client, "/api/auth/signin/auto-guest")
        assert first.status_code == 200
        first_body = first.get_json()
        second = client.post(
            "/api/auth/signin/auto-guest",
            headers={"Authorization": f"Bearer {first_body['token']}"},
        )
        assert second.status_code == 200
        second_body = second.get_json()
        assert first_body["user"]["id"] == second_body["user"]["id"]
        assert first_body["token"] == second_body["token"]

    @pytest.mark.parametrize("origin, backend_url, collab_origins, status", [
        ("http://localhost:8080", "", "*", 200),
        ("http://127.0.0.1:8080", "", "*", 200),
        ("http://[::1]:8080", "", "*", 200),
        ("http://0.0.0.0:8080", "", "*", 200),
        ("http://192.168.1.5:8080", "http://192.168.1.5:5002", "*", 200),
        ("http://192.168.1.5:8080", "", "http://localhost:8080, http://192.168.1.5:8080", 200),
        ("http://192.168.1.5:8080", "http://localhost:5002", "*", 403),
        ("http://localhost.curio.example:8080", "http://localhost:5002", "*", 403),
        ("null", "", "*", 403),
        ("null", "/api", "*", 403),
    ])
    def test_auto_guest_signs_in_curios_own_page(
        self, client, monkeypatch, origin, backend_url, collab_origins, status,
    ):
        monkeypatch.setattr(routes, "CURIO_NO_AUTH", True)
        monkeypatch.setattr(routes, "BACKEND_URL", backend_url, raising=False)
        monkeypatch.setattr(routes, "COLLAB_CORS_ORIGINS", collab_origins, raising=False)
        answer = client.post("/api/auth/signin/auto-guest", headers={"Origin": origin})
        assert answer.status_code == status
        assert ("token" in answer.get_json()) == (status == 200)

    def test_the_routes_that_sign_in(self, app):
        """Without accounts, auto-guest signs in Curio's own page and programs
        alone, and signup, signin and guest refuse everyone. A route added here
        does one or the other."""
        assert {rule.rule for rule in app.url_map.iter_rules() if "/sign" in rule.rule} == {
            "/api/auth/signup", "/api/auth/signin", "/api/auth/signin/guest",
            "/api/auth/signin/auto-guest", "/api/auth/signout",
        }

    def test_auth_routes_blocked_when_auth_disabled(self, client, monkeypatch):
        monkeypatch.setattr(routes, "CURIO_NO_AUTH", True)
        assert _signup(client).status_code == 403
        assert _post(
            client,
            "/api/auth/signin",
            {"identifier": "alice", "password": "password123"},
        ).status_code == 403
        assert _post(client, "/api/auth/signin/guest").status_code == 403


class TestPublicConfig:
    def test_public_config(self, client):
        resp = _get(client, "/api/config/public")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "allow_guest_login" in data
        assert "curio_no_auth" in data
        assert "curio_no_project" in data
        assert "skip_project_page" in data
        assert "shared_guest_username" in data
        assert "default_save_node_output" in data
        assert isinstance(data["default_save_node_output"], bool)
        assert "enable_user_auth" not in data
        # Collaboration has no switch for the page to read: it is always on.
        assert "enable_collab" not in data

    def test_public_config_names_the_collaboration_namespace(self, client, monkeypatch):
        """The page opens its collaboration socket on the namespace the
        backend serves, which --collab-namespace moves (#615)."""
        monkeypatch.setattr(routes, "COLLAB_NAMESPACE", "/team")
        data = _get(client, "/api/config/public").get_json()
        assert data["collab_namespace"] == "/team"


class TestGuestCleanupScheduler:
    def test_cleanup_scheduler_respects_flag(self, monkeypatch, app):
        calls = []

        monkeypatch.setattr(tasks, "GUEST_PROJECT_CLEANUP", False)
        monkeypatch.setattr(
            tasks, "_schedule_next", lambda application: calls.append("scheduled")
        )
        monkeypatch.setattr(
            tasks,
            "cleanup_expired_guest_projects",
            lambda application: calls.append("cleanup"),
        )
        tasks.start_cleanup_scheduler(app)
        assert calls == []

        monkeypatch.setattr(tasks, "GUEST_PROJECT_CLEANUP", True)
        tasks.start_cleanup_scheduler(app)
        assert calls == ["cleanup", "scheduled"]
