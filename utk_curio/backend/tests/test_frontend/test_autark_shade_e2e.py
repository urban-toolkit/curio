"""Where buildings cast shade and for how long, in an Autark node: its
``shade`` pass, on a browser's own graphics card.

The block is the one of ``src/tests/fixtures/shade-by-hand.json``, whose shade
is worked out by hand there: a yard and a court, a shed against the court, and
a tower that stands outside everything measured and shades the yard.

- A compute step gives those minutes for the block in a zone of UTM, in
  degrees and in World Mercator, on open ground, along a street, on walls and
  roofs and at a facade's windows, and says which building casts the shade.
- So does a node that also draws, one that loads the block's tables itself, and
  a step on a database, whose sources after compute read the rows. autk-db cuts
  every table to the first one it loads, the yards here: without the tower the
  yard would have no shade at all.
- The step's cells reach a map as a raster, which opens in the zone they were
  measured in and draws each where it lies, beside the city, and again once the
  dataflow is reopened. They reach a Python node as a rasterio dataset whose
  bands are named by their measures.
- An area drawn in a Map Editor on such a map lands where it was drawn, in the
  system its layer is in.
- After an Autark node of one table, a pass and a drop name that table by its
  circle, and the step hands on its new table alone.

What a graphics card decides at the edge of a shadow can differ from card to
card, so the minutes are held to half a minute a day, a building's part to one
in a hundred, and a raster to 99 cells of 100. No middle of a square lies within
half a meter of a shadow's edge here.

The pass and the maps need WebGPU, so these tests run on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_shade_e2e.py -v
"""
from __future__ import annotations

import base64
import json
import math
import struct
from collections import Counter
from pathlib import Path

from playwright.sync_api import expect

import pytest

from .test_autark_view_impact_e2e import (
    _VIEW_JS,
    BOTH,
    KEPT,
    MAP,
    RED,
    SCENE,
    STEP,
    WRITTEN,
    _autark,
    _node,
    _open,
    _picture,
    _play,
    _stored,
)
from .test_map_edits_e2e import (
    EDIT_TYPE,
    RUN_MS,
    _assert_linked,
    _done,
    _edited_map,
    _edits_of,
    _enter,
    _fill_every_field,
    _map,
    _map_pixels,
    _wait_for_count_of_edits,
    _wait_for_redraw,
)
from .test_map_edits_e2e import _open as _open_action
from .test_map_network_tools_e2e import EDIT, LOAD, MAP_TITLE, NAME
from .test_map_network_tools_e2e import MAP as EDITED_MAP
from .test_map_network_tools_e2e import _spec as _edited_flow
from .test_widget_tags_e2e import _open_tab
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    REPO_ROOT,
    assert_in_view,
    dismiss_toasts,
    frame_nodes,
    keep_drawing,
    load_artifact_as_dict,
    node_locator,
    play_node,
    require_owner_view,
    run_all_and_wait,
    wait_for_node_done,
    wait_for_node_still,
    wait_for_run_guard_released,
)

pytestmark = pytest.mark.accounts

PYTHON, LOADING = "curio.builtin/python-computation", "curio.builtin/data-loading"
FIXTURE = Path(REPO_ROOT) / "utk_curio" / "frontend" / "urban-workflows" / "src" / "tests" / "fixtures" / "shade-by-hand.json"
#: The Python node that reads what the step measured, and the nodes of the last test.
READS, CITY, SUN, YARDS = "sh-reads", "sh-city", "sh-sun", "sh-yards"

#: Makes the block's tables, as a Python node does: ``table(name, system)`` in any coordinate system, and the sun's steps,
#: which have no place, as a plain table.
MAKERS = """import json

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point, box

X, Y = BLOCK["corner"]


def shape(row):
    if "box" in row:
        west, south, east, north = row.pop("box")
        return box(X + west, Y + south, X + east, Y + north)
    if "line" in row:
        return LineString([(X + x, Y + y) for x, y in row.pop("line")])
    x, y, up = row.pop("point")
    return Point(X + x, Y + y, up)


def table(name, system=32618):
    rows = [dict(row) for row in BLOCK[name]]
    frame = gpd.GeoDataFrame([{"geometry": shape(row), **row} for row in rows], geometry="geometry", crs=32618).to_crs(system)
    if name == "city":
        frame.metadata = {"layerType": "buildings"}
    return frame


"""


