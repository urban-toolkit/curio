"""``view.select`` with ``problems``: the Network Fixer selects the lines in the
problems of a network by the kinds of problem, and writes no id.

A check of a large network finds thousands of lines, more than a model can
write in a call, and more than an answer of the check lists. So the selection
names the kinds and Curio finds the lines again: those the check counts, on the
same results, with the edits the Map Editor holds now. alice's dataflow is the
one of ``test_network_check.py``, whose first problem is the end of ``s1``,
1.8 m short of ``s2``. The selection lands in the map that draws the lines, by
the field that map selects by, whether the call names the map or the Map
Editor that feeds it, and its card says how many lines, of which problems.

Refused, a call changes nothing and says why. Only an agent that holds the
check selects so. What a check finds is ``sandbox/tests/test_networks.py``'s,
and what a selection does once it landed is ``test_view_select.py``'s.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_agents._map_networks import editor_code
from utk_curio.backend.tests.test_agents.test_network_check import (  # noqa: F401 - flow, sandbox and script are fixtures
    ALICE_KEY,
    STREETS,
    WALKS,
    _answer,
    _attached,
    _checked,
    _join,
    _message,
    _played,
    _shape,
    _turn,
    _two_networks,
    _walks,
    flow,
    sandbox,
    script,
)
from utk_curio.backend.tests.test_agents.test_node_output_read import _record_as_saved
from utk_curio.backend.tests.test_agents.test_view_select import _card, _held, _refused, _said

#: The problem of STREETS and a part of one line far from them: ``s1`` and ``s2``, and ``s4``.
TWO_KINDS = [*STREETS, [(500, 500), (560, 500)]]
CARD = (Path(__file__).resolve().parents[3]
        / "frontend/urban-workflows/src/components/agents/content/AgentNetworkCheckCard.tsx")


def _select(client, flow, script, attached, who="alice", **params) -> dict:  # noqa: F811 - a fixture's name
    """A turn whose model makes one call of view.select with *params*."""
    return _turn(client, flow, script, attached, ("view.select", params), "Done.", who=who)


def _picked(source="last", field="segment_id", **said) -> str:
    """The first line of a card: how many lines, of which problems."""
    where = _message("view-select.source-last") if source == "last" else _message("view-select.source-saved")
    return _message("view-select.picked-problems", source=where, field=field, **said)


# ── which lines ──────────────────────────────────────────────────────────────

def test_the_lines_in_problems_are_selected_with_no_id_in_the_call(app, client, flow, script):  # noqa: F811
    """Those the check counts, read once more on the same result. The card,
    which everyone in the dataflow reads, says how many of which kind."""
    from utk_curio.backend.app.projects import output_reads

    mine = _played(client, flow, _walks(TWO_KINDS))
    checked = _checked(app, flow, {"nodeId": "map"})[1]
    attached = _attached(client, flow)

    card = _card(_select(client, flow, script, attached, nodeId="map", problems={}))

    assert {key: card[key] for key in ("kind", "tool", "nodeId", "view", "field", "count", "source", "status", "summary")} == {
        "kind": "selection", "tool": "view.select", "nodeId": "map", "view": "*", "field": "segment_id", "count": 3,
        "source": "last", "status": "applied", "summary": _message("view-select.summary", count="3", view="Walks map")}
    assert card["lines"] == [
        _picked(count="3", tolerance=3, values='"s1", "s2", "s4"',
                counts="ends that stop short: 1, parts cut off from the rest: 1"),
        _message("view-select.shown-all", name="Alice", count="3"),
        _message("view-select.tags-stay", name="Alice"),
    ]
    assert _said(script).startswith("[tool result] view.select: applied"), _said(script)
    entry = _held(flow, "map")["*"]
    assert (entry["field"], entry["layer"], entry["values"]) == ("segment_id", "input_0", ["s1", "s2", "s4"])
    assert (checked["linesInProblems"], entry["agent"]) == (3, "Network Fixer")
    reader = output_reads.reader_account(flow.alice, flow.pid)
    assert [(asked["names"], asked["account"]) for asked in flow.sandbox["asked"]] == [([mine], reader)] * 2
    assert flow.sandbox["asked"][1]["network"]["problems"] == {}


def test_the_kinds_and_the_tolerance_pick_the_problems(client, flow, script):  # noqa: F811
    _played(client, flow, _walks(TWO_KINDS))
    attached = _attached(client, flow)
    parts = "parts cut off from the rest: 1"

    for problems, lines, tolerance, counts in (
        ({"kinds": ["end"]}, ["s1", "s2"], 3, "ends that stop short: 1"),
        ({"kinds": ["part", "crossing"]}, ["s4"], 3, parts),
        ({"tolerance": 1}, ["s4"], 1, parts),
        ({"tolerance": 2.5, "key": "segment_id"}, ["s1", "s2", "s4"], 2.5, f"ends that stop short: 1, {parts}"),
    ):
        card = _card(_select(client, flow, script, attached, nodeId="map", problems=problems))
        assert _held(flow, "map")["*"]["values"] == lines
        assert card["lines"][0] == _picked(count=str(len(lines)), tolerance=tolerance, counts=counts,
                                           values=", ".join(f'"{line}"' for line in lines))


def test_every_line_is_selected_past_those_an_answer_of_the_check_lists(app, client, flow, script):  # noqa: F811
    teeth = [[(at * 10, 0), (at * 10, 50)] for at in range(150)]
    _played(client, flow, _walks([*teeth, [(0, 52), (1500, 52)]]))
    answer, checked = _checked(app, flow, {"nodeId": "map"})
    assert (len(answer["problems"]), answer["next"], checked["linesInProblems"]) == (100, 101, 151)

    _card(_select(client, flow, script, _attached(client, flow), nodeId="map", problems={}))

    assert _held(flow, "map")["*"]["values"] == [f"s{at}" for at in range(151)]


def test_the_lines_are_those_the_map_editor_leaves_before_any_run(client, flow, script):  # noqa: F811
    """alice drew ``s1`` on to ``s2`` and a line that ends short of it, and ran
    nothing since."""
    _played(client, flow)
    attached = _attached(client, flow)
    joined = {"op": "geometry", "ids": ["s1"], "geometry": _shape([(100, 0), (100, 100)]), "crs": "EPSG:4326"}
    drawn = {"op": "add", "id": "new-1", "geometry": _shape([(200, 0), (150, 98)]), "values": {}, "crs": "EPSG:4326"}
    _join(flow, content={"edits": editor_code(joined, drawn, key="segment_id")})

    _card(_select(client, flow, script, attached, nodeId="map", problems={"kinds": ["end"]}))

    assert _held(flow, "map")["*"]["values"] == ["s2", "new-1"]


def test_the_same_call_after_a_fix_selects_what_is_left(client, flow, script):  # noqa: F811
    """In one turn, as the skill says: check, select, mend, then check and
    select again. The second selection takes the place of the first."""
    _played(client, flow, _walks(TWO_KINDS))
    attached = _attached(client, flow)
    select = ("view.select", {"nodeId": "map", "problems": {"tolerance": 3}})
    snap = ("network.fix", {"nodeId": "map", "fixes": [{"fix": "snap", "line": "s1", "to": "s2"}]})

    body = _turn(client, flow, script, attached, select, snap, select, "One part is left.")

    changes = [part for part in body["content"] if part["type"] == "change"]
    assert [(change["tool"], change["status"]) for change in changes] == [
        ("view.select", "applied"), ("network.fix", "applied"), ("view.select", "applied")]
    assert [change["count"] for change in changes if change["tool"] == "view.select"] == [3, 1]
    assert _held(flow, "map")["*"]["values"] == ["s4"]


# ── which map, by which field ────────────────────────────────────────────────

def test_a_map_editor_a_call_names_gives_the_map_that_shows_its_lines(client, flow, script):  # noqa: F811
    """As a check of it does. A map that no Map Editor feeds is selected in on
    its own input."""
    _played(client, flow)
    attached = _attached(client, flow)

    for named, drawn in (("edits", "map"), ("plain", "plain")):
        card = _card(_select(client, flow, script, attached, nodeId=named, problems={}))
        assert (card["nodeId"], _held(flow, drawn)["*"]["values"]) == (drawn, ["s1", "s2"])
    assert _held(flow, "edits") == {}


@pytest.mark.parametrize("edited, named", [
    ((0, 1), {"nodeId": "both", "view": "right"}), ((), {"nodeId": "both", "view": "right"}),
    ((0, 1), {"nodeId": "both", "layer": "Second walks"}), ((0, 1), {"nodeId": "edits1"}),
], ids=["by-its-view", "by-its-view-with-no-map-editor", "by-its-layer", "by-its-map-editor"])
def test_of_two_networks_the_call_names_one(client, flow, script, edited, named):  # noqa: F811
    _two_networks(client, flow, edited=edited)

    card = _card(_select(client, flow, script, _attached(client, flow), **named, problems={}))

    assert (card["nodeId"], card["view"], card["summary"]) == (
        "both", "right", _message("view-select.summary", count="2", view="Both networks (right)"))
    [(view, entry)] = _held(flow, "both").items()
    assert (view, entry["layer"], entry["values"]) == ("right", "input_1", ["s1", "s2"])


@pytest.mark.parametrize("edited, named, message_id, says, reads", [
    ((0, 1), {}, "network.which-editor", {"editors": "Edits 0 (edits0), Edits 1 (edits1)"}, 0),
    ((), {}, "network.which-layer", {"layers": "'First walks', 'Second walks'"}, 1),
    ((0, 1), {"view": "middle"}, "view-select.which-view", {"views": "'left', 'right'"}, 0),
], ids=["two-map-editors", "no-map-editor", "a-view-that-is-not-there"])
def test_a_call_that_may_mean_either_of_two_networks_selects_in_neither(
    client, flow, script, edited, named, message_id, says, reads,  # noqa: F811
):
    """With no Map Editor, the read of the map's own input tells its two layers apart."""
    _two_networks(client, flow, edited=edited)

    said = _refused(_select(client, flow, script, _attached(client, flow), nodeId="both", **named, problems={}), script)

    assert _message(message_id, node="Both networks", **says) in said
    assert (_held(flow, "both"), len(flow.sandbox["asked"])) == ({}, reads)


