"""A map's ``basemap`` as Curio's agents write it: what the document check says
of one (``domain/document_validation.py``), and what the ``autark`` skill and
the reply schema tell an agent of it.

A basemap draws, so a map may have one and no layer. One that names an input
draws that input as map tiles: a name the node does not have is refused in the
node's words, where the caller knows the names of the node's inputs, as Solve
does from the graph and from what the node's upstream returned
(``input_contract.input_names``). One that names a tile service needs something
to place its tiles, and a map with nothing that does is refused in the words
the grammar's run says. The grammar's schema knows no input as a basemap, so an
agent reads the node's own words on one (``contracts.AUTK_NODE_WORDS``).
"""
from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.domain import document_validation as dv

AUTK = "curio.builtin/autk-grammar"
PYTHON = "curio.builtin/python-computation"
VALID = {"status": dv.STATUS_VALID}
#: The first input as an agent writes it.
CHIP = "[!! input_0 !!]"

#: A tile service's basemap, and the place on Earth a camera looks at.
STREETS = {"source": {"urlTemplate": "https://tiles.example.org/{z}/{x}/{y}.png", "attribution": "Example"}}
CHICAGO = [-87.63, 41.88]


def tiles_of(name: str) -> dict:
    """The basemap that draws the input *name* as map tiles."""
    return {"source": {"urlTemplate": name, "attribution": ""}}


def map_of(basemap: dict | None = None, layers: tuple = (), **keys) -> dict:
    """A map with *basemap*, a layer of each of *layers* and no other, and *keys*."""
    return {**({"basemap": basemap} if basemap else {}), "layerRefs": [{"dataRef": name} for name in layers], **keys}


def checked(view: object, inputs: list | None = None) -> dict:
    return dv.validate(AUTK, json.dumps({"map": view}), inputs=inputs)


DRAWN = {
    "an input as map tiles, by its name": map_of(tiles_of("input_0")),
    "an input as map tiles, by its chip": map_of(tiles_of("[!! input_0 !!]")),
    "an input as map tiles, over terrain tiles": map_of(tiles_of("input_0"), terrain={"tileSource": "awsTerrarium"}),
    "a tile service's tiles, placed by the camera": map_of(STREETS, camera={"center": CHICAGO, "zoom": 12}),
    "a tile service's tiles, at the camera's widest zoom": map_of(STREETS, camera={"center": CHICAGO, "zoom": 0}),
    "a preset of the grammar's, placed by the camera":
        map_of({"source": "osmLight"}, camera={"center": CHICAGO, "zoom": 12}),
    "a tile service's tiles, placed by a raster terrain": map_of(STREETS, terrain={"dataRef": "input_0"}),
    "a tile service's tiles over terrain tiles, placed by the camera":
        map_of(STREETS, terrain={"tileSource": "awsTerrarium"}, camera={"center": CHICAGO, "zoom": 12}),
}


@pytest.mark.parametrize("name", sorted(DRAWN))
def test_a_map_with_no_layer_draws_its_basemap(name):
    assert checked(DRAWN[name]) == VALID
    # So does one of several maps.
    assert checked([map_of(layers=("input_0",)), DRAWN[name]]) == VALID


@pytest.mark.parametrize("view, where", [
    (map_of(), "map"),
    (map_of(camera={"center": CHICAGO, "zoom": 12}), "map"),
    ([map_of(tiles_of("input_0")), map_of()], "map[1]"),
], ids=["a map", "a map whose camera is placed", "one of two maps"])
def test_a_map_with_no_layer_and_no_basemap_draws_nothing(view, where):
    assert checked(view) == {
        "status": dv.STATUS_INVALID,
        "detail": f'"{where}.layerRefs" is empty, and a map with no layers and no basemap renders nothing',
    }
    # It has no tiles to place.
    assert contracts.autk_origin_refusal({"map": view}) is None


NO_PLACE = "Map {map}: a basemap needs a layer, raster terrain or a camera center and zoom."
TERRAIN_NO_PLACE = "Map {map}: terrain tiles need a layer or a camera center and zoom."


@pytest.mark.parametrize("view, said", [
    (map_of(STREETS), NO_PLACE),
    (map_of({"source": "osmLight"}), NO_PLACE),
    (map_of(STREETS, camera={"center": CHICAGO}), NO_PLACE),
    (map_of(STREETS, camera={"zoom": 12}), NO_PLACE),
    (map_of(STREETS, terrain={"tileSource": "awsTerrarium"}), TERRAIN_NO_PLACE),
], ids=["nothing", "a preset with nothing", "a center with no zoom", "a zoom with no center", "terrain tiles"])
def test_a_tile_services_basemap_that_nothing_places_is_refused_in_the_grammars_words(view, said):
    assert checked(view) == {"status": dv.STATUS_INVALID, "detail": said.format(map=0)}
    # A map is named by its place among the document's.
    views = [map_of(STREETS, layers=("input_0",)), view]
    assert checked(views) == {"status": dv.STATUS_INVALID, "detail": said.format(map=1)}


