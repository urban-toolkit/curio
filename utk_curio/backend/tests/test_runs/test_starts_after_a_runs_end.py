"""A run whose record says it ended holds nothing any more: its dataflow runs
again, and it counts no more among its account's runs at once.

On main a run's thread wrote the run's end in its record (``runs/service.py``'s
``_run_thread``), then told its followers that end, and only then let the job
go (``common/job_registry.py``'s ``_end``), which freed its key, the
dataflow, and its place among its account's runs. A start in between was
refused, naming a run whose record already said it ended:

- a play right after a run: the canvas ends a run as its last step lands,
  waits for the run's record to say it ended, and starts again, and each
  start was refused while the record said ``succeeded``, so the tab followed
  the ended run and the played node ran nothing;
- a start of another dataflow, the account at its cap of runs at once (429).

The thread now lets go of the dataflow and of the run's place before it
writes that end (``JobRegistry.let_go``), as the run finishes and as it stops
on an error. The job stays live until the thread ends it, so its followers
still hear its last events and its end.

Each test of a run stops its thread right after it wrote its end
(``runs/repositories.update_run``, :class:`_HeldEnd`), the end of a run that
finished or of one that stopped on an error, and starts a run then. The last
tests let a job go on a registry of their own, whose place in its user's cap
is a fake that counts each give-back (:class:`_Place`).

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
    """Answers each node's ``/exec`` with an artifact named after the node and
    its turn, as the store names every run's output anew, which is all its
    session made. A node named in :attr:`hold` runs until :meth:`release`.
    :attr:`sent` is every node sent to run, in order."""

    def __init__(self):
        self.lock = threading.Lock()
        self._arrived = threading.Condition(self.lock)
        self._gate = threading.Event()
        self.hold: set = set()
        self.sent: list[str] = []
        self.made: dict = {}

    def release(self):
        self._gate.set()

    def reached(self, nodes, timeout) -> bool:
        """Whether every node of *nodes* was sent to run within *timeout* seconds."""
        with self._arrived:
            return self._arrived.wait_for(lambda: set(nodes) <= set(self.sent), timeout=timeout)

    def __call__(self, method, path, **kwargs):
        if path not in ("/exec", "/execJs"):
            return _Reply({})
        body = json.loads(kwargs["data"])
        node = NODE_MARK.search(body["code"]).group(1)
        with self._arrived:
            self.sent.append(node)
            made = f"art-{node}-{len(self.sent)}"
            self.made[body["session_id"]] = made
            self._arrived.notify_all()
        if node in self.hold:
            self._gate.wait(timeout=GATE_SECONDS)
        return _Reply({"stdout": [f"ran {node}"], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(self, method, path, **kwargs):
        """``/artifact-sessions/describe`` and ``/forget``: what each session made."""
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            with self.lock:
                return _Reply({"sessions": {s: {"bytes": 10, "ids": [self.made.get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})


class _HeldEnd:
    """``runs/repositories.update_run``, the first run that writes its end
    stopped right after that write, on its own thread, until :meth:`release`:
    its record says it ended, and its thread has not gone on to its job's
    end. Every other write goes through."""

    def __init__(self, write):
        self._write = write
        self._lock = threading.Lock()
        self._gate = threading.Event()
        #: The run stopped at its end, once one wrote it.
        self.run_id = None
        self.reached = threading.Event()

    def release(self):
        self._gate.set()

    def __call__(self, run_id, **fields):
        from utk_curio.backend.app.runs.models import ACTIVE_RUN_STATUSES

        written = self._write(run_id, **fields)
        ended = fields.get("status") is not None and fields["status"] not in ACTIVE_RUN_STATUSES
        with self._lock:
            stop = ended and self.run_id is None
            if stop:
                self.run_id = run_id
        if stop:
            self.reached.set()
            self._gate.wait(timeout=GATE_SECONDS)
        return written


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
    fake.release()
    # Every run's thread ends before its database goes.
    for job in jobs.REGISTRY.live_jobs():
        if job.thread is not None:
            job.thread.join(timeout=GATE_SECONDS)
    jobs.REGISTRY.reset()


@pytest.fixture()
def held_end(sandbox, monkeypatch):
    """The first run that writes its end, stopped right after it (:class:`_HeldEnd`)."""
    from utk_curio.backend.app.runs import repositories

    held = _HeldEnd(repositories.update_run)
    monkeypatch.setattr(repositories, "update_run", held)
    yield held
    held.release()


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _node(node_id):
    return {"id": node_id, "type": CODE, "content": f"# node {node_id}\nreturn input_0"}


def _edge(source, target):
    return {"id": f"{source}-{target}", "source": source, "target": target}


def _create(client, token, nodes, edges=(), name="Starts after an end"):
    dataflow = {"name": name, "nodes": list(nodes), "edges": list(edges)}
    resp = client.post("/api/projects", data=json.dumps({
        "name": name, "spec": {"dataflow": dataflow}, "outputs": [],
    }), headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _start(client, token, project_id, **body):
    return client.post(f"/api/projects/{project_id}/runs", data=json.dumps(body), headers=_auth(token))


def _started(client, token, project_id, **body) -> str:
    resp = _start(client, token, project_id, **body)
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


def test_a_play_right_after_a_run_wrote_its_end_runs_and_reuses_what_that_run_kept(
    client, user_and_token, sandbox, held_end,
):
    """The canvas plays a node right after the run before it ended, once
    that run's record says it ended. The play starts a run of its own, of
    its own node, rather than be refused naming the run that ended; the
    step above its node reuses what that run kept, which stays kept. The run
    that ended is live until its thread ends it: a tab that follows it from
    before then hears the rest of it, its end last."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _user, token = user_and_token
    project_id = _create(client, token, [_node("a"), _node("b")], [_edge("a", "b")])
    first = _started(client, token, project_id, target="a")
    try:
        assert held_end.reached.wait(GATE_SECONDS), "the played run never wrote its end"
        assert held_end.run_id == first
        ended = _record(client, token, first)
        assert ended["status"] == "succeeded"
        assert ended["live"] is True, "the run was live no more while its thread had its end yet to tell"
        job = jobs.REGISTRY.get_job(first)
        # Followed from now: a follower is taken at its first item.
        follower = jobs.REGISTRY.subscribe(job)
        heard = [next(follower)]

        again = _start(client, token, project_id, target="b")
        assert again.status_code == 202, (
            "a play was refused, though the record of the dataflow's last run said it had ended: "
            f"{again.status_code} {again.get_data(as_text=True)}"
        )
        played = again.get_json()
        assert played["id"] != first and played["targetNodeId"] == "b", played
        second = _ended(client, token, played["id"])
    finally:
        held_end.release()
    assert _ended(client, token, first)["status"] == "succeeded"
    # Its thread ended: its follower has every item left, then stops.
    heard += list(follower)
    assert heard[-1][0] == "run_finished", f"the run's follower heard no end last: {heard}"
    assert heard == list(job.events), "the run's follower missed some of its events"

    assert second["status"] == "succeeded", second
    steps = {step["nodeId"]: step for step in second["steps"]}
    assert steps["a"]["reusedMadeAt"], "the play ran a again rather than reuse what the run before it kept"
    assert steps["b"]["reusedMadeAt"] is None, "the play reused the node it was asked to run"
    assert sandbox.sent == ["a", "b"]
    kept = KeptStepOutput.query.filter_by(project_id=project_id, node_id="a").all()
    assert [(entry.output_path, entry.replaced_at) for entry in kept] == [("art-a-1", None)], (
        "what the run before the play kept of a is gone or replaced"
    )


