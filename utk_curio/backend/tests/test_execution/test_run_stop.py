"""The stop of a run (``execution/run_stop.py``) and a node's run that it stops
(``execution/node_exec.py``). The sandbox is told of a stop once, by the key of
the run, when it has a step of the run and only then. A run that was stopped is
no outcome of its node, whatever the sandbox answered: no journal, count, Usage
row or error takes it, and no output of it is kept. A run with no stop sends
and records what it always did.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.execution import node_exec, run_stop, runtime_journal
from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
from utk_curio.backend.app.monitor import counters, errors, history, usage
from utk_curio.backend.tests._support.run_stops import every_stop_told
from utk_curio.backend.tests.test_datasets.computed_test_helpers import create_project
from utk_curio.common import kept_sessions
from utk_curio.sandbox import run_place


class _InPlace:
    """A thread that runs its target as it starts, on its caller's own, so
    what a stop does on a thread of its own is over as ``set`` comes back."""

    def __init__(self, *, target, name, daemon):
        self._target = target

    def start(self):
        self._target()


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    """The pauses a stop takes between its calls of the sandbox, none of them
    waited for, and its thread an :class:`_InPlace`."""
    every_stop_told()
    taken = []
    monkeypatch.setattr(run_stop, "threading", SimpleNamespace(Lock=threading.Lock, Thread=_InPlace))
    monkeypatch.setattr(run_stop, "time", SimpleNamespace(sleep=taken.append))
    return taken


@pytest.fixture()
def logged(monkeypatch):
    """The lines a stop logs."""
    lines = []
    monkeypatch.setattr(run_stop, "log", SimpleNamespace(warning=lambda words, *args: lines.append(words % args)))
    return lines


class _Told:
    """Stands in for the sandbox's ``/stop``: it notes each call, and answers
    them in turn with *answers*, each a status or an error to raise, then
    with 200."""

    def __init__(self, monkeypatch, *answers):
        self.calls = []
        self._answers = list(answers)
        monkeypatch.setattr(run_stop.sandbox_client, "sandbox_request", self._answer)

    def _answer(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs.get("json")))
        answer = self._answers.pop(0) if self._answers else 200
        if isinstance(answer, BaseException):
            raise answer
        return SimpleNamespace(status_code=answer)


def _call_for(stop) -> tuple:
    """The one call that tells the sandbox of *stop*."""
    return "post", "/stop", {"key": stop.key}


# ---------------------------------------------------------------------------
# When the sandbox is told
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("steps", [1, 2])
def test_a_stop_tells_the_sandbox_once_by_the_key_of_its_run(monkeypatch, steps):
    """However many steps of the run it has, since it ends every run under the
    key, and however often the run is stopped."""
    told = _Told(monkeypatch)
    stop = run_stop.RunStop()
    with contextlib.ExitStack() as there:
        assert [there.enter_context(stop.in_the_sandbox()) for _ in range(steps)] == [True] * steps
        stop.set()
        stop.set()
    stop.set()
    assert stop.is_set()
    assert re.fullmatch("[0-9a-f]{32}", stop.key), "no key the sandbox takes"
    assert told.calls == [_call_for(stop)]


@pytest.mark.parametrize("before", ["no step went", "its step is over", "its step raised"])
def test_a_stop_with_no_step_in_the_sandbox_tells_it_nothing(monkeypatch, before):
    told = _Told(monkeypatch)
    stop = run_stop.RunStop()
    if before != "no step went":
        with contextlib.suppress(ZeroDivisionError), stop.in_the_sandbox() as goes:
            assert goes
            if before == "its step raised":
                raise ZeroDivisionError
    stop.set()
    with stop.in_the_sandbox() as goes:
        assert goes is False, "a step goes to the sandbox after the stop of its run"
    assert stop.is_set()
    assert told.calls == []


class _Ahead:
    """A lock whose first block another call gets ahead of: *other* runs whole
    as the block comes for the lock."""

    def __init__(self, lock, other):
        self._lock = lock
        self._other = other

    def __enter__(self):
        other, self._other = self._other, None
        if other is not None:
            other()
        return self._lock.__enter__()

    def __exit__(self, *raised):
        return self._lock.__exit__(*raised)


@pytest.mark.parametrize("first", ["the step", "the stop"])
def test_a_step_and_a_stop_that_come_at_once_agree_on_whether_the_step_goes(monkeypatch, first):
    """Whichever has the lock first: the step goes and the sandbox is told of
    the stop, or the step never goes and the sandbox is told nothing."""
    told = _Told(monkeypatch)
    stop = run_stop.RunStop()
    went = []
    with contextlib.ExitStack() as there:

        def the_step():
            went.append(there.enter_context(stop.in_the_sandbox()))

        if first == "the step":
            stop._steps_lock = _Ahead(stop._steps_lock, the_step)
            stop.set()
        else:
            stop._steps_lock = _Ahead(stop._steps_lock, stop.set)
            the_step()
    assert stop.is_set()
    assert went == [first == "the step"]
    assert told.calls == ([_call_for(stop)] if first == "the step" else [])


@pytest.mark.parametrize("failure", [
    pytest.param(503, id="a status"),
    pytest.param(SandboxTransportError({"error": "sandbox_unreachable", "message": "gone"}, 502), id="an error"),
])
def test_a_stop_the_sandbox_never_takes_is_sent_three_times_in_all_and_logged_once(
    monkeypatch, pauses, logged, failure,
):
    told = _Told(monkeypatch, *[failure] * 5)
    stop = run_stop.RunStop()
    with stop.in_the_sandbox():
        stop.set()
    assert told.calls == [_call_for(stop)] * 3
    assert pauses == [run_stop.STOP_PAUSE_S] * 2
    assert len(logged) == 1, logged
    assert stop.key not in logged[0], "the key of a run is in a line of the log"


def test_a_stop_the_sandbox_takes_at_the_second_call_is_sent_no_more(monkeypatch, pauses, logged):
    told = _Told(monkeypatch, 503)
    stop = run_stop.RunStop()
    with stop.in_the_sandbox():
        stop.set()
    assert told.calls == [_call_for(stop)] * 2
    assert pauses == [run_stop.STOP_PAUSE_S]
    assert logged == []


def test_a_stop_whose_thread_cannot_start_raises_nothing_and_sets_the_flag(monkeypatch, logged):
    class _NoThread(_InPlace):
        def start(self):
            raise RuntimeError("can't start new thread")

    told = _Told(monkeypatch)
    monkeypatch.setattr(run_stop, "threading", SimpleNamespace(Lock=threading.Lock, Thread=_NoThread))
    stop = run_stop.RunStop()
    with stop.in_the_sandbox():
        stop.set()
    assert stop.is_set()
    assert told.calls == []
    assert len(logged) == 1, logged
    assert stop.key not in logged[0], "the key of a run is in a line of the log"


def test_the_key_of_a_run_is_in_no_text_of_its_stop_or_of_the_run():
    stop = run_stop.RunStop()
    run = node_exec.NodeRun(code="    return 1\n", node_type="curio.builtin/python-computation", stop=stop)
    assert stop.key not in f"{stop!r} {stop} {run!r} {run}"


# ---------------------------------------------------------------------------
# A node's run that is stopped
# ---------------------------------------------------------------------------

NODE = "the-node"

#: A run of each language: the sandbox's route it goes to, its node's code and
#: its node's type.
LANGUAGES = {
    "python": ("/exec", "    return 1\n", "curio.builtin/python-computation"),
    "javascript": ("/execJs", "return 1;", "curio.builtin/js-computation"),
}

#: What the sandbox may answer a run that is stopped while it is there: that it
#: was stopped, or what came of the run as the stop did.
ENDINGS = ["stopped", "whole", "failed", "failed in the sandbox", "no JSON", "no answer"]

#: What Curio holds of a node none of whose runs counts.
NOTHING = {"journal": None, "counted": (0, 0, 0), "usage": [], "errors": 0, "kept": []}


class _Answer:
    """The sandbox's answer to a run that ends *ending*, as the backend reads it."""

    status_code = 200
    text = "<html>"

    def __init__(self, ending):
        self._ending = ending

    def json(self):
        none = {"path": "", "dataType": "str"}
        if self._ending == "no JSON":
            raise ValueError("no JSON")
        return {
            "stopped": run_place.stopped_reply(),
            "whole": {"stdout": ["ran"], "stderr": "", "output": {"path": "art-stop", "dataType": "int"}},
            "failed": {"stdout": [], "stderr": "ValueError: boom", "output": none},
            "failed in the sandbox": {
                "error": "OSError", "message": "no space", "stdout": [], "stderr": "Sandbox error", "output": none,
            },
        }[self._ending]


