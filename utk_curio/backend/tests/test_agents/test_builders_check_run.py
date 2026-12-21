"""The builders' check in the builder's chat: the sign of its run, and Stop.

alice's Node Builder, attached to Grid, hands the code it wrote to the
builders' check (``content.quality.evaluate``), which Curio answers by
running Grid once as a try that keeps nothing before the Evaluator reads a
word (``builders_check.py``, ``dataflow_tries.for_a_check``). The turn's
events say so as it happens, to every tab that follows the turn: the hand-off
names the agent it asks and the node it checks, by their names; then Grid's
run starts, with the time it started, and ends, with how it ended and how
long it took. A check that runs nothing says nothing of a run.

A Stop of the turn, or its clock, while Grid's step runs or while what it
made is read, ends the turn at once: nothing the run makes is read on or
kept, the Evaluator is never asked, and the turn's record says why, in words
the builder reads again. The step goes on in the sandbox, holding its place
among alice's agent jobs until it ends; then its place is given back and the
try forgotten. A chat's ``dataflow.try`` stopped while its step runs ends as
soon, the same way. A stopped step holds only its own place: the same chat's
next check or try runs while one of the asker's two places is free, and is
told that no place is free once stopped steps hold both.

A try runs only the nodes above its named nodes that they read; a named view
of what the try made and of what the canvas shows says why its output is not
read; checks a try cannot run say so; and what a failed step printed reaches
an invited editor's check only as the line that names its error.

The sandbox and the dataflow are ``test_dataflow_try``'s: a fake sandbox
behind ``sandbox_request``, alice's dataflow of street trees, Load feeding
Grid feeding After, and bob, an editor she invited. The model is
``test_turn_jobs``'s. Each test's first check is of what main lacks, so a
before-run fails test by test at an assertion.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests.test_agents.test_calls_end_at_stop_and_clock import BOUND_S, _Clock, _deadline_line
from utk_curio.backend.tests.test_agents.test_dataflow_try import (  # noqa: F401 - app, people, sandbox and shown are fixtures
    CHART,
    CHECK_ASKED,
    GRID_GOAL,
    NODE_BUILDER,
    Reply,
    _answer,
    _auth,
    _by_node,
    _check,
    _dataflow,
    _edge,
    _message,
    _node,
    _street_trees,
    _try,
    app,
    people,
    sandbox,
    shown,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _person
from utk_curio.backend.tests.test_agents.test_turn_jobs import (
    WAIT_S,
    _ask,
    _end_turns,
    _eventually,
    _followed,
    _Model,
    _session,
)

#: The longest a held step or read waits here: past BOUND_S, so a checkout
#: whose Stop waits for the step fails at its bound; each test lets it go.
HOLD_S = 2 * BOUND_S
#: The longest a step held by :class:`_Steps` waits: past every wait of the
#: tests that hold it, which let it go themselves once they have looked.
HELD_S = 4 * WAIT_S
#: The builder's request of the check, as its model writes it.
REQUEST = "```curio.v1\n" + json.dumps({"delegateRequest": {
    "capability": "content.quality.evaluate", "inputs": CHECK_ASKED}}) + "\n```"
#: The Evaluator's answer, and the builder's last.
VERDICT = "[note] The code keeps every tree. Evidence: `return input_0`.\nVerdict: fits"
LAST = "The check found nothing that contradicts the goal."
ASKED = "Check the code you wrote for Grid"


@pytest.fixture()
def builder(client, people, sandbox, shown):
    """alice's dataflow of street trees, Grid titled Grid with its goal, her
    canvas showing Load's output, and her Node Builder attached to Grid."""
    nodes, edges = _street_trees()
    nodes[1].update(title="Grid", goal=GRID_GOAL)
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    token = people.tokens["alice"]
    base = f"/api/agents/projects/{pid}"
    client.post(f"{base}/install", json={"coord": NODE_BUILDER}, headers=_auth(token))
    attached = client.post(f"{base}/attachments", json={
        "coord": NODE_BUILDER, "target": {"kind": "node", "targetId": "grid"}}, headers=_auth(token))
    assert attached.status_code in (200, 201), attached.get_data(as_text=True)
    yield SimpleNamespace(client=client, project=pid, att=attached.get_json()["attachmentId"], token=token,
                          sandbox=sandbox, grid=nodes[1]["content"])
    _end_turns()
    # A step a test held ends before the tables go.
    _eventually(lambda: _tries(people.alice_key), lambda left: not left)