def test_a_play_right_after_a_run_that_stopped_on_an_error_wrote_its_end_runs(
    client, user_and_token, sandbox, held_end, monkeypatch,
):
    """A run whose thread stops on an error, here as it records a step,
    writes that it failed. A play right after that record says so starts a
    run of its own rather than be refused naming the run that failed."""
    from utk_curio.backend.app.runs import service

    record_step = service._record_step
    broke: list = []

    def _breaks_once(*args, **kwargs):
        if not broke:
            broke.append(True)
            raise RuntimeError("the step could not be recorded")
        return record_step(*args, **kwargs)

    monkeypatch.setattr(service, "_record_step", _breaks_once)
    _user, token = user_and_token
    project_id = _create(client, token, [_node("a")])
    first = _started(client, token, project_id)
    try:
        assert held_end.reached.wait(GATE_SECONDS), "the run that stopped on an error never wrote its end"
        assert held_end.run_id == first
        assert _record(client, token, first)["status"] == "failed"

        again = _start(client, token, project_id)
        assert again.status_code == 202, (
            "a play was refused, though the record of the dataflow's last run said it had failed: "
            f"{again.status_code} {again.get_data(as_text=True)}"
        )
        second = _ended(client, token, again.get_json()["id"])
    finally:
        held_end.release()
    failed = _ended(client, token, first)
    assert failed["status"] == "failed", failed
    assert "RuntimeError: the step could not be recorded" in (failed["error"] or ""), failed
    assert second["status"] == "succeeded", second


@pytest.mark.parametrize("counted", ["in-this-process", "shared-count"])
def test_a_run_that_wrote_its_end_counts_no_more_against_its_accounts_cap(
    client, user_and_token, sandbox, held_end, monkeypatch, counted,
):
    """An account runs at most ``MAX_ACTIVE_RUNS_PER_USER`` dataflows at once.
    With all but one of them going and the last one's record saying it
    ended, a start of another dataflow runs rather than be refused as past
    the cap. One backend process counts an account's runs in its memory
    (``in-this-process``); a start of several counts them in a file every
    process reads (``shared_budgets.Places``), which ``shared-count`` counts
    from, in this one process."""
    from utk_curio.backend.app.runs import jobs

    if counted == "shared-count":
        monkeypatch.setattr(jobs.REGISTRY, "_capped_across_processes", lambda: True)
    cap = jobs.MAX_ACTIVE_RUNS_PER_USER
    _user, token = user_and_token
    slow = [f"slow-{n}" for n in range(cap - 1)]
    going = [_create(client, token, [_node(node)], name=f"Going {node}") for node in slow]
    ending = _create(client, token, [_node("quick")], name="Ending")
    third = _create(client, token, [_node("next")], name="Another")
    sandbox.hold = set(slow)
    runs = [_started(client, token, project_id) for project_id in going]
    try:
        assert sandbox.reached(slow, GATE_SECONDS), "the going runs' nodes never reached the sandbox"
        runs.append(_started(client, token, ending))
        assert held_end.reached.wait(GATE_SECONDS), "the ending run never wrote its end"
        assert held_end.run_id == runs[-1]
        assert _record(client, token, runs[-1])["status"] == "succeeded"

        started = _start(client, token, third)
        assert started.status_code == 202, (
            f"with {cap - 1} run(s) going and one whose record said it had ended, another dataflow's "
            f"start was refused: {started.status_code} {started.get_data(as_text=True)}"
        )
        runs.append(started.get_json()["id"])
    finally:
        sandbox.release()
        held_end.release()
    assert [_ended(client, token, run_id)["status"] for run_id in runs] == ["succeeded"] * (cap + 1)


