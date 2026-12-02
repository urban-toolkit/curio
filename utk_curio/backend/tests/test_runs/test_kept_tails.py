"""What a run on the server and a Play keep of the end of what a node
printed holds no key the run was handed (step 5.37).

The sandbox takes the keys a run was handed out of what its node printed
(``common/redaction.py``). A run's step keeps the end of its stdout and
stderr, which its event and its record say, and so does the runtime
journal's record of each run. A cut that keeps the end of a text can start a
longer word right at a short key the word held only as a part of it, which
then stands alone.

A tab says how a node it ran went: to a run whose node waited for the
canvas, and to the runtime journal, whose record of the node's render its
last failure reads. What it says is what the node showed, which Play's run
printed, and each keeps its start, its escapes and whole pieces read no
further than that start and the longest form of a short key past it.

The keys a text is kept without are looked up with no mark of their use:
a key's last use is a run it was handed.

The sandbox is a fake behind ``node_exec.sandbox_request``, as in
``test_editor_runs.py``, and the keys a run is handed come from a stand-in
for ``node_exec.resolve_secrets``. Each text it answers holds the key only
within a longer word, and its last 4000 and 2000 characters start with it;
what a tab says ends with it at 4000 and 2000 characters.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.short_keys import PLAIN_SHORT, cut_after_it, cut_on_it
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.common import redaction

CODE = "curio.builtin/python-computation"
STDOUT = cut_on_it(9000, 4000, 2000)
STDERR = cut_on_it(9100, 4000, 2000)
#: What a tab says of a node that failed.
REPORT = cut_after_it(6000, 4000, 2000)
#: The code of a node whose run is handed the key, which it names.
NAMES_IT = 'pin = curio_secret("pin")\nreturn pin'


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

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"pin": PLAIN_SHORT})


@pytest.fixture()
def named(monkeypatch):
    """A run of code that names the key is handed it, and no other run is,
    as Play's run is (``node_exec.resolve_secrets``)."""
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(
        node_exec, "resolve_secrets",
        lambda code, user, **_: {"pin": PLAIN_SHORT} if 'curio_secret("pin")' in str(code or "") else {},
    )


@pytest.fixture()
def saved(user_and_token):
    """The short key saved in the account's API Settings, never used yet:
    the store, read as a run reads it, and the key's name there."""
    from utk_curio.backend.app.users import connection_keys

    user, _token = user_and_token
    store_key = connection_keys.storage_key_for(user)
    connection_keys.default_store().put(store_key, "pin", "api.example.org", PLAIN_SHORT)
    assert connection_keys.default_store().get(store_key, "pin").last_used_at is None
    return connection_keys.default_store(), store_key


def _touches(monkeypatch):
    """The names each mark of keys as used marks, in order."""
    from utk_curio.backend.app.users import connection_keys

    touched = []
    mark = connection_keys.ConnectionKeyStore._touch

    def counted(self, user_key, names):
        touched.append(list(names))
        mark(self, user_key, names)

    monkeypatch.setattr(connection_keys.ConnectionKeyStore, "_touch", counted)
    return touched


def _reading(monkeypatch):
    """The length of each text the redactor reads for a value, as written
    and once its escapes are read (``redact_text``, ``_held_name``)."""
    lengths = []
    for name in ("redact_text", "_held_name"):
        def measured(text, *args, _real=getattr(redaction, name), **kwargs):
            lengths.append(len(text or ""))
            return _real(text, *args, **kwargs)

        monkeypatch.setattr(redaction, name, measured)
    return lengths


