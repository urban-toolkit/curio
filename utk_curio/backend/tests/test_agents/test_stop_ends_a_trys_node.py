"""Stop ends the node an agent's try runs, in the sandbox too.

bob's agent runs Grid in a try on alice's dataflow, and bob presses Stop while
Grid's code runs in the sandbox. The turn ends at once, as before, and the
sandbox is told to stop Grid's run, by the key its request carried: bob's
place comes back when the run has ended, and nothing of the try is kept. One
stop ends every step the try has in the sandbox, and one that finds none there
tells it nothing, such as the stop of a try whose map tiles still come, which
asks for no more of them. The builders' check, which runs its node as a try,
ends so too, however its turn ends. A sandbox that does not answer the stop, or
refuses it, holds no turn back: Grid's run then goes on to its own end.

The sandbox and the dataflow are ``test_dataflow_try``'s: a fake sandbox
behind ``sandbox_request``, here one that also answers ``/stop``.
"""
from __future__ import annotations

import threading

import pytest

from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.run_stops import every_stop_told
from utk_curio.backend.tests.test_agents.test_builders_check_run import (  # noqa: F401 - builder is a fixture
    LAST,
    REQUEST,
    VERDICT,
    _asked,
    _end,
    _tries,
    builder,
)
from utk_curio.backend.tests.test_agents.test_calls_end_at_stop_and_clock import _Clock
from utk_curio.backend.tests.test_agents.test_dataflow_try import (  # noqa: F401 - app, people and shown are fixtures
    FakeSandbox,
    Reply,
    _auth,
    _dataflow,
    _edge,
    _message,
    _node,
    _street_trees,
    _try,
    app,
    people,
    shown,
)
from utk_curio.backend.tests.test_agents.test_turn_jobs import WAIT_S, _eventually, _Model
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    calls,
    service,
    source,
    sources,
)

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
    :attr:`began` is set once a run of each of those nodes goes on, and
    :attr:`stops` holds the key of each ``/stop``, in the order they came.

    Told to in :attr:`on_stop`, it ``refuses`` each ``/stop``, or keeps
    ``silent`` on it until the test lets it go; it ends no run either way.
    :attr:`answered` counts those it has answered."""

    def __init__(self, real, folder):
        super().__init__(real, folder)
        self.holds = set()
        self.began = threading.Event()
        self.stops = []
        self.on_stop = "ends the runs"
        self.answered = 0
        self._going = set()
        self._ended = set()
        self._told = threading.Condition()
        self._free = False

    def let_go(self):
        with self._told:
            self._free = True
            self._told.notify_all()

    def __call__(self, method, path, **kwargs):
        if path != "/stop":
            return super().__call__(method, path, **kwargs)
        key = kwargs["json"]["key"]
        with self._told:
            self.stops.append(key)
            if self.on_stop == "ends the runs":
                self._ended.add(key)
            elif self.on_stop == "silent":
                self._told.wait_for(lambda: self._free, HELD_S)
            self.answered += 1
            self._told.notify_all()
        if self.on_stop == "refuses":
            return Reply({"error": "unavailable"}, 503)
        return Reply({"stopped": 1})

    def _run(self, body, timeout):
        reply = super()._run(body, timeout)
        node_id = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        key = body.get("stop_key")
        with self._told:
            if node_id in self.holds:
                self._going.add(node_id)
                if self._going == self.holds:
                    self.began.set()
                self._told.wait_for(lambda: self._free or key in self._ended, HELD_S)
            return Reply(STOPPED) if key in self._ended else reply


@pytest.fixture()
def sandbox(monkeypatch, tmp_path, people):
    from utk_curio.backend.app.execution import sandbox_client

    every_stop_told()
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


@pytest.fixture()
def trees(client, people, sandbox, shown):
    """alice's dataflow of street trees, with Bars beside Grid, both on what
    her canvas shows of Load: its id."""
    nodes, edges = _street_trees()
    shown["load"] = "saved-load"
    return _dataflow(client, people, nodes + [_node("bars")], edges + [_edge("load", "bars")])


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


def test_one_stop_ends_every_step_a_try_has_in_the_sandbox(people, sandbox, trees):
    """bob's try of Grid and Bars runs both at once. Each request carries the
    try's one key, so one stop ends the two."""
    sandbox.holds.update(("grid", "bars"))

    status, text = _try(people, trees, {"nodeIds": ["grid", "bars"]}, stopping=sandbox.began.is_set)

    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == [], (
        "bob's place did not come back: a step of his try went on after its stop"
    )
    every_stop_told()
    assert sorted(sandbox.ran()) == ["bars", "grid"]
    assert [sandbox.body(node)["stop_key"] for node in ("grid", "bars")] == sandbox.stops * 2


