"""An agent's change lands at once, as a person's edit does, and the chat's Undo takes it back by kind.

``proposals/changes.py``: a node's code, its settings, a new node and a plan land
as soon as their checks pass, as the agent's change, with no review; an install
(a package, a dataset, a Discovery download, an agent) still waits for the
person who asked. Undo is a person's change, by kind, through the history's
checked writes, and refused, with nothing changed, when someone changed what it
would put back. A change that would land on a node a person holds waits for
them first. The settings kind is in ``test_node_settings_write.py``; Build &
validate over a landed plan is in ``test_routes_solve.py``.

Each test imports what main lacks inside itself, so a before-run fails test by
test.
"""
from __future__ import annotations

import copy
import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _write_tail
from utk_curio.backend.tests.test_agents.test_routes_proposals import TestNodeCreate
from utk_curio.backend.tests.test_agents.test_routes_turns import TestReuseLadder
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import (
    _attach,
    _install,
    _run,
    _script,
    _tool_results,
)

NB = "agent.curio.node-builder@1"
DFB = "agent.curio.dataflow-builder@1"
CA = "curio.builtin/python-computation"


def _nodes() -> list[dict]:
    return [
        {"id": "load", "type": CA, "title": "Load", "goal": "Load the parks", "content": "return 1", "x": 0, "y": 0},
        {"id": "sum", "type": CA, "title": "Sum", "goal": "Sum them", "content": "return input_0", "x": 400, "y": 0},
    ]


def _edges() -> list[dict]:
    return [{"id": "e1", "source": "load", "target": "sum", "sourceHandle": "out", "targetHandle": "in"}]


def _tail(tool: str, **params) -> str:
    return "```curio.v1\n" + json.dumps({"toolRequest": {"tool": tool, "params": params}}) + "\n```"


def _plan_tail(plan: dict) -> str:
    return "```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"


def _project(client, user, token, nodes, edges, task=None) -> str:
    """A dataflow of *nodes* and *edges*, and the goal *task* when given, on
    the test templates the plan and node tests use (``TestNodeCreate``)."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    TestNodeCreate()._write_builtin_package(_user_dir_key(user))
    dataflow = {"nodes": nodes, "edges": list(edges), "packages": [], **({"task": task} if task is not None else {})}
    created = client.post("/api/projects", headers=_auth(token), json={
        "name": "p", "spec": {"dataflow": dataflow}, "outputs": [],
    })
    assert created.status_code == 201, created.get_data(as_text=True)
    return created.get_json()["id"]


def _setup(client, user, token, coord=NB, target=None, nodes=None, edges=None, task=None):
    project = _project(client, user, token, nodes if nodes is not None else _nodes(),
                       edges if edges is not None else _edges(), task)
    _install(client, token, project, *dict.fromkeys((coord, NB)))
    att = _attach(client, token, project, coord, target=target)
    return project, att


def _ask(client, token, project, att, monkeypatch, replies, message="do it"):
    calls = _script(monkeypatch, replies)
    body = _run(client, token, project, att, message)
    return body, calls


def _cards(body) -> list[dict]:
    return [p for p in body["content"] if p["type"] == "change"]


def _the_card(body) -> dict:
    """The turn's one change card; the parts it holds instead when it has none."""
    cards = _cards(body)
    assert len(cards) == 1, [p["type"] for p in body["content"]]
    return cards[0]


def _proposals(body) -> list[dict]:
    return [p for p in body["content"] if p["type"] == "proposal"]


def _saved(client, token, project) -> dict:
    opened = client.get(f"/api/projects/{project}", headers=_auth(token))
    assert opened.status_code == 200, opened.get_data(as_text=True)
    return opened.get_json()["spec"]["dataflow"]


def _by_id(flow) -> dict:
    return {node["id"]: node for node in flow["nodes"]}


def _undo(client, token, project, att, change_id):
    return client.post(f"/api/agents/projects/{project}/attachments/{att}/changes/{change_id}/undo",
                       headers=_auth(token))


def _listing(client, token, project, att) -> dict:
    cards = client.get(f"/api/agents/projects/{project}/attachments", headers=_auth(token)).get_json()
    return next(c for c in cards["attachments"] if c["attachmentId"] == att)


def _user_edits(client, token, project, nodes, edges=()):
    """The person's own edit, saved as the canvas saves it."""
    saved = client.put(f"/api/projects/{project}", headers=_auth(token), json={
        "name": "p", "spec": {"dataflow": {"nodes": nodes, "edges": list(edges), "packages": []}}, "outputs": [],
    })
    assert saved.status_code == 200, saved.get_data(as_text=True)


def _person_writes(user, project, change) -> None:
    """The person's own change to the dataflow: *change* made to its
    ``dataflow`` and written in its doc as a tab's edit is. Never through
    ``_user_edits``, whose save sends no goal."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    spec = dataflow_docs.live(key, project)
    change(spec["dataflow"])
    dataflow_docs.write(key, project, spec, dataflow_docs.person(key, "edit"))


def _person_sets_the_goal(user, project, goal: str) -> None:
    """The person writes *goal* on the Goal line: the dataflow's ``task``."""
    _person_writes(user, project, lambda flow: flow.update(task=goal))


def _renamed(scenario_id: str, name: str):
    """The person's change that renames the scenario *scenario_id* to *name*,
    for :func:`_person_writes`."""
    def change(flow):
        for scenario in flow.get("scenarios") or []:
            if scenario.get("id") == scenario_id:
                scenario["name"] = name
    return change


def _note() -> dict:
    """A node with no connections, which a person's scenario can hold."""
    return {"id": "note", "type": CA, "title": "Note", "goal": "Keep a note", "content": "return 0", "x": 800, "y": 0}


def _person_writes_off_the_doc(user, project, change) -> None:
    """The person's *change*, written with a field the doc's layout has no
    place for on the node ``sum``: ``place``, a key the layout gives a node
    for something else (``doc_mapping.mappable``). Their write goes to the
    file alone and drops the doc, and the next write, which cannot build the
    doc from that file, goes to the file alone too."""
    def off_the_doc(flow):
        change(flow)
        for node in flow["nodes"]:
            if node.get("id") == "sum":
                node["place"] = "here"
    _person_writes(user, project, off_the_doc)