def test_two_cities_with_a_layer_of_one_name_are_each_selected_in_their_own_map(
    app, client, flow, script, monkeypatch,  # noqa: F811
):
    """Each is of its own workspace, and the title the call gives says which.
    The check answers the view that draws it."""
    monkeypatch.setattr("utk_curio.backend.app.datasets.infrastructure.sandbox_artifacts.wrapped_names", lambda *_given: [])
    cities = {"boston": ("Back Bay", _walks(TWO_KINDS, segment_id=[f"b{at}" for at in range(5)])),
              "chicago": ("Loop", _walks(segment_id=[f"c{at}" for at in range(4)]))}
    _join(flow, content={"plain": json.dumps({"map": [
        {"id": f"map_{city}", "workspace": city,
         "layerRefs": [{"dataRef": "roads", "title": title, "selectFields": ["segment_id"]}]}
        for city, (title, _streets) in cities.items()]})})
    flow.sandbox["dataType"] = "list"
    _played(client, flow, [
        {"name": "roads", "type": "polylines", "workspace": city,
         "geojson": {"type": "FeatureCollection", "features": json.loads(streets.to_json())["features"]}}
        for city, (_title, streets) in cities.items()])
    attached = _attached(client, flow)

    for title, view, lines in (("Loop", "map_chicago", ["c1", "c2"]), ("Back Bay", "map_boston", ["b1", "b2", "b4"])):
        answer, checked = _checked(app, flow, {"nodeId": "plain", "layer": title})
        assert (answer["view"], answer["layer"], checked["linesInProblems"]) == (view, "roads", len(lines))
        assert "workspace" not in answer
        card = _card(_select(client, flow, script, attached, nodeId="plain", layer=title, problems={}))
        assert (card["view"], _held(flow, "plain")[view]["values"]) == (view, lines)
        assert _message("view-select.shown-all", name="Alice", count=str(len(lines))) in card["lines"]
    said = _refused(_select(client, flow, script, attached, nodeId="plain", problems={}), script)
    assert _message("network.which-layer", node="Plain map", layers="'Back Bay', 'Loop'") in said


