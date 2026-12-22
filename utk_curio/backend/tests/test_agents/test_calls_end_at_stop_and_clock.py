"""Stop and the clock end every model call made for a turn, within seconds.

A turn's Stop and its clock (``policy.TURN_DEADLINE_S``, 15 minutes) were
read between a stream's pieces and between rounds only. A blocking round's
call, a delegate's and a Solve's builder each waited for their model's whole
answer, so a slow model kept a turn going past its Stop, and past its clock,
for as long as it wrote. Now every model call made for a turn is made under
its Stop and its clock (``providers.bounded``): it ends within seconds of
either, whatever it waits for, what landed before it stays, and the turn ends
with its Stop, or with its clock's line. A Solve's builder ends at the
Solve's Stop and at its session's deadline, and Solve this node's at the
node's budget. A turn that Stop or the clock ends right after a plan's
refusal shows the plan's card, as a turn that answers then does.

The calls made once the work is over are bounded too: the title a turn's
first message asks for, which a turn the clock ended asks for no more, and
the Dataset Finder a loader's rounds ask after their last round, in Build &
validate and in Solve this node as in a Solve's batch: a Stop ends the
rounds as stopped, and at the node's budget the node keeps its failure. A
build's Stop ends its builder's call as a Solve's does. The call made before
a turn's rounds is bounded as well: the native-tools trial, which a turn's
preparation makes on a model whose answer Curio has not kept yet, and a
delegate's preparation the same. A Stop or the clock ends it within seconds,
no answer is kept, and the next turn asks again.

The model is Curio's scripted one (``testing_provider``): a held reply
(``{"hold": name}``) waits as a slow model does, until the test lets it go,
and the call it answers ends as a real one does. A model server on 127.0.0.1
shows the same of a real call: it ends as soon, and its connection is shut,
so its server stops writing, and so does a call whose server has not begun
to answer, on an OpenAI-compatible server, on Anthropic's API and on
Gemini's, whole or streamed: its connection is shut from the moment it is
made. A call made under a bound that answered closes the HTTP client it was
sent with as it returns, as an ended call does. Each wait is bounded
(``BOUND_S``), and every hold is let go as its test ends, so a checkout
whose calls do not end fails at its bound and leaves nothing waiting.

The app runs on a SQLite file, as on a server, ``flow``'s and the one the
Solve, build and Finder tests take alike, so a Stop's request and the job it
ends each use a database connection of their own.
"""

from __future__ import annotations

import json
import select
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.infrastructure import providers, testing_provider
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_agent_changes as agent_changes
from utk_curio.backend.tests.test_agents import test_delegation as delegation_tests
from utk_curio.backend.tests.test_agents import test_model_server_stalls as stalls
from utk_curio.backend.tests.test_agents import test_plan_scenario_routes as scenario_routes
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents import test_routes_solve as routes_solve
from utk_curio.backend.tests.test_agents import test_verified_rounds as verified_rounds
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import _person
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _write_tail
from utk_curio.backend.tests.test_agents.test_model_server_stalls import model_server  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _attach, _install
from utk_curio.backend.tests.test_agents.test_turn_jobs import (  # noqa: F401 - flow is a fixture
    ALICE,
    NEW_CODE,
    _ask,
    _eventually,
    _session,
    flow,
)

#: How long a call may go on past its Stop or its clock: a few seconds, many
#: times the pace at which a call asks its bound (``providers.CALL_WATCH_S``).
BOUND_S = 5.0
#: How long a test waits for a step it needs before it fails.
WAIT_S = 15.0
#: The longest a held call waits here: past every bound, so a checkout whose
#: calls do not end fails at its bound; each test lets its holds go as it ends.
HOLD_MAX_S = 30.0
#: The hold a slow model's reply waits on.
HOLD = "slow-model"
DFB = "agent.curio.dataflow-builder@1"
CA = "curio.builtin/python-computation"
#: What the Node Builder's content mode writes for the sum, which never lands.
CHILD_CODE = "return input_0.mean()"
#: The Node Builder's answer once the sum is rewritten, which no turn reaches.
REWRITTEN = "The sum is rewritten."
#: A plan of the Dataflow Builder's that the mint refuses: its scenario names
#: a node that is neither a ref of the plan nor a node of alice's dataflow.
GHOSTLY = {"goal": "sum twice", "nodes": [
    {"ref": "again", "nodeType": CA, "title": "Again", "intent": "sum the rows again"}],
    "edges": [{"from": "sum", "to": "again"}], "scenarios": [{"name": "Twice", "nodes": ["again", "ghost"]}]}
GHOST = "'ghost' is neither a ref of this plan nor an existing node id"
#: Curio's scripted model, as a configuration a call is made on.
SCRIPTED = providers.ProviderConfig(api_key="", api_type="testing", base_url="", model="scripted")
OWN, DELEGATE = "its own call", "a delegate's call"
#: The native-tools trial as Curio asks it, read as the module is imported,
#: before the suite's conftest puts its stand-in in its place for each test.
REAL_TRIAL = providers.probe_native_tools


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """The app the Solve, build and Finder tests take, on a SQLite file
    (``_unit_fixtures.app_on_a_file``), as ``flow``'s is, so each thread gets
    a connection of its own, as on a server. The in-memory engine the other
    agent tests use hands every thread the same connection."""
    from utk_curio.backend.tests._unit_fixtures import app_on_a_file

    with app_on_a_file(tmp_path / "stop-and-clock.db") as application:
        yield application