@pytest.mark.parametrize("basemap, where, form", [
    (CHIP, "map.basemap", tiles_of(CHIP)),
    ({"source": CHIP}, "map.basemap.source", tiles_of(CHIP)["source"]),
], ids=["as the basemap", "as its source"])
def test_an_input_written_in_the_wrong_place_is_told_the_form(basemap, where, form):
    """A map with nothing to place a basemap is told how to write one first."""
    for layers in ((), ("input_1",)):
        verdict = checked(map_of(basemap, layers=layers))
        assert verdict["status"] == dv.STATUS_INVALID
        assert verdict["detail"].startswith(f"{where}: {CHIP!r} is not "), verdict
        assert json.dumps(form) in verdict["detail"]


@pytest.mark.parametrize("basemap", [CHIP, [CHIP], 5], ids=["an input's name", "a list", "a number"])
def test_a_basemap_of_another_json_type_is_told_that_alone(basemap):
    """What its schema says of the fields such a value cannot have is left
    out, in a map written alone and in one of a list."""
    form = contracts.autk_schema_curio_runs(contracts.load_autk_schema())["definitions"]["BasemapSpec"]["description"]
    view = map_of(basemap, layers=("input_1",))
    for views, where in ((view, "map.basemap"), ([map_of(layers=("input_0",)), view], "map[1].basemap")):
        detail = dv._detail(f"{where}: {basemap!r} is not of type 'object' ({form})")
        assert checked(views) == {"status": dv.STATUS_INVALID, "detail": detail}


@pytest.mark.parametrize("picks, said", [
    ({}, 'missing "isPick"'),
    ({"isPick": False}, '"isPick" cannot be false'),
], ids=["no isPick", "isPick false"])
@pytest.mark.parametrize("picked, where", [
    (lambda picks: map_of({"source": "osmLight", "pickedComps": [1], **picks}, layers=("input_1",)), "basemap"),
    (lambda picks: {"layerRefs": [{"dataRef": "input_0", "pickedComps": [0], **picks}]}, "layerRefs[0]"),
], ids=["a basemap", "a layer"])
def test_what_is_picked_from_the_start_is_told_the_isPick_it_needs(picked, where, picks, said):
    view = picked(picks)
    assert checked(view) == {"status": dv.STATUS_INVALID, "detail": f"map.{where}: {said}"}
    assert checked([map_of(layers=("input_0",)), view]) == {
        "status": dv.STATUS_INVALID, "detail": f"map[1].{where}: {said}",
    }
    assert checked(picked({"isPick": True})) == VALID


def test_a_value_a_field_cannot_have_is_told_where_no_other_rule_says_the_field_is_missing():
    """guard: a document the schema refuses is always told something."""
    import jsonschema

    rule = jsonschema.Draft7Validator({"not": {"properties": {"isPick": {"const": False}}}})
    for value in ({"isPick": False}, {}):
        told = dv._told(list(rule.iter_errors(value)))
        assert [dv._messages(error, jsonschema) for error in told] == [['the document: "isPick" cannot be false']]


def test_a_basemaps_source_is_told_what_is_wrong_with_it_as_the_kind_it_is():
    """A source is a preset's name or an object. An object that lacks a field
    is told of the field, not that it is no preset."""
    def said(source: object) -> str:
        return checked(map_of({"source": source}, layers=("input_1",)))["detail"]

    assert said({"urlTemplate": CHIP}).startswith('map.basemap.source: missing "attribution" (')
    lacking = said({"dataRef": CHIP})
    assert lacking.startswith('map.basemap.source: missing "urlTemplate" (') and '"attribution" (' in lacking
    assert said("satellite").startswith("map.basemap.source: 'satellite' is not one of ['esriWorldImagery', ")
    assert said(5) == 'map.basemap.source: expected "string" or "object", not number'


def test_a_basemap_that_names_an_input_the_node_lacks_is_refused_in_the_nodes_words():
    inputs = ["input_0", "input_1"]
    said = "The basemap at map names input_2, an input this node does not have. It has input_0, input_1."
    view = map_of(tiles_of("input_2"), layers=("input_1",))
    assert checked(view, inputs) == {"status": dv.STATUS_INVALID, "detail": said}
    assert contracts.autk_map_tiles_problem({"map": view}, inputs) == said
    # One the node has is drawn, alone and under a layer, by two maps too.
    held = map_of(tiles_of("input_0"), layers=("input_1",))
    assert checked(held, inputs) == VALID
    assert checked([held, map_of(tiles_of("input_0"))], inputs) == VALID


