"""The backend reads which inputs an Autark document draws as map tiles as the
node does.

``contracts.autk_map_tiles``, ``autk_map_tiles_only`` and
``autk_map_tiles_problem`` run the "mapTiles" cases of
``contracts/autkGrammar.cases.json``, which
``src/tests/contracts/autkGrammarMapTiles.test.ts`` runs through the node's own
``autkMapTiles``, ``autkMapTilesOnly`` and ``autkMapTilesProblem``: the maps
whose basemap names an input, the inputs named nowhere else, and the sentence a
document is told whose basemap names an input its node does not have. The files
are read inside each test, so a checkout without them fails each test on its
own.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

CONTRACTS = (
    Path(__file__).resolve().parents[3]
    / "frontend" / "urban-workflows" / "src" / "contracts"
)
CASES_FILE = CONTRACTS / "autkGrammar.cases.json"
SHARED_FILE = CONTRACTS / "autkGrammar.json"


def _cases():
    if not CASES_FILE.is_file():
        return [pytest.param(None, id="cases-file-missing")]
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8")).get("mapTiles", [])
    return [pytest.param(case, id=case["name"]) for case in cases] or [pytest.param(None, id="no-map-tiles-cases")]


def test_the_cases_cover_both_answers_of_each_question():
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8")).get("mapTiles", [])
    assert any(not case["draws"] for case in cases)
    assert any(len(case["draws"]) > 1 for case in cases)
    assert any(case["draws"] and not case["only"] for case in cases)
    assert any(case["only"] for case in cases)
    said = [case["says"] for case in cases if case["says"] is not None]
    assert 0 < len(said) < len(cases)


@pytest.mark.parametrize("case", _cases())
def test_the_maps_that_draw_an_input_as_map_tiles_are_the_nodes(case):
    assert case is not None, f"{CASES_FILE} holds no map tiles cases"
    from utk_curio.backend.app.agents.domain import contracts

    assert contracts.autk_map_tiles(case["spec"]) == case["draws"]


@pytest.mark.parametrize("case", _cases())
def test_the_inputs_only_a_basemap_names_are_the_nodes(case):
    assert case is not None, f"{CASES_FILE} holds no map tiles cases"
    from utk_curio.backend.app.agents.domain import contracts

    before = copy.deepcopy(case["spec"])
    assert contracts.autk_map_tiles_only(case["spec"]) == case["only"]
    assert case["spec"] == before


@pytest.mark.parametrize("case", _cases())
def test_a_document_is_told_what_the_node_tells_it_of_an_input_it_lacks(case):
    assert case is not None, f"{CASES_FILE} holds no map tiles cases"
    from utk_curio.backend.app.agents.domain import contracts

    said = contracts.autk_map_tiles_problem(case["spec"], case["inputs"])
    assert said == case["says"]
    # Whatever the document, the sentence is the file's.
    if said is not None:
        template = json.loads(SHARED_FILE.read_text(encoding="utf-8"))["mapTilesInputMissing"]
        shape = "^" + re.sub(r"\\\{\w+\\\}", ".*", re.escape(template)) + "$"
        assert re.match(shape, said), said


def test_a_name_is_read_in_the_digits_an_inputs_name_is_written_in():
    """A digit of another script is no digit of an input's name, on either
    side, though a pattern's ``\\d`` takes one in Python."""
    from utk_curio.backend.app.agents.domain import contracts

    def view(template: str) -> dict:
        return {"basemap": {"source": {"urlTemplate": template, "attribution": ""}}}

    assert contracts.autk_map_tiles_input(view("input_12")) == "input_12"
    assert contracts.autk_map_tiles_input(view("input_" + chr(0x0661))) is None


def test_what_is_no_map_draws_no_map_tiles():
    from utk_curio.backend.app.agents.domain import contracts

    for nothing in (None, "input_0", 3, [], {}):
        assert contracts.autk_map_tiles_input(nothing) is None
        assert contracts.autk_map_tiles(nothing) == []
        assert contracts.autk_map_tiles_only(nothing) == []
