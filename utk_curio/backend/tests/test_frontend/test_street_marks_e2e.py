"""The ten nodes of the Street Marks package, wired and run as a person does: no document is written, only widgets are set.

The town is that of ``test_autark_street_marks_e2e.py``: two streets of 400 by
400 that cross, and calls beside three of their four blocks. Cut Streets, Add
Nearby and Street Corners run on the server, and the seven maps draw in the
browser over map tiles this test answers itself.

- As they come, with nothing on the circle for a city, five maps draw a mark
  for each block or corner. A grid and a chart draw none until they have a
  column. Then a person types a column into one of the five.
- With columns, in a city, each map draws the city's layers under its marks. A
  double-click on a bar lights it, and its block in every layer of the map
  linked to it.
- On a dashboard, a visitor with no account tilts a map whose circle for a city
  is empty. The page draws it again, and the server computes nothing.

What a map shows comes from autk-map's own layers and from its canvas. The maps
need WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_street_marks_e2e.py -v
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from .test_autark_map_keys_e2e import LOOP, _feature, _source
from .test_autark_map_keys_e2e import _node as _autark
from .test_autark_street_marks_e2e import SQUARE, WAYS, _assert_color, _drawn, _line, _on_canvas, _shown, _wait_for
from .test_autark_view_impact_e2e import _open
from .test_dashboard_page_e2e import _project, _runs_started, _serve_hosted, _step_outputs, _Visitor
from .test_widget_tags_e2e import _open_tab, _panel
from .utils import (
    REPO_ROOT,
    assert_autark_map_drawn,
    assert_in_view,
    at_fraction,
    dismiss_toasts,
    frame_nodes,
    node_locator,
    pin_node,
    play_node_and_wait_for_its_run,
    require_webgpu,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    save_workflow_test_screenshot,
    wait_for_node_done,
)
from .utils.street_tiles import street_tiles

pytestmark = pytest.mark.accounts

PACKAGE = Path(REPO_ROOT, "packages", "curio.street-marks@1")
TEMPLATES = {template["id"]: template for template in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]}
STEM = "street-marks"
#: The nodes that load the town, and those of the package, each called as its template is.
STREETS, CALLS, CITY = "streets", "calls", "city"
CUT, NEAR, CORNERS = "cut-streets", "add-nearby", "street-corners"
LINES, BRISTLES, BARS = "street-lines", "street-bristles", "street-bars"
PATTERNS, GRID, CHARTS, RINGS = "street-patterns", "street-grid", "street-charts", "corner-rings"
MAPS = (LINES, BRISTLES, BARS, PATTERNS, GRID, CHARTS, RINGS)
RUN_MS, DONE_MS = 300000, 120000
BLUE, VERMILLION, WINE = (0, 114, 178), (213, 94, 0), (136, 34, 85)
SEASONS = ("2020_cold", "2020_warm", "2021_cold", "2021_warm")


def _call(x: float, y: float, calls: int, level: int, *seasons: int) -> dict:
    return _feature({"type": "Point", "coordinates": [LOOP[0] + x, LOOP[1] + y]}, calls=calls, level=level, **dict(zip(SEASONS, seasons)))


#: Beside the west of Ash 5 calls of level 3, beside its east 2 of level 1, and beside the south of Cedar none, of level 4.
PLACES = [_call(100, 5, 4, 2, 1, 2, 3, 2), _call(100, -5, 1, 4, 0, 1, 1, 3), _call(300, 5, 2, 1, 2, 1, 0, 2), _call(205, -100, 0, 4, 1, 1, 1, 1)]


def _area(west: float, south: float, east: float, north: float, **properties) -> dict:
    return _feature({"type": "Polygon", "coordinates": [[
        [LOOP[0] + x, LOOP[1] + y] for x, y in ((west, south), (east, south), (east, north), (west, north), (west, south))]]}, **properties)


#: A city at the crossing alone: 100 by 100 of ground, with a layer of each kind.
TOWN = [
    _source("town_surface", [SQUARE], layerType="surface"), _source("town_parks", [_area(155, 10, 190, 45)], layerType="parks"),
    _source("town_water", [_area(215, -45, 245, -25)], layerType="water"), _source("town_roads", [_line((150, 0), (250, 0))], layerType="roads"),
    _source("town_buildings", [_area(155, -45, 180, -20, building_id=1, height=30)], layerType="buildings"),
]
KINDS = {f"town_{kind}": 1 for kind in ("surface", "parks", "water", "roads", "buildings")}

#: The marks each layer of a map draws as it comes, by its title, over four blocks and five corners.
AS_THEY_COME = {
    LINES: {"Middle: width 4, color #0072b2": 4}, BRISTLES: {"Bristles: length 10, color #882255": 4}, BARS: {"Bars: height 10, color #d55e00": 4},
    PATTERNS: {"Lines: dash by length, color #882255": 4}, GRID: {}, CHARTS: {}, RINGS: {"Circles: width 10, color #882255": 5},
}
#: What the maps show in the city, and the marks that are then counted: a line, a bristle, a bar and a part of a ring for each value
#: above 0, a cell for each value, and a line of a chart for each year.
COLUMNS = {
    LINES: {"under": "length", "middle": "calls", "left": "level", "right": "2021_warm", "link_by": ["piece_id"]},
    BRISTLES: {"length": "level", "color": "name", "kinds": ["Ash", "Cedar"], "colors": ["#0072b2", "#d55e00"], "stand": "upright", "longest": 40, "tilt": 50},
    BARS: {"height": "calls", "color": "level", "bristles": "level", "link_by": ["piece_id"]},
    PATTERNS: {"pattern": "squiggle", "column": "level", "width": 3},
    GRID: {"cells": ["calls", "level", "2020_*"], "rows": 2, "height": 30},
    CHARTS: {"lines": ["2020_*", "2021_*"], "colors": ["#0072b2", "#d55e00"], "length": 80, "height": 40, "buildings_as": "polygons"},
    RINGS: {"parts": ["calls", "level"], "colors": ["#0072b2", "#d55e00"], "circle": "pieces"},
}
IN_THE_CITY = {
    LINES: {"Under: width length": 4, "Middle: width calls, color #0072b2": 2, "Left: width level, color #d55e00": 3, "Right: width 2021_warm, color #882255": 3},
    BRISTLES: {"Bristles: length level, color name": 3},
    BARS: {"Bristles: length level, color #0072b2": 3, "Bars: height calls, color level": 2},
    PATTERNS: {"Lines: squiggle by level, color #882255": 3},
    GRID: {"Cells: share of each column's highest": 15},
    CHARTS: {"Charts: lines": 8},
    RINGS: {"Circles: width pieces, color #882255": 5, "Rings: a part for each column": 7},
}


def _marks(template_id: str, x: int, y: int, **values) -> dict:
    """A new node of the package, with *values* set in its widgets."""
    template = TEMPLATES[template_id]
    assert set(values) <= {widget["name"] for widget in template["widgets"]}, values
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in template["widgets"]]
    return {
        "id": template_id, "type": f"curio.street-marks/{template_id}", "x": x, "y": y, "content": (PACKAGE / template["source"]).read_text(encoding="utf-8"),
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": [], "widgets": widgets},
    }


def _flow(name: str, maps: dict, *, city: bool) -> dict:
    """The dataflow of the town: its streets cut, what lies near each block,
    the corners, and the maps of *maps* with the widgets set for each, over a
    city when *city*. The bars are linked to the lines."""
    nodes = [
        _autark(STREETS, 0, 0, {"data": [_source("ways", WAYS)]}), _autark(CALLS, 0, 420, {"data": [_source("calls", PLACES)]}),
        _marks(CUT, 620, 0), _marks(NEAR, 1240, 0, sum=["calls", "2020_*", "2021_*"], mean=["level"]), _marks(CORNERS, 1240, 700, mean=["calls", "level"]),
        *([_autark(CITY, 0, 840, {"data": TOWN})] if city else []),
        *({**_marks(each, 1900 + 780 * (at % 3), 560 * (at // 3), **values), "width": 720, "height": 500} for at, (each, values) in enumerate(maps.items())),
    ]
    feeds = [
        (STREETS, CUT, "in"), (CUT, NEAR, "in"), (CALLS, NEAR, "in_1"), (NEAR, CORNERS, "in"),
        *((CORNERS if each == RINGS else NEAR, each, "in") for each in maps), *((CITY, each, "in_1") for each in maps if city),
    ]
    edges = [{"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": circle}
             for source, target, circle in feeds]
    if {BARS, LINES} <= set(maps):
        edges.append({"id": f"reactflow__edge-{BARS}in/out-{LINES}in/out", "type": "Interaction", "source": BARS, "target": LINES,
                      "sourceHandle": "in/out", "targetHandle": "in/out"})
    return {"dataflow": {"name": name, "task": "", "packages": [PACKAGE.name], "datasets": [], "nodes": nodes, "edges": edges}}


def _opened_and_run(page, app_frontend, current_server, flow: dict, username: str) -> tuple[str, str]:
    """Open *flow* as its owner, for whom the package comes with it, and run every node of it with Run All."""
    opened = _open(page, app_frontend, current_server, flow, username)
    require_webgpu(page)
    # The three that make tables open on their widgets.
    for node_id in (CUT, NEAR, CORNERS):
        tab = node_locator(page, node_id).locator('.nav-link[data-rr-ui-event-key="widgets"]').first
        expect(tab).to_have_class(re.compile(r"\bactive\b"), timeout=DONE_MS)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    for node in flow["dataflow"]["nodes"]:
        wait_for_node_done(page, node["id"], node_type=node["type"], timeout_ms=DONE_MS)
    dismiss_toasts(page)
    return opened


def _lit(page, node_id: str) -> dict:
    """The blocks that each layer of marks of a map lights, by their street and their calls."""
    return {title: [[mark["name"], mark["calls"]] for mark in layer["lit"]] for title, layer in _shown(page, node_id).items() if title not in KINDS}


def _tilt(page, node_id: str) -> float | None:
    """How many degrees from straight down the map of *node_id* looks, or None before it is drawn."""
    views = page.evaluate("(id) => window.__curio_mapViews?.(id) ?? null", node_id) or [None]
    if views[0] is None:
        return None
    east, north, up = (look - eye for look, eye in zip(views[0]["lookAt"], views[0]["eye"]))
    return round(math.degrees(math.atan2(math.hypot(east, north), -up)))


def test_the_ten_nodes_as_they_come_draw_over_tiles_with_no_city_and_a_typed_column_changes_a_map(app_frontend, current_server, page):
    with street_tiles(page) as tiles:
        _opened_and_run(page, app_frontend, current_server, _flow("Street marks as they come", dict.fromkeys(MAPS, {}), city=False), "street_marks")
        assert {each: _drawn(page, each) for each in MAPS} == AS_THEY_COME
        for each in MAPS:
            if AS_THEY_COME[each]:
                assert_autark_map_drawn(page, each, timeout=60000, attach_as=f"{each} as it comes")
        assert tiles, "no map asked for a tile of the street map under it"

        # Where they stand: a line in the middle of Ash's west, a bar of 10 meters at its right, 10 meters from it, and a circle on its first corner.
        frame_nodes(page, [LINES, BARS, RINGS])
        _assert_color(page, LINES, (100, 0), BLUE, "the line of Ash's west")
        _assert_color(page, BARS, (100, -20), VERMILLION, "the bar of Ash's west")
        _assert_color(page, RINGS, (0, 0), WINE, "the circle where Ash begins")

        _open_tab(page, BARS, "widgets")
        height = _panel(page, BARS).get_by_label("Height of the bars", exact=True)
        height.fill("calls")
        height.press("Tab")
        assert play_node_and_wait_for_its_run(page, BARS, node_type=f"curio.street-marks/{BARS}", timeout_ms=DONE_MS) == "done"
        _wait_for(page, lambda: _drawn(page, BARS), {"Bars: height calls, color #d55e00": 2}, "the bars once their height is a column")


def test_with_columns_in_a_city_each_map_draws_and_a_double_click_on_a_bar_lights_its_block_in_the_lines(app_frontend, current_server, page):
    with street_tiles(page):
        _opened_and_run(page, app_frontend, current_server, _flow("Street marks in a city", COLUMNS, city=True), "street_marks_city")
        assert {each: _drawn(page, each) for each in MAPS} == {each: {**KINDS, **marks} for each, marks in IN_THE_CITY.items()}
        for each in MAPS:
            assert_autark_map_drawn(page, each, timeout=60000, attach_as=f"{each} in a city")
        assert {each: _tilt(page, each) for each in MAPS} == {each: COLUMNS[each].get("tilt", 0) for each in MAPS}
        for each in MAPS:
            save_node_closeup(page, STEM, each, test_name=each, still=True, sweep_toasts=True)

        frame_nodes(page, [BARS, LINES])
        assert not any(lit for each in (BARS, LINES) for lit in _lit(page, each).values()), "marks are lit before any double-click"
        # The bar of Ash's west is 22 meters high, the most there is, and starts 10 meters from the street.
        canvas = page.locator(f"#autk-grammar-map-{BARS}").bounding_box()
        page.mouse.dblclick(*assert_in_view(page, *at_fraction(canvas, _on_canvas(page, BARS, 100, -28)), "the bar of Ash's west"))
        west = [["Ash", 5]]
        _wait_for(page, lambda: _lit(page, LINES), dict.fromkeys(IN_THE_CITY[LINES], west), "a double-click on a bar lights the lines of its block")
        assert _lit(page, BARS) == {"Bristles: length level, color #0072b2": [], "Bars: height calls, color level": west}, "the bar picked is not lit alone on its own map"


def test_a_visitor_of_a_dashboard_tilts_a_map_with_no_city_and_nothing_is_computed_again(app_frontend, current_server, page, browser, monkeypatch):
    bars = {"height": "calls", "bristles": "level"}
    marks = {"Bristles: length level, color #0072b2": 3, "Bars: height calls, color #d55e00": 2}
    with street_tiles(page):
        token, project_id = _opened_and_run(page, app_frontend, current_server, _flow("Street marks for visitors", {BARS: bars}, city=False), "street_marks_owner")
        assert _drawn(page, BARS) == marks
        pin_node(page, BARS)
        save_dataflow(page)
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    before = _project(current_server, token, project_id)
    visitor = _Visitor(browser, current_server)
    try:
        with street_tiles(visitor.page) as tiles:
            visitor.opens(_serve_hosted(app_frontend, current_server, monkeypatch), project_id)
            visitor.waits_for("the owner's bars", lambda: assert_autark_map_drawn(visitor.page, BARS, timeout=90000))
            assert (_drawn(visitor.page, BARS), _tilt(visitor.page, BARS)) == (marks, 0), visitor.story()
            assert tiles, "the visitor's map asked for no tile of the street map" + visitor.story()
            assert _runs_started(visitor.asked) == [], "the dashboard started a run" + visitor.story()

            controls = node_locator(visitor.page, BARS).locator("[data-widget-controls]")
            tilt = controls.get_by_role("slider", name="Tilt of the map")
            visitor.waits_for("the map's tilt on its tile", lambda: expect(tilt).to_be_enabled(timeout=10000))
            # The names of columns stay the owner's.
            expect(controls.get_by_label("Height of the bars", exact=True)).to_be_disabled()
            tilt.press("End")
            tilt.blur()
            visitor.waits_for("the tilted map", lambda: _wait_for(visitor.page, lambda: _tilt(visitor.page, BARS), 75, "the map leans as far as its slider goes"))
            visitor.waits_for("its marks", lambda: _wait_for(visitor.page, lambda: _drawn(visitor.page, BARS), marks, "the marks of the tilted map"))
            visitor.waits_for_runs(1)
            assert _step_outputs(visitor) == [], "the server computed a node again for the map's own tilt" + visitor.story()
            visitor.waits_for("the map, leaning", lambda: assert_autark_map_drawn(visitor.page, BARS, timeout=60000))
            save_workflow_test_screenshot(visitor.page, STEM, test_name="dashboard", sweep_toasts=True)
            assert not visitor.page_errors, visitor.story()
    finally:
        visitor.close()
    assert _project(current_server, token, project_id)["spec"] == before["spec"], "a visitor's tilt changed the owner's dataflow"