def test_a_layer_two_maps_draw_is_selected_in_the_first_by_the_field_that_map_selects_by(
    app, client, flow, script,  # noqa: F811
):
    """By the name only the second map gives it too, as the check answers. With
    the second map named, there, by its own field. The values are always of the
    field the selection names."""
    _join(flow, content={"plain": json.dumps({"map": [
        {"id": "by_id", "layerRefs": [{"dataRef": "input_0", "selectFields": ["segment_id"]}]},
        {"id": "by_block", "layerRefs": [{"dataRef": "input_0", "title": "Blocks", "selectFields": ["block"]}]}]})})
    _played(client, flow, _walks(block=["a", "b", "b", "c"]))
    attached = _attached(client, flow)
    assert _answer(app, flow, {"nodeId": "plain", "layer": "Blocks"})["view"] == "by_id"

    for named, view, field, values in (
        ({"layer": "Blocks"}, "by_id", "segment_id", ["s1", "s2"]),
        ({"view": "by_block"}, "by_block", "block", ["b"]),
    ):
        card = _card(_select(client, flow, script, attached, nodeId="plain", **named, problems={"key": "segment_id"}))
        entry = _held(flow, "plain")[view]
        assert (card["view"], entry["layer"], entry["field"], entry["values"]) == (view, "input_0", field, values)


