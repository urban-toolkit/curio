"""What a run on the server and a Play keep of the end of what a node
printed holds no key the run was handed (step 5.37).

The sandbox takes the keys a run was handed out of what its node printed
(``common/redaction.py``). A run's step keeps the end of its stdout and
stderr, which its event and its record say, and so does the runtime
journal's record of each run. A cut that keeps the end of a text can start a
longer word right at a short key the word held only as a part of it, which
then stands alone.

The sandbox is a fake behind ``node_exec.sandbox_request``, as in
``test_editor_runs.py``, and the keys a run is handed come from a stand-in
for ``node_exec.resolve_secrets``. Each text it answers holds the key only
within a longer word, and its last 4000 and 2000 characters start with it.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT, cut_on_it
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.common import redaction

CODE = "curio.builtin/python-computation"
STDOUT = cut_on_it(9000, 4000, 2000)
STDERR = cut_on_it(9100, 4000, 2000)


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


@pytest.fixture()
def sandbox(monkeypatch):
    """A node's run fails, having printed STDOUT and written STDERR; what a
    kept run made is forgotten."""
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs, kept

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    runs = []

    def run(method, path, **kwargs):
        runs.append(json.loads(kwargs["data"]))
        return _Reply({"stdout": [STDOUT], "stderr": STDERR, "output": {"path": "", "dataType": "str"}})

    def sessions(method, path, **kwargs):
        return _Reply({"forgotten": len(json.loads(kwargs["data"])["sessionIds"])})

    monkeypatch.setattr("utk_curio.backend.app.execution.node_exec.sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    return runs


@pytest.fixture()
def keyed(monkeypatch):
    """Every run is handed the short key, as the run of a node that names
    it is."""
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user: {"pin": PLAIN_SHORT})


def _project(client, token):
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Keyed",
        "spec": {"dataflow": {"name": "Keyed", "nodes": [{"id": "a", "type": CODE, "content": "return 1"}],
                              "edges": []}},
        "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _run(client, token, project_id):
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    resp = client.post(f"/api/projects/{project_id}/runs", data=json.dumps({}), headers=auth_headers(token))
    assert resp.status_code == 202, resp.get_data(as_text=True)
    run_id = resp.get_json()["id"]
    job = jobs.REGISTRY.get_job(run_id)
    job.thread.join(timeout=30)
    assert not job.thread.is_alive()
    # End this thread's read, so it sees what the run's threads committed.
    db.session.rollback()
    return run_id


def _kept(client, token, run_id):
    """Each text the run kept of its step's output: as its table holds it,
    as the run's record says it, and as the step's event says it."""
    from utk_curio.backend.app.runs.models import DataflowRunStep

    step = DataflowRunStep.query.filter_by(run_id=run_id, node_id="a").one()
    record = client.get(f"/api/runs/{run_id}", headers=auth_headers(token))
    assert record.status_code == 200, record.get_data(as_text=True)
    said = next(s for s in record.get_json()["steps"] if s["nodeId"] == "a")
    stream = client.get(f"/api/runs/{run_id}/stream", headers=auth_headers(token)).get_data(as_text=True)
    finished = [
        json.loads(block.split("data: ", 1)[1]) for block in stream.strip().split("\n\n")
        if block.startswith("event: step_finished")
    ]
    event = next(e for e in finished if e.get("nodeId") == "a")
    return {
        "the step's stdout": step.stdout_tail, "the step's stderr": step.stderr_tail,
        "the record's stdout": said["stdoutTail"], "the record's stderr": said["stderrTail"],
        "the event's stdout": event.get("stdoutTail"), "the event's stderr": event.get("stderrTail"),
    }


def test_each_text_holds_the_key_only_within_a_longer_word():
    for text in (STDOUT, STDERR):
        assert not redaction.holds(text, [PLAIN_SHORT])
        assert redaction.holds(text[-4000:], [PLAIN_SHORT]) and redaction.holds(text[-2000:], [PLAIN_SHORT])


def test_a_runs_step_keeps_no_key_its_run_was_handed(client, user_and_token, sandbox, keyed):
    _user, token = user_and_token
    run_id = _run(client, token, _project(client, token))
    assert sandbox and sandbox[0].get("secrets") == {"pin": PLAIN_SHORT}

    for name, text in _kept(client, token, run_id).items():
        assert text, name
        assert not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text[:40]!r}"


def test_the_journal_keeps_no_key_a_play_was_handed(client, user_and_token, sandbox, keyed):
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    project_id = _project(client, token)
    response = client.post("/processPythonCode", data=json.dumps({
        "code": "    return 1\n", "nodeType": "PYTHON_COMPUTATION", "nodeId": "a", "dataflowId": project_id,
        "input": {"path": "", "dataType": "str"}, "saveOutputDataset": False,
    }), headers=auth_headers(token))
    assert response.status_code == 200, response.get_data(as_text=True)

    record = runtime_journal.read_record(_user_dir_key(user), project_id, "a")
    for name in ("stdoutTail", "stderrTail"):
        assert record[name], name
        assert not redaction.holds(record[name], [PLAIN_SHORT]), f"{name}: {record[name][:40]!r}"


def test_a_step_of_a_run_handed_no_key_keeps_the_last_characters(client, user_and_token, sandbox, monkeypatch):
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import repositories as runs

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user: {})
    _user, token = user_and_token
    run_id = _run(client, token, _project(client, token))

    for name, text in _kept(client, token, run_id).items():
        assert text == (STDOUT if "stdout" in name else STDERR)[-runs.TAIL_CHARS:], name
