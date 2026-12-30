"""An agent gives no value to a dataset widget an input picks.

Such a widget (``options.pickedBy``) takes its dataset from that input, and a
run reads no other value, so a value an agent set there changed nothing. It is
refused wherever an agent gives one, by one rule
(``widget_grammar.picked_problem``): a change of a node's settings and a
scenario's copy name the node on that input and its widgets, which are what to
change; a node a plan or a node.create adds, and the code of a content run,
declare the widget with no value of its own. An empty value sets nothing, so
the call that gives one lands with its others.

The dataflow is the flood example's: two depth loaders read their period from
one node's widget. New names are imported inside each test, so the module
imports on a checkout without them.
"""
from __future__ import annotations

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import _ask, _by_id, _cards, _saved, _tail
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _seed_builtin
from utk_curio.backend.tests.test_agents.test_source_grounding_routes import _attach, _install, _tool_results

NB = "agent.curio.node-builder@1"
DFB = "agent.curio.dataflow-builder@1"
CA = "curio.builtin/python-computation"
DL = "curio.builtin/data-loading"
LATER = "data.test.depth-2050"
CHOICES = {"2020 - 2050": "data.test.depth-2020", "2050 - 2080": LATER}
TIMELINE = {"name": "timeline", "type": "choice", "label": "Projection period", "default": "2020 - 2050",
            "options": {"choices": list(CHOICES)}}
#: A widget of a loader's own beside the Data an input picks.
YEAR = {"name": "year", "type": "number", "label": "Year", "default": 2020}
LOADS = "return curio_load_data([!! data !!])"


def _picked(by: str, **more) -> dict:
    """A Data widget the input *by* picks among the periods' depths."""
    return {"name": "data", "type": "dataset", "label": "Data", "default": "",
            "options": {"pickedBy": by, "choices": dict(CHOICES)}, **more}


def _node(node_id: str, node_type: str, title: str, content: str, *widgets) -> dict:
    return {"id": node_id, "type": node_type, "title": title, "content": content, "x": 0, "y": 0,
            "metadata": {"widgets": list(widgets)}}


