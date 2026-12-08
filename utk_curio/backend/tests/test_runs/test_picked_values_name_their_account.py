"""The value an input holds for a dataset widget it picks is read for the
account the run that picks it is made for, as the run itself is: Run All on
the server reads it for the account that runs it, and for an editor the
dataflow's owner invited, for him, then her; a dashboard viewer's run, for
the dataflow's owner, whoever views it; an agent's run through a node, for
the account it runs for, and for an editor she invited, for him, then her.
The backend names that account in the ``X-Curio-Account`` header of the read
(``sandbox_client.sandbox_request``), and the sandbox makes the read as that
account's system account.

The sandbox is the fake of ``test_picked_dataset_runs`` or
``test_picked_dataset_dashboard`` behind ``node_exec.sandbox_request``, but
each ``/get`` goes through the backend's own client of the sandbox, whose
HTTP calls a stand-in answers with that fake, so each read's header is the
one the backend sends.
"""
from __future__ import annotations

import json
import types

import pytest

from utk_curio.backend.tests.test_runs import test_picked_dataset_dashboard as dashboard_case
from utk_curio.backend.tests.test_runs import test_picked_dataset_runs as runs_case

#: The header a read names its account in, then the owners it reads for.
ACCOUNT_HEADER = "X-Curio-Account"


class _Heard:
    """*fake*, a test's sandbox, with each ``/get`` sent through the
    backend's own client of the sandbox (``sandbox_client.sandbox_request``)
    and answered by *fake*: the account each names, in order, in
    :attr:`accounts`, None for a read that names none."""

    def __init__(self, fake, monkeypatch):
        from utk_curio.backend.app.execution import sandbox_client
        from utk_curio.common.kept_sessions import SESSION_HEADER

        self.fake = fake
        self.accounts = []
        self._client = sandbox_client.sandbox_request

        def get(url, timeout=None, **kwargs):
            headers = kwargs.get("headers") or {}
            self.accounts.append(headers.get(ACCOUNT_HEADER))
            params = {**(kwargs.get("params") or {}), "sessionId": headers.get(SESSION_HEADER)}
            return fake("get", "/get", params=params)

        monkeypatch.setattr(sandbox_client._sandbox_session, "get", get)

    def __call__(self, method, path, **kwargs):
        if path == "/get":
            return self._client(method, path, **kwargs)
        return self.fake(method, path, **kwargs)


@pytest.fixture(autouse=True)
def _signed_in_instance(monkeypatch):
    """An instance with sign-in behind one proxy, where a visitor's dashboard
    runs, as ``test_picked_dataset_dashboard`` runs it."""
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    monkeypatch.setattr(config, "CURIO_PROXY_HOPS", 1)


@pytest.fixture()
def app(_signed_in_instance, app):
    """test_runs' app, built once the instance above is set."""
    return app


@pytest.fixture()
def run_all(monkeypatch):
    """``test_picked_dataset_runs``' sandbox, its reads heard."""
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    heard = _Heard(runs_case.FakeSandbox(), monkeypatch)
    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", heard)
    monkeypatch.setattr(
        "utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts.wrapped_names",
        lambda art_id, saved_path=None: [],
    )
    return heard


@pytest.fixture()
def dashboard(monkeypatch):
    """``test_picked_dataset_dashboard``'s sandbox, its reads heard, and the
    dashboard's saved outputs: none, so its run makes every one."""
    from utk_curio.backend import config
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.runs import jobs, viewer

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    viewer.reset()
    fake = dashboard_case.FakeSandbox()
    heard = _Heard(fake, monkeypatch)
    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", heard)
    monkeypatch.setattr("utk_curio.backend.app.runs.viewer.sandbox_request", fake)
    monkeypatch.setattr("utk_curio.backend.app.runs.kept.sandbox_request", fake)
    monkeypatch.setattr(
        "utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts.wrapped_names",
        lambda art_id, saved_path=None: [],
    )
    monkeypatch.setattr(
        viewer, "_saved_state", lambda user_key, project_id: (storage.read_spec(user_key, project_id), []),
    )
    return heard


