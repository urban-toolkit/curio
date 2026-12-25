"""autk-grammar 5.7.4's map keys, drawn by Autark nodes.

Each dataflow's Autark node loads its tables in its own data section, near
the Chicago Loop, and draws them on its map, read back from autk-map's own
objects and from the grammar's (``window.__curio_mapDrawing``):

- a map of named ``regions``, west and east, and the trips of a CSV table
  (``flowData``): the trips that start or end in either region are held,
  before the ``limit`` of two the map draws of their ends as points. It draws
  the same lines as roads twice, once at autk-map's widths and once at twice
  them (``widthScale``), and the same stops twice, ``pointSize`` 120 in ground
  meters and in the map's planar units (``pointSizeUnits``). Its camera fits
  it on its layers (``camera.fitBounds``), which keeps the node's framing;
- a map of the same regions with a flow from the west to the east (``flows``):
  its arrow is in the map's own canvas, a line of a few pixels from its tail
  to its head, in the flow's color, and of the trips it holds those that go
  from the one region to the other alone;
- three maps of three towers, each picked from the start, each measuring them
  by its ``buildingAnalysis``: the heights of the picked towers
  (``summary``), the share of the first tower's view that each other tower
  takes (``visibility``), and the parks, water and sky the first tower's
  windows see (``viewScore``, of its parks and water layers);
- a map whose camera drives along a path (``camera.route``), a few seconds
  each to drive, turn and rise (``driveSeconds``, ``turnSeconds``,
  ``riseSeconds``), at an eye's height and looking ahead as far as it says
  (``eyeHeight``, ``lookAhead``), and ends looking down on the middle of its
  box (``bbox``) from its south, as the grammar's drive ends;
- a map whose ground rises on the elevation tiles of ``terrain.tileSource``,
  which the test answers itself, level ground with a hill in the middle of
  the map: the map asks for them and loads them, none fails, and its ground
  rises from the level ground's height to that of the hill's top;
- a map of two heatmaps of the same three readings, one smoothed
  (``smoothingSigma``): the plain one counts them in one cell, and the
  smoothed one spreads them over the cells around it, no cell as high.

Four of the maps are then compared with their baselines, close-ups of their
nodes: the one of regions and trips, the one of a flow, the one that scores a
tower's windows and the one on elevation tiles.

The maps need WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_map_keys_574_e2e.py -v
"""
from __future__ import annotations

import json
import math
import time
from io import BytesIO
from typing import TYPE_CHECKING

import pytest

