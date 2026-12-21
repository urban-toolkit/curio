"""Stop ends the node an agent's try runs, in the sandbox too.

bob's agent runs Grid in a try on alice's dataflow, and bob presses Stop while
Grid's code runs in the sandbox. The turn ends at once, as before, and the
sandbox is told to stop Grid's run, by the key its request carried: bob's
place comes back when the run has ended, and nothing of the try is kept.

The sandbox and the dataflow are ``test_dataflow_try``'s: a fake sandbox
behind ``sandbox_request``, here one that also answers ``/stop``.
"""
from __future__ import annotations

import threading

import pytest

from utk_curio.backend.tests.test_agents.test_builders_check_run import _tries
from utk_curio.backend.tests.test_agents.test_dataflow_try import (  # noqa: F401 - app, people and shown are fixtures
    FakeSandbox,
    Reply,
    _dataflow,
    _message,
    _street_trees,
    _try,
    app,
    people,
    shown,
)
from utk_curio.backend.tests.test_agents.test_turn_jobs import WAIT_S, _eventually

#: The longest a held step waits for its stop: past every wait of a test that
#: holds one, which lets it go itself once it has looked.
HELD_S = 4 * WAIT_S

#: What the sandbox answers for a run that was stopped.
STOPPED = {
    "stopped": True, "stdout": [], "stderr": "This run was stopped.", "output": {"path": "", "dataType": "str"},
}


class StoppableSandbox(FakeSandbox):
    """``test_dataflow_try``'s sandbox, which also answers ``/stop``. A run of
    a node in :attr:`holds` goes on until a ``/stop`` names the key its
    request carried, and is then answered as a stopped run is, or until the
    test lets it go (:meth:`let_go`), and is then answered as it always was.
    :attr:`began` is set once such a run goes on, and :attr:`stops` holds the
    key of each ``/stop``, in the order they came."""

    def __init__(self, real, folder):
        super().__init__(real, folder)
        self.holds = set()
        self.began = threading.Event()
        self.stops = []
        self._told = threading.Condition()
        self._free = False

    def let_go(self):
        with self._told:
            self._free = True
            self._told.notify_all()

    def __call__(self, method, path, **kwargs):
        if path != "/stop":
            return super().__call__(method, path, **kwargs)
        with self._told:
            self.stops.append(kwargs["json"]["key"])
            self._told.notify_all()
        return Reply({"stopped": 1})

    def _run(self, body, timeout):
        reply = super()._run(body, timeout)
        node_id = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        key = body.get("stop_key")
        with self._told:
            if node_id in self.holds:
                self.began.set()
                self._told.wait_for(lambda: self._free or key in self.stops, HELD_S)
            return Reply(STOPPED) if key in self.stops else reply


@pytest.fixture()
def sandbox(monkeypatch, tmp_path, people):
    from utk_curio.backend.app.execution import sandbox_client

    folder = tmp_path / "check-reads"
    folder.mkdir()
    fake = StoppableSandbox(sandbox_client.sandbox_request, folder)
    for client in ("execution.node_exec", "execution.sandbox_client", "runs.kept", "projects.output_reads"):
        monkeypatch.setattr(f"utk_curio.backend.app.{client}.sandbox_request", fake)
    yield fake
    # A run a test held ends before the tables go.
    fake.let_go()
    for key in (people.alice_key, people.bob_key):
        _eventually(lambda key=key: _tries(key), lambda left: not left)


def test_a_trys_stop_ends_the_node_it_runs_in_the_sandbox(client, people, sandbox, shown):
    """bob's chat's try of Grid is stopped while Grid's code runs. The sandbox
    is told to stop, once, by the key Grid's request carried. Grid's run ends,
    so bob's place comes back and the try is forgotten, and nothing it made is
    read."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    sandbox.holds.add("grid")

    status, text = _try(people, pid, {"nodeIds": ["grid"]}, stopping=sandbox.began.is_set)

    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert _eventually(lambda: list(sandbox.stops), bool), (
        f"the sandbox was not told to stop Grid's run in the {WAIT_S:g} s after Stop"
    )
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == [], (
        "Grid's run ended and bob's place did not come back"
    )
    run = sandbox.body("grid")
    assert sandbox.stops == [run["stop_key"]]
    assert _eventually(lambda: list(sandbox.forgotten), bool) == [run["session_id"]]
    assert (sandbox.ran(), sandbox.reads, sandbox.checked) == (["grid"], [], [])