def _project(client, token, code="return 1"):
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Keyed",
        "spec": {"dataflow": {"name": "Keyed", "nodes": [{"id": "a", "type": CODE, "content": code}],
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
    assert not redaction.holds(REPORT, [PLAIN_SHORT])
    assert redaction.holds(REPORT[:4000], [PLAIN_SHORT]) and redaction.holds(REPORT[:2000], [PLAIN_SHORT])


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


def test_a_run_marks_the_key_its_node_is_handed_used_once(client, user_and_token, sandbox, saved, monkeypatch):
    store, store_key = saved
    touched = _touches(monkeypatch)
    _user, token = user_and_token
    run_id = _run(client, token, _project(client, token, NAMES_IT))
    assert sandbox and sandbox[0].get("secrets") == {"pin": PLAIN_SHORT}

    for name, text in _kept(client, token, run_id).items():
        assert text, name
        assert not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text[:40]!r}"
    assert store.get(store_key, "pin").last_used_at is not None
    assert touched == [["pin"]]


def test_a_step_of_a_run_handed_no_key_keeps_the_last_characters(client, user_and_token, sandbox, monkeypatch):
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import repositories as runs

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {})
    _user, token = user_and_token
    run_id = _run(client, token, _project(client, token))

    for name, text in _kept(client, token, run_id).items():
        assert text == (STDOUT if "stdout" in name else STDERR)[-runs.TAIL_CHARS:], name


