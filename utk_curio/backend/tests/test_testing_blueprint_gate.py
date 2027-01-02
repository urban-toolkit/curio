"""The test-only blueprints need two factors, not one: where ``create_app``
registers them, and in the guard every request to them passes.

``/api/testing/stub-login`` hands out a valid session for any username with no
password. That is fine for a test rig and catastrophic anywhere else, so what
gates it matters more than for any other route in Curio.

``_is_dev()`` alone is no gate: ``CURIO_ENV`` defaults to ``"dev"``
(``backend/config.py``), so a deployment whose operator never set it runs as
dev. The second factor, ``CURIO_TESTING``, is the deliberate "this process is
a test rig" signal that no ordinary ``curio.py start`` sets. An app built
without it has no rule under ``/api/testing`` or ``/internal/testing``.

These tests also pin the two capabilities that were removed from the stubs:
``stub-login`` no longer rewrites an existing account's password hash, and
``reset-db`` no longer truncates whatever table the request body names.
"""

from __future__ import annotations

import contextlib
import json

import pytest
from werkzeug.exceptions import NotFound

from utk_curio.backend import config
from utk_curio.backend.app import create_app
from utk_curio.backend.app.testing import every_process
from utk_curio.backend.app.testing import routes as testing_routes
from utk_curio.backend.app.users.models import User
from utk_curio.backend.extensions import db as _db
from utk_curio.backend.tests._unit_fixtures import TestConfig


@pytest.fixture()
def app(monkeypatch):
    application = create_app(TestConfig)
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _post(client, path, data=None):
    return client.post(
        path, data=json.dumps(data or {}), content_type="application/json"
    )


#: Where the two testing blueprints serve: ``testing_bp`` and
#: ``every_process.internal_bp``.
_TESTING_PREFIXES = ("/api/testing", "/internal/testing")


def _testing_rules(application) -> list[str]:
    """Every rule of *application* under either testing prefix."""
    return sorted(
        rule.rule
        for rule in application.url_map.iter_rules()
        if any(rule.rule == prefix or rule.rule.startswith(f"{prefix}/") for prefix in _TESTING_PREFIXES)
    )


@contextlib.contextmanager
def _app_built_now():
    """An app built as the ``app`` fixture builds one, its tables made, but with
    no startup work, under the environment the test has set."""
    application = create_app(TestConfig, startup_work=False)
    with application.app_context():
        _db.create_all()
        try:
            yield application
        finally:
            _db.session.remove()
            _db.drop_all()


class TestTheGateNeedsBothFactors:
    def test_available_in_a_test_run(self, client):
        resp = _post(client, "/api/testing/stub-login", {"username": "alice"})
        assert resp.status_code == 200

    def test_refused_when_curio_testing_is_unset(self, client, monkeypatch):
        # The guard alone, on an app a test rig built: its own name for the
        # second factor says this is no test run. A deployment's own shape, an
        # app built without CURIO_TESTING, is TestOnlyATestRigRegistersTheRoutes'.
        monkeypatch.setattr(testing_routes, "_is_testing", lambda: False)
        resp = _post(client, "/api/testing/stub-login", {"username": "alice"})
        assert resp.status_code == 404

    def test_refused_in_production(self, client, monkeypatch):
        monkeypatch.setattr(testing_routes, "_is_dev", lambda: False)
        resp = _post(client, "/api/testing/stub-login", {"username": "alice"})
        assert resp.status_code == 404

    @pytest.mark.parametrize(
        "path", ["/api/testing/stub-login", "/api/testing/reset-db", "/api/testing/stub-project",
                 "/api/testing/run-hold", "/api/testing/clock", "/api/testing/fetched-weights",
                 "/api/testing/package-sources", "/api/testing/monitor-flush", "/api/testing/llm-deployment", "/api/testing/source-tiles",
                 "/api/testing/run-server"]
    )
    def test_every_stub_route_is_gated(self, client, monkeypatch, path):
        monkeypatch.setattr(testing_routes, "_is_testing", lambda: False)
        assert _post(client, path, {"username": "alice"}).status_code == 404

    @pytest.mark.parametrize("path", ["/api/testing/output-session", "/api/testing/output-file"])
    def test_every_read_of_an_output_is_gated(self, client, monkeypatch, path):
        """In the guard's words, not in those of an output that is not there."""
        monkeypatch.setattr(testing_routes, "_is_testing", lambda: False)
        refused = client.get(path, query_string={"name": "1793066425227_ce535399"})
        assert (refused.status_code, refused.get_json()) == (404, {"error": "not found"})