def _block() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _code(returned: str) -> str:
    """The code of a Python node that returns *returned*, made of the block's tables."""
    return f"BLOCK = __import__('json').loads({json.dumps(json.dumps(_block()))})\n{MAKERS}return {returned}\n"


def _as_geojson(name: str, system: int) -> dict:
    """The table *name* of the block in *system*, as a file holds it."""
    made: dict = {"BLOCK": _block()}
    exec(MAKERS, made)  # noqa: S102 - the makers above, as a Python node runs them
    return json.loads(made["table"](name, system).to_json())


def _shade(into: str, strategy: dict, over: str = "yards", system: str = "", **more) -> dict:
    """A shade pass into the table *into* over the block's table *over*, the block's tables named with *system* first."""
    receivers = {"dataRef": system + over, "strategy": {"spacing": 2, **strategy}}
    if strategy["type"] == "surfaces":
        receivers["objectIdProperty"] = "building_id"
    return {
        "type": "shade", "outputTableName": into, "sun": {"dataRef": "sun"}, "receivers": receivers,
        "layers": [{"id": "city", "dataRef": system + "city", "type": "buildings", "objectIdProperty": "building_id"}], **more,
    }


#: Everything the step measures. A facade's windows have a way they face.
MEASURED = [
    _shade("inside", {"type": "inside"}),
    _shade("by_hour", {"type": "inside"}, by="hour"),
    _shade("along", {"type": "along"}, "street"),
    _shade("surfaces", {"type": "surfaces", "spacing": 5}, "city"),
    _shade("casters", {"type": "inside"}, aggregation={"type": "casters"}),
    _shade("cells", {"type": "cells"}),
    {"type": "windows", "dataRef": "city", "floors": 2, "outputTableName": "facades"},
    {**_shade("windows", {"type": "points", "normal": "normal"}), "receivers": {"dataRef": "facades", "strategy": {"type": "points", "normal": "normal"}}},
    _shade("in_degrees", {"type": "inside"}, system="degrees_"),
    _shade("in_mercator", {"type": "inside"}, system="mercator_"),
]


def _rows(layer: dict) -> list[dict]:
    return [feature["properties"] for feature in layer["data"]["features"]]


#: How far a column may be from what it is by hand.
LIMITS = {"shade_minutes": 0.5, "longest_shade_minutes": 0.5, "sun_minutes": 0.5, "shade_share": 0.005, "open_ground": 8, "faces": 1, "share": 0.01}


def _apart(rows: list[dict], wanted: list[dict], what: str) -> list[str]:
    """Where *rows* are not what *wanted* says by hand, each number within its limit (``LIMITS``), and an area within one
    part in a hundred."""
    if len(rows) != len(wanted):
        return [f"{what} has {len(rows)} rows, not {len(wanted)}"]
    problems = []
    for row, by_hand in zip(rows, wanted):
        for column, value in by_hand.items():
            got = row.get(column)
            limit = LIMITS.get(column, abs(value) / 100 if isinstance(value, float) or column == "shade_area" else 0)
            if got != value if isinstance(value, str) else got is None or abs(got - value) > limit:
                problems.append(f"{what}, {by_hand.get('name') or by_hand.get('building_id')}: {column} is {got}, and {value} by hand")
    return problems


