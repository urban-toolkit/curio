"""Curio's agents are never shown a key an Autark node does not run yet.

Each key under the node's interim refusal (``contracts.AUTK_NOT_RUN_YET``,
from ``autkGrammar.json``'s ``notRunYet``) is left out of the schema the
agents read (``contracts.autk_schema_curio_runs``), so it is out of the
autark skill's text, out of the reply schema a provider holds a reply to, in
both flavors, and out of what the document check says is wrong with a
document. A document of the kinds a node runs is still described and still
fits. Everything is imported inside each test, so a checkout without it fails
each test on its own.
"""
from __future__ import annotations

import json
import re

import pytest

AUTK = "curio.builtin/autk-grammar"

#: Where each place of a rule is in the schema: the root's property it names,
#: or a list or an object in each object that property holds
#: (``map[].layerRefs[]``, ``map[].flowData``).
_PLACES = (
    "", "data[]", "compute[]", "map[]", "plot[]", "links[]", "map[].layerRefs[]", "map[].flowData", "map[].showUi",
)

#: Rules of the shape ``notRunYet`` holds, for the keys a node ran last, a
#: document's ``layout`` and ``links``: what leaves a key out is tested on
#: them, whatever the file refuses now.
_STAND_IN_RULES = (
    {"in": "", "key": "layout", "what": '"layout"'},
    {"in": "", "key": "links", "what": '"links"'},
)


def _resolve(defs: dict, node):
    while isinstance(node, dict) and "$ref" in node:
        node = defs.get(node["$ref"].rsplit("/", 1)[-1], {})
    return node


def _holders(defs: dict, node, seen=None) -> list[dict]:
    """The objects a value written at *node* can be: through ``$ref``,
    ``items``, ``anyOf``, ``oneOf`` and an ``allOf`` member's ``then``, not
    into an object's own properties."""
    seen = set() if seen is None else seen
    node = _resolve(defs, node)
    if not isinstance(node, dict) or id(node) in seen:
        return []
    seen.add(id(node))
    found = [node] if isinstance(node.get("properties"), dict) else []
    for inner in [node.get("items"), *node.get("anyOf", []), *node.get("oneOf", []),
                  *[clause.get("then") for clause in node.get("allOf", []) if isinstance(clause, dict)]]:
        if isinstance(inner, dict):
            found += _holders(defs, inner, seen)
    return found


def _place(schema: dict, defs: dict, place: str) -> list:
    """The schemas of what a document holds at *place*: the root's property
    the place names, then each further step's property in each object the
    step before can be (``_holders``)."""
    root = _resolve(defs, {"$ref": schema.get("$ref", "#/definitions/UrbanSpec")}) if "$ref" in schema else schema
    if place == "":
        return [root]
    first, *rest = place.split(".")
    nodes = [root.get("properties", {}).get(first.removesuffix("[]"))]
    for step in rest:
        nodes = [holder["properties"].get(step.removesuffix("[]")) for node in nodes for holder in _holders(defs, node)]
    return nodes


def _written(schema: dict, rule: dict) -> list[str]:
    """Where *schema* still lets a document write what *rule* refuses."""
    defs = schema.get("definitions") or schema.get("$defs") or {}
    found = []
    for holder in [holder for place in _place(schema, defs, rule["in"]) for holder in _holders(defs, place)]:
        prop = _resolve(defs, holder["properties"].get(rule["key"]))
        if not isinstance(prop, dict):
            continue
        if "value" not in rule:
            found.append(f'{rule["in"]} {rule["key"]}')
            continue
        values = [prop.get("const"), *prop.get("enum", [])]
        for member in prop.get("anyOf", []):
            member = _resolve(defs, member)
            if isinstance(member, dict):
                values += [member.get("const"), *member.get("enum", [])]
        if rule["value"] in values:
            found.append(f'{rule["in"]} {rule["key"]} {rule["value"]}')
    return found


