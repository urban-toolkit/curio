"""A map asks an input for a layer by its kind, ``[!! input_1:*roads !!]``,
and a circle that may stay empty can lack what the map asks of it.

What the chips of such a document write (``code_references.asked_text``) the
node's run finds among the layers that came, or leaves out
(``contracts/autkGrammar.ts`` ``withLayersFound``). The agents' document check
reads a document as the run does (``contracts.with_layers_found``), held to the
node by the cases in ``autkGrammar.cases.json``. Everything is imported inside
each test, so a checkout without it fails each test on its own.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

AUTK = "curio.builtin/autk-grammar"
CASES_FILE = (Path(__file__).resolve().parents[3] / "frontend" / "urban-workflows" / "src" / "contracts"
              / "autkGrammar.cases.json")


def _cases() -> list:
    return json.loads(CASES_FILE.read_text(encoding="utf-8")).get("asked") or [{"name": "no-cases"}]


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_a_map_finds_the_layers_it_asks_for_as_its_node_does(case):
    from utk_curio.backend.app.agents.domain import contracts

    def layers_of(position, workspace):
        if case["layers"] is None:
            return None
        return [layer for layer in case["layers"].get(str(position), []) if layer.get("workspace") == workspace]

    document = copy.deepcopy(case["spec"])
    assert contracts.with_layers_found(document, layers_of) == {
        "document": case["runs"], "missing": case["missing"], "unread": case["unread"]}
    assert document == case["spec"]


#: A map of marks over what a city has, as a node with a circle for one that may stay empty writes it.
MARKS = {"dataRef": "input_0", "title": "Bars", "mark": {"method": "rect", "orientation": "perpendicular", "height": "calls"}}


def _map(*asked: str) -> dict:
    return {"map": {"basemap": {"source": "osmLight"}, "layerRefs": [*({"dataRef": text} for text in asked), MARKS]}}


def _arriving(*names: str):
    from utk_curio.backend.app.execution import autk_spec_kind

    tables = {(None, name) for name in names}
    return autk_spec_kind.Arriving(autk_spec_kind.in_order(tables), tables)


@pytest.mark.parametrize("document, arriving", [
    pytest.param(_map("input_?:*surface", "input_?:*roads"), None, id="with-nothing-on-the-circle"),
    pytest.param(_map("input_1?:*surface", "input_1:*roads"), None, id="with-layers-nobody-knows-yet"),
    pytest.param(_map("input_1?:*surface", "input_1?:*water", "input_1:*roads"), ("input_0", "town_surface", "town_roads"),
                 id="with-a-city-that-has-no-water"),
    pytest.param(_map("[!! input_1:*surface !!]"), None, id="with-its-chips-as-they-are-written"),
])
def test_the_document_check_takes_a_map_that_asks_for_layers(document, arriving):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    known = {"arriving": _arriving(*arriving)} if arriving else {}
    assert dv.validate(AUTK, json.dumps(document), **known) == {"status": dv.STATUS_VALID}


@pytest.mark.parametrize("tables, names", [
    pytest.param(("pieces", "input_1_input_0"), (), id="by-the-documents-above"),
    pytest.param(("pieces", "input_1"), ("input_0", "input_1_input_0"), id="by-what-its-page-says"),
])
def test_a_layer_asked_for_by_another_circles_number_is_the_one_that_came(tables, names):
    """A node above changed its ``input_0`` in place, and hands it on so: the
    check finds it on the circle it is asked of, under the name the map calls
    it, and on no other."""
    from utk_curio.backend.app.agents.domain import document_validation as dv
    from utk_curio.backend.app.execution import autk_spec_kind

    arriving = autk_spec_kind.Arriving([(None, name) for name in tables], {(None, name) for name in (*tables, *names)}, numbered=True)

    def checked(asked):
        return dv.validate(AUTK, json.dumps({"map": {"layerRefs": [{"dataRef": asked}]}}), arriving=arriving)

    assert checked("input_1?:input_0") == {"status": dv.STATUS_VALID}
    assert checked("input_2?:input_0")["status"] == checked("input_1?:corners")["status"] == dv.STATUS_INVALID
    # Of a circle that may not stay empty, a layer that is not there is told beside it.
    told = checked("input_1:*roads")["detail"]
    assert "input_1 has no layer *roads. Its layers are " in told and "input_0." in told, told


def test_the_document_check_says_which_layers_there_are_when_one_is_missing():
    """Of a circle that may not stay empty, in the words of a missing layer."""
    from utk_curio.backend.app.agents.domain import document_validation as dv

    verdict = dv.validate(AUTK, json.dumps(_map("input_1:*roads")), arriving=_arriving("town_parks", "town_surface"))
    assert verdict["status"] == dv.STATUS_INVALID
    assert "[!! input_1:*roads !!]: input_1 has no layer *roads. Its layers are town_parks, town_surface." in verdict["detail"]


def test_a_map_with_nothing_left_to_draw_is_refused_as_one_with_no_layer():
    from utk_curio.backend.app.agents.domain import document_validation as dv

    empty = {"map": {"layerRefs": [{"dataRef": "input_?:*roads"}]}}
    verdict = dv.validate(AUTK, json.dumps(empty))
    assert verdict["status"] == dv.STATUS_INVALID
    assert verdict["detail"] == dv.validate(AUTK, json.dumps({"map": {"layerRefs": []}}))["detail"]
