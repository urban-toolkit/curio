"""``curio examples`` (``utk_curio/cli/examples.py``), typed as a deploy types it.

The app is served on a port, and the sandbox is its own routes in this process
(``test_runs_on_a_copy.py``). What the command leaves for a browser is run by
``scripts/examples_in_browser.py`` (``test_frontend/test_examples_in_browser_e2e.py``).
"""
from __future__ import annotations

import io
import json
import re
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

import utk_curio.main as launcher
from utk_curio.backend.tests._support.served_app import served
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import CODE, _edge
from utk_curio.backend.tests.test_runs.test_runs_on_a_copy import sandbox  # noqa: F401 - a fixture

#: An Autark document that computes on the GPU, which only a browser does.
COMPUTES = json.dumps({"compute": [{
    "dataRef": "trees", "attributes": {"h": "height"}, "outputColumnName": "shade", "wgslFunction": "return h;",
}]})


@pytest.fixture()
def typed(app, monkeypatch, capsys):
    """``typed("run", "Trees")``: the exit code of ``curio examples run Trees`` and what it says."""
    from utk_curio.cli import examples

    monkeypatch.setattr("utk_curio.backend.app.create_app", lambda **_asked: app)
    monkeypatch.setattr(examples, "time", SimpleNamespace(sleep=lambda _: time.sleep(0.05), monotonic=time.monotonic))
    with served(app) as backend:
        def run(command, *names):
            port = ("--backend-port", str(backend.port)) if command == "run" else ()
            monkeypatch.setattr("sys.argv", ["curio", "examples", command, *names, *port])
            with pytest.raises(SystemExit) as end:
                launcher.main()
            # The app served beside the command prints its own lines here too.
            said = re.sub(r"^\[backend .*\n", "", capsys.readouterr().out, flags=re.MULTILINE)
            code = end.value.code
            return (1, code) if isinstance(code, str) else (code or 0, re.sub(r"in \d+ s", "in N s", said))

        yield run


def _curios(client, name: str, *nodes: tuple) -> str:
    """The id of a dataflow of Curio's: *nodes*, each a title, a type and its code, reads the one before it."""
    from utk_curio.backend.tests._support.curio_account import curios_dataflow

    made = [{"id": f"{name}-{title}", "type": kind, "title": title, "content": code} for title, kind, code in nodes]
    edges = [_edge(above["id"], below["id"]) for above, below in zip(made, made[1:])]
    return curios_dataflow(client, {"name": name, "spec": {"dataflow": {"name": name, "nodes": made, "edges": edges}}})


def _anyone_sees(client, dataflow: str) -> dict:
    """The stored result each node opens with for someone with no account."""
    opened = client.get(f"/api/projects/{dataflow}/shared", query_string={"results": "last"})
    assert opened.status_code == 200, opened.get_data(as_text=True)
    return {output["node_id"]: output["filename"] for output in opened.get_json()["outputs"]}


def test_it_stores_the_results_as_curios_and_names_the_node_that_failed(client, db, typed, sandbox):  # noqa: F811
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.users.models import UserSession
    from utk_curio.backend.tests._support.curio_account import CURIO_TOKEN, curio_account, curios_key
    from utk_curio.common.kept_sessions import account_of

    trees = _curios(client, "Trees", ("Load", CODE, "return 3"), ("Double", CODE, "return input_0 * 2"))
    roofs = _curios(client, "Roofs", ("Count", CODE, "return 5"), ("Halve", CODE, "raise ValueError('no such roof')"))

    code, said = typed("run")

    lines = said.splitlines()
    assert code == 1 and "Trees: done in N s" in lines and "Roofs: failed in N s" in lines, said
    failure = said.partition("  Halve: ")[2]
    assert "no such roof" in failure and "Count" not in failure, said
    assert lines[-2:] == ["1 of 2 dataflows done. Failed:", "  Roofs"]

    made = {**_anyone_sees(client, trees), **_anyone_sees(client, roofs)}
    assert set(made) == {"Trees-Load", "Trees-Double", "Roofs-Count"}
    assert {account_of(kept.session_of(name)) for name in made.values()} == {curios_key()}
    signed_in = UserSession.query.filter_by(user_id=curio_account().id, active=True)
    assert [session.token for session in signed_in] == [CURIO_TOKEN], "the command's own sign-in outlived it"

    # A second time, by its name: nothing changed, so each node uses its stored result.
    sandbox.clear()
    assert typed("run", "Trees") == (0, "Trees: done in N s\n1 of 1 dataflows done.\n")
    assert sandbox == []


