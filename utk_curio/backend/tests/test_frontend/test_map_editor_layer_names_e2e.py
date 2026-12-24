"""Playwright E2E: the names a map reads a Map Editor's layers by.

1. A compute step hands two layers to a Map Editor with no edit, which feeds
   two maps: the document of one names the layers, the other's reads them with
   layer chips. The two maps are pinned, and nothing else. The dashboard's page,
   which has the Map Editor's saved output and not its input, draws both layers
   whole on both maps, as the canvas does.
2. An Autark node's streets go through a Map Editor to a map of two inputs,
   whose document calls them ``input_0``, the name of their input. A new layer
   is made in the Map Editor and a point of it drawn on the map with the mouse:
   the streets stay on the map, before Commit edits and after.

Each test reads which tables a map draws and how many features of each
(``window.__curio_mapState``), not a frame. They run Autark maps, which need
WebGPU: without an adapter they fail.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_map_editor_layer_names_e2e.py -v
"""
from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .test_autark_compute_tables_e2e import SOURCE, VALUES, _pass
from .test_dashboard_page_e2e import _open_dashboard
from .test_map_edits_e2e import (
    _MAP_STATE_JS,
    _SHOWN_JS,
    EDIT_TYPE,
    MAP_TYPE,
    NO_EDITS,
    RUN_MS,
    _assert_linked,
    _commit,
    _done,
    _edited_map,
    _edits_of,
    _enter,
    _fill_every_field,
    _map,
    _wait_for_count_of_edits,
    _wait_for_redraw,
)
from .test_map_network_tools_e2e import LINES, _at
from .test_widget_tags_e2e import _open_tab
from .utils import (
    assert_in_view,
    dismiss_toasts,
    frame_nodes,
    keep_drawing,
    node_locator,
    read_node_error_text,
    run_all_and_wait,
    save_dataflow,
    wait_for_run_guard_released,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

DATA, STEP, TREES, EDIT, MAP = "names-data", "names-step", "names-trees", "names-edit", "names-map"
BY_NAME, BY_CHIP = "names-map-by-name", "names-map-by-chip"
#: What the map is called on the canvas, so the node says which one it is linked to.
MAP_TITLE = "Street map"
#: The layer made in the Map Editor.
FINDINGS = "findings"

#: The first of the blocks alone, a layer of its own. autk-db cuts each layer a
#: map loads to the first one: the blocks stay whole only where they go first.
CORNER = {"type": "geojson", "outputTableName": "corner", "geojsonObject": {
    **SOURCE["geojsonObject"], "features": SOURCE["geojsonObject"]["features"][:1],
}}
#: The streets, eleven lines near the Loop, as an Autark data section holds them.
STREETS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [list(corner) for corner in corners]},
     "properties": {"segment_id": segment}}
    for segment, corners in LINES.items()
]}
#: Points among the streets.
TREE_PLACES = [_at(2, 4), _at(4, 9), _at(9, 9)]
TREES_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import Point\n"
    f"places = {TREE_PLACES}\n"
    'return gpd.GeoDataFrame({"tree": list(range(len(places)))}, geometry=[Point(place) for place in places], crs=4326)\n'
)


def _node(node_id: str, node_type: str, x: int, y: int, content: str, **more) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content, "in": "DEFAULT", "out": "DEFAULT",
        "goal": "", "metadata": {"keywords": []}, **more,
    }


def _edge(source: str, target: str, handle: str = "in") -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}{handle}",
        "source": source, "target": target, "sourceHandle": "out", "targetHandle": handle,
    }


def _of_layers(*names: str) -> str:
    """A map's document that draws the tables *names*."""
    return json.dumps({"map": {"layerRefs": [{"dataRef": name} for name in names]}}, indent=2)


def _enter_and_run(page, app_frontend, current_server, username: str, name: str, nodes: list[dict], edges: list[dict]) -> str:
    """Sign in, open a dataflow of *nodes* and *edges* as one's own and run it: its id."""
    spec = {"dataflow": {"name": name, "task": "", "nodes": nodes, "edges": edges}}
    session = _enter(page, app_frontend, current_server, spec, username, name=name)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    for node in nodes:
        _done(page, node["id"], node["type"])
    wait_for_run_guard_released(page, timeout_ms=RUN_MS)
    return session["project"]["id"]


def _wait_for_drawn(page, expected: dict[str, dict[str, int]], when: str, *, timeout_s: float = 120) -> None:
    """Wait until each map of *expected* draws the tables it says, each by the
    name the map's document reads it by, with as many features, and no other."""
    deadline = time.monotonic() + timeout_s
    while True:
        drawn = {
            map_id: {table: layer["drawn"] for table, layer in (page.evaluate(_MAP_STATE_JS, map_id) or {}).items()}
            for map_id in expected
        }
        if drawn == expected:
            return
        if time.monotonic() >= deadline:
            errors = {map_id: read_node_error_text(node_locator(page, map_id)) for map_id in expected}
            raise AssertionError(f"{when}, the maps draw {drawn}, not {expected}; their errors: {errors}")
        page.wait_for_timeout(250)


