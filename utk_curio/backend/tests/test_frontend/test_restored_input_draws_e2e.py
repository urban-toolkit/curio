"""Playwright E2E: a reopened chart or Autark map draws from its saved input (#711).

A grammar node draws from a restored input with no Play (``UniversalNode``,
"Drawing from a restored input"). On a reopen the node's editor briefly holds
``{}`` while Monaco loads, and the restored input arrives in that window, so
the node took it for an author wiring an empty node and never drew it. Here a
Python node feeds the node directly, its output saved; the dataflow runs, is
saved, left and reopened, and the node must draw with nobody pressing Play.

A map or a chart that nobody has written shows the document Curio starts it with
for its input, and is saved with none. Reopened, it must draw that document just
as well, and still be saved with none.

A map that also loads data or runs a pass has a result of its own, which its
run stores, and a reopened one draws that: all of a map with nothing wired in,
and the layer an input's map loads itself. A compute step, which only a browser
runs too, opens with its result, and so does the node below it. Each keeps its
check mark, the page asks the server for no run, and a pick on the map reaches
the table linked to it as after a run.

The map tests run the Autark node, which needs WebGPU: without an adapter they
fail.

The same cases, without a browser: ``universalNodeAutoRender.test.tsx`` and
``universalNodeMapOpensWithItsResult.test.tsx``.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_restored_input_draws_e2e.py -v
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_keyed_selection_between_charts_e2e import (
    AUTARK, CELLS, HEIGHTS, NAMES, UNITS, UNITS_CODE, _edge, _interaction, _node,
)
from .test_pick_lights_its_own_table_e2e import MAP_ID, PICKED, VIEW_ID, _pick_the_unit, _Tabs
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    api_json,
    assert_autark_map_drawn,
    assert_vega_canvas_rendered,
    frame_nodes,
    node_locator,
    read_node_error_text,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    run_node_and_wait,
    save_dataflow,
    stub_login_and_enter_workflow,
    wait_for_changes_kept,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

# A 10 x 10 grid of cells, each with its own value, so the map draws many
# colours (``assert_autark_map_drawn`` wants more than 8).
GRID_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "cells, pop = [], []\n"
    "for i in range(10):\n"
    "    for j in range(10):\n"
    "        x, y = -87.70 + 0.006 * i, 41.86 + 0.006 * j\n"
    "        cells.append(box(x, y, x + 0.005, y + 0.005))\n"
    "        pop.append(i * 10 + j)\n"
    'return gpd.GeoDataFrame({"pop": pop}, geometry=cells, crs="EPSG:4326")\n'
)
MAP_SPEC = json.dumps({"map": {"layerRefs": [{
    "dataRef": "input_0",
    "getFnv": "pop",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis",
}]}}, indent=2)

TABLE_CODE = (
    "import pandas as pd\n\n"
    "return pd.DataFrame({'category': ['a', 'b', 'c'], 'count': [3, 7, 5]})\n"
)
CHART_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": "bar",
    "encoding": {
        "x": {"field": "category", "type": "nominal"},
        "y": {"field": "count", "type": "quantitative"},
    },
}, indent=2)

#: The table a map's own pass writes, the layer another loads under its input, and that map.
SCALED, UNDER, OVER_ID = "squares_scaled", "under", "reopen-over"
#: A compute step of the loader's squares, and the Python node that reads what it computed.
STEP_ID, BELOW_ID = "reopen-step", "reopen-below"
#: Where a page posts a node's code to run or a browser's result to store, and a run of the dataflow to start.
RUN_PATHS = ("/processPythonCode", "/processJavaScriptCode", "/runs")


def _squares(table: str) -> dict:
    """The units' squares (``UNITS_CODE``) as a map's data section holds them, which reads no file."""
    features = []
    for unit in UNITS:
        x, y = -87.63 + CELLS[unit][0] * 0.002, 41.88 + CELLS[unit][1] * 0.002
        ring = [[x + dx * 0.0008, y + dy * 0.0008] for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
        features.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                         "properties": {"name": NAMES[unit], "height": HEIGHTS[unit]}})
    return {"type": "geojson", "outputTableName": table,
            "geojsonObject": {"type": "FeatureCollection", "features": features}}


def _own_results_spec() -> dict:
    """A map of squares it loads and a pass scales by a widget, which feeds the
    table linked to it; a map of a loader's squares over some of its own; and a
    compute step of the loader's squares, with a Python node below it."""
    colored = {"getFnvType": "quantitative", "colorMapInterpolator": "interpolateViridis"}
    alone = _node(MAP_ID, AUTARK, 0, 0, json.dumps({
        "data": [_squares("squares")],
        "compute": [{"dataRef": "squares", "attributes": {"h": "height"}, "wgslFunction": "return h * [!! times !!];",
                     "outputColumnName": "scaled", "outputTableName": SCALED, "layerType": "polygons"}],
        "map": {"layerRefs": [{"dataRef": SCALED, "getFnv": "compute.scaled", "isPick": True, **colored}]},
    }, indent=2))
    alone["metadata"]["widgets"] = [{"name": "times", "type": "slider", "default": 2.5,
                                     "options": {"min": 0.5, "max": 5, "step": 0.5}}]
    over = _node(OVER_ID, AUTARK, 650, 600, json.dumps({
        "data": [_squares(UNDER)],
        "map": {"layerRefs": [{"dataRef": UNDER}, {"dataRef": "[!! input_0 !!]", "getFnv": "height", **colored}]},
    }, indent=2))
    step = _node(STEP_ID, AUTARK, 1300, 0, json.dumps({"compute": [{
        "dataRef": "input_0", "attributes": {"h": "properties.height"}, "wgslFunction": "return h * 2.0;",
        "outputColumnName": "twice",
    }]}, indent=2))
    return {"dataflow": {
        "name": "Restored maps", "task": "", "timestamp": 1789193389280, "provenance_id": "Restored maps",
        "nodes": [
            alone, _node(VIEW_ID, "curio.builtin/vis-simple", 650, 0, ""),
            _node("reopen-units", "curio.builtin/data-loading", 0, 600, UNITS_CODE), over, step,
            _node(BELOW_ID, "curio.builtin/python-computation", 1300, 600, "return input_0[['name', 'twice']]\n"),
        ],
        "edges": [_edge(MAP_ID, VIEW_ID), _interaction(MAP_ID, VIEW_ID), _edge("reopen-units", OVER_ID),
                  _edge("reopen-units", STEP_ID), _edge(STEP_ID, BELOW_ID)],
    }}


