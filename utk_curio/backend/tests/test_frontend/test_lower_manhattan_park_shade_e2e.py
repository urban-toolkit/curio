"""Lower Manhattan's parks in the shadow of their towers, on the canvas, as
three scenarios (step 18 of the #914 plan: komar41's ShadowsAnywhere, re-made
on Curio's nodes).

The shipped test dataflow ``lower-manhattan-park-shade.json``: an Autark data
node reads OpenStreetMap's parks of a box, the Financial District to City
Hall, and the buildings of a box about 300 m larger on every side, up to the
extract's edge, from ``lower_mnt.osm.pbf``, which the backend serves, so the
run needs no network. Building heights, Open-air parks and Buildings around
parks, which holds the Distance from a park and the Tall building height as
widgets, are the context, with the Season node, a Python node wired into
every Accumulated Shadow. In
Existing, Towers removed and Height cap (whose Map Editor nodes remove or cut
down the building parts Buildings around parks marks, each linked to the map
of the buildings it feeds), Rasterize Buildings
(``curio.rasterization@1``) and Accumulated Shadow
(``model.scout.deep-umbra@1``) give the shadow, Shade per park measures it in
each park, and Autark maps draw the buildings in 3D and the shadow. The
Vega-Lite package's Dots with a range charts each park's minutes of shadow in the three
scenarios, and for each what-if a Raster Calculator takes the change in shadow
cell by cell and a Python node park by park, which Autark maps after them
draw.

Run All in the browser runs the whole dataflow:

1. Open-air parks hands on the 29 parks; Buildings around parks marks 527
   building parts; Towers removed hands on every other part, and Height cap
   every part, the marked ones 60 m tall.
2. The rows the chart reads hold each park's mean minutes of shadow in each
   scenario, each circle's the parks its Shade per park node hands on, in
   their order, under its scenario box: on average over the parks within
   half a minute of the run
   ``test_lower_manhattan_park_shade.py`` pins, and in every park the least
   with the towers removed and the most as they are. The chart draws in the
   three scenarios' colors.
3. Each what-if's change in shadow is a raster on the shadows' grid, 1024 by
   1280 cells in EPSG:3395, cell for cell the what-if's shadow minus
   Existing's, that takes shadow away on the whole, and each park's change in
   shade, column for column the what-if's Shade per park minus Existing's,
   matched by the park's name, takes shadow away in every park. The Autark map
   after each change draws it.
4. Each scenario's buildings and shadow draw, and each what-if's Map Editor
   node edits on the map of its buildings.
5. The page keeps at most four DuckDB-Wasm workers alive at once while the
   dataflow runs, and none once every map has drawn, each draw of a shadow or
   its change, which are rasters, ending its own: in Firefox, ten maps that
   each kept theirs ran out of memory loading DuckDB's spatial extension. A
   map of buildings or parks alone has none (adapters/node/autkDrawnDirectly.ts).
   Opened again, the ten maps draw from the outputs the run kept, under the
   same bound.

Every map shows its layer menu and its legend. The legend is titled as its
layer is, and labels the color range it shares with the maps of its kind: 0
to 550 m for the buildings, 0 to 720 minutes for the shadow, and -720 to 720
minutes, centered on no change, for a change. The close-ups of the ten maps
are the frames.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_lower_manhattan_park_shade_e2e.py -v
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from playwright.sync_api import expect

from .test_map_edits_e2e import _assert_linked
from .test_widget_tags_e2e import _open_tab
from .utils import (
    REPO_ROOT,
    _COLOR_PIXELS_JS,
    _OUTPUT_ARTIFACT_JS,
    api_json,
    assert_autark_map_drawn,
    assert_map_legend,
    assert_vega_canvas_rendered,
    assert_vega_charts_fit,
    frame_nodes,
    load_artifact_as_dict,
    load_raster_cells,
    node_locator,
    read_node_error_text,
    require_owner_view,
    run_all_and_wait,
    save_dataflow,
    save_node_closeup,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

DATAFLOW = Path(REPO_ROOT) / "docs" / "examples" / "dataflows" / "lower-manhattan-park-shade.json"
TEST_NAME = "test_three_scenarios_of_lower_manhattans_park_shade_are_charted_and_mapped"
PACKAGES = ("curio.rasterization@1", "curio.vega-lite@1", "model.scout.deep-umbra@1")
#: The scenarios, in the order the chart reads them, and the key of their nodes.
SCENARIOS = (("existing", "Existing", "existing"), ("towers-removed", "Towers removed", "removed"),
             ("height-cap", "Height cap", "capped"))
PARKS = 29
BUILDING_ROWS = 2688
MARKED_ROWS = 527
TALL_HEIGHT_M = 60
GRID = (1024, 1280)
#: Each scenario's mean over the parks of their mean minutes of shadow in
#: summer, from run 44755514938: a building part OpenStreetMap gives no height
#: is handed on with none, so the example's Default height widget, 10 m, gives
#: it its height, where the loader wrote 6 m into it before.
MEAN_OVER_PARKS = {"existing": 273.83, "towers-removed": 148.38, "height-cap": 220.93}
MINUTES = 0.5
#: The diverging schemes the maps of a change use: a legend labels their middle too.
DIVERGING = {"interpolateRdBu", "interpolateRdYlBu"}
COMPARE_TYPE = "curio.builtin/compare-scenarios"
DOTS_TYPE = "curio.vega-lite/dots-with-a-range"
CALCULATOR_TYPE = "curio.rasterization/raster-calculator"
PYTHON_TYPE = "curio.builtin/python-computation"
MAP_EDITS_TYPE = "curio.builtin/edit-features"
#: The chart, which keeps the id of the Compare Scenarios node it replaced, as
#: each change does.
CHART = "park-shade-chart"
#: The most DuckDB-Wasm workers the page keeps alive at once: one for each
#: autk-db database, which the page makes four at a time
#: (adapters/node/autkDbClose.ts).
MOST_DUCKDB_WORKERS = 4

# Before the page's own scripts: each worker the page makes and each it ends
# (terminate()), by the URL of its script, in the page's own order. autk-db
# ends a database's DuckDB worker so before the page makes the next database;
# the browser's reports of a worker's start and close come from each worker's
# own thread, and need not keep that order.
_COUNT_WORKERS_INIT = """(() => {
    const Native = window.Worker;
    if (!Native || window.__curioWorkers) return;
    const events = window.__curioWorkers = [];
    const urls = new WeakMap();
    const ended = new WeakSet();
    window.Worker = new Proxy(Native, {
        construct(target, args, newTarget) {
            const worker = Reflect.construct(target, args, newTarget);
            let url = String(args[0]);
            try {
                url = new URL(url, location.href).href;
            } catch (error) {
                // Kept as the page wrote it.
            }
            urls.set(worker, url);
            events.push([url, 1]);
            return worker;
        },
    });
    const terminate = Native.prototype.terminate;
    Native.prototype.terminate = function (...rest) {
        if (urls.has(this) && !ended.has(this)) {
            ended.add(this);
            events.push([urls.get(this), -1]);
        }
        return terminate.apply(this, rest);
    };
})();"""

# The starts and ends _COUNT_WORKERS_INIT keeps, of the page now open.
_WORKER_EVENTS_JS = "() => window.__curioWorkers || null"

# Inside a worker: whether DuckDB-Wasm runs there, asked until it has had
# *wait* ms to start. DuckDB sets these as it instantiates its module.
_RUNS_DUCKDB_JS = """async (wait) => {
    const deadline = Date.now() + wait;
    for (;;) {
        if (globalThis.DUCKDB_RUNTIME !== undefined || globalThis.DUCKDB_BINDINGS !== undefined) return true;
        if (Date.now() >= deadline) return false;
        await new Promise((resolve) => setTimeout(resolve, 50));
    }
}"""


class _DuckdbWorkers:
    """The DuckDB-Wasm workers of the page now open, each start and end in the
    page's own order (_COUNT_WORKERS_INIT).

    autk-db starts each database's DuckDB in a worker of its own, made from a
    blob URL. Each worker the page starts is asked, inside it, whether DuckDB
    runs there, so the page's other workers (Monaco's) are not counted; a blob
    worker that could not say is counted, so the bound misses none.
    """

    def __init__(self, page) -> None:
        # Whether each worker runs DuckDB, by the URL of its script; None until it says.
        self.duckdb: dict[str, bool | None] = {}
        page.add_init_script(_COUNT_WORKERS_INIT)
        page.on("worker", self._started)

    def _started(self, worker) -> None:
        url = worker.url
        self.duckdb[url] = None
        blob = url.startswith("blob:")
        try:
            # Only a blob worker can be autk-db's: another is asked once.
            self.duckdb[url] = bool(worker.evaluate(_RUNS_DUCKDB_JS, 30000 if blob else 0))
        except Exception:
            # It ended before it could say.
            self.duckdb[url] = blob

    def _counted(self, url: str) -> bool:
        verdict = self.duckdb.get(url)
        return url.startswith("blob:") if verdict is None else verdict

    def counts(self, page) -> tuple[int, int, list[str]]:
        """The most DuckDB workers alive at once on the page now open, how
        many are alive now, and each start (+n) and end (-n) of one, in order."""
        events = page.evaluate(_WORKER_EVENTS_JS)
        assert events is not None, "the page kept no record of its workers: _COUNT_WORKERS_INIT did not run"
        deadline = time.time() + 40
        while any(self.duckdb.get(url, False) is None for url, _step in events) and time.time() < deadline:
            page.wait_for_timeout(250)
            events = page.evaluate(_WORKER_EVENTS_JS)
        numbers: dict[str, int] = {}
        alive = most = 0
        timeline: list[str] = []
        for url, step in events:
            if not self._counted(url):
                continue
            number = numbers.setdefault(url, len(numbers) + 1)
            alive += step
            most = max(most, alive)
            timeline.append(f"{'+' if step > 0 else '-'}{number}")
        return most, alive, timeline


def _assert_duckdb_workers(page, workers: _DuckdbWorkers, record_property, when: str) -> None:
    """At most MOST_DUCKDB_WORKERS DuckDB workers were alive at once on the
    page now open, and none is once every map has drawn: each draw ends its own."""
    most, left, timeline = workers.counts(page)
    deadline = time.time() + 60
    while left and time.time() < deadline:
        page.wait_for_timeout(500)
        most, left, timeline = workers.counts(page)
    record_property(f"DuckDB workers, {when}", json.dumps({
        "most alive at once": most, "alive once every map drew": left,
        "starts (+) and ends (-), in order": " ".join(timeline),
    }))
    assert most <= MOST_DUCKDB_WORKERS and left == 0, (
        f"{when}: {most} DuckDB workers were alive at once (at most {MOST_DUCKDB_WORKERS}), "
        f"and {left} still are once every map has drawn (none); "
        f"their starts (+) and ends (-), in order: {' '.join(timeline)}"
    )


# Before the page's own scripts: keep every Vega view by the element it draws
# in, whenever the charts' Vega module is set on the window (useVega.ts).
_KEEP_VEGA_VIEWS_INIT = """(() => {
    let vega;
    const keep = (module) => {
        if (!module || !module.View || module.View.prototype.__curioKeepsViews) return;
        const initialize = module.View.prototype.initialize;
        module.View.prototype.initialize = function (element, ...rest) {
            const id = typeof element === "string" ? element.replace(/^#/, "") : element && element.id;
            if (id) (window.__curioVegaViews = window.__curioVegaViews || {})[id] = this;
            return initialize.call(this, element, ...rest);
        };
        module.View.prototype.__curioKeepsViews = true;
    };
    Object.defineProperty(window, "__curio_vega", {
        configurable: true,
        get() { return vega; },
        set(module) { vega = module; keep(module); },
    });
})();"""

# The rows a chart's last view reads as its ``inputs`` dataset, as plain JSON.
_INPUTS_ROWS_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    if (!view) return null;
    try {
        return JSON.parse(JSON.stringify(view.data("inputs")));
    } catch (error) {
        return null;
    }
}"""


def _chart_rows(page, chart: str, count: int) -> list[dict]:
    """The *count* rows the chart reads, once its view holds them."""
    rows = None
    deadline = time.time() + 30
    while time.time() < deadline:
        rows = page.evaluate(_INPUTS_ROWS_JS, chart)
        if rows and len(rows) == count:
            return rows
        page.wait_for_timeout(250)
    raise AssertionError(f"the chart {chart} reads the rows {rows}, not {count}")


def _saved_output(page, node_id: str) -> dict:
    return load_artifact_as_dict(_saved_artifact(page, node_id))


def _saved_artifact(page, node_id: str) -> str:
    """The artifact *node_id*'s output is saved to."""
    artifact = page.evaluate(_OUTPUT_ARTIFACT_JS, node_id)
    assert artifact, f"{node_id} shows no saved output"
    return artifact


def _rows(page, node_id: str) -> list[dict]:
    """The rows of the layer *node_id* handed on, each its properties."""
    stored = _saved_output(page, node_id)
    assert stored["dataType"] == "geodataframe", f"{node_id} handed on {stored['dataType']}"
    return [feature["properties"] for feature in stored["data"]["features"]]


def _assert_chart_drew(page, node_id: str, colors: list[str]) -> None:
    """The chart drew, and its canvas holds the three scenarios' colors."""
    assert_vega_canvas_rendered(page, node_id, timeout=30000)
    counts = None
    deadline = time.time() + 15
    while time.time() < deadline:
        counts = page.evaluate(_COLOR_PIXELS_JS, [node_id, colors])
        if counts and all(count >= 30 for count in counts):
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"the chart does not draw the three scenarios' colors {colors}: pixels {counts}")