@pytest.mark.parametrize("view", [{}, {"view": "lengths"}], ids=["no-view-named", "the-plot-named"])
def test_a_map_with_no_id_beside_a_plot_says_that_it_needs_one(client, flow, script, view):  # noqa: F811
    """A selection is kept by its view's id. The plot's is no name for the map."""
    [walks] = WALKS["map"]["layerRefs"]
    plot = {"id": "lengths", "dataRef": "input_0", "mark": "bar", "axis": ["segment_id"], "selectFields": ["segment_id"]}
    _join(flow, content={"plain": json.dumps({"map": {"layerRefs": [walks]}, "plot": plot})})
    _played(client, flow)

    said = _refused(_select(client, flow, script, _attached(client, flow), nodeId="plain", **view,
                            problems={"key": "segment_id"}), script)

    assert _message("view-select.map-has-no-id", node="Plain map") in said
    assert _held(flow, "plain") == {}


def test_a_map_whose_tiles_people_select_takes_the_lines_too(client, flow, script):  # noqa: F811
    [walks] = WALKS["map"]["layerRefs"]
    photo = {"source": {"urlTemplate": "https://tiles.example/{z}/{x}/{y}", "attribution": ""}, "isPick": True, "pickZoom": 17}
    _join(flow, content={"plain": json.dumps({"map": {"basemap": photo, "layerRefs": [walks]}})})
    _played(client, flow)

    _card(_select(client, flow, script, _attached(client, flow), nodeId="plain", problems={}))

    entry = _held(flow, "plain")["*"]
    assert (entry["field"], entry["layer"], entry["values"]) == ("segment_id", "input_0", ["s1", "s2"])


def _plain_map(flow, **layer) -> None:  # noqa: F811 - a fixture's name
    """The map no Map Editor feeds, its layer written with *layer*."""
    [walks] = WALKS["map"]["layerRefs"]
    written = {key: value for key, value in {**walks, **layer}.items() if value is not None}
    _join(flow, content={"plain": json.dumps({"map": {"layerRefs": [written]}})})


def test_a_map_that_selects_by_another_column_takes_the_values_its_lines_hold(client, flow, script):  # noqa: F811
    """A block's lines are selected together, and the card says how many
    values stand for how many lines."""
    _plain_map(flow, selectFields=["block"])
    mine = _played(client, flow, _walks(block=["a", "b", "b", None]))
    attached = _attached(client, flow)
    asked = {"nodeId": "plain", "problems": {"key": "segment_id"}}

    card = _card(_select(client, flow, script, attached, **asked))
    assert (card["count"], card["field"], _held(flow, "plain")["*"]["values"]) == (1, "block", ["b"])
    assert card["lines"][:2] == [
        _picked(count="2", tolerance=3, counts="ends that stop short: 1", field="block", values='"b"'),
        _message("view-select.problems-values", count="1", field="block")]

    flow.sandbox["frames"][mine] = _walks(block=["a", None, None, "c"])
    said = _refused(_select(client, flow, script, attached, **asked), script)
    assert _message("view-select.none-match", source=_message("view-select.source-last"), view="Plain map") in said