def test_what_only_a_browser_runs_is_left_and_counted(client, db, typed, sandbox):  # noqa: F811
    _curios(client, "Shade", ("Trees", CODE, "return 3"), ("Shadows", "curio.builtin/autk-grammar", COMPUTES),
            ("Sum", CODE, "return input_0"))

    assert typed("run") == (
        0, "Shade: done in N s, 2 nodes left for a browser\n1 of 1 dataflows done.\n")


def test_the_sign_in_it_prints_is_curios_and_ends_within_hours(client, db, typed):
    from utk_curio.backend.app.users.models import UserSession
    from utk_curio.backend.tests._support.curio_account import curio_account

    account = curio_account()
    code, said = typed("sign-in")

    token = said.strip()
    who = client.get("/api/auth/me", headers=auth_headers(token))
    assert code == 0 and who.status_code == 200 and who.get_json()["id"] == account.id
    ends = UserSession.query.filter_by(token=token).one().expires_at.replace(tzinfo=timezone.utc)
    assert timedelta(hours=5) < ends - datetime.now(timezone.utc) <= timedelta(hours=6)


@pytest.mark.parametrize("command", ["run", "sign-in"])
def test_a_curio_without_the_shipped_dataflows_says_how_to_get_them(db, typed, command):
    assert typed(command) == (1, "This Curio has none of the dataflows it ships. Start it with --with-examples.")


@pytest.fixture()
def scripted(monkeypatch):
    """``scripted(refuses, pressed)``: what the command asks of a Curio whose runs each end at their second look, the
    start of the dataflow *refuses* refused, with Ctrl+C at the first wait when *pressed*. It keeps the most runs
    that went at once."""
    from utk_curio.cli import examples

    def curio(refuses=None, pressed=False):
        looks, seen = {}, SimpleNamespace(most=0, cancelled=[])

        def ask(method, path, body=None):
            if path.endswith("/runs"):
                name = path.split("/")[3]
                if name == refuses:
                    raise HTTPError(path, 409, "", {}, io.BytesIO(b'{"error": "This dataflow is already running."}'))
                looks[name] = 0
                seen.most = max(seen.most, len(looks))
            else:
                name = path.partition("?dataflow=")[2]
                if "/cancel" in path:
                    seen.cancelled.append(name)
                else:
                    looks[name] += 1
            ended = looks[name] == 2
            if ended:
                del looks[name]
            return {"id": f"run-of-{name}", "status": "succeeded" if ended else "running", "steps": []}

        def sleep(_seconds):
            if pressed:
                raise KeyboardInterrupt

        monkeypatch.setattr(examples, "time", SimpleNamespace(sleep=sleep, monotonic=time.monotonic))
        rows = [{"id": name, "name": name.upper()} for name in "abcde"]
        return seen, lambda: [(row["name"], wrong) for row, _run, _seconds, wrong in examples._ended(ask, rows)]

    return curio


def test_two_run_at_once_and_one_that_cannot_start_stops_no_other(scripted):
    seen, runs = scripted(refuses="b")

    assert sorted(runs()) == [("A", []), ("B", ["This dataflow is already running."]), ("C", []), ("D", []), ("E", [])]
    assert seen.most == 2


def test_ctrl_c_stops_the_runs_that_go(scripted):
    seen, runs = scripted(pressed=True)

    with pytest.raises(SystemExit, match="Stopped"):
        runs()
    assert seen.cancelled == ["a", "b"]
