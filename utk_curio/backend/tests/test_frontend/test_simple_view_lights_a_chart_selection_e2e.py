"""Playwright E2E: a Simple View lights the rows a chart linked straight to it picks (#1329, case 1).

A Vega-Lite chart of six units is linked by one interaction edge, with no Data
Pool, to a Simple View of the units' readings. The readings were taken in
rounds of a shuffled order, so the reading at a unit's row position belongs to
another unit: only a selection matched by the units' ``unit_id`` lights the
right readings. A click on unit 104's bar sends its value, and the view tints
the rows of 104's three readings in its table, the first of them its first
row, and no other row.

The chart and the view are framed before the click and the view after it, for
the frames' review. What the test asserts itself: the view's table lights
exactly 104's readings, by the mark each lit row carries (``data-curio-lit``);
the view's capture changed; and neither the chart nor the view's table was
drawn again, since a selection lights rows and never redraws a view.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_simple_view_lights_a_chart_selection_e2e.py -v
"""

from __future__ import annotations

import json
import time
import uuid
from typing import TYPE_CHECKING

import pytest

from .test_selection_tags_e2e import _bars_by_tooltip
from .utils import (
    CLOSEUP_PIXEL_THRESHOLD,
    INTERACTION_MIN_CHANGED_PIXELS,
    INTERACTION_VIEWPORT,
    canvas_painted_at_shown_zoom,
    changed_pixels,
    dismiss_toasts,
    drawing_kept,
    frame_nodes,
    keep_drawing,
    node_locator,
    node_selector,
    require_owner_view,
    run_all_and_wait,
    save_interaction_frame,
    stub_login_and_enter_workflow,
    wait_for_node_capture,
    wait_for_node_still,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

UNITS_ID = "svlit-units"
READINGS_ID = "svlit-readings"
CHART_ID = "svlit-chart"
VIEW_ID = "svlit-view"

#: The stem the frames are named after.
STEM = "simple-view-lights"

#: The units, in the order the chart reads them.
UNITS = [101, 102, 103, 105, 104, 106]
NAMES = {101: "Alpha", 102: "Bravo", 103: "Charlie", 104: "Delta", 105: "Echo", 106: "Foxtrot"}
HEIGHTS = {101: 30, 102: 24, 103: 18, 104: 12, 105: 9, 106: 18}
#: The order of each round of readings.
READING_ROUND = [104, 101, 106, 102, 105, 103]
#: The readings, in the order they were taken, which is the view's row order.
READINGS = [f"{unit}-{t}" for t in (1, 2, 3) for unit in READING_ROUND]

#: The unit the test clicks.
PICKED = 104

UNITS_CODE = (
    "import pandas as pd\n"
    "\n"
    f"units = {json.dumps(UNITS)}\n"
    f"names = {json.dumps({str(k): v for k, v in NAMES.items()})}\n"
    f"heights = {json.dumps({str(k): v for k, v in HEIGHTS.items()})}\n"
    "return pd.DataFrame({\n"
    '    "unit_id": units,\n'
    '    "name": [names[str(u)] for u in units],\n'
    '    "height": [heights[str(u)] for u in units],\n'
    "})\n"
)

READINGS_CODE = (
    "import pandas as pd\n"
    "\n"
    "# Three readings per unit, taken in rounds of a shuffled order.\n"
    f"order = {json.dumps(READING_ROUND)}\n"
    "rows = [(f\"{unit}-{t}\", unit, unit % 7 + t) for t in (1, 2, 3) for unit in order]\n"
    "return pd.DataFrame({\n"
    '    "reading": [r[0] for r in rows],\n'
    '    "unit_id": [r[1] for r in rows],\n'
    '    "level": [r[2] for r in rows],\n'
    "})\n"
)

# A bar per unit, picked by a point select over unit_id.
VEGA_UNITS = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "params": [{"name": "pick", "select": {"type": "point", "fields": ["unit_id"]}}],
    "mark": {"type": "bar", "cursor": "pointer"},
    "encoding": {
        "x": {"field": "unit_id", "type": "ordinal"},
        "y": {"field": "height", "type": "quantitative"},
        "fillOpacity": {"condition": {"param": "pick", "value": 1}, "value": 0.3},
        "tooltip": [{"field": "unit_id"}, {"field": "name"}],
    },
}, indent=2)


def _node(node_id: str, node_type: str, x: int, y: int, content: str = "") -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _edge(source: str, target: str) -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}in",
        "source": source, "sourceHandle": "out", "target": target, "targetHandle": "in",
    }


def _interaction(source: str, target: str) -> dict:
    return {
        "id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction",
        "source": source, "target": target, "sourceHandle": "in/out", "targetHandle": "in/out",
    }