@pytest.mark.parametrize("inputs", [None, []], ids=["not known", "no input yet"])
def test_a_basemaps_input_is_not_refused_where_the_nodes_inputs_are_not_known(inputs):
    assert checked(map_of(tiles_of("input_2")), inputs) == VALID


def test_a_map_an_agent_proposes_is_not_refused_for_an_input_no_edge_brings_yet(tmp_curio):
    """An agent writes a node's document and may wire the node after."""
    from utk_curio.backend.app.agents.application.turns import grounding
    from utk_curio.backend.app.projects import storage as projects_storage

    nodes = [{"id": "photo", "type": PYTHON, "content": "return 1"}, {"id": "map", "type": AUTK, "content": ""}]
    edges = [{"id": "e", "source": "photo", "target": "map", "sourceHandle": "out", "targetHandle": "in"}]
    projects_storage.write_spec("4242", "p-photo", {"dataflow": {"nodes": nodes, "edges": edges, "name": "p"}})

    def refusal(view: dict) -> str | None:
        return grounding._document_refusal("4242", "p-photo", AUTK, json.dumps({"map": view}), node_id="map")

    for name in ("[!! input_0 !!]", "[!! input_1 !!]", "input_1"):
        assert refusal(map_of(tiles_of(name))) is None, name
    # The rest of the document is checked.
    assert NO_PLACE.format(map=0).rstrip(".") in refusal(map_of(STREETS))


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_an_agents_reply_keeps_a_basemap_that_names_an_input(flavor):
    """guard: the reply schema a provider holds a reply to takes the form, and drops nothing of it."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    titled = {**tiles_of("[!! input_0 !!]"), "title": "Orthophoto"}
    for view in (map_of(titled, layers=("[!! input_1 !!]",)), map_of(tiles_of("[!! input_0 !!]"))):
        encoded, dropped = reply.encode({"map": view})
        assert dropped == []
        jsonschema.Draft202012Validator(reply.schema).validate(encoded)
        assert json.loads(reply.decode(json.dumps(encoded))) == {"map": view}


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_an_agents_reply_schema_says_an_input_is_a_basemaps_source(flavor):
    """The grammar's own words ask every ``urlTemplate`` for a tile's place in
    braces, which an input's name does not hold, so each part of a basemap
    says what a node takes there."""
    from utk_curio.backend.app.agents.application import reply_schemas as rs

    parts = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT).schema["$defs"]

    def said(name: str, key: str) -> str:
        """What the key *key* of the definition *name* is told to be."""
        field = parts[name]["properties"][key]
        return field.get("description") or next(kind["description"] for kind in field["anyOf"] if "description" in kind)

    for words in (said("MapSpec", "basemap"), parts["BasemapSpec"]["description"],
                  parts["BasemapPreset"]["description"], said("BasemapSource", "urlTemplate")):
        assert CHIP in words, words
    source = said("BasemapSpec", "source")
    assert 'an input of the node, which "urlTemplate" names' in source
    assert all(f'"{preset}"' in source for preset in parts["BasemapPreset"]["enum"])


def basemap_line() -> str:
    """The line of the ``autark`` skill, as a run holds it, on a map's basemap."""
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    [line] = [line for line in prompt_text("autark/SKILL.md").splitlines() if line.startswith('  - "basemap": ')]
    return line


def test_the_autark_skill_shows_a_map_that_draws_an_input_as_map_tiles():
    line = basemap_line()
    example = json.loads(line[line.index("{"):line.index("}}") + 2])
    view = map_of(example)
    assert contracts.autk_map_tiles({"map": view}) == [{"path": "map", "input": "input_0"}]
    assert example == tiles_of(CHIP) and checked(view, ["input_0"]) == VALID
    assert '"layerRefs" may be []' in line
    # Its other basemap is one of the grammar's, placed as the line says.
    [preset] = re.findall(r'"source": "(\w+)"', line)
    assert 'a "camera" with "center" and "zoom"' in line
    assert checked(map_of({"source": preset}, camera={"center": CHICAGO, "zoom": 12})) == VALID