def _to_the_file_alone(monkeypatch) -> list:
    """What each write that goes to the file alone is (``dataflow_docs.
    _without_doc``), its ``Actor``'s ``what``, in order."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    without_doc = dataflow_docs._without_doc
    seen: list = []

    def recorded(*args, **kwargs):
        seen.append(next(a.what for a in (*args, *kwargs.values()) if isinstance(a, dataflow_docs.Actor)))
        return without_doc(*args, **kwargs)

    monkeypatch.setattr(dataflow_docs, "_without_doc", recorded)
    return seen


def _changes_kept_already(user, project, att) -> list[str]:
    """As many changes as the attachment *att* keeps
    (``changes.CHANGES_KEPT``), kept on it before its next change: their ids,
    oldest first."""
    from utk_curio.backend.app.agents.application import attachments, spec_reads
    from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    spec = spec_reads._live_spec_or_404(key, project)
    older = [agents_changes.new_change("node.content.write", f"An older change, {index}", nodeId="older",
                                       before="", content="") for index in range(agents_changes.CHANGES_KEPT)]
    attachments.get_attachment(spec, att)["changes"] = older
    dataflow_docs.write(key, project, spec, dataflow_docs.by_agent(None, key, "proposal"))
    ids = [change["changeId"] for change in older]
    assert _kept_changes(user, project, att) == ids
    return ids


def _kept_changes(user, project, att) -> list[str]:
    """The ids of the changes the attachment *att* keeps, oldest first."""
    from utk_curio.backend.app.agents.application import attachments, spec_reads
    from utk_curio.backend.app.projects.services import _user_dir_key

    record = attachments.get_attachment(spec_reads._live_spec_or_404(_user_dir_key(user), project), att)
    return [change.get("changeId") for change in record.get("changes") or []]


def _mutations(step: dict) -> list[dict]:
    """A landed step's canvas mutations: one, or a list when the step also
    gave nodes their starters."""
    canvas = step["canvas"]
    return canvas if isinstance(canvas, list) else [canvas]


class TestEachFamilyLandsAtOnce:
    def test_a_nodes_code_lands_with_no_review(self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.agents.application.proposals import changes  # noqa: F401 - what main lacks

        user, token = user_and_token
        project, att = _setup(client, user, token, target={"kind": "node", "targetId": "sum"})
        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_write_tail("sum", "return input_0.sum()"), "Written."])
        assert _proposals(body) == []
        card = _the_card(body)
        assert (card["kind"], card["status"], card["nodeId"]) == ("content", "applied", "sum")
        assert card["preview"] == "return input_0.sum()"
        assert _by_id(_saved(client, token, project))["sum"]["content"] == "return input_0.sum()"
        [said] = _tool_results(calls[-1], "node.content.write")
        assert said.startswith("[tool result] node.content.write: applied"), said
        # No review waits: the listing has none.
        assert (_listing(client, token, project, att).get("activeProposal") or {}).get("status") != "pending"
        # A canvas no doc binds takes the code, named after the agent.
        assert [entry["canvas"] for entry in body["changes"]] == [{
            "kind": "node-content-applied", "nodeId": "sum", "content": "return input_0.sum()", "agent": "Node Builder",
        }]

    def test_a_new_node_lands_with_no_review(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token)
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_tail("node.create", nodeType=CA, content="return 2"), "Added."])
        card = _the_card(body)
        assert card["kind"] == "node"
        [landed] = body["changes"]
        assert landed["canvas"]["kind"] == "node-created"
        new_id = landed["canvas"]["node"]["id"]
        assert _by_id(_saved(client, token, project))[new_id]["content"] == "return 2"

    def test_a_plan_lands_a_step_at_a_time_as_one_change_its_removals_nodes_and_connections(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.collaboration import dataflow_docs, history
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        # The doc open, as a tab holds it: its first points are the dataflow
        # as it is, so what follows is the plan's alone. A read of the spec
        # opens no doc no one holds (``dataflow_docs.live`` reads the file).
        with dataflow_docs._held(project, _user_dir_key(user)):
            pass
        before = len(history.points(_user_dir_key(user), project))
        assert before, "the open made no first points"
        head = history.points(_user_dir_key(user), project)[-1]["id"]
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        assert _proposals(body) == []
        card = _the_card(body)
        assert card["kind"] == "plan" and card["planId"]
        flow = _saved(client, token, project)
        ids = _by_id(flow)
        assert "load" not in ids
        [new_id] = [node_id for node_id in ids if node_id != "sum"]
        assert ids[new_id]["content"] == ""
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [(new_id, "sum")]
        # One point of the history a step, the removal, the node, the
        # connection, each the agent's and naming the plan's one change, one
        # right after another, the first made from the version before it.
        points = history.points(_user_dir_key(user), project)
        assert len(points) == before + 3, points[before:]
        steps = points[before:]
        assert all(point["by"]["kind"] == "agent" for point in steps), steps
        assert all(point.get("change") == card["changeId"] for point in steps), steps
        assert all(history.follows(_user_dir_key(user), project, a, b) for a, b in zip(steps, steps[1:])), steps
        assert steps[0]["parent"] == head, (steps[0], head)
        # The planner's session holds the plan its Build & validate works on.
        listing = _listing(client, token, project, att)
        assert listing["planProposal"]["proposalId"] == card["planId"]
        assert listing["planProposal"]["status"] == "applied"
        assert listing["planProposal"]["appliedRefs"] == ["a"]
        assert listing["builderSession"]["nodeStates"] == {"a": "created"}
        # Its card carries the topology verdict the agent confirms a fix by.
        assert "Topology" in json.dumps(card["lines"]), card["lines"]

    def test_an_install_still_waits_for_review(self, client, user_and_token, tmp_curio, monkeypatch):
        from utk_curio.backend.app.agents.application import editors
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att = _setup(client, user, token)
        TestReuseLadder()._write_store_package(_user_dir_key(user), "curio.notes@1", "curio.notes", "note-surface", "Note")
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_tail("package.install", dirName="curio.notes@1", reason="notes need it"), "It needs a package."])
        assert _cards(body) == []
        [proposal] = _proposals(body)
        assert (proposal["tool"], proposal["status"]) == ("package.install", "pending")
        assert "changes" not in body
        # The installs that wait are the account's, read from one contract.
        assert "package.install" in editors.ACCOUNT_INSTALL_TOOLS


class TestUndoByKind:
    def _content(self, client, user, token, monkeypatch):
        project, att = _setup(client, user, token, target={"kind": "node", "targetId": "sum"})
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_write_tail("sum", "return input_0.sum()"), "Written."])
        card = _the_card(body)
        return project, att, card

    def test_undo_gives_a_nodes_code_its_before_back(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att, card = self._content(client, user, token, monkeypatch)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        assert undone.get_json()["status"] == "undone"
        assert _by_id(_saved(client, token, project))["sum"]["content"] == "return input_0"
        [canvas] = undone.get_json()["canvas"]
        assert (canvas["kind"], canvas["nodeId"], canvas["content"]) == ("node-content-applied", "sum", "return input_0")
        assert canvas["agent"] == "Undid Node Builder's change"

    def test_undo_of_code_someone_changed_after_is_refused_and_keeps_theirs(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att, card = self._content(client, user, token, monkeypatch)
        nodes = _nodes()
        nodes[1]["content"] = "return input_0.mean()"
        _user_edits(client, token, project, nodes, _edges())
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this node after; nothing was undone." in refused.get_json()["error"]
        assert _by_id(_saved(client, token, project))["sum"]["content"] == "return input_0.mean()"

    def test_undo_of_code_someone_changed_after_off_the_doc_is_refused_and_keeps_theirs(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The same Undo where the person's change also gives the node a field
        the doc's layout has no place for, so it, and the Undo's write, go to
        the file alone (``dataflow_docs._without_doc``): the Undo's code lands
        only where the file still holds the code the change wrote, as in the
        doc."""
        user, token = user_and_token
        project, att, card = self._content(client, user, token, monkeypatch)
        alone = _to_the_file_alone(monkeypatch)
        _person_writes_off_the_doc(user, project,
                                   lambda flow: _by_id(flow)["sum"].update(content="return input_0.mean()"))
        refused = _undo(client, token, project, att, card["changeId"])
        # The person's write, then the Undo's, went to the file alone.
        assert alone[:2] == ["edit", "code"], alone
        assert refused.status_code == 409, refused.get_json()
        assert "changed this node after; nothing was undone." in refused.get_json()["error"]
        saved = _by_id(_saved(client, token, project))["sum"]
        assert (saved["content"], saved.get("place")) == ("return input_0.mean()", "here"), saved

    def test_undo_takes_a_new_node_away_with_its_connections(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token)
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_tail("node.create", nodeType=CA, content="return 2"), "Added."])
        card = _the_card(body)
        new_id = body["changes"][0]["canvas"]["node"]["id"]
        flow = _saved(client, token, project)
        # The person connects it before the Undo.
        _user_edits(client, token, project, flow["nodes"],
                    _edges() + [{"id": "e2", "source": new_id, "target": "sum", "sourceHandle": "out", "targetHandle": "in"}])
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert [e["id"] for e in flow["edges"]] == ["e1"]
        assert undone.get_json()["canvas"] == [{
            "kind": "plan-removals", "planId": f"undo:{card['changeId']}", "removedNodeIds": [new_id],
            "removedEdgeIds": ["e2"],
        }]

    def test_undo_of_a_new_node_someone_wrote_in_is_refused(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token)
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_tail("node.create", nodeType=CA, content="return 2"), "Added."])
        card = _the_card(body)
        new_id = body["changes"][0]["canvas"]["node"]["id"]
        flow = _saved(client, token, project)
        for node in flow["nodes"]:
            if node["id"] == new_id:
                node["content"] = "return 3  # mine"
        _user_edits(client, token, project, flow["nodes"], flow["edges"])
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "nothing was undone" in refused.get_json()["error"]
        assert new_id in _by_id(_saved(client, token, project))

    @pytest.mark.parametrize("theirs", ["a-value", "a-widget"])
    def test_undo_of_a_new_node_whose_widgets_someone_changed_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch, theirs,
    ):
        """A value the person picked in it, or a widget they added, would go
        with the node: its code is still the agent's."""
        user, token = user_and_token
        project, att = _setup(client, user, token)
        year = {"name": "year", "type": "number", "default": 2020}
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_tail("node.create", nodeType=CA, content="return [!! year !!]", widgets=[year]), "Added."])
        card = _the_card(body)
        new_id = body["changes"][0]["canvas"]["node"]["id"]

        def change(flow):
            widgets = _by_id(flow)[new_id]["metadata"]["widgets"]
            if theirs == "a-value":
                widgets[0]["value"] = 2030
            else:
                widgets.append({"name": "month", "type": "number", "default": 7})

        _person_writes(user, project, change)
        held = _by_id(_saved(client, token, project))[new_id]["metadata"]["widgets"]
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this node after; nothing was undone." in refused.get_json()["error"]
        assert _by_id(_saved(client, token, project))[new_id]["metadata"]["widgets"] == held

    def _plan(self, client, user, token, monkeypatch):
        project, att = _setup(client, user, token, coord=DFB)
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        return project, att, card

    def test_undo_of_a_plan_puts_back_the_version_before_it_removed_nodes_and_their_connections_included(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att, card = self._plan(client, user, token, monkeypatch)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert _by_id(flow)["load"]["content"] == "return 1"
        assert set(_by_id(flow)) == {"load", "sum"}
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [("load", "sum")]
        # The planner holds no plan any more: nothing is left to build.
        listing = _listing(client, token, project, att)
        assert listing.get("planProposal") is None
        [canvas] = undone.get_json()["canvas"]
        assert canvas["kind"] == "graph-created"
        assert [n["id"] for n in canvas["nodes"]] == ["load"]

    def test_undo_of_a_plan_someone_changed_around_after_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att, card = self._plan(client, user, token, monkeypatch)
        flow = _saved(client, token, project)
        for node in flow["nodes"]:
            if node["id"] == "sum":
                node["content"] = "return input_0.max()  # after the plan"
        _user_edits(client, token, project, flow["nodes"], flow["edges"])
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        assert _by_id(_saved(client, token, project))["sum"]["content"] == "return input_0.max()  # after the plan"

    def test_undo_of_a_plan_leaves_the_goal_someone_changed_after(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The dataflow's goal is not the plan's: a goal changed after a plan
        that did not set it leaves the plan's Undo free, and the Undo leaves
        the goal as it is now. On main the Undo was refused (409) when only
        the goal had changed."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        _person_sets_the_goal(user, project, "Map the parks")
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        assert _saved(client, token, project)["task"] == "Map the parks"
        _person_sets_the_goal(user, project, "Map the parks in the shade")
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [("load", "sum")]
        assert flow["task"] == "Map the parks in the shade"

    def _plan_with_a_write_while_it_lands(self, client, user, token, monkeypatch, change):
        """A plan landed on an empty goal while the person's *change* to the
        dataflow landed between the plan's first write and its next: the
        project, the attachment, the plan's card and the dataflow as it was
        before the plan."""
        from utk_curio.backend.app.agents.application import in_the_room
        from utk_curio.backend.app.collaboration import history
        from utk_curio.backend.app.projects.services import _user_dir_key

        project, att = _setup(client, user, token, coord=DFB)
        before = _saved(client, token, project)
        act = in_the_room.act
        between: list = []

        def acting(peer, action, **kwargs):
            acted = act(peer, action, **kwargs)
            if acted.landed and not between:
                between.append(action.what)
                _person_writes(user, project, change)
            return acted

        monkeypatch.setattr(in_the_room, "act", acting)
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        # The person's write came between the plan's first two writes.
        key = _user_dir_key(user)
        points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
        assert len(points) == 3 and not history.follows(key, project, points[0], points[1]), (between, points)
        assert "load" not in _by_id(_saved(client, token, project))
        return project, att, card, before

    def test_undo_of_a_plan_leaves_a_goal_saved_while_it_landed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A goal saved between two of the plan's writes never holds its Undo
        back either: the Undo takes the plan away, leaves that goal as it is,
        and puts back the rest of the dataflow as it was before the plan. On
        main the Undo was refused (409)."""
        user, token = user_and_token
        project, att, card, before = self._plan_with_a_write_while_it_lands(
            client, user, token, monkeypatch, lambda flow: flow.update(task="Map the parks in the shade"),
        )
        assert _saved(client, token, project)["task"] == "Map the parks in the shade"
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert _by_id(flow) == _by_id(before)
        assert flow["edges"] == before["edges"]
        assert flow["task"] == "Map the parks in the shade"

    def test_undo_of_a_plan_someone_changed_more_than_the_goal_of_while_it_landed_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A write between two of the plan's writes that changes anything but
        the goal still refuses the Undo, as on main: here a node's code
        outside the plan, written with the goal."""
        user, token = user_and_token

        def goal_and_code(flow):
            flow["task"] = "Map the parks in the shade"
            for node in flow["nodes"]:
                if node.get("id") == "sum":
                    node["content"] = "return input_0.max()  # while the plan landed"

        project, att, card, _ = self._plan_with_a_write_while_it_lands(client, user, token, monkeypatch, goal_and_code)
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        flow = _saved(client, token, project)
        assert _by_id(flow)["sum"]["content"] == "return input_0.max()  # while the plan landed"
        assert "load" not in _by_id(flow)
        assert flow["task"] == "Map the parks in the shade"

    def _two_nodes_with_a_write_after_each(self, client, user, token, monkeypatch, change, nodes=None):
        """A plan of two new nodes and the connection between them, landed on
        an empty goal of a dataflow of *nodes* (the loader and ``sum`` when not
        given), while right after each of its nodes landed, before the plan's
        next write, the person's change ``change(node_id)`` reached the
        dataflow, as an open tab's own write does. The project, the
        attachment, the plan's card, the dataflow as it was before the plan,
        and the plan's nodes."""
        from utk_curio.backend.app.agents.application import in_the_room
        from utk_curio.backend.app.collaboration import history
        from utk_curio.backend.app.projects.services import _user_dir_key

        project, att = _setup(client, user, token, coord=DFB, nodes=nodes)
        before = _saved(client, token, project)
        act = in_the_room.act
        landed: list = []

        def acting(peer, action, **kwargs):
            acted = act(peer, action, **kwargs)
            added = [node_id for verb, thing, node_id in action.did if (verb, thing) == ("added", "node")]
            if acted.landed and added:
                landed.extend(added)
                _person_writes(user, project, change(added[0]))
            return acted

        monkeypatch.setattr(in_the_room, "act", acting)
        plan = {
            "goal": "count the parks by street",
            "nodes": [{"ref": "parks", "nodeType": CA, "title": "Parks", "intent": "load the parks"},
                      {"ref": "count", "nodeType": CA, "title": "Count", "intent": "count the parks by street"}],
            "edges": [{"from": "parks", "to": "count"}],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        assert card.get("goalSet") == "count the parks by street", card
        # The person's write after the plan's first node came before the plan's next write.
        key = _user_dir_key(user)
        points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
        assert len(landed) == 2 and len(points) == 3, (landed, points)
        assert not history.follows(key, project, points[0], points[1]), points
        return project, att, card, before, landed

    @pytest.mark.parametrize("made", ["the-canvas-defaults", "code-typed-in-it", "a-connection-to-it"])
    def test_undo_of_a_plan_goes_ahead_when_only_its_own_nodes_changed_while_it_landed(
        self, client, user_and_token, tmp_curio, monkeypatch, made,
    ):
        """A change made between two of the plan's writes that stays within the
        plan's own nodes never holds its Undo back: the Undo removes those
        nodes with everything in them and every connection to them. As #1636's
        dev check saw (11-26), an open tab wrote the settings its canvas gives
        a node (its Save toggle, its input and output types, its keywords)
        into each of the plan's nodes as it arrived; here also code typed in
        the plan's first node, and a connection drawn to it. The Undo must
        answer 200, put the dataflow back as it was before the plan, and empty
        the goal the plan set. Before the fix each was refused (409), nothing
        undone."""
        user, token = user_and_token
        connected: list = []

        def change(node_id):
            def made_in(flow):
                if made == "a-connection-to-it":
                    # Only to the plan's first node, which the plan feeds nothing.
                    if not connected:
                        connected.append(node_id)
                        flow["edges"].append({"id": f"sum-{node_id}", "source": "sum", "target": node_id,
                                              "sourceHandle": "out", "targetHandle": "in"})
                    return
                for node in flow["nodes"]:
                    if node.get("id") != node_id:
                        continue
                    if made == "code-typed-in-it":
                        node["content"] = "return 'typed while the plan landed'"
                    else:
                        node.update({"saveOutputDataset": False, "in": "DEFAULT", "out": "DEFAULT"})
                        node["metadata"] = {**(node.get("metadata") or {}), "keywords": []}
            return made_in

        project, att, card, before, landed = self._two_nodes_with_a_write_after_each(
            client, user, token, monkeypatch, change,
        )
        assert set(_by_id(_saved(client, token, project))) == {"load", "sum", *landed}
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert _by_id(flow) == _by_id(before)
        assert flow["edges"] == before["edges"]
        assert flow.get("task", "") == ""

    def test_undo_of_a_plan_is_refused_when_another_node_changed_while_it_landed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A change made between two of the plan's writes to a node the plan did
        not add still refuses its Undo, as on main, and nothing changes: here
        the Save toggle of ``sum``, with no goal written."""
        user, token = user_and_token

        def change(_node_id):
            def made_in(flow):
                for node in flow["nodes"]:
                    if node.get("id") == "sum":
                        node["saveOutputDataset"] = True
            return made_in

        project, att, card, _, landed = self._two_nodes_with_a_write_after_each(
            client, user, token, monkeypatch, change,
        )
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum", *landed}
        assert _by_id(flow)["sum"]["saveOutputDataset"] is True
        assert flow["task"] == "count the parks by street"

    @pytest.mark.parametrize("made", ["a-connection-between-two-nodes-it-found", "a-scenario-not-its-own",
                                      "the-description"])
    def test_undo_of_a_plan_is_refused_when_something_outside_it_changed_while_it_landed(
        self, client, user_and_token, tmp_curio, monkeypatch, made,
    ):
        """A connection drawn between two nodes the dataflow held before the
        plan, a scenario that is not the plan's, or the dataflow's description,
        written once between two of the plan's writes, right after its first
        node landed, still refuses its Undo, and nothing changes. Only the
        check between the plan's writes holds these back: the plan's last
        write left each of them, so the check after the plan finds nothing
        changed, and the put-back of the dataflow the plan found would erase
        them."""
        user, token = user_and_token
        written: list = []

        def change(_node_id):
            def made_in(flow):
                if written:
                    return
                written.append(made)
                if made == "a-connection-between-two-nodes-it-found":
                    flow["edges"].append({"id": "sum-note", "source": "sum", "target": "note",
                                          "sourceHandle": "out", "targetHandle": "in"})
                elif made == "a-scenario-not-its-own":
                    flow["scenarios"] = [{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["note"]}]
                else:
                    flow["description"] = "Parks a short walk from home"
            return made_in

        project, att, card, _, landed = self._two_nodes_with_a_write_after_each(
            client, user, token, monkeypatch, change, nodes=_nodes() + [_note()],
        )
        held = _saved(client, token, project)
        assert set(_by_id(held)) == {"load", "sum", "note", *landed}
        assert held["task"] == "count the parks by street"
        if made == "a-connection-between-two-nodes-it-found":
            theirs = [(e["source"], e["target"]) for e in held["edges"] if e.get("id") == "sum-note"]
            assert theirs == [("sum", "note")], held["edges"]
        elif made == "a-scenario-not-its-own":
            theirs = [(s.get("id"), s.get("name")) for s in held.get("scenarios") or []]
            assert theirs == [("s1", "Cool roofs")], held
        else:
            assert held.get("description") == "Parks a short walk from home", held
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert refused.get_json()["error"] == "Someone changed this dataflow after; nothing was undone."
        assert _saved(client, token, project) == held

    def test_undo_of_a_plan_keeps_what_a_person_wrote_before_it_with_no_version_of_its_own(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A goal or a description written makes no version of its own, so the
        version before a plan can be older than them: the plan's Undo puts
        back the dataflow as the plan's first write found it, and what the
        person wrote stays as they left it. Here they cleared the goal and
        wrote a description before the plan, which then filled the goal.
        Before the fix the Undo put back the version before those writes: the
        goal they had cleared, and no description."""
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, task="Find the old parks")
        # The doc open, as a tab holds it: its first version holds that goal.
        with dataflow_docs._held(project, _user_dir_key(user)):
            pass

        def cleared_and_described(flow):
            flow["task"] = ""
            flow["description"] = "Parks a short walk from home"

        _person_writes(user, project, cleared_and_described)
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        assert card["goalSet"] == "replace the loader", card
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert flow.get("task", "") == ""
        assert flow.get("description") == "Parks a short walk from home"
        # A canvas no doc binds gets the goal the plan found, not the one cleared.
        [canvas] = undone.get_json()["canvas"]
        assert canvas["task"] == "", canvas

    def _land_replacing_the_loader(self, client, token, project, att, monkeypatch) -> dict:
        """The plan these tests land on *project*: it removes the loader and
        wires a new node into ``sum``. Its card."""
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        return _the_card(body)

    def test_undo_of_a_plan_keeps_a_description_written_after_it(self, client, user_and_token, tmp_curio, monkeypatch):
        """The plan's Undo takes back what the plan wrote, and no more: the
        description, which the plan did not write, written after it landed
        (with no version of its own), stays as the person left it, and holds
        the Undo back no more than the goal does. Before the fix the Undo was
        refused (409), as for any field of the dataflow changed after a plan."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        card = self._land_replacing_the_loader(client, token, project, att, monkeypatch)
        _person_writes(user, project, lambda flow: flow.update(description="Parks a short walk from home"))
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [("load", "sum")]
        assert flow.get("description") == "Parks a short walk from home"

    def test_undo_of_a_plan_keeps_a_scenario_renamed_after_it(self, client, user_and_token, tmp_curio, monkeypatch):
        """The same for a scenario the plan did not write, renamed after it
        landed: the name stays, and the Undo goes ahead. The scenario is on a
        node with no connections, so the plan's writes leave it as it was."""
        user, token = user_and_token
        note = {"id": "note", "type": CA, "title": "Note", "goal": "Keep a note", "content": "return 0", "x": 800, "y": 0}
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [note])
        _person_writes(user, project, lambda flow: flow.update(
            scenarios=[{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["note"]}]))
        card = self._land_replacing_the_loader(client, token, project, att, monkeypatch)

        def renamed(flow):
            for scenario in flow.get("scenarios") or []:
                if scenario.get("id") == "s1":
                    scenario["name"] = "Cool roofs on every block"

        _person_writes(user, project, renamed)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum", "note"}
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [("load", "sum")]
        assert [s.get("name") for s in flow.get("scenarios") or [] if s.get("id") == "s1"] == ["Cool roofs on every block"]

    @pytest.mark.parametrize("place", ["nodes", "context", "outcomes"])
    def test_undo_of_a_plan_is_refused_when_a_scenario_made_after_it_names_its_node(
        self, client, user_and_token, tmp_curio, monkeypatch, place,
    ):
        """A scenario someone makes after a plan that saved none, naming the
        plan's node among its nodes (*place*), its context or its outcomes:
        the Undo, which takes that node away, would take it out of their
        scenario too, so it is refused and changes nothing, as on main. Before
        the fix it went ahead, and the write took the node out of what the
        scenario named there. A list of outcomes names only what its scenario
        feeds (the owner's call, 12-09), so the scenario that names it there
        is on the note, which the person connects to the plan's node."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        card = self._land_replacing_the_loader(client, token, project, att, monkeypatch)
        [new_id] = [node_id for node_id in _by_id(_saved(client, token, project)) if node_id not in {"sum", "note"}]
        scenario = {"id": "s1", "name": "Fetched by hand", "color": "#4477aa",
                    "nodes": ["note" if place == "outcomes" else "sum"], "context": [], "outcomes": [], place: [new_id]}

        def made(flow):
            flow.update(scenarios=[scenario])
            if place == "outcomes":
                flow["edges"].append({"id": "note-to-the-plans-node", "source": "note", "target": new_id,
                                      "sourceHandle": "out", "targetHandle": "in"})

        _person_writes(user, project, made)
        held = [s for s in _saved(client, token, project).get("scenarios") or [] if s.get("id") == "s1"]
        assert [s[place] for s in held] == [[new_id]], held
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {new_id, "sum", "note"}
        assert [s for s in flow.get("scenarios") or [] if s.get("id") == "s1"] == held

    def test_undo_of_a_plan_that_filled_a_scenarios_outcomes_is_refused_when_a_scenario_made_after_it_names_its_node(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan whose connection fills a scenario's empty outcomes with the
        node it adds, and nothing else of the scenarios: its Undo keeps the
        other scenarios as they are now, as after a plan that left them as
        they were, so one made after it that names the plan's node in its
        outcomes refuses it, since the Undo would take that node out of it,
        and nothing changes. The same before the fix and after it. A list of
        outcomes names only what its scenario feeds (the owner's call, 12-09),
        so the person connects the node of the scenario they make to the
        plan's node too."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        _person_writes(user, project, lambda flow: flow.update(scenarios=[
            {"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["note"], "context": [], "outcomes": []}]))
        plan = {
            "goal": "count the notes",
            "nodes": [{"ref": "c", "nodeType": CA, "title": "Count", "intent": "count the notes"}],
            "edges": [{"from": "note", "to": "c"}],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        [count] = [node_id for node_id in _by_id(_saved(client, token, project)) if node_id not in {"load", "sum", "note"}]
        # The plan's connection filled the scenario's empty outcomes with its node.
        assert [s.get("outcomes") for s in _saved(client, token, project).get("scenarios") or []] == [[count]]
        def made(flow):
            flow["edges"].append({"id": "sum-to-count", "source": "sum", "target": count,
                                  "sourceHandle": "out", "targetHandle": "in_1"})
            flow["scenarios"].append(
                {"id": "s2", "name": "Summed", "color": "#aa7744", "nodes": ["sum"], "context": [], "outcomes": [count]})

        _person_writes(user, project, made)
        held = _saved(client, token, project).get("scenarios")
        assert [s.get("outcomes") for s in held] == [[count], [count]], held
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum", "note", count}
        assert flow.get("scenarios") == held

    def test_undo_of_a_plan_is_refused_when_a_scenario_then_picks_a_node_only_its_connection_feeds(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A scenario on the loader lists the sum as its outcome. A plan
        connects the loader to the note, a node the dataflow held, so the
        scenario feeds the note too, and leaves the list as picked. Someone
        then picks the note into the list: the Undo, which takes the plan's
        connection away, would leave the scenario not feeding the note, and
        its write would drop the note from the list (``KeptWouldChange``), so
        it is refused and changes nothing. The same before the fix and after
        it."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        _person_writes(user, project, lambda flow: flow.update(scenarios=[
            {"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["load"], "context": [],
             "outcomes": ["sum"]}]))
        plan = {"goal": "keep a note of the parks", "edges": [{"from": "load", "to": "note"}]}
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        landed = _saved(client, token, project)
        assert ("load", "note") in [(e["source"], e["target"]) for e in landed["edges"]], landed["edges"]
        # The plan's connection left the list as picked.
        assert [s.get("outcomes") for s in landed.get("scenarios") or []] == [["sum"]]

        def picks(flow):
            for scenario in flow["scenarios"]:
                scenario["outcomes"] = ["sum", "note"]

        _person_writes(user, project, picks)
        held = _saved(client, token, project)
        assert [s.get("outcomes") for s in held.get("scenarios") or []] == [["sum", "note"]]
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        assert _saved(client, token, project) == held

    def _land_saving_a_scenario(self, client, user, token, monkeypatch):
        """A dataflow with a scenario a person made on its note, and a plan
        that replaced its loader and saved a scenario of its own on the node
        it added. The project, the attachment, the plan's card, and the
        scenarios and their sets as the plan found them."""
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        _person_writes(user, project, lambda flow: flow.update(
            scenarios=[{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["note"]}]))
        found = _saved(client, token, project)
        before = {key: found.get(key) for key in ("scenarios", "scenarioSets")}
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
            "scenarios": [{"name": "Fetched", "nodes": ["a"]}],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        names = sorted(s.get("name") for s in _saved(client, token, project).get("scenarios") or [])
        assert names == ["Cool roofs", "Fetched"], names
        return project, att, card, before

    def test_undo_of_a_plan_that_saved_scenarios_takes_them_back(self, client, user_and_token, tmp_curio, monkeypatch):
        """A plan that saved a scenario wrote the scenarios: its Undo takes its
        scenario away with its node, and the scenarios are as the plan found
        them, the person's own as they made it."""
        user, token = user_and_token
        project, att, card, before = self._land_saving_a_scenario(client, user, token, monkeypatch)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum", "note"}
        assert {key: flow.get(key) for key in ("scenarios", "scenarioSets")} == before

    def test_undo_of_a_plan_that_saved_scenarios_is_refused_when_someone_changed_another_scenario(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """After a plan that saved a scenario, a change to any other scenario
        refuses the plan's Undo, which would put every scenario back as the
        plan found it: here the person renamed their own."""
        user, token = user_and_token
        project, att, card, _ = self._land_saving_a_scenario(client, user, token, monkeypatch)
        _person_writes(user, project, _renamed("s1", "Cool roofs on every block"))
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        flow = _saved(client, token, project)
        assert "load" not in _by_id(flow)
        assert sorted(s.get("name") for s in flow.get("scenarios") or []) == ["Cool roofs on every block", "Fetched"]

    def test_undo_of_a_plan_whose_removal_changed_a_scenario_is_refused_when_someone_renamed_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan that saves no scenario still writes the scenarios when it
        removes a node a scenario names: its write takes the node out of the
        scenario, here out of its context. A rename of that scenario after
        the plan then refuses the plan's Undo, which would put the scenario
        back as the plan found it."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note()])
        _person_writes(user, project, lambda flow: flow.update(scenarios=[
            {"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["note"], "context": ["load"],
             "outcomes": []}]))
        assert [s.get("context") for s in _saved(client, token, project).get("scenarios") or []] == [["load"]]
        card = self._land_replacing_the_loader(client, token, project, att, monkeypatch)
        # The plan's removal of the loader took it out of the scenario's context.
        assert [s.get("context") for s in _saved(client, token, project).get("scenarios") or []] == [[]]
        _person_writes(user, project, _renamed("s1", "Cool roofs on every block"))
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        flow = _saved(client, token, project)
        assert "load" not in _by_id(flow)
        assert [s.get("name") for s in flow.get("scenarios") or []] == ["Cool roofs on every block"]

    @pytest.mark.parametrize("refusal", ["kept-would-change", "changed-after"])
    def test_a_refused_undo_of_a_plan_leaves_nothing_behind(
        self, client, user_and_token, tmp_curio, monkeypatch, refusal,
    ):
        """A refused Undo writes nothing: no change to the file, none to the
        doc, no point of the history. Refused once by the put-back, whose
        write would change a field it keeps (``history.KeptWouldChange``): a
        scenario made after the plan holds its node. And once before any
        put-back: a node outside the plan changed after it."""
        from utk_curio.backend.app.collaboration import dataflow_docs, history
        from utk_curio.backend.app.projects import storage
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        key = _user_dir_key(user)
        project, att = _setup(client, user, token, coord=DFB)
        card = self._land_replacing_the_loader(client, token, project, att, monkeypatch)
        if refusal == "kept-would-change":
            [new_id] = [node_id for node_id in _by_id(_saved(client, token, project)) if node_id != "sum"]
            _person_writes(user, project, lambda flow: flow.update(scenarios=[
                {"id": "s1", "name": "Fetched by hand", "color": "#4477aa", "nodes": [new_id], "context": [],
                 "outcomes": []}]))
        else:
            def changed(flow):
                for node in flow["nodes"]:
                    if node.get("id") == "sum":
                        node["content"] = "return input_0.max()  # after the plan"

            _person_writes(user, project, changed)
        put_back = history.put_back
        calls: list = []

        def recorded(*args, **kwargs):
            try:
                put = put_back(*args, **kwargs)
            except history.HistoryError as exc:
                calls.append(type(exc).__name__)
                raise
            calls.append("put back")
            return put

        monkeypatch.setattr(history, "put_back", recorded)

        def as_it_is() -> tuple:
            """The file with its revision, the doc's state and its log's end, and the history's points."""
            dataflow_docs.flush(project)
            with dataflow_docs._held(project, key) as entry:
                doc = (entry.doc.get_state(), dataflow_docs.log_end(entry))
            return storage.read_spec_file(key, project), doc, history.points(key, project)

        before = as_it_is()
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        # The put-back refused, or was never asked.
        assert calls == (["KeptWouldChange"] if refusal == "kept-would-change" else []), calls
        assert as_it_is() == before

    def test_undo_of_a_second_plan_gives_the_planner_back_the_first(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        first = {"goal": "one", "nodes": [{"ref": "a", "nodeType": CA, "title": "A", "intent": "a"}], "edges": []}
        second = {"goal": "two", "nodes": [{"ref": "b", "nodeType": CA, "title": "B", "intent": "b"}], "edges": []}
        body, _ = _ask(client, token, project, att, monkeypatch, ["One.\n" + _plan_tail(first)])
        card_one = _the_card(body)
        body, _ = _ask(client, token, project, att, monkeypatch, ["Two.\n" + _plan_tail(second)])
        card_two = _the_card(body)
        assert _undo(client, token, project, att, card_two["changeId"]).status_code == 200
        assert _listing(client, token, project, att)["planProposal"]["proposalId"] == card_one["planId"]

    def test_an_unknown_change_is_not_found(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token)
        assert _undo(client, token, project, att, "no-such-change").status_code == 404


def _plain(node_id: str, title: str, x: int) -> dict:
    """A node with no connections of its own, titled *title*."""
    return {"id": node_id, "type": CA, "title": title, "goal": f"Keep the {title.lower()}", "content": "return 0",
            "x": x, "y": 300}


def _scenario(scenario_id: str, name: str, nodes: list, color: str, *, context=(), outcomes=()) -> dict:
    """A scenario as a person writes it, with its context and outcomes."""
    return {"id": scenario_id, "name": name, "color": color, "nodes": list(nodes), "context": list(context),
            "outcomes": list(outcomes)}


def _edge(edge_id: str, source: str, target: str, circle: str = "in") -> dict:
    return {"id": edge_id, "source": source, "target": target, "sourceHandle": "out", "targetHandle": circle}


def _rows(flow: dict) -> list[tuple]:
    """Each scenario of *flow*, in order: its id, name, nodes, context and outcomes."""
    return [(s["id"], s["name"], s["nodes"], s["context"], s["outcomes"]) for s in flow.get("scenarios") or []]


def _named(listed, count: str) -> list:
    """*listed* with ``count`` standing for the plan's node, *count*."""
    return [count if node == "count" else node for node in listed]


#: The kinds of plan of fix round 3's table, by what the plan's writes do to
#: the scenarios: it fills a list only, cuts a list only, writes the
#: scenarios, or changes no scenario.
PLAN_KINDS = ("fills", "cuts", "writes", "none")
#: The table's later edits, made after the plan or, for one, while it lands;
#: the last, a scenario removed, is fix round 4's row.
LATER_EDITS = ("rename", "pick-its-node", "pick-only-its-connection-feeds", "pick-all-it-feeds",
               "box-a-listed-node", "its-node-deleted", "another-node-deleted", "its-connection-deleted",
               "connection-to-its-node", "connection-to-its-node-while-it-lands", "scenario-naming-its-node",
               "scenario-removed")
#: The cells whose Undo is refused, with nothing changed; every other is taken.
REFUSED = frozenset({
    ("writes", "rename"), ("writes", "box-a-listed-node"), ("writes", "scenario-removed"),
    *((kind, edit) for kind in PLAN_KINDS for edit in (
        "pick-its-node", "pick-only-its-connection-feeds", "another-node-deleted", "scenario-naming-its-node")),
})
#: The name a rename gives.
RENAMED = "Renamed after the plan"


def _plan_kind(kind: str) -> dict:
    """The dataflow of *kind*: its nodes beside the loader and ``sum``, its
    connections and the person's scenarios, every scenario on a node that
    feeds nothing but through the plan's connections or its own; the plan;
    each scenario's context and outcomes once the plan landed (``count`` is
    the plan's node); and what each later edit does on it: the scenario a
    rename renames, the list a pick picks and what it picks, the node a new
    scenario boxes, the node another deletion takes, the plan's connection
    a deletion takes, the connection drawn to the plan's node (its source,
    its circle, and the scenario whose empty list it fills), and the
    scenario a removal takes: the one whose list the plan filled or cut, or,
    for a plan that changed no scenario, the one whose picked list the
    plan's connection made feed more."""
    count = {"ref": "c", "nodeType": CA, "title": "Count", "intent": "count what comes in"}
    if kind == "fills":
        return {
            "nodes": [_note(), _plain("map", "Map", 0)],
            "edges": [_edge("e1", "load", "sum")],
            "scenarios": [_scenario("s1", "Cool roofs", ["note"], "#4477aa"),
                          _scenario("s3", "Summed", ["sum"], "#aa7744")],
            "plan": {"goal": "count the notes", "nodes": [count],
                     "edges": [{"from": "note", "to": "c"}, {"from": "note", "to": "map"}]},
            "landed": {"s1": ([], ["map", "count"]), "s3": ([], [])},
            "renamed": "s1", "picked": "s1", "pick-its-node": ["count"],
            "pick-only-its-connection-feeds": ["map"], "pick-all-it-feeds": (False, "s1", ["map", "count"]),
            "boxed": "map", "deleted": "map", "its-connection": ("note", "map"), "drawn": ("sum", "in_1", "s3"),
            "removed": "s1",
        }
    if kind == "cuts":
        return {
            "nodes": [_note(), _plain("map", "Map", 0), _plain("chart", "Chart", 400), _plain("extra", "Extra", 800)],
            "edges": [_edge("e1", "load", "sum"), _edge("e2", "load", "map"), _edge("e3", "load", "chart")],
            "scenarios": [_scenario("s2", "Loaded", ["load"], "#4477aa", outcomes=["sum", "map", "chart"]),
                          _scenario("s1", "Cool roofs", ["note"], "#aa7744")],
            "plan": {"goal": "count the sums", "nodes": [count],
                     "edges": [{"from": "sum", "to": "c"}, {"from": "sum", "to": "extra"}], "removeEdges": ["e2"]},
            "landed": {"s2": ([], ["sum", "chart"]), "s1": ([], [])},
            "renamed": "s2", "picked": "s2", "pick-its-node": ["sum", "chart", "count"],
            "pick-only-its-connection-feeds": ["sum", "chart", "extra"], "pick-all-it-feeds": (True, "s1", ["count"]),
            "boxed": "chart", "deleted": "chart", "its-connection": ("sum", "extra"), "drawn": ("note", "in_1", "s1"),
            "removed": "s2",
        }
    if kind == "writes":
        return {
            "nodes": [_note(), _plain("map", "Map", 0), _plain("extra", "Extra", 800)],
            "edges": [_edge("e1", "load", "sum")],
            "scenarios": [_scenario("s1", "Cool roofs", ["note"], "#4477aa"),
                          _scenario("s3", "Summed", ["sum"], "#aa7744", context=["load"]),
                          _scenario("s5", "Extras", ["extra"], "#77aa44")],
            "plan": {"goal": "count the sums", "nodes": [count],
                     "edges": [{"from": "sum", "to": "c"}, {"from": "note", "to": "map"}, {"from": "map", "to": "c"}],
                     "removeNodes": ["load"]},
            "landed": {"s1": ([], ["map", "count"]), "s3": ([], ["count"]), "s5": ([], [])},
            "renamed": "s1", "picked": "s1", "pick-its-node": ["count"],
            "pick-only-its-connection-feeds": ["map"], "pick-all-it-feeds": (False, "s1", ["map", "count"]),
            "boxed": "map", "deleted": "map", "its-connection": ("note", "map"), "drawn": ("extra", "in_2", "s5"),
            "removed": "s1",
        }
    return {
        "nodes": [_note(), _plain("map", "Map", 0)],
        "edges": [_edge("e1", "load", "sum")],
        "scenarios": [_scenario("s3", "Loaded", ["load"], "#4477aa", outcomes=["sum"]),
                      _scenario("s1", "Cool roofs", ["note"], "#aa7744")],
        "plan": {"goal": "count the maps", "nodes": [count],
                 "edges": [{"from": "load", "to": "map"}, {"from": "map", "to": "c"}]},
        "landed": {"s3": ([], ["sum"]), "s1": ([], [])},
        "renamed": "s1", "picked": "s3", "pick-its-node": ["sum", "count"],
        "pick-only-its-connection-feeds": ["sum", "map"], "pick-all-it-feeds": (True, "s1", ["count"]),
        "boxed": "sum", "deleted": "sum", "its-connection": ("load", "map"), "drawn": ("note", "in_1", "s1"),
        "removed": "s3",
    }


def _later_edit(kind: str, edit: str, count: str):
    """The person's *edit*, a row of the table, after a plan of *kind* whose
    node is *count*: a change for :func:`_person_writes`."""
    case = _plan_kind(kind)
    source, circle, _ = case["drawn"]

    def scenario(flow, scenario_id):
        return next(s for s in flow["scenarios"] if s["id"] == scenario_id)

    def change(flow):
        if edit == "rename":
            scenario(flow, case["renamed"])["name"] = RENAMED
        elif edit in ("pick-its-node", "pick-only-its-connection-feeds"):
            scenario(flow, case["picked"])["outcomes"] = _named(case[edit], count)
        elif edit == "pick-all-it-feeds":
            connects, scenario_id, listed = case[edit]
            if connects:
                flow["edges"].append(_edge(f"{source}-to-count", source, count, circle))
            scenario(flow, scenario_id)["outcomes"] = _named(listed, count)
        elif edit == "box-a-listed-node":
            flow["scenarios"].append(_scenario("s4", "Boxed", [case["boxed"]], "#44aa77"))
        elif edit in ("its-node-deleted", "another-node-deleted"):
            gone = count if edit == "its-node-deleted" else case["deleted"]
            flow["nodes"] = [n for n in flow["nodes"] if n["id"] != gone]
            flow["edges"] = [e for e in flow["edges"] if gone not in (e["source"], e["target"])]
        elif edit == "its-connection-deleted":
            flow["edges"] = [e for e in flow["edges"] if (e["source"], e["target"]) != case["its-connection"]]
        elif edit in ("connection-to-its-node", "connection-to-its-node-while-it-lands"):
            flow["edges"].append(_edge(f"{source}-to-count", source, count, circle))
        elif edit == "scenario-removed":
            flow["scenarios"] = [s for s in flow["scenarios"] if s["id"] != case["removed"]]
        else:
            flow["scenarios"].append(_scenario("s9", "Counted", [count], "#aa4477"))
    return change


def _later_edit_landed(kind: str, edit: str, count: str, held: dict) -> None:
    """The dataflow *held* once the person's *edit* landed holds it as meant."""
    case = _plan_kind(kind)
    scenarios = {s["id"]: s for s in held.get("scenarios") or []}
    ends = {(e["source"], e["target"]) for e in held["edges"]}
    if edit == "rename":
        assert scenarios[case["renamed"]]["name"] == RENAMED, held
    elif edit in ("pick-its-node", "pick-only-its-connection-feeds"):
        assert scenarios[case["picked"]]["outcomes"] == _named(case[edit], count), held
    elif edit == "pick-all-it-feeds":
        _, scenario_id, listed = case[edit]
        assert scenarios[scenario_id]["outcomes"] == _named(listed, count), held
    elif edit == "box-a-listed-node":
        assert scenarios["s4"]["nodes"] == [case["boxed"]], held
    elif edit in ("its-node-deleted", "another-node-deleted"):
        assert (count if edit == "its-node-deleted" else case["deleted"]) not in _by_id(held), held
    elif edit == "its-connection-deleted":
        assert case["its-connection"] not in ends, held
    elif edit in ("connection-to-its-node", "connection-to-its-node-while-it-lands"):
        source, _, filled = case["drawn"]
        # The connection made the scenario feed the plan's node, and the save filled its empty list.
        assert (source, count) in ends and scenarios[filled]["outcomes"] == [count], held
    elif edit == "scenario-removed":
        # That scenario is gone, and every other the person made is still there.
        assert case["removed"] not in scenarios and len(scenarios) == len(case["scenarios"]) - 1, held
    else:
        assert scenarios["s9"]["nodes"] == [count], held


def _undone_rows(kind: str, edit: str, found: dict) -> list[tuple]:
    """The scenarios an Undo that goes ahead leaves (:func:`_rows`): those
    the plan found, *found*, but for what the person's edit made of them
    that the Undo keeps: a new name, a scenario removed, which stays
    removed, or a new scenario, whose box leaves out of each list the node
    it holds."""
    case = _plan_kind(kind)
    rows = _rows(found)
    if edit == "rename":
        rows = [(i, RENAMED if i == case["renamed"] else name, nodes, context, outcomes)
                for i, name, nodes, context, outcomes in rows]
    elif edit == "scenario-removed":
        rows = [row for row in rows if row[0] != case["removed"]]
    elif edit == "box-a-listed-node":
        boxed = case["boxed"]
        rows = [(i, name, nodes, context, [n for n in outcomes if n != boxed])
                for i, name, nodes, context, outcomes in rows] + [("s4", "Boxed", [boxed], [], [])]
    return rows


def _taken_on_a_tab(held: dict, canvas: list) -> dict:
    """The dataflow a tab no doc binds holds once it took an Undo's canvas
    mutations, *held* the one it held (``useAgentCanvasMutations.ts``), as
    its next save writes it: the nodes and connections the Undo takes away
    leave, each connection of a node that leaves with it, and those it brings
    back come in; each scenario it hands whole takes the place of the tab's
    of its id, or comes after them, those it takes away leave, and each list
    it hands by scenario id becomes that scenario's outcomes (``joinSaved``).
    The save then puts each scenario in its set, with its context and
    outcomes (``dataflow_docs._in_sets``), as the canvas's own write does."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    flow = copy.deepcopy(held)
    for mutation in canvas:
        gone = set(mutation.get("removedNodeIds") or [])
        cut = set(mutation.get("removedEdgeIds") or [])
        flow["nodes"] = [n for n in flow["nodes"] if n["id"] not in gone]
        flow["edges"] = [e for e in flow["edges"]
                         if e["id"] not in cut and e["source"] not in gone and e["target"] not in gone]
        present = set(_by_id(flow))
        flow["nodes"] += [copy.deepcopy(n) for n in mutation.get("nodes") or [] if n["id"] not in present]
        drawn = {e["id"] for e in flow["edges"]}
        flow["edges"] += [copy.deepcopy(e) for e in mutation.get("edges") or [] if e["id"] not in drawn]
        scenarios = list(flow.get("scenarios") or [])
        for whole in mutation.get("scenarios") or []:
            at = [i for i, s in enumerate(scenarios) if s["id"] == whole["id"]]
            if at:
                scenarios[at[0]] = copy.deepcopy(whole)
            else:
                scenarios.append(copy.deepcopy(whole))
        removed = set(mutation.get("removedScenarioIds") or [])
        lists = mutation.get("scenarioOutcomes") or {}
        flow["scenarios"] = [{**s, "outcomes": list(lists[s["id"]])} if s["id"] in lists else s
                             for s in scenarios if s["id"] not in removed]
    return dataflow_docs._in_sets({"dataflow": flow})["dataflow"]


#: Edits after a plan that pick nothing but leave a list where no single save
#: of the list the plan left would, by the kind of plan they follow (review
#: round 4, IMPORTANT 1 and 2): the plan's connection to its node deleted and
#: drawn again; a node the list names boxed in a new scenario that is then
#: removed; and a list emptied by hand, which the save fills again at once
#: with everything its scenario feeds. Main's Undo took each of them.
NO_SINGLE_SAVE = [("fills", "its-connection-drawn-again"), ("none", "a-box-made-and-removed"),
                  ("cuts", "its-list-emptied"), ("none", "its-list-emptied")]


def _edits_no_single_save_leaves(kind: str, edits: str, count: str) -> tuple[list, str, list]:
    """The person's *edits* after a plan of *kind* whose node is *count*, a
    row of :data:`NO_SINGLE_SAVE`: the changes for :func:`_person_writes`,
    in order, the scenario whose list they leave, and that list."""
    if edits == "its-connection-drawn-again":
        taken: list = []

        def deleted(flow):
            # The plan's connection from the note to its node.
            taken.extend(e for e in flow["edges"] if (e["source"], e["target"]) == ("note", count))
            flow["edges"] = [e for e in flow["edges"] if (e["source"], e["target"]) != ("note", count)]

        def drawn_again(flow):
            flow["edges"].append({**taken[0], "id": "note-to-count-again"})

        # The first save cuts s1 to the map, which the note still feeds; the
        # second keeps the map alone, since the list is not empty.
        return [deleted, drawn_again], "s1", ["map"]
    if edits == "a-box-made-and-removed":
        def boxed(flow):
            flow["scenarios"].append(_scenario("s4", "Boxed", ["sum"], "#44aa77"))

        def unboxed(flow):
            flow["scenarios"] = [s for s in flow["scenarios"] if s["id"] != "s4"]

        # The box cuts s3's [sum] to nothing, so the save fills it with what
        # the loader still feeds; once the box goes, the list keeps that.
        return [boxed, unboxed], "s3", ["map", count]
    scenario_id = _plan_kind(kind)["picked"]

    def emptied(flow):
        next(s for s in flow["scenarios"] if s["id"] == scenario_id)["outcomes"] = []

    # The save fills the emptied list at once with everything its scenario feeds.
    fills = {"cuts": ["sum", "chart", "extra", count], "none": ["sum", "map", count]}
    return [emptied], scenario_id, fills[kind]


class TestUndoAfterALaterEdit:
    """The Undo of a plan by what the plan did to the scenarios, as fix round
    3's table lays it out, with fix round 4's row, a scenario removed: a
    plan that fills an empty outcomes list alone, one that cuts a list
    alone, one that writes the scenarios, and one that changes no scenario;
    then a person's edit after it, or while it lands. Each save keeps in a
    list only what its scenario feeds, and fills an empty one with what it
    feeds (the owner's call, 12-09).

    The rule the Undo applies: a list counts as Curio's when one save of
    the list the plan left gives it, read on the dataflow now, or, between
    two of the plan's writes, on the dataflow the later write found, with
    its nodes, boxes and connections (``history.outcomes_read``). Such a
    list goes back as the plan found it. Any other list reads as a pick. A
    pick refuses the Undo when it was made between two of the plan's
    writes, in any list; after the plan, in a list the plan changed, of a
    scenario still there, and in any list when the plan wrote the
    scenarios; in any other list it stays as it is, and refuses the Undo
    only when the put-back's write would change it
    (``history.KeptWouldChange``). When the plan did not write the
    scenarios, a scenario made after it, or removed after it, stays as the
    person left it.

    The departures from main's Undo (21043f7ead) are consequences of that
    rule. It is refused where main's was taken after a pick, made after the
    plan, of a node only the plan's connection feeds (row 3), which the
    Undo would leave the scenario not feeding. A save never puts back a node
    it cut, nor adds one to a list that is not empty, so it is refused there
    too after edits that pick nothing but leave a list where no single save
    of the plan's list would, such as the plan's connection to its node
    deleted and drawn again, a node the list names boxed in a new scenario
    that is then removed, connections drawn to two of the plan's nodes in
    two saves, which fill an empty list with what the first made its
    scenario feed, and a list emptied by hand, which the save fills at once
    with everything its scenario feeds, when that is more than one save of
    the plan's list gives. Three of these, in four cases, are pinned by
    :meth:`test_undo_after_edits_no_single_save_leaves_is_refused`; the
    connections drawn in two saves are not.
    It is taken where main's was refused after a pick equal to everything
    the scenario feeds, on a list empty when the plan landed or filled by
    it (row 4), which reads exactly as a fill. Row 4's fills and writes
    cells are writes that change nothing in this PR, since the list already
    holds what the scenario feeds: they test only how main differs.

    Each cell is checked on the doc's path and on a tab no doc binds, which
    must hold what the server holds once it took the Undo's canvas. That
    tab's own save reads a filled list empty again whether or not the
    canvas hands it, so the lists the canvas hands are checked themselves:
    by scenario id, each list the Undo changed, as the server holds it, and
    no other; none after a plan that wrote the scenarios, which it hands
    whole. Before fix round 3 the Undo was refused (409) after the plan's
    own node was deleted (a plan that fills or writes), after a scenario
    boxed a node a list names (fills, cuts, none), after a connection to
    the plan's node, made after it or while it landed (every kind), and
    after a pick equal to everything (cuts, none); before fix round 4,
    after the scenario whose list the plan filled or cut was removed."""

    def _land(self, client, user, token, monkeypatch, kind: str, while_it_lands=None):
        """The dataflow of *kind* (:func:`_plan_kind`), the person's
        scenarios on it, and the plan of that kind landed on it.
        *while_it_lands*, given, is the person's change
        ``while_it_lands(node)``, written once right after the plan's node
        landed, before the plan's next write, as an open tab's own write is.
        The project, the attachment, the plan's card, the dataflow as the
        plan found it, and the plan's node."""
        from utk_curio.backend.app.agents.application import in_the_room
        from utk_curio.backend.app.collaboration import history
        from utk_curio.backend.app.projects.services import _user_dir_key

        case = _plan_kind(kind)
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + case["nodes"], edges=case["edges"])
        _person_writes(user, project, lambda flow: flow.update(scenarios=case["scenarios"]))
        found = _saved(client, token, project)
        written: list = []
        if while_it_lands is not None:
            act = in_the_room.act

            def acting(peer, action, **kwargs):
                acted = act(peer, action, **kwargs)
                added = [node_id for verb, thing, node_id in action.did if (verb, thing) == ("added", "node")]
                if acted.landed and added and not written:
                    written.append(added[0])
                    _person_writes(user, project, while_it_lands(added[0]))
                return acted

            monkeypatch.setattr(in_the_room, "act", acting)
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(case["plan"])])
        card = _the_card(body)
        landed = _saved(client, token, project)
        [count] = [node_id for node_id in _by_id(landed) if node_id not in _by_id(found)]
        if while_it_lands is None:
            lists = {s["id"]: (s["context"], s["outcomes"]) for s in landed["scenarios"]}
            assert lists == {i: (context, _named(outcomes, count)) for i, (context, outcomes) in case["landed"].items()}
        else:
            # The person's write came between two of the plan's writes.
            key = _user_dir_key(user)
            points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
            assert written == [count], written
            assert any(not history.follows(key, project, a, b) for a, b in zip(points, points[1:])), points
        return project, att, card, found, count

    @pytest.mark.parametrize("kind, edit", [(kind, edit) for edit in LATER_EDITS for kind in PLAN_KINDS],
                             ids=[f"{kind}-{edit}" for edit in LATER_EDITS for kind in PLAN_KINDS])
    def test_undo_after_a_later_edit(self, client, user_and_token, tmp_curio, monkeypatch, kind, edit):
        """Each cell of the table: refused with nothing changed, or taken,
        the dataflow then the one the plan found but for what the edit made
        that the Undo keeps, on the doc and on a tab no doc binds, with the
        lists the Undo's canvas hands that tab."""
        user, token = user_and_token
        lands = edit == "connection-to-its-node-while-it-lands"
        project, att, card, found, count = self._land(
            client, user, token, monkeypatch, kind,
            while_it_lands=(lambda node: _later_edit(kind, edit, node)) if lands else None)
        if not lands:
            _person_writes(user, project, _later_edit(kind, edit, count))
        held = _saved(client, token, project)
        _later_edit_landed(kind, edit, count, held)
        undone = _undo(client, token, project, att, card["changeId"])
        if (kind, edit) in REFUSED:
            assert undone.status_code == 409, undone.get_json()
            assert "changed this dataflow after; nothing was undone." in undone.get_json()["error"]
            # A tab no doc binds gets nothing to take.
            assert "canvas" not in undone.get_json()
            assert _saved(client, token, project) == held
            return
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert _by_id(flow) == _by_id(found)
        assert flow["edges"] == found["edges"]
        assert _rows(flow) == _undone_rows(kind, edit, found)
        # The canvas hands a tab no doc binds, by scenario id, each list the
        # Undo changed, as the server holds it now, and no other; none after a
        # plan that wrote the scenarios, which it hands whole. The tab's own
        # save below reads a filled list empty again whether or not it is
        # handed, so the lists handed are checked themselves.
        canvas = undone.get_json()["canvas"]
        handed: dict = {}
        for mutation in canvas:
            handed.update(mutation.get("scenarioOutcomes") or {})
        was = {s["id"]: s["outcomes"] for s in held["scenarios"]}
        changed = {s["id"]: s["outcomes"] for s in flow["scenarios"] if was.get(s["id"]) != s["outcomes"]}
        assert handed == ({} if kind == "writes" else changed), (handed, changed)
        if edit == "scenario-removed":
            # Nothing the canvas hands brings the removed scenario back.
            assert _plan_kind(kind)["removed"] not in handed, handed
        # A tab no doc binds that held the dataflow as it was before the Undo
        # holds it as it is now once it took the Undo's canvas.
        taken = _taken_on_a_tab(held, canvas)
        assert set(_by_id(taken)) == set(_by_id(flow))
        assert {e["id"] for e in taken["edges"]} == {e["id"] for e in flow["edges"]}
        assert _rows(taken) == _rows(flow)

    @pytest.mark.parametrize("kind, edits", NO_SINGLE_SAVE, ids=[f"{kind}-{edits}" for kind, edits in NO_SINGLE_SAVE])
    def test_undo_after_edits_no_single_save_leaves_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch, kind, edits,
    ):
        """Edits after the plan that pick nothing, but leave a list that no
        single save of the plan's list gives on the dataflow now: the list
        reads as a pick, and the Undo is refused with nothing changed, on
        the doc's path, where main's was taken. A save never puts back a node
        an earlier save cut, so once the plan's connection from the note to
        Count is deleted, drawing it again leaves the note's list [map]. A
        box cuts the loader's [sum] to nothing, the save fills it with
        [map, count], and the box's removal keeps that. A list emptied by
        hand fills at once with everything its scenario feeds, more than the
        plan's list held. These pin the verdicts the code gives as it stands
        (review round 4, IMPORTANT 1 and 2)."""
        user, token = user_and_token
        project, att, card, _, count = self._land(client, user, token, monkeypatch, kind)
        changes, scenario_id, left = _edits_no_single_save_leaves(kind, edits, count)
        for change in changes:
            _person_writes(user, project, change)
        held = _saved(client, token, project)
        lists = {s["id"]: s["outcomes"] for s in held["scenarios"]}
        assert lists[scenario_id] == left, held
        if edits == "its-connection-drawn-again":
            assert ("note", count) in {(e["source"], e["target"]) for e in held["edges"]}, held
        elif edits == "a-box-made-and-removed":
            assert "s4" not in lists, held
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 409, undone.get_json()
        assert "changed this dataflow after; nothing was undone." in undone.get_json()["error"]
        # A tab no doc binds gets nothing to take.
        assert "canvas" not in undone.get_json()
        assert _saved(client, token, project) == held

    def test_undo_after_another_node_deleted_refuses_through_the_nodes_not_the_lists(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """After a plan that filled a list alone, someone deletes the map, a
        node the plan found that the list names. Their save drops the map
        from the list, and both sides of the Undo's comparison read the list
        alike, on the dataflow now: the refusal comes from the map itself, a
        node outside the plan that is gone, as on main. Before the fix the
        comparison kept a deleted node in the list the plan left, so the
        lists differed too, and so they did when the plan's own node was the
        one deleted."""
        from utk_curio.backend.app.agents.application import spec_reads
        from utk_curio.backend.app.agents.application.proposals import plans
        from utk_curio.backend.app.collaboration import dataflow_docs, doc_mapping, history
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att, card, _, count = self._land(client, user, token, monkeypatch, "fills")
        _person_writes(user, project, _later_edit("fills", "another-node-deleted", count))
        key = _user_dir_key(user)
        record = spec_reads._record_or_404(spec_reads._live_spec_or_404(key, project), att)
        [change] = [c for c in record.get("changes") or [] if c.get("changeId") == card["changeId"]]
        points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
        then = history.dataflow_at(key, project, points[-1]["id"])
        before = history.dataflow_found_by(key, project, points[0])
        current = doc_mapping.owned(dataflow_docs.live(key, project)["dataflow"])
        wrote = plans._written_by_the_plan(before, then)
        outcomes = plans._outcomes_by_the_plan(before, then, change)
        assert outcomes == {"s1": []}, outcomes
        wrote.discard("scenarios")
        left = plans._outside_the_plan(then, change, wrote, outcomes, now=current)
        now = plans._outside_the_plan(current, change, wrote, outcomes, now=current)
        assert left["scenarios"] == now["scenarios"] == {"s1": [count]}, (left["scenarios"], now["scenarios"])
        assert "map" in left["nodes"] and "map" not in now["nodes"]
        held = _saved(client, token, project)
        refused = _undo(client, token, project, att, card["changeId"])
        assert refused.status_code == 409, refused.get_json()
        assert "changed this dataflow after; nothing was undone." in refused.get_json()["error"]
        assert _saved(client, token, project) == held

    def test_undo_of_a_fill_picked_whole_ends_as_mains_once_saved(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A plan connects the note to the map, a node the dataflow held, and
        nothing else: the note's scenario fed nothing, so the plan's write
        fills its empty outcomes with the map. Someone then picks the map
        into the list, all the scenario feeds: the list reads exactly as the
        fill left it, so the Undo takes the plan away and gives the list back
        empty, as the plan found it. Main took this Undo too: its plan filled
        nothing, and its Undo kept the person's pick, the map, which then fed
        nothing. A save reads main's end state as this Undo's: the list
        empty."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB, nodes=_nodes() + [_note(), _plain("map", "Map", 0)])
        _person_writes(user, project, lambda flow: flow.update(
            scenarios=[_scenario("s1", "Cool roofs", ["note"], "#4477aa")]))
        found = _saved(client, token, project)
        plan = {"goal": "map the notes", "edges": [{"from": "note", "to": "map"}]}
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        assert [s["outcomes"] for s in _saved(client, token, project)["scenarios"]] == [["map"]]

        def picks(flow):
            flow["scenarios"][0]["outcomes"] = ["map"]

        _person_writes(user, project, picks)
        held = _saved(client, token, project)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert _by_id(flow) == _by_id(found)
        assert flow["edges"] == found["edges"]
        assert _rows(flow) == _rows(found) == [("s1", "Cool roofs", ["note"], [], [])]
        assert _rows(_taken_on_a_tab(held, undone.get_json()["canvas"])) == _rows(flow)
        # Main's end state: the dataflow the plan found, with the person's
        # pick kept. A save reads it as this Undo left it.
        _person_writes(user, project, picks)
        assert _rows(_saved(client, token, project)) == _rows(flow)


class TestAPlanFillsAnEmptyGoal:
    """A plan the Dataflow Builder lands gives a dataflow whose goal is empty,
    or only whitespace, the plan's own goal, trimmed, in the plan's first write
    and so in its change: its card says so (``goalSet``), the step that set it
    carries it to a canvas no doc binds, and its Undo takes it back while the
    goal still reads what the plan wrote. A goal someone wrote stays as it is."""

    GOAL = "Find the parks a short walk from home"

    def _land(self, client, token, project, att, monkeypatch) -> tuple[dict, dict]:
        """The plan landed: its card, and what landed with it for a canvas no
        doc binds (its steps, and its canvas mutation whole)."""
        plan = {
            "goal": self.GOAL,
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])
        card = _the_card(body)
        [landed] = [c for c in body.get("changes") or [] if c["changeId"] == card["changeId"]]
        return card, landed

    @pytest.mark.parametrize("before", ["", "   "], ids=["empty", "whitespace"])
    def test_a_plan_fills_an_empty_goal_in_its_first_write(
        self, client, user_and_token, tmp_curio, monkeypatch, before,
    ):
        from utk_curio.backend.app.collaboration import dataflow_docs, history
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        key = _user_dir_key(user)
        project, att = _setup(client, user, token, coord=DFB)
        if before:
            _person_sets_the_goal(user, project, before)
        # The doc open, as a tab holds it, so the plan's points follow its first ones.
        with dataflow_docs._held(project, key):
            pass
        card, landed = self._land(client, token, project, att, monkeypatch)
        assert _saved(client, token, project)["task"] == self.GOAL
        assert card["goalSet"] == self.GOAL, card
        # In the plan's change, from its first write: the first point naming
        # the change holds the goal, and the version before it, as that write
        # found it and the plan's Undo puts it back, the person's. A goal
        # written makes no version of its own, so the version listed before
        # the plan (the first point's parent) can be older than it.
        points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
        assert len(points) == 3, points
        assert history.dataflow_at(key, project, points[0]["id"])["task"] == self.GOAL
        assert history.dataflow_found_by(key, project, points[0]).get("task", "") == before
        # A canvas no doc binds takes it with the plan's first step, and with the plan whole.
        assert _mutations(landed["steps"][0])[0].get("task") == self.GOAL, landed["steps"][0]
        assert [m for step in landed["steps"][1:] for m in _mutations(step) if "task" in m] == [], landed["steps"]
        assert landed["canvas"]["task"] == self.GOAL, landed["canvas"]

    def test_a_goal_someone_wrote_stays_as_it_was(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        _person_sets_the_goal(user, project, "  Map the parks  ")
        card, landed = self._land(client, token, project, att, monkeypatch)
        assert _saved(client, token, project)["task"] == "  Map the parks  "
        assert "goalSet" not in card, card
        assert [m for step in landed["steps"] for m in _mutations(step) if "task" in m] == [], landed["steps"]
        assert "task" not in landed["canvas"], landed["canvas"]

    def test_undo_takes_back_the_goal_the_plan_set(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        before = _saved(client, token, project).get("task", "")
        assert not before.strip(), before
        card, _ = self._land(client, token, project, att, monkeypatch)
        assert _saved(client, token, project)["task"] == self.GOAL
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert flow.get("task", "") == before, flow.get("task")
        assert set(_by_id(flow)) == {"load", "sum"}
        # A canvas no doc binds takes the goal back with the Undo.
        [canvas] = undone.get_json()["canvas"]
        assert canvas["task"] == before, canvas

    def test_undo_after_someone_changed_the_goal_keeps_theirs(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        card, _ = self._land(client, token, project, att, monkeypatch)
        assert _saved(client, token, project)["task"] == self.GOAL
        _person_sets_the_goal(user, project, "Find the shaded parks")
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        # The plan is undone, what it removed is back and its node gone, and the goal is theirs.
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [("load", "sum")]
        assert flow["task"] == "Find the shaded parks"
        [canvas] = undone.get_json()["canvas"]
        assert "task" not in canvas, canvas

    def test_a_goal_saved_between_the_plans_read_and_its_write_stays(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A goal someone saves after the plan's first step read the empty
        goal, and before that step's write, is theirs: the write gives the
        dataflow the plan's goal only while the doc still holds the goal the
        step read, in the write's own transaction. The change keeps no
        ``goalSet``, so the card does not say *Goal set to* and no step
        carries the goal to a canvas, and the Undo leaves their goal. Before
        the fix the plan's goal replaced theirs."""
        from utk_curio.backend.app.collaboration import dataflow_docs, history
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        key = _user_dir_key(user)
        project, att = _setup(client, user, token, coord=DFB)
        write = dataflow_docs.write
        carried: list = []

        def someone_saves_a_goal_first(user_key, project_id, spec, actor, **kwargs):
            if (kwargs.get("point") or {}).get("change") and not carried:
                # The plan's first write: its step read the dataflow already.
                carried.append(spec["dataflow"].get("task"))
                _person_sets_the_goal(user, project, "Map the parks")
            return write(user_key, project_id, spec, actor, **kwargs)

        monkeypatch.setattr(dataflow_docs, "write", someone_saves_a_goal_first)
        card, landed = self._land(client, token, project, att, monkeypatch)
        # The step read an empty goal and wrote the plan's; theirs landed first.
        assert carried == [self.GOAL], carried
        points = [p for p in history.points(key, project) if p.get("change") == card["changeId"]]
        assert history.dataflow_found_by(key, project, points[0]).get("task") == "Map the parks"
        assert _saved(client, token, project)["task"] == "Map the parks"
        assert "goalSet" not in card, card
        assert [m for step in landed["steps"] for m in _mutations(step) if "task" in m] == [], landed["steps"]
        assert "task" not in landed["canvas"], landed["canvas"]
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert flow["task"] == "Map the parks"
        [canvas] = undone.get_json()["canvas"]
        assert "task" not in canvas, canvas

    def test_undo_leaves_a_goal_saved_while_it_puts_back(self, client, user_and_token, tmp_curio, monkeypatch):
        """A goal someone saves while the Undo puts the dataflow back, after
        the put-back read the plan's goal and before its write, is theirs:
        the put-back takes the goal back only while the doc still holds the
        plan's goal, in its own transaction, and its mutation then carries no
        goal for a canvas. Before the fix the Undo emptied their goal."""
        from utk_curio.backend.app.collaboration import dataflow_docs

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        card, _ = self._land(client, token, project, att, monkeypatch)
        assert card["goalSet"] == self.GOAL, card
        write = dataflow_docs.write
        read: list = []

        def someone_saves_a_goal_first(user_key, project_id, spec, actor, **kwargs):
            if actor.what == "putBack" and not read:
                # The put-back's write: it read the plan's goal already.
                read.append(spec.base["dataflow"].get("task"))
                _person_sets_the_goal(user, project, "Find the shaded parks")
            return write(user_key, project_id, spec, actor, **kwargs)

        monkeypatch.setattr(dataflow_docs, "write", someone_saves_a_goal_first)
        undone = _undo(client, token, project, att, card["changeId"])
        assert read == [self.GOAL], read
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert flow.get("task") == "Find the shaded parks"
        [canvas] = undone.get_json()["canvas"]
        assert "task" not in canvas, canvas

    def test_undo_leaves_a_goal_saved_before_it_puts_back(self, client, user_and_token, tmp_curio, monkeypatch):
        """A goal someone saves after the Undo read the plan's goal, and before
        the put-back reads the dataflow, is theirs too: the put-back's write
        checks the goal against the plan's, which the Undo read (its
        ``expect``), not against the goal the put-back read. Checked against
        the goal the put-back read, it emptied their goal."""
        from utk_curio.backend.app.collaboration import dataflow_docs, history
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        key = _user_dir_key(user)
        project, att = _setup(client, user, token, coord=DFB)
        card, _ = self._land(client, token, project, att, monkeypatch)
        assert card["goalSet"] == self.GOAL, card
        put_back = history.put_back
        asked: list = []

        def someone_saves_a_goal_first(user_key, project_id, point_id, by, **kwargs):
            if not asked:
                # The Undo read the plan's goal already, and asks for it back.
                goal = dataflow_docs.live(key, project)["dataflow"].get("task")
                _person_sets_the_goal(user, project, "Find the shaded parks")
                asked.append((kwargs.get("expect"), goal, dataflow_docs.live(key, project)["dataflow"].get("task")))
            return put_back(user_key, project_id, point_id, by, **kwargs)

        monkeypatch.setattr(history, "put_back", someone_saves_a_goal_first)
        undone = _undo(client, token, project, att, card["changeId"])
        assert asked == [({"task": self.GOAL}, self.GOAL, "Find the shaded parks")], asked
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert flow.get("task") == "Find the shaded parks"
        [canvas] = undone.get_json()["canvas"]
        assert "task" not in canvas, canvas

    def test_a_goal_saved_before_the_plans_write_to_the_file_alone_stays(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The same when the plan's write goes to the file alone, as a write
        the doc's layout has no place for does: the person's goal, saved after
        the plan's first step read the empty goal, comes with a field the doc
        has no place for, so the plan's write finds the doc dropped and cannot
        build it from the file. Their goal must stay there too, with no
        ``goalSet`` and no ``task`` for a canvas. Before the fix the plan's
        goal replaced theirs, and the card said *Goal set to*. The plan's
        first write makes no point of the history there, so its Undo is not
        this test's."""
        from utk_curio.backend.app.collaboration import dataflow_docs

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        write = dataflow_docs.write
        carried: list = []

        def someone_saves_a_goal_first(user_key, project_id, spec, actor, **kwargs):
            if (kwargs.get("point") or {}).get("change") and not carried:
                # The plan's first write: its step read the dataflow already.
                carried.append(spec["dataflow"].get("task"))
                _person_writes_off_the_doc(user, project, lambda flow: flow.update(task="Map the parks"))
            return write(user_key, project_id, spec, actor, **kwargs)

        monkeypatch.setattr(dataflow_docs, "write", someone_saves_a_goal_first)
        alone = _to_the_file_alone(monkeypatch)
        card, landed = self._land(client, token, project, att, monkeypatch)
        # Their write, then the plan's first, went to the file alone.
        assert carried == [self.GOAL] and alone[:2] == ["edit", "plan"], (carried, alone)
        flow = _saved(client, token, project)
        assert "load" not in _by_id(flow)
        assert flow["task"] == "Map the parks"
        assert "goalSet" not in card, card
        assert [m for step in landed["steps"] for m in _mutations(step) if "task" in m] == [], landed["steps"]
        assert "task" not in landed["canvas"], landed["canvas"]

    def test_undo_leaves_a_goal_saved_before_its_write_to_the_file_alone(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The same when the put-back's write goes to the file alone: the
        person's goal, saved after the put-back read the plan's goal, comes
        with a field the doc has no place for, so the put-back's write finds
        the doc dropped and cannot build it from the file. Their goal must
        stay, and the Undo must carry no goal for a canvas. Before the fix the
        Undo emptied their goal."""
        from utk_curio.backend.app.collaboration import dataflow_docs

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        card, _ = self._land(client, token, project, att, monkeypatch)
        assert card["goalSet"] == self.GOAL, card
        write = dataflow_docs.write
        read: list = []

        def someone_saves_a_goal_first(user_key, project_id, spec, actor, **kwargs):
            if actor.what == "putBack" and not read:
                # The put-back's write: it read the plan's goal already.
                read.append(spec.base["dataflow"].get("task"))
                _person_writes_off_the_doc(user, project, lambda flow: flow.update(task="Find the shaded parks"))
            return write(user_key, project_id, spec, actor, **kwargs)

        monkeypatch.setattr(dataflow_docs, "write", someone_saves_a_goal_first)
        alone = _to_the_file_alone(monkeypatch)
        undone = _undo(client, token, project, att, card["changeId"])
        # Their write, then the put-back's, went to the file alone.
        assert read == [self.GOAL] and alone[:2] == ["edit", "putBack"], (read, alone)
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert flow.get("task") == "Find the shaded parks"
        [canvas] = undone.get_json()["canvas"]
        assert "task" not in canvas, canvas

    def test_undo_names_the_plans_goal_to_a_canvas_no_doc_binds(self, client, user_and_token, tmp_curio, monkeypatch):
        """The Undo's mutation carries the goal it put back (``task``) and the
        plan's (``goalSet``): a canvas no doc binds takes the goal back only
        while its own goal still reads the plan's, so a goal set there while
        its room's socket was down stays."""
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        card, _ = self._land(client, token, project, att, monkeypatch)
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        [canvas] = undone.get_json()["canvas"]
        assert (canvas.get("task"), canvas.get("goalSet")) == ("", self.GOAL), canvas

    @pytest.mark.parametrize("goal", ["", "   "], ids=["empty", "whitespace"])
    def test_a_plan_with_no_goal_of_its_own_fills_nothing(
        self, client, user_and_token, tmp_curio, monkeypatch, goal,
    ):
        """The grammar refuses a plan with no goal (``plan.field-empty``), so
        this one is given *goal* after its checks: what keeps the dataflow's
        goal empty then is the landing's own check."""
        from utk_curio.backend.app.agents.domain import content

        parse = content._parse_dataflow_plan_verbose

        def without_its_goal(raw):
            plan, errors = parse(raw)
            if plan is not None:
                plan["goal"] = goal
            return plan, errors

        monkeypatch.setattr(content, "_parse_dataflow_plan_verbose", without_its_goal)
        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        card, landed = self._land(client, token, project, att, monkeypatch)
        assert card["kind"] == "plan"
        assert not _saved(client, token, project).get("task", "").strip()
        assert "goalSet" not in card, card
        assert [m for step in landed["steps"] for m in _mutations(step) if "task" in m] == [], landed["steps"]


#: A review of each kind of change, as a dataflow saved one before agents
#: changed it directly: pending, waiting for an Apply that lands nothing now.
SAVED_REVIEWS = {
    "dashboard.write": {"tiles": [{"id": "sum", "after": {"dashboardPinned": True}}]},
    "node.content.write": {"nodeId": "sum", "content": "return 99"},
    "node.create": {"nodeType": CA, "content": "return 2"},
    "node.settings.write": {"nodeId": "sum", "settings": {"widgets": {}}},
    "dataflow.plan.write": {"plan": {"goal": "replace the loader", "removeNodes": ["load"], "edges": [],
                                     "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch"}]}},
    "scenario.duplicate": {"scenario": "Scenario 1"},
    "view.select": {"nodeId": "sum", "view": "*", "entry": {"field": "id", "values": [1]}},
    "network.fix": {"nodeId": "sum", "fixes": [{"fix": "remove", "line": "s1", "to": "s2"}]},
}


class TestAReviewSavedBeforeAgentsEditedDirectly:
    """A chat saved while a review of a change waited still holds it. Its
    Apply is refused, saying why, and changes nothing; its Dismiss settles it,
    on the card the chat shows too. A plan parked beside a later review is
    found where it was kept."""

    @staticmethod
    def _saved_review(client, user, token, tool, *, parked=False):
        from utk_curio.backend.app.agents.application import attachments
        from utk_curio.backend.app.agents.application import spec_reads
        from utk_curio.backend.app.agents.application.proposals import store
        from utk_curio.backend.app.agents.domain import content
        from utk_curio.backend.app.agents.repositories import sessions
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        project, att = _setup(client, user, token, coord=DFB if tool == "dataflow.plan.write" else NB)
        ukey = _user_dir_key(user)
        session_id = _listing(client, token, project, att)["sessionId"]
        loop_ctx = {"attachment_id": att, "session_id": session_id}

        def _review(kind):
            """A pending review of *kind* and its card, in the chat as a reply holds it."""
            review = {"proposalId": f"saved-{kind}", "tool": kind, "summary": f"Saved review of {kind}",
                      "status": "pending", **SAVED_REVIEWS[kind]}
            part = content.make_proposal_part(proposal_id=review["proposalId"], tool=kind, summary=review["summary"],
                                              preview="what the agent wrote then", pins={})
            sessions.append_turns(ukey, project, session_id, att,
                                  [sessions.make_turn("agent", "Review it below.", content=[part])])
            return review, part

        review, part = _review(tool)
        spec = spec_reads._live_spec_or_404(ukey, project)
        if parked:
            # A pending plan parked beside a later review, which took the active slot.
            attachments.get_attachment(spec, att)["planProposal"] = review
            dataflow_docs.write(ukey, project, spec, dataflow_docs.by_agent(None, ukey, "proposal"))
            later, later_part = _review("node.content.write")
            store._store_proposal(ukey, project, spec_reads._live_spec_or_404(ukey, project), loop_ctx,
                                  later, later_part)
        else:
            store._store_proposal(ukey, project, spec, loop_ctx, review, part)
        return project, att, review["proposalId"]

    @staticmethod
    def _part_status(client, token, project, att, proposal_id):
        turns = client.get(f"/api/agents/projects/{project}/attachments/{att}/session",
                           headers=_auth(token)).get_json()["turns"]
        [status] = [p["status"] for t in turns for p in t.get("content") or []
                    if p.get("type") == "proposal" and p.get("proposalId") == proposal_id]
        return status

    def test_every_kind_of_change_has_a_saved_review_here(self):
        from utk_curio.backend.app.agents.application.proposals.changes import CHANGE_TOOLS

        assert set(SAVED_REVIEWS) == CHANGE_TOOLS

    @pytest.mark.parametrize("tool", sorted(SAVED_REVIEWS))
    def test_its_apply_is_refused_saying_why_and_changes_nothing(self, client, user_and_token, tmp_curio, tool):
        user, token = user_and_token
        project, att, proposal_id = self._saved_review(client, user, token, tool)
        before = _saved(client, token, project)
        refused = client.post(f"/api/agents/projects/{project}/attachments/{att}/proposals/{proposal_id}/apply",
                              headers=_auth(token))
        assert refused.status_code == 409, refused.get_data(as_text=True)
        said = refused.get_json()["error"]
        # Words the card can show, not "no apply flow exists for tool ...".
        assert "can no longer be applied" in said and "dismiss it" in said, said
        from utk_curio.backend.app.agents.application.proposals.apply import MADE_BEFORE_DIRECT_CHANGES

        assert said == MADE_BEFORE_DIRECT_CHANGES
        after = _saved(client, token, project)
        assert (after["nodes"], after["edges"]) == (before["nodes"], before["edges"])
        assert _listing(client, token, project, att)["activeProposal"]["status"] == "pending"
        assert self._part_status(client, token, project, att, proposal_id) == "pending"

    @pytest.mark.parametrize("tool", sorted(SAVED_REVIEWS))
    def test_its_dismiss_settles_it_on_the_card_too(self, client, user_and_token, tmp_curio, tool):
        user, token = user_and_token
        project, att, proposal_id = self._saved_review(client, user, token, tool)
        dismissed = client.delete(f"/api/agents/projects/{project}/attachments/{att}/proposals/{proposal_id}",
                                  headers=_auth(token))
        assert dismissed.status_code == 200, dismissed.get_data(as_text=True)
        assert dismissed.get_json()["status"] == "dismissed"
        assert _listing(client, token, project, att)["activeProposal"]["status"] == "dismissed"
        assert self._part_status(client, token, project, att, proposal_id) == "dismissed"

    def test_a_plan_parked_beside_a_later_review_is_refused_and_dismissed_where_it_was_kept(
        self, client, user_and_token, tmp_curio,
    ):
        user, token = user_and_token
        project, att, proposal_id = self._saved_review(client, user, token, "dataflow.plan.write", parked=True)
        before = _saved(client, token, project)
        path = f"/api/agents/projects/{project}/attachments/{att}/proposals/{proposal_id}"
        refused = client.post(f"{path}/apply", headers=_auth(token))
        assert refused.status_code == 409, refused.get_data(as_text=True)
        from utk_curio.backend.app.agents.application.proposals.apply import MADE_BEFORE_DIRECT_CHANGES

        assert refused.get_json()["error"] == MADE_BEFORE_DIRECT_CHANGES
        after = _saved(client, token, project)
        assert (after["nodes"], after["edges"]) == (before["nodes"], before["edges"])
        dismissed = client.delete(path, headers=_auth(token))
        assert dismissed.status_code == 200, dismissed.get_data(as_text=True)
        listing = _listing(client, token, project, att)
        assert listing["planProposal"]["status"] == "dismissed"
        # The later review that took the active slot is left as it was.
        assert listing["activeProposal"]["proposalId"] == "saved-node.content.write"
        assert listing["activeProposal"]["status"] == "pending"
        assert self._part_status(client, token, project, att, proposal_id) == "dismissed"


class TestAChangeWaitsForAPersonInTheNode:
    @pytest.fixture(autouse=True)
    def _quick(self, monkeypatch):
        from utk_curio.backend.app.agents.application.proposals import changes

        monkeypatch.setattr(changes, "LOCK_WAIT_S", 0.6)
        monkeypatch.setattr(changes, "_LOCK_POLL_S", 0.02)

    @staticmethod
    def _hold(monkeypatch, holder, node="sum"):
        """*holder*, ``(user_id, name)``, holds the node *node* in the room
        while the returned dict's ``held`` is true."""
        from utk_curio.backend.app.collaboration import room_state

        state = {"held": True}
        real = room_state.snapshot

        def _snapshot(room):
            out = dict(real(room) or {})
            if state["held"]:
                out["locks"] = {node: {"user_id": holder[0], "name": holder[1]}}
            return out

        monkeypatch.setattr(room_state, "snapshot", _snapshot)
        return state

    def test_the_change_lands_once_the_person_leaves_the_node(self, client, user_and_token, tmp_curio, monkeypatch):
        import time as real_time
        from types import SimpleNamespace

        from utk_curio.backend.app.agents.application.proposals import changes

        user, token = user_and_token
        project, att = _setup(client, user, token, target={"kind": "node", "targetId": "sum"})
        state = self._hold(monkeypatch, ("someone-else", "Ana"))
        waits: list = []

        def _sleep(seconds):
            # The person leaves the node after the change waited three times.
            waits.append(seconds)
            if len(waits) >= 3:
                state["held"] = False

        monkeypatch.setattr(changes, "time", SimpleNamespace(monotonic=real_time.monotonic, sleep=_sleep))
        body, _ = _ask(client, token, project, att, monkeypatch, [_write_tail("sum", "return input_0.sum()"), "Written."])
        card = _the_card(body)
        assert card["status"] == "applied"
        assert len(waits) == 3, waits
        assert _by_id(_saved(client, token, project))["sum"]["content"] == "return input_0.sum()"

    def test_the_change_is_refused_naming_who_still_holds_the_node(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att = _setup(client, user, token, target={"kind": "node", "targetId": "sum"})
        self._hold(monkeypatch, ("someone-else", "Ana"))
        body, calls = _ask(client, token, project, att, monkeypatch,
                           [_write_tail("sum", "return input_0.sum()"), "Ana is in it."])
        assert _cards(body) == []
        [said] = _tool_results(calls[-1], "node.content.write")
        assert said.startswith("[tool result] node.content.write: refused"), said
        assert "Ana" in said, said
        assert _by_id(_saved(client, token, project))["sum"]["content"] == "return input_0"

    def test_a_plan_is_refused_when_the_person_changed_a_node_it_removes_while_holding_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The plan's check that each node it removes holds the code it read
        runs after the wait, so what the person wrote while in the node stays."""
        import time as real_time
        from types import SimpleNamespace

        from utk_curio.backend.app.agents.application.proposals import changes
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects.services import _user_dir_key

        user, token = user_and_token
        project, att = _setup(client, user, token, coord=DFB)
        state = self._hold(monkeypatch, ("someone-else", "Ana"), node="load")

        def _sleep(seconds):
            # Ana rewrites the node the plan removes, then leaves it.
            if state["held"]:
                spec = dataflow_docs.live(_user_dir_key(user), project)
                for node in spec["dataflow"]["nodes"]:
                    if node["id"] == "load":
                        node["content"] = "return 10  # Ana's"
                dataflow_docs.write(_user_dir_key(user), project, spec, dataflow_docs.person("someone-else", "edit"))
                state["held"] = False

        monkeypatch.setattr(changes, "time", SimpleNamespace(monotonic=real_time.monotonic, sleep=_sleep))
        plan = {
            "goal": "replace the loader",
            "nodes": [{"ref": "a", "nodeType": CA, "title": "API Fetch", "intent": "fetch from the api"}],
            "edges": [{"from": "a", "to": "sum"}],
            "removeNodes": ["load"],
        }
        body, calls = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan), "Ana changed it."])
        assert state["held"] is False, "the plan never waited for Ana"
        assert _cards(body) == [] and _proposals(body) == []
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {"load", "sum"}
        assert _by_id(flow)["load"]["content"] == "return 10  # Ana's"
        assert [(e["source"], e["target"]) for e in flow["edges"]] == [("load", "sum")]
        # The model is told why, and plans again from what the dataflow holds.
        assert "changed after you read it" in calls[-1][-1]["content"], calls[-1][-1]["content"]

    def test_the_askers_own_focus_in_the_node_never_holds_their_agent_back(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, att = _setup(client, user, token, target={"kind": "node", "targetId": "sum"})
        state = self._hold(monkeypatch, (str(user.id), "Me"))
        body, _ = _ask(client, token, project, att, monkeypatch,
                       [_write_tail("sum", "return input_0.sum()"), "Written."])
        card = _the_card(body)
        assert card["status"] == "applied"
        assert state["held"] is True

    def test_a_job_that_runs_outside_the_request_waits_for_anyone_but_its_asker(self, tmp_curio, monkeypatch):
        """The node Solve's job thread holds no request: its landing names
        its asker (``asker_id``), so the asker's own focus does not hold it,
        and another person's does."""
        from utk_curio.backend.app.agents.application.proposals import changes
        from utk_curio.backend.app.collaboration import room_state

        monkeypatch.setattr(room_state, "snapshot", lambda room: {"locks": {"sum": {"user_id": "7", "name": "Me"}}})
        monkeypatch.setattr(changes.agents_spec_reads, "_acting_user", lambda: None)
        assert changes.wait_for_people("p", ["sum"], "7") is None
        assert changes.wait_for_people("p", ["sum"], "8") == "Me"
