"""The backend tells the maps whose tiles people select as the node does.

``contracts.autk_tile_picks`` runs the "tilePicks" cases of
``contracts/autkGrammar.cases.json``, which
``src/tests/contracts/autkGrammarTilePicks.test.ts`` runs through the node's own
``autkTilePicks``: the maps of a document whose basemap takes the picks, and the
zoom of the tiles a selection holds.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain import contracts

CASES = json.loads((
    Path(__file__).resolve().parents[3] / "frontend" / "urban-workflows" / "src" / "contracts" / "autkGrammar.cases.json"
).read_text(encoding="utf-8"))["tilePicks"]


def test_the_cases_cover_both_answers_several_maps_and_a_zoom_left_to_the_source():
    picks = [case["picks"] for case in CASES]

    assert [] in picks
    assert any(len(listed) > 1 for listed in picks)
    assert any(pick["index"] > 0 for listed in picks for pick in listed)
    assert any(pick["zoom"] is None for listed in picks for pick in listed)


@pytest.mark.parametrize("case", [pytest.param(case, id=case["name"]) for case in CASES])
def test_the_maps_whose_tiles_people_select_are_the_nodes(case):
    before = copy.deepcopy(case["spec"])

    assert contracts.autk_tile_picks(case["spec"]) == case["picks"]
    assert case["spec"] == before


@pytest.mark.parametrize("nothing", [
    None, "input_0", 3, [], {}, {"map": None}, {"map": "city"}, {"map": [None, 3]},
    {"map": {"basemap": "osm", "layerRefs": []}}, {"map": {"basemap": {"isPick": 1}, "layerRefs": []}},
])
def test_what_draws_no_map_or_no_tiles_to_select_has_none(nothing):
    assert contracts.autk_tile_picks(nothing) == []


@pytest.mark.parametrize("zoom", [float("inf"), float("nan"), 18.5, True, "19", None])
def test_a_pick_zoom_that_is_no_whole_number_is_not_known(zoom):
    document = {"map": {"basemap": {"source": {"urlTemplate": "input_0"}, "isPick": True, "pickZoom": zoom},
                        "layerRefs": []}}

    assert contracts.autk_tile_picks(document) == [{"index": 0, "zoom": None}]


@pytest.mark.parametrize("written, table", [
    ("buildings", "buildings"), (" input_0 ", "input_0"), ("[!! input_0 !!]", "input_0"),
    ("[!!input_12!!]", "input_12"), ("[!! input 3 !!]", "input_3"),
    ("", None), ("  ", None), ("[!!  !!]", None), (None, None), (3, None), ({"dataRef": "input_0"}, None),
])
def test_a_table_is_named_by_its_name_or_by_its_chip(written, table):
    assert contracts.autk_table_named(written) == table
