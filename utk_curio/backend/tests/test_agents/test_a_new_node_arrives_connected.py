"""``node.create``'s ``inputs``: a new node arrives connected to the nodes that feed it.

The node and its connections are one change: one write of the dataflow, one
card, whose line says what the node is connected to, and one Undo that takes
both away (``proposals/node_inputs.py``, ``apply.land_node``). The inputs are
judged by the plan's own checks, and a refusal names the input to change and
what to give instead, with nothing landed: a node the dataflow does not hold,
more than the template takes, a node that hands nothing on, and one that hands
on nothing the new node reads. The last two the canvas asks of a connection a
person draws, and a plan's data edges are now asked them too
(``plan_topology.data_edge_problems``). The code is held to the inputs it has.

On the templates Curio ships, whose ports say what each hands on and reads.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import (
    DFB,
    NB,
    _ask,
    _by_id,
    _plan_tail,
    _saved,
    _tail,
    _the_card,
    _undo,
)
from utk_curio.backend.tests.test_agents.test_routes_starter_templates import _enlist, _install_shipped
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _attach, _install, _tool_results

LOAD = "curio.builtin/data-loading"
PYTHON = "curio.builtin/python-computation"
SUMMARY = "curio.builtin/data-summary"
EXPORT = "curio.builtin/data-export"
JOIN = "curio.builtin/spatial-join"
CHART = "curio.builtin/vis-vega"
SHADOW = "curio.rasterization/rasterize-buildings"
CALCULATOR = "curio.rasterization/raster-calculator"

#: Two scenarios, each with a node of the same name.
SCENARIOS = [
    {"id": "s1", "name": "Existing", "color": "#1F77B4", "nodes": ["shade-a"], "context": [], "outcomes": []},
    {"id": "s2", "name": "Towers removed", "color": "#FF7F0E", "nodes": ["shade-b"], "context": [], "outcomes": []},
]


def _node(node_id: str, node_type: str, title: str, x: int, content: str = "return 1") -> dict:
    return {"id": node_id, "type": node_type, "title": title, "content": content, "x": x, "y": 0}


def _nodes() -> list[dict]:
    return [
        _node("parks", LOAD, "Parks", 0),
        _node("trees", LOAD, "Street trees", 700),
        _node("shade-a", SHADOW, "Shade", 1400),
        _node("shade-b", SHADOW, "Shade", 2100),
        _node("file", EXPORT, "Parks file", 2800),
    ]


def _setup(client, user, token, coord=NB, target=None):
    """A dataflow of two loaders, a raster in each of two scenarios and an
    export the first loader feeds, on Curio's own packages, with *coord*
    attached."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    created = client.post("/api/projects", headers=_auth(token), json={"name": "p", "outputs": [], "spec": {"dataflow": {
        "nodes": _nodes(), "packages": [], "scenarios": SCENARIOS,
        "edges": [{"id": "e1", "source": "parks", "target": "file", "sourceHandle": "out", "targetHandle": "in"}],
    }}})
    assert created.status_code == 201, created.get_data(as_text=True)
    project = created.get_json()["id"]
    _enlist(key, project, [_install_shipped(key, "curio.builtin@1"), _install_shipped(key, "curio.rasterization@1")])
    _install(client, token, project, *dict.fromkeys((coord, NB)))
    return project, _attach(client, token, project, coord, target=target)


def _create(client, user, token, monkeypatch, *replies, **params):
    """One node.create of *params* on that dataflow: the project, its
    attachment, the turn's answer and what the call was told."""
    project, att = _setup(client, user, token)
    body, calls = _ask(client, token, project, att, monkeypatch, [_tail("node.create", **params), *(replies or ["Done."])])
    return project, att, body, _tool_results(calls[-1], "node.create")


def _new_edges(flow: dict) -> list[tuple]:
    """The connections of *flow* but the one it started with, each as its ends and its circle."""
    return [(e["source"], e["target"], e["sourceHandle"], e["targetHandle"]) for e in flow["edges"] if e["id"] != "e1"]


