"""A stopped run of the sandbox ends, whichever stage it is at.

``/exec`` and ``/execJs`` take a key with a run (``stop_key``), and ``POST
/stop`` ends every run under a key (``sandbox/run_place.py``):

- a run that waits for its place is answered at once and never runs its code,
  nor does one whose stop came ahead of its request;
- a run whose node runs in an isolated child has the child killed with every
  process it started: the zygote sees the run's connection hang up;
- a run whose node runs in Node has Node killed with every process it started;
- a run whose Python node runs in the sandbox's own process, with isolation
  off, goes on to its end.

A stopped run answers :data:`STOPPED`, gives its place back and leaves
nothing. That every process a node started ends with its stopped run is
guarded beside the owner rule's other tests (``test_isolation_linux.py``,
``test_js_run_kills_at_return.py``). These prove the rest, through the real
routes. The backend's half is in its ``test_agents/test_stop_ends_a_trys_node.py``.

A node here runs until the file ``release`` is there, which its test makes as
it ends at the latest (:func:`_runs`), so none runs on after a failure.
"""

import collections
import contextlib
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from .test_exec_reply_while_queued import (  # noqa: F401 - queue and sandbox_log are fixtures
    _ChildThatRuns,
    _exec_body,
    _ExecLock,
    _Holder,
    _IsolatedSlot,
    _NodeSlot,
    _post,
    queue,
    sandbox_log,
)
from .test_isolation_linux import (  # noqa: F401 - isolated and isolated_in_places are fixtures
    _WITHOUT_A_PIDFD,
    _alive,
    _ask_for_a_sleeping_child,
    _children_of,
    _scratch_folders,
    _sockets_of,
    _still_running,
    _zygote_started_with,
    isolated,
    isolated_in_places,
    linux_only,
    run_isolated,
)
from .test_isolation_linux import _stop as _stop_zygote
from .test_js_run_kills_at_return import _running

#: The longest any one step may take before the test gives up on it.
WAIT = 60

#: What a stopped run answers.
STOPPED = {
    "stopped": True,
    "stdout": [],
    "stderr": "This run was stopped.",
    "output": {"path": "", "dataType": "str"},
}

PYTHON_NODE = "curio.builtin/python-computation"


@pytest.fixture
def key():
    """A key no other test's runs go under: the sandbox remembers the keys it
    stopped, and a run that comes under one never starts."""
    return secrets.token_hex(16)


def _stop_runs(key):
    """``POST /stop`` with *key*: how many runs it says it stopped."""
    from utk_curio.sandbox.app import app

    answer = app.test_client().post("/stop", json={"key": key})
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()["stopped"]


def _until(look, failure):
    """What *look* returns once that is true, looked for up to ``WAIT``
    seconds. Past them the test fails with what *failure* returns."""
    give_up = time.monotonic() + WAIT
    while True:
        seen = look()
        if seen:
            return seen
        if time.monotonic() >= give_up:
            pytest.fail(failure())
        time.sleep(0.02)


class _Run:
    """A run asked of a route, its reply read to its end on a thread of its
    own, so a run that never ends fails its test instead of hanging it."""

    def __init__(self, route, body, record=None):
        self._record = record
        self._reply = _post(route, body)
        self._reading = threading.Thread(target=self._reply.read_to_the_end, daemon=True)
        self._reading.start()

    def goes_on(self):
        return self._reading.is_alive()

    def join(self):
        self._reading.join(WAIT)

    def answer(self):
        """The reply's JSON, once it has ended."""
        self.join()
        assert not self.goes_on(), f"the run's reply has not ended in {WAIT} s"
        return self._reply.json()

    def pids(self):
        """The pids its node wrote down, by what each is, once it runs."""
        _until(self._record.exists, lambda: "the node never ran")
        return json.loads(self._record.read_text(encoding="utf-8"))


def _python_node(record, release, starts_a_process):
    """Python code that writes its pid to *record*, as JSON, with that of a
    process it starts when *starts_a_process*, then waits for the file
    *release* and returns 42. The record is written beside its file, then
    renamed, so a reader never sees half of it."""
    part = f"{record}.part"
    lines = [
        "import json, os, subprocess, time",
        "pids = {'the node': os.getpid()}",
        *(["pids['the process it started'] = subprocess.Popen(['sleep', '600']).pid"] if starts_a_process else []),
        f"with open({part!r}, 'w') as handle:",
        "    json.dump(pids, handle)",
        f"os.replace({part!r}, {str(record)!r})",
        f"while not os.path.exists({str(release)!r}):",
        "    time.sleep(0.02)",
        "return 42",
    ]
    return "\n".join(lines) + "\n"


