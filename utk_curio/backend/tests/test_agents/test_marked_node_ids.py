"""A node's id with marks around it is that node's id.

A model quotes a node's id as it quotes any other word, in backticks,
guillemets or corner brackets, and no tool knows a node by such a name. So a
turn reads each call its model writes before anything is done with it
(``turn_loop``'s ``rounds``, ``tool_rounds._with_plain_ids``): a text that
stands where a node's id does, and that is a node's id once the marks around
it are off, is that id, for every tool, on both protocols. That is the call's
``nodeId``, each of its ``nodeIds``, and the keys of a trial's ``values`` and
``checks``. An id that has marks of its own is itself, and nothing inside the
marks is guessed at. What runs, and what the turn keeps, shows and counts of
the call, holds the plain id; the model reads back its own words.

In the visual evaluation of 12-26 (run 52012300562) one model wrote its
trials' ids so in 21 calls, and each was refused. ``test_dataflow_try.py``
runs such a trial whole.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests._support.agent_routes import READER, _auth, _write_reader
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents.test_rounds_that_change_nothing import (  # noqa: F401 - headers is a fixture
    CA,
    NB,
    TEMPLATES,
    _ask,
    _attach,
    _last_turn,
    _made_again_line,
    _run_calls,
    _saved_nodes,
    headers,
)

#: Two nodes, and one whose own id is the first's with marks around it.
ROOFS, LOAD, MARKED = "roofs-top-zips", "load", "[load]"
#: Each pair of marks, and two layers of them.
AROUND = [
    "'{}'", '"{}"', "‘{}’", "“{}”", "‹{}›", "«{}»", "`{}`", "[{}]", "<{}>", "⟨{}⟩", "〈{}〉", "《{}》", "「{}」", "『{}』",
    "['{}']", "「`{}`」",
]
ANSWER = "It lists the five zip codes."


@pytest.fixture()
def project(client, user_and_token):
    """alice's dataflow of the three nodes, each with code of its own."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    routes_proposals.TestNodeCreate()._write_builtin_package(_user_dir_key(user), templates=TEMPLATES)
    _write_reader(user)
    nodes = [{"id": node, "type": CA, "content": f"return 'made by {node}'", "x": 0, "y": 0} for node in (ROOFS, LOAD, MARKED)]
    resp = client.post("/api/projects", headers=_auth(token), json={
        "name": "p", "spec": {"dataflow": {"nodes": nodes, "edges": [], "packages": []}}, "outputs": []})
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _call(tool: str, params: dict, *, native: bool):
    """The call as the model writes it: natively, or as a block."""
    if native:
        return {"toolCalls": [{"name": tool, "arguments": params}]}
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}, ensure_ascii=False) + "\n```"


@pytest.fixture()
def reached(monkeypatch) -> list:
    """Each call's params as they reach its tool, which answers that it ran."""
    from utk_curio.backend.app.agents.application import tool_rounds

    calls: list = []

    def ran(user_key, project_id, loop_ctx, req, tool_calls, minted, **_how):
        calls.append(req["params"])
        tool_calls.append({"tool": req["tool"], "status": "ok", "durationMs": 0})
        return "ok", f"ran {len(calls)}"

    monkeypatch.setattr(tool_rounds, "_execute_tool_request", ran)
    return calls


@pytest.mark.parametrize("native", [True, False], ids=["native", "fenced"])
def test_a_call_that_writes_marks_around_a_nodes_id_reads_that_node(client, headers, project, native):  # noqa: F811
    testing_provider.script_chat_capabilities(tools=native)
    att = _attach(client, headers, project, READER)
    read = {}
    for around in AROUND:
        testing_provider.push_replies(_call("node.read", {"nodeId": around.format(ROOFS)}, native=native), ANSWER, attachment=att)
        assert _ask(client, headers, project, att, "run")[0] == "done"
        [call] = _last_turn(client, headers, project, att)["execution"]["toolCalls"]
        read[around] = call["status"], f"made by {ROOFS}" in str(_run_calls()[-1][-1]["content"])

    assert read == dict.fromkeys(AROUND, ("ok", True))