def _layer(dataflow: dict, node_id: str) -> dict:
    """The one layer the map *node_id* draws, as its document writes it."""
    (layer,) = json.loads(next(n for n in dataflow["nodes"] if n["id"] == node_id)["content"])["map"]["layerRefs"]
    return layer


def _assert_legend_shows_its_range(page, dataflow: dict, map_id: str) -> None:
    """The map shows its layer menu and its legend, titled as its layer is,
    which labels the color range the maps beside it share: its ends, and on a
    diverging scheme its middle."""
    layer = _layer(dataflow, map_id)
    low, high = layer["colorMapRange"]
    middle = layer.get("colorMapCenter", (low + high) / 2)
    diverging = layer["colorMapInterpolator"] in DIVERGING
    assert_map_legend(page, map_id, layer["title"], (low, middle, high) if diverging else (low, high))


def test_three_scenarios_of_lower_manhattans_park_shade_are_charted_and_mapped(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
    record_property,
):
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(_KEEP_VEGA_VIEWS_INIT)
    # Every worker the page starts, from its first load on (step 5).
    workers = _DuckdbWorkers(page)
    spec = json.loads(DATAFLOW.read_text(encoding="utf-8"))
    dataflow = spec["dataflow"]
    nodes = {node["id"]: node for node in dataflow["nodes"]}
    assert COMPARE_TYPE not in {node["type"] for node in nodes.values()}, "the dataflow still holds a Compare node"
    colors = [scenario["color"] for scenario in dataflow["scenarios"]]
    assert [scenario["id"] for scenario in dataflow["scenarios"]] == [s[0] for s in SCENARIOS]
    assert nodes[CHART]["type"] == DOTS_TYPE
    for _scenario, _name, key in SCENARIOS[1:]:
        assert nodes[f"park-shade-{key}-change"]["type"] == CALCULATOR_TYPE, key
        assert nodes[f"park-shade-{key}-park-change"]["type"] == PYTHON_TYPE, key
    maps = [n for n, node in nodes.items()
            if node["type"] == "curio.builtin/autk-grammar" and n != "park-shade-layers"]
    assert len(maps) == 10, maps

    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Park Shade",
        username="park_shade_e2e",
        project_name=dataflow["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    store = [p.get("dirName") for p in api_json(f"{current_server}/api/packages", session["token"])["packages"]]
    missing = [package for package in PACKAGES if package not in store]
    assert not missing, f"{missing} are not in the account's store {store}: start the stack --with-examples"
    for node_id in nodes:
        node_locator(page, node_id).wait_for(state="attached", timeout=45000)

    run_all_and_wait(page, timeout_ms=600000)
    # Every node runs, the Season node too: no node holds a value it does not run.
    for node_id, node in nodes.items():
        status = wait_for_node_settled(page, node_id, node_type=node["type"], timeout_ms=180000)
        assert status == "done", (
            f"{node['type']} {node_id} ended {status}: {read_node_error_text(node_locator(page, node_id))}"
        )
    # 5. Each draw of a raster ended its DuckDB worker, at most four alive at once.
    _assert_duckdb_workers(page, workers, record_property, "Run All")

    # 1. The parks, the marked parts and the levers.
    assert len(_rows(page, "park-shade-parks")) == PARKS
    marked = _rows(page, "park-shade-around")
    assert len(marked) == BUILDING_ROWS and sum(1 for row in marked if row["around_park"]) == MARKED_ROWS
    removed = _rows(page, "park-shade-removed-lever")
    assert len(removed) == BUILDING_ROWS - MARKED_ROWS and not any(row["around_park"] for row in removed)
    capped = _rows(page, "park-shade-capped-lever")
    assert len(capped) == BUILDING_ROWS
    assert all(row["height"] == TALL_HEIGHT_M for row in capped if row["around_park"]), "Height cap left a part uncut"

    # 2. Each park's minutes in each scenario, in the rows the chart reads, and
    # the chart in the scenarios' colors.
    rows = _chart_rows(page, CHART, 3 * PARKS)
    assert [row["__input__"] for row in rows] == [circle for circle in range(3) for _park in range(PARKS)], rows
    # Each circle's rows are its Shade per park node's parks, in that node's
    # order and with its minutes, under the circle's scenario box.
    wired = sorted(
        (0 if edge.get("targetHandle") in (None, "in") else int(edge["targetHandle"].split("_")[1]), edge["source"])
        for edge in dataflow["edges"] if edge["target"] == CHART
    )
    assert [circle for circle, _source in wired] == [0, 1, 2], wired
    for (circle, source), (scenario, name, _key) in zip(wired, SCENARIOS):
        drawn = [row for row in rows if row["__input__"] == circle]
        shade = _rows(page, source)
        assert [(row["scenario"], row["scenario_name"], row["park"]) for row in drawn] == [
            (scenario, name, row["park"]) for row in shade
        ], (circle, source)
        assert [row["mean_min"] for row in drawn] == pytest.approx([row["mean_min"] for row in shade], rel=1e-12), (
            circle, source,
        )
    where = "the rows the chart reads"
    means: dict = {}
    for row in rows:
        means.setdefault(row["scenario"], {})[row["park"]] = row["mean_min"]
    assert sorted(means) == sorted(s[0] for s in SCENARIOS) and all(len(m) == PARKS for m in means.values()), (
        where, means,
    )
    over_parks = {scenario: sum(m.values()) / len(m) for scenario, m in means.items()}
    record_property(f"mean over the parks (minutes) in {where}",
                    json.dumps({"ours": over_parks, "pinned": MEAN_OVER_PARKS}))
    assert all(abs(over_parks[key] - MEAN_OVER_PARKS[key]) <= MINUTES for key in MEAN_OVER_PARKS), (
        f"mean over the parks in {where}, ours {over_parks}, pinned {MEAN_OVER_PARKS}"
    )
    for park, existing in means["existing"].items():
        assert means["towers-removed"][park] < means["height-cap"][park] < existing, (where, park)
    frame_nodes(page, [CHART])
    _assert_chart_drew(page, CHART, colors)
    # The chart shows whole in its node, its axes and legend included (#1097).
    assert_vega_charts_fit(page, DATAFLOW.name, [CHART])

    # 3. Each what-if's change, in shadow and in each park, mapped after it:
    # the Raster Calculator's raster and the Python node's parks.
    import pandas as pd

    from utk_curio.backend.tests._support.scenario_changes import assert_rows_match, keyed_change, records_of

    scenario_of = {node_id: box["id"] for box in dataflow["scenarios"] for node_id in box["nodes"]}

    def feeds_of(node_id: str) -> dict:
        """The nodes on *node_id*'s circles, Existing's on input_0 and the
        what-if's on input_1, as its code reads them."""
        feeds = {edge["targetHandle"]: edge["source"] for edge in dataflow["edges"] if edge["target"] == node_id}
        assert sorted(feeds) == ["in", "in_1"], (node_id, feeds)
        assert scenario_of.get(feeds["in"]) == "existing", (node_id, feeds)
        return feeds

    for scenario, name, key in SCENARIOS[1:]:
        change, change_map = f"park-shade-{key}-change", f"park-shade-{key}-change-map"
        grid, bands = load_raster_cells(_saved_artifact(page, change))
        assert (grid["crs"], grid["width"], grid["height"]) == ("EPSG:3395", *GRID), grid
        (raster,) = bands
        finite = raster[~np.isnan(raster)]
        record_property(f"change in shadow, {name} (minutes)", json.dumps({
            "min": float(finite.min()), "max": float(finite.max()), "mean": float(finite.mean()),
        }))
        assert finite.min() < -100 and finite.mean() < 0, (name, finite.min(), finite.mean())
        assert -720 <= finite.min() and finite.max() <= 720, (name, finite.min(), finite.max())
        # Cell for cell, the what-if's shadow minus Existing's, the two rasters
        # Deep Umbra saved, on the change's grid. The Raster Calculator
        # subtracts in float32, so the two may part by a unit in the last place.
        feeds = feeds_of(change)
        assert scenario_of.get(feeds["in_1"]) == scenario, (change, feeds)
        shadows = []
        for handle in ("in", "in_1"):
            shadow_grid, (shadow,) = load_raster_cells(_saved_artifact(page, feeds[handle]))
            assert (shadow_grid["crs"], shadow_grid["width"], shadow_grid["height"]) == (
                grid["crs"], grid["width"], grid["height"]), (name, shadow_grid, grid)
            assert [shadow_grid[k] for k in ("originX", "originY", "resX", "resY")] == pytest.approx(
                [grid[k] for k in ("originX", "originY", "resX", "resY")], rel=1e-12), (name, shadow_grid, grid)
            shadows.append(shadow)
        existing_shadow, what_if_shadow = shadows
        took = (what_if_shadow.astype("float64") - existing_shadow.astype("float64")).astype("float32")
        assert np.array_equal(np.isnan(raster), np.isnan(took)), name
        assert np.allclose(raster, took, rtol=0, atol=1e-3, equal_nan=True), (
            f"{name}: the Raster Calculator's change differs from the what-if's shadow minus Existing's by up to "
            f"{float(np.nanmax(np.abs(raster - took)))}"
        )
        frame_nodes(page, [change, change_map])
        assert_autark_map_drawn(page, change_map, timeout=60000, attach_as=f"the change in shadow under {name}")
        _assert_legend_shows_its_range(page, dataflow, change_map)
        save_node_closeup(page, f"park-shade-change-map-{scenario}", change_map, test_name=TEST_NAME, sweep_toasts=True)

        park_change, park_map = f"park-shade-{key}-park-change", f"park-shade-{key}-park-change-map"
        rows = _rows(page, park_change)
        assert len(rows) == PARKS and all(row["change"] == "changed" and row["mean_min"] < 0 for row in rows), (
            name, [(row["park"], row["change"], row["mean_min"]) for row in rows]
        )
        # Each park's change, column for column, is what the rule writes from
        # the two Shade per park nodes' rows step 2 read: the what-if's minus
        # Existing's, matched by the park's name (keyed_change, which the
        # fixture of Compare's own output holds to it).
        feeds = feeds_of(park_change)
        assert scenario_of.get(feeds["in_1"]) == scenario, (park_change, feeds)
        # A page reads rows whose keys the sandbox sorts, so their order is not compared.
        before, after = (pd.DataFrame(_rows(page, feeds[handle])) for handle in ("in", "in_1"))
        assert_rows_match(rows, records_of(keyed_change(before, after, "park")), rel=1e-12,
                          what=f"{name}'s park change", key_order=False)
        frame_nodes(page, [park_change, park_map])
        assert_autark_map_drawn(page, park_map, timeout=60000, attach_as=f"each park's change in shade under {name}")
        _assert_legend_shows_its_range(page, dataflow, park_map)
        save_node_closeup(page, f"park-shade-park-change-map-{scenario}", park_map, test_name=TEST_NAME,
                          sweep_toasts=True)

    # 4. Each scenario's buildings and shadow. A what-if's buildings map is
    # the one its Map Editor lever feeds and is linked to: the lever names it
    # and lists the layer it edits there.
    for scenario, _name, key in SCENARIOS:
        for what in ("buildings-map", "shadow-map"):
            map_id = f"park-shade-{key}-{what}"
            lever = f"park-shade-{key}-lever"
            if what == "buildings-map" and lever in nodes:
                assert nodes[lever]["type"] == MAP_EDITS_TYPE, nodes[lever]["type"]
                frame_nodes(page, [lever, map_id])
                _open_tab(page, lever, "output")
                _assert_linked(page, lever, map_id, nodes[map_id]["title"])
                expect(node_locator(page, lever).get_by_test_id("interaction-layer-input_0")).to_be_attached()
            frame_nodes(page, [map_id])
            assert_autark_map_drawn(page, map_id, timeout=60000, attach_as=f"the {scenario} {what}")
            _assert_legend_shows_its_range(page, dataflow, map_id)
            save_node_closeup(page, f"park-shade-{what}-{scenario}", map_id, test_name=TEST_NAME, sweep_toasts=True)
    assert sorted(n for n, node in nodes.items() if node["type"] == MAP_EDITS_TYPE) == [
        "park-shade-capped-lever", "park-shade-removed-lever",
    ], "the what-ifs' levers are not the dataflow's Map Editor nodes"

    # 5. Opened again, the ten maps draw from the outputs the run kept, those
    # of a raster each on a DuckDB worker of its own while it draws, under the
    # same bound.
    save_dataflow(page)
    page.reload()
    require_owner_view(page)
    for node_id in nodes:
        node_locator(page, node_id).wait_for(state="attached", timeout=45000)
    for map_id in maps:
        frame_nodes(page, [map_id])
        assert_autark_map_drawn(page, map_id, timeout=180000)
    _assert_duckdb_workers(page, workers, record_property, "opened again")