def _javascript_node(record, release):
    """:func:`_python_node`, with a process it starts, in JavaScript."""
    part = f"{record}.part"
    lines = [
        "const fs = await import('node:fs');",
        "const { spawn } = await import('node:child_process');",
        "const started = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 600000)'], { stdio: 'ignore' });",
        "const pids = { 'the node': process.pid, 'the process it started': started.pid };",
        f"fs.writeFileSync({json.dumps(part)}, JSON.stringify(pids));",
        f"fs.renameSync({json.dumps(part)}, {json.dumps(str(record))});",
        f"while (!fs.existsSync({json.dumps(str(release))})) await new Promise((next) => setTimeout(next, 20));",
        "return 42;",
    ]
    return "\n".join(lines) + "\n"


class _Runs:
    """The runs a test starts, whose nodes wait for the file ``release``."""

    def __init__(self, folder):
        self._folder = folder
        self._release = folder / "release"
        self._started = []

    def start(self, route, body, record=None):
        run = _Run(route, body, record)
        self._started.append(run)
        return run

    def python(self, name, key, *, starts_a_process=True):
        """A run of :func:`_python_node` under *key*."""
        record = self._folder / f"{name}.json"
        code = _python_node(record, self._release, starts_a_process)
        return self.start("/exec", {**_exec_body(code, PYTHON_NODE), "stop_key": key}, record)

    def javascript(self, name, key):
        """A run of :func:`_javascript_node` under *key*."""
        record = self._folder / f"{name}.json"
        return self.start("/execJs", {
            "code": _javascript_node(record, self._release), "file_path": "", "nodeType": name, "dataType": "",
            "session_id": "session-stopped", "save_dataset": False, "stop_key": key,
        }, record)

    def let_go(self):
        """Let every node return, and wait for each run to end."""
        self._release.touch()
        for run in self._started:
            run.join()


@contextlib.contextmanager
def _runs(folder):
    runs = _Runs(folder)
    try:
        yield runs
    finally:
        runs.let_go()


def _is_free(semaphore):
    """Whether one more run would find its place in *semaphore* now."""
    if not semaphore.acquire(blocking=False):
        return False
    semaphore.release()
    return True


def _outputs_stored():
    """How many outputs the store holds."""
    from utk_curio.sandbox.util.db import get_connection

    return get_connection().execute("SELECT count(*) FROM artifacts").fetchone()[0]


def _scratch():
    """The scratch directories there are now: each isolated run's, and each
    read's that a child of its own makes."""
    return [name for name in os.listdir(_scratch_folders()) if name.startswith("exec-")]


# ---------------------------------------------------------------------------
# A run that waits for its place
# ---------------------------------------------------------------------------

def _waits_for_its_place(queue):
    """Whether a run waits in *queue* now: a thread that waits for a
    semaphore is one of its condition's waiters."""
    from utk_curio.sandbox.app import worker

    if isinstance(queue, _ExecLock):
        return worker._exec_lock.snapshot()["waiting"] > 0
    semaphore = queue._slots if isinstance(queue, _NodeSlot) else queue.config._semaphore
    return len(semaphore._cond._waiters) > 0


def _saying_it_ran(queue, ran, node_type, monkeypatch):
    """*queue*'s request, whose code makes the file *ran* as it starts. An
    isolated child's stand-in makes it, with the request it was handed."""
    body = queue.body(node_type)
    if isinstance(queue, _ExecLock):
        body["code"] = f"    open({str(ran)!r}, 'w').close()\n{body['code']}"
    elif isinstance(queue, _NodeSlot):
        writes = f"const fs = await import('node:fs');\nfs.writeFileSync({json.dumps(str(ran))}, '');\n"
        body["code"] = writes + body["code"]
    else:
        child_runs = _ChildThatRuns.run

        def run(self, request, wall_timeout=None):
            ran.write_text(json.dumps(request, default=str), encoding="utf-8")
            return child_runs(self, request, wall_timeout)

        monkeypatch.setattr(_ChildThatRuns, "run", run)
    return body


def _logged(log, route, how, node_type):
    """The line *log* says the run of *node_type* ended with, once it has."""
    return re.search(rf"\[sandbox {re.escape(route)}\] {how} .*node={re.escape(node_type)}\b", log.getvalue())


def test_a_run_stopped_while_it_waits_is_answered_at_once_and_never_runs(
    sandbox_log, queue, key, monkeypatch, tmp_path,
):
    """A run that waits for its place is stopped: its reply ends while the
    place is still taken. Its turn comes later, and it leaves without running
    its code: the place is free, and the next run takes it. A second stop of
    the same key stops nothing more."""
    from utk_curio.sandbox.util import db

    ran = tmp_path / "ran"
    body = _saying_it_ran(queue, ran, "STOPPED", monkeypatch)
    with _runs(tmp_path) as runs:
        holder = _Holder(queue.take, seconds=2 * WAIT)
        try:
            run = runs.start(queue.route, {**body, "stop_key": key})
            _until(lambda: _waits_for_its_place(queue), lambda: "the run never waited for its place")
            stopped = _stop_runs(key)
            answer = run.answer()
            still_taken = holder.let_go_at is None
            stopped_again = _stop_runs(key)
        finally:
            holder.let_go()
        assert still_taken, "the stopped run was answered only once its place was given back"
        assert answer == STOPPED
        assert (stopped, stopped_again) == (1, 0)

        _until(lambda: _logged(sandbox_log, queue.route, "stopped", "STOPPED"),
               lambda: f"the stopped run never left: {sandbox_log.getvalue()}")
        assert not ran.exists(), "the stopped run ran its code when its turn came"
        assert queue.is_free(), "the stopped run kept its place"
        assert db._in_use == 0, "the stopped run kept the DuckDB connection"
        assert key not in sandbox_log.getvalue(), "the sandbox's log names the run's key"

        queue.check(runs.start(queue.route, {**body, "nodeType": "NEXT"}).answer())
        assert ran.exists(), "the next run's code says nothing, so this test proves nothing"


