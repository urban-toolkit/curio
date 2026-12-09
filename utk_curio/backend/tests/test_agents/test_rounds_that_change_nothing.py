"""A round that changes nothing is no answer, and four in a row end a turn.

A turn goes on until its model answers with no call (``turn_loop``, "What
ends a turn"). A reply with no text and no call is no answer: the model is
asked again with the same tools, after a line that says its reply was empty
(``tool-round.empty-reply``), and the prose that comes after it answers. A
change or a proposal the turn made already, asked for again with no other
change landed since, is not made again: a model that sends the same node
round after round adds one node, not one a round, and its result says that
what it made is in the dataflow, or waits for the user's review
(``tool-round.made-again``). A plan written as a block is kept as made by the
key of the native call it stands for, so a model that sends its block again
after its result came back lands the plan once; and a delegation that
succeeded, whose result is its text alone (``research.verify``), is not run
again either, its result saying that the check's result above still holds
(``tool-round.checked-again``). Each line is one short line, as a call's
result is. A delegation that failed is asked again. Each such round changes
nothing, and four in a row end the turn (``turn.ended-unchanged``).

An empty reply was the turn's answer before, and the chat showed an empty
message: DeepSeek, Curio's default model on dev and stable, wrote one in 28
of 486 replies on 11-24 (run 45341666171). Runs go through the scripted
provider, scripted to call tools natively, or for a plan's block and a
delegation on the fenced protocol. What a test checks is read as a value, so
a checkout without these rules fails at an assertion.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests._support.agent_routes import READER, _auth, _write_reader
from utk_curio.backend.tests.test_agents import test_plan_scenario_routes as scenario_routes
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals

#: An agent that only chats and reads: the three read tools, no delegates.
CHAT = READER
#: The Node Builder, whose chat adds a node with node.create.
NB = "agent.curio.node-builder@1"
#: The Dataflow Builder, whose chat writes a plan.
DFB = "agent.curio.dataflow-builder@1"
#: The Researcher, which checks a fact for the Node Builder (research.verify).
RS = "agent.curio.researcher@1"
CA = "curio.builtin/python-computation"
TEMPLATES = [
    {
        "id": "python-computation", "label": "Python Computation",
        "category": "computation", "engine": "python", "editor": "code",
        "description": "Run python analysis code.",
        "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "[1,n]"}],
        "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
    },
]
#: The rounds in a row that change nothing and end a turn
#: (``policy.UNCHANGED_ROUNDS``), written out: a checkout without the rule
#: has no such constant.
UNCHANGED_ROUNDS = 4
PATHS = ["run", "run/stream"]
PROSE = "The node returns 1, so its output is one row."


def _call(name, arguments=None) -> dict:
    return {"name": name, "arguments": arguments or {}}


READ = {"toolCalls": [_call("dataflow.read")]}
#: The same node, asked for in every reply.
CREATE = {"toolCalls": [_call("node.create", {"nodeType": CA, "content": "return 2", "title": "Two"})]}
#: A plan that adds one node after n1, and what the model answers once it landed.
RECOUNT = {"goal": "count twice", "nodes": [
    {"ref": "a", "nodeType": CA, "title": "Count", "intent": "count the rows again"}],
    "edges": [{"from": "n1", "to": "a"}], "scenarios": [{"name": "Recount", "nodes": ["a"]}]}
LANDED = "The plan is in."
#: The Node Builder's ask of the Researcher to check a fact, as a fenced
#: block, and the Researcher's answer.
CHECK = ('```curio.v1\n{"delegateRequest": {"capability": "research.verify", '
         '"inputs": {"intent": "check the column"}}}\n```')
CHECKED = "VERIFIED: the column exists."
#: What the turn's request frames each of the Researcher's tasks with.
DELEGATED = "[delegated task"
#: The longest a line the turn tells its model of a call may be, as any line
#: of Curio's own (``test_prose_guard.MAX_CHARS``).
LINE_MAX_CHARS = 200
#: What the line of a change made again says of it, and of a check run again.
MADE_CUE = "what it made is in the dataflow, or waits for the user's review"
CHECKED_CUE = "its result above still holds"


def _made_again_line() -> str | None:
    """The line a change or a proposal asked for again is answered with,
    checked to be one short line that says where what it made is."""
    again = _message("tool-round.made-again")
    assert again is not None and len(again) <= LINE_MAX_CHARS and "\n" not in again, again
    assert MADE_CUE in again and CHECKED_CUE not in again, again
    return again


@pytest.fixture()
def project(client, user_and_token):
    user, token = user_and_token
    from utk_curio.backend.app.projects.services import _user_dir_key

    routes_proposals.TestNodeCreate()._write_builtin_package(_user_dir_key(user), templates=TEMPLATES)
    _write_reader(user)
    body = {
        "name": "p",
        "spec": {"dataflow": {"nodes": [
            {"id": "n1", "type": CA, "goal": "count the rows", "content": "return 1", "x": 0, "y": 0},
        ], "edges": [], "packages": []}},
        "outputs": [],
    }
    resp = client.post("/api/projects", json=body, headers=_auth(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


@pytest.fixture()
def headers(client, user_and_token):
    """A scripted configuration as the default, calling tools natively."""
    testing_provider.reset()
    _, token = user_and_token
    h = _auth(token)
    created = client.post("/api/agents/llm/configs", headers=h, json={
        "label": "Scripted", "apiType": "testing", "model": "scripted"})
    assert created.status_code == 201, created.get_json()
    client.put("/api/agents/llm/default", headers=h, json={"configId": created.get_json()["config"]["id"]})
    testing_provider.script_chat_capabilities(tools=True)
    yield h
    testing_provider.reset()


def _attach(client, headers, pid, coord) -> str:
    client.post(f"/api/agents/projects/{pid}/install", json={"coord": coord}, headers=headers)
    resp = client.post(
        f"/api/agents/projects/{pid}/attachments", json={"coord": coord, "target": {"kind": "canvas"}}, headers=headers,
    )
    assert resp.status_code in (200, 201), resp.get_json()
    return resp.get_json()["attachmentId"]


def _ask(client, headers, pid, att, path) -> tuple[str, dict, str | None]:
    """The turn asked through *path*: its last event's kind and data (the
    blocking answer a ``done`` when it answered 200, an ``error`` otherwise),
    and the text its deltas streamed (None for the blocking answer)."""
    resp = client.post(f"/api/agents/projects/{pid}/attachments/{att}/{path}", json={"message": "go"}, headers=headers)
    if path == "run":
        return ("done" if resp.status_code == 200 else "error"), resp.get_json(silent=True) or {}, None
    assert resp.status_code == 200, resp.get_data(as_text=True)
    events = []
    for block in resp.get_data(as_text=True).strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    kind, data = events[-1]
    streamed = "".join(d["text"] for k, d in events if k == "delta")
    return kind, data if isinstance(data, dict) else {"error": data}, streamed


def _last_turn(client, headers, pid, att) -> dict:
    turns = client.get(f"/api/agents/projects/{pid}/attachments/{att}/session", headers=headers).get_json()["turns"]
    return turns[-1]


def _run_calls() -> list[list]:
    """The messages of each of the turn's requests, the title's left out."""
    return [messages for messages in testing_provider.captured()
            if not (messages and messages[0].get("content") == titles.title_prompt())]


def _offered() -> list[dict]:
    """The tools each of the turn's requests offered, the title's left out."""
    return [o for o, messages in zip(testing_provider.offered(), testing_provider.captured())
            if not (messages and messages[0].get("content") == titles.title_prompt())]


def _message(message_id: str, **values) -> str | None:
    """The message *message_id* of messages.md, filled; None when the page
    has no such message, so a checkout without it fails at an assertion."""
    try:
        return agent_text.message(message_id, **values)
    except agent_text.AgentTextError:
        return None


def _saved_nodes(user, project) -> dict[str, dict]:
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    return {n["id"]: n for n in projects_storage.read_spec(_user_dir_key(user), project)["dataflow"]["nodes"]}


@pytest.mark.parametrize("empty", ["", "\n\n"], ids=["no-text", "two-newlines"])
@pytest.mark.parametrize("path", PATHS)
def test_an_empty_reply_is_asked_again_and_the_prose_after_it_is_the_answer(client, headers, project, path, empty):
    att = _attach(client, headers, project, CHAT)
    testing_provider.push_replies(READ, empty, PROSE, attachment=att)
    kind, ended, streamed = _ask(client, headers, project, att, path)
    calls = _run_calls()
    assert (kind, ended.get("reply")) == ("done", PROSE), ended
    assert streamed is None or streamed.strip() == PROSE, streamed
    assert (len(calls), testing_provider.pending()) == (3, 0), "the empty reply was not asked again"
    # The request after the empty reply ends with the line that says so, and
    # offers the same tools.
    line = _message("tool-round.empty-reply")
    assert line is not None and calls[2][-1] == {"role": "user", "content": line}, calls[2][-1]
    offered = _offered()
    assert [o["toolChoice"] for o in offered] == ["auto"] * 3, offered
    assert all(o["tools"] == offered[0]["tools"] for o in offered), offered
    saved = _last_turn(client, headers, project, att)
    assert saved["text"] == PROSE
    assert (saved["execution"].get("endedBy"), saved["execution"].get("rounds")) == ("answer", 3), saved["execution"]


@pytest.mark.parametrize("path", PATHS)
def test_empty_replies_alone_end_the_turn_after_four_rounds_that_changed_nothing(client, headers, project, path):
    att = _attach(client, headers, project, CHAT)
    testing_provider.push_replies(READ, "", "\n\n", "", "\n\n", PROSE, attachment=att)
    kind, ended, _ = _ask(client, headers, project, att, path)
    assert (len(_run_calls()), testing_provider.pending()) == (1 + UNCHANGED_ROUNDS, 1), (
        "the turn did not end on its fourth empty reply")
    line = _message("turn.ended-unchanged", rounds=UNCHANGED_ROUNDS)
    assert line is not None and (kind, ended.get("reply")) == ("done", line), ended
    assert not [p for p in ended.get("content") or [] if p["type"] == "card"], ended["content"]
    saved = _last_turn(client, headers, project, att)
    assert saved["text"] == line
    assert (saved["execution"].get("endedBy"), saved["execution"].get("rounds")) == (
        "unchanged", 1 + UNCHANGED_ROUNDS), saved["execution"]


def test_a_node_asked_for_again_is_added_once_and_the_turn_ends_on_the_rounds_that_changed_nothing(
        client, headers, project, user_and_token):
    """The Node Builder asks for the same node in every reply. The first call
    adds it; each call after it is not made again, its result says why, and
    the fourth such round ends the turn, the answer queued after them never
    asked for."""
    user, _ = user_and_token
    att = _attach(client, headers, project, NB)
    testing_provider.push_replies(*[CREATE] * (1 + UNCHANGED_ROUNDS), "Added a node.", attachment=att)
    kind, ended, _ = _ask(client, headers, project, att, "run")
    calls = _run_calls()
    assert (len(calls), testing_provider.pending()) == (1 + UNCHANGED_ROUNDS, 1), (
        f"{len(calls)} requests: the same node was added round after round")
    assert [p["tool"] for p in ended.get("content") or [] if p["type"] == "change"] == ["node.create"], ended
    added = [n for n in _saved_nodes(user, project).values() if n["id"] != "n1"]
    assert [n.get("content") for n in added] == ["return 2"], added
    made = calls[1][-1]
    assert made["is_error"] is False and "is on the canvas" in made["content"], made
    again = _made_again_line()
    assert [(c[-1].get("is_error"), c[-1].get("content")) for c in calls[2:]] == (
        [(True, f"error: {again}")] * (UNCHANGED_ROUNDS - 1)), [c[-1] for c in calls[2:]]
    line = _message("turn.ended-unchanged", rounds=UNCHANGED_ROUNDS)
    assert line is not None and (kind, ended.get("reply")) == ("done", line), ended
    execution = _last_turn(client, headers, project, att)["execution"]
    assert [c["status"] for c in execution["toolCalls"]][1:] == ["error"] * UNCHANGED_ROUNDS, execution["toolCalls"]
    assert execution.get("endedBy") == "unchanged", execution


def _results(messages: list, prefix: str) -> list[str]:
    """What each result framed by *prefix* told the model, in the order the
    request *messages* holds them."""
    return [m["content"] for m in messages
            if m.get("role") == "user" and str(m.get("content") or "").startswith(prefix)]


def _by_whom(calls: list) -> tuple[list, list]:
    """*calls* split into the turn's own requests and its delegates' (each
    of whose tasks is framed ``[delegated task ...]``)."""
    delegated = [c for c in calls if DELEGATED in str(c[-1].get("content") or "")]
    return [c for c in calls if c not in delegated], delegated


@pytest.mark.parametrize("path", PATHS)
def test_a_plan_block_sent_again_after_its_result_came_back_lands_the_plan_once(
        client, headers, project, user_and_token, path):
    """The Dataflow Builder, on the fenced protocol, writes its plan as a
    block. The plan lands and its result goes back to the model, which sends
    the same block again: it is not made again, its result says why, and the
    model's answer after it ends the turn. The plan's node is on the canvas
    once, and the turn holds one plan."""
    user, _ = user_and_token
    testing_provider.script_chat_capabilities(tools=False)
    att = _attach(client, headers, project, DFB)
    block = scenario_routes._reply(RECOUNT)
    testing_provider.push_replies(block, block, LANDED, attachment=att)
    kind, ended, _ = _ask(client, headers, project, att, path)
    calls = _run_calls()
    assert (len(calls), testing_provider.pending()) == (3, 0), f"{len(calls)} requests: {ended!r}"
    again = _made_again_line()
    results = _results(calls[-1], "[tool result] dataflow.plan.write:")
    assert len(results) == 2 and results[0].startswith("[tool result] dataflow.plan.write: applied\n"), results
    assert results[1] == f"[tool result] dataflow.plan.write: error\n{again}", results[1]
    added = [n for n in _saved_nodes(user, project).values() if n["id"] != "n1"]
    assert [n.get("title") for n in added] == ["Count"], added
    assert [p.get("kind") for p in routes_proposals._changes(ended)] == ["plan"], ended
    assert kind == "done" and str(ended.get("reply")).endswith(LANDED), ended
    execution = _last_turn(client, headers, project, att)["execution"]
    assert execution.get("endedBy") == "answer", execution


def test_a_plan_block_is_kept_as_made_by_the_key_of_the_native_call_it_stands_for():
    """The key a plan written as a block is kept as made by is the key of
    the native call of the plan with the same plan, so the made-again guard
    reads both alike."""
    from utk_curio.backend.app.agents.application import tool_rounds
    from utk_curio.backend.app.agents.domain import tool_names
    from utk_curio.backend.app.agents.infrastructure.providers import ToolCall

    block = tool_rounds._plan_request(tool_rounds._tail_plan(scenario_routes._reply(RECOUNT), {}))
    native, errors = tool_rounds._native_request(
        ToolCall(id="call-1", name=tool_names.wire_name("dataflow.plan.write"), arguments=RECOUNT))
    assert native is not None and not errors, errors
    assert tool_rounds._request_key(block) == tool_rounds._request_key(native), (block, native)


@pytest.mark.parametrize("path", PATHS)
def test_a_check_asked_for_again_runs_its_delegate_once_and_the_turn_ends_on_the_rounds_that_changed_nothing(
        client, headers, project, path):
    """The Node Builder asks the Researcher to check the same fact in every
    reply. The first ask runs the Researcher, whose answer is the result;
    each ask after it, the second and the third among them, is not run again
    and its result says why: the check's result above still holds, a check
    having made nothing. The fourth such round ends the turn, and the answer
    queued after them is never asked for."""
    testing_provider.script_chat_capabilities(tools=False)
    client.post(f"/api/agents/projects/{project}/install", json={"coord": RS}, headers=headers)
    att = _attach(client, headers, project, NB)
    testing_provider.route_by_intent({"check the column": CHECKED})
    testing_provider.push_replies(*[CHECK] * (1 + UNCHANGED_ROUNDS), "Checked.", attachment=att)
    kind, ended, _ = _ask(client, headers, project, att, path)
    asked, delegated = _by_whom(_run_calls())
    assert (len(asked), len(delegated), testing_provider.pending()) == (1 + UNCHANGED_ROUNDS, 1, 1), (
        f"{len(asked)} requests of the turn, {len(delegated)} of the Researcher: {ended!r}")
    checked = _message("tool-round.checked-again")
    assert checked is not None and len(checked) <= LINE_MAX_CHARS and "\n" not in checked, checked
    assert CHECKED_CUE in checked and MADE_CUE not in checked, checked
    results = _results(asked[-1], "[delegate result]")
    assert results[0].endswith(f": ok\n{CHECKED}"), results
    assert results[1:] == [f"[delegate result] research.verify: error\n{checked}"] * (UNCHANGED_ROUNDS - 1), results
    line = _message("turn.ended-unchanged", rounds=UNCHANGED_ROUNDS)
    assert line is not None and (kind, ended.get("reply")) == ("done", line), ended
    execution = _last_turn(client, headers, project, att)["execution"]
    assert (execution.get("endedBy"), len(execution.get("delegations") or [])) == ("unchanged", 1), execution


def test_a_check_whose_delegate_failed_is_asked_again(client, headers, project):
    """The Researcher's model fails the first check the Node Builder asks
    for: the same ask in the next reply runs the Researcher again, whose
    answer is its result, and the Node Builder's answer ends the turn."""
    testing_provider.script_chat_capabilities(tools=False)
    client.post(f"/api/agents/projects/{project}/install", json={"coord": RS}, headers=headers)
    att = _attach(client, headers, project, NB)
    testing_provider.push_replies({"error": "the model's server is busy", "status": 503}, CHECKED)
    testing_provider.push_replies(CHECK, CHECK, "Checked.", attachment=att)
    kind, ended, _ = _ask(client, headers, project, att, "run")
    asked, delegated = _by_whom(_run_calls())
    assert (len(asked), len(delegated), testing_provider.pending()) == (3, 2, 0), (
        f"{len(asked)} requests of the turn, {len(delegated)} of the Researcher: {ended!r}")
    results = _results(asked[-1], "[delegate result]")
    assert len(results) == 2 and ": error\n" in results[0] and results[1].endswith(f": ok\n{CHECKED}"), results
    assert (kind, ended.get("reply")) == ("done", "Checked."), ended
