"""Playwright E2E: Vega-Lite charts that filter their rows by one another's selections (#1329).

Three charts of the same six units. Each draws only the units selected in the
others, and all of them while nothing is selected, so its axis moves at each
selection. One test per kind of axis.

With an interaction edge between every two of them, they are brushed in turn:

* each brush shows in the other two charts, in place of the one before it;
* a chart whose axis moved keeps its own brush, over the units it still draws;
* once nobody brushes, the charts rest.

Vega-Lite says a brush again when its axis moves, or takes it off an axis of
categories. So a chart answered a brush made in another, and the others went
back to an older selection, or to none.

Linked through a Data Pool, which marks what one brush picks for all three:

* a chart keeps the units it draws while it is brushed, and brushed again;
* a click beside its brush takes that off, and brings every unit back.

The chart filtered its own units by its own brush, so the first unit a drag
reached was soon alone in it, and no brush could reach another.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_filtering_charts_linked_in_pairs_e2e.py -v
"""

from __future__ import annotations

import json
import time
from itertools import combinations
from typing import TYPE_CHECKING

import pytest

from .test_brush_stays_on_a_resize_e2e import (
    BRUSHED_CHARTS,
    UNITS,
    UNITS_CODE,
    UNITS_ID,
    VEGA,
    _brush,
    _open,
    _under_brush,
    _units,
)
from .test_keyed_selection_between_charts_e2e import _edge, _interaction, _node
from .test_vega_fixed_size_e2e import _KEEP_VEGA_VIEWS_INIT
from .utils import INTERACTION_VIEWPORT, assert_in_view

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

FIRST, SECOND, THIRD = CHARTS = ["filters-first", "filters-second", "filters-third"]
POOL_ID = "filters-pool"

#: Keeps the units selected in a linked chart, or all of them while none is.
ONLY_THE_SELECTED = [
    {"calculate": "datum.interacted === '1' ? 1 : 0", "as": "lit"},
    {"joinaggregate": [{"op": "max", "field": "lit", "as": "any_lit"}]},
    {"filter": "datum.any_lit === 0 || datum.lit === 1"},
]


def _spec(axis: str, behind_a_pool: bool = False) -> dict:
    name = f"Charts that filter over a {axis} axis" + (" behind a Data Pool" if behind_a_pool else "")
    chart = json.dumps({"transform": ONLY_THE_SELECTED, **BRUSHED_CHARTS[axis]}, indent=2)
    places = [(650, 0), (650, 500), (1300, 0)]
    links = [(node_id, POOL_ID) for node_id in CHARTS] if behind_a_pool else combinations(CHARTS, 2)
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": [
            _node(UNITS_ID, "curio.builtin/data-loading", 0, 0, UNITS_CODE),
            *([_node(POOL_ID, "curio.builtin/data-pool", 0, 500, "")] if behind_a_pool else []),
            *(_node(node_id, VEGA, x, y, chart) for node_id, (x, y) in zip(CHARTS, places)),
        ],
        "edges": [
            *([_edge(UNITS_ID, POOL_ID)] if behind_a_pool else []),
            *(_edge(POOL_ID if behind_a_pool else UNITS_ID, node_id) for node_id in CHARTS),
            *(_interaction(one, other) for one, other in links),
        ],
    }}


def _drawn(page) -> dict[str, list[str]]:
    """The units each chart draws."""
    return {node_id: [mark["datum"]["unit"] for mark in _units(page, node_id)] for node_id in CHARTS}


def _wait_until_drawn(page, expected: dict[str, list[str]], what: str) -> None:
    """Until each chart draws just the units *expected* of it, and its marks stand still."""
    before, deadline = None, time.monotonic() + 30
    while time.monotonic() < deadline:
        places = [_units(page, node_id) for node_id in CHARTS]
        if _drawn(page) == expected and places == before:
            return
        before = places
        page.wait_for_timeout(250)
    assert _drawn(page) == expected, f"{what}: the charts draw {_drawn(page)}, not {expected}"


