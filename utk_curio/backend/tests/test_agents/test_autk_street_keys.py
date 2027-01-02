"""The street sources and the marks of autk-grammar 5.7.7 reach Curio's agents
as an Autark node runs them.

A ``streets`` source cuts streets into pieces, a ``nearby`` one adds up what
lies near each and a ``corners`` one finds their corners, and a map layer's
``mark`` draws marks along them. So the ``autark`` skill says what each does and
how a mark is written, the reply schema a provider holds a reply to keeps every
key, in both flavors, and the agents' document check takes each field a widget
can leave empty, and refuses a key no run knows. The documents of every key are
those of ``autk-every-key.json``, which the check takes in
``test_autk_every_key_documents.py``. Everything is imported inside each test,
so a checkout without it fails each test on its own.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

AUTK = "curio.builtin/autk-grammar"
FIXTURE = (Path(__file__).resolve().parents[3] / "frontend" / "urban-workflows" / "src" / "tests" / "fixtures"
           / "autk-every-key.json")
MARKS = "a map of marks along streets and at their corners, by every key of a mark, of autk-grammar 5.7.7"
STREETS = "streets cut into blocks and into pieces, what is near them and their corners, in a workspace, of autk-grammar 5.7.7"


def _document(name: str) -> dict:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return next(case["document"] for section in ("views", "data") for case in fixture[section] if case["name"] == name)


def _marked(mark: dict, **layer) -> dict:
    return {"map": {"layerRefs": [{"dataRef": "input_0", "mark": mark, **layer}]}}


@pytest.mark.parametrize("flavor", ["closed", "strict"])
@pytest.mark.parametrize("name", [MARKS, STREETS], ids=["marks", "streets"])
def test_the_reply_schema_keeps_each_key(flavor, name):
    """A reply that writes the keys keeps them, whole, and fits the schema a provider holds it to."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    document = _document(name)
    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    encoded, dropped = reply.encode(document)
    assert dropped == []
    jsonschema.Draft202012Validator(reply.schema).validate(encoded)
    assert json.loads(reply.decode(json.dumps(encoded))) == document


@pytest.mark.parametrize("document", [
    pytest.param(_marked({"width": ""}), id="a-width"),
    pytest.param(_marked({"orientation": "perpendicular", "height": {"column": "", "domain": [0, 0], "range": [0, 15]}},
                         title="", color="", getFnv="", colorMapDomain=[], colorMapCategoryColors=[], selectFields=[]), id="a-column-and-its-colors"),
    pytest.param(_marked({"dash": ""}), id="dashes"),
    pytest.param(_marked({"method": "matrix", "cells": []}), id="a-grid"),
    pytest.param(_marked({"chart": {"type": "lines", "series": []}}), id="lines-of-values"),
    pytest.param(_marked({"chart": {"type": "ring", "columns": []}}), id="a-ring"),
    pytest.param({"data": [{"type": "streets", "dataRef": "input_0", "outputTableName": "pieces", "density": ""}]}, id="a-density"),
])
def test_the_document_check_takes_what_a_widget_leaves_empty(document):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    assert dv.validate(AUTK, json.dumps(document)) == {"status": dv.STATUS_VALID}


@pytest.mark.parametrize("document, says", [
    pytest.param(_marked({"heigth": "calls"}), "map.layerRefs[0].mark: 'heigth' is not one of", id="a-key-of-a-mark"),
    pytest.param(_marked({"chart": {"type": "ring"}}), 'map.layerRefs[0].mark.chart: missing "columns"', id="a-ring-of-nothing"),
    pytest.param({"data": [{"type": "streets", "dataRef": "input_0", "outputTableName": "pieces", "midle": 0.6}]},
                 "data[0]: 'midle' is not one of", id="a-key-of-a-source"),
])
def test_the_document_check_refuses_what_no_run_knows(document, says):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    verdict = dv.validate(AUTK, json.dumps(document))
    assert verdict["status"] == dv.STATUS_INVALID, verdict
    assert says in verdict["detail"], verdict["detail"]


def test_the_autark_skill_says_what_the_street_sources_do_and_how_a_mark_is_written():
    """Every key of a mark and every kind of chart, in the schema's words, and
    that a node finds the tables of its input for each source."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    schema = contracts.load_autk_schema()
    text = prompt_text("autark/SKILL.md")
    lines = text.splitlines()
    for source, keys in {"streets": ("at", "density", "middle"), "nearby": ("distance", "nearest", "around", "sum"), "corners": ("mean",)}.items():
        [line] = [line for line in lines if line.startswith(f'  - "{source}": ')]
        assert all(f'"{key}"' in line for key in keys), line
    [mark] = [at for at, line in enumerate(lines) if line.startswith('    - "mark": ')]
    assert 'Two layers of one table need a "title" each.' in lines[mark], lines[mark]
    under = [line for line in lines[mark + 1:] if line.startswith("      ")]
    for key, field in contracts._definition(schema, "MarkSpec")["properties"].items():
        assert f'      - "{key}": {field["description"]}' in under, key
    assert any(line.startswith('        - "ring": ') and line.endswith('Requires "columns".') for line in under), under
    assert ('A "nearby", a "streets", a "corners", an "update" and a "drop" read a table of the node\'s input as a "join" does, '
            'and the node hands on a table a "nearby" or an "update" changed;') in text
    assert '"[!! input_1:*roads !!]" is the layer named "roads", or whose name ends in "_roads".' in text


def test_the_skill_says_none_of_a_mark_of_a_grammar_without_one():
    import copy

    from utk_curio.backend.app.agents.domain import contracts

    schema = copy.deepcopy(contracts.load_autk_schema())
    del contracts._definition(schema, "MapLayerSpec")["properties"]["mark"]
    assert '- "mark": ' not in contracts.render_autk_region(schema, "Autark")