from .test_photo_tiles_map_e2e import _canvas_shows
from .utils import (
    MapView,
    assert_autark_map_drawn,
    autark_map_framing,
    play_node,
    require_owner_view,
    save_node_closeup,
    stub_login_and_enter_workflow,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

AUTARK_TYPE = "curio.builtin/autk-grammar"
CLOSEUP_STEM = "autark-map-keys-574"


def _ring(west: float, south: float, east: float, north: float) -> list[list[float]]:
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def _feature(geometry: dict, **properties) -> dict:
    return {"type": "Feature", "properties": properties, "geometry": geometry}


def _geojson(name: str, features: list[dict], **more) -> dict:
    return {"type": "geojson", "outputTableName": name,
            "geojsonObject": {"type": "FeatureCollection", "features": features}, **more}


#: Loaded first: autk-db keeps in a workspace what lies in its first table's box.
AREA = _geojson("area", [_feature({"type": "Polygon", "coordinates": [_ring(-87.645, 41.870, -87.595, 41.890)]})])
#: The area as the flat maps draw it. autk-map draws surfaces, parks, water and roads under every other layer, in that
#: order, so a plain polygon of the area would hide the roads.
AREA_SURFACE = {"dataRef": "area", "layerType": "surface"}
#: Two roads across the area, as wide as autk-map draws a motorway.
LANES = _geojson("lanes", [
    _feature({"type": "LineString", "coordinates": [[-87.640, lat], [-87.600, lat]]}, name=name, highway="motorway")
    for name, lat in (("south", 41.874), ("north", 41.886))
])
STOPS = _geojson("stops", [_feature({"type": "Point", "coordinates": [lon, 41.880]}, stop=i)
                           for i, lon in enumerate((-87.635, -87.620, -87.605))])

#: The named regions, west and east.
WEST = _ring(-87.640, 41.875, -87.630, 41.885)
EAST = _ring(-87.620, 41.875, -87.610, 41.885)
REGIONS = [{"name": "West", "color": "#126a82", "ring": WEST}, {"name": "East", "color": "#ad501f", "ring": EAST}]
#: Each trip's start and end. The first starts between the regions and ends east of both. Each of the others has an end
#: in a region: 1 and 2 go from the west to the east, 3 goes back, 4 stays in the west, 5 comes to the east from
#: outside, and 6 leaves the west.
TRIPS = [
    (-87.625, 41.880, -87.600, 41.880),
    (-87.635, 41.880, -87.615, 41.880), (-87.638, 41.877, -87.612, 41.883), (-87.615, 41.880, -87.635, 41.880),
    (-87.635, 41.880, -87.636, 41.881), (-87.600, 41.880, -87.615, 41.880), (-87.632, 41.884, -87.625, 41.884),
]
HELD = [1, 2, 3, 4, 5, 6]
LIMIT = 2
STOP_SIZE = 120
TRIP_MAP = {
    "data": [AREA, LANES, STOPS,
             {"type": "csv", "outputTableName": "trips", "csvObject": [["ox", "oy", "dx", "dy"], *map(list, TRIPS)]}],
    "map": {
        "camera": {"fitBounds": True},
        "regions": REGIONS,
        "flowData": {"dataRef": "trips", "origin": ["ox", "oy"], "destination": ["dx", "dy"], "limit": LIMIT},
        "layerRefs": [
            AREA_SURFACE,
            {"dataRef": "lanes", "title": "Wide roads", "layerType": "roads", "widthScale": 2, "color": "#5f7482"},
            {"dataRef": "lanes", "title": "Roads", "layerType": "roads"},
            {"dataRef": "stops", "title": "Stops", "pointSize": STOP_SIZE, "color": "#7a5c00"},
            {"dataRef": "stops", "title": "Planar stops", "pointSize": STOP_SIZE, "pointSizeUnits": "planar",
             "color": "#f0c419"},
        ],
    },
}

#: A flow from the west to the east, whose arrow goes from the middle of the one region to that of the other, in a
#: color nothing else of its map has, and the trips that go along it.
ARROW, ARROW_ENDS = (212, 20, 140), ((-87.635, 41.880), (-87.615, 41.880))
FLOW = {"name": "West to east", "color": "#d4148c", "from": "West", "to": "East",
        "a": list(ARROW_ENDS[0]), "b": list(ARROW_ENDS[1])}
ALONG_THE_FLOW = [1, 2]
FLOW_MAP = {
    "data": [AREA, LANES, next(source for source in TRIP_MAP["data"] if source["outputTableName"] == "trips")],
    "map": {
        "camera": {"fitBounds": True},
        "regions": REGIONS,
        "flows": [FLOW],
        "flowData": {"dataRef": "trips", "origin": ["ox", "oy"], "destination": ["dx", "dy"]},
        "layerRefs": [AREA_SURFACE, {"dataRef": "lanes", "title": "Roads", "layerType": "roads"}],
    },
}

#: Three towers in a row, west to east, 30, 20 and 45 m tall, a park west of
#: them and water east of them, in an area of their own.
TOWER_HEIGHTS = [30, 20, 45]
TOWER_DATA = [
    _geojson("site", [_feature({"type": "Polygon", "coordinates": [_ring(-87.6320, 41.8790, -87.6270, 41.8812)]})]),
    _geojson("towers", [
        _feature({"type": "Polygon", "coordinates": [_ring(-87.6300 + 0.0004 * i, 41.8800, -87.6298 + 0.0004 * i, 41.8802)]},
                 height=height)
        for i, height in enumerate(TOWER_HEIGHTS)
    ]),
    _geojson("park", [_feature({"type": "Polygon", "coordinates": [_ring(-87.6310, 41.8797, -87.6303, 41.8805)]})]),
    _geojson("lake", [_feature({"type": "Polygon", "coordinates": [_ring(-87.6287, 41.8797, -87.6280, 41.8805)]})]),
]


def _towers(picked: list[int], analysis: dict, *more_layers: dict) -> dict:
    """The towers drawn as buildings, *picked* from the start, measured by *analysis*."""
    return {"data": TOWER_DATA, "map": {
        "buildingAnalysis": analysis,
        "layerRefs": [
            {"dataRef": "site", "layerType": "surface"},
            {"dataRef": "towers", "title": "Towers", "layerType": "buildings", "isPick": True, "pickedComps": picked},
            *more_layers,
        ],
    }}


SUMMARY_MAP = _towers([0, 2], {"type": "summary", "buildings": "Towers"})
VISIBILITY_MAP = _towers([0], {"type": "visibility", "buildings": "Towers"})
VIEW_SCORE_MAP = _towers(
    [0], {"type": "viewScore", "buildings": "Towers", "parks": "Parks", "water": "Water"},
    {"dataRef": "park", "title": "Parks", "layerType": "parks"},
    {"dataRef": "lake", "title": "Water", "layerType": "water"},
)
#: The layer autk-grammar draws the windows a viewScore measured on.
WINDOWS_LAYER = "selected_building_windows"

#: The drive's box, west, south, east and north, and the map that drives it. Its last view, down on the box, shows the
#: regions, where the area and its roads alone would leave a canvas of a few colors.
ROUTE_BOX = [-87.640, 41.876, -87.620, 41.884]
ROUTE_MAP = {"data": [AREA, LANES], "map": {
    "camera": {"route": {
        "path": [[-87.638, 41.878], [-87.630, 41.880], [-87.622, 41.882]], "bbox": ROUTE_BOX,
        "driveSeconds": 2, "turnSeconds": 1, "riseSeconds": 1, "eyeHeight": 25, "lookAhead": 80,
    }},
    "regions": REGIONS,
    "layerRefs": [AREA_SURFACE, {"dataRef": "lanes", "title": "Roads", "layerType": "roads"}],
}}
#: How far south of the point the drive ends looking at its eye stands, and how high, for each unit of the height
#: of the view that fits the box: its pitch from straight down is the angle of the two.
ROUTE_END_PITCH = math.degrees(math.atan2(0.55, 1.05))

#: The elevation tiles terrain.tileSource asks for, and the ground the test answers them with, in meters: level, with a
#: hill at the middle of the area, a bell that rises HILL_RISE over it and spreads HILL_SPREAD around its top.
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/"
LEVEL_GROUND, HILL_RISE, HILL_SPREAD, HILL_TOP = 100, 1000, 500, (-87.620, 41.880)
#: The area and the lanes over it, lying on that ground, seen from the south.
TILED_MAP = {"data": [AREA, LANES], "map": {
    "camera": {"zoom": 13.3, "pitch": 60},
    "terrain": {"tileSource": "awsTerrarium"},
    "layerRefs": [{"dataRef": "area", "color": "#cfe3d4", "stroke": False},
                  {"dataRef": "lanes", "title": "Roads", "color": "#ad501f", "width": 60}],
}}

#: An area of 2 km in EPSG:3395 metres, three readings near the middle of its
#: south-west cell of 400 m, and two heatmaps of them on a grid of 5 by 5,
#: each counting the readings within 150 m of a cell's middle, one smoothed.
LOOP = (-9755000.0, 5106000.0)
READINGS = [(200, 200), (220, 180), (180, 230)]


def _heatmap(name: str, **more) -> dict:
    return {"type": "heatmap", "joinDataRef": "readings", "outputTableName": name, "near": {"distance": 150},
            "grid": {"rows": 5, "columns": 5}, "groupBy": [{"column": "*", "aggregateFn": "count"}], **more}


HEATMAP_MAP = {
    "data": [
        _geojson("block", [_feature({"type": "Polygon", "coordinates": [[
            [LOOP[0], LOOP[1]], [LOOP[0] + 2000, LOOP[1]], [LOOP[0] + 2000, LOOP[1] + 2000],
            [LOOP[0], LOOP[1] + 2000], [LOOP[0], LOOP[1]],
        ]]})], coordinateFormat="EPSG:3395"),
        _geojson("readings", [_feature({"type": "Point", "coordinates": [LOOP[0] + east, LOOP[1] + north]}, reading=i)
                              for i, (east, north) in enumerate(READINGS)], coordinateFormat="EPSG:3395"),
        _heatmap("counts"),
        _heatmap("smoothed", smoothingSigma=1),
    ],
    "map": {"layerRefs": [
        {"dataRef": "counts", "getFnv": "count.readings", "title": "Counts"},
        {"dataRef": "smoothed", "getFnv": "count.readings", "title": "Smoothed"},
    ]},
}

_DRAWING_JS = "(id) => typeof window.__curio_mapDrawing === 'function' ? window.__curio_mapDrawing(id) : null"
_VIEWS_JS = "(id) => typeof window.__curio_mapViews === 'function' ? window.__curio_mapViews(id) : null"
_TOUR_ENDED_JS = ("(id) => typeof window.__curio_mapTourEnded === 'function' ? window.__curio_mapTourEnded(id) "
                  ": Promise.resolve(null)")


def _node(node_id: str, x: int, y: int, document: dict) -> dict:
    return {
        "id": node_id, "type": AUTARK_TYPE, "x": x, "y": y, "content": json.dumps(document, indent=2),
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _open(page, app_frontend, current_server: str, name: str, nodes: list) -> list[str]:
    """Open a dataflow of *nodes* as its owner; return the console's errors as they come."""
    spec = {"dataflow": {"name": name.replace(" ", ""), "task": "", "nodes": nodes, "edges": []}}
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=name,
        username=name.lower().replace(" ", "_"),
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    return errors


def _drawn(page, node_id: str, what: str) -> None:
    """Play *node_id* and wait for its map to be drawn."""
    play_node(page, node_id)
    wait_for_node_done(page, node_id, node_type=AUTARK_TYPE)
    assert_autark_map_drawn(page, node_id, timeout=60000, attach_as=what)


def _drawing(page, node_id: str, holds, what: str, *, timeout: float = 30000) -> dict:
    """What *node_id*'s map draws once *holds* is true of it; fails naming *what* otherwise."""
    deadline = time.monotonic() + timeout / 1000
    while True:
        drawn = page.evaluate(_DRAWING_JS, node_id)
        if drawn is not None and holds(drawn):
            return drawn
        assert time.monotonic() < deadline, f"{what}: Autark node {node_id}'s map draws {json.dumps(drawn)[:3000]}"
        page.wait_for_timeout(500)


def _layer(drawn: dict, layer_id: str) -> dict:
    return next((layer for layer in drawn.get("layers", []) if layer["id"] == layer_id), {})


def _no_node_error(errors: list[str]) -> None:
    assert not [e for e in errors if "[autk-grammar] node error" in e], errors


def _world_mercator(lon: float, lat: float) -> tuple[float, float]:
    """*lon*, *lat* in EPSG:3395, World Mercator on the WGS84 ellipsoid, the CRS of a map's default workspace."""
    a, e = 6378137.0, 0.0818191908426215
    phi = math.radians(lat)
    ratio = ((1 - e * math.sin(phi)) / (1 + e * math.sin(phi))) ** (e / 2)
    return a * math.radians(lon), a * math.log(math.tan(math.pi / 4 + phi / 2) * ratio)


def _terrarium_tile(zoom: int, column: int, row: int) -> bytes:
    """The Terrarium tile *zoom*/*column*/*row* of the ground the test answers with, a PNG of 256 by 256 pixels, each
    red * 256 + green + blue / 256 - 32768 meters high."""
    import numpy as np
    from PIL import Image

    radius, across = 6378137.0, 256 * 2 ** zoom
    lon = 360 * (256 * column + np.arange(256) + 0.5) / across - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (256 * row + np.arange(256) + 0.5) / across))))
    east = np.radians(lon - HILL_TOP[0]) * radius * math.cos(math.radians(HILL_TOP[1]))
    north = np.radians(lat - HILL_TOP[1]) * radius
    away = east[None, :] ** 2 + north[:, None] ** 2
    heights = LEVEL_GROUND + HILL_RISE * np.exp(-away / (2 * HILL_SPREAD ** 2))
    held = np.round((heights + 32768) * 256).astype(np.uint32)
    out = BytesIO()
    Image.fromarray(np.stack([held >> 16, held >> 8 & 255, held & 255], axis=-1).astype(np.uint8)).save(out, format="PNG")
    return out.getvalue()


