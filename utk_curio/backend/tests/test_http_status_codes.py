"""A refusal must not arrive as a crash.

``create_app`` registers one ``@app.errorhandler(Exception)``. Flask's handler
lookup walks the exception MRO, so werkzeug's own ``NotFound``,
``MethodNotAllowed`` and ``Forbidden`` land in it too - and it overwrites
``status_code`` with 500 unconditionally, discarding the code the exception
carried. Every routing error and every ``abort()`` in the app therefore reached
the client as a server fault (#279).

The path-traversal guard on ``/file/<path>`` is the sharpest case: an attempt to
escape ``CURIO_LAUNCH_CWD`` was reported as "the server broke" rather than "no".

These tests pin the four codes that matter, that a genuine unhandled exception
is still a 500, and that CORS headers survive the trip - without them a
cross-origin 404 reads to the browser as an opaque network error, which is how
this behaviour hid for so long. An error no route answers that says Curio's
disk or database could not finish the request now, no room or an input or
output error, answers 503 in words that say so and why, naming no file and no
statement; any other is still a 500 with its text.
"""

from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from utk_curio.backend.app import create_app
from utk_curio.backend.extensions import db as _db
from utk_curio.backend.tests._unit_fixtures import TestConfig


@pytest.fixture()
def app():
    application = create_app(TestConfig)
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


class TestRoutingErrorsKeepTheirCode:
    def test_an_unknown_route_is_a_404(self, client):
        assert client.get("/no-such-route-anywhere").status_code == 404

    def test_the_wrong_verb_is_a_405(self, client):
        # /live is GET-only (api/routes.py). werkzeug raises MethodNotAllowed.
        assert client.post("/live").status_code == 405

    def test_the_route_is_reachable_with_the_right_verb(self, client):
        # Guards the test above: a 405 must mean "wrong verb", not "no route".
        assert client.get("/live").status_code == 200


class TestAbortKeepsItsCode:
    def test_the_root_route_refuses_with_403(self, client):
        assert client.get("/").status_code == 403

    def test_a_path_traversal_attempt_is_refused_not_crashed(self, client):
        # The guard calls abort(403). Reported as 500, an attack looked like a
        # bug in Curio; reported as 403 it is a refusal the logs can count.
        assert client.get("/file/../../etc/passwd").status_code == 403


class TestGenuineFaultsAreStill500:
    def test_an_unhandled_exception_is_a_500(self, app):
        # TESTING=True turns on PROPAGATE_EXCEPTIONS, which re-raises non-HTTP
        # exceptions before the handler sees them. Turn it off so this exercises
        # the same path a real deployment takes.
        app.config["PROPAGATE_EXCEPTIONS"] = False

        @app.route("/boom-for-the-test")
        def _boom():
            raise RuntimeError("boom")

        resp = app.test_client().get("/boom-for-the-test")
        assert resp.status_code == 500
        assert resp.get_json()["error"]

    def test_a_failed_statement_is_named_without_the_values_it_was_sent_with(self, app):
        app.config["PROPAGATE_EXCEPTIONS"] = False

        @app.route("/fails-in-the-database-for-the-test")
        def _fails():
            _db.session.execute(text("SELECT * FROM no_such_table WHERE name = :name"), {"name": "the value sent"})

        resp = app.test_client().get("/fails-in-the-database-for-the-test")

        assert resp.status_code == 500
        assert "SELECT * FROM no_such_table WHERE name = ?" in resp.get_json()["error"]
        assert "the value sent" not in resp.get_json()["error"]


def _disk_refusal(number: int) -> OSError:
    """The disk's error *number*, as an open or a write of a file of
    Curio's raises it, naming the file."""
    return OSError(number, os.strerror(number), "/curio-state/users/1/datasets/stops@1/manifest.json")


def _sqlite_refusal(words: str) -> OperationalError:
    """SQLite's error *words*, as SQLAlchemy raises it at a statement."""
    return OperationalError("UPDATE project SET spec_revision=? WHERE project.id = ?", (2, "stops"),
                            sqlite3.OperationalError(words))