def _tries(user_key: str) -> list:
    """The tries holding a place among *user_key*'s agent jobs now."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    return [job for job in agent_jobs.live_jobs() if job.user_key == user_key and job.kind == agent_jobs.TRY]


def _asked(flow) -> str:
    """alice asks her Node Builder to check Grid's code; the ask's id."""
    ask_id = uuid.uuid4().hex
    asked = _ask(flow, flow.token, ASKED, ask_id=ask_id)
    assert asked.status_code == 202, asked.get_data(as_text=True)
    return ask_id


def _events(flow, ask_id: str) -> list[tuple[str, dict]]:
    """Each event of the ask, in order, once it has ended: those the ask
    held as its follow began, then those after."""
    said = []
    for envelope in _followed(flow, flow.token, ask_id):
        if envelope["event"] == "snapshot":
            said.extend((kept["event"], kept["data"]) for kept in envelope["data"]["events"])
        else:
            said.append((envelope["event"], envelope["data"]))
    return said


def _hand_off(events) -> list[tuple[str, dict]]:
    """The events of the turn's hand-off and of the check's run."""
    return [(name, data) for name, data in events if name.startswith(("delegate_", "check_run_"))]


def _ended_within(flow, ask_id: str, seconds: float) -> bool:
    """Whether the ask ended within *seconds*: no longer among the chat's asks."""
    asks = _eventually(lambda: _session(flow, flow.token)["asks"],
                       lambda asks: all(one["askId"] != ask_id for one in asks), seconds)
    return all(one["askId"] != ask_id for one in asks)


def _end(flow, ask_id: str, clock) -> None:
    """End the turn: run its clock out, or press its Stop as alice."""
    if clock is not None:
        clock.run_out()
        return
    stopped = flow.client.post(f"/api/agents/projects/{flow.project}/attachments/{flow.att}/turns/{ask_id}/stop",
                               headers=_auth(flow.token))
    assert stopped.status_code == 200, stopped.get_data(as_text=True)


class _Steps:
    """Grid's steps in the sandbox, for the asker *user_key*: a step that
    begins while the test holds them (:meth:`hold`) waits until the test
    lets every held step go (:meth:`release`), and counts as held; any other
    step runs on, noting how many of the asker's tries hold a place as it
    runs (:attr:`beside`)."""

    def __init__(self, user_key: str):
        self.user_key = user_key
        self.lock = threading.Lock()
        self.holding = False
        self.held = 0
        self.go = threading.Event()
        self.beside: list[int] = []

    def hold(self, holding: bool) -> None:
        with self.lock:
            self.holding = holding

    def __call__(self, _node_id) -> None:
        with self.lock:
            held = self.holding
            if held:
                self.held += 1
        if held:
            self.go.wait(HELD_S)
        else:
            self.beside.append(len(_tries(self.user_key)))

    def began(self, count: int):
        """Whether *count* held steps have begun, read when asked: a turn's
        Stop that comes once they have."""
        return lambda: self.held >= count

    def release(self) -> None:
        self.go.set()