def test_a_run_whose_stop_came_ahead_of_its_request_never_runs(sandbox_log, queue, key, monkeypatch, tmp_path):
    """The backend sends a run and its stop on two connections, so the stop
    can come first. It stops nothing then, and the run that comes under its
    key is answered as stopped and never runs. A run under another key runs."""
    ran = tmp_path / "ran"
    body = _saying_it_ran(queue, ran, "STOPPED", monkeypatch)
    with _runs(tmp_path) as runs:
        assert _stop_runs(key) == 0, "the stop named a run that had not come"
        assert runs.start(queue.route, {**body, "stop_key": key}).answer() == STOPPED
        _until(lambda: _logged(sandbox_log, queue.route, "stopped", "STOPPED"),
               lambda: f"the stopped run never left: {sandbox_log.getvalue()}")
        assert not ran.exists(), "the stopped run ran its code"
        assert queue.is_free(), "the stopped run kept its place"

        another = {**body, "nodeType": "ANOTHER", "stop_key": secrets.token_hex(16)}
        queue.check(runs.start(queue.route, another).answer())
        assert ran.exists(), "the run under another key's code says nothing, so this test proves nothing"


@pytest.mark.parametrize("ends", ["returns", "raises"])
def test_the_log_says_a_run_was_stopped_when_its_reply_did(sandbox_log, key, ends):
    """A run is stopped before it has its place, and its reply says so at
    once. The run then ends by itself, never having taken a place, as one
    whose input cannot be read does. The log's line on it says ``stopped``."""
    from utk_curio.sandbox import run_place

    began, let_go = threading.Event(), threading.Event()

    def run():
        began.set()
        let_go.wait(WAIT)
        if ends == "raises":
            raise OSError("the input cannot be read")
        return {}

    reply = run_place.reply_when_run(
        run, lambda result: json.dumps(result).encode("utf-8"), route="/exec", node_type="STOPPED", key=key,
    )
    try:
        assert began.wait(WAIT), "the run never began"
        assert run_place.stop(key) == 1
        assert json.loads(b"".join(reply)) == STOPPED
    finally:
        let_go.set()
    _until(lambda: _logged(sandbox_log, "/exec", "stopped", "STOPPED"),
           lambda: f"the log does not say the run was stopped: {sandbox_log.getvalue()}")


class _Gate:
    """``run_place._lock``'s stand-in, which its test can shut: a thread that
    comes to it then waits until the test lets it by, by its name, once for
    each time it comes. So the test says which of two threads that come at
    once goes first. Open, it is a lock like any other."""

    def __init__(self):
        self._lock = threading.Lock()
        self._changed = threading.Condition()
        self._shut = False
        self._let_by = set()
        #: The threads that wait at the gate, by their names.
        self.waiting = set()
        self._been = []

    def __enter__(self):
        name = threading.current_thread().name
        with self._changed:
            if self._shut:
                self.waiting.add(name)
                self._changed.wait_for(lambda: not self._shut or name in self._let_by, 2 * WAIT)
                self.waiting.discard(name)
                self._let_by.discard(name)
        self._lock.acquire()

    def __exit__(self, *_exc):
        self._lock.release()
        with self._changed:
            self._been.append(threading.current_thread().name)

    def shut(self):
        with self._changed:
            self._shut = True

    def open(self):
        with self._changed:
            self._shut = False
            self._changed.notify_all()

    def let_by(self, name):
        """Let the thread *name* by once, and return when it has been."""
        with self._changed:
            before = self._been.count(name)
            self._let_by.add(name)
            self._changed.notify_all()
        _until(lambda: self._been.count(name) > before, lambda: f"the thread {name!r} never went by")