class _Node:
    """A node of a dataflow alice saved: its runs, what the sandbox is sent of
    them, and what Curio holds of them after."""

    def __init__(self, user, token, dataflow_id):
        self.user, self.token, self.dataflow_id = user, token, dataflow_id
        self.user_key = node_exec.exec_user_key(user)
        #: Each request the sandbox was sent: its route and its body's text.
        self.sent = []
        #: The outputs its runs kept, and the datasets they made of them.
        self.kept = []
        #: The kept sessions and the runs' folders that were forgotten.
        self.forgotten = []

    def run(self, language, stop=None):
        """The reply of a run of the node in *language*, and its status."""
        _route, code, node_type = LANGUAGES[language]
        run = node_exec.NodeRun(
            code=code, node_type=node_type, node_id=NODE, dataflow_id=self.dataflow_id,
            save_output_dataset=True, stop=stop,
        )
        execute = {"python": node_exec.execute_python_node, "javascript": node_exec.execute_js_node}[language]
        return execute(self.user, self.token, run)

    def held(self):
        """What a reader finds of the node's runs: its runtime journal, the
        monitor's runs, failures and runs under way, its Usage tab's rows and
        its errors, and what was kept."""
        usage.HISTORY.flush()
        record = runtime_journal.read_record(self.user_key, self.dataflow_id, NODE)
        counted = counters.snapshot()
        return {
            "journal": record and record["status"],
            "counted": (counted["total"], counted["error"], counted["inFlight"]),
            "usage": [(row["key"], row["count"], row["failed"]) for row in usage.HISTORY.rows()
                      if row["key"].startswith("node.")],
            "errors": len([entry for entry in errors.snapshot()["errors"] if entry["source"] == "node"]),
            "kept": self.kept,
        }


