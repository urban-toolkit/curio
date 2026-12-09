"""A round that changes nothing is no answer, and four in a row end a turn.

A turn goes on until its model answers with no call (``turn_loop``, "What
ends a turn"). A reply with no text and no call is no answer: the model is
asked again with the same tools, after a line that says its reply was empty
(``tool-round.empty-reply``), and the prose that comes after it answers. A
change or a proposal the turn made already, asked for again with no other
change landed since, is not made again (``tool-round.made-again``): a model
that sends the same node round after round adds one node, not one a round.
Each such round changes nothing, and four in a row end the turn
(``turn.ended-unchanged``).

An empty reply was the turn's answer before, and the chat showed an empty
message: DeepSeek, Curio's default model on dev and stable, wrote one in 28
of 486 replies on 11-24 (run 45341666171). Runs go through the scripted
provider, scripted to call tools natively. What a test checks is read as a
value, so a checkout without these rules fails at an assertion.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests._support.agent_routes import READER, _auth, _write_reader
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals

#: An agent that only chats and reads: the three read tools, no delegates.
CHAT = READER
#: The Node Builder, whose chat adds a node with node.create.
NB = "agent.curio.node-builder@1"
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
    again = _message("tool-round.made-again")
    assert again is not None
    assert [(c[-1].get("is_error"), c[-1].get("content")) for c in calls[2:]] == (
        [(True, f"error: {again}")] * (UNCHANGED_ROUNDS - 1)), [c[-1] for c in calls[2:]]
    line = _message("turn.ended-unchanged", rounds=UNCHANGED_ROUNDS)
    assert line is not None and (kind, ended.get("reply")) == ("done", line), ended
    execution = _last_turn(client, headers, project, att)["execution"]
    assert [c["status"] for c in execution["toolCalls"]][1:] == ["error"] * UNCHANGED_ROUNDS, execution["toolCalls"]
    assert execution.get("endedBy") == "unchanged", execution
