"""What happens as a run starts, before its first node runs.

Before its first node, a run's thread reads which nodes it saves whatever
their own toggles say (``runs/service.py``'s ``_run_thread``, through
``save_policy.saved_source_node_ids``). Each test stops or fails that read
on the run's thread (:class:`_FirstRead`):

- a Stop right after the start, as the canvas sends one when its play is
  stopped while it starts (``useServerRun.ts``), stops the run. On main the
  run's cancel flag was made only after that read, so the Stop was refused
  409, "This run is not going.", while the run went on and ran every node;
- a run whose read fails ends ``failed``, saying why, and counts in the
  Usage tab. On main the read raised before the thread's ``try``, so the
  record said ``queued`` until the next restart, and the run counted nowhere.

The sandbox is a fake behind ``node_exec.sandbox_request`` and
``kept.sandbox_request``; the database is a file (``test_runs/conftest.py``).
"""
from __future__ import annotations

import json
import re
import threading

import pytest

CODE = "curio.builtin/python-computation"
#: What names a node in the code the sandbox is sent, which carries no id.
NODE_MARK = re.compile(r"# node (\S+)")
#: The longest a test waits for a run's thread, or a held one waits for the test.
GATE_SECONDS = 30
#: How a dataflow run's thread is named (``JobRegistry.run``).
RUN_THREAD = "run-job-run-"


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


class _Sandbox:
    """Answers each node's ``/exec`` with an artifact named after the node.
    :attr:`sent` is every node sent to run, in order."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sent: list[str] = []
        self.made: dict = {}

    def __call__(self, method, path, **kwargs):
        if path not in ("/exec", "/execJs"):
            return _Reply({})
        body = json.loads(kwargs["data"])
        node = NODE_MARK.search(body["code"]).group(1)
        with self.lock:
            self.sent.append(node)
            made = f"art-{node}-{len(self.sent)}"
            self.made[body["session_id"]] = made
        return _Reply({"stdout": [f"ran {node}"], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(self, method, path, **kwargs):
        """``/artifact-sessions/describe`` and ``/forget``: what each session made."""
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            with self.lock:
                return _Reply({"sessions": {s: {"bytes": 10, "ids": [self.made.get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})


class _FirstRead:
    """``save_policy.saved_source_node_ids``, its first call on a run's
    thread stopped there until :meth:`release`, or failing with *fails* when
    one is given. Every other call goes through."""

    def __init__(self, read, fails: Exception | None = None):
        self._read = read
        self._fails = fails
        self._lock = threading.Lock()
        self._taken = False
        self._gate = threading.Event()
        #: Set once a run's thread made the read.
        self.reached = threading.Event()

    def release(self):
        self._gate.set()

    def __call__(self, *args, **kwargs):
        with self._lock:
            first = not self._taken and threading.current_thread().name.startswith(RUN_THREAD)
            if first:
                self._taken = True
        if first:
            self.reached.set()
            if self._fails is not None:
                raise self._fails
            self._gate.wait(timeout=GATE_SECONDS)
        return self._read(*args, **kwargs)


@pytest.fixture()
def sandbox(monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.runs import jobs, kept

    # Nothing is installed: the fake artifacts are not files.
    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    fake = _Sandbox()
    monkeypatch.setattr(node_exec, "sandbox_request", fake)
    monkeypatch.setattr(kept, "sandbox_request", fake.sessions)
    yield fake
    # Every run's thread ends before its database goes.
    for job in jobs.REGISTRY.live_jobs():
        if job.thread is not None:
            job.thread.join(timeout=GATE_SECONDS)
    jobs.REGISTRY.reset()


def _first_read(monkeypatch, fails: Exception | None = None) -> _FirstRead:
    from utk_curio.backend.app.execution import save_policy

    read = _FirstRead(save_policy.saved_source_node_ids, fails)
    monkeypatch.setattr(save_policy, "saved_source_node_ids", read)
    return read


@pytest.fixture()
def held_read(sandbox, monkeypatch):
    """The first read of a run's thread, stopped until the test releases it."""
    read = _first_read(monkeypatch)
    yield read
    read.release()


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _node(node_id):
    return {"id": node_id, "type": CODE, "content": f"# node {node_id}\nreturn input_0"}


