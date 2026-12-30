"""A shade pass reaches Curio's agents as an Autark node runs it.

A ``shade`` pass measures where buildings cast shade and for how long, over a
table of the sun's steps: on the open ground of areas, as rows or as a raster's
cells, along lines, at points, or on the walls and roofs of buildings, and says
which buildings cast it. So the ``autark`` skill says how one is written and
what it gives, the reply schema a provider holds a reply to keeps each of its
keys, in both flavors, and the agents' document check takes each, and refuses,
in the grammar's words or the schema's, the mistakes below as the grammar's run
does. The cases of keys that do not go together, and of a column of ids that a
widget left empty, are the page's too (``autkGrammar.cases.json``,
``shadePasses`` and ``emptyIds``), which runs the grammar on them.
What hangs on the rows, such as a sun that is never up, the run alone tells.
Everything is imported inside each test, so a checkout without it fails each
test on its own.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

AUTK = "curio.builtin/autk-grammar"
CASES_FILE = (
    Path(__file__).resolve().parents[4] / "utk_curio" / "frontend" / "urban-workflows" / "src" / "contracts"
    / "autkGrammar.cases.json"
)

LAYER = {"id": "city", "dataRef": "input_0", "type": "buildings", "objectIdProperty": "building_id"}
WITHOUT_ID = {key: value for key, value in LAYER.items() if key != "objectIdProperty"}


def _on(strategy: dict, **more) -> dict:
    return {"dataRef": "input_2", "strategy": strategy, **more}


SHADE = {
    "type": "shade", "outputTableName": "shade", "layers": [LAYER], "sun": {"dataRef": "input_1"},
    "receivers": _on({"type": "inside", "spacing": 4}),
}

#: Documents that write the pass's keys, a few to a document.
DOCUMENTS = {
    "areas, by a column of the sun's table with its own names and days apart": {"compute": [{
        **SHADE, "by": "month",
        "sun": {"dataRef": "sun", "workspace": "autk", "tolerance": 2, "azimuth": "bearing", "elevation": "height", "minutes": "length", "day": "date"},
    }]},
    "cells drawn on a map by one measure": {
        "compute": [{**SHADE, "receivers": _on({"type": "cells", "spacing": 2}), "measures": ["shade_minutes", "shade_share"], "resolution": 2048}],
        "map": {"layerRefs": [{"dataRef": "shade", "getFnv": "shade_minutes"}, {"dataRef": "input_0"}]},
    },
    "streets, windows and buildings, under taller ones": {"compute": [
        {**SHADE, "receivers": _on({"type": "along", "spacing": 5}), "layerType": "roads", "writeBack": True},
        {**SHADE, "outputTableName": "faces", "receivers": _on({"type": "points", "normal": "normal"})},
        {**SHADE, "outputTableName": "walls", "workspace": "east", "layers": [{**LAYER, "heightScale": 1.5}],
         "receivers": _on({"type": "surfaces", "spacing": 8}, objectIdProperty="building_id")},
    ]},
    "who casts the shade": {"compute": [{**SHADE, "aggregation": {"type": "casters", "rule": "nearest", "points": 500}}]},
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


def test_the_autark_skill_says_how_a_pass_is_written_and_what_it_gives():
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    schema = contracts.load_autk_schema()
    [line] = [row for row in prompt_text("autark/SKILL.md").splitlines() if row.startswith('  - "type": "shade": ')]
    [pass_] = contracts._compute_passes(schema)["shade"][1]
    strategies = contracts._definition(schema, "ShadeStrategySpec")["properties"]["type"]["enum"]
    assert set(strategies) == {"cells", "inside", "along", "points", "surfaces"}
    measures = contracts._definition(schema, "ShadeMeasure")["enum"]
    assert len(measures) == 4
    written = [*(name for name in pass_["required"] if name != "type"), *strategies, *measures]
    for word in [*written, "azimuth", "elevation", "minutes", "day", "objectIdProperty", "normal", "by", "aggregation", "casters", "measures"]:
        assert f'"{word}"' in line, (word, line)
    # The systems its tables come in, each its own, and where rows without shapes go.
    assert "Each table can be in degrees, in meters or in feet, whatever the others are in" in line and "which a chart draws and no map" in line, line


def test_the_skill_says_none_of_it_of_a_grammar_without_the_pass():
    from utk_curio.backend.app.agents.domain import contracts

    schema = contracts.load_autk_schema()
    union = contracts._definition(schema, "ComputeSpec")
    union["anyOf"] = [member for member in union["anyOf"] if "Shade" not in json.dumps(member)]
    lines = contracts.render_autk_region(schema, "Autark").splitlines()
    assert [line for line in lines if line.startswith('  - "type": "shade"')] == []
    assert any(line.startswith('  - "type": "impact"') for line in lines)


def _cases(section: str) -> list:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))[section] if CASES_FILE.is_file() else []


@pytest.mark.parametrize("case", _cases("emptyIds"), ids=lambda case: case["name"])
def test_a_column_of_ids_left_empty_names_none(case):
    """As the node runs it, and so the check takes what the node runs, and refuses in its words what needs a column."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.app.agents.domain import document_validation as dv

    came = json.dumps(case["spec"])
    assert contracts.without_empty_ids(case["spec"]) == case["runs"]
    assert json.dumps(case["spec"]) == came
    result = dv.validate(AUTK, came)
    if case["says"] is None:
        assert result == {"status": dv.STATUS_VALID}
    else:
        assert result["status"] == dv.STATUS_INVALID and case["says"] in result["detail"], result


