"""Playwright E2E: several views in one Autark node, arranged by its `layout`
and linked by its `links`.

1. A map and a plot linked by `links`, a link whose `action` highlights, over
   a table whose first row has no geometry: a pick on the map's middle square
   selects the bar that holds it,
   and a brush on the plot's first bar lights exactly that bar's rows on the
   map. The row with no place is one of them: Curio hands it to autk-db with an
   empty geometry, so the map holds it and draws nothing of it, and the west
   square is all that shows. autk-map picks on a double click. With `"hover"`
   among the plot's `events`, the square of the bar under the pointer lights on
   the map, and the bar of the square under it in the plot, until the pointer
   leaves.
2. Two maps of one table, side by side: the R key on the second reframes it
   alone, and a pick on the first is sent under the first map's key
   (`autk_selection@<id>`) to a node linked to the views' node.
3. The views' node pinned to a dashboard: its one tile draws both views.
4. The test dataflow ``autark-grammar-two-workspaces`` (example 38 until it took
   the Shade package's nodes), Back Bay and the Chicago Loop in one node: each
   map draws in its own pane, framed on its layers (#773), each histogram draws
   in its own, and the mean minutes of sun per road of each area are recorded on
   the test (``record_property``), with how many roads get each number of
   minutes and a digest of every road's minutes in the order its map draws them,
   which runs on other GPUs match road for road. Its Loop gets the sun the test
   dataflow ``autark-grammar-wgsl-pass`` finds with the same shader on the same
   roads: the share of roads a building shades and the mean minutes of sun, each
   near that dataflow's, which the test runs after it and whose roads' minutes it
   records the same way.
5. What an Autark node that draws and also loads data or runs passes hands on:
   what it loads and computes, as a compute step does. A Python node added
   after that node of two workspaces, to the dataflow as the test loads it, reads
   the node's 12 tables by name, the Loop's roads with the minutes of sun its map
   drew, near those the other test dataflow's compute step hands on for the same
   roads; and one added after example 35's sky map reads the share of sky each
   street sees, both as the example ships, a map after the step that measures,
   and with the two in one node, which computes and draws. The size of what the
   node of two workspaces keeps in the sandbox and the time it takes are recorded
   on the test, on its first draw and on a redraw for a color edit.

Example 38 itself, whose node only draws, is ``test_road_sun_e2e.py``'s.

Map k of a node draws on `autk-grammar-map-<node>` for k = 0, else
`autk-grammar-map-<node>-<k>`, and plots likewise, so the drawing checks read
a view by its place (their `view`, `autark_view_element`). It runs Autark maps, which need WebGPU:
without an adapter it fails.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_views_e2e.py -v
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import time
import uuid
from collections import Counter
from typing import TYPE_CHECKING

import pytest

from .utils import (
    _OUTPUT_ARTIFACT_JS,
    assert_autark_map_drawn,
    assert_autark_plot_drawn,
    autark_map_framing,
    autark_view_element,
    bar_boxes,
    brush_area,
    dismiss_toasts,
    empty_pane_point,
    frame_nodes,
    load_artifact_as_dict,
    node_locator,
    pin_node,
    play_node,
    read_node_error_text,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    set_node_code,
    stub_login_and_enter_workflow,
    wait_for_bars_lit,
    wait_for_node_run_to_end,
    wait_for_node_settled,
    wait_for_run_guard_released,
    watch_node_run,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS, _raster_cell_colours

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

AUTK = "curio.builtin/autk-grammar"
DATA = "views-data"
VIEWS = "views-node"
RECEIVER = "views-receiver"
#: How long a draw of the small dataflows below may take.
RUN_MS = 240000

#: Three squares side by side in the Loop, west to east, and first a row with
#: no place: the plot holds four rows, the map draws three.
ROWS = '''import geopandas as gpd
from shapely.geometry import box

squares = gpd.GeoDataFrame(
    {
        "name": ["no place", "west", "middle", "east"],
        "value": [1, 1, 2, 3],
        "geometry": [
            None,
            box(-87.6360, 41.8800, -87.6340, 41.8820),
            box(-87.6340, 41.8800, -87.6320, 41.8820),
            box(-87.6320, 41.8800, -87.6300, 41.8820),
        ],
    },
    crs="EPSG:4326",
)
squares.metadata = {"layerType": "polygons"}
return squares
'''

LAYER = {"dataRef": "input_0", "isPick": True, "getFnv": "value", "getFnvType": "quantitative"}
#: A map and a histogram of its squares' values in three bins, one value each,
#: linked: the plot names the map by its id.
LINKED = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": {"id": "city", "layerRefs": [LAYER]},
    "plot": {
        "id": "values", "dataRef": "input_0", "mark": "bar", "axis": ["value", "@transform"],
        "transform": {"preset": "binning-1d", "options": {"bins": 3}}, "events": ["brushX"],
    },
    "links": [{"source": "values", "target": "city", "action": "highlight"}],
}
#: The same, its plot and its layer also telling each other what the pointer is
#: over, which each paints in HOVER_COLOR (autk-map's and autk-plot's).
HOVERED = {**LINKED, "plot": {**LINKED["plot"], "events": ["brushX", "hover"]}}
HOVER_COLOR = (244, 162, 97)
#: Two maps of the squares, side by side; the first picks.
TWO_MAPS = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": [{"id": "north", "layerRefs": [LAYER]}, {"id": "south", "layerRefs": [{**LAYER, "isPick": False}]}],
}

# What a map of a node draws and lights (window.__curio_mapState), and each
# map's view (window.__curio_mapViews).
_STATE_JS = "([id, view]) => (window.__curio_mapState ? window.__curio_mapState(id, view) : null)"
_VIEWS_JS = "(id) => (window.__curio_mapViews ? window.__curio_mapViews(id) : null)"
# Where the elements of *selector* are across the page, each by its center.
_CENTERS_JS = """(selector) => [...document.querySelectorAll(selector)].map((element) => {
    const box = element.getBoundingClientRect();
    return (box.left + box.right) / 2;
})"""
# What *id* got over its interaction edges (node.data.interactions).
_INTERACTIONS_JS = """(id) => {
    const node = window.__curio_reactFlow.getNodes().find((n) => n.id === id);
    const got = node && node.data ? node.data.interactions : null;
    return Array.isArray(got) ? JSON.parse(JSON.stringify(got)) : null;
}"""
# Every value of *column* the roads of map *view* of node *id* hold, read from
# the features it drew (window.__curio_mapFeatureAt): under the feature's
# `compute`, where a pass of the node's own document writes it, else as the
# feature's own property, where a compute step upstream lifted it.
_DRAWN_VALUES_JS = """async ([id, table, view, column]) => {
    const state = await window.__curio_mapState(id, view);
    const drawn = (state && state[table] && state[table].drawn) || 0;
    const values = [];
    for (let at = 0; at < drawn; at++) {
        const feature = await window.__curio_mapFeatureAt(id, table, at, view);
        const value = feature ? ((feature.compute || {})[column] ?? feature[column]) : undefined;
        if (typeof value === 'number') values.push(value);
    }
    return { drawn, values };
}"""


def _node(node_id: str, node_type: str, x: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": 120, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _data_edge(source: str, target: str) -> dict:
    return {"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
            "sourceHandle": "out", "targetHandle": "in"}


def _spec(views: dict, *, receiver: bool = False) -> dict:
    nodes = [_node(DATA, "curio.builtin/data-loading", 0, ROWS), _node(VIEWS, AUTK, 700, json.dumps(views, indent=2))]
    edges = [_data_edge(DATA, VIEWS)]
    if receiver:
        nodes.append(_node(RECEIVER, AUTK, 1500, json.dumps({"map": {"layerRefs": [LAYER]}}, indent=2)))
        edges += [
            _data_edge(DATA, RECEIVER),
            {"id": f"reactflow__edge-{VIEWS}in/out-{RECEIVER}in/out", "type": "Interaction",
             "source": VIEWS, "target": RECEIVER, "sourceHandle": "in/out", "targetHandle": "in/out"},
        ]
    for node in nodes:
        if node["type"] == AUTK:
            node.update({"width": 900, "height": 420})
    return {"dataflow": {"name": "AutarkViews", "task": "", "nodes": nodes, "edges": edges}}


def _enter(page, app_frontend, current_server, spec: dict, prefix: str) -> dict:
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark Views",
        username=f"{prefix}_{uuid.uuid4().hex[:8]}",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    return session


def _lit_names(page, view: str) -> list | None:
    state = page.evaluate(_STATE_JS, [VIEWS, view]) or {}
    layer = state.get("input_0")
    return None if layer is None else sorted(str(feature.get("name")) for feature in layer.get("lit") or [])


def _wait_for(read, wanted, *, timeout_s: float = 30.0):
    """*read()*, asked until it returns *wanted*; the last answer."""
    deadline = time.monotonic() + timeout_s
    got = read()
    while got != wanted and time.monotonic() < deadline:
        time.sleep(0.25)
        got = read()
    return got


def _center(page, element_id: str) -> tuple[float, float]:
    box = page.locator(f"#{element_id}").bounding_box()
    assert box, f"#{element_id} is not on the page"
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def test_a_plot_linked_by_links_lights_on_its_map_exactly_the_rows_it_brushes_and_a_pick_selects_its_bar(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, _spec(LINKED), "autk_links")
    assert_autark_map_drawn(page, VIEWS, timeout=60000)
    assert_autark_plot_drawn(page, VIEWS, timeout=60000)
    frame_nodes(page, [VIEWS])
    plot = f"#autk-grammar-plot-{VIEWS}"

    # A pick on the middle square selects the second bar alone, of three none lit before it.
    lit_bars, read = wait_for_bars_lit(page, plot, [False, False, False], timeout_s=10.0)
    assert lit_bars == [False, False, False], f"the histogram lit the bars {lit_bars} before any pick, not none of three:\n{read}"
    page.mouse.dblclick(*_center(page, f"autk-grammar-map-{VIEWS}"))
    lit_bars, read = wait_for_bars_lit(page, plot, [False, True, False])
    assert lit_bars == [False, True, False], f"a pick on the middle square lit the bars {lit_bars}, not the second:\n{read}"

    # The first bar holds the row with no place and the west square: the map
    # lights exactly those two rows, and draws only the west square of them.
    area, bars = brush_area(page, plot), bar_boxes(page, plot)
    assert area and len(bars) == 3, f"the histogram drew {len(bars)} bars, not 3, or no brush: {area}"
    y = area["y"] + area["height"] / 2
    page.mouse.move(area["x"] + 1, y)
    page.mouse.down()
    page.mouse.move((bars[0]["right"] + bars[1]["left"]) / 2, y, steps=12)
    page.mouse.up()
    lit = _wait_for(lambda: _lit_names(page, "city"), ["no place", "west"])
    assert lit == ["no place", "west"], (
        f"a brush of the first bar lit {lit} on the linked map, not exactly its rows ['no place', 'west']"
    )


def _hovered_squares(page) -> list | None:
    """Which of the map's three squares, west to east, it draws in HOVER_COLOR,
    or None while its canvas shows none of them."""
    url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, VIEWS)
    colours, _ = _raster_cell_colours(base64.b64decode(url.split(",", 1)[1]), 1, 3)
    return colours and [max(abs(got - hover) for got, hover in zip(colour, HOVER_COLOR)) <= 8 for colour in colours[0]]


def _hovered_bars(page, plot: str, bars: list[dict]) -> list[bool]:
    """Which of the plot's *bars* light the part of them the map's pointer is over."""
    centers = page.evaluate(_CENTERS_JS, f"{plot} .autkHoverPart")
    return [any(bar["left"] < x < bar["right"] for x in centers) for bar in bars]


def test_a_plot_of_hover_events_and_its_map_light_what_the_pointer_is_over_in_the_other_until_it_leaves(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, _spec(HOVERED), "autk_hover")
    assert_autark_map_drawn(page, VIEWS, timeout=60000)
    assert_autark_plot_drawn(page, VIEWS, timeout=60000)
    frame_nodes(page, [VIEWS])
    plot = f"#autk-grammar-plot-{VIEWS}"
    bars = bar_boxes(page, plot)
    assert len(bars) == 3, f"the histogram drew {len(bars)} bars, not 3"
    away = empty_pane_point(page, VIEWS)

    # The second bar holds the middle square alone.
    page.mouse.move((bars[1]["left"] + bars[1]["right"]) / 2, (bars[1]["top"] + bars[1]["bottom"]) / 2)
    squares = _wait_for(lambda: _hovered_squares(page), [False, True, False])
    assert squares == [False, True, False], f"the pointer on the second bar lit the squares {squares}, not the middle one"
    page.mouse.move(*away)
    squares = _wait_for(lambda: _hovered_squares(page), [False, False, False])
    assert squares == [False, False, False], f"the squares {squares} stay lit once the pointer left the second bar"

    page.mouse.move(*_center(page, f"autk-grammar-map-{VIEWS}"))
    lit = _wait_for(lambda: _hovered_bars(page, plot, bars), [False, True, False])
    assert lit == [False, True, False], f"the pointer on the middle square lit the bars {lit}, not the second"
    page.mouse.move(*away)
    lit = _wait_for(lambda: _hovered_bars(page, plot, bars), [False, False, False])
    assert lit == [False, False, False], f"the bars {lit} stay lit once the pointer left the middle square"


def test_two_maps_of_one_table_each_reframe_alone_and_a_pick_is_sent_under_the_map_s_key(
    app_frontend: "FrontendPage", current_server: str, page,
):
    _enter(page, app_frontend, current_server, _spec(TWO_MAPS, receiver=True), "autk_two_maps")
    first, second = (f"autk-grammar-map-{autark_view_element(VIEWS, view)}" for view in (0, 1))
    for view in (0, 1):
        assert_autark_map_drawn(page, VIEWS, view=view, timeout=60000)
    frame_nodes(page, [VIEWS])

    def eyes():
        return [tuple(view["eye"]) if view else None for view in (page.evaluate(_VIEWS_JS, VIEWS) or [])]

    framed = eyes()
    assert len(framed) == 2 and all(framed), f"the node's two maps have the views {framed}"
    # Zoom into each map, then click the second and press R: it alone goes back.
    for canvas in (first, second):
        page.mouse.move(*_center(page, canvas))
        page.mouse.wheel(0, -400)
    zoomed = _wait_for(lambda: [eye != start for eye, start in zip(eyes(), framed)], [True, True])
    assert zoomed == [True, True], f"a wheel over each map moved {zoomed}"
    held = eyes()
    x, y = _center(page, second)
    page.mouse.click(x, y)
    page.keyboard.press("r")

    def close(a, b) -> bool:
        return a is not None and b is not None and math.dist(a, b) <= 1e-3 * max(1.0, abs(b[2]))

    reframed = _wait_for(lambda: [close(eye, start) for eye, start in zip(eyes(), framed)], [False, True])
    assert reframed == [False, True], f"R after a click on the second map reframed {reframed}, not the second alone"
    first_eye = eyes()[0]
    first_held = close(first_eye, held[0])
    assert first_held, f"R on the second map moved the first: {first_eye} from {held[0]}"

    # A pick (a double click, as autk-map picks) on the first map's middle
    # square reaches the linked node under the first map's key, naming the
    # middle square's row of the input.
    page.mouse.dblclick(*_center(page, first))

    def sent():
        for entry in page.evaluate(_INTERACTIONS_JS, RECEIVER) or []:
            if entry.get("nodeId") == VIEWS:
                details = entry.get("details") or {}
                return sorted(details), (details.get("autk_selection@north") or {}).get("data")
        return None

    got = _wait_for(sent, (["autk_selection@north"], [2]))
    assert got == (["autk_selection@north"], [2]), (
        f"a pick on the first map reached the linked node as {got}, not autk_selection@north naming row 2"
    )


def test_a_node_of_two_views_pinned_to_a_dashboard_draws_both_in_its_one_tile(
    app_frontend: "FrontendPage", current_server: str, page,
):
    from .test_dashboard_page_e2e import _open_dashboard, _save

    session = _enter(page, app_frontend, current_server, _spec(LINKED), "autk_views_tile")
    pin_node(page, VIEWS)
    _save(page)
    _open_dashboard(page, app_frontend.base_url, session["project"]["id"])
    assert_autark_map_drawn(page, VIEWS, timeout=120000)
    assert_autark_plot_drawn(page, VIEWS, timeout=120000)
    tile = page.locator(f'.react-flow__node[data-id="{VIEWS}"]')
    assert tile.count() == 1, "the dashboard shows the node in more than one tile, or none"
    assert tile.locator(f"#autk-grammar-map-{VIEWS}").count() == 1
    assert tile.locator(f"#autk-grammar-plot-{VIEWS}").count() == 1
    # The tile arranges them as the canvas does: side by side.
    map_box = page.locator(f"#autk-grammar-map-{VIEWS}").bounding_box()
    plot_box = page.locator(f"#autk-grammar-plot-{VIEWS}").bounding_box()
    assert map_box and plot_box and map_box["x"] + map_box["width"] <= plot_box["x"] + 1, (
        f"the tile's map {map_box} is not left of its plot {plot_box}"
    )


#: The test dataflow whose one node loads Back Bay and the Loop into a workspace
#: each, runs the shadow shader in both and draws four linked views (example 38
#: until it took the Shade package's nodes).
TWO_WORKSPACES = "dataflows/autark-grammar-two-workspaces.json"
TWO_WORKSPACES_NODE = "two-cities-sun"
#: The test dataflow that runs the same shadow shader on the same Loop extract
#: in a step of its own (example 07 until it took the Shade package's nodes), and
#: its map of the roads with their minutes of sun.
WGSL_PASS = "dataflows/autark-grammar-wgsl-pass.json"
WGSL_PASS_MAP = "sh-map"
#: How near the two areas' Loop must come to that dataflow's: the same roads, the
#: same buildings and the same shader give the same minutes of sun.
SUN_MEAN_TOLERANCE = 0.03
SHADED_SHARE_TOLERANCE = 0.03


def _sun_numbers(values: list) -> dict:
    """An area's roads, their mean minutes of sun, and the share of them that
    get at least an hour less sun than the area's sunniest road: those a
    building shades."""
    top = max(values)
    return {
        "roads": len(values),
        "mean": sum(values) / len(values),
        "shaded_share": sum(1 for value in values if value <= top - 60) / len(values),
    }


def _minutes(value) -> str:
    """A road's minutes of sun as one text whether the page read it as 600 or 600.0."""
    return format(float(value), "g")