@pytest.mark.parametrize("queue", [_ExecLock, _IsolatedSlot], ids=["exec_lock", "isolated_slot"], indirect=True)
@pytest.mark.parametrize("first, second", [
    pytest.param("the stop", "run /exec", id="the-stop-first"),
    pytest.param("run /exec", "the stop", id="the-run-first"),
])
def test_a_stop_and_a_runs_turn_that_come_at_once_agree_on_what_ran(
    sandbox_log, queue, first, second, key, monkeypatch, tmp_path,
):
    """A run's turn comes as it is stopped, and either goes first. A run
    answered as stopped never ran its code, and one that took its place first
    ran it to its end and answers what it returned."""
    from utk_curio.sandbox import run_place

    ran, gate, stopped = tmp_path / "ran", _Gate(), []
    monkeypatch.setattr(run_place, "_lock", gate)
    body = _saying_it_ran(queue, ran, "AT_ONCE", monkeypatch)
    stop = threading.Thread(target=lambda: stopped.append(_stop_runs(key)), name="the stop", daemon=True)
    with _runs(tmp_path) as runs:
        holder = _Holder(queue.take, seconds=2 * WAIT)
        try:
            run = runs.start(queue.route, {**body, "stop_key": key})
            _until(lambda: _waits_for_its_place(queue), lambda: "the run never waited for its place")
            gate.shut()
            stop.start()
            holder.let_go()
            _until(lambda: gate.waiting == {"the stop", "run /exec"},
                   lambda: f"not both came to the lock the runs are kept under: {gate.waiting}")
            gate.let_by(first)
            gate.let_by(second)
        finally:
            gate.open()
            holder.let_go()
        answer = run.answer()
    stop.join(WAIT)

    assert stopped == [1]
    if first == "the stop":
        assert answer == STOPPED
        assert not ran.exists(), "a run answered as stopped ran its code"
    else:
        assert "stopped" not in answer, "a run that ran its code to its end was answered as stopped"
        queue.check(answer)
        assert ran.exists(), "a run answered with an output never ran its code"
        assert key not in ran.read_text(encoding="utf-8"), "the run's key went on with its request"


# ---------------------------------------------------------------------------
# The keys
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    b"", b"{", b"[]", b"7", b"{}", b'{"key": null}', b'{"key": 7}', b'{"key": ""}',
    b'{"key": ["00000000000000000000000000000000"]}',
    b'{"key": "0000000000000000000000000000000"}', b'{"key": "000000000000000000000000000000000"}',
    b'{"key": "0000000000000000000000000000000g"}', b'{"key": "ABCDEFABCDEFABCDEFABCDEFABCDEFAB"}',
    b'{"key": "00000000000000000000000000000000\\n"}',
])
def test_stop_refuses_a_body_that_names_no_key(body):
    """A key is 32 lowercase hexadecimal digits. A stop that names anything
    else is refused with a 400, in the shape of the sandbox's other errors."""
    from utk_curio.sandbox.app import app

    answer = app.test_client().post("/stop", data=body, content_type="application/json")
    assert (answer.status_code, answer.get_json()["error"]) == (400, "bad-key"), answer.get_data(as_text=True)


@pytest.mark.parametrize("route, runs", [("/exec", "execute_code"), ("/execJs", "execute_js_code")])
@pytest.mark.parametrize("stop_key", [None, "", "no key", "0" * 31, "0" * 33, "A" * 32, 7, ["0" * 32]])
def test_a_stop_key_of_another_shape_counts_as_none(sandbox_log, route, runs, stop_key, monkeypatch):
    """A run whose ``stop_key`` is no key goes under none, and is answered as
    a run that names none is."""
    from utk_curio.sandbox import run_place
    from utk_curio.sandbox.app import api, app

    made = {"stdout": ["ran"], "stderr": "", "output": {"path": "", "dataType": "str"}}
    under = []
    reply_when_run = run_place.reply_when_run

    def noted(run, serialize, **options):
        under.append(options["key"])
        return reply_when_run(run, serialize, **options)

    monkeypatch.setattr(run_place, "reply_when_run", noted)
    monkeypatch.setattr(api, runs, lambda *_args, **_kwargs: made)
    body = _exec_body("return 1\n", "NO_KEY")
    with_none = app.test_client().post(route, json=body).get_data()
    with_another = app.test_client().post(route, json={**body, "stop_key": stop_key}).get_data()

    assert under == [None, None]
    assert json.loads(with_another) == made
    assert with_another.lstrip(b" ") == with_none.lstrip(b" ")


def test_a_stopped_key_is_kept_for_ten_minutes_among_the_last_4096(sandbox_log, monkeypatch):
    """A stop can come ahead of its run's request, so the sandbox remembers
    the keys it stopped: each for ten minutes, and the last 4,096 of them. A
    run that comes under a key past either is run."""
    from utk_curio.sandbox import run_place

    now = [1000.0]
    clock = SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter)
    monkeypatch.setattr(run_place, "time", clock)
    monkeypatch.setattr(run_place, "_stopped_keys", collections.OrderedDict())

    def answer(key):
        reply = run_place.reply_when_run(
            lambda: "it ran", lambda result: json.dumps(result).encode("utf-8"),
            route="/exec", node_type="REMEMBERED", key=key,
        )
        return json.loads(b"".join(reply))

    key = secrets.token_hex(16)
    run_place.stop(key)
    now[0] += 600
    assert answer(key) == STOPPED, "a key was forgotten within its ten minutes"
    now[0] += 1
    assert answer(key) == "it ran", "a key was still remembered after its ten minutes"

    oldest, *others = [secrets.token_hex(16) for _ in range(4097)]
    for each in (oldest, *others):
        run_place.stop(each)
    assert len(run_place._stopped_keys) == 4096
    assert answer(oldest) == "it ran", "the oldest key was still remembered after 4,096 more"
    assert answer(others[0]) == STOPPED, "a key among the last 4,096 was forgotten"