@pytest.mark.parametrize("case", _cases("shadePasses"), ids=lambda case: case["name"])
def test_the_document_check_refuses_keys_that_do_not_go_together_in_the_grammars_words(case):
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.app.agents.domain import document_validation as dv

    assert contracts.autk_grammar_refusal(case["spec"]) == case["says"]
    result = dv.validate(AUTK, json.dumps(case["spec"]))
    assert result["status"] == dv.STATUS_INVALID and case["says"] in result["detail"], result


@pytest.mark.parametrize("more, said", [
    pytest.param({"layers": [{**LAYER, "type": "roads"}]}, "compute[0].layers[0].type", id="roads-that-cast-shade"),
    pytest.param({"receivers": _on({"type": "inside"})}, "compute[0].receivers.strategy", id="ground-with-no-spacing"),
    pytest.param({"receivers": _on({"type": "grid", "spacing": 4})}, "compute[0].receivers.strategy", id="a-way-to-measure-it-does-not-have"),
    pytest.param({"receivers": _on({"type": "surfaces"})}, "compute[0].receivers", id="walls-of-buildings-without-ids"),
    pytest.param({"measures": ["shade_hours"]}, "compute[0].measures[0]", id="a-measure-it-does-not-have"),
    pytest.param({"measures": []}, "compute[0].measures", id="no-measure"),
    pytest.param({"sun": {"dataRef": "input_1", "tolerance": -1}}, "compute[0].sun.tolerance", id="a-tolerance-below-zero"),
    pytest.param({"layers": [{**LAYER, "heightScale": 0}]}, "compute[0].layers[0].heightScale", id="buildings-of-no-height"),
    pytest.param({"resolution": 4}, "compute[0].resolution", id="a-picture-too-coarse"),
    pytest.param({"layers": [WITHOUT_ID], "outputTableName": None}, "compute[0]", id="no-table-to-write"),
])
def test_the_document_check_refuses_a_mistake_as_the_run_does(more, said):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    written = {key: value for key, value in {**SHADE, **more}.items() if value is not None}
    result = dv.validate(AUTK, json.dumps({"compute": [written]}))
    assert result["status"] == dv.STATUS_INVALID and said in result["detail"], result
