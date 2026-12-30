"""The names a dataflow's texts call tables by follow a connection that an
agent's change takes out (``proposals/followed_names.py``): a plan's, whose
writes take it out first and draw the plan's own after, and the Undo of a node
the agent added. Which name is whose is in ``test_projects/test_followed_names.py``.
"""
from __future__ import annotations

import copy
import json

import pytest

from utk_curio.backend.tests.test_agents.test_agent_changes import (
    CA,
    DFB,
    _ask,
    _attach,
    _by_id,
    _install,
    _person_writes,
    _plan_tail,
    _saved,
    _setup,
    _tail,
    _the_card,
    _undo,
)
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, hold_own_package
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play
from utk_curio.backend.tests.test_agents.test_selected_rows_below_several_inputs import POOL, _outputs
from utk_curio.backend.tests.test_agents.test_view_select import (  # noqa: F401 - flow, sandbox and script are fixtures
    AUTARK,
    CODE,
    _joins,
    flow,
    sandbox,
    script,
)

CHART = "curio.builtin/vis-vega"


def _draws(name: str) -> str:
    return f'{{"data": {{"name": "{name}"}}, "mark": "bar"}}'


def _nodes() -> list[dict]:
    """Two loaders and a chart of both, which draws the second."""
    return [
        {"id": "parks", "type": CA, "title": "Parks", "goal": "", "content": "return 1", "x": 0, "y": 0},
        {"id": "trees", "type": CA, "title": "Trees", "goal": "", "content": "return 2", "x": 0, "y": 300},
        {"id": "chart", "type": CHART, "title": "Trees by park", "goal": "", "content": _draws("input_1"), "x": 400, "y": 0},
    ]


def _edges() -> list[dict]:
    return [{"id": f"from-{source}", "source": source, "target": "chart", "sourceHandle": "out", "targetHandle": circle}
            for source, circle in (("parks", "in"), ("trees", "in_1"))]


def _drawn(client, token, project) -> tuple:
    """What the chart draws, and the circle each source feeds it on."""
    flow = _saved(client, token, project)
    return _by_id(flow)["chart"]["content"], {e["source"]: e["targetHandle"] for e in flow["edges"] if e["target"] == "chart"}


@pytest.fixture
def drawn(client, user_and_token, tmp_curio):
    user, token = user_and_token
    project, att = _setup(client, user, token, coord=DFB, nodes=_nodes(), edges=_edges())
    return user, token, project, att


def test_a_plan_that_takes_a_connection_out_leaves_the_chart_on_its_input_and_its_undo_brings_both_back(client, drawn, monkeypatch):
    _user, token, project, att = drawn
    body, _ = _ask(client, token, project, att, monkeypatch,
                   ["Here.\n" + _plan_tail({"goal": "trees alone", "removeEdges": ["from-parks"]})])

    card = _the_card(body)
    # The connection that stays keeps its circle; the chart counts one input.
    assert _drawn(client, token, project) == (_draws("input_0"), {"trees": "in_1"})

    undone = _undo(client, token, project, att, card["changeId"])
    assert undone.status_code == 200, undone.get_json()
    assert _drawn(client, token, project) == (_draws("input_1"), {"parks": "in", "trees": "in_1"})


def test_a_map_of_a_package_only_the_account_has_follows_a_plan_too(client, user_and_token, tmp_curio, monkeypatch):
    """Only the manifest in its store, as Save as package node writes it, says what its node is."""
    user, token = user_and_token
    hold_own_package(user)
    draws = '{"map": {"layerRefs": [{"dataRef": "%s"}]}}'
    nodes = [*_nodes()[:2], {**_nodes()[2], "type": OWN_AUTARK, "content": draws % "input_1"}]
    project, att = _setup(client, user, token, coord=DFB, nodes=nodes, edges=_edges())
    body, _ = _ask(client, token, project, att, monkeypatch,
                   ["Here.\n" + _plan_tail({"goal": "trees alone", "removeEdges": ["from-parks"]})])

    _the_card(body)
    assert _drawn(client, token, project) == (draws % "input_0", {"trees": "in_1"})