def test_every_rule_names_a_place_of_the_document():
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.common import shared_constants

    # The rules are the file's, whatever it holds.
    assert contracts.AUTK_NOT_RUN_YET == tuple(shared_constants.read("autkGrammar")["notRunYet"])
    for rule in (*contracts.AUTK_NOT_RUN_YET, *_STAND_IN_RULES):
        assert rule["in"] in _PLACES, rule
        # The full schema lets a document write it: the rule refuses a key of the grammar.
        assert _written(contracts.load_autk_schema(), rule), rule


@pytest.mark.parametrize("rules", ["the file's", "stand-ins"])
def test_the_schema_the_agents_read_lets_no_document_write_a_refused_key(rules, monkeypatch):
    from utk_curio.backend.app.agents.domain import contracts

    if rules == "stand-ins":
        monkeypatch.setattr(contracts, "AUTK_NOT_RUN_YET", _STAND_IN_RULES)
    schema = contracts.autk_schema_curio_runs(contracts.load_autk_schema())
    assert [where for rule in contracts.AUTK_NOT_RUN_YET for where in _written(schema, rule)] == []
    # Leaving them out leaves the rest: a GPGPU pass, a join, a map and a plot.
    assert {"compute", "data", "map", "plot"} <= set(contracts.autk_families(schema))
    types = schema["definitions"]["DataSourceSpec"]["properties"]["type"]["enum"]
    assert {"osm", "csv", "json", "geojson", "join"} <= set(types)


def test_the_schema_the_agents_read_holds_a_layout_and_links():
    """A node draws several views, arranged by ``layout`` and linked by
    ``links``, so the agents read both."""
    from utk_curio.backend.app.agents.domain import contracts

    schema = contracts.autk_schema_curio_runs(contracts.load_autk_schema())
    assert {"layout", "links"} <= set(contracts.autk_families(schema))
    for rule in _STAND_IN_RULES:
        assert _written(schema, rule), rule


#: A document of two views a node draws, arranged and linked.
LINKED_VIEWS = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": {"id": "city", "layerRefs": [{"dataRef": "input_0", "isPick": True}]},
    "plot": {"id": "heights", "dataRef": "input_0", "mark": "bar", "axis": ["height"], "events": ["brushX"]},
    "links": [{"source": "heights", "target": "city"}],
}


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_lets_no_reply_write_a_refused_key(flavor, monkeypatch):
    from utk_curio.backend.app.agents.application import reply_schemas as rs
    from utk_curio.backend.app.agents.domain import contracts

    # The schema a reply is held to is made once a process: made again here
    # with the stand-in rules, and again after them.
    rs.autk_reply_schema.cache_clear()
    monkeypatch.setattr(contracts, "AUTK_NOT_RUN_YET", _STAND_IN_RULES)
    try:
        reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
        found = [where for rule in contracts.AUTK_NOT_RUN_YET for where in _written(reply.schema, rule)]
        assert found == []
        # A refused key in a reply is not kept: the projection drops it.
        document = {"layout": {"type": "horizontal"}, "map": {"layerRefs": [{"dataRef": "input_0"}]}}
        encoded, dropped = reply.encode(document)
        assert dropped == ["$.layout"]
        assert json.loads(reply.decode(json.dumps(encoded))) == {"map": {"layerRefs": [{"dataRef": "input_0"}]}}
    finally:
        rs.autk_reply_schema.cache_clear()


RING = [[-87.64, 41.87], [-87.63, 41.87], [-87.63, 41.88], [-87.64, 41.87]]
LAYERS = [{"dataRef": "input_0"}]

