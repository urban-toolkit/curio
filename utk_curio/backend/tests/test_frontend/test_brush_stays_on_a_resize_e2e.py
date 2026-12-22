"""Playwright E2E: a Vega-Lite brush stays on its data when its node is resized, and says nothing (#1329).

Three charts of the same six units. Two of them, one brushed and one clicked,
are each linked to the third by an interaction edge, with no Data Pool: the
third shows the selection made last. The brushed chart's node is then resized
by its corner, twice:

* after the brush alone: the brush is still over the units it was drawn over,
  and the linked chart still shows them;
* after a click in the other chart: the linked chart keeps the clicked unit,
  which is the newer selection. Nobody brushed again.

Vega-Lite reads a brush's data back off its pixels when its axis moves, so a
resized chart said its selection again, which took the linked chart from the
click. Over an axis of categories it took the brush off instead. One test per
kind of axis.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_brush_stays_on_a_resize_e2e.py -v
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Callable

import pytest

from .test_keyed_selection_between_charts_e2e import _edge, _interaction, _node
from .test_vega_fixed_size_e2e import _KEEP_VEGA_VIEWS_INIT, _MARKS_JS
from .utils import (
    INTERACTION_VIEWPORT,
    assert_in_view,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    require_owner_view,
    run_all_and_wait,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

VEGA = "curio.builtin/vis-vega"
UNITS_ID = "stays-units"
BRUSHED_ID = "stays-brushed"
CLICKED_ID = "stays-clicked"
LINKED_ID = "stays-linked"

UNITS = ["A", "B", "C", "D", "E", "F"]
#: The units the test brushes, side by side, and the one it clicks, outside them.
BRUSHED = ["B", "C", "D"]
CLICKED = "F"

UNITS_CODE = (
    "import pandas as pd\n"
    "\n"
    "return pd.DataFrame({\n"
    f'    "unit": {json.dumps(UNITS)},\n'
    f'    "floor": {list(range(1, len(UNITS) + 1))},\n'
    '    "height": [30, 24, 18, 12, 21, 27],\n'
    "})\n"
)

HEIGHT = {"field": "height", "type": "quantitative"}
BY_UNIT = {"x": {"field": "unit", "type": "nominal"}, "y": HEIGHT}
BRUSH = [{"name": "brush", "select": {"type": "interval", "encodings": ["x"]}}]
#: The brushed chart, by the axis its brush is on.
BRUSHED_CHARTS = {
    "category": {"params": BRUSH, "mark": "bar", "encoding": BY_UNIT},
    "number": {
        "params": BRUSH,
        "mark": {"type": "point", "filled": True, "size": 200},
        "encoding": {"x": {"field": "floor", "type": "quantitative"}, "y": HEIGHT},
    },
}
CLICKED_CHART = {
    "params": [{"name": "pick", "select": {"type": "point", "fields": ["unit"]}}],
    "mark": "bar",
    "encoding": BY_UNIT,
}
LINKED_CHART = {
    "mark": "bar",
    "encoding": {
        **BY_UNIT,
        "color": {"condition": {"test": "datum.interacted === '1'", "value": "red"}, "value": "blue"},
    },
}


def _spec(axis: str) -> dict:
    name = f"A brush over a {axis} axis stays on a resize"
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": [
            _node(UNITS_ID, "curio.builtin/data-loading", 0, 0, UNITS_CODE),
            _node(LINKED_ID, VEGA, 650, 0, json.dumps(LINKED_CHART, indent=2)),
            _node(CLICKED_ID, VEGA, 650, 500, json.dumps(CLICKED_CHART, indent=2)),
            _node(BRUSHED_ID, VEGA, 1300, 0, json.dumps(BRUSHED_CHARTS[axis], indent=2)),
        ],
        "edges": [
            _edge(UNITS_ID, LINKED_ID),
            _edge(UNITS_ID, CLICKED_ID),
            _edge(UNITS_ID, BRUSHED_ID),
            _interaction(BRUSHED_ID, LINKED_ID),
            _interaction(CLICKED_ID, LINKED_ID),
        ],
    }}


def _open(page, app_frontend, current_server, spec: dict, charts: list[str], username: str) -> None:
    """Open the dataflow, run it and frame its *charts*."""
    name = spec["dataflow"]["name"]
    page.emulate_media(reduced_motion="reduce")
    stub_login_and_enter_workflow(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        username=username, name=name, project_name=name, project_spec=spec,
    )
    require_owner_view(page)
    for node in spec["dataflow"]["nodes"]:
        node_locator(page, node["id"]).wait_for(state="visible", timeout=45000)
    run_all_and_wait(page, timeout_ms=180000)
    dismiss_toasts(page)
    for node_id in charts:
        page.locator(f"#vega{node_id} canvas").first.wait_for(state="attached", timeout=60000)
    frame_nodes(page, charts)


def _marks(page, node_id: str) -> list[dict]:
    """Every bar, point and brush the chart draws, where the page shows it."""
    return [mark for kind in ("rect", "symbol") for mark in page.evaluate(_MARKS_JS, [node_id, kind]) or []]


def _units(page, node_id: str) -> list[dict]:
    """The marks of the units the chart draws, left to right."""
    return sorted((mark for mark in _marks(page, node_id) if "unit" in mark["datum"]), key=lambda mark: mark["x"])


def _under_brush(page, node_id: str) -> list[str]:
    """The units a chart's brush is drawn over: none without one."""
    brush = next((mark for mark in _marks(page, node_id) if "unit" not in mark["datum"] and mark["width"] > 1), None)
    return [] if brush is None else [
        mark["datum"]["unit"] for mark in _units(page, node_id)
        if abs(mark["x"] - brush["x"]) <= brush["width"] / 2
    ]