@pytest.fixture()
def node(client, user_and_token, tmp_curio, monkeypatch):
    """A :class:`_Node` none of whose runs came yet."""
    from utk_curio.backend.app.datasets.application import auto_install
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    user, token = user_and_token
    node = _Node(user, token, create_project(client, token, name="A node's stop"))

    def install(*, sandbox_output, **_):
        if sandbox_output.get("path"):
            node.kept.append("a dataset")
        return {"status": "skipped", "reason": "the test installs none"}

    monkeypatch.setattr(kept, "keep", lambda *args, **kwargs: node.kept.append("an output"))
    monkeypatch.setattr(auto_install, "auto_install_node_output", install)
    monkeypatch.setattr(kept, "forget_sessions", node.forgotten.extend)
    monkeypatch.setattr(media_dirs, "forget_kept", lambda user_key, names, **_: node.forgotten.extend(names))
    # The Usage tab's files in this test's own folder, and every record empty.
    monkeypatch.setattr(history, "_folder", lambda: tmp_curio / "monitor")
    for record in (counters, errors, usage):
        record.reset()
    yield node
    for record in (counters, errors, usage):
        record.reset()


def _sandbox(monkeypatch, node, ending, *, meanwhile=None):
    """The sandbox runs *node*: *meanwhile* happens while a run is there, and
    each ends *ending*."""

    def answer(method, path, **kwargs):
        node.sent.append((path, kwargs["data"]))
        if meanwhile is not None:
            meanwhile()
        if ending == "no answer":
            raise SandboxTransportError({"error": "sandbox_timeout", "message": "The sandbox did not respond."}, 504)
        return _Answer(ending)

    monkeypatch.setattr(node_exec, "sandbox_request", answer)


def _stopped():
    """The answer of a node's run that was stopped."""
    return {**run_place.stopped_reply(), "input": node_exec.parse_input_ref(None)}, 200


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_a_run_stopped_in_the_sandbox_is_recorded_nowhere_whatever_it_answers(node, monkeypatch, language, ending):
    """The flag decides: a run that ended by itself as the stop came was
    stopped all the same, and what it made is forgotten."""
    told = _Told(monkeypatch)
    stop = run_stop.RunStop()
    _sandbox(monkeypatch, node, ending, meanwhile=stop.set)

    assert node.run(language, stop) == _stopped()

    ((route, sent),) = node.sent
    body = json.loads(sent)
    assert (route, body["stop_key"]) == (LANGUAGES[language][0], stop.key)
    assert told.calls == [_call_for(stop)]
    assert node.held() == NOTHING
    own_folder = [os.path.basename(body["media_dir"])] if language == "python" else []
    assert kept_sessions.is_kept_session(body["session_id"])
    assert node.forgotten == [body["session_id"], *own_folder]