#: A map that turns on autk-map's own editor of its regions, which a node
#: refuses, beside what a node runs of the same objects: the regions, the arrow
#: of a flow between them, and the trips that go along it.
MAP_WITH_THE_EDITOR = {
    "map": {
        "showUi": {"menu": False, "selection": True},
        "regions": [
            {"name": "West", "color": "#126a82", "ring": RING}, {"name": "East", "color": "#d95f02", "ring": RING},
        ],
        "flows": [{
            "name": "West to east", "color": "#0f172a", "from": "West", "to": "East",
            "a": [-87.635, 41.875], "b": [-87.615, 41.875],
        }],
        "flowData": {"dataRef": "input_1", "origin": ["olon", "olat"], "destination": ["dlon", "dlat"]},
        "layerRefs": LAYERS,
    },
}

#: The words the grammar's schema has for that editor.
_EDITOR_WORDS = re.compile(r"selection editor|selection: true", re.IGNORECASE)


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_offers_no_selection_editor_and_keeps_the_flows(flavor):
    """With the file's own rules: a reply cannot turn the editor on, one that
    does loses that key alone, its regions and flows kept whole, and no words
    of the schema tell of the editor."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs
    from utk_curio.backend.app.agents.domain import contracts

    assert _EDITOR_WORDS.search(json.dumps(contracts.load_autk_schema()))
    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    assert [where for rule in contracts.AUTK_NOT_RUN_YET for where in _written(reply.schema, rule)] == []
    encoded, dropped = reply.encode(MAP_WITH_THE_EDITOR)
    assert dropped == ["$.map.showUi.selection"]
    jsonschema.Draft202012Validator(reply.schema).validate(encoded)
    assert json.loads(reply.decode(json.dumps(encoded))) == {
        "map": {**MAP_WITH_THE_EDITOR["map"], "showUi": {"menu": False}},
    }
    said = _EDITOR_WORDS.search(json.dumps(reply.schema))
    assert said is None, said


def test_the_autark_skill_tells_of_no_selection_editor():
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    said = _EDITOR_WORDS.search(prompt_text("autark/SKILL.md"))
    assert said is None, said


#: The one color in which autk-map 5.0.0 draws the arrow of every flow, whatever
#: its ``color``, as the grammar's schema says.
_ONE_ARROW_COLOR = "0f172a"


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_says_that_an_arrow_takes_its_flows_color(flavor):
    """The autk-map a node draws with gives an arrow its flow's ``color``
    (vendor/autark/README.md), so the agents read that, and not the one color
    the grammar's schema tells of."""
    from utk_curio.backend.app.agents.application import reply_schemas as rs
    from utk_curio.backend.app.agents.domain import contracts

    color = contracts.load_autk_schema()["definitions"]["NamedFlowSpec"]["properties"]["color"]
    assert _ONE_ARROW_COLOR in color["description"]
    said = json.dumps(rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT).schema)
    assert _ONE_ARROW_COLOR not in said
    assert "Color of the flow's arrow" in said