def _copy_refusal(number: int) -> shutil.Error:
    """What ``shutil.copytree`` raises when the disk's error *number* stops
    its copy of a file, made by a real copy of a folder: one
    ``shutil.Error`` that gathers each file's error in its words alone,
    with no number of its own."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "stops@1")
        source.mkdir()
        Path(source, "manifest.json").write_text("{}", encoding="utf-8")

        def refused(_source, target):
            raise OSError(number, os.strerror(number), target)

        try:
            shutil.copytree(source, Path(folder, "copy"), copy_function=refused)
        except shutil.Error as error:
            assert error.errno is None, f"copytree's error has a number of its own: {error.errno}"
            return error
    raise AssertionError("the copy was not refused")


#: Errors that say Curio could not finish a request now, as the disk and
#: SQLite raise them, SQLite's as SQLAlchemy wraps them and unwrapped, and
#: the reason the app's last handler gives for each. A copy of a folder
#: gathers the disk's error, which it raises with no number of its own.
NOT_NOW = {
    "ENOSPC": (lambda: _disk_refusal(errno.ENOSPC), os.strerror(errno.ENOSPC)),
    "EDQUOT": (lambda: _disk_refusal(errno.EDQUOT), os.strerror(errno.EDQUOT)),
    "EIO": (lambda: _disk_refusal(errno.EIO), os.strerror(errno.EIO)),
    "copy-ENOSPC": (lambda: _copy_refusal(errno.ENOSPC), os.strerror(errno.ENOSPC)),
    "copy-EDQUOT": (lambda: _copy_refusal(errno.EDQUOT), os.strerror(errno.EDQUOT)),
    "copy-EIO": (lambda: _copy_refusal(errno.EIO), os.strerror(errno.EIO)),
    "sqlite-full": (lambda: _sqlite_refusal("database or disk is full"), "database or disk is full"),
    "sqlite-disk-io": (lambda: _sqlite_refusal("disk I/O error"), "disk I/O error"),
    "sqlite-unwrapped": (lambda: sqlite3.OperationalError("disk I/O error"), "disk I/O error"),
}

#: Errors of other kinds, which the app's last handler answers 500 with
#: their text: a file Curio may not open, alone or gathered by a copy of a
#: folder, SQLite's refusal of a write to a database opened read-only, and
#: an error of another kind whose text says what SQLite says of a disk that
#: fails.
OTHERS = {
    "EACCES": lambda: _disk_refusal(errno.EACCES),
    "copy-EACCES": lambda: _copy_refusal(errno.EACCES),
    "sqlite-read-only": lambda: _sqlite_refusal("attempt to write a readonly database"),
    "words-alone": lambda: RuntimeError("disk I/O error"),
}


def _raised_in_a_route(app, error: Exception):
    """The answer to a request whose route raises *error* and answers it in
    no words of its own, made as a deployment makes it."""
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.route("/raises-for-the-test")
    def _raises():
        raise error

    return app.test_client().get("/raises-for-the-test")


class TestWhatCurioCouldNotFinishNowIs503:
    @pytest.mark.parametrize("kind", sorted(NOT_NOW))
    def test_an_error_curio_could_not_finish_now_answers_503_in_words_that_say_why(self, app, kind):
        """No room on Curio's disk or within its quota, or an input or output
        error, raised by the disk, alone or gathered by a copy of a folder,
        or by SQLite as SQLAlchemy wraps it or as SQLite raises it, that no
        route answers in words of its own, answers 503 in words that say
        Curio could not finish this now and why, naming no file and no
        statement, with the headers that let a page on another origin read
        it."""
        make, reason = NOT_NOW[kind]

        resp = _raised_in_a_route(app, make())

        assert (resp.status_code, resp.get_json()) == (503, {"error": f"Curio could not finish this now: {reason}."})
        assert resp.headers.get("Access-Control-Allow-Origin") is not None

    @pytest.mark.parametrize("kind", sorted(OTHERS))
    def test_any_other_error_answers_500_with_its_text(self, app, kind):
        """An error of any other kind that no route answers in words of its
        own, of the disk, alone or gathered by a copy of a folder, of SQLite
        or with SQLite's words alone, answers 500 with its text."""
        error = OTHERS[kind]()

        resp = _raised_in_a_route(app, error)

        assert (resp.status_code, resp.get_json()) == (500, {"error": str(error)})


class TestTheBodyAndHeadersSurvive:
    def test_a_404_still_carries_cors_headers(self, client):
        resp = client.get("/no-such-route-anywhere")
        assert resp.headers.get("Access-Control-Allow-Origin") is not None

    def test_a_refusal_carries_a_json_error_body(self, client):
        resp = client.get("/")
        assert resp.status_code == 403
        assert resp.get_json()["error"]