def _minutes_counts(values: list) -> str:
    """How many roads get each number of minutes of sun, `minutes:roads`, from the least sun up."""
    counts = Counter(_minutes(value) for value in values)
    return ",".join(f"{minutes}:{counts[minutes]}" for minutes in sorted(counts, key=float))


def _minutes_digest(values: list) -> str:
    """A digest of every road's minutes of sun, in the order its map draws the
    roads: two runs that give every road the same minutes give the same one."""
    return hashlib.sha256(",".join(_minutes(value) for value in values).encode("utf-8")).hexdigest()


def _drawn_sun(page, node_id: str, table: str, view, label: str, column: str = "sunlight") -> list:
    read = page.evaluate(_DRAWN_VALUES_JS, [node_id, table, view, column])
    values = read["values"]
    assert read["drawn"] > 0 and len(values) == read["drawn"], (
        f"{label} drew {read['drawn']} roads, {len(values)} of them with their minutes of sun"
    )
    assert all(0 <= value <= 780 for value in values), f"{label}'s roads hold sun past 0 to 780 minutes"
    return values


def _open_example(page, app_frontend, current_server, example: str, name: str) -> None:
    from .walkthroughs import load_example_spec

    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=name,
        username=f"autk_sun_{uuid.uuid4().hex[:8]}",
        project_name=name,
        project_spec=load_example_spec(example),
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=600000)
    dismiss_toasts(page)