def test_a_plan_that_puts_a_node_in_anothers_place_leaves_every_name_as_it_was(client, drawn, monkeypatch):
    """Its first write takes the connection out, and its last draws the new one
    on the circle that one left."""
    user, token, project, att = drawn
    _person_writes(user, project, lambda now: _by_id(now)["chart"].update(content=_draws("input_0")))
    plan = {
        "goal": "clean the parks first",
        "nodes": [{"ref": "clean", "nodeType": CA, "title": "Clean", "intent": "drop what is no park"}],
        "edges": [{"from": "parks", "to": "clean"}, {"from": "clean", "to": "chart", "toHandle": "in"}],
        "removeEdges": ["from-parks"],
    }
    body, _ = _ask(client, token, project, att, monkeypatch, ["Here.\n" + _plan_tail(plan)])

    _the_card(body)
    draws, circles = _drawn(client, token, project)
    [clean] = [source for source in circles if source not in ("parks", "trees")]
    assert (draws, circles) == (_draws("input_0"), {clean: "in", "trees": "in_1"})


def test_the_undo_of_a_node_an_agent_added_leaves_the_others_on_their_inputs(client, drawn, monkeypatch):
    user, token, project, att = drawn
    body, _ = _ask(client, token, project, att, monkeypatch, [_tail("node.create", nodeType=CA, content="return 3"), "Added."])
    card, new_id = _the_card(body), body["changes"][0]["canvas"]["node"]["id"]

    def fed_first(now):
        """The person feeds the chart from it, in place of the parks."""
        now["edges"] = [{**_edges()[0], "id": "from-the-agents", "source": new_id}, _edges()[1]]

    _person_writes(user, project, fed_first)
    undone = _undo(client, token, project, att, card["changeId"])

    assert undone.status_code == 200, undone.get_json()
    assert _drawn(client, token, project) == (_draws("input_0"), {"trees": "in_1"})


def test_a_document_somebody_types_in_as_the_connection_goes_keeps_what_they_typed_and_follows_too(client, drawn):
    """A write keeps their text, which is not the one it read: the names in it
    follow in a write of its own."""
    from utk_curio.backend.app.agents.application.proposals.followed_names import Following
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token, project, _att = drawn
    key = _user_dir_key(user)
    # The doc open, as the tab that types holds it.
    with dataflow_docs._held(project, key):
        pass
    spec = dataflow_docs.live(key, project)
    names = Following(key, project, spec)
    spec["dataflow"]["edges"] = [edge for edge in spec["dataflow"]["edges"] if edge["id"] != "from-parks"]
    names.follow(spec["dataflow"])
    assert _by_id(spec["dataflow"])["chart"]["content"] == _draws("input_0")
    typed = _draws("input_1").replace("bar", "point")
    _person_writes(user, project, lambda now: _by_id(now)["chart"].update(content=typed))

    def write(now):
        return dataflow_docs.write(key, project, now, dataflow_docs.by_agent(None, key, "plan"))

    written = write(spec)
    assert written.refused == ("chart",)
    names.settle(written, write)

    assert _drawn(client, token, project) == (_draws("input_0").replace("bar", "point"), {"trees": "in_1"})


def test_connections_whose_names_cannot_follow_stay_where_they_were(client, drawn, monkeypatch, tmp_path):
    from utk_curio.backend.app.agents.application.errors import AgentServiceError
    from utk_curio.backend.app.agents.application.proposals.followed_names import Following
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.common import autk_data_compiler

    user, _token, project, _att = drawn
    monkeypatch.setattr(autk_data_compiler, "compiler_path", lambda root=None: tmp_path / "none.cjs")
    spec = dataflow_docs.live(_user_dir_key(user), project)
    names = Following(_user_dir_key(user), project, spec)
    now = copy.deepcopy(spec["dataflow"])
    now["edges"] = now["edges"][1:]

    with pytest.raises(AgentServiceError, match="The connections stay as they were") as refused:
        names.follow(now)
    assert refused.value.status == 503