def _waiting(client, token, code):
    """A run whose Python node, of *code*, waited for the canvas: an Autark
    compute step, which only the browser makes, feeds it."""
    shade = {"id": "shade", "type": "curio.builtin/autk-grammar",
             "content": json.dumps({"compute": [{"shader": "x"}]})}
    resp = client.post("/api/projects", data=json.dumps({
        "name": "Waits",
        "spec": {"dataflow": {"name": "Waits", "nodes": [shade, {"id": "a", "type": CODE, "content": code}],
                              "edges": [{"id": "shade-a", "source": "shade", "target": "a"}]}},
        "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    run_id = _run(client, token, resp.get_json()["id"])
    assert _said(client, token, run_id)["status"] == "waiting"
    return run_id


def _said(client, token, run_id, answer=None):
    """Node a's step as the run's record says it, or as *answer* does."""
    if answer is None:
        record = client.get(f"/api/runs/{run_id}", headers=auth_headers(token))
        assert record.status_code == 200, record.get_data(as_text=True)
        answer = record.get_json()
    return next(s for s in answer["steps"] if s["nodeId"] == "a")


def _reported(client, token, run_id, message):
    """What node a's step keeps of *message*, which the tab that ran it
    said: as its table holds it, as the answer to the tab says it, and as
    the run's record says it."""
    from utk_curio.backend.app.runs.models import DataflowRunStep
    from utk_curio.backend.extensions import db

    resp = client.post(f"/api/runs/{run_id}/steps/a", data=json.dumps({"status": "error", "message": message}),
                       headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    db.session.rollback()
    return {
        "the step's stderr": DataflowRunStep.query.filter_by(run_id=run_id, node_id="a").one().stderr_tail,
        "the answer's stderr": _said(client, token, run_id, resp.get_json())["stderrTail"],
        "the record's stderr": _said(client, token, run_id)["stderrTail"],
    }


def test_what_a_tab_says_of_a_node_that_waited_for_it_keeps_no_key_a_play_of_it_is_handed(
    client, user_and_token, sandbox, named,
):
    _user, token = user_and_token
    run_id = _waiting(client, token, NAMES_IT)

    for name, text in _reported(client, token, run_id, REPORT).items():
        assert text, name
        assert not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text[-40:]!r}"


def test_what_a_tab_says_of_a_node_handed_no_key_is_kept_from_its_start(client, user_and_token, sandbox, named):
    from utk_curio.backend.app.runs import repositories as runs

    _user, token = user_and_token
    run_id = _waiting(client, token, "return 1")

    for name, text in _reported(client, token, run_id, REPORT).items():
        assert text == REPORT[:runs.TAIL_CHARS], name


def _render_failed(client, token, user, code, message=REPORT):
    """What the runtime journal keeps of *message*, which a tab said of node
    a's failure, *code* on it: its render's record, and its last failure."""
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.projects.services import _user_dir_key

    project_id = _project(client, token)
    resp = client.post("/nodeRuntime", data=json.dumps({
        "dataflowId": project_id, "nodeId": "a", "status": "error", "message": message, "code": code,
    }), headers=auth_headers(token))
    assert resp.status_code == 204, resp.get_data(as_text=True)
    key = _user_dir_key(user)
    return {
        "the render's record": runtime_journal.read_render_record(key, project_id, "a")["stderrTail"],
        "the last failure": runtime_journal.last_failure(key, project_id, "a")["stderr"],
    }


def test_what_a_tab_says_of_a_nodes_failure_keeps_no_key_a_play_of_it_is_handed(client, user_and_token, named):
    user, token = user_and_token

    for name, text in _render_failed(client, token, user, NAMES_IT).items():
        assert text, name
        assert not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text[-40:]!r}"


def test_what_a_tab_says_of_the_failure_of_a_node_handed_no_key_is_kept_from_its_start(
    client, user_and_token, named,
):
    from utk_curio.backend.app.execution import runtime_journal

    user, token = user_and_token

    for name, text in _render_failed(client, token, user, "return 1").items():
        assert text == REPORT[:runtime_journal.BROWSER_MESSAGE_CHARS], name


def test_what_a_tab_says_of_a_node_marks_no_key_used(client, user_and_token, sandbox, saved):
    store, store_key = saved
    user, token = user_and_token
    run_id = _waiting(client, token, NAMES_IT)
    assert store.get(store_key, "pin").last_used_at is None

    kept = {**_reported(client, token, run_id, REPORT), **_render_failed(client, token, user, NAMES_IT)}
    for name, text in kept.items():
        assert text, name
        assert not redaction.holds(text, [PLAIN_SHORT]), f"{name}: {text[-40:]!r}"
    assert store.get(store_key, "pin").last_used_at is None


def test_what_a_tab_says_is_kept_from_its_start_however_long_it_is(
    client, user_and_token, sandbox, named, monkeypatch,
):
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.runs import repositories as runs

    user, token = user_and_token
    run_id = _waiting(client, token, NAMES_IT)
    # A long report whose every line a reading changes.
    message = "GET /a?q=v%20 1&r=+2\n" * 150_000
    lengths = _reading(monkeypatch)

    for name, text in _reported(client, token, run_id, message).items():
        assert text == message[:runs.TAIL_CHARS], name
    for name, text in _render_failed(client, token, user, NAMES_IT, message).items():
        assert text == message[:runtime_journal.BROWSER_MESSAGE_CHARS], name
    # Its escapes and whole pieces read no further than its start and the
    # longest form of the key.
    reach = max(len(form) for form in redaction.written_forms(PLAIN_SHORT))
    bound = max(runs.TAIL_CHARS, runtime_journal.BROWSER_MESSAGE_CHARS) + reach
    assert lengths and all(length <= bound for length in lengths), max(lengths or [0])


def test_a_tabs_report_settles_its_step_when_its_dataflow_cannot_be_read(
    client, user_and_token, sandbox, named, monkeypatch,
):
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.runs.models import DataflowRunStep
    from utk_curio.backend.extensions import db

    _user, token = user_and_token
    run_id = _waiting(client, token, NAMES_IT)

    def unreadable(*_args, **_kwargs):
        raise OSError("the dataflow cannot be read")

    monkeypatch.setattr(dataflow_docs, "read", unreadable)
    resp = client.post(f"/api/runs/{run_id}/steps/a", data=json.dumps({"status": "error", "message": REPORT}),
                       headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    db.session.rollback()
    step = DataflowRunStep.query.filter_by(run_id=run_id, node_id="a").one()
    said = _said(client, token, run_id, resp.get_json())
    assert step.status == said["status"] == "error"
    assert not step.stderr_tail and not said["stderrTail"]