@pytest.fixture()
def slow(flow, monkeypatch):
    """alice's dataflow (``flow``) on Curio's scripted model, the
    deployment's default, its held calls waiting HOLD_MAX_S at most; nothing
    queued before the test, and nothing held after it."""
    testing_provider.reset()
    llm_deployment.offer(monkeypatch, llm_deployment.endpoint(
        "Scripted", api_type="testing", base_url="http://scripted.invalid", api_key="", models=("scripted",),
    ))
    monkeypatch.setattr(testing_provider, "HOLD_MAX_S", HOLD_MAX_S)
    try:
        yield flow
    finally:
        testing_provider.reset()


class _Clock:
    """The turns' clock (``policy._turn_clock``), the real one until the test
    runs it out: from then on every turn is past its deadline."""

    def __init__(self, monkeypatch):
        from utk_curio.backend.app.agents.application.turns import policy

        self.deadline = policy.TURN_DEADLINE_S
        self.past = 0.0
        monkeypatch.setattr(policy, "_turn_clock", self)

    def __call__(self) -> float:
        return time.monotonic() + self.past

    def run_out(self) -> None:
        self.past = self.deadline + 60.0


class _Asked:
    """alice's ask of an agent of her dataflow: on the turns route, which
    answers at once while the turn runs on the server, or on the blocking run
    route, whose request waits for the turn's end on a thread of its own."""

    def __init__(self, flow, route: str, message: str, *, att=None):
        self.flow, self.att = flow, att or flow.att
        self.answer = None
        self.thread = None
        if route == "turns":
            self.ask_id = uuid.uuid4().hex
            asked = _ask(flow, ALICE, message, att=self.att, ask_id=self.ask_id)
            assert asked.status_code == 202, asked.get_data(as_text=True)
            return
        client = flow.app.test_client()

        def _run() -> None:
            self.answer = client.post(f"/api/agents/projects/{flow.project}/attachments/{self.att}/run",
                                      json={"message": message}, headers=_auth(ALICE))

        self.thread = threading.Thread(target=_run, name="blocking-run", daemon=True)
        self.thread.start()
        asks = _eventually(lambda: _session(flow, ALICE, att=self.att)["asks"], bool)
        assert asks, "the run route asked no turn"
        self.ask_id = asks[0]["askId"]

    def ended_within(self, seconds: float) -> bool:
        """Whether the turn ended within *seconds*: its request answered, or
        its ask no longer among the chat's asks."""
        if self.thread is not None:
            self.thread.join(seconds)
            return not self.thread.is_alive()
        asks = _eventually(lambda: _session(self.flow, ALICE, att=self.att)["asks"],
                           lambda asks: all(a["askId"] != self.ask_id for a in asks), seconds)
        return all(a["askId"] != self.ask_id for a in asks)

    def end(self, clock: _Clock | None) -> None:
        """End the turn: run its clock out, or press its Stop as alice."""
        if clock is not None:
            clock.run_out()
            return
        path = f"/api/agents/projects/{self.flow.project}/attachments/{self.att}/turns/{self.ask_id}/stop"
        stopping = self.flow.client.post(path, headers=_auth(ALICE))
        assert stopping.status_code == 200, stopping.get_data(as_text=True)


def _held() -> bool:
    """Whether a call waits on the slow model: once one does, else after
    WAIT_S."""
    return bool(_eventually(testing_provider.held, lambda held: held.get(HOLD)).get(HOLD))