@pytest.mark.parametrize("document, refused", [
    pytest.param({"map": {"flows": [{"name": "West to east", "from": "West", "to": "East", "a": RING[0], "b": RING[1]}],
                          "layerRefs": LAYERS}}, _ONE_ARROW_COLOR, id="a-flow-without-a-color"),
    pytest.param({"map": {"regions": {"name": "West"}, "layerRefs": LAYERS}}, "selection",
                 id="regions-that-are-no-list"),
    pytest.param({"map": {"showUi": {"layers": False}, "layerRefs": LAYERS}}, "selection",
                 id="a-showUi-of-another-key"),
    pytest.param({**LINKED_VIEWS, "links": [{"source": "heights", "target": "city", "action": "hide"}]}, "filter",
                 id="a-link-of-another-action"),
])
def test_the_document_check_names_no_key_or_value_a_node_refuses(document, refused, monkeypatch):
    """A document the schema refuses is told what is wrong by the schema the
    agents read, where the grammar's own names what a node refuses, or the one
    color of arrows that the autk-map of a node does not draw in."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.app.agents.domain import document_validation as dv

    verdict = dv.validate(AUTK, json.dumps(document))
    assert verdict["status"] == dv.STATUS_INVALID, verdict
    assert refused not in verdict["detail"], verdict
    # Told by the grammar's own schema, it reads of it.
    monkeypatch.setattr(contracts, "autk_schema_curio_runs", lambda schema: schema)
    assert refused in dv.validate(AUTK, json.dumps(document))["detail"]


@pytest.mark.parametrize("written, told", [
    pytest.param({"params": None}, "map.params: None is not of type 'array'", id="params"),
    pytest.param({"flowData": {**MAP_WITH_THE_EDITOR["map"]["flowData"], "tripSummary": None}},
                 "map.flowData.tripSummary: None is not of type 'object'", id="tripSummary"),
])
def test_the_document_check_refuses_a_refused_key_written_null(written, told):
    """The grammar's own schema says whether a document is one, and it holds
    the key: a map whose key is null is no map of the grammar's."""
    from utk_curio.backend.app.agents.domain import document_validation as dv

    verdict = dv.validate(AUTK, json.dumps({"map": {**written, "layerRefs": LAYERS}}))
    assert verdict["status"] == dv.STATUS_INVALID, verdict
    assert verdict["detail"].startswith(told), verdict


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_keeps_a_layout_and_links(flavor):
    """A node runs ``layout`` and ``links``, so a reply that writes them keeps
    them, whole, and fits the schema a provider holds it to."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    encoded, dropped = reply.encode(LINKED_VIEWS)
    assert dropped == []
    jsonschema.Draft202012Validator(reply.schema).validate(encoded)
    assert json.loads(reply.decode(json.dumps(encoded))) == LINKED_VIEWS


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_keeps_a_pass_that_writes_a_new_table_and_its_type(flavor):
    """A node runs a pass's ``outputTableName`` and ``layerType``, so a reply
    that writes them keeps them, whole."""
    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    document = {
        "compute": [{
            "dataRef": "input_0", "attributes": {"v": "properties.value"}, "wgslFunction": "return v * 2.0;",
            "outputColumnName": "twice", "outputTableName": "doubled", "layerType": "points",
        }],
        "map": {"layerRefs": [{"dataRef": "doubled", "getFnv": "twice"}]},
    }
    encoded, dropped = reply.encode(document)
    assert dropped == []
    assert json.loads(reply.decode(json.dumps(encoded))) == document


#: A document whose render pass writes the table its map draws: the towers
#: seen from each spot, in four directions, with the share of the sky.
RENDER_DOCUMENT = {
    "compute": [{
        "type": "render", "outputTableName": "sky",
        "layers": [{"id": "towers", "dataRef": "towers", "type": "buildings"}],
        "viewpoints": {"dataRef": "spots", "sampling": {"directions": 4, "pitchDeg": 45}},
        "aggregation": {"type": "classes", "includeBackground": True, "backgroundLayerType": "sky"},
        "tileSize": 64,
    }],
    "map": {"layerRefs": [{"dataRef": "sky", "getFnv": "compute.render.classes.sky"}]},
}


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_lets_a_reply_write_a_render_pass(flavor):
    """A node runs render passes, so the reply schema holds their branch: a
    reply that writes one fits the schema a provider holds it to, and decodes
    back whole."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    assert _written(reply.schema, {"in": "compute[]", "key": "type", "value": "render"})
    encoded, dropped = reply.encode(RENDER_DOCUMENT)
    assert dropped == []
    jsonschema.Draft202012Validator(reply.schema).validate(encoded)
    assert json.loads(reply.decode(json.dumps(encoded))) == RENDER_DOCUMENT


