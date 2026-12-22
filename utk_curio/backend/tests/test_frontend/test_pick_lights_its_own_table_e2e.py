"""Playwright E2E: a pick by row on one table of an Autark map, in the tabs of a Simple View linked straight to it, with no Data Pool (#1329).

A loader returns two tables of six rows: a square per unit, and a smaller one in
the middle of each, "other 1" to "other 6". An Autark map draws the units'
squares, picked by row, since its document names no ``selectFields``, and a
Simple View shows a tab per table. A double click on the square in the middle
of the map, unit 103's, lights 103's row in the units' tab, and:

- nothing in the other tab, whose row at 103's place is "other 3";
- 103's row in the tab of a table that holds the same rows: the one a compute
  pass of the map writes from the units' and the map draws in place of theirs.

Fails without a WebGPU adapter.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_pick_lights_its_own_table_e2e.py -v
"""

from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_keyed_selection_between_charts_e2e import (
    AUTARK, NAMES, UNITS, UNITS_CODE, _edge, _interaction, _node, _open,
)
from .test_selection_tags_e2e import _UNSCROLL_JS
from .utils import assert_autark_map_drawn, assert_in_view, frame_node, mark_point, node_locator

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

ROWS_ID = "own-table-rows"
MAP_ID = "own-table-map"
VIEW_ID = "own-table-view"
#: The loader's tables, in the order it returns them, which the view's tabs keep.
OTHERS, SQUARES = TABLES = ["others", "squares"]
#: The table the map's pass writes from the units', which the map hands on after them.
DOUBLED = "squares_doubled"
#: The unit in the middle of the map, and its row's place in both tables.
PICKED = 103
PLACE = UNITS.index(PICKED)

# The units' squares, and the smaller ones under them, so a pick finds the unit's.
TABLES_CODE = UNITS_CODE.replace("return gpd.GeoDataFrame(", "squares = gpd.GeoDataFrame(") + (
    "\n"
    "others = gpd.GeoDataFrame(\n"
    '    {"label": [f"other {i + 1}" for i in range(len(units))]},\n'
    "    geometry=[square(u).centroid.buffer(0.1 * size).envelope for u in units],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
    'return {"others": others, "squares": squares}\n'
)

TABLES_MAP = json.dumps({"map": {"layerRefs": [
    {"dataRef": OTHERS},
    {"dataRef": SQUARES, "getFnv": "height", "getFnvType": "quantitative",
     "colorMapInterpolator": "interpolateViridis", "isPick": True},
]}}, indent=2)


DOUBLED_MAP = json.dumps({
    "compute": [{"dataRef": SQUARES, "attributes": {"h": "height"}, "wgslFunction": "return h * 2.0;",
                 "outputColumnName": "doubled", "outputTableName": DOUBLED, "layerType": "polygons"}],
    "map": {"layerRefs": [{"dataRef": DOUBLED, "getFnv": "compute.doubled", "getFnvType": "quantitative",
                           "colorMapInterpolator": "interpolateViridis", "isPick": True}]},
}, indent=2)


def _spec(name: str, document: str, feeds_the_view: str) -> dict:
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": [
            _node(ROWS_ID, "curio.builtin/data-loading", 0, 0, TABLES_CODE),
            _node(MAP_ID, AUTARK, 650, 0, document),
            _node(VIEW_ID, "curio.builtin/vis-simple", 1300, 0, ""),
        ],
        "edges": [_edge(ROWS_ID, MAP_ID), _edge(feeds_the_view, VIEW_ID), _interaction(MAP_ID, VIEW_ID)],
    }}


class _Tabs:
    """The view's tabs, *tables* in order, and the rows of the open one."""

    def __init__(self, page, tables: list[str]):
        view = node_locator(page, VIEW_ID)
        self.page, self.tables = page, tables
        self.tabs = view.locator('[data-testid="simple-view-tabs"] .nav-link')
        self.rows = view.locator('table[aria-label="tabular preview"] tbody tr')
        self.lit = view.locator('table[aria-label="tabular preview"] tbody tr[data-curio-lit="true"]')
        expect(self.tabs).to_have_text(tables, timeout=60000)

    def open(self, table: str, at_the_place: str) -> None:
        self.page.evaluate(_UNSCROLL_JS, VIEW_ID)
        frame_node(self.page, VIEW_ID)
        self.tabs.nth(self.tables.index(table)).click()
        expect(self.rows).to_have_count(len(UNITS))
        expect(self.rows.nth(PLACE)).to_contain_text(at_the_place)


def _pick_the_unit(page) -> None:
    """A double click on the square in the middle of the map."""
    assert_autark_map_drawn(page, MAP_ID, timeout=60000)
    page.evaluate(_UNSCROLL_JS, MAP_ID)
    frame_node(page, MAP_ID)
    point = mark_point(page, f"#autk-grammar-map-{MAP_ID}", (0.5, 0.5))
    assert point, "the map shows no square in its middle"
    page.mouse.dblclick(*assert_in_view(page, point["x"], point["y"], f"unit {PICKED}'s square"))


def test_a_pick_on_one_table_of_a_map_lights_no_row_of_its_other_table(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _open(page, app_frontend, current_server, username=f"own_table_{uuid.uuid4().hex[:10]}",
          spec=_spec("A pick lights its own table", TABLES_MAP, ROWS_ID), autark=True)
    view = _Tabs(page, TABLES)
    _pick_the_unit(page)

    view.open(SQUARES, NAMES[PICKED])
    expect(view.lit).to_have_count(1, timeout=30000)
    expect(view.lit).to_contain_text(NAMES[PICKED])

    view.open(OTHERS, f"other {PLACE + 1}")
    expect(view.lit).to_have_count(0)

    # The pick still stands: the units' tab, opened again, shows it.
    view.open(SQUARES, NAMES[PICKED])
    expect(view.lit).to_have_count(1)
    expect(view.lit).to_contain_text(NAMES[PICKED])


def test_a_pick_lights_the_table_a_pass_wrote_and_the_one_it_was_made_from(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """guard: the view shows what the map hands on: the loader's tables, then its pass's."""
    _open(page, app_frontend, current_server, username=f"written_table_{uuid.uuid4().hex[:10]}",
          spec=_spec("A pick lights a written table", DOUBLED_MAP, MAP_ID), autark=True)
    view = _Tabs(page, [*TABLES, DOUBLED])
    _pick_the_unit(page)

    for table in (DOUBLED, SQUARES):
        view.open(table, NAMES[PICKED])
        expect(view.lit).to_have_count(1, timeout=30000)
        expect(view.lit).to_contain_text(NAMES[PICKED])