def test_a_dashboard_draws_the_layers_a_map_editor_hands_on_by_their_names_and_by_their_chips(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """A compute step's four blocks and their corner go through a Map Editor
    with no edit to two pinned maps, one by the layers' names and one by their
    chips. The dashboard's page, opened after the run, draws both layers on
    both maps, as the canvas does."""
    project_id = _enter_and_run(page, app_frontend, current_server, "map_editor_names_dash_e2e", "Block layers", [
        _node(DATA, MAP_TYPE, 0, 0, json.dumps({"data": [SOURCE, CORNER]}, indent=2)),
        _node(STEP, MAP_TYPE, 700, 0, json.dumps({"compute": [_pass()]}, indent=2)),
        _node(EDIT, EDIT_TYPE, 1400, 0, NO_EDITS),
        _node(BY_NAME, MAP_TYPE, 2100, 0, _of_layers("blocks", "corner"), dashboardPinned=True),
        _node(BY_CHIP, MAP_TYPE, 2100, 520, _of_layers("[!! input_0:blocks !!]", "[!! input_0:corner !!]"), dashboardPinned=True),
    ], [_edge(DATA, STEP), _edge(STEP, EDIT), _edge(EDIT, BY_NAME), _edge(EDIT, BY_CHIP)])
    both = {"blocks": len(VALUES), "corner": 1}
    _wait_for_drawn(page, {BY_NAME: both, BY_CHIP: both}, "on the canvas")

    save_dataflow(page)
    # Off the canvas first: it can still save on its way out.
    page.goto("about:blank")
    _open_dashboard(page, app_frontend.base_url, project_id)
    _wait_for_drawn(page, {BY_NAME: both, BY_CHIP: both}, "on the dashboard's page")


def test_a_point_drawn_in_a_new_layer_leaves_the_layer_the_map_calls_by_its_inputs_name(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The streets, which an Autark node names, are the only layer the Map
    Editor hands the map on ``input_0``, beside the trees on ``input_1``. A new
    layer made in the Map Editor, and a point of it drawn on the map, leave
    both where they were, before Commit edits and after."""
    streets = {"data": [{"type": "geojson", "outputTableName": "streets", "geojsonObject": STREETS}]}
    _enter_and_run(page, app_frontend, current_server, "map_editor_names_new_e2e", "Street findings", [
        _node(DATA, MAP_TYPE, 0, 0, json.dumps(streets, indent=2)),
        _node(TREES, "curio.builtin/data-loading", 0, 520, TREES_CODE),
        _node(EDIT, EDIT_TYPE, 700, 0, NO_EDITS),
        _node(MAP, MAP_TYPE, 1400, 0, _of_layers("input_0", "input_1"), title=MAP_TITLE),
    ], [
        _edge(DATA, EDIT), _edge(EDIT, MAP), _edge(TREES, MAP, "in_1"),
        {"id": f"i-{EDIT}-{MAP}", "source": EDIT, "target": MAP,
         "sourceHandle": "in/out", "targetHandle": "in/out", "type": "Interaction"},
    ])
    fed = {"input_0": len(LINES), "input_1": len(TREE_PLACES)}
    _wait_for_drawn(page, {MAP: fed}, "after Run All")

    frame_nodes(page, [EDIT, MAP])
    _open_tab(page, EDIT, "output")
    _assert_linked(page, EDIT, MAP, MAP_TITLE)
    edit = node_locator(page, EDIT)
    edit.get_by_test_id("interaction-new-layer-open").click()
    edit.get_by_test_id("interaction-new-layer-name").fill(FINDINGS)
    keep_drawing(page, _map(MAP))
    # A layer of points, as the form offers first, opened to draw into.
    edit.get_by_test_id("interaction-new-layer-create").click()
    expect(edit.get_by_test_id("interaction-active-layer")).to_have_attribute("data-layer", FINDINGS)
    expect(edit).to_contain_text("Click on the map to place a point.")
    _wait_for_redraw(page, MAP, "the new layer")
    _wait_for_drawn(page, {MAP: fed}, "with a new layer made in the Map Editor")

    expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "draw")
    dismiss_toasts(page)
    box = page.locator(_map(MAP)).bounding_box()
    assert box, "the map has no layout box"
    place = assert_in_view(page, box["x"] + 0.55 * box["width"], box["y"] + 0.55 * box["height"], "the map's middle")
    assert page.evaluate(_SHOWN_JS, [_map(MAP), *place]), "something lies over the middle of the map"
    page.mouse.click(*place)
    form = edit.get_by_test_id("interaction-property-form")
    form.wait_for(state="visible", timeout=10000)
    _fill_every_field(form)
    keep_drawing(page, _map(MAP))
    form.get_by_test_id("interaction-form-submit").click()
    code, _keywords = _wait_for_count_of_edits(page, EDIT, 1, "the point's add")
    (point,) = _edits_of(code)[0]
    assert (point["op"], point["geometry"]["type"]) == ("add", "Point"), point
    _wait_for_redraw(page, MAP, "the point's add")
    _wait_for_drawn(page, {MAP: {**fed, FINDINGS: 1}}, "with a point drawn in the new layer")

    _commit(page, EDIT, [EDIT], [MAP], below=1)
    _wait_for_drawn(page, {MAP: {**fed, FINDINGS: 1}}, "after Commit edits")