def _deadline_line() -> str:
    from utk_curio.backend.app.agents.application.turns import policy

    return agent_text.message("turn.ended-at-deadline", minutes=policy.TURN_DEADLINE_S // 60)


# ---------------------------------------------------------------------------
# A turn's own call, and a delegate's
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ended_by", ["stop", "clock"])
@pytest.mark.parametrize("waiting_on", [OWN, DELEGATE])
@pytest.mark.parametrize("route", ["turns", "run"])
def test_a_call_in_flight_ends_within_seconds_of_stop_or_the_clock_and_what_landed_stays(
        slow, monkeypatch, route, waiting_on, ended_by):
    """alice asks the Node Builder to rewrite the sum. Its first round lands
    the new code; its next call, its own or its content mode's as a delegate,
    waits on a model that writes slowly. alice presses Stop, or the turn's
    clock runs out: the call ends within BOUND_S, on the streamed route and
    on the blocking one. The sum keeps the code that landed, nothing of the
    call that ended lands or shows, and the turn ends saying why."""
    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    if waiting_on == DELEGATE:
        later = [delegation_tests._delegate_tail(), {"hold": HOLD, "text": CHILD_CODE}, REWRITTEN]
    else:
        later = [{"hold": HOLD, "text": REWRITTEN}]
    testing_provider.push_replies(_write_tail("sum", NEW_CODE), *later)
    asked = _Asked(slow, route, "Rewrite the sum.")
    try:
        assert _held(), "the model's call was never made"
        asked.end(clock)
        ended = asked.ended_within(BOUND_S)
    finally:
        testing_provider.release_holds()
        asked.ended_within(WAIT_S)
    assert ended, f"the turn went on {BOUND_S:g} s past its {ended_by}: {waiting_on} did not end"
    code = agent_changes._by_id(agent_changes._saved(slow.client, ALICE, slow.project))["sum"]["content"]
    assert code == NEW_CODE, f"the sum does not hold the code that landed: {code!r}"
    turn = _session(slow, ALICE)["turns"][-1]
    execution = turn["execution"]
    assert REWRITTEN not in turn["text"], turn["text"]
    if ended_by == "stop":
        assert (execution["status"], execution.get("stoppedBy")) == ("stopped", _person(slow.alice)), execution
    else:
        assert execution.get("endedBy") == "clock", execution
        assert turn["text"].endswith(_deadline_line()), turn["text"]
    if route == "run":
        assert asked.answer is not None and asked.answer.status_code == 200, asked.answer
        body = asked.answer.get_json()
        assert body.get("stopped") == ({"by": _person(slow.alice)} if ended_by == "stop" else None), body
        assert [change["tool"] for change in body.get("changes") or []] == ["node.content.write"], body


@pytest.mark.parametrize("ended_by", ["stop", "clock"])
def test_a_turn_stop_or_the_clock_ends_right_after_a_plans_refusal_shows_the_plans_card(
        slow, monkeypatch, ended_by):
    """The Dataflow Builder writes a plan the mint refuses, and the refusal
    asks for it again; its next call waits on a slow model when alice
    presses Stop, or the turn's clock runs out. The plan was not made, and
    the turn's card says why, as when the turn answers right after the
    refusal or ends on rounds that changed nothing."""
    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    _install(slow.client, ALICE, slow.project, DFB)
    att = _attach(slow.client, ALICE, slow.project, DFB)
    testing_provider.push_replies(scenario_routes._reply(GHOSTLY), {"hold": HOLD, "text": "The plan is in."})
    asked = _Asked(slow, "turns", "Sum the rows twice.", att=att)
    try:
        assert _held(), "the plan's next try was never asked for"
        asked.end(clock)
        ended = asked.ended_within(BOUND_S)
    finally:
        testing_provider.release_holds()
        asked.ended_within(WAIT_S)
    assert ended, f"the turn went on {BOUND_S:g} s past its {ended_by}"
    turn = _session(slow, ALICE, att=att)["turns"][-1]
    cards = [part for part in turn.get("content") or [] if part.get("type") == "card"]
    assert [card.get("title") for card in cards] == ["Plan could not be made"], turn.get("content")
    assert GHOST in cards[0]["lines"][0], cards
    execution = turn["execution"]
    if ended_by == "stop":
        assert execution["status"] == "stopped", execution
    else:
        assert execution.get("endedBy") == "clock" and turn["text"].endswith(_deadline_line()), (
            execution, turn["text"])


#: The title a slow model would write for alice's first message.
TITLE = "Sums of the rows"


@pytest.mark.parametrize("route", ["turns", "run"])
def test_a_turn_the_clock_ended_asks_for_no_title_and_ends_within_seconds(slow, monkeypatch, route):
    """alice's first message to the Node Builder, which wants a title for
    the chat. The first round lands the new code, the next call waits on a
    model that writes slowly, and the turn's clock runs out: the turn ends
    within BOUND_S, with no call for its title, which the same slow model
    would have kept waiting. The title's call is made under the turn's Stop
    and clock, as its rounds' are."""
    from utk_curio.backend.app.agents.application.turns import titles

    clock = _Clock(monkeypatch)
    testing_provider.push_replies(_write_tail("sum", NEW_CODE), {"hold": HOLD, "text": REWRITTEN},
                                  {"hold": HOLD, "text": TITLE})
    asked = _Asked(slow, route, "Rewrite the sum.")
    try:
        assert _held(), "the model's call was never made"
        clock.run_out()
        ended = asked.ended_within(BOUND_S)
    finally:
        testing_provider.release_holds()
        asked.ended_within(WAIT_S)
    titled = [m for m in testing_provider.captured() if m and m[0].get("content") == titles.title_prompt()]
    assert ended, f"the turn went on {BOUND_S:g} s past its clock: {len(titled)} call(s) for its title"
    assert not titled, "a turn its clock ended asked its model for a title"
    turn = _session(slow, ALICE)["turns"][-1]
    assert turn["execution"].get("endedBy") == "clock" and turn["text"].endswith(_deadline_line()), turn
    assert agent_changes._by_id(agent_changes._saved(slow.client, ALICE, slow.project))["sum"]["content"] == NEW_CODE


# ---------------------------------------------------------------------------
# A Solve's builder
# ---------------------------------------------------------------------------

class _HeldBuilder:
    """A node's builder whose model writes slowly: a call of Curio's scripted
    model, made through the provider's own function, so whatever bounds the
    call ends it as it ends a real one. It stands in for the gate
    ``TestVerifiedSolve._setup`` holds the stats node's builder on
    (``ca_gate``), and for the whole model of Solve this node (``run``)."""

    def __init__(self):
        self.real = providers.run_chat_turn

    def wait(self, timeout=None) -> None:
        self.real(SCRIPTED, [{"role": "user", "content": "Write the node's code."}])

    def run(self, config, messages, max_output_tokens=None, usage_out=None, **kwargs):
        from utk_curio.backend.app.agents.application.turns import titles

        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        return self.real(SCRIPTED, [{"role": "user", "content": "Write the node's code."}])


def _solve_job(client, token, ctx, path: str, body: dict):
    """Start the Solve *path* names and leave its stream: its job, which runs
    on without it."""
    from utk_curio.backend.app.agents.infrastructure import agent_jobs

    started = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/{path}",
                          json=body, headers=_auth(token))
    assert started.status_code == 200, started.get_data(as_text=True)
    next(iter(started.response))
    started.close()
    job = agent_jobs.live_job(ctx["ukey"], ctx["pid"], ctx["att"])
    assert job is not None and job.thread is not None, "the Solve runs no job"
    return job


#: The Solve's session, in seconds, when its deadline ends the stats node's builder.
SESSION_S = 10
#: What the stats node's builder writes, slowly, on every call.
STATS_CODE = "df = input_0[0]\nreturn df.describe()"