def test_a_run_whose_thread_cannot_start_raises_and_goes_under_no_key(sandbox_log, key, monkeypatch):
    """Where the system starts no more threads, the request fails as it always
    did, and nothing is left under its key."""
    from utk_curio.sandbox import run_place

    def refused(_thread):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", refused)
        with pytest.raises(RuntimeError, match="can't start new thread"):
            run_place.reply_when_run(
                lambda: "it ran", lambda result: json.dumps(result).encode("utf-8"),
                route="/exec", node_type="NO_THREAD", key=key,
            )
    assert key not in run_place._runs
    assert run_place.stop(key) == 0


# ---------------------------------------------------------------------------
# A node that runs in the sandbox's own process, or in Node
# ---------------------------------------------------------------------------

def test_a_python_node_that_runs_in_process_goes_on_to_its_end_after_its_stop(sandbox_log, key, tmp_path):
    """With isolation off a Python node runs in the sandbox's own process, so
    a stop ends nothing: the node goes on, holds the lock until it returns,
    and its run answers its output. The working folder, the environment and
    the standard output are then as they were, and the next run runs."""
    from utk_curio.sandbox.app import worker

    def runs_and_returns(runs):
        answer = runs.start("/exec", _exec_body("return 1\n", "PLAIN")).answer()
        assert (answer["stderr"], answer["output"]["dataType"]) == ("", "int"), answer

    with _runs(tmp_path) as runs:
        # What a process's first run sets for good is set by this one.
        runs_and_returns(runs)
        before = {"folder": os.getcwd(), "stdout": sys.stdout, "stderr": sys.stderr}
        environment = dict(os.environ)

        run = runs.python("runs_on", key, starts_a_process=False)
        assert run.pids() == {"the node": os.getpid()}, "the node runs in another process"
        assert _stop_runs(key) == 1
        assert run.goes_on(), "the run was answered while its node ran"
        assert worker._exec_lock._lock.locked(), "the node runs, and its lock is free"
        runs.let_go()

        answer = run.answer()
        assert "stopped" not in answer, answer
        assert (answer["stderr"], answer["output"]["dataType"]) == ("", "int"), answer
        assert not worker._exec_lock._lock.locked(), "the node returned and holds its lock"
        assert {"folder": os.getcwd(), "stdout": sys.stdout, "stderr": sys.stderr} == before
        changed = {name for name in {*environment, *os.environ} if environment.get(name) != os.environ.get(name)}
        assert not changed, f"the run left these variables changed: {sorted(changed)}"
        runs_and_returns(runs)


@pytest.mark.parametrize("waits_with", ["os.waitid", "Popen.wait"])
def test_a_stopped_javascript_run_leaves_nothing_and_gives_its_slot_to_the_next(
    sandbox_log, waits_with, key, monkeypatch, tmp_path,
):
    """With one slot, a JavaScript run is stopped while its node runs: Node
    and the process it started end, the slot is free as the reply ends, and
    nothing is stored. Node is not started again, and the next run takes the
    slot. The same where Python has no ``os.waitid`` to wait for Node with
    (Windows, and macOS before Python 3.13)."""
    if waits_with == "Popen.wait":
        monkeypatch.delattr(os, "waitid", raising=False)
    slot = _NodeSlot(monkeypatch, tmp_path)
    stored = _outputs_stored()
    with _runs(tmp_path) as runs:
        run = runs.javascript("STOPPED", key)
        pids = run.pids()
        try:
            assert _stop_runs(key) == 1
            answer, free = run.answer(), slot.is_free()
            assert answer == STOPPED
            assert free, "the stopped run was answered and kept its slot"
            give_up = time.monotonic() + WAIT
            while any(map(_running, pids.values())) and time.monotonic() < give_up:
                time.sleep(0.05)
            still = {what: pid for what, pid in pids.items() if _running(pid)}
            assert not still, f"the run was stopped and these still run: {still}"
        finally:
            for pid in filter(_running, pids.values()):
                os.kill(pid, signal.SIGKILL)
        assert _outputs_stored() == stored, "the stopped run stored an output"
        assert sandbox_log.getvalue().count("starting Node.js  node=STOPPED") == 1, "the stopped run started Node again"
        slot.check(runs.start("/execJs", slot.body("NEXT")).answer())