@pytest.mark.parametrize("stoppable", [False, True], ids=["with no stop", "with a stop that never comes"])
@pytest.mark.parametrize("ending", ["whole", "failed"])
@pytest.mark.parametrize("language", LANGUAGES)
def test_a_run_that_is_not_stopped_is_recorded_as_ever(node, monkeypatch, language, ending, stoppable):
    """The control: what the records hold of a run they take."""
    told = _Told(monkeypatch)
    _sandbox(monkeypatch, node, ending)

    reply, status = node.run(language, run_stop.RunStop() if stoppable else None)

    failed = ending == "failed"
    assert (status, reply["output"]["path"]) == (200, "" if failed else "art-stop")
    assert told.calls == []
    assert node.held() == {
        "journal": "error" if failed else "ok",
        "counted": (1, 1 if failed else 0, 0),
        "usage": [(f"node.{language}", 1, 1 if failed else 0)],
        "errors": 1 if failed else 0,
        "kept": [] if failed else ["an output", "a dataset"],
    }


@pytest.mark.parametrize("when", ["before its turn", "as its data resolved", "as its download failed"])
def test_a_run_stopped_before_its_request_goes_is_never_sent(node, monkeypatch, when):
    """And a file it could not download by then is no failure of the node. What
    the run had of its own by then is forgotten."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    session = kept_sessions.new_session_id()
    monkeypatch.setattr(kept_sessions, "new_session_id", lambda *_account: session)
    told = _Told(monkeypatch)
    stop = run_stop.RunStop()
    resolved = []

    def resolve(code, dataflow_id, account, formats=None):
        resolved.append(dataflow_id)
        stop.set()
        if when == "as its download failed":
            left_out_files.unavailable("datasets/stop.probe@1/data/probe.csv", "probe.csv could not be downloaded")
        return {}

    monkeypatch.setattr(node_exec, "resolve_dataset_paths", resolve)
    _sandbox(monkeypatch, node, "whole")
    if when == "before its turn":
        stop.set()

    assert node.run("python", stop) == _stopped()
    assert resolved == ([] if when == "before its turn" else [node.dataflow_id])
    assert node.sent == [] and told.calls == []
    assert node.held() == NOTHING
    assert node.forgotten == {
        "before its turn": [],
        "as its data resolved": [session, media_dirs.kept_media_name(session)],
        "as its download failed": [session],
    }[when]


@pytest.mark.parametrize("refused", [False, True], ids=["on their way", "as one did not come"])
def test_a_run_stopped_while_its_map_tiles_come_is_never_sent(node, monkeypatch, refused):
    """And a tile that did not come by then is no failure of the node."""
    from utk_curio.backend.app.execution.run_tiles import Brought, Looked
    from utk_curio.backend.app.execution.tile_asks import Refused

    told = _Told(monkeypatch)
    stop = run_stop.RunStop()

    def bring(*_run):
        stop.set()
        return Brought(refused=Refused("One tile is missing.", in_code=False) if refused else None)

    monkeypatch.setattr(Looked, "bring", bring)
    _sandbox(monkeypatch, node, "whole")

    assert node.run("python", stop) == _stopped()
    assert node.sent == [] and told.calls == []
    assert node.held() == NOTHING


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_run_with_no_stop_sends_the_body_it_always_did(node, monkeypatch, language):
    """Byte for byte: a stop puts its key at the end of the body, and changes
    nothing before it."""
    session = kept_sessions.new_session_id()
    monkeypatch.setattr(kept_sessions, "new_session_id", lambda *_account: session)
    stop = run_stop.RunStop()
    _sandbox(monkeypatch, node, "failed")
    node.run(language)
    node.run(language, stop)
    (_, without), (_, with_one) = node.sent
    assert "stop_key" not in json.loads(without)
    assert with_one == without[:-1] + f', "stop_key": "{stop.key}"}}'