def _cells(layer: dict) -> dict[tuple[int, int], tuple[float, ...]]:
    """The values of each cell of a raster handed on, one a band, by the cell's middle in meters from the block's corner:
    an envelope holds each band as float32 in rows from the south, and NaN where there is no value."""
    data = layer["data"]
    grid, properties = data["grid"], data["features"][0]["properties"]
    assert grid["crs"] == _block()["crs"] and abs(grid["resX"] - 2) < 1e-6 and abs(grid["resY"] + 2) < 1e-6, grid
    assert [band["label"] for band in properties["bands"]] == ["shade_minutes", "longest_shade_minutes"], properties["bands"]
    bands = [struct.unpack(f"<{grid['width'] * grid['height']}f", base64.b64decode(properties[band["id"]]["float32le"])) for band in properties["bands"]]
    x0, y0 = _block()["corner"]
    south = grid["originY"] + grid["height"] * grid["resY"]
    cells = {}
    for at, values in enumerate(zip(*bands)):
        if not math.isnan(values[0]):
            row, column = divmod(at, grid["width"])
            cells[(round(grid["originX"] + (column + 0.5) * 2 - x0), round(south + (row + 0.5) * 2 - y0))] = values
    return cells


def _cells_apart(cells: dict, what: str) -> list[str]:
    """Where *cells* are not what the block's places are by hand."""
    by_hand = _block()["measured"]["cells"]
    problems = [f"{what} have {len(cells)} cells of open ground, not {by_hand['open']}"] if len(cells) != by_hand["open"] else []
    for place in by_hand["at"]:
        wanted = (place["shade_minutes"], place["longest_shade_minutes"])
        got = cells.get(tuple(place["at"]))
        if (got is None) != (wanted[0] is None) or got is not None and any(abs(a - b) > 0.5 for a, b in zip(got, wanted)):
            problems.append(f"{what}, {place['at']}: {got}, and {wanted} by hand")
    return problems


