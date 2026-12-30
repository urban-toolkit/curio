"""A chat's context holds the dataflow's graph, which the server composes from
the dataflow as it is now, and never the whole dataflow a tab sent
(``turns/canvas_context.py``).

For the reads that take it (``graphContext``, ``dataflowContext``, and
``targetContext`` away from a node), the run route adds the text dataflow.read
answers with: each node's id, type, title and goal, the length of its code but
not the code, every connection and the scenarios, fitted to the context's
bound, or left out whole with a line that says so when even its connections
do not fit beside a long snapshot. A node nobody saved is in it, the whole
dataflow an older tab sends is left out, and the Dataflow Builder reads a
node's code with node.read. A Node Builder on a node is still told that node's
code, and an evaluation's run is told the graph through the same route.

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth

#: Crown Heights as it computed its shade itself: 33 nodes, 20 of them Python.
CROWN_HEIGHTS = Path(__file__).with_name("fixtures") / "crown-heights-before-shade.json"
BUILDER = "agent.curio.dataflow-builder@1"
NODE_BUILDER = "agent.curio.node-builder@1"
RESEARCHER = "agent.curio.researcher@1"
#: "List the year's sun steps", a Python node of Crown Heights.
SUN_STEPS = "3c72fe30-65b0-5a65-a3a6-3ee0d55ca00b"
#: A line of the sun steps' code, and a line of other nodes' code, each found
#: in Crown Heights only in node code: in no title, goal, widget or setting.
SUN_STEPS_CODE = "from astral.sun import azimuth, elevation"
OTHER_CODE = "from shapely.geometry import box"


@pytest.fixture(autouse=True)
def _rooms():
    from utk_curio.backend.app.collaboration import room_state

    room_state.reset_for_tests()
    yield
    room_state.reset_for_tests()


def _project(client, token, spec: dict, name: str = "Crown Heights") -> str:
    """A project of the signed-in account holding *spec*, made through its route."""
    response = client.post("/api/projects", json={"name": name, "spec": spec, "outputs": []}, headers=_auth(token))
    assert response.status_code == 201, response.get_data(as_text=True)
    return response.get_json()["id"]


def _crown_heights(client, user, token) -> tuple[str, dict]:
    """A project of the Crown Heights example, and its dataflow as saved."""
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key

    project_id = _project(client, token, json.loads(CROWN_HEIGHTS.read_text(encoding="utf-8")))
    flow = projects_storage.read_spec(_user_dir_key(user), project_id)["dataflow"]
    assert flow.get("scenarios"), "the project lost the example's scenarios"
    code = "\n".join(node.get("content") or "" for node in flow["nodes"])
    assert SUN_STEPS_CODE in code and OTHER_CODE in code
    return project_id, flow


def _attached(client, token, project_id: str, coord: str, target: dict | None = None) -> str:
    client.post(f"/api/agents/projects/{project_id}/install", json={"coord": coord}, headers=_auth(token))
    response = client.post(f"/api/agents/projects/{project_id}/attachments",
                           json={"coord": coord, "target": target or {"kind": "canvas"}}, headers=_auth(token))
    assert response.status_code == 201, response.get_data(as_text=True)
    return response.get_json()["attachmentId"]


def _model(monkeypatch, replies=("ok",)) -> list:
    """Stand in for the model: each call's messages, answered with *replies*
    in turn, the last again once they run out; a title call apart."""
    from utk_curio.backend.app.agents.application.turns import titles

    calls: list = []

    def _fake_run(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        calls.append(messages)
        return replies[min(len(calls) - 1, len(replies) - 1)]

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
    return calls


def _run(client, token, project_id: str, att_id: str, message: str = "What does this dataflow do?",
         context: str | None = None) -> dict:
    body = {"message": message, **({"context": context} if context is not None else {})}
    response = client.post(f"/api/agents/projects/{project_id}/attachments/{att_id}/run",
                           json=body, headers=_auth(token))
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def _context(messages: list) -> str:
    """The canvas context among a call's *messages*, without its frame line."""
    from utk_curio.backend.app.agents.application.turns import policy

    frame = policy.context_frame() + "\n"
    found = [m["content"] for m in messages
             if m.get("role") == "user" and str(m.get("content") or "").startswith(frame)]
    assert len(found) == 1, [str(m.get("content"))[:120] for m in messages]
    return found[0][len(frame):]


def _graph(messages: list) -> dict:
    """The dataflow's graph the canvas context among *messages* holds, last,
    under its frame line."""
    from utk_curio.backend.app.agents.application.turns import canvas_context

    context = _context(messages)
    head = canvas_context.graph_frame() + "\n"
    assert head in context, context[:300]
    return json.loads(context.split(head, 1)[1])