def test_a_javascript_run_returns_and_times_out_where_there_is_no_waitid(monkeypatch, tmp_path):
    """Where Python has no ``os.waitid``, a node that returns ends its run
    with its value, and one that runs past the limit raises
    ``TimeoutExpired``, which names that limit."""
    from utk_curio.sandbox.app import worker

    monkeypatch.delattr(os, "waitid", raising=False)
    result, _logs, stderr = worker.run_js_script("return 7;", {}, cwd=str(tmp_path), node_type="RETURNS")
    assert result is not None and json.loads(result)["value"] == 7, "\n".join(stderr)

    monkeypatch.setattr(worker, "JS_TIMEOUT_SECONDS", 2)
    with pytest.raises(subprocess.TimeoutExpired) as past_the_limit:
        worker.run_js_script(
            "setInterval(() => {}, 1000);\nawait new Promise(() => {});", {}, cwd=str(tmp_path), node_type="RUNS_ON",
        )
    assert past_the_limit.value.timeout == 2


# ---------------------------------------------------------------------------
# A node that runs in an isolated child
# ---------------------------------------------------------------------------

def _isolation_on(monkeypatch, config, *, at_once=1):
    """The sandbox's isolation on, its nodes in children of *config*'s zygote,
    *at_once* of them at a time, each with a deadline no test reaches. Returns
    the configuration its runs get."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner

    here = runner.IsolationConfig(
        socket_path=config.socket_path, limits=config.limits, wall_timeout=600,
        exec_uid=config.exec_uid, exec_gid=config.exec_gid, parallelism=at_once,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, here))
    return here


def _runs_and_returns(runs):
    """A run under no key gets a child, and its node returns."""
    answer = runs.start("/exec", _exec_body("return 6 * 7\n", PYTHON_NODE)).answer()
    assert (answer["stderr"], answer["output"]["dataType"]) == ("", "int"), answer


@linux_only
def test_a_stop_ends_every_run_under_its_key_and_no_other(isolated, key, monkeypatch, tmp_path):
    """Three nodes run at once, each with a process it started: two under one
    key, as the steps of one level of a dataflow, and a neighbour under
    another. A stop of the first key ends both its runs and what they
    started. The neighbour and its process run on, and it answers what it
    returns. A stop of its key then stops nothing: its run has ended."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    _isolation_on(monkeypatch, isolated, at_once=3)
    neighbours_key = secrets.token_hex(16)
    with _runs(tmp_path) as runs:
        stopped = [runs.python("first", key), runs.python("second", key)]
        neighbour = runs.python("neighbour", neighbours_key)
        pids = [run.pids() for run in stopped]
        neighbours = neighbour.pids()

        assert _stop_runs(key) == 2
        assert [run.answer() for run in stopped] == [STOPPED, STOPPED]
        for started in pids:
            still = _still_running(started, within=10)
            assert not still, f"the run was stopped and these still run: {still}"
        assert _stop_runs(key) == 0, "a second stop stopped a run again"
        ended = {what: pid for what, pid in neighbours.items() if not _alive(pid)}
        assert not ended, f"the stop of another key ended the neighbour's: {ended}"
        assert neighbour.goes_on(), "the stop of another key ended the neighbour's run"
        runs.let_go()

        answer = neighbour.answer()
        assert answer["stderr"] == "" and "stopped" not in answer, answer
        assert load_from_duckdb(answer["output"]["path"]) == 42
        assert _stop_runs(neighbours_key) == 0, "a run that had ended was stopped"


@linux_only
def test_a_stopped_isolated_run_leaves_nothing_and_gives_its_slot_to_the_next(
    isolated_in_places, key, monkeypatch, tmp_path,
):
    """With one slot, a run is stopped while its node runs. As its reply ends
    nothing its node started runs, its slot is free, its scratch directory is
    gone and nothing is stored. The monitor counts no child's death and no
    error. The next run takes the slot."""
    from utk_curio.sandbox import metrics

    config = _isolation_on(monkeypatch, isolated_in_places)
    metrics.reset()
    try:
        with _runs(tmp_path) as runs:
            stored = _outputs_stored()
            run = runs.python("stopped", key)
            pids = run.pids()
            assert len(_scratch()) == 1, _scratch()

            assert _stop_runs(key) == 1
            answer = run.answer()
            still = {what: pid for what, pid in pids.items() if _alive(pid)}
            free = _is_free(config._semaphore)
            assert answer == STOPPED
            assert not still, f"the run was answered while these ran: {still}"
            assert free, "the stopped run was answered and kept its slot"
            assert _scratch() == [], "the stopped run left its scratch directory"
            assert _outputs_stored() == stored, "the stopped run stored an output"
            assert (metrics.snapshot()["childDeaths"], metrics.errors()) == ({}, [])
            _runs_and_returns(runs)
    finally:
        metrics.reset()


