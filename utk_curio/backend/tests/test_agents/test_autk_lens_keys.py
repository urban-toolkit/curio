"""A map's lens reaches Curio's agents as an Autark node runs it.

A map's ``lens`` is a rectangle people drag over it, which shows the layers
with ``isLens`` inside it alone, and maps can share one. So the ``autark``
skill says how it is written and what a node does with it, the reply schema a
provider holds a reply to keeps each key, in both flavors, and the agents'
document check takes each, and refuses the mistakes below, in the grammar's
words or the schema's. What it refuses of the maps that share a lens is in the
cases of ``autkGrammar.cases.json`` (``test_autk_grammar_cases.py``), and what
hangs on a table, such as the shape of its rows, the run alone tells.
Everything is imported inside each test, so a checkout without it fails each
test on its own.
"""
from __future__ import annotations

import json

import pytest

AUTK = "curio.builtin/autk-grammar"
LAYERS = [{"dataRef": "input_0"}, {"dataRef": "input_1", "isLens": True}]

#: Documents that write the keys.
DOCUMENTS = {
    "a lens that starts at a table, which another map shares": {
        "map": [{"id": "before", "lens": {"dataRef": "region", "isSkip": False}, "layerRefs": LAYERS}, {"lens": "before", "layerRefs": LAYERS}]},
    "a lens that starts at a box in degrees": {"map": {"lens": {"bbox": [-74.1, 40.6, -73.9, 40.8]}, "layerRefs": LAYERS}},
}


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_document_check_takes_each_key(name):
    from utk_curio.backend.app.agents.domain import document_validation as dv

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


def test_the_autark_skill_says_how_a_lens_is_written_and_what_a_node_does_with_it():
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    schema = contracts.load_autk_schema()
    lines = prompt_text("autark/SKILL.md").splitlines()
    [lens] = [line for line in lines if line.startswith('  - "lens": ')]
    for key in contracts._definition(schema, "LensSpec")["properties"]:
        assert f'"{key}"' in lens, (key, lens)
    assert '"isLens": true' in lens and "that \"id\"" in lens, lens
    assert "stays where a person left it when the node runs again, until the place it starts at moves" in lens, lens
    [inside] = [line for line in lines if line.startswith('    - "isLens": ')]
    said = contracts._definition(schema, "MapLayerSpec")["properties"]["isLens"]["description"]
    assert inside.removeprefix('    - "isLens": ') == said.split(" Read by the ", 1)[0]


def test_the_skill_says_none_of_it_of_a_grammar_without_a_lens():
    """The skill is made from the schema, so one that holds no lens gets no line on it."""
    from utk_curio.backend.app.agents.domain import contracts

    schema = contracts.load_autk_schema()
    contracts._definition(schema, "MapSpec")["properties"].pop("lens")
    contracts._definition(schema, "MapLayerSpec")["properties"].pop("isLens")
    lines = contracts.render_autk_region(schema, "Autark").splitlines()
    assert [line for line in lines if line.lstrip().startswith(('- "lens"', '- "isLens"'))] == []
    assert any(line.startswith('  - "basemap": ') for line in lines)


@pytest.mark.parametrize("document, said", [
    pytest.param(
        {"map": {"layerRefs": LAYERS}},
        'Layer "input_1": isLens draws the layer in the lens of its map, which has none: give the map a lens.',
        id="a-layer-in-no-lens",
    ),
    pytest.param(
        {"map": {"lens": {"dataRef": "region"}, "layerRefs": [{"dataRef": "input_0", "title": "Towers", "layerType": "buildings", "isLens": True}]}},
        'Layer "Towers": the lens cuts what lies flat, and a layer of buildings stands up: take isLens out of it.',
        id="buildings-in-a-lens",
    ),
    pytest.param({"map": {"lens": "before", "layerRefs": LAYERS}}, 'Map 0: lens "before" is not the id of another map of this specification.', id="a-name-alone"),
    pytest.param({"map": {"lens": {"dataRef": "region", "bbox": [-74.1, 40.6, -73.9, 40.8]}, "layerRefs": LAYERS}},
                 "Map 0: lens starts at one place: set bbox or dataRef, not both.", id="two-places"),
    pytest.param({"map": {"lens": {"isSkip": True}, "layerRefs": LAYERS}}, "Map 0: lens needs a place to start: set bbox or dataRef.", id="no-place"),
    pytest.param({"map": [{"layerRefs": LAYERS[:1]}, {"lens": {"bbox": [-73.9, 40.6, -74.1, 40.8]}, "layerRefs": LAYERS}]},
                 "Map 1: lens.bbox must be [west, south, east, north] in degrees, with west less than east and south less than north, not [-73.9,40.6,-74.1,40.8].",
                 id="a-box-of-swapped-corners"),
    pytest.param({"map": {"lens": {"bbox": [-74.1, 40.6, -73.9, 40.6]}, "layerRefs": LAYERS}}, "south less than north, not [-74.1,40.6,-73.9,40.6].", id="a-box-of-no-height"),
    pytest.param({"map": {"lens": {"bbox": [-74.1, 40.6, -73.9]}, "layerRefs": LAYERS}}, "map.lens.bbox: ", id="a-box-of-three-numbers"),
    pytest.param({"map": {"lens": {"bbox": [-74.1, 40.6, -73.9, 95]}, "layerRefs": LAYERS}}, "map.lens.bbox[3]: 95 ", id="a-box-past-the-pole"),
    pytest.param({"map": {"lens": {"dataRef": "region", "color": "#ff0000"}, "layerRefs": LAYERS}}, "map.lens: 'color' is not one of", id="a-key-a-lens-has-not"),
])
def test_the_document_check_refuses_a_mistake_as_the_run_does(document, said):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    result = dv.validate(AUTK, json.dumps(document))
    assert result["status"] == dv.STATUS_INVALID and said in result["detail"], result