@pytest.mark.parametrize("ended_by", ["stop", "the session's deadline"])
def test_a_solves_builder_call_in_flight_ends_within_seconds_and_the_code_that_passed_stays(
        client, user_and_token, tmp_curio, monkeypatch, ended_by):
    """A Solve of a loader and the stats node it feeds: the loader's code
    passes and is written, then the stats node's builder waits on a model
    that writes slowly, on each pass of the session. alice presses the
    Solve's Stop, or the session's time runs out: the builder's call ends
    within BOUND_S of either, the Solve ends, the loader keeps its code, and
    nothing is written into the stats node, nor said of it in the words of
    a call that failed."""
    user, token = user_and_token
    monkeypatch.setattr(testing_provider, "HOLD_MAX_S", HOLD_MAX_S)
    if ended_by != "stop":
        monkeypatch.setenv("CURIO_SOLVE_SESSION_DEADLINE", str(SESSION_S))
    testing_provider.reset()
    testing_provider.push_replies(*[{"hold": HOLD, "text": STATS_CODE}] * 3)
    helper = verified_rounds.TestDetachedSolveJobs()
    ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], ca_gate=_HeldBuilder())
    started = time.monotonic()
    job = _solve_job(client, token, ctx, "solve/stream", {})
    try:
        held = _held()
        if held and ended_by == "stop":
            stopping = client.post(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/solve/cancel",
                                   headers=_auth(token))
            assert stopping.status_code == 200, stopping.get_data(as_text=True)
            job.thread.join(BOUND_S)
        elif held:
            job.thread.join(max(0.0, started + SESSION_S + BOUND_S - time.monotonic()))
        alive = job.thread.is_alive()
    finally:
        testing_provider.reset()
        job.thread.join(WAIT_S)
    assert held, "the stats node's builder was never asked"
    assert not alive, f"the Solve went on {BOUND_S:g} s past its {ended_by}: its builder's call did not end"
    assert ctx["dataset_id"] in helper._node_content(ctx, ctx["load"]), "the loader lost the code that passed"
    assert not str(helper._node_content(ctx, ctx["stats"]) or "").strip(), "code was written into the stats node"
    events = helper._events(client.get(f"/api/agents/projects/{ctx['pid']}/attachments/{ctx['att']}/jobs/stream",
                                       headers=_auth(token)))
    name, done = events[-1]
    assert name == "done", events[-1]
    assert agent_text.message("call.ended") not in json.dumps(done.get("results")), done.get("results")
    if ended_by == "stop":
        assert done.get("cancelled") is True and ctx["stats"] in done.get("notAttempted", []), done
    else:
        assert done["results"][ctx["stats"]].get("stoppedBy") == "session", done["results"]


#: Solve this node's budget, in seconds, which ends its builder's call.
NODE_BUDGET_S = 4
#: The code Solve this node starts from, which fails as it runs.
FAILING = "rows = missing_rows\nreturn rows"


def test_solve_this_nodes_builder_call_in_flight_ends_once_the_nodes_budget_is_spent(
        client, user_and_token, tmp_curio, monkeypatch):
    """Solve this node, whose code fails as it runs: its builder's call then
    waits on a model that writes slowly when the node's budget runs out. The
    call ends within BOUND_S of the budget, the rounds end on it, and the
    node keeps its code."""
    user, token = user_and_token
    monkeypatch.setattr(testing_provider, "HOLD_MAX_S", HOLD_MAX_S)
    monkeypatch.setenv("CURIO_SOLVE_NODE_BUDGET", str(NODE_BUDGET_S))
    testing_provider.reset()
    builder = _HeldBuilder()
    helper = verified_rounds.TestSolveNode()
    ctx = helper._setup(client, user, token, monkeypatch, content=FAILING, node_type=CA, goal="sum the rows",
                        exec_outcomes={"missing_rows": "NameError: name 'missing_rows' is not defined"})
    monkeypatch.setattr(providers, "run_chat_turn", builder.run)
    testing_provider.push_replies({"hold": HOLD, "text": "return 1"})
    started = time.monotonic()
    job = _solve_job(client, token, ctx, "solve-node", {"nodeId": "n1"})
    try:
        held = _held()
        job.thread.join(max(0.0, started + NODE_BUDGET_S + BOUND_S - time.monotonic()))
        alive = job.thread.is_alive()
    finally:
        testing_provider.reset()
        job.thread.join(WAIT_S)
    assert held, "the node's builder was never asked"
    assert not alive, f"Solve this node went on {BOUND_S:g} s past its node's budget: its builder's call did not end"
    assert helper._content(ctx) == FAILING


#: What the plan's nodes' builder writes, slowly, in a build.
BUILT_CODE = "print('generated')"