def _spec(name: str, producer: tuple[str, str], drawer: tuple[str, str, str]) -> dict:
    """A Python node, its output saved, feeding one grammar node directly."""
    producer_id, producer_code = producer
    drawer_id, drawer_type, drawer_spec = drawer
    node = lambda node_id, node_type, x, content, **extra: {  # noqa: E731
        "id": node_id, "type": node_type, "x": x, "y": 0, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}, **extra,
    }
    return {"dataflow": {
        "name": name, "task": "", "timestamp": 1789193389280, "provenance_id": name,
        "nodes": [
            node(producer_id, "curio.builtin/data-loading", 0, producer_code, saveOutputDataset=True),
            node(drawer_id, drawer_type, 645, drawer_spec),
        ],
        "edges": [{
            "id": f"e-{producer_id}-{drawer_id}", "source": producer_id, "target": drawer_id,
            "sourceHandle": "out", "targetHandle": "in",
        }],
    }}


def _open(page, app_frontend, current_server, *, username: str, spec: dict) -> dict:
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        name="Restored Input", username=username, project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    for node in spec["dataflow"]["nodes"]:
        node_locator(page, node["id"]).wait_for(state="visible", timeout=45000)
    return session


def _run_save_and_reopen(page, app_frontend, session: dict, producer_id: str) -> None:
    """Run the dataflow, save it with the producer's output, leave and reopen it."""
    run_all_and_wait(page, timeout_ms=240000)
    _save_and_reopen(page, app_frontend, session, producer_id)


def _play_save_and_reopen(page, app_frontend, session: dict, producer_id: str) -> None:
    """Play the producer alone, save the dataflow with its output, leave and
    reopen it."""
    run_node_and_wait(page, producer_id, node_type="DATA_LOADING", timeout_ms=120000)
    _save_and_reopen(page, app_frontend, session, producer_id)


def _is_saved_with_no_document(current_server: str, session: dict, node_id: str, when: str) -> None:
    """Nobody has written *node_id*, and the dataflow says so *when*."""
    saved = api_json(f"{current_server}/api/projects/{session['project']['id']}", session["token"])
    content = next(n.get("content") or "" for n in saved["spec"]["dataflow"]["nodes"] if n["id"] == node_id)
    assert content.strip() in ("", "{}"), f"{when}, {node_id} holds a document that nobody wrote: {content}"


def _save_and_reopen(page, app_frontend, session: dict, producer_id: str) -> None:
    """Save the dataflow with the producer's output, leave and reopen it."""
    saved = save_dataflow(page)
    outputs = [o.get("node_id") for o in (saved.get("outputs") or [])]
    assert producer_id in outputs, f"the save did not record {producer_id}'s output: {outputs}"
    _reopen(page, app_frontend, session, producer_id)


def _reopen(page, app_frontend, session: dict, node_id: str) -> None:
    """Leave the dataflow and open it again, until *node_id* is on its canvas."""
    page.goto(f"{app_frontend.base_url}/projects")
    page.wait_for_load_state("domcontentloaded")
    page.goto(f"{app_frontend.base_url}/dataflow/{session['project']['id']}")
    node_locator(page, node_id).wait_for(state="visible", timeout=45000)


def _assert_drawn_with_no_play(page, node_id: str) -> None:
    """The reopened map draws, and the node ends Done."""
    assert_autark_map_drawn(page, node_id, timeout=90000, attach_as=f"{node_id} after the reopen")
    status = wait_for_node_settled(page, node_id, node_type="autk-grammar", timeout_ms=60000)
    detail = read_node_error_text(node_locator(page, node_id)) if status == "error" else ""
    assert status == "done", f"the reopened map {node_id} ended {status}: {detail}"