def _try_keys(user_key: str) -> list:
    """The keys the agent jobs' registry still holds for *user_key*'s tries:
    a try's key is its attachment's, then ``#`` and more, which no Solve's
    key holds."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    return [key for user, key in list(agent_jobs._REGISTRY._by_key) if user == user_key and "#" in key]


def _checks_asked(model) -> list[dict]:
    """What the Evaluator was handed in each check the model was asked for,
    in order: the task its request ends with, as JSON."""
    tasks = []
    for _thread, messages in list(model.calls):
        asked = str((messages[-1] if messages else {}).get("content") or "")
        if '"nodeContext"' in asked and "\n{" in asked:
            tasks.append(json.loads(asked[asked.index("\n{") + 1:]))
    return tasks


# ---------------------------------------------------------------------------
# The sign of the check's run
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("outcome", ["ran", "failed"])
def test_the_turn_says_the_check_runs_its_node_and_how_long_the_run_took(builder, monkeypatch, outcome):
    """alice's builder hands Grid's code to the check. The turn says, in
    order: the hand-off asks the Evaluator to check Grid, both by their
    names; Grid's run starts, at the time it starts; it ends, saying how it
    ended (it ran, or it failed) and how long it took, a time within which
    the sandbox ran Grid; then the Evaluator's answer comes back."""
    _Model(monkeypatch, REQUEST, VERDICT, LAST)
    ran_at = []
    builder.sandbox.during = lambda _node_id: ran_at.append(time.time())
    if outcome == "failed":
        builder.sandbox.fails.add("grid")

    told = _hand_off(_events(builder, _asked(builder)))

    assert [name for name, _data in told] == [
        "delegate_requested", "delegate_started", "check_run_started", "check_run_ended", "delegate_result",
    ], told
    started, run_started, run_ended = told[1][1], told[2][1], told[3][1]
    # Each names the Evaluator, which Curio ships, so its lines say "the".
    assert (started.get("name"), started.get("shipped"), started.get("checkOf")) == ("Evaluator", True, "Grid"), started
    assert (run_started.get("name"), run_started.get("shipped"), run_started.get("nodeTitle")) == (
        "Evaluator", True, "Grid"), run_started
    assert (run_ended.get("name"), run_ended.get("shipped"), run_ended.get("nodeTitle"), run_ended.get("outcome")) == (
        "Evaluator", True, "Grid", outcome), run_ended
    [when] = ran_at
    assert run_started["startedAt"] <= when <= run_started["startedAt"] + run_ended["durationMs"] / 1000 + 0.01, (
        when, run_started, run_ended)
    assert builder.sandbox.ran() == ["grid"]