def test_a_builds_builder_call_in_flight_ends_within_seconds_of_its_stop(
        client, user_and_token, tmp_curio, alice_project, monkeypatch):
    """Build & validate over a plan that landed: the first node's builder
    waits on a model that writes slowly when alice presses the build's Stop.
    The builder's call ends within BOUND_S, the build ends saying it was
    cancelled, and no code is written into the plan's nodes."""
    user, token = user_and_token
    monkeypatch.setattr(testing_provider, "HOLD_MAX_S", HOLD_MAX_S)
    testing_provider.reset()
    # Made before the plan's script takes the provider's place, so its calls
    # are the provider's own.
    builder = _HeldBuilder()
    build = routes_solve.TestBuildAndValidate()
    build._fake_exec(monkeypatch)
    plan = routes_proposals.TestDataflowPlanMint()._plan_tail()
    att_id, card, ids, _ = build._setup(client, user, token, alice_project, monkeypatch, replies=["Plan.\n" + plan])
    monkeypatch.setattr(providers, "run_chat_turn", builder.run)
    testing_provider.push_replies(*[{"hold": HOLD, "text": BUILT_CODE}] * 2)
    events: list = []
    asking = client.application.test_client()

    def _build() -> None:
        events.extend(build._simulate(asking, token, alice_project, att_id, "auto"))

    building = threading.Thread(target=_build, name="build", daemon=True)
    building.start()
    try:
        held = _held()
        if held:
            stopping = client.post(f"/api/agents/projects/{alice_project}/attachments/{att_id}/simulate/cancel",
                                   headers=_auth(token))
            assert stopping.status_code == 200, stopping.get_data(as_text=True)
            building.join(BOUND_S)
        alive = building.is_alive()
    finally:
        testing_provider.reset()
        building.join(WAIT_S)
    assert held, "the plan's first node's builder was never asked"
    assert not alive, f"the build went on {BOUND_S:g} s past its Stop: its builder's call did not end"
    assert events and events[-1][0] == "done" and events[-1][1].get("status") == "cancelled", events[-1:]
    saved = routes_solve._saved_nodes(user, alice_project)
    assert [saved[ids[node["ref"]]]["content"] for node in card["plan"]["nodes"]] == ["", ""], (
        "code was written into the plan's nodes")


# ---------------------------------------------------------------------------
# A Dataset Finder asked after a loader's last round
# ---------------------------------------------------------------------------

#: What a loader's builder answers with no source it may load: it declines,
#: naming what it needs, so its round fails for its source and the rounds end.
DECLINE = "Missing source for the heat readings in catalogDatasets or verifiedUrls."


@pytest.mark.parametrize("ended_by", ["stop", "the node's budget"])
def test_a_finder_asked_after_the_last_round_ends_within_seconds_of_stop_or_the_nodes_budget(
        app, tmp_curio, monkeypatch, ended_by):
    """A loader's builder declines for want of a source, so its round fails
    for it, and the node's Dataset Finder is asked once the rounds are over,
    as Build & validate and Solve this node ask it. The Finder's model writes
    slowly when Build & validate's Stop is pressed, or Solve this node's
    budget is spent: its call ends within BOUND_S of either, as a Solve's
    batch ends it. A Stop ends the rounds as stopped, with nothing written;
    at the budget the node keeps its own failure, and nothing says that its
    Finder failed."""
    monkeypatch.setattr(testing_provider, "HOLD_MAX_S", HOLD_MAX_S)
    testing_provider.reset()
    testing_provider.push_replies({"hold": HOLD, "text": "No source of heat readings was found."})
    pressed = threading.Event()
    finder_failed = f"the Dataset Finder run failed: {agent_text.message('call.ended')}"

    def resolve(node, ctx, *, stage="pre", ask=True, rounds_failed=0):
        if stage != "post" or not ask or rounds_failed:
            return {}
        try:
            providers.run_chat_turn(SCRIPTED, [{"role": "user", "content": "Find a source of heat readings."}])
        except providers.CallEnded:
            # As the Finder's own run answers a call that ended
            # (``dataset_resolution.initiate``).
            return {"state": "unresolved", "detail": finder_failed, "discovery": "unavailable"}
        return {"state": "awaiting", "detail": "1 source awaiting your selection", "wait": "pick"}

    bounds = {"stopped": pressed.is_set} if ended_by == "stop" else {"node_budget_s": NODE_BUDGET_S}
    node = {"id": "n1", "type": verified_rounds.DL, "goal": "load the heat readings", "content": ""}
    outcome: list = []

    def _rounds() -> None:
        _events, done, _inputs = verified_rounds._rounds(
            app, node, replies=[DECLINE], exec_fn=verified_rounds._Exec(), resolve_source=resolve, **bounds,
        )
        outcome.append(done)

    started = time.monotonic()
    rounds_thread = threading.Thread(target=_rounds, name="verified-rounds", daemon=True)
    rounds_thread.start()
    try:
        held = _held()
        if held and ended_by == "stop":
            pressed.set()
            rounds_thread.join(BOUND_S)
        elif held:
            rounds_thread.join(max(0.0, started + NODE_BUDGET_S + BOUND_S - time.monotonic()))
        alive = rounds_thread.is_alive()
    finally:
        testing_provider.reset()
        rounds_thread.join(WAIT_S)
    assert held, f"the Finder was never asked after the last round: {outcome}"
    assert not alive, f"the rounds went on {BOUND_S:g} s past {ended_by}: the Finder's call did not end"
    [done] = outcome
    assert agent_text.message("call.ended") not in json.dumps(done), done
    if ended_by == "stop":
        assert (done["verdict"], done["candidate"], done["stoppedBy"]) == ("stopped", "", "stopped"), done
    else:
        assert (done["verdict"], done["evidence"]["kind"], done["stoppedBy"]) == (
            "fail", "source-missing", "budget"), done


# ---------------------------------------------------------------------------
# A real call: its connection shut
# ---------------------------------------------------------------------------

#: How often the stub's dripping answer sends a piece.
DRIP_S = 0.05
#: How long after it was asked the call must end: before any limit of the
#: stub's (``stalls.SILENCE_S``, ``stalls.FIRST_CHUNK_S``) ends it.
END_AFTER_S = 0.5


def _drip(handler, stub):
    """An answer that sends a piece every DRIP_S, as a model writing a long
    reply does, until its connection breaks, or for ``stalls.HOLD_S``."""
    handler.begin()
    ends_at = time.monotonic() + stalls.HOLD_S
    try:
        handler.send(stalls._chunk({"role": "assistant", "content": ""}))
        while time.monotonic() < ends_at and not stub.released.is_set():
            time.sleep(DRIP_S)
            handler.send(stalls._chunk({"content": "more "}))
    except OSError:
        stub.cut.set()