# ── refusals ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("problems, message_id, says", [
    ({"kinds": ["crossing", "part"]}, "view-select.no-problems",
     {"view": "Walks map", "tolerance": 3, "kinds": "crossings with no shared corner, parts cut off from the rest"}),
    *((wrong, "view-select.problems-invalid",
       {"kinds": "end, crossing, touch, duplicate, part", "least": 0.5, "most": 10})
      for wrong in ([], {"kinds": []}, {"kinds": ["end", "gap"]}, {"kinds": "end"}, {"tolerance": 25},
                    {"key": " "}, {"layer": "Sidewalks"})),
], ids=["none-of-those-kinds", "a-list", "no-kind", "a-kind-there-is-not", "a-kind-as-text", "too-far", "an-empty-key",
        "the-layer-among-them"])
def test_a_call_that_picks_nothing_says_why_and_changes_nothing(
    client, flow, script, problems, message_id, says,  # noqa: F811
):
    _played(client, flow)

    said = _refused(_select(client, flow, script, _attached(client, flow), nodeId="map", problems=problems), script)

    assert _message(message_id, **says) in said
    assert _held(flow, "map") == {}


@pytest.mark.parametrize("params, message_id, says", [
    ({"nodeId": "map", "values": ["s1"]}, "view-select.one-way", {}),
    ({"nodeId": "map", "tolerance": 3, "key": "segment_id"}, "view-select.problems-invalid",
     {"kinds": "end, crossing, touch, duplicate, part", "least": 0.5, "most": 10}),
    ({"nodeId": "chart"}, "network.not-a-map", {"node": "Walks chart"}),
    ({"nodeId": "map", "layer": "Streets"}, "network.no-layer",
     {"node": "Walks map", "layer": "Streets", "layers": "'Sidewalks'"}),
], ids=["with-values-too", "with-what-goes-inside-beside-it", "a-chart", "a-layer-it-does-not-draw"])
def test_a_call_that_names_no_network_says_what_to_give(client, flow, script, params, message_id, says):  # noqa: F811
    _played(client, flow)

    said = _refused(_select(client, flow, script, _attached(client, flow), **params, problems={}), script)

    assert _message(message_id, **says) in said


def test_a_layer_whose_name_is_a_letter_off_is_refused_with_the_right_one(client, flow, script):  # noqa: F811
    """The map also draws what a node that never ran would give it. The agent
    that wrote ``Input_0`` was told so in place of the layer's name, and took
    its selection off."""
    _two_networks(client, flow, edited=(0,), ran=("walks",))
    attached = _attached(client, flow)

    said = _refused(_select(client, flow, script, attached, nodeId="both", layer="Input_0", problems={"kinds": ["end"]}), script)

    assert _message("network.no-such-layer", node="Both networks", layer="Input_0",
                    layers="'First walks', 'Second walks'") in said
    _card(_select(client, flow, script, attached, nodeId="both", layer="First walks", problems={"kinds": ["end"]}))
    assert _held(flow, "both")["left"]["values"] == ["s1", "s2"]


@pytest.mark.parametrize("layer, message_id, says", [
    ({"selectFields": None}, "view-select.no-select-fields", {}),
    ({"selectFields": ["nope"]}, "view-select.no-key-column",
     {"field": "nope", "source": _message("view-select.source-lines")}),
], ids=["it-names-no-field", "its-lines-have-no-such-column"])
def test_a_layer_that_takes_no_selection_says_so(client, flow, script, layer, message_id, says):  # noqa: F811
    _plain_map(flow, **layer)
    _played(client, flow)

    said = _refused(_select(client, flow, script, _attached(client, flow), nodeId="plain",
                            problems={"key": "segment_id"}), script)

    assert _message(message_id, view="Plain map", **says) in said
    assert _held(flow, "plain") == {}


def test_a_map_nobody_has_written_takes_no_selection(client, flow, script):  # noqa: F811
    _join(flow, content={"plain": ""})
    _played(client, flow)

    said = _refused(_select(client, flow, script, _attached(client, flow), nodeId="plain",
                            problems={"key": "segment_id"}), script)

    assert _message("view-select.no-select-fields", view="Plain map") in said