class _Place:
    """A job's place in the bounds it counts in across processes
    (``shared_budgets.Place``), which counts each give-back, the first one
    failing when it *fails*, as a write of the places' file can."""

    def __init__(self, fails: bool = False):
        self.fails = fails
        self.given_back = 0

    def release(self):
        self.given_back += 1
        if self.fails and self.given_back == 1:
            raise OSError("the places' file could not be written")


def _registry():
    """A registry of its own whose user's cap is one job, so a job counts in
    its user's group."""
    from utk_curio.backend.app.common.job_registry import JobRegistry

    return JobRegistry(name="let-go", kinds=("work",), max_active_per_user=1, finished_ttl_seconds=60,
                       max_events=50, busy_message="busy", cap_message="capped")


@pytest.mark.parametrize("fails", [False, True], ids=["given-back", "give-back-fails"])
def test_a_job_that_lets_go_gives_its_place_back_once_and_its_follower_hears_the_rest(caplog, fails):
    """A job its thread drives lets go (``JobRegistry.let_go``) twice: its
    key and its place in its user's cap are free at once, the place given
    back once, as its end gives back only what it still holds, and a
    give-back that fails is logged. It is live until its thread ends it,
    and a follower from before hears the rest of it, then its end."""
    import logging

    registry = _registry()
    job = registry.register(user_key="u", project_id="p", key="k", kind="work", job_id="lets-go")
    place = _Place(fails)
    job.place = place
    followed, let_go, looked = threading.Event(), threading.Event(), threading.Event()

    def _events():
        yield "first", {}
        followed.wait(GATE_SECONDS)
        registry.let_go(job.job_id)
        registry.let_go(job.job_id)
        let_go.set()
        looked.wait(GATE_SECONDS)
        yield "last", {}

    caplog.set_level(logging.ERROR)
    registry.run(job, _events())
    try:
        follower = registry.subscribe(job)
        assert next(follower) == ("first", {})
        followed.set()
        assert let_go.wait(GATE_SECONDS), "the job never let go"
        seen = {
            "given back": place.given_back,
            "holding": job.holding,
            "in its user's cap": [listed.job_id for listed in registry.live_jobs_in("u")],
            "holding its key": registry.live_job("u", "k"),
            "live": registry.is_live(job.job_id),
        }
        # Neither its key nor its user's cap refuses another job.
        registry.check_can_start("u", "k")
    finally:
        followed.set()
        looked.set()
        job.thread.join(timeout=GATE_SECONDS)
    assert seen == {
        "given back": 1, "holding": False, "in its user's cap": [], "holding its key": None, "live": True,
    }, seen
    assert list(follower) == [("last", {})]
    assert (job.status, place.given_back, registry.is_live(job.job_id)) == ("done", 1, False)
    failures = [record for record in caplog.records
                if "lets-go (work): its places could not be given back" in record.getMessage()]
    assert len(failures) == (1 if fails else 0), caplog.text


def test_a_let_go_of_a_job_the_registry_does_not_hold_or_that_ended_changes_nothing():
    """``let_go`` of an id the registry holds no job of leaves the job that
    holds the key as it is, and so does a ``let_go`` of a job that ended."""
    registry = _registry()
    job = registry.register(user_key="u", project_id="p", key="k", kind="work", job_id="holds")
    place = _Place()
    job.place = place
    go = threading.Event()

    def _events():
        go.wait(GATE_SECONDS)
        yield "done", {}

    registry.run(job, _events())
    try:
        for unknown in ("nobody", "", None, 7):
            registry.let_go(unknown)
        seen = (
            registry.live_job("u", "k") is job,
            [listed.job_id for listed in registry.live_jobs_in("u")],
            place.given_back,
        )
    finally:
        go.set()
        job.thread.join(timeout=GATE_SECONDS)
    assert seen == (True, ["holds"], 0), seen
    assert (job.status, job.over, place.given_back) == ("done", False, 1)
    registry.let_go(job.job_id)
    assert (job.status, job.over, place.given_back) == ("done", False, 1), "a let_go of a job that ended changed it"