def test_a_try_one_of_whose_steps_ends_right_after_the_stop_is_answered_as_stopped(
        people, sandbox, trees, monkeypatch):
    """bob presses Stop while Grid's code runs in the sandbox, and Bars's run
    ends right after, a while before his turn next looks at its Stop. The try
    answers that it was stopped, and nothing it made is read."""
    from utk_curio.backend.app.agents.application import dataflow_tries

    def bars_ends_after_the_stop(node_id):
        if node_id == "bars":
            sandbox.began.wait(WAIT_S)

    monkeypatch.setattr(dataflow_tries, "LOOK_S", 2.0)
    sandbox.holds.add("grid")
    sandbox.during = bars_ends_after_the_stop

    status, text = _try(people, trees, {"nodeIds": ["grid", "bars"]}, stopping=sandbox.began.is_set)

    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []
    every_stop_told()
    assert sandbox.stops == [sandbox.body("grid")["stop_key"]]
    assert (sorted(sandbox.ran()), sandbox.reads, sandbox.checked) == (["bars", "grid"], [], [])


@pytest.mark.parametrize("ended_by", ["stop", "clock", "detach"])
def test_a_builders_checks_run_ends_with_its_turn(builder, people, monkeypatch, ended_by):
    """alice's Node Builder hands Grid's code to the builders' check, which
    runs Grid. While Grid's code runs in the sandbox she presses Stop, or the
    turn's clock runs out, or she takes the agent off the dataflow. Grid's run
    ends with the turn, so her place comes back, the try is forgotten and
    nothing it made is read."""
    sandbox = builder.sandbox
    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    _Model(monkeypatch, REQUEST, VERDICT, LAST)
    sandbox.holds.add("grid")
    ask_id = _asked(builder)
    assert sandbox.began.wait(WAIT_S), "Grid's run never began"

    if ended_by == "detach":
        detached = builder.client.delete(f"/api/agents/projects/{builder.project}/attachments/{builder.att}",
                                         headers=_auth(builder.token))
        assert detached.status_code == 200, detached.get_data(as_text=True)
    else:
        _end(builder, ask_id, clock)

    assert _eventually(lambda: _tries(people.alice_key), lambda left: not left) == [], (
        "alice's place did not come back: Grid's run went on after its turn"
    )
    every_stop_told()
    run = sandbox.body("grid")
    assert sandbox.stops == [run["stop_key"]]
    assert _eventually(lambda: list(sandbox.forgotten), bool) == [run["session_id"]]
    assert (sandbox.ran(), sandbox.reads, sandbox.checked) == (["grid"], [], [])


def test_a_try_ends_at_its_stop_while_the_sandbox_does_not_answer_it(people, sandbox, trees):
    """The sandbox reads the ``/stop`` and says nothing, and Grid's run goes
    on. bob's try answers its Stop all the same, holding his place until the
    run has ended, and nothing the run makes is read."""
    sandbox.holds.add("grid")
    sandbox.on_stop = "silent"

    status, text = _try(people, trees, {"nodeIds": ["grid"]}, stopping=sandbox.began.is_set)
    answered = sandbox.answered
    asked = _eventually(lambda: list(sandbox.stops), bool)
    holding = _tries(people.bob_key)
    sandbox.let_go()

    assert answered == 0, "the try waited for the sandbox to answer its stop"
    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert asked == [sandbox.body("grid")["stop_key"]]
    assert holding, "the try gave its place back before Grid's run ended"
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []
    assert (sandbox.reads, sandbox.checked) == ([], [])