@linux_only
def test_a_run_stopped_between_its_place_and_its_childs_pid_ends_its_child(isolated, key, monkeypatch, tmp_path):
    """The stop comes once the run has its place and its child is forked, as
    the sandbox reads the child's pid: the child ends, and the run answers
    that it was stopped."""
    from utk_curio.sandbox import run_place
    from utk_curio.sandbox.isolation import supervisor

    config = _isolation_on(monkeypatch, isolated)
    read_json_line, children, stopped = supervisor._read_json_line, [], []

    def stopping_at_the_pid(connection, *, timeout):
        line = read_json_line(connection, timeout=timeout)
        if not children:
            children.append(line["pid"])
            stopped.append(run_place.stop(key))
        return line

    monkeypatch.setattr(supervisor, "_read_json_line", stopping_at_the_pid)
    with _runs(tmp_path) as runs:
        assert runs.python("stopped", key).answer() == STOPPED
        assert stopped == [1]
        assert not _alive(children[0]), "the run was answered while its child ran"
        assert _is_free(config._semaphore), "the stopped run was answered and kept its slot"
        _runs_and_returns(runs)


def _a_run_whose_input_a_child_reads(read, ran):
    """``(route, body)`` of a run whose input Curio reads in a child of its
    own (*read*, the kind of read) before the node's code, which makes the
    file *ran*."""
    from utk_curio.sandbox.util import staging
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    common = {"session_id": "mine", "save_dataset": False, "input_slots": [0]}
    if read == "js.inputs":
        code = f"const fs = await import('node:fs');\nfs.writeFileSync({json.dumps(str(ran))}, '');\nreturn 1;"
        listed = [{"path": save_to_duckdb({"a": [1, 2]}, session_id="mine")}]
        return "/execJs", {
            **common, "code": code, "file_path": listed, "nodeType": "curio.builtin/js-computation",
            "dataType": "outputs",
        }
    # A dict of more than 1 MiB of JSON that names another output.
    named = {"path": save_to_duckdb(7, session_id="mine")}
    wrapper = {"dataType": "outputs", "data": [named, {"text": "x" * staging.WRAPPER_PARSED_HERE}]}
    return "/exec", {
        **common, "code": f"    open({str(ran)!r}, 'w').close()\n    return 1\n",
        "file_path": save_to_duckdb(wrapper, session_id="mine"), "nodeType": PYTHON_NODE, "dataType": "dict",
    }


@linux_only
@pytest.mark.parametrize("read", ["json.wrapper", "js.inputs"])
def test_a_run_stopped_while_a_child_reads_its_input_is_answered_at_once_and_ends_that_child(
    read_children, read, key, tmp_path,
):
    """A run whose input is read in a child of its own is stopped during that
    read, before it has its place: its reply ends at once, the child that
    reads is killed, its scratch directory goes, and its node never runs. The
    same run under no key then runs, so its input was one a node can have."""
    from utk_curio.sandbox.util import db

    ran = tmp_path / "ran"
    route, body = _a_run_whose_input_a_child_reads(read, ran)
    # The one child that reads waits for a second one, which never comes.
    read_children.hold_reads_until(2)
    waiting = read_children.folder / "gate.in"
    with _runs(tmp_path) as runs:
        run = runs.start(route, {**body, "stop_key": key})
        [reader] = _until(lambda: waiting.is_dir() and os.listdir(waiting), lambda: "no child read the run's input")
        assert _scratch(), "the read has no scratch directory, so this test says nothing of one"
        assert _stop_runs(key) == 1
        assert run.answer() == STOPPED
        still = _still_running({"the child that reads the input": int(reader)}, within=10)
        assert not still, f"the run was stopped and this still runs: {still}"
        _until(lambda: db._in_use == 0, lambda: "the stopped run never left")
        assert _scratch() == [], "the stopped run left a scratch directory"
        assert read_children.reads() == [read]
        assert not ran.exists(), "the stopped run ran its code"

        (read_children.folder / "gate").unlink()
        answer = runs.start(route, body).answer()
        assert answer["output"]["path"] and ran.exists(), answer


@linux_only
def test_a_run_stopped_as_its_zygote_dies_answers_that_it_was_stopped(isolated, key, monkeypatch, tmp_path):
    """The zygote dies while a node runs, and the run is stopped before the
    sandbox has ended what that node started: everything ends as it does
    without a stop, and the run answers that it was stopped, not that its
    zygote died."""
    from utk_curio.sandbox import run_place
    from utk_curio.sandbox.isolation import lifecycle, supervisor

    _isolation_on(monkeypatch, isolated)
    stop_a_dead_zygotes_run, stopped = supervisor._stop_a_dead_zygotes_run, []

    def stopping_first(pid):
        stopped.append(run_place.stop(key))
        return stop_a_dead_zygotes_run(pid)

    monkeypatch.setattr(supervisor, "_stop_a_dead_zygotes_run", stopping_first)
    with _runs(tmp_path) as runs:
        run = runs.python("stopped", key)
        pids = run.pids()
        lifecycle._process.kill()
        lifecycle._process.wait(timeout=10)
        assert run.answer() == STOPPED
        assert stopped == [1]
        still = _still_running(pids, within=10)
        assert not still, f"the run was stopped and these still run: {still}"


# ---------------------------------------------------------------------------
# The zygote, which ends the child of a caller that hangs up
# ---------------------------------------------------------------------------