def test_a_reopened_autark_map_draws_from_its_saved_input(
    app_frontend: "FrontendPage", current_server: str, page,
):
    producer, drawer = "reopen-grid", "reopen-map"
    session = _open(page, app_frontend, current_server, username="restored_input_map",
                    spec=_spec("Restored map", (producer, GRID_CODE),
                               (drawer, "curio.builtin/autk-grammar", MAP_SPEC)))
    require_webgpu(page)

    _run_save_and_reopen(page, app_frontend, session, producer)

    # Nobody presses Play: the restored input is enough.
    frame_nodes(page, [drawer])
    _assert_drawn_with_no_play(page, drawer)


def test_reopened_maps_draw_what_they_loaded_and_computed_and_ask_for_no_run(
    app_frontend: "FrontendPage", current_server: str, page,
):
    session = _open(page, app_frontend, current_server, username="restored_own_maps", spec=_own_results_spec())
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=240000)
    wait_for_changes_kept(page)
    read = page.evaluate(_OUTPUT_ARTIFACT_JS, BELOW_ID)
    assert read, "the node below the compute step shows no result before the dataflow is left"

    asked: list[str] = []
    # The history lists the linked view's draw at an address that ends in /runs too.
    page.on("request", lambda request: asked.append(request.url) if request.method == "POST"
            and request.url.endswith(RUN_PATHS) and "/history/" not in request.url else None)
    _reopen(page, app_frontend, session, MAP_ID)
    frame_nodes(page, [MAP_ID, OVER_ID])
    for node_id, tables in ((MAP_ID, [SCALED]), (OVER_ID, [UNDER, "input_0"])):
        _assert_drawn_with_no_play(page, node_id)
        state = page.evaluate("(id) => window.__curio_mapState(id)", node_id) or {}
        drawn = {table: layer["drawn"] for table, layer in state.items()}
        assert drawn == dict.fromkeys(tables, len(UNITS)), f"{node_id} drew {drawn}"
    # The compute step shows what it made, and the node below it the result it had.
    assert page.evaluate(_OUTPUT_ARTIFACT_JS, STEP_ID), "the compute step shows no result"
    assert page.evaluate(_OUTPUT_ARTIFACT_JS, BELOW_ID) == read
    for node_id in (MAP_ID, OVER_ID, STEP_ID, BELOW_ID):
        expect(node_locator(page, node_id).locator('[data-curio-node-icon] [data-tooltip="Executed"]')).to_have_count(1, timeout=30000)

    # The first map's table and its picks are those of the run: the pick lights the row it stands for.
    view = _Tabs(page, ["squares", SCALED])
    _pick_the_unit(page)
    view.open(SCALED, NAMES[PICKED])
    expect(view.lit).to_have_count(1, timeout=30000)
    expect(view.lit).to_contain_text(NAMES[PICKED])
    assert asked == [], f"opening the dataflow again asked the server to run {asked}"


def test_a_reopened_map_that_nobody_has_written_draws_what_curio_starts_it_with(
    app_frontend: "FrontendPage", current_server: str, page,
):
    producer, drawer = "starter-grid", "starter-map"
    session = _open(page, app_frontend, current_server, username="restored_starter_map",
                    spec=_spec("Restored map nobody wrote", (producer, GRID_CODE),
                               (drawer, "curio.builtin/autk-grammar", "")))
    require_webgpu(page)

    _play_save_and_reopen(page, app_frontend, session, producer)
    _is_saved_with_no_document(current_server, session, drawer, "before the reopen")

    frame_nodes(page, [drawer])
    _assert_drawn_with_no_play(page, drawer)

    save_dataflow(page)
    _is_saved_with_no_document(current_server, session, drawer, "once drawn after the reopen")


def test_a_reopened_chart_draws_from_its_saved_input(
    app_frontend: "FrontendPage", current_server: str, page,
):
    producer, drawer = "reopen-table", "reopen-chart"
    session = _open(page, app_frontend, current_server, username="restored_input_chart",
                    spec=_spec("Restored chart", (producer, TABLE_CODE),
                               (drawer, "curio.builtin/vis-vega", CHART_SPEC)))

    _run_save_and_reopen(page, app_frontend, session, producer)

    frame_nodes(page, [drawer])
    assert_vega_canvas_rendered(page, drawer, timeout=90000)


def test_a_reopened_chart_that_nobody_has_written_draws_what_curio_starts_it_with(
    app_frontend: "FrontendPage", current_server: str, page,
):
    producer, drawer = "starter-table", "starter-chart"
    session = _open(page, app_frontend, current_server, username="restored_starter_chart",
                    spec=_spec("Restored chart nobody wrote", (producer, TABLE_CODE),
                               (drawer, "curio.builtin/vis-vega", "")))

    _play_save_and_reopen(page, app_frontend, session, producer)
    _is_saved_with_no_document(current_server, session, drawer, "before the reopen")

    frame_nodes(page, [drawer])
    assert_vega_canvas_rendered(page, drawer, timeout=90000)

    save_dataflow(page)
    _is_saved_with_no_document(current_server, session, drawer, "once drawn after the reopen")