class TestOnlyATestRigRegistersTheRoutes:
    """``create_app`` registers ``testing_bp`` and ``every_process.internal_bp``
    only on a test rig (``CURIO_TESTING``) that is not production
    (``_is_dev()``). Each app here is built with ``CURIO_STATE_DIR`` in
    ``tmp_path``: without ``CURIO_TESTING``, ``curio_root()`` is the
    checkout's real ``.curio/``."""

    @pytest.fixture(autouse=True)
    def _state_dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / ".curio"))

    def test_an_app_built_without_curio_testing_has_no_testing_route(self, monkeypatch):
        """A start that is no test rig, as a deployment's: no testing rule, no
        testing blueprint and no request count of the harness. A path under
        either prefix answers the 404 any unknown path answers, not the
        guard's, and does nothing."""
        monkeypatch.delenv("CURIO_TESTING", raising=False)
        # Nor the recorded Discovery corpus, which only a test rig reads.
        monkeypatch.delenv("CURIO_DISCOVERY_FIXTURES", raising=False)
        with _app_built_now() as application:
            assert _testing_rules(application) == [], "an app built without CURIO_TESTING has testing routes"
            assert testing_routes.testing_bp.name not in application.blueprints
            assert every_process.internal_bp.name not in application.blueprints
            assert not any(testing_routes._count_request_in in hooks
                           for hooks in application.before_request_funcs.values())
            assert not any(testing_routes._count_request_out in hooks
                           for hooks in application.teardown_request_funcs.values())

            client = application.test_client()
            answers = {
                "POST /api/testing/stub-login": _post(client, "/api/testing/stub-login", {"username": "alice"}),
                "GET /api/testing/stub-login": client.get("/api/testing/stub-login"),
                "POST /internal/testing/clock": _post(client, "/internal/testing/clock", {"arguments": {}}),
            }
            assert {asked: (answer.status_code, answer.get_json()) for asked, answer in answers.items()} == {
                asked: (404, {"error": NotFound.description}) for asked in answers
            }
            assert User.query.filter_by(username="alice").count() == 0

    def test_an_app_built_for_production_has_no_testing_route_on_a_test_rig_either(self, monkeypatch):
        """``_is_dev()`` is a factor of the registration too: production
        (``CURIO_ENV`` "prod", which ``_is_dev()`` reads at each call)
        registers neither blueprint, ``CURIO_TESTING`` set."""
        monkeypatch.setenv("CURIO_TESTING", "1")
        monkeypatch.setattr(config, "CURIO_ENV", "prod")
        with _app_built_now() as application:
            assert _testing_rules(application) == [], "an app built for production has testing routes"
            assert testing_routes.testing_bp.name not in application.blueprints
            assert every_process.internal_bp.name not in application.blueprints

    def test_an_app_built_for_a_test_rig_has_both_blueprints(self, monkeypatch):
        """What every CI rig gets, and what keeps the two tests above from
        passing for another reason: a test rig that is not production has
        both blueprints and their rules."""
        monkeypatch.setenv("CURIO_TESTING", "1")
        with _app_built_now() as application:
            assert testing_routes.testing_bp.name in application.blueprints
            assert every_process.internal_bp.name in application.blueprints
            rules = _testing_rules(application)
            assert "/api/testing/stub-login" in rules and "/internal/testing/<name>" in rules, rules

    def test_an_app_a_test_rig_built_refuses_once_curio_testing_is_unset(self, monkeypatch):
        """The guards read the process's environment at each request: an app a
        test rig built answers the guard's 404, and does nothing, once
        ``CURIO_TESTING`` is unset. The guard tests above patch a module's
        name for it; this one unsets the variable itself."""
        monkeypatch.setenv("CURIO_TESTING", "1")
        with _app_built_now() as application:
            monkeypatch.delenv("CURIO_TESTING")
            monkeypatch.delenv("CURIO_DISCOVERY_FIXTURES", raising=False)
            client = application.test_client()
            answers = {
                "POST /api/testing/stub-login": _post(client, "/api/testing/stub-login", {"username": "alice"}),
                "POST /internal/testing/clock": _post(client, "/internal/testing/clock", {"arguments": {}}),
            }
            assert {asked: (answer.status_code, answer.get_json()) for asked, answer in answers.items()} == {
                asked: (404, {"error": "not found"}) for asked in answers
            }
            assert User.query.filter_by(username="alice").count() == 0