def test_a_check_that_runs_nothing_names_its_agent_and_node_and_says_nothing_of_a_run(builder, people, monkeypatch):
    """While Solves of another dataflow of alice's take all her places, the
    check cannot run Grid. The turn's hand-off still names the Evaluator and
    Grid; it says nothing of a run, and nothing runs for the sign."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    for n in range(agent_jobs.MAX_ACTIVE_JOBS_PER_USER):
        agent_jobs.register_job(user_key=people.alice_key, project_id="alices-other-dataflow",
                                attachment_id=f"solving-{n}", kind="solve-batch", job_id=f"alices-solve-{n}")
    _Model(monkeypatch, REQUEST, VERDICT, LAST)

    told = _hand_off(_events(builder, _asked(builder)))

    started = dict(told).get("delegate_started") or {}
    assert (started.get("name"), started.get("shipped"), started.get("checkOf")) == ("Evaluator", True, "Grid"), told
    assert [name for name, _data in told] == ["delegate_requested", "delegate_started", "delegate_result"], told
    assert builder.sandbox.runs == []


# ---------------------------------------------------------------------------
# Stop and the clock while the check's run goes on
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ended_by", ["stop", "clock"])
@pytest.mark.parametrize("waiting_on", ["step", "read"])
def test_stop_or_the_clock_ends_the_turn_while_the_checks_run_goes_on_holding_its_place(
        builder, people, monkeypatch, waiting_on, ended_by):
    """Grid's step runs in the sandbox, or what it made is being read, when
    alice presses Stop or the turn's clock runs out. The turn ends within
    BOUND_S, while the step or the read goes on, its place among alice's
    agent jobs still held and its try not yet forgotten. The Evaluator is
    never asked and the turn holds no card of the check. Its record says
    who stopped it, or that its clock ended it, and why nothing of the run
    is kept: words the builder reads again in a later turn. Grid's code
    stays as the builder wrote it. Once the step or the read ends, its place
    is given back and the try forgotten, and nothing more is read of it."""
    from utk_curio.backend.app.agents.repositories import sessions
    from utk_curio.backend.app.collaboration import dataflow_docs

    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    model = _Model(monkeypatch, REQUEST, VERDICT, LAST)
    entered, go = threading.Event(), threading.Event()

    def held():
        entered.set()
        go.wait(HOLD_S)

    if waiting_on == "step":
        builder.sandbox.during = lambda _node_id: held()
    else:
        read = builder.sandbox._read

        def held_read(kwargs):
            held()
            return read(kwargs)

        monkeypatch.setattr(builder.sandbox, "_read", held_read)
    ask_id = _asked(builder)
    try:
        assert entered.wait(WAIT_S), f"Grid's {waiting_on} never began"
        _end(builder, ask_id, clock)
        ended = _ended_within(builder, ask_id, BOUND_S)
        holding = _tries(people.alice_key)
        forgotten = list(builder.sandbox.forgotten)
    finally:
        go.set()
    assert ended, f"the turn went on {BOUND_S:g} s past its {ended_by} while Grid's {waiting_on} ran"
    assert holding, "the check's run gave its place back before its step ended"
    assert forgotten == [], "the check's try was forgotten before its step ended"
    assert len(model.calls) == 1, "the Evaluator was asked, or the builder again"
    turn = _session(builder, builder.token)["turns"][-1]
    execution = turn["execution"]
    if ended_by == "stop":
        assert (execution["status"], execution.get("stoppedBy")) == ("stopped", _person(people.alice)), execution
    else:
        assert execution.get("endedBy") == "clock", execution
        assert turn["text"].endswith(_deadline_line()), turn["text"]
    note = _message("builders-check.stopped-while-running", node="Grid")
    assert execution.get("stoppedNote") == note, execution
    assert not [part for part in turn.get("content") or [] if part.get("type") == "delegation"], turn["content"]
    later = sessions.context_messages(_session(builder, builder.token)["turns"])
    assert note in later[-1]["content"], later[-1]
    nodes = dataflow_docs.read(people.alice_key, builder.project)["dataflow"]["nodes"]
    assert {node["id"]: node.get("content") for node in nodes}["grid"] == builder.grid
    # The run ends on its own: its place is given back, and its try forgotten.
    assert _eventually(lambda: _tries(people.alice_key), lambda left: not left) == []
    session = builder.sandbox.body("grid")["session_id"]
    assert _eventually(lambda: list(builder.sandbox.forgotten), bool) == [session]
    assert builder.sandbox.checked == [], "what the stopped run made was checked after its Stop"
    if waiting_on == "step":
        assert builder.sandbox.reads == [], "what the stopped run made was read after its Stop"


def test_a_chats_try_stopped_while_its_step_runs_ends_at_once_and_holds_its_place_until_the_step_ends(
        client, people, sandbox, shown):
    """bob's chat's try of Grid: the turn's Stop comes while Grid's step runs
    in the sandbox. The try answers within BOUND_S of the Stop that it was
    stopped and nothing it made was read or kept, while the step goes on,
    holding its place among bob's agent jobs. Once the step ends, its place
    is given back and the try forgotten, and nothing of it is read."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    stop, go, step_ended = threading.Event(), threading.Event(), threading.Event()
    stopped_at = []

    def held(_node_id):
        stopped_at.append(time.monotonic())
        stop.set()
        go.wait(HOLD_S)
        step_ended.set()

    sandbox.during = held
    try:
        status, text = _try(people, pid, {"nodeIds": ["grid"]}, stopping=stop.is_set)
        answered_at = time.monotonic()
        step_ran_on = not step_ended.is_set()
        holding = _tries(people.bob_key)
        forgotten = list(sandbox.forgotten)
    finally:
        go.set()
    [stopped] = stopped_at
    took = answered_at - stopped
    assert took < BOUND_S, f"the try went on {took:.1f} s past its turn's Stop while Grid's step ran"
    assert step_ran_on, "the try answered only once Grid's step had ended"
    assert holding, "the try gave its place back before its step ended"
    assert forgotten == [], "the try was forgotten before its step ended"
    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []
    assert _eventually(lambda: list(sandbox.forgotten), bool) == [sandbox.body("grid")["session_id"]]
    assert (sandbox.reads, sandbox.checked) == ([], [])


# ---------------------------------------------------------------------------
# After Stop: the same chat's next check, and its next try
# ---------------------------------------------------------------------------

