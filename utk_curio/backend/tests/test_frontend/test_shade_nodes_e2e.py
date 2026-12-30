"""Measure Shade and Shade Casters, two nodes of the Shade package, as a person
uses them: set by their widgets alone, after a Sun Steps, on a browser's own
graphics card.

The block is the one of ``src/tests/fixtures/shade-by-hand.json``: a yard and a
court, a shed against the court, and a tower south of the yard. Its buildings
come in degrees and its yards in the city's own grid, in feet, which the page
learns from the server, as layers of two sources do. Sun Steps lists where the
sun really stands over them from 9:00 to 15:00 on the December solstice.

- A new Measure Shade gives a raster of the ground, which a map draws beside
  the buildings. Set to **inside**, it gives a row for each yard, which a chart
  and a Python node read.
- Shade Casters gives a row for each building, which a bar chart reads.
- One widget is changed, the buildings half as tall, and the nodes run again.

The minutes are held to a count in plain Python: from the middle of each square
of 2 m, whether a building, a box here, stands between it and the sun. What a
graphics card decides at the edge of a shadow can differ from that, so a yard's
are held to 2 minutes a day.

The nodes compute in WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_shade_nodes_e2e.py -v
"""

from __future__ import annotations

import base64
import json
import math
import re
import struct
from pathlib import Path

import pytest
from playwright.sync_api import expect

from .test_autark_shade_e2e import PYTHON, _block, _code, _rows
from .test_autark_view_impact_e2e import _autark, _node, _open, _stored
from .test_widget_tags_e2e import _open_tab
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    REPO_ROOT,
    assert_autark_map_drawn,
    assert_vega_canvas_rendered,
    dismiss_toasts,
    load_artifact_as_dict,
    node_locator,
    play_node_and_wait_for_its_run,
    read_node_error_text,
    run_all_and_wait,
    save_node_closeup,
    wait_for_node_done,
)

pytestmark = pytest.mark.accounts

SHADE = Path(REPO_ROOT, "packages", "curio.shade@1")
AUTARK, CHART = "curio.builtin/autk-grammar", "curio.builtin/vis-vega"
STEM = "shade-nodes"
#: The nodes: the layers, the sun, the three that measure, and what reads each.
BUILDINGS, YARDS, SUN = "block-buildings", "block-yards", "winter-sun"
GROUND, INSIDE, CASTERS = "ground", "inside-each-yard", "who-shades"
MAP, BY_YARD, READS, BY_BUILDING = "ground-map", "yards-chart", "reads", "buildings-chart"
#: How far a yard's minutes in shade may be from the count, and how long the day of the test is.
MINUTES, COUNTED = 2, 6 * 60
WIDGETS_TAB = '.nav-link[data-rr-ui-event-key="widgets"]'