@pytest.mark.parametrize("tool, written, runs", [
    pytest.param(
        "dataflow.try",
        {"nodeIds": [f"`{ROOFS}`", LOAD], "values": {f"「{LOAD}」": {"n": 5}}, "checks": {f"«{ROOFS}»": [{"check": "rows", "max": 5}]}},
        {"nodeIds": [ROOFS, LOAD], "values": {LOAD: {"n": 5}}, "checks": {ROOFS: [{"check": "rows", "max": 5}]}}, id="a-trial"),
    pytest.param("dashboard.try", {"values": {f"`{ROOFS}`": {"n": 5}}}, {"values": {ROOFS: {"n": 5}}}, id="a-dashboards-trial"),
    pytest.param("node.settings.write", {"nodeId": f"`{ROOFS}`", "values": {f"`{LOAD}`": 5}},
                 {"nodeId": ROOFS, "values": {f"`{LOAD}`": 5}}, id="values-by-widget"),
    pytest.param("dataflow.try", {"nodeIds": [f"`{LOAD}`", MARKED, f"`{MARKED}`"]}, {"nodeIds": [LOAD, MARKED, MARKED]},
                 id="an-id-with-marks-of-its-own"),
    pytest.param(
        "dataflow.try",
        {"nodeIds": [f"`{LOAD}`", f"` {LOAD} `", "`Load`", f"`{LOAD}", f"'''{LOAD}'''", "`the roofs`", "``", 7]},
        {"nodeIds": [LOAD, f"` {LOAD} `", "`Load`", f"`{LOAD}", f"'''{LOAD}'''", "`the roofs`", "``", 7]}, id="nothing-guessed"),
    pytest.param("dataflow.try", {"values": {f"`{ROOFS}`": {"n": 1}, LOAD: {"n": 2}, f"`{LOAD}`": {"n": 3}}},
                 {"values": {ROOFS: {"n": 1}, LOAD: {"n": 2}, f"`{LOAD}`": {"n": 3}}}, id="a-node-named-twice"),
])
def test_only_a_text_that_stands_for_a_node_loses_its_marks_and_only_when_a_node_is_left(
        client, headers, project, reached, tool, written, runs):  # noqa: F811
    """A trial that names one node twice keeps both names, so that no value
    it gives is dropped unsaid."""
    testing_provider.script_chat_capabilities(tools=False)
    att = _attach(client, headers, project, READER)
    testing_provider.push_replies(_call(tool, written, native=False), ANSWER, attachment=att)

    assert _ask(client, headers, project, att, "run")[0] == "done"

    assert reached == [runs]


def test_the_dataflow_is_read_for_its_ids_only_when_a_call_has_marks(client, headers, project, reached, monkeypatch):  # noqa: F811
    from utk_curio.backend.app.agents.application import tool_rounds

    docs, reads = tool_rounds.dataflow_docs, []

    def read(user_key, project_id):
        reads.append(project_id)
        return docs.read(user_key, project_id)

    monkeypatch.setattr(tool_rounds, "dataflow_docs", SimpleNamespace(read=read))
    att = _attach(client, headers, project, READER)
    counted = []
    for params in ({}, {"nodeId": ROOFS}, {"nodeId": f"`{ROOFS}`"}):
        reads.clear()
        testing_provider.push_replies(_call("node.read", params, native=True), ANSWER, attachment=att)
        assert _ask(client, headers, project, att, "run")[0] == "done"
        counted.append(len(reads))

    assert (counted, len(reached)) == ([0, 0, 1], 3)


def test_a_change_asked_for_again_with_other_marks_is_made_once(client, headers, project, user_and_token):  # noqa: F811
    """It is the same call, so it is counted as one, and the change the chat
    shows is of the node."""
    user, _ = user_and_token
    att = _attach(client, headers, project, NB)
    testing_provider.push_replies(
        *(_call("node.content.write", {"nodeId": around.format(ROOFS), "content": "return 5"}, native=True)
          for around in ("`{}`", "「{}」", "{}")), ANSWER, attachment=att)

    kind, ended, _ = _ask(client, headers, project, att, "run")

    assert kind == "done", ended
    assert [(change["tool"], change["nodeId"]) for change in routes_proposals._changes(ended)] == [("node.content.write", ROOFS)]
    assert _saved_nodes(user, project)[ROOFS]["content"] == "return 5"
    again = f"error: {_made_again_line()}"
    assert [messages[-1]["content"] for messages in _run_calls()[2:]] == [again] * 2


def test_what_is_kept_of_a_refused_call_holds_the_plain_id(client, headers, project):  # noqa: F811
    """This one gives no code to write."""
    att = _attach(client, headers, project, NB)
    testing_provider.push_replies(_call("node.content.write", {"nodeId": f"`{ROOFS}`"}, native=True), ANSWER, attachment=att)

    assert _ask(client, headers, project, att, "run")[0] == "done"

    [call] = _last_turn(client, headers, project, att)["execution"]["toolCalls"]
    assert (call["status"], json.loads(call["arguments"])) == ("refused", {"nodeId": ROOFS})


def test_the_model_reads_back_its_own_words_and_a_copy_of_its_call_is_no_call_that_did_not_run(
        client, headers, project):  # noqa: F811
    """It writes the block twice, mid-reply and at the end, where it runs."""
    testing_provider.script_chat_capabilities(tools=False)
    att = _attach(client, headers, project, READER)
    block = _call("node.read", {"nodeId": f"「{ROOFS}」"}, native=False)
    testing_provider.push_replies(f"First the roofs.\n\n{block}\n\nReading them now.\n\n{block}", ANSWER, attachment=att)

    kind, ended, _ = _ask(client, headers, project, att, "run")

    assert kind == "done", ended
    turn = _last_turn(client, headers, project, att)
    assert [call["status"] for call in turn["execution"]["toolCalls"]] == ["ok"], turn["execution"]
    assert not [part for part in turn.get("content") or [] if part["type"] == "callNotRun"], turn.get("content")
    assert "node.read" not in turn["text"] and "First the roofs." in turn["text"], turn["text"]
    assert [f"「{ROOFS}」" in str(message["content"]) for message in _run_calls()[-1] if message["role"] == "assistant"] == [True]