def test_the_builders_context_on_crown_heights_is_its_graph_without_its_code(
        client, user_and_token, tmp_curio, monkeypatch):
    user, token = user_and_token
    project_id, flow = _crown_heights(client, user, token)
    calls = _model(monkeypatch)
    _run(client, token, project_id, _attached(client, token, project_id, BUILDER))
    # The tab sent nothing, and the context holds none of the code: node.read
    # gives a node's.
    context = _context(calls[0])
    assert SUN_STEPS_CODE not in context and OTHER_CODE not in context
    assert "Current Trill" not in context
    graph = _graph(calls[0])
    # Every node by its id, its type and its title, and how long its code is.
    assert {n["id"]: (n["type"], n["title"], n["contentChars"]) for n in graph["nodes"]} == {
        n["id"]: (n["type"], n["title"], len(n.get("content") or "")) for n in flow["nodes"]}
    # Every connection.
    assert sorted((e["id"], e["source"], e["target"]) for e in graph["edges"]) == sorted(
        (e["id"], e["source"], e["target"]) for e in flow["edges"])
    # The scenarios.
    assert [(s["id"], s["name"]) for s in graph["scenarios"]] == [(s["id"], s["name"]) for s in flow["scenarios"]]


def test_the_whole_dataflow_an_older_tab_sends_is_left_out_and_the_graph_sent_in_its_place(
        client, user_and_token, tmp_curio, monkeypatch):
    user, token = user_and_token
    project_id, flow = _crown_heights(client, user, token)
    calls = _model(monkeypatch)
    lines = "Workflow: Crown Heights\nMission: the shade a tower adds"
    old_tab = lines + "\nCurrent Trill: " + json.dumps({"dataflow": flow}, separators=(",", ":"))
    _run(client, token, project_id, _attached(client, token, project_id, BUILDER), context=old_tab)
    context = _context(calls[0])
    assert context.startswith(lines + "\n")
    assert "Current Trill" not in context
    assert SUN_STEPS_CODE not in context and OTHER_CODE not in context
    assert {n["id"] for n in _graph(calls[0])["nodes"]} == {n["id"] for n in flow["nodes"]}


def test_the_builder_reads_a_nodes_code_with_node_read(client, user_and_token, tmp_curio, monkeypatch):
    user, token = user_and_token
    project_id, flow = _crown_heights(client, user, token)
    request = "```curio.v1\n" + json.dumps(
        {"toolRequest": {"tool": "node.read", "params": {"nodeId": SUN_STEPS}}}) + "\n```"
    calls = _model(monkeypatch, replies=(request, "It lists the sun's steps through the year."))
    _run(client, token, project_id, _attached(client, token, project_id, BUILDER),
         message="What does the year's sun steps node compute?")
    assert len(calls) >= 2, f"{len(calls)} call(s): the model's node.read was never answered"
    # The read answers with the node's code, which the context the model
    # asked from does not hold.
    result = str(calls[1][-1]["content"])
    assert result.startswith("[tool result] node.read: ok"), result[:300]
    assert SUN_STEPS_CODE in result
    assert SUN_STEPS_CODE not in _context(calls[0])


def _added(node_id: str, code: str):
    """A tab's change that adds a Python node holding *code*, as the canvas
    writes one into the dataflow's doc."""

    def change(doc):
        from utk_curio.backend.app.collaboration import doc_mapping

        before = doc_mapping.doc_to_dataflow(doc)
        after = copy.deepcopy(before)
        after.setdefault("nodes", []).append({
            "id": node_id, "type": "curio.builtin/python-computation", "x": 0, "y": 0, "content": code,
            "title": "Fresh total", "goal": "", "in": "DEFAULT", "out": "DEFAULT",
        })
        doc_mapping.apply_dataflow(doc, before, after)

    return change


def test_a_node_only_in_the_live_dataflow_is_in_the_context_and_in_dataflow_read(
        app, client, user_and_token, tmp_curio, alice_project, monkeypatch):
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_collaboration._ydoc_client import synced_tab

    user, token = user_and_token
    key = _user_dir_key(user)
    code = "unsaved_total = 41 + 1\n"
    calls = _model(monkeypatch)
    att_id = _attached(client, token, alice_project, BUILDER)
    tab = synced_tab(app, token, alice_project)
    acks = tab.edit(_added("fresh", code))
    assert acks and all(ack.get("ok") is True for ack in acks), acks
    # Nothing saved it: the file holds no such node.
    assert [n["id"] for n in projects_storage.read_spec(key, alice_project)["dataflow"]["nodes"]] == []

    _run(client, token, alice_project, att_id)

    # dataflow.read and node.read read the dataflow as it is now.
    status, text = tools.execute_read_tool("dataflow.read", user_key=key, project_id=alice_project,
                                           target=None, params={})
    assert status == "ok", text
    assert [n["id"] for n in json.loads(text)["nodes"]] == ["fresh"]
    status, text = tools.execute_read_tool("node.read", user_key=key, project_id=alice_project,
                                           target=None, params={"nodeId": "fresh"})
    assert status == "ok" and "unsaved_total = 41 + 1" in text, text
    # So does the Builder's context, which holds the node but not its code.
    graph = _graph(calls[0])
    assert [(n["id"], n["title"], n["contentChars"]) for n in graph["nodes"]] == [("fresh", "Fresh total", len(code))]
    assert "unsaved_total" not in _context(calls[0])


