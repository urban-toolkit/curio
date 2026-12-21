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
soon, the same way.

A try runs only the nodes above its named nodes that they read; a named view
of what the try made and of what the canvas shows says why its output is not
read; checks a try cannot run say so; and what a failed step printed reaches
an invited editor's check only as its error's last line.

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
    assert (started.get("name"), started.get("checkOf")) == ("Evaluator", "Grid"), started
    assert (run_started.get("name"), run_started.get("nodeTitle")) == ("Evaluator", "Grid"), run_started
    assert (run_ended.get("name"), run_ended.get("nodeTitle"), run_ended.get("outcome")) == (
        "Evaluator", "Grid", outcome), run_ended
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
    assert (started.get("name"), started.get("checkOf")) == ("Evaluator", "Grid"), told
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
    in the sandbox. The try answers within BOUND_S that it was stopped and
    nothing it made was read or kept, while the step goes on, holding its
    place among bob's agent jobs. Once the step ends, its place is given back
    and the try forgotten, and nothing of it is read."""
    nodes, edges = _street_trees()
    pid = _dataflow(client, people, nodes, edges)
    shown["load"] = "saved-load"
    stop, go = threading.Event(), threading.Event()

    def held(_node_id):
        stop.set()
        go.wait(HOLD_S)

    sandbox.during = held
    began = time.monotonic()
    try:
        status, text = _try(people, pid, {"nodeIds": ["grid"]}, stopping=stop.is_set)
        took = time.monotonic() - began
        holding = _tries(people.bob_key)
        forgotten = list(sandbox.forgotten)
    finally:
        go.set()
    assert took < BOUND_S, f"the try went on {took:.1f} s past its turn's Stop while Grid's step ran"
    assert holding, "the try gave its place back before its step ended"
    assert forgotten == [], "the try was forgotten before its step ended"
    assert (status, str(text)) == ("error", _message("dataflow-try.stopped-while-running"))
    assert _eventually(lambda: _tries(people.bob_key), lambda left: not left) == []
    assert _eventually(lambda: list(sandbox.forgotten), bool) == [sandbox.body("grid")["session_id"]]
    assert (sandbox.reads, sandbox.checked) == ([], [])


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