def _invited(client, db, owner_token, dataflow):
    """bob, an editor the owner of *dataflow* invited, and his sign-in."""
    from utk_curio.backend.tests.test_projects.test_reads_name_their_account import _another_account

    editor, token = _another_account(db, "bob")
    invited = client.post(
        f"/api/projects/{dataflow}/editors", data=json.dumps({"username": "bob"}),
        headers=runs_case._auth(owner_token),
    )
    assert invited.status_code == 201, invited.get_data(as_text=True)
    return editor, token


def test_run_alls_picked_value_is_read_for_the_account_that_runs_it(client, user_and_token, run_all):
    owner, token = user_and_token
    dataflow = runs_case._create(client, token)

    steps = runs_case._steps(client, token, dataflow)

    assert steps["load"]["status"] == "ok", steps["load"].get("stderrTail")
    assert run_all.accounts == [str(owner.id)]


def test_an_invited_editors_run_reads_its_picked_value_for_him_then_the_owner(client, db, user_and_token, run_all):
    owner, owner_token = user_and_token
    dataflow = runs_case._create(client, owner_token)
    editor, editor_token = _invited(client, db, owner_token, dataflow)

    steps = runs_case._steps(client, editor_token, dataflow)

    assert steps["load"]["status"] == "ok", steps["load"].get("stderrTail")
    assert run_all.accounts == [f"{editor.id},{owner.id}"]


def test_a_dashboard_viewers_picked_value_is_read_for_the_dataflows_owner(client, user_and_token, dashboard):
    """A viewer with no account changes the camera: the run that picks the
    dataset reads the camera for the owner, whose account its runs run as."""
    owner, token = user_and_token
    dataflow = dashboard_case._create(client, token)

    dashboard_case._run(client, dataflow, {"settings": {"camera": "W065"}})

    loads = [body for node_id, body in dashboard.fake.runs if node_id == "load"]
    assert len(loads) == 1, f"the loader did not run; the steps that ran: {[n for n, _ in dashboard.fake.runs]}"
    assert dashboard.accounts == [str(owner.id)]


class _Reply:
    """The sandbox's answer to a read of a dict output, streamed."""

    status_code = 200
    ok = True

    def __init__(self, body):
        self._text = json.dumps(body)

    def iter_content(self, chunk_size=1):
        yield self._text.encode("utf-8")

    def close(self):
        pass


def _agents_spec():
    """Settings feeding Load, whose Data widget Settings' camera picks, as
    ``test_picked_dataset_runs`` holds them."""
    return {"dataflow": {"nodes": runs_case._nodes(), "edges": list(runs_case.EDGES)}}


@pytest.mark.parametrize("acting, expected", [
    (None, "4242"),
    (types.SimpleNamespace(id=77, is_guest=False, username="bob"), "77,4242"),
], ids=["the-account-it-runs-for", "an-editor-the-owner-invited"])
def test_an_agents_run_through_a_node_reads_its_picked_value_for_the_account_it_runs_for(
    tmp_curio, monkeypatch, acting, expected,
):
    """The run of a slice through Load (``runner.run_through_node``, an
    agent's validation): the camera is read for the account the run is for,
    the owner's key ``4242`` after an editor's she invited."""
    from utk_curio.backend.app.execution import runner, sandbox_client

    heard = []

    def get(url, timeout=None, **kwargs):
        heard.append((kwargs.get("headers") or {}).get(ACCOUNT_HEADER))
        return _Reply({"data": {"camera": "W042"}, "dataType": "dict", "filename": "art-settings"})

    def run(endpoint, payload):
        node = payload["code"].split("# node ", 1)[1].split("\n", 1)[0]
        kind = "dict" if node == "settings" else "dataframe"
        return {"stdout": [], "stderr": "", "output": {"path": f"art-{node}", "dataType": kind}}

    monkeypatch.setattr(sandbox_client._sandbox_session, "get", get)

    report = runner.run_through_node(
        "4242", "p-picks", _agents_spec(), "load",
        exec_fn=run, exec_user_key="4242", acting_user=acting, session_id="validation-1",
    )

    assert report["ok"] is True, report
    assert heard == [expected]