def _spec() -> dict:
    name = "Simple View lights a chart's selection"
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": "simple-view-lights",
        "nodes": [
            _node(UNITS_ID, "curio.builtin/data-loading", 0, 0, UNITS_CODE),
            _node(READINGS_ID, "curio.builtin/data-loading", 0, 600, READINGS_CODE),
            _node(CHART_ID, "curio.builtin/vis-vega", 650, 0, VEGA_UNITS),
            _node(VIEW_ID, "curio.builtin/vis-simple", 650, 600),
        ],
        "edges": [
            _edge(UNITS_ID, CHART_ID),
            _edge(READINGS_ID, VIEW_ID),
            _interaction(CHART_ID, VIEW_ID),
        ],
    }}


# The reading each lit row of the view's table holds, in row order: the cell
# that reads as a reading, whatever column the table shows first.
_LIT_READINGS_JS = """(selector) => {
    const node = document.querySelector(selector);
    if (!node) return null;
    return Array.from(node.querySelectorAll('tbody tr[data-curio-lit="true"]')).map((row) =>
        Array.from(row.querySelectorAll('td')).map((cell) => (cell.textContent || '').trim())
            .find((text) => /^[0-9]{3}-[0-9]$/.test(text)) ?? null);
}"""


def _lit(page) -> list[str] | None:
    """The readings the view's table lights, in row order."""
    return page.evaluate(_LIT_READINGS_JS, node_selector(VIEW_ID))


def _wait_for_lit(page, expected: list[str], what: str, *, timeout_ms: int = 30000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    lit = _lit(page)
    while lit != expected and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        lit = _lit(page)
    assert lit == expected, f"{what}: the Simple View lights {lit!r}, not {expected!r}"


def _frame(page, phase: str, role: str, node_id: str) -> None:
    save_interaction_frame(
        page, STEM, node_id,
        test_name=f"click-{PICKED}_{phase}_{node_id}",
        interaction={
            "workflow": STEM, "step": f"click-{PICKED}", "gesture": "click", "phase": phase,
            "role": role, "node": node_id, "source": CHART_ID, "target": VIEW_ID,
        },
    )


def test_a_chart_linked_straight_to_a_simple_view_lights_the_rows_it_picks_and_neither_draws_again(
    app_frontend: "FrontendPage", current_server: str, page,
):
    # The fixture: the reading at unit 104's row position belongs to another
    # unit, so a click matched by position would light it, and 104's first
    # reading is the table's first row, in view in every frame.
    expected = [r for r in READINGS if r.startswith(f"{PICKED}-")]
    assert not READINGS[UNITS.index(PICKED)].startswith(f"{PICKED}-"), "the fixture tells no click by position from one by value"
    assert READINGS[0] == f"{PICKED}-1", "unit 104's first reading is not the table's first row"

    spec = _spec()
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=spec["dataflow"]["name"],
        username=f"svlit_{uuid.uuid4().hex[:10]}",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    for node in spec["dataflow"]["nodes"]:
        node_locator(page, node["id"]).wait_for(state="visible", timeout=45000)
    run_all_and_wait(page, timeout_ms=180000)
    dismiss_toasts(page)
    chart = f"#vega{CHART_ID} canvas"
    table = f'{node_selector(VIEW_ID)} table[aria-label="tabular preview"]'
    page.locator(chart).first.wait_for(state="attached", timeout=60000)
    # The view shows the server's preview of its input, the rows it lights.
    page.locator(f'{node_selector(VIEW_ID)} [data-curio-preview="shown"]').wait_for(state="attached", timeout=60000)

    viewport = page.viewport_size
    page.set_viewport_size(INTERACTION_VIEWPORT)
    try:
        with canvas_painted_at_shown_zoom(page):
            frame_nodes(page, [CHART_ID, VIEW_ID])
            _wait_for_lit(page, [], "Before any click")
            keep_drawing(page, chart)
            keep_drawing(page, table)
            before = wait_for_node_still(page, VIEW_ID)
            _frame(page, "before", "source", CHART_ID)
            _frame(page, "before", "target", VIEW_ID)

            bars = _bars_by_tooltip(page, CHART_ID, "unit_id", {str(PICKED)})
            page.mouse.click(*bars[str(PICKED)])
            # The pick stays, so the pair is framed again as it was.
            frame_nodes(page, [CHART_ID, VIEW_ID])

            _wait_for_lit(page, expected, f"After a click on unit {PICKED}'s bar")
            after, changed = wait_for_node_capture(
                page, VIEW_ID,
                lambda capture: changed_pixels(before, capture, CLOSEUP_PIXEL_THRESHOLD) > INTERACTION_MIN_CHANGED_PIXELS,
            )
            assert changed, (
                f"the click on unit {PICKED}'s bar left the Simple View's capture as it was "
                f"({changed_pixels(before, after, CLOSEUP_PIXEL_THRESHOLD)} pixels changed)"
            )
            wait_for_node_still(page, VIEW_ID)
            assert drawing_kept(page, chart), "the click drew the chart again"
            assert drawing_kept(page, table), "the selection drew the Simple View's table again instead of lighting its rows"
            _frame(page, "after", "target", VIEW_ID)
    finally:
        if viewport:
            page.set_viewport_size(viewport)