def test_the_autark_skill_says_how_people_select_a_basemaps_tiles():
    """guard: the keys it names let people select the tiles of the map it
    draws, and what it says of terrain and of a layer that picks is what the
    document check and the map do."""
    line = basemap_line()
    assert '"isPick": true beside "source" lets people select its tiles by a double-click' in line
    assert '"pickZoom" is the zoom of the tiles they select, the image\'s finest when left out;' in line
    picks = {**tiles_of(CHIP), "isPick": True, "pickZoom": 17}
    assert checked(map_of(picks), ["input_0"]) == VALID
    assert contracts.autk_tile_picks({"map": map_of(picks)}) == [{"index": 0, "zoom": 17}]

    assert 'a map with "terrain" takes neither' in line
    refused = checked(map_of(picks, terrain={"tileSource": "awsTerrarium"}), ["input_0"])
    assert refused["status"] == dv.STATUS_INVALID and "Tiles cannot be selected on a map with terrain." in refused["detail"]

    assert 'a layer with "isPick" takes the picks instead' in line
    over = {**map_of(picks), "layerRefs": [{"dataRef": "input_1", "isPick": True}]}
    assert checked(over, ["input_0", "input_1"]) == VALID and contracts.autk_tile_picks({"map": over}) == []


def test_the_autark_skill_says_which_rasters_stay_layers():
    """guard: the largest image a layer draws is the one a map loads
    (``RASTER_MAX_CELLS``, which test_dashboard_payload.py holds to the
    page's)."""
    from utk_curio.backend.app.projects.dashboard_payload import RASTER_MAX_CELLS
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    line = basemap_line()
    [(width, height)] = re.findall(r"an image of up to (\d+) x (\d+) cells \(\"rgbBands\"\)", line)
    assert int(width) * int(height) == RASTER_MAX_CELLS
    assert "a raster to color by value" in line and "show no values and take no hover or color map" in line
    # The skill's words on a raster input name the way a larger one is drawn.
    assert 'A large image input goes in the map\'s "basemap".' in prompt_text("autark/SKILL.md")


def test_a_vega_lite_document_is_checked_the_same_with_its_nodes_inputs_named():
    chart = json.dumps({"mark": "bar", "encoding": {"x": {"field": "year", "type": "ordinal"}}})
    assert dv.validate("curio.builtin/vis-vega", chart, columns=["year"], inputs=["input_0"]) == VALID


class TestSolve:
    """Solve hands the check the names of the node's inputs."""

    def _rounds(self, app, replies: list[str], feeds: dict[str, dict]):
        """The rounds of an Autark node fed by *feeds*, one circle each: what
        each feeding node returned, by its id."""
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        node = {"id": "map", "type": AUTK, "goal": "The photo under the sidewalks", "content": ""}
        nodes = [{"id": name, "type": PYTHON, "content": "return 1"} for name in feeds]
        edges = [{"id": f"e-{name}", "source": name, "target": "map", "sourceHandle": "out",
                  "targetHandle": f"in_{circle}" if circle else "in"} for circle, name in enumerate(feeds)]
        rows = [{"nodeId": name, "goal": name, "circle": circle, "schema": schema}
                for circle, (name, schema) in enumerate(feeds.items())]
        spec = {"dataflow": {"nodes": [*nodes, node], "edges": edges, "name": "wf", "task": "t"}}
        return _rounds(app, node, replies=replies, exec_fn=_Exec(), spec=spec, extra_inputs={"upstreamOutputs": rows})

    @pytest.mark.parametrize("feeds, has", [
        ({"photo": {"kind": "raster"}, "sidewalks": {"kind": "geotable", "columns": []}}, "input_0, input_1"),
        ({"photo": {"kind": "raster"}}, "input_0"),
    ], ids=["two inputs", "one raster"])
    def test_a_basemap_that_names_an_input_the_node_lacks_is_a_failed_round(self, app, tmp_curio, feeds, has):
        lacking, held = (json.dumps({"map": map_of(tiles_of(name))}) for name in ("input_2", "[!! input_0 !!]"))
        _events, outcome, asked = self._rounds(app, [lacking, held], feeds)
        said = f"The basemap at map names input_2, an input this node does not have. It has {has}"
        [first, *rest] = outcome["attempts"]
        assert first["kind"] == "document-invalid" and said in first["detail"], first
        assert said in asked[1]["validationError"]
        assert "document-invalid" not in [attempt.get("kind") for attempt in rest], rest
        assert outcome["candidate"] == held

    def test_a_basemaps_input_is_not_refused_when_the_nodes_input_holds_several_tables(self, app, tmp_curio):
        """A tuple's second table is ``input_1`` on a node of one circle."""
        second = json.dumps({"map": map_of(tiles_of("input_1"))})
        parts = {"kind": "parts", "parts": [{"kind": "geotable", "columns": []}, {"kind": "raster"}]}
        _events, outcome, _asked = self._rounds(app, [second], {"both": parts})
        assert "document-invalid" not in [attempt.get("kind") for attempt in outcome["attempts"]], outcome["attempts"]
        assert outcome["candidate"] == second