def test_lines_that_a_check_cannot_read_are_refused_in_its_words(client, flow, script):  # noqa: F811
    """With nothing run yet, and by a column the lines do not have."""
    attached = _attached(client, flow)
    said = _refused(_select(client, flow, script, attached, nodeId="map", problems={}), script)
    assert _message("network.no-input", node="Mend the walks", above="Sidewalks") in said

    _played(client, flow)
    said = _refused(_select(client, flow, script, attached, nodeId="map", problems={"key": "nope"}), script)
    assert _message("network.no-key-column", key="nope", columns=_message(
        "network.columns-that-do", columns="segment_id")) in said


# ── whose lines, and what is said of them ────────────────────────────────────

def test_the_last_lines_are_selected_for_the_owner_and_an_editor_whoever_ran_them(client, flow, script):  # noqa: F811
    """bob ran the sidewalks, three of them, so his agent and alice's select in
    those; once alice ran them after, both select in hers."""
    attached = _attached(client, flow)
    for runner, streets, lines in (("bob", STREETS[:3], ["s1", "s2"]), ("alice", TWO_KINDS, ["s1", "s2", "s4"])):
        _played(client, flow, _walks(streets), who=runner)
        for who, name in (("bob", "Bob"), ("alice", "Alice")):
            card = _card(_select(client, flow, script, attached, who=who, nodeId="map", problems={}))
            assert (card["source"], _held(flow, "map")["*"]["values"]) == ("last", lines)
            assert card["lines"][1] == _message("view-select.shown-all", name=name, count=str(len(lines)))


def test_lines_a_saved_key_of_an_editors_made_give_way_to_the_saved_ones_and_it_says_how_many_his_view_shows(
    client, flow, script, monkeypatch,  # noqa: F811
):
    """A key bob saved made his lines, which he alone reads, so everyone's
    selection is of the saved output's lines. His own three hold two of them."""
    from utk_curio.backend.app.execution import node_exec

    monkeypatch.setattr(node_exec, "resolve_secrets", lambda code, user, **_: {"k": "v"})
    _played(client, flow, _walks(STREETS[:3]), who="bob")
    _record_as_saved(flow.key, flow.pid, {"walks": "art-saved"})
    flow.sandbox["frames"]["art-saved"] = _walks(TWO_KINDS)

    card = _card(_select(client, flow, script, _attached(client, flow), who="bob", nodeId="map", problems={}))

    assert (card["source"], card["count"]) == ("saved", 3)
    assert card["lines"][:3] == [
        _picked("saved", count="3", tolerance=3, values='"s1", "s2", "s4"',
                counts="ends that stop short: 1, parts cut off from the rest: 1"),
        _message("view-select.why-private", name="Bob"),
        _message("view-select.shown-some", name="Bob", shown="2", count="3")]


def test_a_saved_key_in_a_lines_id_is_neither_said_nor_written(client, flow, script):  # noqa: F811
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.users.connection_keys import default_store, storage_key_for

    name, host, value = ALICE_KEY
    default_store().put(storage_key_for(flow.alice), name, host, value, "query:key")
    _played(client, flow, _walks(segment_id=["s0", f"https://{host}/s1?key={value}", "s2", "s3"]))

    body = _select(client, flow, script, _attached(client, flow), nodeId="map", problems={})

    assert f"«redacted:{name}»" in _card(body)["lines"][0]
    for told in (body, script.calls, dataflow_docs.live(flow.key, flow.pid)):
        assert value not in json.dumps(told, default=str)


# ── the words ────────────────────────────────────────────────────────────────

def test_the_kinds_are_called_what_the_checks_card_calls_them():
    """On the card of the check and on that of the selection, in one order,
    which the tool's schema gives them in."""
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.agents.domain import networks

    names = re.findall(r'name: "([^"]+)"', CARD.read_text(encoding="utf-8"))
    assert [networks.name(kind) for kind in networks.KINDS] == [name[0].lower() + name[1:] for name in names]
    problems = tools.REGISTRY["view.select"].parameters["properties"]["problems"]
    assert problems["properties"]["kinds"]["items"]["enum"] == list(networks.KINDS)


def test_a_selection_holds_the_lines_of_the_largest_network_a_check_takes():
    from utk_curio.backend.app.agents.application.proposals import view_selects
    from utk_curio.sandbox.reads import networks

    assert networks.MOST_LINES <= view_selects.MOST