def test_a_node_whose_stop_the_sandbox_refuses_runs_to_its_end_and_holds_its_place(
        people, sandbox, trees, monkeypatch):
    """The sandbox refuses the stop each time it is asked. bob's try has
    answered; Grid's run goes on, holding his place, and once it ends by
    itself the place comes back, the try is forgotten and nothing the run
    made is read."""
    from utk_curio.backend.app.execution import run_stop

    monkeypatch.setattr(run_stop, "STOP_PAUSE_S", 0)
    sandbox.holds.add("grid")
    sandbox.on_stop = "refuses"

    status, text = _try(people, trees, {"nodeIds": ["grid"]}, stopping=sandbox.began.is_set)
    every_stop_told()
    holding, forgotten = _tries(people.bob_key), list(sandbox.forgotten)
    sandbox.let_go()

    run = sandbox.body("grid")
    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert sandbox.stops == [run["stop_key"]] * run_stop.STOP_ATTEMPTS
    assert holding, "the try gave its place back before Grid's run ended"
    assert forgotten == [], "the try was forgotten before Grid's run ended"
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []
    assert _eventually(lambda: list(sandbox.forgotten), bool) == [run["session_id"]]
    assert (sandbox.reads, sandbox.checked) == ([], [])


def test_a_stop_while_what_a_try_made_is_read_tells_the_sandbox_nothing(people, sandbox, trees, monkeypatch):
    """Grid's run is over, and there is nothing of the try to end."""
    reading, go = threading.Event(), threading.Event()
    read = sandbox._read

    def held_read(kwargs):
        reading.set()
        go.wait(HELD_S)
        return read(kwargs)

    monkeypatch.setattr(sandbox, "_read", held_read)
    try:
        status, text = _try(people, trees, {"nodeIds": ["grid"]}, stopping=reading.is_set)
    finally:
        go.set()

    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    every_stop_told()
    assert sandbox.stops == []
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []


def test_a_try_stopped_while_its_map_tiles_come_asks_for_no_more_and_keeps_those_that_came(
        client, people, sandbox, source, service, calls, monkeypatch):
    """Aerial reads 32 map tiles of a photo of alice's, and she stops its try
    once the first of them came. No tile is asked for after that. The server
    keeps those that came, and Aerial's code never reaches the sandbox, which
    is told nothing."""
    from utk_curio.backend.app.discovery.application.tile_rules import WAITING_OF_A_RUN
    from utk_curio.backend.app.execution import node_exec

    photo, tiles = tile_runs.add_photo(people.alice, source)["id"], tile_runs.tiles_of(source, 32)
    pid = _dataflow(client, people, [_node("aerial", tile_runs.code_of(photo, tiles))])
    pressed, stops, came, by_then = threading.Event(), [], [], []
    execute = node_exec._execute

    def noted(user, session_token, run, *, language):
        stops.append(run.stop)
        return execute(user, session_token, run, language=language)

    def after(call, answer):
        if call == "ask" and answer.here:
            came.extend(answer.here)
            by_then.extend(calls.made)
            pressed.set()
            stops[0].wait(WAIT_S)

    monkeypatch.setattr(node_exec, "_execute", noted)
    calls.after = after

    status, text = _try(people, pid, {"nodeIds": ["aerial"]}, asker=people.alice, stopping=pressed.is_set)

    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert _eventually(lambda: _tries(people.alice_key), lambda left: not left) == [], "the try never ended"
    assert calls.made == [*by_then, "end"], "tiles were asked for after the stop"
    assert set(service.asked) <= set(tiles[:WAITING_OF_A_RUN])
    assert came and set(tile_runs.names_of(came)) <= set(tile_runs.stored(tile_runs.digest_of(source)))
    every_stop_told()
    assert (sandbox.ran(), sandbox.stops) == ([], [])