def test_the_shade_worked_out_by_hand_comes_out_of_a_step_a_map_and_a_database(app_frontend, current_server, page):
    by_hand = _block()["measured"]
    # The yards first, so a database that cuts the other tables to them has no tower.
    scene = """{
    "yards": table("yards"), "city": table("city"), "street": table("street"), "sun": pd.DataFrame(BLOCK["sun"]),
    "degrees_yards": table("yards", 4326), "degrees_city": table("city", 4326),
    "mercator_yards": table("yards", 3395), "mercator_city": table("city", 3395),
}"""
    drawn = {"map": {"layerRefs": [{"dataRef": "inside", "getFnv": "compute.shade_minutes"}, {"dataRef": "degrees_city"}]}}
    own = {
        "data": [
            *({"type": "geojson", "outputTableName": name, "layerType": layer_type, "coordinateFormat": "EPSG:3395",
               "geojsonObject": _as_geojson(name, 3395)} for name, layer_type in (("yards", "polygons"), ("city", "buildings"))),
            {"type": "json", "outputTableName": "sun", "jsonObject": _block()["sun"]},
        ],
        "compute": [_shade("inside", {"type": "inside"})],
        "map": {"layerRefs": [{"dataRef": "inside", "getFnv": "compute.shade_minutes"}, {"dataRef": "city"}]},
    }
    kept = {
        "compute": [_shade("inside", {"type": "inside"}, system="mercator_", writeBack=True)],
        "data": [{"type": "sql", "after": "compute", "outputTableName": "listed", "query": (
            "SELECT properties->>'name' AS name, CAST(properties->'compute'->>'shade_minutes' AS DOUBLE) AS shade_minutes FROM inside ORDER BY name DESC"
        )}],
    }
    nodes = [
        _node(SCENE, LOADING, 0, 0, _code(scene)),
        _autark(STEP, 640, 0, {"compute": MEASURED}),
        _autark(BOTH, 640, 700, {"compute": [
            _shade("inside", {"type": "inside"}, system="degrees_"), _shade("cells", {"type": "cells"}, system="degrees_"),
            _shade("casters", {"type": "inside"}, system="degrees_", aggregation={"type": "casters"}),
        ], **drawn}),
        _autark(WRITTEN, 1400, 700, own),
        _autark(KEPT, 1400, 0, kept),
    ]
    edges = [{"id": f"reactflow__edge-{SCENE}out-{target}in", "source": SCENE, "target": target, "sourceHandle": "out", "targetHandle": "in"}
             for target in (STEP, BOTH, KEPT)]
    flow = {"dataflow": {"name": "Autark shade by hand", "task": "", "nodes": nodes, "edges": edges}}
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_shade_by_hand")
    handed = {}
    for node_id in (STEP, BOTH, WRITTEN, KEPT):
        _play(page, node_id)
        handed[node_id] = _stored(page, current_server, token, project_id, node_id)

    # Each node hands on what it was given, the sun's rows among it, and every table it measured: none is missing below.
    given = {"yards", "city", "street", "sun", "degrees_yards", "degrees_city", "mercator_yards", "mercator_city"}
    assert {node_id: set(layers) for node_id, layers in handed.items()} == {
        STEP: given | {each["outputTableName"] for each in MEASURED},
        BOTH: given | {"inside", "cells", "casters"},
        WRITTEN: {"yards", "city", "sun", "inside"},
        KEPT: given | {"inside", "listed"},
    }

    problems = []
    for node_id, layers in handed.items():
        for name in {"inside", "in_degrees", "in_mercator"} & set(layers):
            problems += _apart(_rows(layers[name]), by_hand["inside"], f"{node_id} {name}")
        if "casters" in layers:
            problems += _apart(_rows(layers["casters"]), by_hand["casters"], f"{node_id} casters")
        if "cells" in layers:
            problems += _cells_apart(_cells(layers["cells"]), f"{node_id} cells")
    step = handed[STEP]
    for name in ("by_hour", "along", "surfaces"):
        problems += _apart(_rows(step[name]), by_hand[name], f"the step's {name}")
    # Rows by the hour have no shape, and go on all the same.
    assert {feature["geometry"] is None for feature in step["by_hour"]["data"]["features"]} == {True}
    # A window to the north is in shade while the sun is due south, and one to the south while it is in the north-west.
    facing = {}
    for row in _rows(step["windows"]):
        normal = json.loads(row["normal"]) if isinstance(row["normal"], str) else row["normal"]
        if abs(normal[1]) > 0.9:
            facing.setdefault("north" if normal[1] > 0 else "south", []).append(row["shade_minutes"])
    if not (facing.get("north") and facing.get("south")):
        problems.append(f"the step measured no windows to the north and the south: {facing}")
    for way, minutes in (("north", 90), ("south", 30)):
        if any(abs(got - minutes) > 0.5 for got in facing.get(way, [])):
            problems.append(f"the windows to the {way} are in shade for {sorted(set(facing[way]))} minutes, and {minutes} by hand")
    # A source after compute reads the rows the pass kept in the database.
    problems += _apart(_rows(handed[KEPT]["listed"]), [{key: row[key] for key in ("name", "shade_minutes")} for row in by_hand["inside"]], "the rows read back")
    assert not problems, "\n".join(problems)

    # The same cells of a block given in degrees, in a node that draws, wherever its raster's corner falls.
    mine, theirs = _cells(handed[BOTH]["cells"]), _cells(step["cells"])
    alike = sum(place in mine and abs(mine[place][0] - values[0]) <= 0.5 for place, values in theirs.items())
    assert alike >= 0.99 * len(theirs), f"{len(theirs) - alike} of {len(theirs)} cells differ between the step and the map's node"


def _place_on(view: dict, size: tuple[int, int], x: float, y: float) -> tuple[float, float]:
    """Where a map that looks straight down shows the place *x* and *y* meters from the block's corner, in pixels of its canvas,
    of *size*, by its own *view*: autk-map's lens is 45 degrees from top to bottom, and a map draws from an origin of its own."""
    (width, height), corner = size, _block()["corner"]
    reach = view["eye"][2] * math.tan(math.radians(22.5))
    east, north = (corner[axis] + at - view["origin"][axis] - view["eye"][axis] for axis, at in enumerate((x, y)))
    return width / 2 + east / reach * height / 2, height / 2 - north / reach * height / 2