def test_the_node_builder_on_a_node_is_still_told_that_nodes_code(client, user_and_token, tmp_curio, monkeypatch):
    user, token = user_and_token
    project_id, flow = _crown_heights(client, user, token)
    calls = _model(monkeypatch)
    att_id = _attached(client, token, project_id, NODE_BUILDER, {"kind": "node", "targetId": SUN_STEPS})
    node = next(n for n in flow["nodes"] if n["id"] == SUN_STEPS)
    # What a tab sends of the node it is on: its snapshot, its code in it.
    snapshot = "Target node: " + json.dumps({
        "id": SUN_STEPS, "type": node["type"], "goal": node["goal"], "content": node["content"],
        "current_input": "no upstream input (declared: DEFAULT)",
        "current_output": "never-executed (declared: DEFAULT)"}, separators=(",", ":"))
    old_tab = snapshot + "\nCurrent Trill: " + json.dumps({"dataflow": flow}, separators=(",", ":"))
    _run(client, token, project_id, att_id, message="Explain this node's code.", context=old_tab)
    context = _context(calls[0])
    # Its own snapshot, code and all, and no other node's code: no graph is
    # added on a node, and the older tab's whole dataflow is left out.
    assert context == snapshot
    assert SUN_STEPS_CODE in context
    assert OTHER_CODE not in context


def test_a_graph_past_the_contexts_bound_is_fitted_within_it_whole(client, user_and_token, tmp_curio, monkeypatch):
    from utk_curio.backend.app.agents.application.turns import policy

    _user, token = user_and_token
    nodes = [{"id": f"node-{i:04d}", "type": "curio.builtin/python-computation", "title": f"Step {i}",
              "goal": "g" * 300, "content": "x = 1", "x": 0, "y": 0} for i in range(500)]
    edges = [{"id": f"e{i}", "source": f"node-{i:04d}", "target": f"node-{i + 1:04d}",
              "sourceHandle": "out", "targetHandle": "in"} for i in range(499)]
    project_id = _project(client, token, {"dataflow": {"name": "Long", "nodes": nodes, "edges": edges}}, "Long")
    calls = _model(monkeypatch)
    sent = "Workflow: Long\nMission: " + "m" * 2000
    _run(client, token, project_id, _attached(client, token, project_id, BUILDER), context=sent)
    context = _context(calls[0])
    # Within the bound, so nothing cuts its JSON, which parses whole.
    assert len(context) <= policy.CONTEXT_MAX_CHARS, len(context)
    assert context.startswith(sent + "\n")
    graph = _graph(calls[0])
    assert graph["elided"], "a graph fitted to the bound says what it left out"
    assert len(graph["edges"]) == len(edges)