GONE = "[!! input_? !!]"


def _ran_and_shown(client, flow, fed, called, *, between=()):  # noqa: F811
    """alice's dataflow with a map of *called*, below the nodes *fed*, which
    ran, and *between* them a Data Pool of them all."""
    outputs = _outputs()
    flow.sandbox["tables"] = {node_id: outputs[node_id] for node_id in fed}
    for node_id in fed:
        _joins(flow, node_id, CODE, node_id.title(), _content(node_id))
    for node_id in between:
        _joins(flow, node_id, POOL, "Pool", "", fed_by=fed)
    document = json.dumps({"map": {"layerRefs": [{"dataRef": name} for name in called]}})
    _joins(flow, "shown", AUTARK, "Shown", document, fed_by=between or fed)
    for node_id in fed:
        _play(client, flow.token, flow.pid, node_id)


def _names_shown(client, flow, called) -> dict:  # noqa: F811
    """What each name of *called* reads in that map now."""
    shown = json.loads(_by_id(_saved(client, flow.token, flow.pid))["shown"]["content"])
    return dict(zip(called, [ref["dataRef"] for ref in shown["map"]["layerRefs"]]))


def _program_takes_out(client, flow, source, by):  # noqa: F811
    """A program takes the connection of *source* out, or the node itself, whose connections go with it."""
    saved = _saved(client, flow.token, flow.pid)
    was, now = ({"edges": saved["edges"]}, {"edges": [edge for edge in saved["edges"] if edge["source"] != source]}) \
        if by == "its-connection" else ({"nodes": [_by_id(saved)[source]]}, {"nodes": []})
    answer = client.post(f"/api/projects/{flow.pid}/changes", headers=_auth(flow.token), json={"from": was, "to": now})
    assert answer.status_code == 200, answer.get_json()


#: Below a Data Pool of ``low``, of a tuple of two tables and of ``towers``,
#: what each name reads once an input went. The pool counts tables, and an
#: output of two is only a tuple to the server: once it goes, nobody can say how
#: far the next one moved.
ONCE_GONE = pytest.mark.parametrize("gone, called", [
    ("low", {"input_0": GONE, "input_1": "input_0", "input_2": "input_1", "input_3": "input_2"}),
    ("pair", {"input_0": "input_0", "input_1": GONE, "input_3": GONE}),
])


@ONCE_GONE
@pytest.mark.parametrize("by", ["its-connection", "its-node"])
def test_a_programs_removal_has_a_name_follow_by_the_type_each_output_ran_to(client, flow, gone, called, by):  # noqa: F811
    _ran_and_shown(client, flow, ("low", "pair", "towers"), called, between=("pool",))
    _program_takes_out(client, flow, gone, by)

    assert _names_shown(client, flow, called) == called


@ONCE_GONE
@pytest.mark.parametrize("by", ["its-connection", "its-node"])
def test_an_agents_removal_has_it_follow_alike(client, flow, monkeypatch, gone, called, by):  # noqa: F811
    _ran_and_shown(client, flow, ("low", "pair", "towers"), called, between=("pool",))
    _install(client, flow.token, flow.pid, DFB)
    att = _attach(client, flow.token, flow.pid, DFB)
    removes = {"removeEdges": [f"{gone}-pool"]} if by == "its-connection" else {"removeNodes": [gone]}
    _ask(client, flow.token, flow.pid, att, monkeypatch, ["Here.\n" + _plan_tail({"goal": "without it", **removes})])

    assert _names_shown(client, flow, called) == called


@pytest.mark.parametrize("by", ["its-connection", "its-node"])
def test_a_map_of_a_tuple_and_a_table_reads_no_table_of_the_tuple_in_the_others_place(client, flow, by):  # noqa: F811
    """The tuple is then its one input, whose second table answers to ``input_1``."""
    called = {"input_0": "input_0", "input_1": GONE}
    _ran_and_shown(client, flow, ("pair", "low"), called)
    _program_takes_out(client, flow, "low", by)

    assert _names_shown(client, flow, called) == called