@pytest.fixture()
def flood(client, user_and_token, tmp_curio):
    """The depth loaders, and what picks each one's dataset: a node with a
    widget, a node with none, nothing, and an input whose connection was
    deleted."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    _seed_builtin(_user_dir_key(user))
    created = client.post("/api/projects", headers=_auth(token), json={"name": "Flood", "outputs": [], "spec": {
        "dataflow": {
            "packages": [],
            "nodes": [
                _node("period", CA, "Projection period", "return [!! timeline !!]", TIMELINE),
                _node("report", CA, "Period of the report", "return '2020 - 2050'"),
                _node("with", DL, "Depth with NbS", LOADS, _picked("input_1")),
                _node("reported", DL, "Reported depth", LOADS, _picked("input_0")),
                _node("alone", DL, "Depth alone", LOADS, _picked("input_0"), YEAR),
                _node("left", DL, "Depth left", LOADS, _picked("input_?")),
            ],
            "edges": [
                {"id": "period-with", "source": "period", "target": "with", "targetHandle": "in_1"},
                {"id": "report-reported", "source": "report", "target": "reported", "targetHandle": "in"},
            ],
            "scenarios": [{"id": "nbs", "name": "NbS", "color": "#2563eb", "nodes": ["with"]}],
        },
    }})
    assert created.status_code == 201, created.get_data(as_text=True)
    return token, created.get_json()["id"]


def _refused(client, flood, monkeypatch, coord, tool: str, **params) -> str:
    """What the model is told of a call of *tool* with *params* that changes
    nothing: no change lands, and the dataflow is as it was."""
    token, project = flood
    _install(client, token, project, *dict.fromkeys((coord, NB)))
    att = _attach(client, token, project, coord)
    before = _saved(client, token, project)
    body, calls = _ask(client, token, project, att, monkeypatch, [_tail(tool, **params), "I could not."])
    assert _cards(body) == [], f"a value no run reads landed: {_cards(body)}"
    after = _saved(client, token, project)
    assert (after["nodes"], after.get("scenarios")) == (before["nodes"], before.get("scenarios"))
    [said] = _tool_results(calls[-1], tool)
    assert said.startswith(f"[tool result] {tool}: refused"), said
    return said


#: Each loader, with what the refusal of a value for its Data says.
SAID = {
    "with": "Data of Depth with NbS is picked by input_1, from Projection period: change Projection period (timeline) "
            "there instead (node period)",
    "reported": "Data of Reported depth is picked by input_0, from Period of the report: change what that node "
                "returns instead (node report)",
    "alone": "Data of Depth alone is picked by input_0, and no node is connected to that input: connect one that "
             "returns one of its choices there: 2020 - 2050, 2050 - 2080",
    # Nobody can connect a node to an input the canvas closed the circles over.
    "left": "Data of Depth left is picked by input_?, an input whose connection was deleted, and a run reads no other "
            "value: leave this one out, and tell the user that no input picks Data any more",
}


@pytest.mark.parametrize("loader", list(SAID))
def test_a_value_for_a_widget_an_input_picks_is_refused_naming_what_to_change(client, flood, monkeypatch, loader):
    said = _refused(client, flood, monkeypatch, NB, "node.settings.write", nodeId=loader, widgets={"data": LATER})
    assert f"params.widgets.data: {SAID[loader]}" in said, said


def test_the_widget_of_the_node_on_that_input_takes_the_value(client, flood, monkeypatch):
    token, project = flood
    _install(client, token, project, NB)
    att = _attach(client, token, project, NB)
    body, calls = _ask(client, token, project, att, monkeypatch, [
        _tail("node.settings.write", nodeId="period", widgets={"timeline": "2050 - 2080"}), "Changed it."])
    assert [card["lines"][-1] for card in _cards(body)] == ["Projection period: 2050 - 2080"], calls[-1][-1]
    nodes = _by_id(_saved(client, token, project))
    assert nodes["period"]["metadata"]["widgets"][0]["value"] == "2050 - 2080"


def test_an_empty_value_for_it_sets_nothing_and_the_calls_other_values_land(client, flood, monkeypatch):
    token, project = flood
    _install(client, token, project, NB)
    att = _attach(client, token, project, NB)
    body, calls = _ask(client, token, project, att, monkeypatch, [
        _tail("node.settings.write", nodeId="alone", widgets={"data": "", "year": 2050}), "Changed it."])
    assert [card["status"] for card in _cards(body)] == ["applied"], calls[-1][-1]
    values = {widget["name"]: widget.get("value")
              for widget in _by_id(_saved(client, token, project))["alone"]["metadata"]["widgets"]}
    assert values["year"] == 2050 and not values["data"], values


def test_a_scenarios_copy_takes_no_value_for_a_widget_an_input_picks(client, flood, monkeypatch):
    said = _refused(client, flood, monkeypatch, DFB, "scenario.duplicate", scenario="nbs",
                    values={"with": {"data": LATER}})
    assert f"params.values.with.data: {SAID['with']}" in said, said


def test_a_created_node_takes_no_value_for_a_widget_an_input_picks(client, flood, monkeypatch):
    said = _refused(client, flood, monkeypatch, NB, "node.create", nodeType=DL, title="Later depth",
                    content="period = [!! input_0 !!]\n" + LOADS, widgets=[_picked("input_0", value=LATER)])
    assert "params.widgets[0].value: Data is picked by input_0, and a run reads no other value: leave this one out" in (
        said), said


def _grammar():
    from utk_curio.backend.app.agents.domain import widget_grammar

    return widget_grammar


#: The template of a loading node declares its Data with no input to pick it.
TEMPLATES_DATA = [{"name": "data", "type": "dataset", "label": "Data", "default": ""}]
LEFT_OUT = "Data is picked by input_0, and a run reads no other value: leave this one out, and set what the node on " \
           "that input returns"


@pytest.mark.parametrize("declared", [[], TEMPLATES_DATA], ids=["a-widget-of-its-own", "over-its-templates"])
@pytest.mark.parametrize("key", ["value", "default"])
def test_a_widget_an_input_picks_is_declared_with_no_value(declared, key):
    given = _picked("input_0", **{key: LATER})
    assert _grammar().parse_widgets([given], "nodes[0].widgets", declared) == ([], [f"nodes[0].widgets[0].{key}: {LEFT_OUT}"])
    # Declared with none, as a plan and a node.create may, it stands.
    widgets, problems = _grammar().parse_widgets([_picked("input_0")], "nodes[0].widgets", declared)
    assert problems == [] and widgets[0]["options"]["pickedBy"] == "input_0"


@pytest.mark.parametrize("value, problem", [("", None), (LATER, f"v: {LEFT_OUT}"), (None, f"v: {LEFT_OUT}")],
                         ids=["empty", "a-dataset", "null"])
def test_the_empty_value_alone_is_none_at_all(value, problem):
    assert _grammar().value_problem(_picked("input_0"), value, "v") == problem


def test_code_a_content_run_writes_declares_no_value_for_a_widget_an_input_picks():
    entry = {"id": DL, "label": "Data Loading", "hasWidgets": True, "contentKind": "code"}
    given = _picked("input_0", name="depth", label="Depth", value=LATER)
    widgets, problems = _grammar().content_widgets(entry, [given], [], TEMPLATES_DATA)
    assert (widgets, problems) == ([], [f"widgets[0].value: {LEFT_OUT.replace('Data', 'Depth', 1)}"])


def test_a_planned_duplicate_takes_no_value_for_a_widget_an_input_picks():
    from utk_curio.backend.app.agents.application.proposals import plan_scenarios

    plan = {"nodes": [{"ref": "depth", "widgets": [_picked("input_0")]}, {"ref": "later", "copyOf": "depth"}],
            "scenarios": [{"name": "Later", "values": {"later": {"data": LATER}}}]}
    assert plan_scenarios._duplicate_value_errors(plan, lambda _ref: []) == [f"scenarios[0].values.later.data: {LEFT_OUT}"]