def test_a_map_holds_the_trips_its_regions_hold_and_draws_roads_wider_and_points_in_planar_units(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    trips = "regions-trips-map"
    errors = _open(page, app_frontend, current_server, "Autark Regions And Trips", [_node(trips, 120, 40, TRIP_MAP)])
    _drawn(page, trips, "a map of regions and the trips they hold")

    # The regions, each a named selection of its name and color.
    drawn = _drawing(page, trips, lambda d: len(d.get("namedSelections") or []) == 2, "two named selections")
    named = {selection["name"]: selection for selection in drawn["namedSelections"]}
    for region in REGIONS:
        held = named.get(region["name"], {})
        assert held.get("regions") == 1 and str(held.get("color")).lower() == region["color"], (
            f"region {region['name']} is the named selection {held}, not one region in {region['color']} (regions)"
        )
    # The trips with an end in either region, of which the map draws the first two's ends.
    drawn = _drawing(page, trips, lambda d: d.get("flowRows") is not None, "the trips the regions hold (flowData)")
    assert drawn["flowRows"] == HELD, (
        f"the regions hold the trips {drawn['flowRows']}, not those with an end in either, {HELD}"
    )
    for ends in ("flow-origins", "flow-destinations"):
        assert _layer(drawn, ends).get("points") == LIMIT, (
            f"the map draws {_layer(drawn, ends).get('points')} points as {ends}, not the {LIMIT} of flowData.limit"
        )

    # The same lines as roads at autk-map's widths and at twice them.
    plain, wide = _layer(drawn, "Roads").get("widths") or [], _layer(drawn, "Wide roads").get("widths") or []
    assert len(plain) == len(wide) == 2 and all(width > 0 for width in plain), (
        f"the roads are drawn {plain} and {wide} wide, not two lines each"
    )
    assert all(abs(w - 2 * p) <= 1e-6 * p for p, w in zip(plain, wide)), (
        f"the wide roads are {wide} wide, not twice the roads' {plain} (widthScale)"
    )
    # The same stops, one size in ground meters, which Mercator stretches at the Loop, and in planar units.
    meters, planar = _layer(drawn, "Stops").get("pointSize"), _layer(drawn, "Planar stops").get("pointSize")
    assert planar == STOP_SIZE and meters is not None and meters > 1.2 * STOP_SIZE, (
        f"the stops are sized {meters} and the planar stops {planar}, not {STOP_SIZE} ground meters, larger in planar "
        f"units at the Loop, and {STOP_SIZE} planar units (pointSizeUnits)"
    )
    # Fit on its layers: the node's framing, which its camera keeps.
    framing = autark_map_framing(page, trips, timeout=30000)
    assert framing is None, f"{framing} (camera.fitBounds)"
    _no_node_error(errors)
    save_node_closeup(page, CLOSEUP_STEM, trips, test_name="regions_and_trips", sweep_toasts=True, still=True)


def _off_the_arrow(canvas, view: MapView) -> list[str]:
    """What is wrong with the flow's arrow on *canvas*, the pixels of its map, seen as *view* says: its shaft is a line
    of 2 to 4 pixels between its ends, and near its end the two sides of its head stand apart."""
    import numpy as np
    from pyproj import Transformer

    to_web = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    (tail, row), (head, _) = (view.pixel(*to_web(*end)) for end in ARROW_ENDS)
    its_color = np.abs(canvas.astype(int) - ARROW).max(axis=-1) < 48
    around = np.s_[max(0, int(row) - 12):int(row) + 13]

    def rows(column: float) -> list[int]:
        return np.flatnonzero(its_color[around, int(column)]).tolist()

    told = []
    # Between the regions, so on the ground alone, and in each of them.
    for along in (0.2, 0.4, 0.5, 0.6, 0.8):
        seen = rows(tail + along * (head - tail))
        if not 1 <= len(seen) <= 5 or seen[-1] - seen[0] >= 5:
            told.append(f"{along:.0%} of the way from its tail to its head it takes the rows {seen} of 25")
    # The head opens 14 px back from the tip, 0.45 rad to each side.
    seen = rows(head - 8)
    if not seen or seen[-1] - seen[0] < 6:
        told.append(f"8 px before its tip its head takes the rows {seen} of 25")
    beyond = rows(head + 12)
    if beyond:
        told.append(f"12 px past its tip it takes the rows {beyond} of 25")
    return told


def test_a_map_draws_the_arrow_of_a_flow_and_holds_the_trips_that_go_along_it(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    flow = "flow-map"
    errors = _open(page, app_frontend, current_server, "Autark Flow", [_node(flow, 120, 40, FLOW_MAP)])
    # Drawn, with nothing in SVG over it (``assert_autark_map_drawn``).
    _drawn(page, flow, "a map of a flow between two regions")

    # The regions and the flow, each a named selection of its name and color.
    drawn = _drawing(page, flow, lambda d: len(d.get("namedSelections") or []) == 3, "three named selections")
    named = {selection["name"]: str(selection["color"]).lower() for selection in drawn["namedSelections"]}
    assert named == {place["name"]: place["color"] for place in (*REGIONS, FLOW)}, f"the map's selections are {named}"
    # Of the trips, those that start in the west and end in the east.
    drawn = _drawing(page, flow, lambda d: d.get("flowRows") is not None, "the trips the flow holds (flowData)")
    assert drawn["flowRows"] == ALONG_THE_FLOW, (
        f"the flow holds the trips {drawn['flowRows']}, not those from the west to the east, {ALONG_THE_FLOW}"
    )
    for ends in ("flow-origins", "flow-destinations"):
        assert _layer(drawn, ends).get("points") == len(ALONG_THE_FLOW), (
            f"the map draws {_layer(drawn, ends).get('points')} points as {ends}, not one for each trip of the flow"
        )

    # The arrow, in the map's own canvas.
    def wrong(canvas) -> list[str]:
        views = page.evaluate(_VIEWS_JS, flow)
        return _off_the_arrow(canvas, MapView.standing(views[0], canvas.shape[1], canvas.shape[0]))

    _canvas_shows(page, flow, wrong, "the arrow of the flow (flows)")
    _no_node_error(errors)
    save_node_closeup(page, CLOSEUP_STEM, flow, test_name="flow", sweep_toasts=True, still=True)


def test_each_building_analysis_measures_the_towers_picked_from_the_start(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    summary, visibility, view_score = "towers-summary", "towers-visibility", "towers-view-score"
    errors = _open(page, app_frontend, current_server, "Autark Building Analysis", [
        _node(summary, 120, 40, SUMMARY_MAP),
        _node(visibility, 820, 40, VISIBILITY_MAP),
        _node(view_score, 1520, 40, VIEW_SCORE_MAP),
    ])

    # The picked towers' heights.
    _drawn(page, summary, "a summary of the picked towers (buildingAnalysis)")
    drawn = _drawing(page, summary, lambda d: (d.get("buildingAnalysis") or {}).get("count") == 2,
                     "a summary of the two towers picked", timeout=60000)
    assert drawn["buildingAnalysis"] == {"type": "summary", "count": 2, "measured": 2, "tallest": 45, "average": 37.5}, (
        f"the summary is {drawn['buildingAnalysis']}, not two towers measured, 45 m the tallest and 37.5 m on average"
    )

    # The share of the first tower's view each other tower takes.
    _drawn(page, visibility, "the visibility of the towers from the first (buildingAnalysis)")
    drawn = _drawing(page, visibility, lambda d: (d.get("buildingAnalysis") or {}).get("type") in ("visibility", "error"),
                     "the towers' visibility from the first", timeout=120000)
    result = drawn["buildingAnalysis"]
    assert result.get("type") == "visibility" and result.get("picked") == 0, f"the analysis gave {result}"
    scores = result.get("scores") or []
    assert len(scores) == len(TOWER_HEIGHTS) and scores[0] == 0 and any(score > 0 for score in scores[1:]), (
        f"the towers take {scores} of the first tower's view: none of its own, and some of the others'"
    )

    # The parks, water and sky the first tower's windows see.
    _drawn(page, view_score, "the view score of the first tower's windows (buildingAnalysis)")
    drawn = _drawing(page, view_score, lambda d: (d.get("buildingAnalysis") or {}).get("type") in ("viewScore", "error"),
                     "the first tower's windows scored", timeout=120000)
    result = drawn["buildingAnalysis"]
    assert result.get("type") == "viewScore" and result.get("picked") == 0, f"the analysis gave {result}"
    windows = result.get("windows") or {}
    assert windows, "the first tower's windows were not scored"
    off = {window: seen for window, seen in windows.items()
           if abs(seen["score"] - (0.2 * seen["water"] + 0.35 * seen["parks"] + 0.45 * seen["sky"])) > 1e-9}
    assert not off, f"these windows' scores are not 0.2 water, 0.35 parks and 0.45 sky: {off}"
    assert any(seen["sky"] > 0 for seen in windows.values()), f"no window sees the sky: {windows}"
    assert _layer(drawn, WINDOWS_LAYER), f"the map draws no {WINDOWS_LAYER}: {[layer['id'] for layer in drawn['layers']]}"
    _no_node_error(errors)
    save_node_closeup(page, CLOSEUP_STEM, view_score, test_name="building_analysis", sweep_toasts=True, still=True)


def test_a_camera_route_drives_its_path_and_ends_looking_down_on_its_box_from_its_south(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    routed = "route-map"
    errors = _open(page, app_frontend, current_server, "Autark Camera Route", [_node(routed, 120, 40, ROUTE_MAP)])
    _drawn(page, routed, "a map whose camera drives a route")
    ended = page.evaluate(_TOUR_ENDED_JS, routed)
    assert ended is True, f"the map's drive never ended or never played (camera.route): {ended!r}"

    [view] = page.evaluate(_VIEWS_JS, routed)
    eye, look, origin = view["eye"], view["lookAt"], view["origin"]
    (west, south), (east, north) = _world_mercator(*ROUTE_BOX[:2]), _world_mercator(*ROUTE_BOX[2:])
    middle = ((west + east) / 2, (south + north) / 2)
    looks_at = (look[0] + origin[0], look[1] + origin[1])
    assert math.dist(looks_at, middle) < 2, (
        f"the drive ends looking at {looks_at}, {math.dist(looks_at, middle):.1f} m from the middle of its box "
        f"{middle} (camera.route.bbox)"
    )
    dx, dy, dz = look[0] - eye[0], look[1] - eye[1], look[2] - eye[2]
    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    pitch = math.degrees(math.acos(max(-1.0, min(1.0, -dz / distance))))
    bearing = math.degrees(math.atan2(dx, dy)) % 360
    assert abs(pitch - ROUTE_END_PITCH) < 0.5 and min(bearing, 360 - bearing) < 0.5, (
        f"the drive ends tilted {pitch:.2f} degrees facing {bearing:.2f}, not {ROUTE_END_PITCH:.2f} facing north, "
        "looking down on its box from its south"
    )
    _no_node_error(errors)


def test_a_map_raises_its_ground_on_elevation_tiles_the_test_answers(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    asked: list[str] = []

    def answer(route) -> None:
        asked.append(route.request.url)
        zoom, column, row = map(int, route.request.url[len(TERRARIUM):-len(".png")].split("/"))
        route.fulfill(status=200, content_type="image/png", body=_terrarium_tile(zoom, column, row),
                      headers={"access-control-allow-origin": "*"})

    page.route(TERRARIUM + "**", answer)
    tiled = "terrain-tiles-map"
    errors = _open(page, app_frontend, current_server, "Autark Terrain Tiles", [_node(tiled, 120, 40, TILED_MAP)])
    _drawn(page, tiled, "a map raised on elevation tiles (terrain.tileSource)")
    drawn = _drawing(
        page, tiled,
        lambda d: bool(d.get("terrainTiles")) and d["terrainTiles"]["complete"] and d["terrainTiles"]["readyTiles"] > 0,
        "the elevation tiles in view loaded", timeout=60000,
    )
    assert drawn["terrainTiles"]["failedTiles"] == 0, f"elevation tiles failed: {drawn['terrainTiles']}"
    assert asked and all(url.startswith(TERRARIUM) and url.endswith(".png") for url in asked), (
        f"the map asked for {asked[:5]}, not the Terrarium tiles of terrain.tileSource"
    )
    # The ground those tiles hold, from its level part to the hill's top, which the coarser tiles fall short of.
    top = LEVEL_GROUND + HILL_RISE
    ground = _drawing(page, tiled, lambda d: ((d.get("terrain") or {}).get("maxHeight") or 0) > top - 1,
                      f"the ground raised to the hill's top, {top} m", timeout=60000)["terrain"]
    assert abs(ground["minHeight"] - LEVEL_GROUND) < 1 and abs(ground["maxHeight"] - top) < 1, (
        f"the ground rises from {ground['minHeight']} to {ground['maxHeight']} m, not from {LEVEL_GROUND} to {top} m"
    )
    _no_node_error(errors)
    save_node_closeup(page, CLOSEUP_STEM, tiled, test_name="terrain_tiles", sweep_toasts=True, still=True)


def test_a_smoothed_heatmap_spreads_its_counts_over_the_cells_around_them(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    heat = "smoothed-heatmap-map"
    errors = _open(page, app_frontend, current_server, "Autark Smoothed Heatmap", [_node(heat, 120, 40, HEATMAP_MAP)])
    _drawn(page, heat, "a heatmap and the same heatmap smoothed (smoothingSigma)")

    def both(drawn: dict) -> bool:
        return all((_layer(drawn, title).get("raster") or {}).get("values") for title in ("Counts", "Smoothed"))

    drawn = _drawing(page, heat, both, "both heatmaps' cells")
    counts = _layer(drawn, "Counts")["raster"]["values"]
    smoothed = _layer(drawn, "Smoothed")["raster"]["values"]
    assert len(counts) == len(smoothed) == 25, f"the heatmaps hold {len(counts)} and {len(smoothed)} cells, not 25"
    counted = [cell for cell, value in enumerate(counts) if value > 0]
    assert len(counted) == 1 and counts[counted[0]] == len(READINGS), (
        f"the plain heatmap counts {counts}, not the {len(READINGS)} readings in one cell"
    )
    spread = [cell for cell, value in enumerate(smoothed) if value > 0]
    peak = max(range(len(smoothed)), key=lambda cell: smoothed[cell])
    assert len(spread) > 1 and peak == counted[0] and smoothed[peak] < len(READINGS), (
        f"the smoothed heatmap holds {smoothed}: not the readings spread from cell {counted[0]} over the cells "
        "around it, highest there and lower than the plain count (smoothingSigma)"
    )
    _no_node_error(errors)