@pytest.mark.parametrize("asked", ["whole", "streamed"])
@pytest.mark.parametrize("answer", ["drip", "nothing"])
def test_a_real_model_call_ends_within_seconds_and_its_server_stops_writing(
        model_server, monkeypatch, asked, answer):
    """A model server on 127.0.0.1 writes a reply a piece at a time, or holds
    the request unanswered. The bound the call is made under says it must
    end END_AFTER_S after the server has the request: the call raises
    CallEnded within BOUND_S, asked whole or streamed, and a server that was
    writing finds its connection shut, so it stops."""
    monkeypatch.setitem(stalls._ANSWERS, "drip", _drip)
    llm_deployment.start_without_deploy(monkeypatch)
    server = model_server(answer)
    server.cut = threading.Event()
    must_end, gave_up = threading.Event(), threading.Event()
    ended_at: list[float] = []

    def _end_once_asked() -> None:
        # Counted from the request, not from the call's start: on a busy
        # machine a call can take longer than END_AFTER_S to reach its server.
        while not server.requests:
            if gave_up.wait(0.02):
                return
        if not gave_up.wait(END_AFTER_S):
            ended_at.append(time.monotonic())
            must_end.set()

    def _call():
        if asked == "whole":
            return providers.run_chat_turn(server.config(), stalls.MESSAGES)
        return list(providers.stream_chat_turn(server.config(), stalls.MESSAGES))

    ender = threading.Thread(target=_end_once_asked, name="ends-the-call", daemon=True)
    ender.start()
    try:
        with providers.bounded(must_end.is_set):
            outcome = stalls._outcome(_call)
        returned = time.monotonic()
    finally:
        gave_up.set()
        ender.join(WAIT_S)
    assert ended_at, f"the call ended before its bound did: {outcome!r}"
    assert isinstance(outcome, providers.CallEnded), f"the call ended with {outcome!r}"
    assert returned - ended_at[0] <= BOUND_S, f"the call went on {returned - ended_at[0]:.1f} s past its end"
    if answer == "drip":
        assert server.cut.wait(BOUND_S), "the server went on writing to the call that ended"
    assert len(server.requests) == 1, f"the model was asked {len(server.requests)} times"


#: The output limit of the calls below: a small request's own, so an
#: Anthropic call looks up no model's longest reply and asks whole.
SMALL_LIMIT = 64


class _HoldsItsAnswer:
    """A model server on 127.0.0.1 that holds every request unanswered, not
    even its answer's headers sent, as a server does while it reads a long
    prompt in, and watches the request's connection: it notes when the
    caller shuts it. Any provider's request is one to it: an
    OpenAI-compatible server's, Anthropic's or Gemini's."""

    def __init__(self):
        self.requests: list[str] = []
        self.asked = threading.Event()
        self.closed = threading.Event()
        self.closed_at: list[float] = []
        self._released = threading.Event()
        self._connections: list = []
        holder = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                holder.requests.append(self.path)
                holder.asked.set()
                holder._hold(self.connection)
                self.close_connection = True

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def base_url(self, kind: str) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}" + ("/v1" if kind == "openai_compatible" else "")

    def _hold(self, connection) -> None:
        """Hold the request until its caller shuts its connection, or for
        HOLD_MAX_S, or until the server closes."""
        self._connections.append(connection)
        ends_at = time.monotonic() + HOLD_MAX_S
        while time.monotonic() < ends_at and not self._released.is_set():
            readable, _, _ = select.select([connection], [], [], 0.05)
            if not readable:
                continue
            try:
                shut = not connection.recv(1, socket.MSG_PEEK)
            except OSError:
                shut = True
            if shut:
                self.closed_at.append(time.monotonic())
                self.closed.set()
                return
            time.sleep(0.05)

    def close(self) -> None:
        """Let every held request go, its connection shut from this side
        too, so no caller is left waiting on it."""
        self._released.set()
        for connection in self._connections:
            try:
                socket.socket.shutdown(connection, socket.SHUT_RDWR)
            except OSError:
                pass  # the connection is gone already
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


