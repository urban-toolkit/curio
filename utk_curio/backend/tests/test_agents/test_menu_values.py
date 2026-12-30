"""An agent and a menu whose choices another node hands on
(``options.choicesFrom``).

Block's menu lists the sixty texts Blocks hands on. While Blocks shows them, up
to date, a text the list lacks is refused, with the first fifty it has; one it
has lands, shown or not. Before Blocks ran, and once something changed since,
nobody knows the list, so any text lands and the node's run judges it. An agent
that reads outputs sees the first texts and how many there are. The words of a
declaration are ``widget_grammar.parse_widgets``'s.

The sandbox is ``test_node_output_read.py``'s, whose reads answer the list here.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import (
    _ask,
    _by_id,
    _cards,
    _person_writes,
    _saved,
    _tail,
    _user_edits,
)
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _seed_builtin
from utk_curio.backend.tests.test_agents.test_node_output_read import _content, _play, _Reply, sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_picked_widget_values import _node, _refused
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _attach, _install, _tool_results

DFB = "agent.curio.dataflow-builder@1"
NB = "agent.curio.node-builder@1"
VIEW_ANALYST = "agent.curio.view-analyst@1"
CODE = "curio.builtin/python-computation"
BLOCKS = [f"block {n}" for n in range(60)]
MENU = {"name": "block", "type": "choice", "label": "Block", "default": "", "options": {"choicesFrom": "input_0"}}
EDGES = [{"id": "blocks-block", "source": "blocks", "target": "block", "targetHandle": "in"}]


def _nodes(makes=None) -> list:
    return [_node("blocks", CODE, "Blocks", makes or _content("blocks")),
            _node("block", CODE, "Block", "return [!! block !!]", MENU)]


@pytest.fixture()
def blocks(client, user_and_token, tmp_curio, sandbox, monkeypatch):  # noqa: F811 - the fixture above
    """alice's token and her dataflow, whose Blocks has not run."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    _seed_builtin(_user_dir_key(user))
    listed = {"dataType": "list", "data": [{"dataType": "str", "data": block} for block in BLOCKS]}
    monkeypatch.setattr(output_reads, "sandbox_request", lambda *_asked, **_more: _Reply(listed))
    created = client.post("/api/projects", headers=_auth(token), json={
        "name": "p", "outputs": [], "spec": {"dataflow": {"packages": [], "nodes": _nodes(), "edges": EDGES}},
    })
    assert created.status_code == 201, created.get_data(as_text=True)
    return token, created.get_json()["id"]


def test_a_text_the_list_lacks_is_refused_with_the_first_of_those_it_has(client, blocks, monkeypatch):
    token, project = blocks
    _play(client, token, project, "blocks")

    said = _refused(client, blocks, monkeypatch, NB, "node.settings.write", nodeId="block", widgets={"block": "Kessler"})

    listed = ", ".join(BLOCKS[:50])
    assert (f"params.widgets.block must be one of the texts Blocks hands on for Block: {listed} and 10 more; "
            'got "Kessler"') in said, said


@pytest.mark.parametrize("known, pick", [("up to date", "block 59"), ("not yet", "Kessler"), ("before a change", "Kessler")])
def test_a_text_of_the_list_lands_and_so_does_any_while_nobody_knows_the_list(client, blocks, monkeypatch, known, pick):
    token, project = blocks
    if known != "not yet":
        _play(client, token, project, "blocks")
    if known == "before a change":
        _user_edits(client, token, project, _nodes("return ['Kessler']"), EDGES)
    _install(client, token, project, NB)
    att = _attach(client, token, project, NB)

    body, calls = _ask(client, token, project, att, monkeypatch, [
        _tail("node.settings.write", nodeId="block", widgets={"block": pick}), "Changed it."])

    assert [card["lines"][-1] for card in _cards(body)] == [f"Block: {pick}"], calls[-1][-1]
    assert _by_id(_saved(client, token, project))["block"]["metadata"]["widgets"][0]["value"] == pick