def _descriptors_of(pid):
    """What each descriptor of *pid* is of, by its number."""
    held = {}
    for entry in os.listdir(f"/proc/{pid}/fd"):
        with contextlib.suppress(OSError):
            held[int(entry)] = os.readlink(f"/proc/{pid}/fd/{entry}")
    return held


@linux_only
def test_the_zygote_holds_no_descriptor_of_a_stopped_run(isolated, key, monkeypatch, tmp_path):
    """The zygote holds a run's connection and a pidfd of its child while the
    child runs. After a run that was stopped it holds what it held before."""
    from utk_curio.sandbox.isolation import lifecycle

    zygote = lifecycle._process.pid
    _isolation_on(monkeypatch, isolated)
    with _runs(tmp_path) as runs:
        _runs_and_returns(runs)
        # It closes a run's connection just after its report: idle, it holds
        # one socket, the one it listens on.
        _until(lambda: len(_sockets_of(zygote)) == 1, lambda: "the zygote kept the connection of a run that returned")
        before = _descriptors_of(zygote)

        run = runs.python("stopped", key)
        run.pids()
        assert _descriptors_of(zygote) != before, "the zygote holds nothing of a run that runs"
        assert _stop_runs(key) == 1
        assert run.answer() == STOPPED
        _until(lambda: _descriptors_of(zygote) == before and not _children_of(zygote),
               lambda: f"the zygote held {before} before the stopped run, and holds {_descriptors_of(zygote)}")


@linux_only
@pytest.mark.parametrize("pidfd_open", sorted(_WITHOUT_A_PIDFD))
def test_a_run_is_stopped_where_the_zygote_gets_no_pidfd(workspace, pidfd_open, key, monkeypatch, tmp_path):
    """Where a child gets no pidfd, its stop ends it all the same, and the
    zygote serves the two runs after it."""
    process, config = _zygote_started_with(workspace, monkeypatch, _WITHOUT_A_PIDFD[pidfd_open])
    try:
        _isolation_on(monkeypatch, config)
        with _runs(tmp_path) as runs:
            run = runs.python("stopped", key)
            pids = run.pids()
            assert _stop_runs(key) == 1
            assert run.answer() == STOPPED
            still = _still_running(pids, within=10)
            assert not still, f"the run was stopped and these still run: {still}"
            _runs_and_returns(runs)
            _runs_and_returns(runs)
        assert process.poll() is None, f"the zygote exited with {process.returncode}"
    finally:
        _stop_zygote(process)


#: How a caller of the zygote hangs up once it has its child's pid.
_HANGS_UP = {
    "closes its connection": lambda caller: caller.close(),
    "shuts its writing side": lambda caller: caller.shutdown(socket.SHUT_WR),
    "sends more than its request": lambda caller: caller.sendall(b"x"),
}


@linux_only
@pytest.mark.parametrize("hangs_up", sorted(_HANGS_UP))
def test_a_caller_that_hangs_up_after_its_pid_ends_its_child(isolated, hangs_up):
    """A caller of the zygote hangs up while its child runs: the child ends
    long before its deadline. One that still reads is told it was killed, not
    that it timed out. The same zygote serves the next run."""
    from utk_curio.sandbox.isolation import lifecycle

    zygote = lifecycle._process
    caller, pid = _ask_for_a_sleeping_child(isolated)
    try:
        _HANGS_UP[hangs_up](caller)
        still = _still_running({"the child": pid}, within=10)
        assert not still, f"its caller hung up and it still runs: {still}"
        if hangs_up != "closes its connection":
            report = json.loads(caller.makefile("rb").readline())
            assert (report["signal"], report["timed_out"]) == (signal.SIGKILL, False), report
    finally:
        caller.close()

    following = run_isolated(isolated, "    return 1\n")
    assert following["stderr"] == "", following["stderr"]
    assert zygote.poll() is None and lifecycle._process is zygote, "the zygote did not serve the next run"


@linux_only
def test_a_caller_is_there_only_while_its_side_is_open_and_silent():
    """What the zygote's look at a running child's caller tells of it. The
    look takes nothing from the connection."""
    from utk_curio.sandbox.isolation.zygote import _hung_up

    def looked_at(*done):
        caller, held = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with caller, held:
            for do in done:
                do(caller, held)
            return _hung_up(held), _hung_up(held)

    def is_answered(_caller, held):
        held.sendall(b'{"pid": 7}\n')

    def closes(caller, _held):
        caller.close()

    assert {
        "silent": looked_at(),
        "silent, its answer not read": looked_at(is_answered),
        "shut its writing side": looked_at(lambda caller, _held: caller.shutdown(socket.SHUT_WR)),
        "sent more": looked_at(lambda caller, _held: caller.sendall(b"x")),
        "closed": looked_at(closes),
        "closed, its answer not read": looked_at(is_answered, closes),
    } == {
        "silent": (False, False),
        "silent, its answer not read": (False, False),
        "shut its writing side": (True, True),
        "sent more": (True, True),
        "closed": (True, True),
        "closed, its answer not read": (True, True),
    }