def _view_in_the_zone(page, node_id: str) -> dict:
    """The view of the one map of *node_id*, which must have opened in the block's zone of UTM."""
    view = page.evaluate(_VIEW_JS, node_id)
    assert view and view.get("crs") == _block()["crs"], f"the map of a raster in {_block()['crs']} opened in {view and view.get('crs')}"
    return view


def _colors_of_cells(page, cells: dict) -> tuple[dict, Counter]:
    """The color the map draws each value in, and how many of *cells* it draws in another value's or in none: read at the middle
    of each cell."""
    picture, view = _picture(page, MAP), _view_in_the_zone(page, MAP)

    def color_at(x: float, y: float) -> tuple[int, int, int]:
        return picture.getpixel(tuple(int(at) for at in _place_on(view, picture.size, x, y)))

    seen: dict = {}
    for place, values in cells.items():
        seen.setdefault(round(values[0]), Counter())[color_at(*place)] += 1
    colors = {value: found.most_common(1)[0][0] for value, found in seen.items()}
    wrong = Counter()
    for value, found in seen.items():
        for color, times in found.items():
            if max(abs(a - b) for a, b in zip(color, colors[value])) > 12:
                wrong[value] += times
    assert color_at(20, -30)[0] > 150 and color_at(20, -30)[2] < 90, f"the tower is not drawn where it stands: {color_at(20, -30)}"
    return colors, wrong


def test_a_raster_of_shade_lies_where_it_was_measured_on_a_map_in_python_and_when_reopened(app_frontend, current_server, page):
    # The step is given the block in World Mercator, as an OpenStreetMap load gives a city.
    scene = """{"yards": table("yards", 3395), "city": table("city", 3395), "sun": pd.DataFrame(BLOCK["sun"])}"""
    shown = {"map": {"layerRefs": [
        {"dataRef": "cells", "getFnv": "shade_minutes", "colorMapInterpolator": "interpolateViridis"}, {"dataRef": "city", "color": RED},
    ]}}
    places = [place["at"] for place in _block()["measured"]["cells"]["at"]]
    reads = f"""import json
import math

raster = [!! input_0:cells !!]
X, Y = {_block()["corner"]}
bands = {{name: raster.read(at) for at, name in enumerate(raster.descriptions, start=1)}}
minutes = [bands["shade_minutes"][raster.index(X + x, Y + y)] for x, y in {places}]
return json.dumps({{
    "system": str(raster.crs), "bands": list(bands), "tolerance": raster.tags()["sun_tolerance"],
    "minutes": [None if math.isnan(value) else float(value) for value in minutes],
}})
"""
    nodes = [
        _node(SCENE, LOADING, 0, 0, _code(scene)), _autark(STEP, 640, 0, {"compute": [_shade("cells", {"type": "cells"})]}),
        _autark(MAP, 1280, 0, shown, width=900, height=620), _node(READS, PYTHON, 1280, 760, reads),
    ]
    edges = [{"id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in"}
             for source, target in ((SCENE, STEP), (STEP, MAP), (STEP, READS))]
    flow = {"dataflow": {"name": "Autark shade on a map", "task": "", "nodes": nodes, "edges": edges}}
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_shade_on_a_map")
    _play(page, MAP)
    cells = _cells(_stored(page, current_server, token, project_id, STEP)["cells"])
    assert not (problems := _cells_apart(cells, "the step's cells")), "\n".join(problems)

    # Each cell shows its own value's color at its middle: a raster moved by one cell would show 50 of them another's, or none.
    colors, wrong = _colors_of_cells(page, cells)
    assert set(colors) == {0, 60, 90} and len(set(colors.values())) == 3, colors
    assert wrong.total() <= 0.01 * len(cells), f"{wrong.total()} of {len(cells)} cells show another value's color: {wrong}, of {colors}"

    # A Python node reads it as a rasterio dataset, each band by its measure's name, each cell where it was measured.
    play_node(page, READS)
    wait_for_node_done(page, READS, node_type=PYTHON)
    read = json.loads(load_artifact_as_dict(page.evaluate(_OUTPUT_ARTIFACT_JS, READS))["data"])
    assert (read["system"], read["bands"], float(read["tolerance"])) == ("EPSG:32618", ["shade_minutes", "longest_shade_minutes"], 0), read
    for place, got in zip(_block()["measured"]["cells"]["at"], read["minutes"], strict=True):
        wanted = place["shade_minutes"]
        assert got is wanted if wanted is None else abs(got - wanted) <= 0.5, (place, got)

    # The map draws again from what was stored when the dataflow is opened again.
    _stored(page, current_server, token, project_id, STEP)
    page.reload(wait_until="domcontentloaded")
    require_owner_view(page)
    node_locator(page, MAP).wait_for(state="visible", timeout=60000)
    colors, wrong = _colors_of_cells(page, cells)
    assert set(colors) == {0, 60, 90} and wrong.total() <= 0.01 * len(cells), (colors, wrong)