def test_after_stop_the_same_chats_next_check_runs_while_a_place_is_free_and_is_told_none_is_when_both_are_held(
        builder, people, monkeypatch):
    """I1: alice's builder hands Grid's code to the check, and she presses
    Stop while Grid's step is held in the sandbox: the turn ends, and the
    step runs on, holding one of her two places. She asks again in the same
    chat: the new check runs Grid while the stopped step still holds its
    place, the turn says so, and the Evaluator reads how Grid ran. Stopped
    once more while Grid's step is held, the two stopped steps hold both her
    places: the chat's next check is told that no place was free, and says
    nothing of a run. Once the steps end, every place is given back, and no
    try's key is left."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    model = _Model(monkeypatch, REQUEST, REQUEST, VERDICT, LAST, REQUEST, REQUEST, VERDICT, LAST)
    steps = _Steps(people.alice_key)
    builder.sandbox.during = steps
    try:
        steps.hold(True)
        first = _asked(builder)
        assert _eventually(steps.began(1), bool), "Grid's step never began"
        _end(builder, first, None)
        assert _ended_within(builder, first, BOUND_S), f"the turn went on {BOUND_S:g} s past its Stop"
        steps.hold(False)

        told = _hand_off(_events(builder, _asked(builder)))

        assert [name for name, _data in told] == [
            "delegate_requested", "delegate_started", "check_run_started", "check_run_ended", "delegate_result",
        ], told
        assert told[3][1].get("outcome") == "ran", told[3]
        assert steps.beside == [2], f"Grid ran beside {steps.beside} of alice's tries, not beside the stopped one"
        [ran] = _checks_asked(model)
        assert [(entry["nodeId"], entry["status"]) for entry in ran["run"]["nodes"]] == [("grid", "ran")], ran["run"]

        steps.hold(True)
        third = _asked(builder)
        assert _eventually(steps.began(2), bool), "Grid's step never began"
        _end(builder, third, None)
        assert _ended_within(builder, third, BOUND_S), f"the turn went on {BOUND_S:g} s past its Stop"
        steps.hold(False)
        holding = _tries(people.alice_key)
        assert len({job.key for job in holding}) == len(holding) == agent_jobs.MAX_ACTIVE_JOBS_PER_USER, holding

        told = _hand_off(_events(builder, _asked(builder)))

        assert [name for name, _data in told] == ["delegate_requested", "delegate_started", "delegate_result"], told
        assert builder.sandbox.ran() == ["grid"] * 3, builder.sandbox.ran()
        assert _checks_asked(model)[-1]["run"] == {"notRun": _message("builders-check.busy")}
    finally:
        steps.release()
    assert _eventually(lambda: _tries(people.alice_key), lambda left: not left) == []
    assert _try_keys(people.alice_key) == []
    assert [agent_jobs.get_job(job.job_id) for job in holding] == [None] * len(holding)


def test_after_stop_the_same_chats_next_try_runs_while_a_place_is_free_and_is_told_none_is_when_both_are_held(
        client, people, sandbox, shown):
    """I1: bob's chat's try of Grid is stopped while Grid's step is held in
    the sandbox, which goes on holding one of bob's two places. The same
    chat's next try runs Grid while the stopped step still holds its place,
    and answers how Grid ran. Stopped once more while Grid's step is held,
    the two stopped steps hold both his places: the chat's next try is told
    that none is free, and runs nothing. Once the steps end, every place is
    given back, and no try's key is left."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    steps = _Steps(people.bob_key)
    sandbox.during = steps
    stopped = ("error", _message("dataflow-try.stopped-while-running"))
    try:
        steps.hold(True)
        status, text = _try(people, pid, {"nodeIds": ["grid"]}, stopping=steps.began(1))
        steps.hold(False)
        assert (status, str(text)) == stopped

        grid = _by_node(_answer(_try(people, pid, {"nodeIds": ["grid"]})))["grid"]

        assert grid["status"] == "ran", grid
        assert steps.beside == [2], f"Grid ran beside {steps.beside} of bob's tries, not beside the stopped one"

        steps.hold(True)
        status, text = _try(people, pid, {"nodeIds": ["grid"]}, stopping=steps.began(2))
        steps.hold(False)
        assert (status, str(text)) == stopped
        holding = _tries(people.bob_key)
        assert len({job.key for job in holding}) == len(holding) == agent_jobs.MAX_ACTIVE_JOBS_PER_USER, holding

        status, text = _try(people, pid, {"nodeIds": ["grid"]})

        busy = _message("dataflow-try.busy", count=agent_jobs.MAX_ACTIVE_JOBS_PER_USER)
        assert (status, str(text)) == ("error", busy)
        assert sandbox.ran() == ["grid"] * 3, sandbox.ran()
    finally:
        steps.release()
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []
    assert _try_keys(people.bob_key) == []
    assert [agent_jobs.get_job(job.job_id) for job in holding] == [None] * len(holding)