def _of_the_package(node_id: str, template_id: str, x: int, y: int, **values) -> dict:
    """A new node of the package, with *values* picked in its widgets, whose output is saved."""
    manifest = json.loads((SHADE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [template for template in manifest["templates"] if template["id"] == template_id]
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in template["widgets"]]
    content = (SHADE / template["source"]).read_text(encoding="utf-8")
    return _node(node_id, f"curio.shade/{template_id}", x, y, content, metadata={"keywords": [], "widgets": widgets}, saveOutputDataset=True)


def _bars(rows: str, length: str) -> str:
    """A bar for each row of the chart's input, the longest first."""
    return json.dumps({
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json", "mark": "bar",
        "encoding": {"y": {"field": rows, "type": "nominal", "sort": "-x"}, "x": {"field": length, "type": "quantitative"}},
    }, indent=2)


def _flow() -> dict:
    """The dataflow. The ground is measured as a new node measures it, every
    meter. The other two take each step's own sun, which the count does too."""
    drawn = {"map": {"layerRefs": [
        {"dataRef": "input_0", "getFnv": "shade_minutes", "title": "Minutes in shade", "legend": True}, {"dataRef": "input_1", "layerType": "buildings"},
    ]}}
    yards = _code('table("yards", 2263).assign(time_zone="America/New_York")')
    nodes = [
        _node(BUILDINGS, PYTHON, 0, 0, _code('table("city", 4326)')), _node(YARDS, PYTHON, 0, 900, yards),
        _of_the_package(SUN, "sun-steps", 700, 450, period="December solstice", start="09:00", length=6),
        _of_the_package(GROUND, "measure-shade", 1400, 0, spacing=1),
        _of_the_package(INSIDE, "measure-shade", 1400, 900, measure_on="inside", spacing=2, as_one=0),
        _of_the_package(CASTERS, "shade-casters", 1400, 1800, spacing=2, as_one=0),
        _autark(MAP, 2100, 0, drawn), _node(BY_YARD, CHART, 2100, 900, _bars("name", "shade_share")),
        _node(READS, PYTHON, 2800, 900, 'return input_0[["name", "period", "shade_minutes", "shade_share"]].to_json(orient="records")\n'),
        _node(BY_BUILDING, CHART, 2100, 1800, _bars("building_id", "shade_area")),
    ]
    feeds = [
        (YARDS, SUN, "in"),
        *((source, target, circle) for target in (GROUND, INSIDE, CASTERS) for source, circle in ((BUILDINGS, "in"), (SUN, "in_1"), (YARDS, "in_2"))),
        (GROUND, MAP, "in"), (BUILDINGS, MAP, "in_1"), (INSIDE, BY_YARD, "in"), (INSIDE, READS, "in"), (CASTERS, BY_BUILDING, "in"),
    ]
    edges = [{"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": circle}
             for source, target, circle in feeds]
    return {"dataflow": {"name": "Shade in two yards", "task": "", "packages": [SHADE.name], "datasets": [], "nodes": nodes, "edges": edges}}


def _by_count(suns: list[dict], tall: float = 1) -> tuple[dict, dict]:
    """The minutes a day each yard is in shade, by its name, and each building
    keeps the ground of both in its shade, by its id, for the steps *suns* of
    one day, with the buildings *tall* times as tall. A building with no height
    is 6 m tall. The block is laid out by the grid of its zone, whose north is
    turned from the true one."""
    import numpy as np
    from pyproj import Proj, Transformer

    block = _block()
    x0, y0 = block["corner"]
    turned = Proj(block["crs"]).get_factors(*Transformer.from_crs(block["crs"], 4326, always_xy=True).transform(x0, y0)).meridian_convergence
    yards = {}
    for row in block["yards"]:
        west, south, east, north = row["box"]
        across, up = np.meshgrid(np.arange(west + 1, east, 2), np.arange(south + 1, north, 2))
        yards[row["name"]] = np.stack([across.ravel(), up.ravel()]).astype(float)
    shaded = {name: np.zeros(places.shape[1]) for name, places in yards.items()}
    by_building = {row["building_id"]: 0.0 for row in block["city"]}
    ground = sum(places.shape[1] for places in yards.values())
    for sun in suns:
        way = math.radians(sun["azimuth"] - turned)
        toward, rises = (math.sin(way), math.cos(way)), math.tan(math.radians(sun["elevation"]))
        for name, places in yards.items():
            hidden = np.zeros(places.shape[1], dtype=bool)
            for row in block["city"]:
                west, south, east, north = row["box"]
                # Where the way to the sun enters the building's outline and leaves it, in meters along the ground.
                ends = [np.sort([(low - at) / step, (high - at) / step], axis=0) for low, high, at, step in
                        ((west, east, places[0], toward[0]), (south, north, places[1], toward[1]))]
                enters, leaves = np.maximum(np.maximum(ends[0][0], ends[1][0]), 0), np.minimum(ends[0][1], ends[1][1])
                behind = (enters < leaves) & (enters * rises < (row["height"] or 6) * tall)
                by_building[row["building_id"]] += sun["minutes"] * behind.sum() / ground
                hidden |= behind
            shaded[name] += sun["minutes"] * hidden
    return {name: float(minutes.mean()) for name, minutes in shaded.items()}, by_building


def _far(rows: list[dict], names: str, counted: dict) -> list[str]:
    """Where the minutes of *rows*, by their column *names*, are not those counted."""
    got = {row[names]: row["shade_minutes"] for row in rows}
    if set(got) != set(counted):
        return [f"rows of {sorted(got)}, and {sorted(counted)} by count"]
    return [f"{name}: {got[name]:.2f} minutes in shade, and {wanted:.2f} by count" for name, wanted in counted.items() if abs(got[name] - wanted) > MINUTES]


def _cells(table: dict) -> list[float]:
    """The minutes in shade of each cell of open ground of a raster handed on."""
    (properties,) = _rows(table)
    assert [band["label"] for band in properties["bands"]] == ["shade_minutes", "shade_share"], properties["bands"]
    values = struct.iter_unpack("<f", base64.b64decode(properties["band_1"]["float32le"]))
    return [value for (value,) in values if not math.isnan(value)]


def _set(page, node_id: str, name: str, label: str, value: float) -> None:
    """Type *value* in the control *label* of a node's Widgets tab and leave it, as a person does, until its widget *name* holds it."""
    control = node_locator(page, node_id).locator("[data-widget-controls]").get_by_label(label, exact=True)
    control.fill(str(value))
    control.press("Tab")
    page.wait_for_function(
        """([id, name, value]) => (window.__curio_reactFlow.getNodes().find((node) => node.id === id)?.data.widgets ?? [])
            .some((widget) => widget.name === name && widget.value === value)""",
        arg=[node_id, name, value], timeout=15000,
    )


def test_shade_is_measured_by_widgets_alone_and_again_once_one_is_changed(app_frontend, current_server, page):
    token, project_id = _open(page, app_frontend, current_server, _flow(), "shade_nodes")
    # A new account gets the package as the dataflow opens, and each of its nodes opens on its widgets.
    for node_id in (SUN, GROUND, INSIDE, CASTERS):
        node_locator(page, node_id).locator(WIDGETS_TAB).first.wait_for(state="attached", timeout=120000)
    dismiss_toasts(page)
    elsewhere = []
    for node_id in (SUN, GROUND, INSIDE, CASTERS):
        try:
            expect(node_locator(page, node_id).locator(WIDGETS_TAB).first).to_have_class(re.compile(r"\bactive\b"), timeout=15000)
        except AssertionError:  # told at the end, after what the nodes measure
            elsewhere.append(node_id)
    run_all_and_wait(page, timeout_ms=300000)
    for node_id, node_type in ((SUN, PYTHON), (GROUND, AUTARK), (INSIDE, AUTARK), (CASTERS, AUTARK), (MAP, AUTARK), (BY_YARD, CHART), (READS, PYTHON), (BY_BUILDING, CHART)):
        wait_for_node_done(page, node_id, node_type=node_type, timeout_ms=120000)

    def made(node_id: str):
        return load_artifact_as_dict(page.evaluate(_OUTPUT_ARTIFACT_JS, node_id))["data"]

    suns = [row["properties"] for row in made(SUN)["features"]]
    assert sum(sun["minutes"] for sun in suns) == COUNTED and min(sun["elevation"] for sun in suns) > 5, suns
    yards, buildings = _by_count(suns)
    # Each node hands on its one new table, whatever its three circles brought.
    tables = {node_id: _stored(page, current_server, token, project_id, node_id) for node_id in (GROUND, INSIDE, CASTERS)}
    assert {node_id: list(handed) for node_id, handed in tables.items()} == {GROUND: ["shade"], INSIDE: ["shade"], CASTERS: ["casters"]}

    inside = _rows(tables[INSIDE]["shade"])
    problems = _far(inside, "name", yards)
    problems += [f"{row['name']}: a share of {row['shade_share']}" for row in inside if abs(row["shade_share"] - row["shade_minutes"] / COUNTED) > 0.001]
    casters = _rows(tables[CASTERS]["casters"])
    problems += _far(casters, "building_id", buildings)
    assert [(row["building_id"], row["rank"]) for row in casters] == [("tower", 1), ("shed", 2)], casters
    # The raster is the same ground in cells of a meter, with directions of the sun within 2 degrees as one.
    cells = _cells(tables[GROUND]["shade"])
    whole = sum(yards[row["name"]] * row["open_ground"] for row in inside) / sum(row["open_ground"] for row in inside)
    if abs(len(cells) - sum(row["open_ground"] for row in inside)) > 40 or abs(sum(cells) / len(cells) - whole) > 2 * MINUTES:
        problems.append(f"{len(cells)} cells in shade for {sum(cells) / len(cells):.2f} minutes, and {whole:.2f} by count")
    assert not problems, "\n".join(problems)

    # A map, two charts and a Python node read them with no code between.
    assert_autark_map_drawn(page, MAP, timeout=60000, attach_as="the shade on the ground")
    for chart in (BY_YARD, BY_BUILDING):
        assert_vega_canvas_rendered(page, chart, timeout=60000)
    assert json.loads(made(READS)) == [{"name": row["name"], "period": "December solstice", "shade_minutes": pytest.approx(row["shade_minutes"], abs=1e-6),
                                        "shade_share": pytest.approx(row["shade_share"], abs=1e-6)} for row in inside]
    save_node_closeup(page, STEM, MAP, test_name="ground", still=True, sweep_toasts=True)
    _open_tab(page, INSIDE, "widgets")
    save_node_closeup(page, STEM, INSIDE, test_name="measure-shade-widgets", still=True, sweep_toasts=True)

    # With every building half as tall, the same day leaves the yards more sun.
    _set(page, INSIDE, "height_factor", "Building heights times", 0.5)
    assert play_node_and_wait_for_its_run(page, READS, node_type=PYTHON, timeout_ms=180000) == "done"
    # The file the node's own output line names: the canvas's data can still hold the node as it was while it ran.
    said = read_node_error_text(node_locator(page, READS))
    saved = re.search(r"Saved to file: (\S+)", said)
    assert saved, f"{READS} says no file after its run: {said}"
    lower, _buildings = _by_count(suns, tall=0.5)
    assert lower["yard"] < yards["yard"] - 10 * MINUTES, (lower, yards)
    assert not (problems := _far(json.loads(load_artifact_as_dict(saved[1])["data"]), "name", lower)), "\n".join(problems)
    assert not elsewhere, f"{elsewhere} did not open on their Widgets tab"