def _shown(page) -> list[str]:
    """The units the linked chart shows selected."""
    return [mark["datum"]["unit"] for mark in _units(page, LINKED_ID) if mark["datum"].get("interacted") == "1"]


def _wait_until_shown(page, expected: list[str], what: str) -> None:
    deadline = time.monotonic() + 30
    while _shown(page) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(250)
    assert _shown(page) == expected, f"{what}: the linked chart shows {_shown(page)}, not {expected}"


def _brush(
    page, node_id: str, units: list[str], drawn: list[str], once_pressed: Callable[[], None] = lambda: None,
) -> None:
    """Drag across *units* in a chart that draws *drawn*, from inside the first's place on the axis to inside the last's.

    The drag's last move takes in the last unit. More moves after it would tell
    the brush again, over whatever a linked chart answered it with.
    *once_pressed* runs with the pointer down, before the drag's first move.
    """
    marks = {mark["datum"]["unit"]: mark for mark in _units(page, node_id)}
    assert list(marks) == drawn, f"the chart to brush draws {list(marks)}, not {drawn}"
    apart = marks[drawn[1]]["x"] - marks[drawn[0]]["x"]
    start, last = marks[units[0]]["x"] - 0.3 * apart, marks[units[-1]]["x"]
    # At the shortest unit's mark, well inside the plot: the tallest one's point is on its edge.
    y = max(mark["y"] for mark in marks.values())
    page.mouse.move(*assert_in_view(page, start, y, "the brush's start"))
    page.mouse.down()
    once_pressed()
    page.mouse.move(*assert_in_view(page, max(start, last - 0.7 * apart), y, "the brush before the last unit"), steps=8)
    page.mouse.move(*assert_in_view(page, last + 0.3 * apart, y, "the brush's end"))
    page.mouse.up()


def _resize(page, by: float) -> None:
    """Drag the corner of the brushed chart's node *by* a share of the node's width, and wait for the chart to follow."""
    def across() -> float:
        units = _units(page, BRUSHED_ID)
        return units[-1]["x"] - units[0]["x"]

    before = across()
    node = node_locator(page, BRUSHED_ID).bounding_box()
    corner = page.locator(f'[id="{BRUSHED_ID}resizer"]').bounding_box()
    assert node and corner, "the brushed chart's node has no corner to drag"
    x, y = corner["x"] + corner["width"] / 2, corner["y"] + corner["height"] / 2
    page.mouse.move(*assert_in_view(page, x, y, "the node's corner"))
    page.mouse.down()
    page.mouse.move(*assert_in_view(page, x + by * node["width"], y, "the resize's end"), steps=8)
    page.mouse.up()
    deadline = time.monotonic() + 15
    while abs(across() - before) < before / 10 and time.monotonic() < deadline:
        page.wait_for_timeout(250)
    after = across()
    assert abs(after - before) >= before / 10, (
        f"the chart did not follow its node: its units are drawn across {before:.0f} px, then {after:.0f} px"
    )
    # Room for the resize's last frame, and what it makes the chart say, to land.
    page.wait_for_timeout(1000)


@pytest.mark.parametrize("axis", ["category", "number"])
def test_a_brush_stays_on_its_data_when_its_node_is_resized_and_a_newer_click_stays_shown(
    app_frontend: "FrontendPage", current_server: str, page, axis: str,
):
    page.add_init_script(_KEEP_VEGA_VIEWS_INIT)
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _open(page, app_frontend, current_server, _spec(axis), [BRUSHED_ID, CLICKED_ID, LINKED_ID], f"brush_stays_{axis}")
    _wait_until_shown(page, [], "Before the brush")

    def under_brush() -> list[str]:
        return _under_brush(page, BRUSHED_ID)

    _brush(page, BRUSHED_ID, BRUSHED, UNITS)
    _wait_until_shown(page, BRUSHED, "After the brush")
    assert under_brush() == BRUSHED, f"the brush is drawn over {under_brush()}"

    _resize(page, -0.3)
    assert under_brush() == BRUSHED, f"once its node was narrowed the brush is drawn over {under_brush()}"
    assert _shown(page) == BRUSHED, f"once the brushed node was narrowed the linked chart shows {_shown(page)}"

    clicked = next(mark for mark in _units(page, CLICKED_ID) if mark["datum"]["unit"] == CLICKED)
    page.mouse.click(*assert_in_view(page, clicked["x"], clicked["y"], f"unit {CLICKED}'s bar"))
    _wait_until_shown(page, [CLICKED], f"After a click on unit {CLICKED}'s bar")

    _resize(page, 0.3)
    assert _shown(page) == [CLICKED], (
        f"nobody brushed again, but once the brushed node was widened the linked chart shows {_shown(page)}, "
        f"not the unit clicked since, {CLICKED}"
    )
    assert under_brush() == BRUSHED, f"once its node was widened the brush is drawn over {under_brush()}"
