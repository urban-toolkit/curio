"""Playwright E2E: example 40's dashboard, where a visitor moves the Minimum
height and the chart and the map keep the tallest buildings.

Example 40 (``docs/examples/40-loop-tallest-buildings-linked-views.json``)
pins three nodes: the Python step that keeps SCOUT's Chicago Loop buildings at
least as tall as its Minimum height slider, the Vega-Lite chart of their
heights and the Autark map of them in 3D, the two linked by the buildings' id.

The owner runs the example on the canvas and saves it, which saves the step's
output the two tiles read. A visitor with no session opens the dashboard as
the hosted stacks serve it, with its data: the tiles show the buildings the
owner's run kept, those of 100 m or more, and nothing runs or is read. The
step's tile shows its slider in place of its code. The visitor moves the
slider to its end, 230 m: one viewer's run runs the step on the server, and
the chart and the map show the buildings that tall. The owner's dataflow, its
recorded outputs and the Data Catalog stay as they were.

The map draws with WebGPU, so the test runs where the browser has an adapter
(runner_split.py) and fails without one.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_loop_tallest_buildings_dashboard_e2e.py -v
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_crown_heights_dashboard_e2e import _beyond_viewer_runs
from .test_dashboard_page_e2e import (
    _Visitor,
    _catalog_ids,
    _enter,
    _files_read,
    _project,
    _runs_started,
    _serve_hosted,
    _step_outputs,
)
from .utils import (
    KEEP_VEGA_VIEWS_INIT,
    REPO_ROOT,
    assert_autark_map_drawn,
    assert_vega_canvas_rendered,
    node_locator,
    park_pointer,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_workflow_test_screenshot,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

EXAMPLE = Path(REPO_ROOT, "docs", "examples", "40-loop-tallest-buildings-linked-views.json")
#: The Data Catalog's file of the buildings the step loads.
BUILDINGS = Path(REPO_ROOT, "datasets", "data.scout.loop-buildings@1", "data", "loop-buildings.geojson")
STEM = "loop-tallest-buildings-dashboard"

TALL_BUILDINGS = "tall-buildings"
HEIGHT_CHART = "height-chart"
BUILDING_MAP = "building-map"
MIN_HEIGHT = "min_height"
BUILDING_ID = "building_id"

#: How long the owner's Run All and a visitor's tiles may take on a busy GPU
#: runner.
RUN_TIMEOUT_MS = 240000

# The values of *key* of the rows a chart draws, from its view (kept by
# KEEP_VEGA_VIEWS_INIT); null before the chart has a view of its input.
_CHART_KEYS_JS = """([id, key]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    try {
        return view.data("input_0").map((t) => t[key]);
    } catch (error) {
        return null;
    }
}"""

# How many rows an Autark map draws on the layer that picks, as autk-map holds
# the layer (adapters/node/autkMapState.ts); null before it draws one.
_MAP_ROWS_JS = """async (id) => {
    const state = window.__curio_mapState ? await window.__curio_mapState(id) : null;
    const picks = state ? Object.values(state).filter((table) => table.pick) : [];
    return picks.length === 1 ? picks[0].rows : null;
}"""


def _spec() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _slider(spec: dict) -> dict:
    """The step's Minimum height widget, as the example ships it."""
    step = next(node for node in spec["dataflow"]["nodes"] if node["id"] == TALL_BUILDINGS)
    return next(widget for widget in step["metadata"]["widgets"] if widget["name"] == MIN_HEIGHT)


def _buildings_at_least(minimum: float) -> list[int]:
    """The ids of the buildings of the Data Catalog's file at least *minimum* m tall, sorted."""
    with BUILDINGS.open(encoding="utf-8") as handle:
        features = json.load(handle)["features"]
    return sorted(
        int(feature["properties"][BUILDING_ID]) for feature in features
        if float(feature["properties"]["height"]) >= minimum
    )


def _tiles_show(page, ids: list[int], *, timeout_ms: int = RUN_TIMEOUT_MS) -> None:
    """The chart and the map drew, the chart a bar for each building of *ids*
    and nothing else, the map as many rows."""
    assert_vega_canvas_rendered(page, HEIGHT_CHART, timeout=timeout_ms)
    assert_autark_map_drawn(page, BUILDING_MAP, timeout=timeout_ms)
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        bars = page.evaluate(_CHART_KEYS_JS, [HEIGHT_CHART, BUILDING_ID])
        rows = page.evaluate(_MAP_ROWS_JS, BUILDING_MAP)
        if bars is not None and sorted(bars) == ids and rows == len(ids):
            return
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"the chart draws the buildings {None if bars is None else sorted(bars)!r} and the map "
                f"{rows!r} rows, not the {len(ids)} buildings {ids!r}"
            )
        page.wait_for_timeout(250)