#: A raster of 40 by 40 cells of 2 m over the block's corner, in its zone of UTM, and one area 20 m wide on it, in degrees.
AREAS = """import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

X, Y = 583330, 4507340
path = curio_output_file("ground.tif")
with rasterio.open(path, "w", driver="GTiff", width=40, height=40, count=1, dtype="float32", crs="EPSG:32618",
                   transform=from_origin(X, Y + 80, 2, 2)) as ground:
    ground.write(np.arange(1600, dtype="float32").reshape(1, 40, 40))
areas = gpd.GeoDataFrame({"area_id": [1], "name": ["yard"]}, geometry=[box(X + 5, Y + 5, X + 25, Y + 25)], crs=32618)
return {"areas": areas.to_crs(4326), "ground": rasterio.open(path)}
"""


def test_an_area_drawn_in_a_map_editor_on_a_map_of_a_raster_in_a_zone_of_utm_lands_where_it_was_drawn(app_frontend, current_server, page):
    from pyproj import Transformer

    shown = {"map": {"layerRefs": [{"dataRef": "ground", "getFnv": "band_1"}, {"dataRef": "areas", "isPick": True, "selectFields": ["area_id"]}]}}
    _enter(page, app_frontend, current_server, _edited_flow(AREAS, json.dumps(shown, indent=2)), "autark_area_in_a_zone", name=NAME)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    for node_id, node_type in ((LOAD, ""), (EDIT, EDIT_TYPE), (EDITED_MAP, "curio.builtin/autk-grammar")):
        _done(page, node_id, node_type)
    wait_for_run_guard_released(page, timeout_ms=RUN_MS)
    frame_nodes(page, [EDIT, EDITED_MAP])
    _open_tab(page, EDIT, "output")
    _assert_linked(page, EDIT, EDITED_MAP, MAP_TITLE)
    _open_action(page, EDIT, "add", "areas")
    expect(_edited_map(page, EDITED_MAP)).to_have_attribute("data-edit-mode", "draw")
    frame_nodes(page, [EDIT, EDITED_MAP])
    dismiss_toasts(page)
    wait_for_node_still(page, EDITED_MAP)

    # Four corners are clicked where the map's own view shows them, worked out apart from the Map Editor's tools.
    corners = [(45, 40), (70, 40), (70, 60), (45, 60)]
    before, view = _map_pixels(page, EDITED_MAP), _view_in_the_zone(page, EDITED_MAP)
    box = page.locator(_map(EDITED_MAP)).bounding_box()
    assert box, "the map has no layout box"
    for corner in corners:
        across, down = _place_on(view, before.size, *corner)
        page.mouse.click(*assert_in_view(
            page, box["x"] + across / before.width * box["width"], box["y"] + down / before.height * box["height"], f"{corner} on the map"))
    page.keyboard.press("Enter")
    form = node_locator(page, EDIT).get_by_test_id("interaction-property-form")
    form.wait_for(state="visible", timeout=10000)
    _fill_every_field(form)
    keep_drawing(page, _map(EDITED_MAP))
    form.get_by_test_id("interaction-form-submit").click()
    code, _keywords = _wait_for_count_of_edits(page, EDIT, 1, "the area's add")
    (added,) = _edits_of(code)[0]
    assert (added["op"], added["geometry"]["type"]) == ("add", "Polygon"), added

    # The layer is in degrees, and holds the area where it was clicked: a pixel of this map is about a quarter of a meter.
    [ring] = added["geometry"]["coordinates"]
    to_zone = Transformer.from_crs(4326, 32618, always_xy=True).transform
    x0, y0 = _block()["corner"]
    landed = [(east - x0, north - y0) for east, north in (to_zone(*corner) for corner in ring)]
    assert landed[0] == landed[-1] and len(landed) == 5, landed
    apart = [math.dist(at, corner) for at, corner in zip(landed, corners)]
    assert max(apart) < 1, f"an area clicked at {corners} was stored at {landed}"

    # The map, in the same view, draws it there, and changes nothing beside it.
    _wait_for_redraw(page, EDITED_MAP, "the area's add")
    after = _map_pixels(page, EDITED_MAP)

    def changed_at(x: float, y: float) -> bool:
        at = tuple(int(value) for value in _place_on(view, after.size, x, y))
        return max(abs(a - b) for a, b in zip(before.getpixel(at), after.getpixel(at))) > 20

    drawn = {place: changed_at(*place) for place in ((48, 43), (57, 50), (67, 57), (40, 50), (57, 65), (75, 50), (57, 35))}
    assert drawn == {(48, 43): True, (57, 50): True, (67, 57): True, (40, 50): False, (57, 65): False, (75, 50): False, (57, 35): False}, drawn