@pytest.mark.parametrize("asked", ["whole", "streamed"])
@pytest.mark.parametrize("kind", ["openai_compatible", "anthropic", "gemini"])
def test_a_call_whose_server_has_not_begun_to_answer_ends_and_its_connection_closes_within_seconds(
        monkeypatch, kind, asked):
    """A model server on 127.0.0.1 holds the request unanswered, not even its
    answer's headers sent, as one reading a long prompt in does. The bound
    the call is made under says it must end once the server has the request:
    the call raises CallEnded within BOUND_S, and the server finds the call's
    connection shut within BOUND_S too, so it stops working on a request no
    one waits for. On an OpenAI-compatible server, this Curio's own among
    them, on Anthropic's API, a small request's whole reply among them, and
    on Gemini's, whole or streamed, and nothing is sent again."""
    llm_deployment.start_without_deploy(monkeypatch)
    server = _HoldsItsAnswer()
    config = providers.ProviderConfig(api_key="test-key", api_type=kind, base_url=server.base_url(kind),
                                      model="test-model", on_deployment=True)
    must_end, gave_up = threading.Event(), threading.Event()
    ended_at: list[float] = []

    def _end_once_asked() -> None:
        while not gave_up.is_set():
            if server.asked.wait(0.05):
                ended_at.append(time.monotonic())
                must_end.set()
                return

    def _call():
        if asked == "whole":
            return providers.run_chat_turn(config, stalls.MESSAGES, max_output_tokens=SMALL_LIMIT)
        return list(providers.stream_chat_turn(config, stalls.MESSAGES, max_output_tokens=SMALL_LIMIT))

    ender = threading.Thread(target=_end_once_asked, name="ends-the-call", daemon=True)
    ender.start()
    try:
        with providers.bounded(must_end.is_set):
            outcome = stalls._outcome(_call)
        returned = time.monotonic()
        if ended_at:
            server.closed.wait(max(0.0, ended_at[0] + BOUND_S - time.monotonic()))
    finally:
        gave_up.set()
        server.close()
        ender.join(WAIT_S)
    assert ended_at, f"the server was never asked: the call ended with {outcome!r}"
    assert isinstance(outcome, providers.CallEnded), f"the call ended with {outcome!r}"
    assert returned - ended_at[0] <= BOUND_S, f"the call went on {returned - ended_at[0]:.1f} s past its end"
    assert server.closed_at and server.closed_at[0] - ended_at[0] <= BOUND_S, (
        "the call ended, but its connection stayed open: its server went on with a request no one waits for")
    assert len(server.requests) == 1, f"the model was asked {len(server.requests)} times: {server.requests}"


# ---------------------------------------------------------------------------
# The native-tools trial, a turn's own and a delegate's
# ---------------------------------------------------------------------------

def _kept_answer(flow, base_url: str):
    """What alice's account keeps of whether the model ``test-model`` at
    *base_url* calls tools natively, or None when it keeps nothing."""
    from utk_curio.backend.app.agents.repositories import model_catalog
    from utk_curio.backend.app.projects.services import _user_dir_key

    return model_catalog.remembered_chat_capabilities(
        _user_dir_key(flow.alice), "openai_compatible", base_url, "test-model")


def _ended_as_asked(flow, ended_by: str) -> dict:
    """The turn alice asked last, checked to have ended as *ended_by* says:
    stopped by her, or by its clock, with the clock's line."""
    turn = _session(flow, ALICE)["turns"][-1]
    execution = turn["execution"]
    if ended_by == "stop":
        assert (execution["status"], execution.get("stoppedBy")) == ("stopped", _person(flow.alice)), execution
    else:
        assert execution.get("endedBy") == "clock", execution
        assert turn["text"].endswith(_deadline_line()), turn["text"]
    return turn


@pytest.mark.parametrize("ended_by", ["stop", "clock"])
@pytest.mark.parametrize("route", ["turns", "run"])
def test_a_turns_native_tools_trial_ends_within_seconds_of_stop_or_the_clock_and_keeps_no_answer(
        flow, monkeypatch, route, ended_by):
    """alice asks the Node Builder on an OpenAI-compatible model Curio has no
    answer for yet, so the turn's preparation first asks the model whether
    it calls tools natively (the native-tools trial), and the model's server
    holds the trial unanswered, as one reading a long prompt in does. alice
    presses Stop, or the turn's clock runs out: the trial ends within
    BOUND_S, its connection shut, and so does the turn, before any round,
    saying why, on the streamed route and on the blocking one. The model is
    asked once, and alice's account keeps no answer for it, so her next turn
    asks again."""
    monkeypatch.setattr(providers, "probe_native_tools", REAL_TRIAL)
    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    server = _HoldsItsAnswer()
    base_url = server.base_url("openai_compatible")
    llm_deployment.offer(monkeypatch, llm_deployment.endpoint("Not asked yet", base_url=base_url))
    asked, ended, ended_at = None, False, 0.0
    try:
        asked = _Asked(flow, route, "Rewrite the sum.")
        assert server.asked.wait(WAIT_S), "the turn never asked its model whether it calls tools natively"
        ended_at = time.monotonic()
        asked.end(clock)
        ended = asked.ended_within(BOUND_S)
        server.closed.wait(max(0.0, ended_at + BOUND_S - time.monotonic()))
    finally:
        server.close()
        if asked is not None:
            asked.ended_within(WAIT_S)
    assert ended, f"the turn went on {BOUND_S:g} s past its {ended_by}: its native-tools trial did not end"
    assert server.closed_at and server.closed_at[0] - ended_at <= BOUND_S, (
        "the trial ended, but its connection stayed open: its server went on with a request no one waits for")
    assert len(server.requests) == 1, f"the model was asked {len(server.requests)} times: {server.requests}"
    assert _kept_answer(flow, base_url) is None, "a trial Stop or the clock ended was kept as the model's answer"
    _ended_as_asked(flow, ended_by)
    if route == "run":
        assert asked.answer is not None and asked.answer.status_code == 200, asked.answer
        body = asked.answer.get_json()
        assert body.get("stopped") == ({"by": _person(flow.alice)} if ended_by == "stop" else None), body


