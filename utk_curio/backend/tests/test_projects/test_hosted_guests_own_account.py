"""A hosted guest's runs and reads are sent to the sandbox as the hosted
guests' own (``sandbox/isolation/accounts.py``).

Every hosted guest (a guest on a Curio started with ``--deploy``) signs in to
the shared guest account. The backend marks each of their runs it sends the
sandbox, in either language and on any thread (``"visitor": true``,
``exec_collections.visitors_run``): their plays, the runs through a node
their agents and Solve make, and their notebook's charts. The sandbox runs a
marked Python run as the hosted guests' system account, apart from the
shared guest account's. A play derives in the guest's own folder. The reads made for them
name the hosted guests' account (``accounts.VISITORS_KEY``). Without
``--deploy`` the shared guest is the one local user, and nothing is marked.

These tests use the example, the visitors and the stand-in sandbox of
``test_guest_copy_leaks.py``. Every test imports what it tests inside
itself, so a checkout without it fails test by test.
"""
from __future__ import annotations

import json
from pathlib import Path

from utk_curio.backend import config
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import (  # noqa: F401 - fixtures
    VISITOR_A,
    _play,
    _Reply,
    app,
    example,
    sandbox,
)

#: What a read made for a hosted guest names as its account.
HOSTED_GUESTS_KEY = "visitors"


def test_the_rule_for_a_hosted_guests_runs_and_reads(tmp_curio, monkeypatch):
    """With sign-in on, every run of the shared guest account is a hosted
    guest's, but a step of an example's own dashboard, and a read of what
    such a run made names the hosted guests' account; any other account's
    run and read are its own, and without ``--deploy`` nothing is."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account, visitors_run

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    assert visitors_run(GUEST_KEY) is True
    assert visitors_run(GUEST_KEY, dataflow_id="an-example", viewers_step=True) is False
    assert (visitors_run("41"), visitors_run(None)) == (False, False)
    assert (read_account(GUEST_KEY), read_account("41"), read_account(None)) == (HOSTED_GUESTS_KEY, "41", None)
    assert read_account(GUEST_KEY, dataflow_id="an-example", viewers_step=True) == GUEST_KEY

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    assert visitors_run(GUEST_KEY) is False
    assert read_account(GUEST_KEY) == GUEST_KEY


def test_a_hosted_guests_python_play_is_theirs_and_derives_in_their_own_folder(client, example, sandbox):
    from utk_curio.backend.app.projects import visitor_copies

    _play(client, VISITOR_A, example, "a")

    sent = sandbox["runs"]["a"]
    assert sent.get("visitor") is True, sorted(sent)
    assert sent["user_key"] == GUEST_KEY
    folder = Path(sent["media_dir"]).parts[-4:-1]
    assert folder == ("visitors", visitor_copies.visitor_of(VISITOR_A), "kept"), sent["media_dir"]


def test_a_hosted_guests_javascript_play_is_theirs(client, example, sandbox):
    resp = client.post("/processJavaScriptCode", data=json.dumps({
        "code": "// # node a\nreturn input_0;", "nodeType": "curio.builtin/js-computation", "input": None,
        "saveOutputDataset": False, "nodeId": "a", "dataflowId": example,
    }), headers=auth_headers(VISITOR_A))
    assert resp.status_code == 200, resp.get_data(as_text=True)

    assert sandbox["runs"]["a"].get("visitor") is True, sorted(sandbox["runs"]["a"])


def test_without_deploy_the_shared_guests_play_is_the_accounts_own(client, example, sandbox, monkeypatch):
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)

    _play(client, VISITOR_A, example, "a")

    assert "visitor" not in sandbox["runs"]["a"], sorted(sandbox["runs"]["a"])


def test_a_hosted_guests_runs_through_a_node_are_theirs_in_both_languages(tmp_curio, monkeypatch):
    """Solve and an agent's Run node run the slice on a thread of their own:
    each node of it, Python and JavaScript, is sent as the hosted guest's,
    and an account's as its own."""
    from utk_curio.backend.app.execution import runner

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    spec = {"dataflow": {
        "nodes": [
            {"id": "a", "type": "curio.builtin/python-computation", "content": "return 1", "goal": ""},
            {"id": "j", "type": "curio.builtin/js-computation", "content": "return input_0;", "goal": ""},
        ],
        "edges": [{"id": "a-j", "source": "a", "target": "j"}],
    }}
    marked = {}
    for key in (GUEST_KEY, "4242"):
        calls = []

        def run(endpoint, payload, calls=calls):
            calls.append((endpoint, payload.get("visitor")))
            return {"stdout": [], "stderr": "", "output": {"path": f"art-{len(calls)}", "dataType": "int"}}

        report = runner.run_through_node(key, "dataflow-1", spec, "j", exec_fn=run, exec_user_key=key)
        assert report["ok"] is True, report
        marked[key] = calls

    assert marked == {
        GUEST_KEY: [("/exec", True), ("/execJs", True)],
        "4242": [("/exec", None), ("/execJs", None)],
    }