def test_a_visitor_moves_the_minimum_height_and_the_chart_and_the_map_keep_the_tallest_buildings(
    app_frontend: "FrontendPage", current_server, page, browser, monkeypatch,
):
    spec = _spec()
    slider = _slider(spec)
    saved_ids = _buildings_at_least(slider["default"])
    highest_ids = _buildings_at_least(slider["options"]["max"])
    assert 0 < len(highest_ids) < len(saved_ids), (saved_ids, highest_ids)

    # The owner runs the example on the canvas and saves it, which saves the
    # step's output the pinned chart and map read.
    session = _enter(page, app_frontend, current_server, prefix="tallest_owner", spec=spec)
    require_webgpu(page)
    project_id = session["project"]["id"]
    run_all_and_wait(page, timeout_ms=RUN_TIMEOUT_MS)
    assert_vega_canvas_rendered(page, HEIGHT_CHART, timeout=60000)
    assert_autark_map_drawn(page, BUILDING_MAP, timeout=60000, attach_as="the owner's map")
    save_dataflow(page)
    recorded = {output["node_id"] for output in _project(current_server, session["token"], project_id)["outputs"]}
    assert TALL_BUILDINGS in recorded, (
        f"the save recorded {sorted(recorded)!r}, not the step's output the chart and the map read"
    )
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    before = _project(current_server, session["token"], project_id)
    catalog_before = _catalog_ids(current_server, session["token"], project_id)
    hosted = _serve_hosted(app_frontend, current_server, monkeypatch)

    visitor = _Visitor(browser, current_server)
    visitor.page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    try:
        visitor.opens(hosted, project_id)
        visitor.waits_for(
            f"the owner's {len(saved_ids)} buildings of {slider['default']} m or more",
            lambda: _tiles_show(visitor.page, saved_ids),
        )
        assert _runs_started(visitor.asked) == [] and _files_read(visitor.asked) == set(), (
            "the dashboard ran or read outputs to show the owner's buildings, which the page carries"
            + visitor.story()
        )
        tile = node_locator(visitor.page, TALL_BUILDINGS)
        minimum = tile.get_by_role("slider", name=slider["label"])
        visitor.waits_for(
            "the step's Minimum height on its tile", lambda: expect(minimum).to_be_enabled(timeout=20000),
        )
        expect(tile.locator("[data-widget-controls]")).to_be_visible()
        expect(tile.locator(".monaco-editor")).to_be_hidden()
        expect(visitor.page.get_by_test_id("shared-view-banner")).to_have_count(0)
        assert visitor.page.get_by_test_id("edit-layout-btn").count() == 0, "a visitor may lay out the owner's dashboard"
        park_pointer(visitor.page)
        save_workflow_test_screenshot(visitor.page, STEM, test_name="opened", sweep_toasts=True)

        minimum.press("End")
        minimum.blur()
        visitor.waits_for(
            f"the {len(highest_ids)} buildings of {slider['options']['max']} m or more",
            lambda: _tiles_show(visitor.page, highest_ids),
        )
        visitor.waits_for_runs(1, timeout_ms=RUN_TIMEOUT_MS)
        assert len(_runs_started(visitor.asked)) == 1, "one move of the slider started other than one run" + visitor.story()
        ran = _step_outputs(visitor)
        assert ran and ran[0].get(TALL_BUILDINGS), f"the run did not run the step: {ran!r}" + visitor.story()
        assert _files_read(visitor.asked), "the tiles show the new minimum without reading what its run made" + visitor.story()
        assert _beyond_viewer_runs(visitor) == [], (
            "the dashboard asked the server for more than a viewer's run" + visitor.story()
        )
        park_pointer(visitor.page)
        save_workflow_test_screenshot(visitor.page, STEM, test_name="highest", sweep_toasts=True)
    finally:
        visitor.close()

    after = _project(current_server, session["token"], project_id)
    assert after["spec"] == before["spec"], "a visitor's run changed the owner's dataflow"
    assert after["outputs"] == before["outputs"], "a visitor's run changed the dataflow's recorded outputs"
    assert _catalog_ids(current_server, session["token"], project_id) == catalog_before, (
        "a visitor's run added to the Data Catalog"
    )
