"""What is seen from places reaches Curio's agents as an Autark node runs it.

An Autark node compares two cities seen from the same places (an ``impact``
pass), has each viewpoint of a pass look its own way (``direction``), counts by
a column (``by``, ``classProperty``), places windows by the height of a row
(``rowHeight``, ``columns``, ``indexColumnName``) and draws them on their walls
in place of their buildings (``layerType``, ``replaces``), stands a map's camera
at a row of a table (``standAt``) and opens a group of columns in a plot's
``axis``. So the ``autark`` skill says how each is written, and what a node asks
of the tables, the reply schema a provider holds a reply to keeps each key, in
both flavors, and the agents' document check takes each, and refuses, in the
grammar's words or the schema's, the mistakes below as the grammar's run does.
It does not refuse all that a run refuses: what hangs on the rows, such as a
column no building has, and a column a window has of its own, the run alone
tells. Everything is imported inside each test, so a checkout without it fails
each test on its own.
"""
from __future__ import annotations

import json

import pytest

AUTK = "curio.builtin/autk-grammar"

LAYER = {"id": "city", "dataRef": "input_0", "afterRef": "input_1", "type": "buildings"}
IMPACT = {
    "type": "impact", "outputTableName": "change", "layers": [LAYER], "viewpoints": {"dataRef": "input_2"},
    "aggregation": {"type": "classes", "includeBackground": True, "backgroundLayerType": "sky"},
}
RENDER = {
    "type": "render", "outputTableName": "views", "layers": [{"id": "city", "dataRef": "input_0", "type": "buildings"}],
    "viewpoints": {"dataRef": "input_2"}, "aggregation": {"type": "classes"},
}
STAND = {"dataRef": "input_2", "direction": {"bearing": "bearing", "pitch": "pitch"}}
LAYERS = [{"dataRef": "input_0"}]

#: Documents that write the keys, a few to a document.
DOCUMENTS = {
    "two cities compared by class, one side of a layer empty, and by building": {"compute": [
        {**IMPACT, "layers": [LAYER, {"id": "tower", "dataRef": None, "afterRef": "input_3", "type": "buildings"}],
         "viewpoints": {"dataRef": "input_2", "direction": {"vector": "normal", "turns": [-30, 0, 30]}}, "limit": {"classes": 5}},
        {**IMPACT, "outputTableName": "buildings", "layers": [{**LAYER, "objectIdProperty": "building_id"}],
         "aggregation": {"type": "objects"}, "limit": {"looks": 1, "pixels": 0}},
    ]},
    "a view of each row's own way, counted by class": {"compute": [
        {**RENDER, "layers": [{**RENDER["layers"][0], "classProperty": "use"}],
         "viewpoints": {"dataRef": "input_2", "direction": {"bearing": "bearing", "pitch": "pitch"}},
         "aggregation": {"type": "classes", "by": "class"}},
    ]},
    "windows by the height of a row, drawn in place of their buildings": {
        "compute": [{"type": "windows", "dataRef": "input_0", "rowHeight": 3.5, "columns": ["building_id"],
                     "indexColumnName": "window", "outputTableName": "facades"}],
        "map": {"layerRefs": [*LAYERS, {"dataRef": "facades", "layerType": "windows", "replaces": "building_id", "isPick": True}]},
    },
    "a map that stands at the row picked": {
        "map": {"camera": {"standAt": {**STAND, "key": "view_id", "picked": ["v12"], "fov": 60}}, "layerRefs": LAYERS},
    },
    "plots of a group of columns": {"plot": [
        {"id": "a", "mark": "parallel-coordinates", "dataRef": "input_0", "axis": [{"startsWith": "after_", "domain": [0, 1]}]},
        {"id": "b", "mark": "table", "dataRef": "input_0", "axis": ["view_id", {"startsWith": "change_", "except": ["ground"]}]},
    ]},
}


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_document_check_takes_each_key(name):
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.app.agents.domain import document_validation as dv

    assert contracts.autk_key_problem(DOCUMENTS[name]) is None
    assert contracts.autk_grammar_refusal(DOCUMENTS[name]) is None
    assert dv.validate(AUTK, json.dumps(DOCUMENTS[name])) == {"status": dv.STATUS_VALID}