# ---------------------------------------------------------------------------
# What a try runs and answers
# ---------------------------------------------------------------------------

def test_a_try_runs_no_node_above_an_input_that_hands_on_what_the_canvas_shows(client, people, sandbox, shown):
    """P1: alice's canvas shows bob Grid's output and none of Load's. bob's
    try of After runs After alone, on what the canvas shows of Grid: Load,
    above Grid, is not read by any node the try runs, and does not run."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["grid"] = "saved-grid"

    answer = _answer(_try(people, pid, {"nodeIds": ["after"]}))

    assert sandbox.ran() == ["after"]
    assert sandbox.body("after")["file_path"] == "saved-grid"
    assert [(entry["nodeId"], entry["status"]) for entry in answer["nodes"]] == [("after", "ran")]


def _chart_of_two(client, people, shown):
    """alice's dataflow where Chart, a view the server hands on, draws Grid,
    which no canvas output stands for, and Trees, whose output the canvas
    shows; Load, which feeds Grid, shows its output too."""
    pid = _dataflow(client, people, [
        _node("load", "return 'rows'"),
        _node("grid"),
        _node("trees", "return 'trees'"),
        {"id": "chart", "type": CHART, "content": "{}"},
    ], [_edge("load", "grid"), _edge("grid", "chart"),
        {"id": "trees-chart", "source": "trees", "target": "chart", "targetHandle": "in_1"}])
    shown.update({"load": "saved-load", "trees": "saved-trees"})
    return pid


def test_a_named_view_of_what_the_try_made_and_what_the_canvas_shows_says_why_it_is_not_read(
        client, people, sandbox, shown):
    """P3: bob's try names Chart, with a check. The try runs Grid; Chart is
    handed what Grid made and what the canvas shows of Trees. Its entry says
    why its output is not read, and why its check did not run: neither is
    left out without a word."""
    pid = _chart_of_two(client, people, shown)

    chart = _by_node(_answer(_try(people, pid, {"nodeIds": ["chart"],
                                                "checks": {"chart": [{"check": "rows", "min": 1}]}})))["chart"]

    assert sandbox.ran() == ["grid"]
    assert chart.get("output") is not None, f"Chart's output is left out without a word: {chart}"
    assert "checks" in chart or "checksNotRun" in chart, f"Chart's check is left out without a word: {chart}"
    why = _message("dataflow-try.view-partly-tried")
    assert (chart["output"], chart.get("checksNotRun")) == ({"unread": why}, why), chart


def test_checks_on_a_named_node_that_made_nothing_say_they_did_not_run(client, people, sandbox):
    """P3: bob's try names Grid with a check, and Grid fails: its entry says
    the check did not run, as Grid made nothing to check."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    sandbox.fails.add("grid")

    grid = _by_node(_answer(_try(people, pid, {"nodeIds": ["grid"],
                                               "checks": {"grid": [{"check": "rows", "min": 1}]}})))["grid"]

    assert grid["status"] == "failed", grid
    assert "checks" in grid or "checksNotRun" in grid, f"Grid's check is left out without a word: {grid}"
    assert grid["checksNotRun"] == _message("dataflow-try.checks-no-output"), grid


# ---------------------------------------------------------------------------
# What a failed step printed, in an editor's check
# ---------------------------------------------------------------------------