class TestStubLoginDoesNotRewriteCredentials:
    def test_an_existing_account_keeps_its_password(self, client):
        signup = _post(
            client,
            "/api/auth/signup",
            {"name": "Alice", "username": "alice", "password": "original-password"},
        )
        assert signup.status_code == 201

        # The takeover attempt: same username, attacker-chosen password.
        stub = _post(
            client,
            "/api/testing/stub-login",
            {"username": "alice", "password": "attacker-password"},
        )
        assert stub.status_code == 200
        assert stub.get_json()["created"] is False

        # The original credential still works and the injected one does not.
        assert (
            _post(
                client,
                "/api/auth/signin",
                {"identifier": "alice", "password": "original-password"},
            ).status_code
            == 200
        )
        assert (
            _post(
                client,
                "/api/auth/signin",
                {"identifier": "alice", "password": "attacker-password"},
            ).status_code
            != 200
        )

    def test_a_password_still_seeds_a_new_account(self, client):
        """Creating with a password is the legitimate use, and still works."""
        stub = _post(
            client,
            "/api/testing/stub-login",
            {"username": "bob", "name": "Bob", "password": "seeded-password"},
        )
        assert stub.status_code == 200
        assert stub.get_json()["created"] is True
        assert (
            _post(
                client,
                "/api/auth/signin",
                {"identifier": "bob", "password": "seeded-password"},
            ).status_code
            == 200
        )


class TestResetDbOnlyTouchesKnownTables:
    def test_defaults_to_the_mutable_set(self, client):
        resp = _post(client, "/api/testing/reset-db")
        assert resp.status_code == 200
        assert set(resp.get_json()["truncated"]) == set(testing_routes._RESETTABLE_TABLES)

    def test_a_subset_is_honoured(self, client):
        resp = _post(client, "/api/testing/reset-db", {"tables": ["project"]})
        assert resp.status_code == 200
        assert resp.get_json()["truncated"] == ["project"]

    def test_it_releases_a_run_hold_a_failed_test_left(self, client):
        from utk_curio.backend.app.runs import jobs

        assert _post(client, "/api/testing/run-hold", {"hold": True}).get_json()["held"] is True
        try:
            assert _post(client, "/api/testing/reset-db", {"tables": ["project"]}).status_code == 200
            assert jobs.hold_state() == {"held": False, "waiting": 0}
        finally:
            jobs.set_hold(False)

    def test_an_unlisted_table_is_refused_rather_than_executed(self, client):
        resp = _post(client, "/api/testing/reset-db", {"tables": ["alembic_version"]})
        assert resp.status_code == 400
        assert "not resettable" in resp.get_json()["error"]

    def test_tables_must_be_a_list(self, client):
        resp = _post(client, "/api/testing/reset-db", {"tables": "project"})
        assert resp.status_code == 400