def _researcher_on_a_long_node(client, user, token, monkeypatch, snapshot_chars: int) -> tuple[str, str, int, str]:
    """A Researcher's context on the first node of a chain of 401 nodes and
    400 connections, whose snapshot, which the tab sends with the node's
    whole code, is *snapshot_chars* long: ``(context, snapshot, room,
    least)``, *room* what the context's bound leaves the graph after the
    snapshot and *least* the graph shed of all it can shed."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.application.turns import canvas_context, policy
    from utk_curio.backend.app.projects.services import _user_dir_key

    nodes = [{"id": f"node-{i:04d}", "type": "curio.builtin/python-computation", "title": f"Step {i}",
              "goal": "g" * 300, "content": "x = 1", "x": 0, "y": 0} for i in range(401)]
    edges = [{"id": f"e{i}", "source": f"node-{i:04d}", "target": f"node-{i + 1:04d}",
              "sourceHandle": "out", "targetHandle": "in"} for i in range(400)]
    shown = {"id": nodes[0]["id"], "type": nodes[0]["type"], "goal": nodes[0]["goal"], "content": "",
             "current_input": "no upstream input (declared: DEFAULT)",
             "current_output": "never-executed (declared: DEFAULT)"}
    bare = len("Target node: " + json.dumps(shown, separators=(",", ":")))
    nodes[0]["content"] = shown["content"] = "#" * (snapshot_chars - bare)
    snapshot = "Target node: " + json.dumps(shown, separators=(",", ":"))
    assert len(snapshot) == snapshot_chars
    project_id = _project(client, token, {"dataflow": {"name": "Long", "nodes": nodes, "edges": edges}}, "Long")
    calls = _model(monkeypatch)
    att_id = _attached(client, token, project_id, RESEARCHER, {"kind": "node", "targetId": nodes[0]["id"]})
    _run(client, token, project_id, att_id, message="What does this step compute?", context=snapshot)
    room = policy.CONTEXT_MAX_CHARS - len(canvas_context.graph_frame()) - 1 - (snapshot_chars + 1)
    least = tools.dataflow_view(_user_dir_key(user), project_id, bound=0)
    return _context(calls[0]), snapshot, room, least


def test_a_graph_whose_connections_do_not_fit_beside_a_long_snapshot_is_left_out_whole_and_a_line_says_so(
        client, user_and_token, tmp_curio, monkeypatch):
    from utk_curio.backend.app.agents.application.turns import canvas_context, policy
    from utk_curio.backend.app.agents.domain import agent_text

    user, token = user_and_token
    context, snapshot, room, least = _researcher_on_a_long_node(client, user, token, monkeypatch, 100_000)
    # The graph shed of all it can shed, its 400 connections and the rest,
    # still passes the room the snapshot leaves it.
    assert len(least) > room > 0, (len(least), room)
    # Nothing is cut: the context is within its bound, and holds neither the
    # graph nor the line that says the bound cut it.
    assert len(context) <= policy.CONTEXT_MAX_CHARS, len(context)
    assert canvas_context.graph_frame() not in context
    assert agent_text.message("turn.context-truncated") not in context
    # A line says the graph is left out and that dataflow.read reads it,
    # then the snapshot follows whole: its JSON parses.
    line = agent_text.message("turn.graph-left-out")
    assert "dataflow.read" in line
    assert context == line + "\n" + snapshot
    told = json.loads(context.split("\n", 1)[1][len("Target node: "):])
    assert told == json.loads(snapshot[len("Target node: "):]) and told["id"] == "node-0000"


def test_beside_a_snapshot_past_the_bound_the_graph_is_left_out_and_its_line_stays(
        client, user_and_token, tmp_curio, monkeypatch):
    from utk_curio.backend.app.agents.application.turns import canvas_context, policy
    from utk_curio.backend.app.agents.domain import agent_text

    user, token = user_and_token
    context, snapshot, _room, _least = _researcher_on_a_long_node(client, user, token, monkeypatch, 130_000)
    # The snapshot alone passes the bound, so no part of the graph is in the
    # context; a line before the snapshot says it is left out, which the
    # bound's cut of the snapshot leaves in place.
    assert canvas_context.graph_frame() not in context
    assert not context.startswith("Target node: "), context[:200]
    line = agent_text.message("turn.graph-left-out")
    cut = agent_text.message("turn.context-truncated")
    assert context == line + "\n" + snapshot[:policy.CONTEXT_MAX_CHARS - len(line) - 1] + "\n" + cut


def test_an_evaluations_run_on_the_canvas_is_told_the_graph_as_a_browsers_run_is(
        client, user_and_token, tmp_curio, tmp_path, monkeypatch):
    """A run of ``agent_eval.py skills`` posts to the run route a browser
    posts to, so the route adds the same graph to its context, from the
    dataflow it made, the loader's code left out; the worker sends none."""
    from utk_curio.backend.app.agents.application.turns import policy
    from utk_curio.backend.tests.test_agents import test_skill_eval_context as eval_context

    sent = eval_context._sent_to_the_model(monkeypatch)
    _, token = user_and_token
    task = eval_context._task(tmp_path, "canvas", None)
    record: dict = {}
    status, _body, _project, _before = eval_context._worker(client, token)._attempt(
        task, task.message, tmp_path, record)
    assert status == 200 and "error" not in record, record
    run = next((messages for messages in sent
                if any(str(m.get("content") or "").startswith(policy.context_frame()) for m in messages)), None)
    assert run is not None, "the model was sent no context beside the message"
    # None of the loader's code is in it, and the worker sent nothing beside
    # the message for this agent here.
    assert "import pandas as pd" not in _context(run)
    assert record["contextChars"] == 0
    # The route added the graph.
    graph = _graph(run)
    assert [n["id"] for n in graph["nodes"]] == ["scores", "scores-chart"]
    assert [(e["source"], e["target"]) for e in graph["edges"]] == [("scores", "scores-chart")]