#: What Grid prints as it fails: a line holding a row of its input, then its
#: error.
PRINTED = "Reading the street trees\nrow 2: oak, 31 Elm Street\nValueError: the period column is empty"


def test_a_failed_steps_tail_reaches_an_editors_check_only_as_its_errors_last_line(
        client, people, sandbox, shown, monkeypatch):
    """B14: what a failed step printed is its asker's own result, and the
    check's reply is read by everyone in the dataflow. alice owns it: her
    check of Grid, which fails, holds the end of what Grid printed. bob, an
    editor she invited, asks, and his check runs Grid as him: it holds only
    the error's last line."""
    ran = sandbox._run

    def printing(body, timeout):
        reply = ran(body, timeout)
        if "# node grid\n" not in body["code"]:
            return reply
        return Reply({"stdout": [], "stderr": PRINTED, "output": {"path": "", "dataType": "str"}})

    monkeypatch.setattr(sandbox, "_run", printing)
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    [alices] = _check(people, pid, "grid")["run"]["nodes"]
    [bobs] = _check(people, pid, "grid", asker=people.bob)["run"]["nodes"]

    assert (alices["status"], bobs["status"]) == ("failed", "failed")
    assert "31 Elm Street" in alices["error"], alices
    assert bobs["error"] == "ValueError: the period column is empty", bobs


#: The frames of Node's own under a JavaScript node's, as the sandbox runs
#: its code: ``js_wrapper.mjs`` filled in and piped to ``node
#: --input-type=commonjs`` (``worker.run_js_script``), as Node 26 printed them.
_NODES_FRAMES = (
    "    at runScriptInThisContext (node:internal/vm:219:10)\n"
    "    at node:internal/process/execution:485:12\n"
    "    at [stdin]-wrapper:6:24\n"
    "    at runScriptInContext (node:internal/process/execution:483:60)\n"
    "    at evalFunction (node:internal/process/execution:96:30)\n"
    "    at evalScript (node:internal/process/execution:108:3)\n"
    "    at node:internal/main/eval_stdin:51:5"
)
#: What the sandbox writes for a JavaScript node whose code throws: the
#: wrapper's ``e.message + '\n' + (e.stack || '')`` (``js_wrapper.mjs``),
#: the step's stderr (``worker.execute_js_code``). Its code's
#: ``throw new Error("boom")``, and its ``rows.map(...)`` of rows that are
#: no list.
JS_THROWN = "boom\nError: boom\n    at [stdin]:139:11\n    at [stdin]:140:7\n    at [stdin]:152:3\n" + _NODES_FRAMES
JS_NOT_A_FUNCTION = ("rows.map is not a function\nTypeError: rows.map is not a function\n"
                     "    at [stdin]:140:17\n    at [stdin]:141:7\n    at [stdin]:153:3\n" + _NODES_FRAMES)
#: What the sandbox writes for a JavaScript node whose code Node cannot
#: parse: no result comes, so Node's own stderr, stripped
#: (``worker.execute_js_code``).
JS_UNPARSED = (
    "[stdin]:139\n"
    "    return input_0.map((row) => row.tree;\n"
    "                                    ^^^^\n"
    "\n"
    "SyntaxError: missing ) after argument list\n"
    "    at makeContextifyScript (node:internal/vm:194:14)\n"
    "    at compileScript (node:internal/process/execution:422:10)\n"
    "    at node:internal/process/execution:486:25\n"
    "    at [stdin]-wrapper:6:24\n"
    "    at runScriptInContext (node:internal/process/execution:483:60)\n"
    "    at evalFunction (node:internal/process/execution:96:30)\n"
    "    at evalScript (node:internal/process/execution:108:3)\n"
    "    at node:internal/main/eval_stdin:51:5\n"
    "    at Socket.<anonymous> (node:internal/process/execution:239:5)\n"
    "    at Socket.emit (node:events:526:24)\n"
    "\n"
    "Node.js v26.8.2"
)
#: The start of what the sandbox writes for a Python node whose code raises:
#: ``traceback.format_exc()`` in ``worker.execute_code``, whose call of the
#: node's ``userCode``, compiled as ``<string>`` (``user_code.py``), is the
#: frame above the node's own.
_PYTHONS_FRAMES = (
    "Traceback (most recent call last):\n"
    '  File "/app/utk_curio/sandbox/app/worker.py", line 728, in execute_code\n'
    "    output = ns['userCode'](**inputs)\n"
    "             ^^^^^^^^^^^^^^^^^^^^^^^^\n"
)
#: What DuckDB's binder says of a query that names a column its table lacks.
_NO_SUCH_COLUMN = 'Binder Error: Referenced column "speceis" not found in FROM clause!'
#: A Python node's error whose message runs over several lines.
SEVERAL_LINES = (_PYTHONS_FRAMES + '  File "<string>", line 2, in userCode\n'
                 "ValueError: the period column holds values the Period widget does not offer:\n"
                 "  Week\n"
                 "  Fortnight\n")