class TestItLandsConnected:
    def test_the_node_and_its_connection_land_as_one_change(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, _att, body, [said] = _create(
            client, user, token, monkeypatch, nodeType=PYTHON, content="return input_0.head()", inputs=["parks"],
        )
        card = _the_card(body)
        flow = _saved(client, token, project)
        [new] = [n for n in flow["nodes"] if n["id"] not in {n["id"] for n in _nodes()}]
        assert _new_edges(flow) == [("parks", new["id"], "out", "in")]
        # One change, whose card says in a line what the node is connected to.
        assert (card["kind"], card["nodeId"]) == ("node", new["id"])
        assert card["connectedTo"] == "Connected to Parks"
        assert card["lines"][-1] == "Connected to Parks"
        # A canvas no doc binds gets the node with its connection, as one mutation.
        [landed] = body["changes"]
        assert landed["canvas"]["kind"] == "node-created" and landed["canvas"]["node"]["id"] == new["id"]
        assert [(e["source"], e["target"], e["targetHandle"]) for e in landed["canvas"]["edges"]] == [
            ("parks", new["id"], "in")]
        assert landed["canvas"]["edges"][0]["id"] in {e["id"] for e in flow["edges"]}
        assert [step["canvas"] for step in landed["steps"]] == [landed["canvas"]]
        # The model is told it is connected, and by what.
        assert said.startswith("[tool result] node.create: applied"), said
        assert "It is connected already" in said and "'Parks' feeds its input_0" in said, said
        assert "Nothing feeds" not in said, said

    def test_several_inputs_take_its_circles_in_their_order_and_are_told_apart(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The order of the ids is the order of the inputs, whatever the
        nodes' places; two nodes of one name are named with their scenarios."""
        user, token = user_and_token
        code = ('from scout_rasters.raster_algebra import raster_calculate\n\n'
                'return raster_calculate("subtract", [input_1, input_0], output_file=curio_output_file)')
        project, _att, body, [said] = _create(
            client, user, token, monkeypatch, nodeType=CALCULATOR, content=code, inputs=["shade-b", "shade-a"],
        )
        new = _the_card(body)["nodeId"]
        assert _new_edges(_saved(client, token, project)) == [
            ("shade-b", new, "out", "in"), ("shade-a", new, "out", "in_1")]
        assert _the_card(body)["connectedTo"] == (
            "Connected to Shade (Towers removed) on input_0 and Shade (Existing) on input_1")
        assert "'Shade (Towers removed)' feeds its input_0, 'Shade (Existing)' feeds its input_1" in said, said

    def test_one_undo_takes_the_node_and_its_connections_away(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, att, body, _said = _create(
            client, user, token, monkeypatch, nodeType=PYTHON, content="return input_0.merge(input_1)",
            inputs=["parks", "trees"],
        )
        card = _the_card(body)
        edges = [e["id"] for e in _saved(client, token, project)["edges"] if e["id"] != "e1"]
        assert len(edges) == 2
        undone = _undo(client, token, project, att, card["changeId"])
        assert undone.status_code == 200, undone.get_json()
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {n["id"] for n in _nodes()}
        assert [e["id"] for e in flow["edges"]] == ["e1"]
        assert undone.get_json()["canvas"] == [{
            "kind": "plan-removals", "planId": f"undo:{card['changeId']}", "removedNodeIds": [card["nodeId"]],
            "removedEdgeIds": edges,
        }]

    def test_the_agent_leaves_having_added_the_node_and_its_connections(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """What the room's Activity counts of the run."""
        from utk_curio.backend.app.collaboration import agent_peers

        noted: list = []
        note = agent_peers.Peer._note
        monkeypatch.setattr(agent_peers.Peer, "_note", lambda self, did: noted.extend(did) or note(self, did))
        user, token = user_and_token
        _create(client, user, token, monkeypatch, nodeType=PYTHON, content="return input_0", inputs=["parks"])
        assert [(verb, thing) for verb, thing, _id in noted] == [("added", "node"), ("added", "connection")]

    def test_a_node_made_without_inputs_lands_as_before_and_the_model_is_told_what_waits(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, _att, body, [said] = _create(
            client, user, token, monkeypatch, nodeType=PYTHON, content="return input_0.merge(input_1)  # not input_2",
        )
        card = _the_card(body)
        assert "connectedTo" not in card and "edges" not in body["changes"][0]["canvas"]
        assert _new_edges(_saved(client, token, project)) == []
        assert "Nothing feeds its input_0, input_1 yet" in said and "say in your reply which node" in said, said

    def test_a_node_that_needs_no_input_is_told_nothing_of_one(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        _project, _att, _body, [said] = _create(
            client, user, token, monkeypatch, nodeType=LOAD, content="data = curio_load_data([!! data !!])\nreturn data",
        )
        assert "is on the canvas" in said and "feeds" not in said, said

    @pytest.mark.parametrize("params", [
        {"content": "return [!! season !!]", "widgets": [
            {"name": "season", "type": "choice", "default": "summer", "options": {"choices": ["summer", "winter"]}}]},
        {"content": "import pandas as pd\nreturn pd.DataFrame({'year': [2020, 2030]})"},
    ], ids=["it-holds-a-setting", "it-makes-its-own-table"])
    def test_a_node_whose_code_reads_no_input_is_told_nothing_of_one(
        self, client, user_and_token, tmp_curio, monkeypatch, params,
    ):
        """Its template takes inputs, and needs one, but nothing its code
        does waits for it."""
        user, token = user_and_token
        assert _roster()[PYTHON]["inputs"][0]["min"] == 1
        _project, _att, _body, [said] = _create(client, user, token, monkeypatch, nodeType=PYTHON, **params)
        assert "is on the canvas" in said and "feeds" not in said, said

    @pytest.mark.parametrize("node_type,code,inputs,unfed", [
        (PYTHON, "return input_0 + input_2", ["parks"], ["input_2"]),
        (PYTHON, "return [!! input_0:roads !!]", [], ["input_0"]),
        (CHART, '{"data": {"name": "[!! inputs !!]"}}', [], ["input_0"]),
        (CHART, '{"data": {"name": "input_1"}}', ["parks"], ["input_1"]),
        (JOIN, "return spatial_join(input_0, input_1)", ["parks"], ["input_1"]),
        (LOAD, "return curio_load_data('x')", [], []),
        (PYTHON, "x = 'input_4'  # input_5\nreturn input_0", ["parks"], []),
        # Code that names no input reads none; a document that names none draws the first.
        (PYTHON, "return [!! season !!]", [], []),
        (PYTHON, "return 'input_0'  # input_1", [], []),
        (CHART, '{"mark": "bar"}', [], ["input_0"]),
        (CHART, '{"mark": "bar"}', ["parks"], []),
    ])
    def test_which_inputs_it_reads_that_nothing_feeds(self, node_type, code, inputs, unfed):
        from utk_curio.backend.app.agents.application.proposals import node_inputs

        assert node_inputs.circles_unfed(code, _roster()[node_type], inputs) == unfed


def _roster() -> dict:
    """The rows of the built-in and the Rasterization templates, as the
    packages layer gives them."""
    from utk_curio.backend.app.packages.application.agent_reads import _catalog_manifests
    from utk_curio.backend.app.packages.application.templates import _template_entry

    manifests = _catalog_manifests()
    return {
        row["id"]: row for name in ("curio.builtin@1", "curio.rasterization@1")
        for row in (_template_entry(manifests[name].package_id, t) for t in manifests[name].templates)
    }


class TestAnInputThatCannotFeedItIsRefused:
    """Each says what to give instead, and nothing lands."""

    def _refused(self, client, user, token, monkeypatch, **params) -> str:
        project, _att, body, [said] = _create(client, user, token, monkeypatch, "I could not add it.", **params)
        assert [p for p in body["content"] if p["type"] == "change"] == [], "a refused node landed"
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {n["id"] for n in _nodes()} and _new_edges(flow) == []
        assert said.startswith("[tool result] node.create: refused"), said
        assert "edges[" not in said and "the plan" not in said, f"a node.create is told of a plan's edges: {said}"
        return said

    def test_a_node_the_dataflow_does_not_hold(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=PYTHON, content="return input_1",
                             inputs=["parks", "Street trees"])
        assert "params.inputs[1] 'Street trees' is no node of this dataflow" in said, said
        assert "as dataflow.read lists it" in said and "inputs[0]" not in said, said

    def test_more_than_the_template_takes(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=SUMMARY, content="return input_0.describe()",
                             inputs=["parks", "trees"])
        assert "a Data Summary node takes at most 1 and you gave 2" in said, said
        assert "add a step that joins them" in said, said

    def test_a_template_that_takes_none(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType="curio.builtin/note", content="Trees",
                             inputs=["parks"])
        assert "a Note node takes no input: leave inputs out" in said, said

    def test_a_node_that_hands_nothing_on(self, client, user_and_token, tmp_curio, monkeypatch):
        """An export writes a file and hands nothing on: the canvas draws no
        connection out of it either."""
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=PYTHON, content="return input_0", inputs=["file"])
        assert "params.inputs[0]: 'Parks file' hands nothing on, so it feeds no node" in said, said
        assert "such as the one that feeds 'Parks file'" in said, said

    def test_a_node_that_hands_on_nothing_it_reads(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=JOIN, inputs=["parks", "shade-a"])
        assert "params.inputs[1]: 'Shade (Existing)' hands on RASTER, and a Spatial Join node reads" in said, said
        assert "GEODATAFRAME" in said, said

    @pytest.mark.parametrize("inputs", ["parks", ["parks", 3], [""], {"input_0": "parks"}])
    def test_what_is_no_list_of_ids(self, client, user_and_token, tmp_curio, monkeypatch, inputs):
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=PYTHON, content="return input_0", inputs=inputs)
        assert 'params.inputs must list the ids of the nodes that feed the new one' in said, said

    def test_a_chip_of_an_input_nothing_feeds(self, client, user_and_token, tmp_curio, monkeypatch):
        """With its inputs given, the code is held to them, as a wired node's
        is: its run would refuse the chip."""
        user, token = user_and_token
        said = self._refused(client, user, token, monkeypatch, nodeType=PYTHON, inputs=["parks"],
                             content="return [!! input_0 !!].merge([!! input_1 !!])")
        assert "input_1 has no edge" in said and "input_0 has no edge" not in said, said
        assert 'which the nodes in "inputs" feed in their order' in said, said

    def test_a_node_removed_as_it_was_dragged_in(self, client, user_and_token, tmp_curio, monkeypatch):
        """The node that feeds it goes while the agent drags the new one in:
        nothing lands, and the model is told to read the dataflow again."""
        from utk_curio.backend.app.agents.application import in_the_room

        user, token = user_and_token
        drag = in_the_room.drag_in

        def removed_meanwhile(*args):
            _person_removes(user, "parks")
            return drag(*args)

        monkeypatch.setattr(in_the_room, "drag_in", removed_meanwhile)
        project, _att, body, [said] = _create(client, user, token, monkeypatch, "It went.", nodeType=PYTHON,
                                              content="return input_0", inputs=["parks"])
        assert [p for p in body["content"] if p["type"] == "change"] == []
        assert "node 'parks' was removed while you worked, so nothing changed" in said, said
        flow = _saved(client, token, project)
        assert set(_by_id(flow)) == {n["id"] for n in _nodes()} - {"parks"} and flow["edges"] == []


def _person_removes(user, node_id: str) -> None:
    """A person deletes *node_id* in the one dataflow of *user*, with its connections."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _user_dir_key

    [project] = [row.id for row in Project.query.filter_by(user_id=user.id)]
    key = _user_dir_key(user)
    spec = dataflow_docs.live(key, project)
    flow = spec["dataflow"]
    flow["nodes"] = [n for n in flow["nodes"] if n["id"] != node_id]
    flow["edges"] = [e for e in flow["edges"] if node_id not in (e["source"], e["target"])]
    dataflow_docs.write(key, project, spec, dataflow_docs.by_curio(key, "test"))


def test_a_connection_lost_just_before_the_write_is_claimed_nowhere(client, user_and_token, tmp_curio, monkeypatch):
    """One of two nodes goes after the last check: the node lands with the
    connection that is left, and the card, the canvas, the change and the
    model's answer name that one alone."""
    from utk_curio.backend.app.collaboration import agent_peers

    user, token = user_and_token
    gone = agent_peers.gone

    def checked_then_removed(user_key, project_id, targets):
        answer = gone(user_key, project_id, targets)
        if targets:
            _person_removes(user, "trees")
        return answer

    monkeypatch.setattr(agent_peers, "gone", checked_then_removed)
    project, _att, body, [said] = _create(client, user, token, monkeypatch, nodeType=PYTHON,
                                          content="return input_0.merge(input_1)", inputs=["parks", "trees"])
    monkeypatch.setattr(agent_peers, "gone", gone)
    card = _the_card(body)
    assert _new_edges(_saved(client, token, project)) == [("parks", card["nodeId"], "out", "in")]
    assert card["connectedTo"] == "Connected to Parks"
    assert [e["source"] for e in body["changes"][0]["canvas"]["edges"]] == ["parks"]
    assert "'Parks' feeds its input_0" in said and "'Street trees' was removed as the node landed" in said, said
    assert "'Street trees' feeds" not in said, said


class TestAChartArrivesConnected:
    def test_its_scenario_chips_read_the_boxes_that_feed_it(self, client, user_and_token, tmp_curio, monkeypatch):
        """Its document is checked in the dataflow it lands in, with what
        feeds it, as a wired chart's is."""
        from utk_curio.backend.app.agents.application.turns import grounding

        seen: list = []
        check = grounding._proposed_document

        def reading(*args, **kwargs):
            seen.append(check(*args, **kwargs))
            return seen[-1]

        monkeypatch.setattr(grounding, "_proposed_document", reading)
        user, token = user_and_token
        spec = json.dumps({
            "$schema": "https://vega.github.io/schema/vega-lite/v6.json", "data": {"name": "[!! inputs !!]"},
            "mark": "bar", "encoding": {
                "x": {"field": "scenario_name", "type": "nominal", "sort": "ORDER"},
                "y": {"field": "count", "type": "quantitative"}},
        }).replace('"ORDER"', "[!! scenario order !!]")
        project, att = _setup(client, user, token)
        body, _calls = _ask(client, token, project, att, monkeypatch, [
            _tail("node.create", nodeType=CHART, content=spec, inputs=["parks", "trees"]), "Done."])
        assert _the_card(body)["connectedTo"] == "Connected to Parks on input_0 and Street trees on input_1"
        assert seen and json.loads(seen[-1])["encoding"]["x"]["sort"] == ["Parks", "Street trees"], seen


class TestAPlansDataEdgesCarrySomething:
    """The canvas's rule on a plan's own data edges, in the plan's words."""

    def _plan(self, client, user, token, monkeypatch, edges, node_type=PYTHON, drawn=(), **more) -> tuple:
        """A plan of one node and *edges*, and what *more* it holds, on that
        dataflow once a person drew *drawn*, connections between nodes of
        theirs or the dataflow's."""
        project, att = _setup(client, user, token, coord=DFB)
        if drawn:
            _person_draws(user, project, drawn)
        plan = {"goal": "count the parks", "edges": edges, **more,
                "nodes": [{"ref": "a", "nodeType": node_type, "title": "Count", "intent": "count them"}]}
        body, calls = _ask(client, token, project, att, monkeypatch, [_plan_tail(plan), "I could not."])
        return project, body, "\n".join(m["content"] for m in calls[-1] if m["role"] == "user")

    def test_an_edge_out_of_a_node_that_hands_nothing_on_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        project, body, told = self._plan(client, user, token, monkeypatch, [{"from": "file", "to": "a"}])
        assert [p for p in body["content"] if p["type"] == "change"] == []
        assert "the plan draws data connections that would carry nothing" in told, told[-900:]
        assert "edges[0] 'Parks file' → 'Count': 'Parks file' hands nothing on" in told, told[-900:]
        assert set(_by_id(_saved(client, token, project))) == {n["id"] for n in _nodes()}

    def test_an_edge_that_hands_on_nothing_its_target_reads_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        user, token = user_and_token
        _project, body, told = self._plan(client, user, token, monkeypatch, [{"from": "shade-a", "to": "a"}],
                                          node_type=JOIN)
        assert [p for p in body["content"] if p["type"] == "change"] == []
        assert "'Shade (Existing)' hands on RASTER, and 'Count' reads" in told, told[-900:]

    def test_an_edge_the_canvas_would_draw_lands(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        project, body, _told = self._plan(client, user, token, monkeypatch, [{"from": "shade-a", "to": "a"}])
        assert _the_card(body)["kind"] == "plan"
        assert [edge[0] for edge in _new_edges(_saved(client, token, project))] == ["shade-a"]

    @pytest.mark.parametrize("drawn, again", [
        ([("summary", "bars")], ("summary", "bars")),
        ([], ("parks", "file")),
        ([("one", "two"), ("two", "one")], ("one", "two")),
    ], ids=["one-the-canvas-would-not-draw", "one-into-a-node-of-one-input", "one-of-a-cycle-a-person-drew"])
    def test_a_connection_the_dataflow_holds_already_is_not_judged(
        self, client, user_and_token, tmp_curio, monkeypatch, drawn, again,
    ):
        """The plan draws nothing for it, so what it names lands, and the
        connection stays the one it was."""
        user, token = user_and_token
        project, body, told = self._plan(
            client, user, token, monkeypatch, [{"from": again[0], "to": again[1]}, {"from": "trees", "to": "a"}], drawn=drawn)
        assert [p["kind"] for p in body["content"] if p["type"] == "change"] == ["plan"], told[-900:]
        new = [(source, target) for source, target, *_handles in _new_edges(_saved(client, token, project))]
        assert new[:len(drawn)] == drawn and [source for source, _target in new[len(drawn):]] == ["trees"]

    def test_one_the_plan_removes_and_draws_again_is_judged(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        _project, body, told = self._plan(client, user, token, monkeypatch, [{"from": "summary", "to": "bars"}],
                                          drawn=[("summary", "bars")], removeEdges=["summary-bars"])
        assert [p for p in body["content"] if p["type"] == "change"] == []
        assert "edges[0] 'Summary' → 'Bars': 'Summary' hands on JSON, and 'Bars' reads" in told, told[-900:]


def _person_draws(user, project: str, pairs) -> None:
    """A person adds a summary, a chart and two code nodes to *project*, and
    draws a connection between the two nodes of each of *pairs*."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    key = _user_dir_key(user)
    spec = dataflow_docs.live(key, project)
    spec["dataflow"]["nodes"] += [_node("summary", SUMMARY, "Summary", 3500), _node("bars", CHART, "Bars", 4200, "{}"),
                                  _node("one", PYTHON, "One", 4900), _node("two", PYTHON, "Two", 5600)]
    spec["dataflow"]["edges"] += [{"id": f"{source}-{target}", "source": source, "target": target, "sourceHandle": "out",
                                   "targetHandle": "in"} for source, target in pairs]
    dataflow_docs.write(key, project, spec, dataflow_docs.person(key, "edit"))


def test_no_connection_curio_ships_would_be_refused():
    """The rule refuses none of the data connections of the shipped
    dataflows: each hands on something its target reads."""
    from pathlib import Path

    from utk_curio.backend.app.agents.domain import plan_topology
    from utk_curio.backend.app.packages.application.agent_reads import _catalog_manifests
    from utk_curio.backend.app.packages.application.templates import _template_entry

    roster = {row["id"]: row for manifest in _catalog_manifests().values()
              for row in (_template_entry(manifest.package_id, t) for t in manifest.templates)}
    judged, refused = 0, []
    for path in sorted((Path(__file__).resolve().parents[4] / "docs" / "examples").rglob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        flow = raw.get("dataflow") if isinstance(raw, dict) else None
        if not isinstance(flow, dict) or not isinstance(flow.get("nodes"), list):
            continue
        types = {n["id"]: n.get("type") for n in flow["nodes"]}
        plan = {"edges": [{"from": e["source"], "to": e["target"]} for e in flow.get("edges") or []
                          if not plan_topology.is_interaction_edge(e)]}
        judged += len(plan["edges"])
        refused += [(path.name, p["source"], p["target"]) for p in plan_topology.data_edge_problems(plan, types.get, roster)]
    assert judged > 300, f"only {judged} connections read; this test would mean nothing"
    assert not refused, refused