def test_a_pass_and_its_drops_name_the_one_table_of_an_autark_node_by_its_circle(app_frontend, current_server, page):
    # The city comes from an Autark node under a name of its own, the sun and the yards from Python nodes.
    load = {"data": [{"type": "geojson", "outputTableName": "table_osm_buildings", "layerType": "buildings", "coordinateFormat": "EPSG:3395",
                      "geojsonObject": _as_geojson("city", 3395)}]}
    measure = {
        "compute": [{
            "type": "shade", "outputTableName": "shade", "sun": {"dataRef": "input_1"},
            "layers": [{"id": "buildings", "dataRef": "input_0", "type": "buildings", "objectIdProperty": "building_id"}],
            "receivers": {"dataRef": "input_2", "strategy": {"type": "inside", "spacing": 2}},
        }],
        "data": [{"type": "drop", "dataRef": f"input_{circle}", "after": "compute"} for circle in range(3)],
    }
    nodes = [
        _autark(CITY, 0, 0, load), _node(SUN, LOADING, 0, 560, _code('pd.DataFrame(BLOCK["sun"])')),
        _node(YARDS, LOADING, 0, 1120, _code('table("yards", 3395)')), _autark(STEP, 700, 0, measure),
    ]
    edges = [{"id": f"reactflow__edge-{source}out-{STEP}{handle}", "source": source, "target": STEP, "sourceHandle": "out", "targetHandle": handle}
             for source, handle in ((CITY, "in"), (SUN, "in_1"), (YARDS, "in_2"))]
    flow = {"dataflow": {"name": "Autark shade by circles", "task": "", "nodes": nodes, "edges": edges}}
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_shade_by_circles")
    _play(page, STEP)
    handed = _stored(page, current_server, token, project_id, STEP)
    assert list(handed) == ["shade"], list(handed)
    assert not (problems := _apart(_rows(handed["shade"]), _block()["measured"]["inside"], "the one table")), "\n".join(problems)