def test_two_areas_in_one_node_draw_each_view_in_its_pane_and_record_their_sun(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    """Each view of the node draws in its own pane, and its Loop gets the sun
    the test dataflow of the shader finds on the same roads: the share of roads
    a building shades and the mean minutes of sun, each near that one's."""
    _open_example(page, app_frontend, current_server, TWO_WORKSPACES, "Back Bay or the Loop")
    frame_nodes(page, [TWO_WORKSPACES_NODE])
    problems = []
    for view in (0, 1):
        assert_autark_map_drawn(page, TWO_WORKSPACES_NODE, view=view, timeout=120000)
        assert_autark_plot_drawn(page, TWO_WORKSPACES_NODE, view=view, timeout=120000)
        problem = autark_map_framing(page, TWO_WORKSPACES_NODE, view=view)
        if problem:
            problems.append(problem)
    assert not problems, "; ".join(problems)
    areas = {}
    for view, table in (("back_bay", "back_bay_road_sun"), ("loop", "loop_road_sun")):
        values = _drawn_sun(page, TWO_WORKSPACES_NODE, table, view, f"the two areas' map {view}")
        areas[view] = _sun_numbers(values)
        record_property(f"{view}_roads", areas[view]["roads"])
        record_property(f"{view}_mean_sun_minutes", round(areas[view]["mean"], 1))
        record_property(f"{view}_shaded_share", round(areas[view]["shaded_share"], 3))
        record_property(f"{view}_roads_by_sun_minutes", _minutes_counts(values))
        record_property(f"{view}_sun_minutes_sha256", _minutes_digest(values))

    _open_example(page, app_frontend, current_server, WGSL_PASS, "The shader in a step of its own")
    assert_autark_map_drawn(page, WGSL_PASS_MAP, timeout=120000)
    values_apart = _drawn_sun(page, WGSL_PASS_MAP, "table_osm_roads", 0, "the test dataflow's map")
    apart = _sun_numbers(values_apart)
    record_property("wgsl_pass_roads", apart["roads"])
    record_property("wgsl_pass_mean_sun_minutes", round(apart["mean"], 1))
    record_property("wgsl_pass_shaded_share", round(apart["shaded_share"], 3))
    record_property("wgsl_pass_roads_by_sun_minutes", _minutes_counts(values_apart))
    record_property("wgsl_pass_sun_minutes_sha256", _minutes_digest(values_apart))
    loop = areas["loop"]
    assert abs(loop["shaded_share"] - apart["shaded_share"]) <= SHADED_SHARE_TOLERANCE, (
        f"the two areas' Loop has {loop['shaded_share']:.1%} of its {loop['roads']} roads shaded, the test dataflow "
        f"{apart['shaded_share']:.1%} of its {apart['roads']}, on the same roads with the same shader"
    )
    assert abs(loop["mean"] - apart["mean"]) <= SUN_MEAN_TOLERANCE * apart["mean"], (
        f"the two areas' Loop roads get {loop['mean']:.0f} minutes of sun on average, the test dataflow's "
        f"{apart['mean']:.0f}, on the same roads with the same shader"
    )


PYTHON = "curio.builtin/python-computation"
#: The tables the two areas' node hands on: each area's five OpenStreetMap
#: layers, which its data section loads, then each area's roads with their
#: minutes of sun, which its passes write, in the passes' order.
TWO_WORKSPACES_LOADED = [
    f"{area}_{layer}" for area in ("back_bay", "loop") for layer in ("surface", "parks", "water", "roads", "buildings")
]
TWO_WORKSPACES_WRITTEN = ["back_bay_road_sun", "loop_road_sun"]
#: The Python node the test adds after the two areas' node: it reads each of the
#: node's tables by name, and returns, one row each, every table's rows, the
#: order the node handed the tables on in, and the minutes of sun of each of
#: the Loop's roads.
AFTER_BOTH = "after-two-cities"
AFTER_BOTH_CODE = (
    "import pandas as pd\n\n"
    "tables = {\n"
    + "".join(f'    "{name}": [!! input_0:{name} !!],\n' for name in TWO_WORKSPACES_LOADED + TWO_WORKSPACES_WRITTEN)
    + "}\n"
    "order = [str((getattr(frame, 'metadata', None) or {}).get('name')) for frame in input_0]\n"
    "loop = [!! input_0:loop_road_sun !!]\n"
    "rows = [{'what': 'table', 'name': name, 'value': float(len(frame))} for name, frame in tables.items()]\n"
    "rows += [{'what': 'order', 'name': name, 'value': float(at)} for at, name in enumerate(order)]\n"
    "rows += [{'what': 'sun', 'name': 'loop_road_sun', 'value': float(minutes)} for minutes in loop['sunlight']]\n"
    "return pd.DataFrame(rows)\n"
)
#: Example 35, the step whose render pass writes `street_sky`, each street with
#: its shares of what it sees, its sky map, and the Python node the test adds
#: after it, which returns the share of sky of each street.
EXAMPLE_35 = "35-autark-sky-seen-from-the-street.json"
EXAMPLE_35_LOAD, EXAMPLE_35_MEASURE, EXAMPLE_35_MAP = "sky-data", "sky-measure", "sky-map"
AFTER_35 = "after-sky-map"
AFTER_35_CODE = (
    "import pandas as pd\n\n"
    "streets = [!! input_0:street_sky !!]\n\n"
    "def sky_share(computed):\n"
    "    try:\n"
    "        return float(computed['render']['classes']['sky'])\n"
    "    except (KeyError, TypeError):\n"
    "        return float('nan')\n\n"
    "return pd.DataFrame({'sky': [sky_share(computed) for computed in streets['compute']]})\n"
)
#: A color edit of the two areas' node: its first map's surface drawn in another
#: color. The node draws again, and loads and computes nothing new.
EDITED_SURFACE_COLOR = "#e4dfd2"

# Each request the page sends that keeps an Autark node's hand-on in the
# sandbox (autkLayerMaterialize `persistLayersToBackend`): the node it is for,
# the bytes it sends and how long its answer takes.
_RECORD_HAND_ONS_JS = r"""() => {
    if (window.__curioHandOns) return;
    const posts = [];
    window.__curioHandOns = posts;
    const real = window.fetch.bind(window);
    window.fetch = async (url, init) => {
        const href = typeof url === 'string' ? url : (url && url.url) || '';
        const body = init && typeof init.body === 'string' ? init.body : '';
        if (!href.endsWith('/processJavaScriptCode') || !body.startsWith('{"code":"const __wrapper = ')) {
            return real(url, init);
        }
        const nodeId = (body.match(/"nodeId":"([^"]+)"/) || [])[1] || null;
        const started = performance.now();
        try {
            return await real(url, init);
        } finally {
            posts.push({ nodeId, bytes: new Blob([body]).size, ms: performance.now() - started });
        }
    };
}"""
_HAND_ONS_JS = "(id) => (window.__curioHandOns || []).filter((post) => post.nodeId === id)"


def _with_python_after(example: str, node_id: str, python_id: str, code: str) -> dict:
    """*example*'s dataflow, with a Python node of *code* added after *node_id*."""
    import copy

    from .walkthroughs import load_example_spec

    spec = copy.deepcopy(load_example_spec(example))
    nodes = spec["dataflow"]["nodes"]
    upstream = next(node for node in nodes if node["id"] == node_id)
    x = int(upstream.get("x") or 0) + int(upstream.get("width") or 900) + 120
    nodes.append({**_node(python_id, PYTHON, x, code), "y": int(upstream.get("y") or 0)})
    spec["dataflow"]["edges"].append(_data_edge(node_id, python_id))
    return spec


def _open_spec(page, app_frontend, current_server, spec: dict, name: str) -> float:
    """Open *spec* on a canvas of its own, Run All, and the seconds the run took."""
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=name,
        username=f"autk_hand_on_{uuid.uuid4().hex[:8]}",
        project_name=name,
        project_spec=spec,
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    page.evaluate(_RECORD_HAND_ONS_JS)
    started = time.monotonic()
    run_all_and_wait(page, timeout_ms=600000)
    dismiss_toasts(page)
    return time.monotonic() - started


def _python_read(page, python_id: str, upstream: str) -> dict:
    """What the Python node *python_id* returned, column by column, once it
    ran; it fails naming what *upstream* handed it when it did not run."""
    status = wait_for_node_settled(page, python_id, node_type="PYTHON_COMPUTATION", timeout_ms=300000)
    if status != "done":
        detail = read_node_error_text(node_locator(page, python_id)) or ""
        raise AssertionError(
            f"the Python node after {upstream} could not read what {upstream} handed it as input_0: {detail}"
        )
    artifact = page.evaluate(_OUTPUT_ARTIFACT_JS, python_id)
    assert artifact, f"the Python node after {upstream} shows no saved output"
    return load_artifact_as_dict(artifact)["data"]


def _rows_of(read: dict, what: str) -> list[tuple[str, float]]:
    """The rows of *read* (AFTER_BOTH_CODE's) of the kind *what*: each its name and value."""
    return [(name, value) for kind, name, value in zip(read["what"], read["name"], read["value"]) if kind == what]


def _megabytes(posts: list) -> float:
    return round(sum(post["bytes"] for post in posts) / 1e6, 2)


def test_a_python_node_after_a_node_of_two_workspaces_reads_its_12_tables_and_the_loops_sun(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    """A Python node after the two areas' node reads its 12 tables by name, and
    the Loop's roads with the minutes of sun its map drew, near those the test
    dataflow of the shader hands on from a step of its own for the same roads. What the node keeps in the
    sandbox, and how long that takes, is recorded on its first draw and on a
    redraw for a color edit."""

    first_s = _open_spec(
        page, app_frontend, current_server,
        _with_python_after(TWO_WORKSPACES, TWO_WORKSPACES_NODE, AFTER_BOTH, AFTER_BOTH_CODE), "Back Bay or the Loop, read on",
    )
    read = _python_read(page, AFTER_BOTH, f"the two areas' node {TWO_WORKSPACES_NODE}")
    tables = dict(_rows_of(read, "table"))
    assert sorted(tables) == sorted(TWO_WORKSPACES_LOADED + TWO_WORKSPACES_WRITTEN), (
        f"the Python node after the two areas' node read the tables {sorted(tables)}"
    )
    order = [name for name, _ in sorted(_rows_of(read, "order"), key=lambda row: row[1])]
    assert sorted(order) == sorted(TWO_WORKSPACES_LOADED + TWO_WORKSPACES_WRITTEN) and order[-2:] == TWO_WORKSPACES_WRITTEN, (
        f"the two areas' node handed its tables on in the order {order}: its own tables, then each its passes write"
    )
    assert all(tables[name] > 0 for name in ("back_bay_roads", "loop_roads", "back_bay_road_sun", "loop_road_sun")), tables
    assert tables["loop_road_sun"] == tables["loop_roads"], (
        f"the two areas' node handed on {tables['loop_road_sun']:.0f} Loop roads with their sun, of {tables['loop_roads']:.0f}"
    )
    handed_sun = [value for _, value in _rows_of(read, "sun")]
    frame_nodes(page, [TWO_WORKSPACES_NODE])
    assert_autark_map_drawn(page, TWO_WORKSPACES_NODE, view=1, timeout=120000)
    drawn_sun = _drawn_sun(page, TWO_WORKSPACES_NODE, "loop_road_sun", "loop", "the two areas' map loop")
    assert _minutes_counts(handed_sun) == _minutes_counts(drawn_sun), (
        "the Python node after the two areas' node read other minutes of sun for the Loop's roads than its map drew: "
        f"{_minutes_counts(handed_sun)[:300]} against {_minutes_counts(drawn_sun)[:300]}"
    )
    first_posts = page.evaluate(_HAND_ONS_JS, TWO_WORKSPACES_NODE)
    record_property("two_workspaces_run_all_s", round(first_s, 1))
    record_property("two_workspaces_hand_on_posts_first_draw", len(first_posts))
    record_property("two_workspaces_hand_on_mb_first_draw", _megabytes(first_posts))
    record_property("two_workspaces_hand_on_ms_first_draw", round(sum(post["ms"] for post in first_posts)))

    # A color edit: the node draws again, its data and its passes as they were.
    node = next(n for n in _with_python_after(TWO_WORKSPACES, TWO_WORKSPACES_NODE, AFTER_BOTH, AFTER_BOTH_CODE)["dataflow"]["nodes"]
                if n["id"] == TWO_WORKSPACES_NODE)
    edited = json.loads(node["content"])
    edited["map"][0]["layerRefs"][0]["color"] = EDITED_SURFACE_COLOR
    from .test_widget_tags_e2e import _open_tab

    _open_tab(page, TWO_WORKSPACES_NODE, "grammar")
    set_node_code(page, TWO_WORKSPACES_NODE, json.dumps(edited, indent=2))
    watch_node_run(page, TWO_WORKSPACES_NODE)
    started = time.monotonic()
    play_node(page, TWO_WORKSPACES_NODE)
    status = wait_for_node_run_to_end(page, TWO_WORKSPACES_NODE, node_type="AUTK_GRAMMAR", timeout_ms=600000)
    wait_for_run_guard_released(page, timeout_ms=600000)
    redraw_s = time.monotonic() - started
    assert status == "done", f"the two areas' node did not draw again after a color edit: {status}"
    redraw_posts = page.evaluate(_HAND_ONS_JS, TWO_WORKSPACES_NODE)[len(first_posts):]
    record_property("two_workspaces_redraw_s", round(redraw_s, 1))
    record_property("two_workspaces_hand_on_posts_redraw", len(redraw_posts))
    record_property("two_workspaces_hand_on_mb_redraw", _megabytes(redraw_posts))
    record_property("two_workspaces_hand_on_ms_redraw", round(sum(post["ms"] for post in redraw_posts)))

    # The Loop's sun is the sun the test dataflow's compute step hands on for
    # the same roads with the same shader, which its map draws.
    _open_example(page, app_frontend, current_server, WGSL_PASS, "The shader in a step of its own")
    assert_autark_map_drawn(page, WGSL_PASS_MAP, timeout=120000)
    apart = _sun_numbers(_drawn_sun(page, WGSL_PASS_MAP, "table_osm_roads", 0, "the test dataflow's map"))
    handed = _sun_numbers(handed_sun)
    assert abs(handed["shaded_share"] - apart["shaded_share"]) <= SHADED_SHARE_TOLERANCE, (
        f"the Loop the two areas' node hands on has {handed['shaded_share']:.1%} of its {handed['roads']} roads "
        f"shaded, the test dataflow {apart['shaded_share']:.1%} of its {apart['roads']}"
    )
    assert abs(handed["mean"] - apart["mean"]) <= SUN_MEAN_TOLERANCE * apart["mean"], (
        f"the Loop roads the two areas' node hands on get {handed['mean']:.0f} minutes of sun on average, "
        f"the test dataflow's {apart['mean']:.0f}"
    )


def _sky_measured_where_it_is_drawn(spec: dict) -> dict:
    """Example 35 with its render pass in the node that draws the map, which
    then loads nothing, computes and draws."""
    flow = spec["dataflow"]
    nodes = {node["id"]: node for node in flow["nodes"]}
    passes, drawn = (json.loads(nodes[node_id]["content"]) for node_id in (EXAMPLE_35_MEASURE, EXAMPLE_35_MAP))
    assert list(passes) == ["compute"] and list(drawn) == ["map"], (list(passes), list(drawn))
    nodes[EXAMPLE_35_MAP]["content"] = json.dumps({**passes, **drawn}, indent=2)
    flow["nodes"] = [node for node in flow["nodes"] if node["id"] != EXAMPLE_35_MEASURE]
    flow["edges"] = [edge for edge in flow["edges"] if EXAMPLE_35_MEASURE not in (edge["source"], edge["target"])]
    flow["edges"].append(_data_edge(EXAMPLE_35_LOAD, EXAMPLE_35_MAP))
    return spec


@pytest.mark.parametrize("measured", ["in_a_step_of_its_own", "where_it_is_drawn"])
def test_a_python_node_after_example_35s_sky_map_reads_each_streets_share_of_sky(
    app_frontend: "FrontendPage", current_server: str, page, measured: str,
):
    """Example 35's sky map hands on each street with the share of sky it
    sees, the table a render pass writes: every street its map draws. As the
    example ships, the map hands on what the step before it measured. With the
    pass in the map's own node, it hands on the table its pass writes."""

    spec = _with_python_after(EXAMPLE_35, EXAMPLE_35_MAP, AFTER_35, AFTER_35_CODE)
    if measured == "where_it_is_drawn":
        spec = _sky_measured_where_it_is_drawn(spec)
    _open_spec(page, app_frontend, current_server, spec, "Sky seen from the street, read on")
    shares = _python_read(page, AFTER_35, f"example 35's sky map {EXAMPLE_35_MAP}")["sky"]
    assert shares and all(isinstance(share, (int, float)) and 0 <= share <= 1 for share in shares), (
        f"the Python node after example 35's sky map read the shares of sky {shares[:20]}"
    )
    frame_nodes(page, [EXAMPLE_35_MAP])
    assert_autark_map_drawn(page, EXAMPLE_35_MAP, timeout=120000)
    # Its one map's state, asked with no view: a view of None reaches the page
    # as null, which names no view.
    state = page.evaluate("(id) => window.__curio_mapState(id)", EXAMPLE_35_MAP) or {}
    drawn = (state.get("street_sky") or {}).get("drawn")
    assert drawn == len(shares), (
        f"example 35's sky map drew {drawn} streets of street_sky, and handed on {len(shares)}"
    )