def test_an_agent_that_reads_outputs_sees_the_first_texts_and_how_many_there_are(client, blocks, monkeypatch):
    token, project = blocks
    _play(client, token, project, "blocks")
    _install(client, token, project, VIEW_ANALYST)
    att = _attach(client, token, project, VIEW_ANALYST)

    _body, calls = _ask(client, token, project, att, monkeypatch, [
        _tail("node.output.read", nodeId="blocks"), "There are sixty."])

    [said] = _tool_results(calls[-1], "node.output.read")
    shown = json.dumps({"kind": "list", "texts": BLOCKS[:50], "count": 60})
    assert f'"output": {shown}' in said, said


def test_a_scenarios_copy_takes_another_pick_of_the_same_list(client, user_and_token, blocks, monkeypatch):
    """The copy's menu lists what the original's does: Blocks feeds both."""
    token, project = blocks
    now = {"id": "now", "name": "Now", "color": "#2563eb", "nodes": ["block"]}
    _person_writes(user_and_token[0], project, lambda flow: flow.update(scenarios=[now]))
    _install(client, token, project, DFB, NB)
    att = _attach(client, token, project, DFB)

    body, calls = _ask(client, token, project, att, monkeypatch, [
        _tail("scenario.duplicate", scenario="Now", name="Later", values={"block": {"block": "block 7"}}), "Copied it."])

    assert len(_cards(body)) == 1, _tool_results(calls[-1], "scenario.duplicate")
    flow = _saved(client, token, project)
    [copy] = [node for node in flow["nodes"] if node["id"] not in ("blocks", "block")]
    assert [(w["value"], w["options"]) for w in copy["metadata"]["widgets"]] == [("block 7", MENU["options"])]
    assert [(e["source"], e["targetHandle"]) for e in flow["edges"] if e["target"] == copy["id"]] == [("blocks", "in")]


def _declared(**options) -> tuple[list, list]:
    from utk_curio.backend.app.agents.domain import widget_grammar

    given = {**MENU, "type": options.pop("type", "choice"), "options": options}
    return widget_grammar.parse_widgets([given], "nodes[0].widgets")


def test_an_agent_declares_a_menu_by_its_input():
    widgets, problems = _declared(choicesFrom="input_0.blocks", display="radio")

    assert problems == []
    assert widgets == [{**MENU, "options": {"choicesFrom": "input_0.blocks", "display": "radio"}}]


@pytest.mark.parametrize("options, said", [
    ({"choicesFrom": 0}, "nodes[0].widgets[0].options.choicesFrom must be a text naming the input circle that holds the "
                         "list of texts, such as input_0, or a key of the dict on it, such as input_0.schemes"),
    ({"choicesFrom": "blocks"}, "nodes[0].widgets[0] ('block'): choicesFrom names an input circle, such as input_0, or a "
                                "key of the dict on it, such as input_0.schemes."),
    ({"choicesFrom": "input_0", "choices": ["block 1"]}, "nodes[0].widgets[0] ('block'): A choice widget gives its "
                                                         "choices, or the input they come from, not both."),
    ({"choicesFrom": "input_0", "type": "multi-select"}, "nodes[0].widgets[0] ('block'): Only a choice widget takes its "
                                                         "choices from an input."),
], ids=["no-text", "no-input", "both", "another-kind"])
def test_a_declaration_that_gives_a_menu_no_one_list_is_refused(options, said):
    assert _declared(**options) == ([], [said])


def test_a_menu_of_the_template_keeps_the_input_its_choices_come_from():
    from utk_curio.backend.app.agents.domain import widget_grammar

    template = [{**MENU, "value": "block 1"}]
    set_by_name = {"name": "block", "type": "choice", "value": "block 2"}
    widgets, problems = widget_grammar.parse_widgets([set_by_name], "w", template)
    assert problems == [] and (widgets[0]["options"], widgets[0]["value"]) == ({"choicesFrom": "input_0"}, "block 2")

    _widgets, problems = widget_grammar.parse_widgets([{**set_by_name, "options": {"choices": ["block 2"]}}], "w", template)
    assert len(problems) == 1 and "keeps its type and its choices, those input_0 holds" in problems[0], problems