#: A Python node that wrote a row to stderr as it read it, then failed a
#: bare ``assert``, whose error has no words: what its code wrote, then
#: Python's traceback (``worker.execute_code``).
WROTE_THEN_ASSERTED = ("Status: oak, 31 Elm Street\n" + _PYTHONS_FRAMES
                       + '  File "<string>", line 4, in userCode\nAssertionError\n')


def _binder_error(module: str) -> str:
    """What the sandbox writes for a Python node whose DuckDB query names a
    column its table lacks, the exception's module named *module*: DuckDB
    1.5 names it ``_duckdb``, earlier ones ``duckdb.duckdb``. Below the
    error's line, the columns it could have meant, then the query's line
    and a caret under the column."""
    return (_PYTHONS_FRAMES + '  File "<string>", line 5, in userCode\n'
            f"{module}.BinderException: {_NO_SUCH_COLUMN}\n"
            'Candidate bindings: "species", "tree"\n'
            "\n"
            "LINE 1: SELECT speceis FROM input_0\n"
            "               ^\n")


@pytest.mark.parametrize("printed, line", [
    pytest.param(JS_THROWN, "Error: boom", id="javascript-error"),
    pytest.param(JS_NOT_A_FUNCTION, "TypeError: rows.map is not a function", id="javascript-type-error"),
    pytest.param(JS_UNPARSED, "SyntaxError: missing ) after argument list", id="javascript-unparsed"),
    pytest.param(_binder_error("_duckdb"), f"_duckdb.BinderException: {_NO_SUCH_COLUMN}", id="duckdb-binder"),
    pytest.param(_binder_error("duckdb.duckdb"), f"duckdb.duckdb.BinderException: {_NO_SUCH_COLUMN}",
                 id="duckdb-binder-named-duckdb-duckdb"),
    pytest.param(SEVERAL_LINES, "ValueError: the period column holds values the Period widget does not offer:",
                 id="python-message-of-several-lines"),
    pytest.param(WROTE_THEN_ASSERTED, "AssertionError", id="python-error-of-no-words-under-a-written-row"),
])
def test_an_editors_check_of_a_failed_step_holds_the_line_that_names_its_error(
        client, people, sandbox, shown, monkeypatch, printed, line):
    """I2: Grid fails, printing what the sandbox writes for a failed step:
    a JavaScript error with its stack, a JavaScript node Node could not
    parse, a DuckDB binder error under Python's traceback, a Python error
    whose message runs over several lines, or one of no words under a row
    its code wrote to stderr. bob, an editor alice invited, asks for the
    check, which runs Grid as him: it holds the line that names Grid's
    error, never a frame of a stack, a caret line, a query's line, Node's
    version, the message's later lines or a line the code wrote."""
    ran = sandbox._run

    def printing(body, timeout):
        reply = ran(body, timeout)
        if "# node grid\n" not in body["code"]:
            return reply
        return Reply({"stdout": [], "stderr": printed, "output": {"path": "", "dataType": "str"}})

    monkeypatch.setattr(sandbox, "_run", printing)
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"

    [bobs] = _check(people, pid, "grid", asker=people.bob)["run"]["nodes"]

    assert bobs["status"] == "failed", bobs
    assert bobs["error"] == line, bobs