def test_a_hosted_guests_notebook_charts_run_as_theirs(client, example, monkeypatch):
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.backend.app.notebooks import charts
    from utk_curio.backend.app.users.models import User

    guest = User.query.filter_by(username=config.CURIO_SHARED_GUEST_USERNAME).one()
    sent = []

    def ask(method, path, **kwargs):
        sent.append(json.loads(kwargs["data"]))
        return _Reply({"stdout": [], "stderr": "", "output": None})

    monkeypatch.setattr(sandbox_client, "sandbox_request", ask)

    specs = charts.altair_specs(
        [{"cell": 0, "code": "chart = alt.Chart()", "last_var": "chart", "names": [], "fields": []}],
        user=guest, session_token=VISITOR_A,
    )

    assert specs == {}
    assert [body.get("visitor") for body in sent] == [True], sent


def test_a_hosted_guests_notebook_chart_specs_are_read_back_for_the_hosted_guests_account(
    client, example, monkeypatch,
):
    """The run that makes a hosted guest's chart specs runs as the hosted
    guests' account, and what it made is read back for that account."""
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.backend.app.notebooks import charts
    from utk_curio.backend.app.users.models import User

    guest = User.query.filter_by(username=config.CURIO_SHARED_GUEST_USERNAME).one()
    spec = {"mark": {"type": "bar"}}
    named = []

    def ask(method, path, **kwargs):
        if path == "/get":
            named.append(kwargs.get("account"))
            return _Reply({"data": {"specs": [spec]}, "dataType": "dict"})
        return _Reply({"stdout": [], "stderr": "", "output": {"path": "art-7", "dataType": "dict"}})

    monkeypatch.setattr(sandbox_client, "sandbox_request", ask)

    specs = charts.altair_specs(
        [{"cell": 0, "code": "chart = alt.Chart()", "last_var": "chart", "names": [], "fields": []}],
        user=guest, session_token=VISITOR_A,
    )

    assert named == [HOSTED_GUESTS_KEY]
    assert specs == {0: spec}


def test_a_read_made_for_a_hosted_guest_names_the_hosted_guests_account(client, example, monkeypatch):
    """``/get``, ``/get-preview`` and ``/raster``, and a read on the example's
    canvas, as a hosted guest asks for them."""
    from utk_curio.backend.app.api import routes as api_routes

    named = []

    def call(method, path, **kwargs):
        named.append(kwargs.get("account"))
        return _Reply({"rows": []})

    monkeypatch.setattr(api_routes, "_sandbox_call", call)

    for path in ("/get", "/get-preview", "/raster", f"/api/projects/{example}/outputs/raster"):
        resp = client.get(path, query_string={"fileName": "a1"}, headers=auth_headers(VISITOR_A))
        resp.get_data()
        resp.close()

    assert named == [HOSTED_GUESTS_KEY] * 4