@pytest.mark.parametrize("flavor", ["closed", "strict"])
@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_reply_schema_keeps_each_key(flavor, name):
    """A reply that writes the keys keeps them, whole, and fits the schema a provider holds it to."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    encoded, dropped = reply.encode(DOCUMENTS[name])
    assert dropped == []
    jsonschema.Draft202012Validator(reply.schema).validate(encoded)
    assert json.loads(reply.decode(json.dumps(encoded))) == DOCUMENTS[name]


def _line(start: str) -> str:
    """The one line of the autark skill that starts so."""
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    [line] = [row for row in prompt_text("autark/SKILL.md").splitlines() if row.startswith(start)]
    return line


def test_the_autark_skill_says_how_each_is_written():
    from utk_curio.backend.app.agents.domain import contracts

    schema = contracts.load_autk_schema()
    _description, (impact, *_more) = contracts._compute_passes(schema)["impact"]
    line = _line('  - "type": "impact": ')
    for field in [*(name for name in impact["required"] if name != "type"), "afterRef", "objectIdProperty", "limit"]:
        assert f'"{field}"' in line, (field, line)
    for column in ("before_sky", "after_sky", "change_sky", "result_sky", "stands"):
        assert f'"{column}"' in line, (column, line)
    looks = _line('    - Its "viewpoints" also take "direction"')
    assert all(f'"{key}"' in looks for key in ("bearing", "pitch", "vector", "turns", "by", "classProperty")), looks
    windows = _line('    - "rowHeight": ')
    assert all(f'"{key}"' in windows for key in ("columns", "indexColumnName", "layerType", "replaces")), windows
    stand = _line('    - "standAt": ')
    assert all(f'"{key}"' in stand for key in ("dataRef", "key", "picked", "direction", "fov")), stand
    # What a node asks of the tables: meters, which tables come in World Mercator, which node cuts a second city to the first,
    # and where the change is drawn, since a map in the next node cuts it away.
    places = _line("  - An impact pass, a render pass with ")
    assert "in one coordinate system in meters" in places and "estimate_utm_crs" in places and '"workspaces"' in places, places
    assert "World Mercator" in places and "cuts every table to its first" in places and "draw the change here" in places, places


def test_the_skill_says_none_of_it_of_a_grammar_without_the_keys():
    """The skill is made from the schema, so one that holds none of the keys gets no line on them."""
    from utk_curio.backend.app.agents.domain import contracts

    schema = contracts.load_autk_schema()
    union = contracts._definition(schema, "ComputeSpec")
    union["anyOf"] = [member for member in union["anyOf"] if "Impact" not in json.dumps(member)]
    for _kind, (_said, branches) in contracts._compute_passes(schema).items():
        for branch in branches:
            branch["properties"].pop("rowHeight", None)
    contracts._definition(schema, "RenderViewpointsSpec")["properties"].pop("direction")
    lines = contracts.render_autk_region(schema, "Autark").splitlines()
    starts = ('  - "type": "impact"', '    - Its "viewpoints" also take "direction"', '    - "rowHeight"', "  - An impact pass")
    assert [line for line in lines if line.startswith(starts)] == []
    assert any(line.startswith('  - "type": "render"') for line in lines) and any(line.startswith('  - "type": "windows"') for line in lines)


def test_the_passes_the_check_knows_are_the_schemas():
    from utk_curio.backend.app.agents.domain import contracts

    assert sorted(contracts.AUTK_PASSES) == sorted(contracts._compute_passes(contracts.load_autk_schema()))


@pytest.mark.parametrize("document, said", [
    pytest.param({"compute": [{**IMPACT, "type": "impcat"}]}, 'Unknown compute pass type "impcat".', id="an-unknown-type"),
    pytest.param(
        {"compute": [{**RENDER, "layers": [LAYER]}]},
        'Render pass "views": the afterRef of layer "city" is for two cities, which a render pass does not compare: set its type to "impact".',
        id="a-second-city-on-a-render-pass",
    ),
    pytest.param(
        {"compute": [{**RENDER, "limit": {"classes": 1}}]},
        'Render pass "views": limit is for two cities, which a render pass does not compare: set its type to "impact".',
        id="a-limit-on-a-render-pass",
    ),
    pytest.param(
        {"map": {"camera": {"standAt": STAND}, "terrain": {"dataRef": "input_1", "band": "band_1"}, "layerRefs": LAYERS}},
        "Map 0: camera.standAt needs a flat map, whose eye stands above z = 0: take terrain out.",
        id="a-place-on-a-terrain",
    ),
    pytest.param({"compute": [{**IMPACT, "layers": RENDER["layers"]}]}, "One at least has an `afterRef`", id="two-equal-cities"),
    pytest.param({"compute": [{key: value for key, value in IMPACT.items() if key != "outputTableName"}]},
                 'compute[0]: missing "outputTableName"', id="no-table-to-write"),
    pytest.param({"compute": [{**IMPACT, "layers": [{**LAYER, "dataRef": None, "afterRef": None}]}]},
                 "compute[0].layers[0]", id="a-layer-in-neither-city"),
    pytest.param({"compute": [{**IMPACT, "aggregation": {"type": "objects"}}]}, "compute[0]", id="buildings-without-ids"),
    pytest.param({"compute": [{**RENDER, "viewpoints": {"dataRef": "input_2", "direction": {"bearing": "b", "vector": "n"}}}]},
                 "compute[0].viewpoints.direction", id="a-bearing-and-a-vector"),
    pytest.param({"compute": [{"type": "windows", "dataRef": "input_0", "outputTableName": "w", "floors": 2, "rowHeight": 3}]},
                 "compute[0]", id="floors-and-a-row-height"),
    pytest.param({"map": {"layerRefs": [{"dataRef": "input_0", "replaces": "building_id"}]}}, "map.layerRefs[0]", id="replaces-without-windows"),
    pytest.param({"map": {"camera": {"standAt": STAND, "pitch": 40}, "layerRefs": LAYERS}}, "map.camera", id="a-place-and-a-tilt"),
    pytest.param({"map": {"camera": {"standAt": {**STAND, "picked": ["a"]}}, "layerRefs": LAYERS}},
                 'map.camera.standAt: missing "key"', id="a-pick-in-no-column"),
    pytest.param({"plot": {"mark": "bar", "dataRef": "input_0", "axis": [{"startsWith": "a_"}, "n"]}}, "plot.axis[0]", id="a-group-on-a-bar-chart"),
    pytest.param(
        {"compute": [{**IMPACT, "aggregation": {"type": "objects"}, "layers": [{**LAYER, "objectIdProperty": "building_id"}] * 2}]},
        'Impact pass "change": ComputeRender: duplicate layer id "city" is not allowed for object aggregation.',
        id="two-layers-of-one-id-counted-by-building",
    ),
    pytest.param(
        {"compute": [{**IMPACT, "aggregation": {**IMPACT["aggregation"], "backgroundLayerType": "buildings"}}]},
        'Impact pass "change": "buildings" is a class of layer "city" and the name of the background: rename one.',
        id="a-background-named-as-a-layers-type",
    ),
    pytest.param(
        {"compute": [{"type": "windows", "dataRef": "input_0", "outputTableName": "w", "rowHeight": 3, "columns": ["building_id"], "indexColumnName": "building_id"}]},
        'Windows pass "w": indexColumnName "building_id" is a column the windows have already: give their numbers another name.',
        id="windows-numbered-in-a-column-they-carry",
    ),
    pytest.param(
        {"plot": {"id": "views", "mark": "table", "dataRef": "input_0", "axis": [{"startsWith": "a_"}], "axisLabels": ["x"]}},
        'Plot "views": axisLabels cannot be set beside a group of columns in axis, which titles its own.',
        id="titles-beside-a-group",
    ),
    pytest.param(
        {"plot": {"mark": "parallel-coordinates", "dataRef": "input_0", "axis": [{"startsWith": "a_", "domain": [1, 0]}]}},
        'Plot "input_0": domain of the group of columns "a_" must hold two numbers, [low, high], with low less than high, not [1,0].',
        id="a-domain-from-high-to-low",
    ),
])
def test_the_document_check_refuses_a_mistake_as_the_run_does(document, said):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    result = dv.validate(AUTK, json.dumps(document))
    assert result["status"] == dv.STATUS_INVALID and said in result["detail"], result
