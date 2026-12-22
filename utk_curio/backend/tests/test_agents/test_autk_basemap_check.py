"""A map's ``basemap`` as the agents' document check reads it
(``domain/document_validation.py``).

A basemap draws, so a map may have one and no layer. One that names an input
draws that input as map tiles: a name the node does not have is refused in the
node's words, where the caller knows the names of the node's inputs, as Solve
does from the graph and from what the node's upstream returned
(``input_contract.input_names``). One that names a tile service needs something
to place its tiles, and a map with nothing that does is refused in the words
the grammar's run says.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.domain import document_validation as dv

AUTK = "curio.builtin/autk-grammar"
PYTHON = "curio.builtin/python-computation"
VALID = {"status": dv.STATUS_VALID}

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
    document = {"map": [map_of(STREETS, layers=("input_0",)), view]}
    assert contracts.autk_grammar_refusal(document) == said.format(map=1)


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