@pytest.mark.parametrize("ended_by", ["stop", "clock"])
def test_a_delegates_native_tools_trial_ends_within_seconds_of_stop_or_the_clock_and_keeps_no_answer(
        slow, monkeypatch, ended_by):
    """alice asks the Node Builder to rewrite the sum, and it hands the code
    to its content mode, a delegate. The delegate's preparation asks whether
    its model takes a reply schema, and its model is one Curio has no answer
    for yet, as a delegate's own model may be (an OpenAI-compatible one
    here), so it asks the native-tools trial first, which the model's server
    holds unanswered. alice presses Stop, or the turn's clock runs out: the
    trial ends within BOUND_S, its connection shut, and so does the turn,
    saying why. The model is asked once, the account keeps no answer for it,
    and nothing of the delegate lands."""
    from utk_curio.backend.app.agents.application import delegation, reply_schemas

    monkeypatch.setattr(providers, "probe_native_tools", REAL_TRIAL)
    clock = _Clock(monkeypatch) if ended_by == "clock" else None
    server = _HoldsItsAnswer()
    not_asked = providers.ProviderConfig(api_key="test-key", api_type="openai_compatible",
                                         base_url=server.base_url("openai_compatible"), model="test-model",
                                         on_deployment=True)
    monkeypatch.setattr(
        delegation, "_reply_schema",
        lambda user_key, project_id, manifest, capability, inputs, config: reply_schemas.for_run(
            not_asked, user_key, reply_schemas.GRAMMAR_AUTK),
    )
    testing_provider.push_replies(delegation_tests._delegate_tail(), {"hold": HOLD, "text": CHILD_CODE}, REWRITTEN)
    asked, ended, ended_at = None, False, 0.0
    try:
        asked = _Asked(slow, "turns", "Rewrite the sum.")
        assert server.asked.wait(WAIT_S), "the delegate never asked its model whether it calls tools natively"
        ended_at = time.monotonic()
        asked.end(clock)
        ended = asked.ended_within(BOUND_S)
        server.closed.wait(max(0.0, ended_at + BOUND_S - time.monotonic()))
    finally:
        testing_provider.release_holds()
        server.close()
        if asked is not None:
            asked.ended_within(WAIT_S)
    assert ended, f"the turn went on {BOUND_S:g} s past its {ended_by}: its delegate's native-tools trial did not end"
    assert server.closed_at and server.closed_at[0] - ended_at <= BOUND_S, (
        "the trial ended, but its connection stayed open: its server went on with a request no one waits for")
    assert len(server.requests) == 1, f"the model was asked {len(server.requests)} times: {server.requests}"
    assert _kept_answer(slow, not_asked.base_url) is None, (
        "a trial Stop or the clock ended was kept as the model's answer")
    turn = _ended_as_asked(slow, ended_by)
    assert REWRITTEN not in turn["text"], turn["text"]
    code = agent_changes._by_id(agent_changes._saved(slow.client, ALICE, slow.project))["sum"]["content"]
    assert code != CHILD_CODE, "the delegate's code landed"


# ---------------------------------------------------------------------------
# A call that answered
# ---------------------------------------------------------------------------

def _answered_at_once(monkeypatch, kind: str) -> tuple[providers.ProviderConfig, list]:
    """A configuration of *kind* whose SDK sends each request to a mock
    transport that answers "ok" at once, whole or streamed, and the list of
    the HTTP clients made from then on, in the order they were made."""
    import importlib

    from utk_curio.backend.tests._support import gemini_transport

    made: list = []
    if kind == "gemini":
        # _sdk makes Gemini's HTTP client itself, from the library's class.
        library = gemini_transport.http()
        owner, name = library, "Client"

        def answer(request):
            reply = gemini_transport.reply({"text": "ok"})
            if gemini_transport.streamed(request):
                return gemini_transport.stream_of(reply)
            return gemini_transport.answered(reply)

        config = providers.ProviderConfig(api_key="test-key", api_type="gemini", base_url="http://127.0.0.1:9/",
                                          model="gemini-x", on_deployment=True)
    else:
        # _sdk makes the OpenAI SDK's own HTTP client, on the library it is built on.
        import openai

        library = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])
        owner, name = openai, "DefaultHttpxClient"

        def answer(request):
            chunks = [stalls._chunk({"role": "assistant", "content": "ok"}), stalls._chunk({}, "stop")]
            events = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
            return library.Response(200, headers={"content-type": "text/event-stream"},
                                    content=events.encode("utf-8"))

        config = providers.ProviderConfig(api_key="test-key", api_type="openai_compatible",
                                          base_url="http://127.0.0.1:9/v1", model="test-model", on_deployment=True)

    class _AnsweredAtOnce(getattr(owner, name)):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("transport", library.MockTransport(answer))
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(owner, name, _AnsweredAtOnce)
    return config, made


@pytest.mark.parametrize("asked", ["whole", "streamed"])
@pytest.mark.parametrize("kind", ["openai_compatible", "gemini"])
def test_a_call_that_answered_under_a_bound_closes_the_http_client_it_was_sent_with(monkeypatch, kind, asked):
    """A call made under a bound sends through an HTTP client of its own,
    which hands the call each connection it opens (``providers._sdk``), on
    an OpenAI-compatible server and on Gemini's. Its server answers at once,
    whole or streamed: the call returns the whole answer, and the client it
    was sent with is closed as it returns, as a call its bound ended closes
    it, so none is left open until the garbage collector frees it."""
    llm_deployment.start_without_deploy(monkeypatch)
    config, made = _answered_at_once(monkeypatch, kind)
    with providers.bounded(lambda: False):
        if asked == "whole":
            text = providers.run_chat_turn(config, stalls.MESSAGES, max_output_tokens=SMALL_LIMIT).text
        else:
            text = "".join(event for event in providers.stream_chat_turn(
                config, stalls.MESSAGES, max_output_tokens=SMALL_LIMIT) if isinstance(event, str))
    sent_with = [client for client in made
                 if providers._shut_at_its_end in (client.event_hooks.get("request") or [])]
    assert text == "ok", f"the call answered {text!r}"
    assert len(sent_with) == 1, f"the call was sent with {len(sent_with)} HTTP clients of its own: {made}"
    assert sent_with[0].is_closed, "the call answered, but the HTTP client it was sent with is still open"