def test_the_autark_skill_says_what_a_render_pass_requires():
    """The autark skill tells a render pass apart from a GPGPU pass, with what
    each requires, and so does the shape a refusal names."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    text = prompt_text("autark/SKILL.md")
    render = next((line for line in text.splitlines() if line.startswith('  - "type": "render":')), None)
    assert render is not None, text
    for field in ("aggregation", "layers", "outputTableName", "viewpoints"):
        assert f'"{field}"' in render, render
    # The types a render layer is drawn as; a render pass draws no points.
    for layer_type in ("surface", "parks", "water", "roads", "buildings", "polygons", "polylines"):
        assert f'"{layer_type}"' in render, render
    assert '"points"' not in render, render
    compute = next(line for line in text.splitlines() if line.startswith('- "compute":'))
    assert "Every pass" not in compute, compute
    shape = contracts.render_autk_shape(contracts.load_autk_schema())
    assert '"type": "render"' in shape and '"viewpoints"' in shape, shape


def test_the_autark_skill_names_no_family_or_kind_a_node_refuses():
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    text = prompt_text("autark/SKILL.md")
    families = next(line for line in text.splitlines() if "A document names at least one of" in line)
    for rule in contracts.AUTK_NOT_RUN_YET:
        if rule["in"] == "":
            assert f'"{rule["key"]}"' not in families, rule
        elif rule["in"] == "data[]" and "value" in rule:
            assert f'- "{rule["value"]}":' not in text, rule
    compute = next(line for line in text.splitlines() if line.startswith('- "compute":'))
    for rule in contracts.AUTK_NOT_RUN_YET:
        if rule["in"] == "compute[]" and "value" not in rule:
            assert f'"{rule["key"]}"' not in compute, rule
    # What a node runs is still there.
    for family in ("compute", "data", "map", "plot"):
        assert f'"{family}"' in families
    assert '- "join":' in text


def test_the_autark_skill_says_which_links_a_node_does_not_run_yet():
    """autk-grammar 5.7.4's words on ``links`` tell of links between plots and
    of links that filter, which a node refuses (``plotToPlotLink`` and the
    ``notRunYet`` rule of ``"action": "filter"``), so the skill's line on a
    node's views names both."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    assert {"in": "links[]", "key": "action", "value": "filter"}.items() <= next(
        rule for rule in contracts.AUTK_NOT_RUN_YET if rule["in"] == "links[]"
    ).items()
    lines = prompt_text("autark/SKILL.md").splitlines()
    [views] = [line for line in lines if line.startswith("- A node draws every map and plot of its document")]
    assert "a node does not run yet a link from one plot to another" in views, views
    assert '"action" is "filter"' in views, views


#: A map whose buildings layer writes ``buildingsZeroHeight``, which a node
#: runs: autk-map raises the parts of its buildings that have no height at
#: random.
ZERO_HEIGHTS = {"map": {"layerRefs": [{"dataRef": "input_0", "buildingsZeroHeight": True}]}}


def test_a_buildings_layers_buildings_zero_height_is_in_what_the_agents_read():
    """autk-grammar draws the parts of a buildings layer that have no height at
    random heights (``buildingsZeroHeight``), and a node runs the key. So the
    schema the agents read, the autark skill and the reply schema, in both
    flavors, hold it, and a reply that writes it keeps it."""
    from utk_curio.backend.app.agents.application import reply_schemas as rs
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    schema = contracts.load_autk_schema()
    assert "buildingsZeroHeight" in contracts._definition(schema, "MapLayerSpec").get("properties", {})
    assert "buildingsZeroHeight" in json.dumps(contracts.autk_schema_curio_runs(schema))
    assert '"buildingsZeroHeight"' in prompt_text("autark/SKILL.md")
    for flavor in (rs.FLAVOR_CLOSED, rs.FLAVOR_STRICT):
        reply = rs.autk_reply_schema(flavor)
        assert "buildingsZeroHeight" in json.dumps(reply.schema), flavor
        encoded, dropped = reply.encode(ZERO_HEIGHTS)
        assert dropped == [], flavor
        assert json.loads(reply.decode(json.dumps(encoded))) == ZERO_HEIGHTS, flavor