@pytest.mark.parametrize("axis", ["category", "number"])
def test_each_brush_shows_in_the_other_charts_and_then_they_rest(
    app_frontend: "FrontendPage", current_server: str, page, axis: str,
):
    page.add_init_script(_KEEP_VEGA_VIEWS_INIT)
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _open(page, app_frontend, current_server, _spec(axis), CHARTS, f"filtering_{axis}")
    _wait_until_drawn(page, dict.fromkeys(CHARTS, UNITS), "Before any brush")

    _brush(page, FIRST, ["B", "C", "D", "E"], UNITS)
    _wait_until_drawn(
        page, {FIRST: UNITS, SECOND: ["B", "C", "D", "E"], THIRD: ["B", "C", "D", "E"]}, "After a brush in the first chart",
    )

    _brush(page, SECOND, ["C", "D"], ["B", "C", "D", "E"])
    _wait_until_drawn(
        page, {FIRST: ["C", "D"], SECOND: ["B", "C", "D", "E"], THIRD: ["C", "D"]}, "After a brush in the second chart",
    )

    _brush(page, THIRD, ["C"], ["C", "D"])
    newest = {FIRST: ["C"], SECOND: ["C"], THIRD: ["C", "D"]}
    _wait_until_drawn(page, newest, "After a brush in the third chart")

    # Nobody brushes for a second: no chart answers another.
    page.wait_for_timeout(1000)
    assert _drawn(page) == newest, f"nobody brushed again, but the charts draw {_drawn(page)}, not {newest}"
    under = {node_id: _under_brush(page, node_id) for node_id in CHARTS}
    assert under == dict.fromkeys(CHARTS, ["C"]), f"the brushes are drawn over {under}"


@pytest.mark.parametrize("axis", ["category", "number"])
def test_a_chart_behind_a_data_pool_keeps_its_units_while_it_is_brushed(
    app_frontend: "FrontendPage", current_server: str, page, axis: str,
):
    page.add_init_script(_KEEP_VEGA_VIEWS_INIT)
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _open(page, app_frontend, current_server, _spec(axis, behind_a_pool=True), CHARTS, f"filtering_pool_{axis}")
    everything = dict.fromkeys(CHARTS, UNITS)
    _wait_until_drawn(page, everything, "Before any brush")

    _brush(page, FIRST, ["B", "C", "D", "E"], UNITS)
    _wait_until_drawn(
        page, {FIRST: UNITS, SECOND: ["B", "C", "D", "E"], THIRD: ["B", "C", "D", "E"]}, "After a brush in the first chart",
    )

    _brush(page, SECOND, ["C", "D"], ["B", "C", "D", "E"])
    _wait_until_drawn(
        page, {FIRST: ["C", "D"], SECOND: ["B", "C", "D", "E"], THIRD: ["C", "D"]}, "After a brush in the second chart",
    )

    # The press takes the second chart's brush off, so nothing is selected until the drag goes on.
    pressed = {**everything, SECOND: ["B", "C", "D", "E"]}
    _brush(
        page, SECOND, ["B"], ["B", "C", "D", "E"],
        once_pressed=lambda: _wait_until_drawn(page, pressed, "With the pointer down in the second chart"),
    )
    _wait_until_drawn(
        page, {FIRST: ["B"], SECOND: ["B", "C", "D", "E"], THIRD: ["B"]}, "After another brush in the second chart",
    )
    assert _under_brush(page, SECOND) == ["B"], f"the second chart's brush is drawn over {_under_brush(page, SECOND)}"

    beside = next(mark for mark in _units(page, SECOND) if mark["datum"]["unit"] == "D")
    page.mouse.click(*assert_in_view(page, beside["x"], beside["y"], "unit D's mark, beside the second chart's brush"))
    _wait_until_drawn(page, everything, "After a click that takes the brush off")