def _edge(source, target):
    return {"id": f"{source}-{target}", "source": source, "target": target}


def _create(client, token, nodes, edges=(), name="As a run starts"):
    dataflow = {"name": name, "nodes": list(nodes), "edges": list(edges)}
    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "spec": {"dataflow": dataflow}, "outputs": [],
    }), headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _started(client, token, project_id, **body) -> str:
    resp = client.post(f"/api/projects/{project_id}/runs", data=json.dumps(body), headers=_auth(token))
    assert resp.status_code == 202, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _record(client, token, run_id) -> dict:
    from utk_curio.backend.extensions import db

    # End this thread's read, so it sees what the runs' threads committed.
    db.session.rollback()
    resp = client.get(f"/api/runs/{run_id}", headers=_auth(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _ended(client, token, run_id) -> dict:
    """*run_id*'s record, once its thread has ended."""
    from utk_curio.backend.app.runs import jobs

    job = jobs.REGISTRY.get_job(run_id)
    assert job is not None, f"no job holds run {run_id}"
    job.thread.join(timeout=GATE_SECONDS)
    assert not job.thread.is_alive(), f"run {run_id} did not end"
    return _record(client, token, run_id)


def test_a_stop_right_after_the_start_stops_the_run_before_its_first_node(
    client, user_and_token, sandbox, held_read,
):
    """The canvas stops a play while it starts: it sends the Stop as soon as
    the start answers (``useServerRun.ts``), before the run's thread has run
    a node. The Stop is taken, and the run ends cancelled with no node run."""
    from utk_curio.backend.app.runs import jobs

    _user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _node("b")], [_edge("a", "b")])
    run_id = _started(client, token, project_id)
    try:
        assert held_read.reached.wait(GATE_SECONDS), "the run's thread never made its first read"
        stop = client.post(f"/api/runs/{run_id}/cancel", headers=_auth(token))
        assert stop.status_code == 202, (
            "a Stop right after the run's start was refused while the run went on: "
            f"{stop.status_code} {stop.get_data(as_text=True)}"
        )
    finally:
        held_read.release()
    run = _ended(client, token, run_id)
    assert run["status"] == "cancelled", run
    assert {step["nodeId"]: step["status"] for step in run["steps"]} == {"a": "cancelled", "b": "cancelled"}
    assert sandbox.sent == [], f"the stopped run ran {sandbox.sent}"
    assert jobs.existing_cancel_flag(run_id) is None, "the run's cancel flag outlived the run"


def test_a_run_whose_first_read_fails_ends_failed_saying_why(client, user_and_token, sandbox, monkeypatch):
    """A run that cannot read which nodes it saves ends ``failed``, its
    record saying why, and counts once in the Usage tab, failed. Its
    dataflow then runs again."""
    from utk_curio.backend.app.monitor import usage

    counted = []
    record = usage.record

    def _counting(key, **fields):
        if key == "run":
            counted.append(fields.get("failed"))
        return record(key, **fields)

    monkeypatch.setattr(usage, "record", _counting)
    _user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    read = _first_read(monkeypatch, RuntimeError("the nodes to save could not be read"))

    run = _ended(client, token, _started(client, token, project_id))

    assert read.reached.is_set(), "the run's thread never made its first read"
    assert run["status"] == "failed", f"a run whose first read failed was left {run['status']!r}: {run}"
    assert "RuntimeError: the nodes to save could not be read" in (run["error"] or ""), run
    assert counted == [True], f"the run counted in the Usage tab as {counted}"
    assert sandbox.sent == []
    again = _ended(client, token, _started(client, token, project_id))
    assert again["status"] == "succeeded", again
    assert sandbox.sent == ["a"]
