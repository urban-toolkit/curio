#!/usr/bin/env python3
"""Write the crown-heights-1550-bedford-shadow example: the shadow on the open
ground around the 18-story building that ZAP project 2026K0123 proposes at
1550 Bedford Avenue, Crown Heights, and on Block 1259 across Eastern Parkway
(Franklin Avenue to Bedford Avenue), in two scenarios:

- Without the proposed building: shadow from the existing buildings only.
- With the proposed building: shadow from the proposed building and the
  existing buildings alike.

The difference between the two is the shade the proposed building adds.

The buildings, the block, the streets and the site come from the bundle
``data.nyc.crown-heights-1550-bedford`` (``scripts/build_bedford_shadow_dataset.py``).
A Map Editor node, the lever of the second scenario, adds the proposed
building in two parts drawn from the site's lot as the project's description
gives its envelope:

- a base up to 135 ft (the maximum base height) on the lot, set back 30 ft
  from the street line of Eastern Parkway at the ground floor;
- the floors above it, up to 185 ft, set back from the base's street walls
  (10 ft on the wide streets, Eastern Parkway and Bedford Avenue, 15 ft on
  Union Street, as R9A's setbacks above the base go).

The filings give no floor plates, so this is the envelope, not the design.

The nodes of the Shade package (``curio.shade@1``) measure the shade. Sun Steps
lists where the sun stands from 1.5 hours after a day's sunrise to 1.5 hours
before its sunset, by the clock the block's loader names, in 10-minute steps.
"List the day's sun steps" does so for the day the maps and the day's plot
show, one of 2027's equinoxes and solstices picked with its Day widget, and
"List the year's sun steps" for every day of 2027. Only open ground counts: a
cell under a roof has no value.

In each scenario three Measure Shade nodes look at the buildings from the sun,
one picture for each step: one measures the ground of the whole area on the day
picked, in cells of 3 m, for the scenario's map; another Block 1259's open
ground, in cells of 1 m, at each step of that day; the third the block's on
each day of the year, a row per day. All three take every step's own sun, since
two scenarios compare only at one tolerance.
Outside the scenarios:
- a plot draws both scenarios' shares through the day picked, with its window;
- a plot draws both scenarios' time in shadow on each day of the year;
- a table gives, for each month, the shade the proposed building adds a day,
  as the month's average and standard deviation;
- a map draws the shade the proposed building adds on the day picked, the one
  scenario's raster less the other's.

    python scripts/build_example_bedford_shadow.py

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same file.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from utk_curio.backend.app.projects.scenarios import normalize_spec_scenarios  # noqa: E402
OUT = REPO / "docs" / "examples" / "dataflows" / "crown-heights-1550-bedford-shadow.json"
NAME = "Crown Heights shade from 1550 Bedford Avenue"
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, f"https://curio.dev/examples/{NAME}")
DATA = "data.nyc.crown-heights-1550-bedford"
SHADE, RASTERS = "curio.shade", "curio.rasterization"
STAMP = "2026-10-22T00:00:00Z"
TIMESTAMP = 1792627200000
FEET = 0.3048
#: The envelope: the base and the top's heights, the base's setback from
#: Eastern Parkway at grade, and the top's setbacks above the base.
BASE_FT, TOP_FT, GRADE_SETBACK_FT = 135, 185, 30
TOP_SETBACK_FT = {"eastern_parkway": 10, "bedford": 10, "union": 15}
PROPOSED = "Proposed: 1550 Bedford Ave"
COLUMN = 645
ROW = 450
#: The side of a cell of the area's ground and of the block's, in meters.
CELL_M, BLOCK_CELL_M = 3, 1
#: What a day counts: the hours left out at sunrise and at sunset, and the
#: minutes of a step.
MARGIN_H, STEP_MIN = 1.5, 10
#: The year every day of which is counted, and the equinoxes and solstices of
#: which the Day widget offers.
YEAR = 2027
#: The days the Day widget offers, each with Sun Steps' name for it.
DAYS = {"Spring equinox": "March equinox", "Summer solstice": "June solstice",
        "Fall equinox": "September equinox", "Winter solstice": "December solstice"}
DAY = "Winter solstice"
#: The two scenarios, in the order the comparison reads them, with the prefix
#: of their nodes' keys; the colors are the SCOUT examples' for an existing
#: case and a what-if.
SCENARIOS = [
    {"id": "without", "name": "Without the proposed building", "color": "#2a9d8f", "prefix": "base-",
     "description": "The existing buildings alone cast shadow."},
    {"id": "with", "name": "With the proposed building", "color": "#e76f51", "prefix": "",
     "description": "The proposed building, added by the Map Editor, and the existing buildings cast shadow."},
]


def nid(key: str) -> str:
    return str(uuid.uuid5(NAMESPACE, key))


def template(package: str, name: str) -> dict:
    """A package's node as a new one opens: its type, its content and its widgets."""
    folder = REPO / "packages" / f"{package}@1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    held = next(t for t in manifest["templates"] if t["id"] == name)
    return {"type": f"{package}/{name}", "content": (folder / held["source"]).read_text(encoding="utf-8"),
            "widgets": held.get("widgets", [])}


SUN_STEPS, MEASURE_SHADE = template(SHADE, "sun-steps"), template(SHADE, "measure-shade")
RASTER_CALCULATOR = template(RASTERS, "raster-calculator")


def picked(widgets: list[dict], **values) -> list[dict]:
    """*widgets* with *values* picked in them, by name."""
    unknown = set(values) - {widget["name"] for widget in widgets}
    assert not unknown, f"the node has no widget {sorted(unknown)}"
    return [{**w, "value": values[w["name"]]} if w["name"] in values else w for w in widgets]


# -- The proposed building ----------------------------------------------------

def massing() -> list[dict]:
    """The two parts the Map Editor node adds, as GeoJSON in EPSG:4326, from
    the site's lot: its edges told apart by where they lie, in New York's
    state plane (feet), Eastern Parkway's to the north, Bedford Avenue's to the
    east and Union Street's to the south."""
    import geopandas as gpd
    import shapely
    import shapely.geometry
    from shapely.geometry import LineString, mapping

    lot = gpd.read_file(REPO / "datasets" / f"{DATA}@1" / "data" / "site.geojson").to_crs(2263).geometry.iloc[0]
    ring = list(lot.exterior.coords)[:-1]
    edges = [(ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring))]
    middle = lambda edge: ((edge[0][0] + edge[1][0]) / 2, (edge[0][1] + edge[1][1]) / 2)
    street = {
        "eastern_parkway": max(edges, key=lambda e: middle(e)[1]),
        "bedford": max(edges, key=lambda e: middle(e)[0]),
        "union": min(edges, key=lambda e: middle(e)[1]),
    }
    def strip(edge, feet):
        """The band *feet* deep along *edge*, run on past the lot's corners,
        which are not square, so it cuts the lot's whole street side."""
        (x0, y0), (x1, y1) = edge
        dx, dy = x1 - x0, y1 - y0
        reach = 200 / (dx * dx + dy * dy) ** 0.5
        return LineString([(x0 - dx * reach, y0 - dy * reach), (x1 + dx * reach, y1 + dy * reach)]).buffer(
            feet, cap_style="flat")

    base = lot.difference(strip(street["eastern_parkway"], GRADE_SETBACK_FT))
    top = base
    for name, feet in TOP_SETBACK_FT.items():
        top = top.difference(strip(street[name], feet + (GRADE_SETBACK_FT if name == "eastern_parkway" else 0)))
    parts = gpd.GeoSeries([base.difference(top), top], crs=2263).to_crs(4326)

    def on_grid(geometry):
        shape = mapping(geometry)
        return {"type": shape["type"], "coordinates": json.loads(json.dumps(shape["coordinates"]),
                parse_float=lambda v: round(float(v), 7))}

    def rounded(geometry):
        """*geometry* as GeoJSON, its coordinates rounded to 1e-7 degrees. A
        GEOS build whose last digits leave two vertices a hair apart can cross
        itself once rounded, which the Map Editor refuses (#1115): GEOS then
        snaps it to that grid itself, which keeps the outline valid."""
        out = on_grid(geometry)
        if not shapely.geometry.shape(out).is_valid:
            out = on_grid(shapely.set_precision(geometry, 1e-7))
        return out

    return [
        {"op": "add", "id": 900000001, "geometry": rounded(parts.iloc[0]), "crs": "EPSG:4326",
         "values": {"height": round(BASE_FT * FEET, 1), "status": PROPOSED},
         "label": f"Base to {BASE_FT} ft, {GRADE_SETBACK_FT} ft back from Eastern Parkway"},
        {"op": "add", "id": 900000002, "geometry": rounded(parts.iloc[1]), "crs": "EPSG:4326",
         "values": {"height": round(TOP_FT * FEET, 1), "status": PROPOSED},
         "label": f"Upper floors to {TOP_FT} ft, set back above the base"},
    ]


def py(value) -> str:
    """*value* as the Python literal Map Editor writes (``pyLiteral.ts``)."""
    return json.dumps(value, ensure_ascii=False).replace("true", "True").replace("false", "False").replace("null", "None")


def edit_code(edits: list[dict]) -> str:
    lines = [
        "# Map Editor writes this code from its edit list: each edit, in the",
        "# order it was made, on the features whose key is one of its ids. It is",
        "# written again when the list changes.",
        "return curio_edit_features(input_0, [",
    ]
    for edit in edits:
        lines.append("    {" + ", ".join(f"{json.dumps(k)}: {py(v)}" for k, v in edit.items()) + "},")
    lines += ['], key="building_id")', ""]
    return "\n".join(lines)


# -- Node code ------------------------------------------------------------------

BUILDINGS = f'''# NYC's building footprints about 600 by 550 m around 1550 Bedford Avenue,
# each with its roof height in metres (height) and DoITT's id (building_id).
# The site is vacant, so no building stands on it.
buildings = curio_load_data("{DATA}", part="buildings.parquet")
# What the maps color the buildings by: every building here stands today.
buildings["status"] = "Existing"
# Mark the frame as buildings, so an Autark map extrudes each footprint to its height.
buildings.metadata = {{"layerType": "buildings"}}
return buildings
'''

BLOCK = f'''# Block 1259, across Eastern Parkway from the site, Franklin Avenue to
# Bedford Avenue: its lots, dissolved into one outline, with the clock its
# hours are counted by.
block = curio_load_data("{DATA}", part="block-1259.geojson")
block["time_zone"] = "America/New_York"
return block
'''

STREETS = f'''# NYC's street centerlines around the site, each segment with its street's
# name (street) and its roadway's width, curb to curb, in feet (width_ft),
# drawn as wide as that: each centerline becomes a strip of its width, in
# metres in the streets' UTM zone. Square ends close the corners where
# segments meet. A segment with no width, such as a footbridge, gets 10 ft.
streets = curio_load_data("{DATA}", part="streets.geojson")
utm = streets.estimate_utm_crs()
half = streets["width_ft"].fillna(10) * 0.3048 / 2
streets = streets.set_geometry(streets.to_crs(utm).buffer(half, cap_style="square").to_crs(streets.crs))
# Tell the Autark map these are areas, so it fills them.
streets.metadata = {{"layerType": "polygons"}}
return streets
'''

#: The day's Sun Steps. A dashboard tile shows every widget its node has, so
#: the other settings are written out: the Day radio is the tile's one control.
STEPS = f'''from sun_steps import sun_steps

# The day the maps and the day's plot show, one of {YEAR}'s equinoxes and
# solstices (the Day widget), each with Sun Steps' name for it.
DAYS = {json.dumps(DAYS, indent=4)}
day = [!! day !!]

# It counts from {MARGIN_H} hours after its sunrise to {MARGIN_H} hours before its sunset,
# by the clock input_0 names, in steps of {STEP_MIN} minutes, the last one shorter.
return sun_steps(
    input_0, period=DAYS[day], first_day="{YEAR}-01-01", hours="Sunrise to sunset", margin={MARGIN_H}, step={STEP_MIN},
)
'''

MAP_AREA = '''import geopandas as gpd
from shapely.geometry import box

# The area the maps show and measure the ground of, one box around every
# building. A map loads it first and does not draw it: Autark clips every layer
# it loads after the first to the first one's outline, so with this box first
# every layer stays whole.
return gpd.GeoDataFrame({"area": ["map"]}, geometry=[box(*input_0.total_bounds)], crs=input_0.crs)
'''

ADDED = '''# The shade the proposed building adds on each cell of open ground that day:
# the minutes in shade with it (input_1) less the minutes without it (input_0),
# cell by cell. The cells under the building itself are not ground with it, so
# they have no value here.
from scout_rasters.raster_algebra import raster_calculate

return raster_calculate("subtract", [input_1, input_0], output_file=curio_output_file)
'''

ADDED_SHOWN = '''import math
from pathlib import Path

import numpy as np
import rasterio

# What the map colors: the minutes the proposed building adds to each cell,
# topped at the 90th percentile of the cells it shades at all, rounded up to a
# whole minute, so the far reach of its shadow stays visible beside the cells
# next to it, which it shades almost all day. The minutes are 32-bit floats, so
# they are read to a thousandth: 170.00002 is 170.
added = input_0.read(input_0.descriptions.index("shade_minutes") + 1)
shaded = added[added > 0]
if len(shaded):
    added = np.minimum(added, math.ceil(np.quantile(shaded, 0.9).round(3)))

path = curio_output_file(f"{Path(input_0.name).stem}-shown.tif")
with rasterio.open(path, "w", **{**input_0.profile, "count": 1}) as raster:
    raster.write(added, 1)
return rasterio.open(path)
'''

COMPARE = '''import calendar

import numpy as np
import pandas as pd

# The shade the proposed building adds on Block 1259's open ground a day (its
# time in shadow with the building less its time without it, day by day),
# month by month: the average over the month's days and their standard
# deviation, in whole minutes. input_0 is the scenario without the proposed
# building, input_1 the one with it, a row per day each.
without, with_building = input_0, input_1
days = without[["day", "month", "shade_minutes"]].merge(
    with_building[["day", "shade_minutes"]], on="day", suffixes=("_without", "_with"))
added = days["shade_minutes_with"] - days["shade_minutes_without"]
rows = []
for month, minutes in added.groupby(days["month"].astype(int)):
    rows.append({
        "Month": calendar.month_name[month],
        # The spread of the month's own days, all of them (ddof 0).
        "Shade added per day (average ± standard deviation)":
            f"{round(float(minutes.mean()))} ± {round(float(np.std(minutes)))} min",
    })
return pd.DataFrame(rows)
'''


def grammar(document: dict) -> str:
    return json.dumps(document, indent=2) + "\n"


def shadow_map(value: str, title: str, scale: dict) -> str:
    """A map of one raster of shade, with the streets under it, Block 1259 over
    it and the buildings in 3D, the proposed one in its own color: input_0 is
    the map's area (loaded, not drawn), input_1 the raster, input_2 the
    buildings, input_3 the block and input_4 the streets."""
    return grammar({"map": {"layerRefs": [
        {"dataRef": "[!! input_0 !!]", "isSkip": True},
        {"dataRef": "[!! input_4 !!]", "color": "#d5d9df", "stroke": False, "title": "Streets"},
        # The one pickable layer: a raster takes no picks (Map Editor picks on
        # the buildings itself while editing).
        {"dataRef": "[!! input_2 !!]", "isPick": True, "selectFields": ["building_id"],
         "getFnv": "status", "getFnvType": "categorical", "colorMapInterpolator": "schemeTableau10",
         "title": "Building"},
        # The layer whose scale the map's one legend shows. A cell with no
        # shade is clear, and every other one as strong as the next.
        {"dataRef": "[!! input_1 !!]", "getFnv": value, "colorMapInterpolator": "interpolateRdPu", **scale,
         "transferFunction": {"mode": "far-zero", "opacityMin": 0, "opacityMax": 0.9, "gamma": 0.0001},
         "legend": True, "title": title},
        # Over the shadow, so the block stays visible; a fixed color, so it
        # takes no legend.
        {"dataRef": "[!! input_3 !!]", "color": "#ffd166", "stroke": "#e09f00", "opacity": 0.4,
         "title": "Block 1259"},
    ]}})


def vega(spec: dict) -> str:
    """*spec* as the Vega node's text, with Curio's scenario chips in place."""
    return (json.dumps(spec, indent=2)
            .replace('"SCENARIO_COLORS"', "[!! scenario colors !!]")
            .replace('"SCENARIO_ORDER"', "[!! scenario order !!]") + "\n")


#: Both plots' legend: over the plot, its names whole, one under the other
#: where the plot is narrow. The line widths read the same field as the
#: colors, so Vega-Lite draws their legend as this one: their encoding sets no
#: legend of its own, since a `legend: null` there turns this one off and on at
#: once.
LEGEND = {"orient": "top", "direction": "horizontal", "title": None, "labelLimit": 0}
NARROW_LEGEND = {**LEGEND, "direction": "vertical"}


def plot() -> str:
    """Both scenarios' share of Block 1259's open ground in shadow through the
    day picked: the scenarios' per-step tables stacked by Curio as ``inputs``,
    a line each in its scenario's color, and under the time axis the day's
    window. The first scenario's line is the widest, so where the building
    adds no shade both still show."""
    return vega({
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"name": "[!! inputs !!]"},
        "transform": [{"calculate": "100 * datum.shade_share", "as": "share"}],
        "layer": [
            {
                "mark": {"type": "line", "point": True},
                "encoding": {
                    # An hour at least between ticks (in milliseconds), so each
                    # label names an hour once.
                    "x": {"field": "time", "type": "temporal", "scale": {"type": "utc"},
                          "axis": {"format": "%-I %p", "tickMinStep": 3600000}, "title": None},
                    "y": {"field": "share", "type": "quantitative", "scale": {"domain": [0, 100]},
                          "title": "In shadow (%)"},
                    "color": {"field": "scenario_name", "type": "nominal", "title": "Scenario",
                              "scale": "SCENARIO_COLORS", "sort": "SCENARIO_ORDER", "legend": NARROW_LEGEND},
                    "strokeWidth": {"field": "scenario_name", "type": "nominal", "sort": "SCENARIO_ORDER",
                                    "scale": {"range": [5, 2]}},
                    "tooltip": [
                        {"field": "scenario_name", "type": "nominal", "title": "Scenario"},
                        {"field": "clock", "type": "nominal", "title": "Time"},
                        {"field": "share", "type": "quantitative", "title": "In shadow (%)", "format": ".0f"},
                    ],
                },
            },
            {
                # The day's window, once, where the time axis's title goes.
                "transform": [
                    {"window": [{"op": "row_number", "as": "row"}]},
                    {"filter": "datum.row == 1"},
                    {"calculate": "'Counted from ' + datum.counted_from + ' to ' + datum.counted_to", "as": "window"},
                ],
                "mark": {"type": "text", "baseline": "top", "fontSize": 11, "fontWeight": "bold", "color": "#333"},
                "encoding": {"x": {"value": {"expr": "width / 2"}}, "y": {"value": {"expr": "height + 22"}},
                             "text": {"field": "window", "type": "nominal"}},
            },
        ],
    })


def year_plot() -> str:
    """Both scenarios' time in shadow on Block 1259's open ground each day of
    the year: the scenarios' per-day tables stacked by Curio as ``inputs``, a
    line each in its scenario's color, the first the widest as on the day's
    plot."""
    return vega({
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"name": "[!! inputs !!]"},
        "transform": [
            # Each day's noon written as UTC, so the plot draws the same date
            # in a browser anywhere.
            {"calculate": "toDate(datum.day + 'T12:00:00Z')", "as": "time"},
            {"calculate": "datum.shade_minutes / 60", "as": "hours"},
            # The same as text, such as "3 h 53 min", "4 h" or "26 min".
            {"calculate": "round(datum.shade_minutes)", "as": "whole"},
            {"calculate": "replace(floor(datum.whole / 60) + ' h ' + datum.whole % 60 + ' min', /^0 h | 0 min$/, '')",
             "as": "in_shadow"},
        ],
        "mark": {"type": "line"},
        "encoding": {
            # The whole year, so its first month is labeled too, with four
            # weeks at least between ticks (in milliseconds), so each label
            # names a month once.
            "x": {"field": "time", "type": "temporal",
                  "scale": {"type": "utc", "domain": [
                      {"year": YEAR, "month": 1, "date": 1, "utc": True},
                      {"year": YEAR, "month": 12, "date": 31, "hours": 23, "minutes": 59, "utc": True}]},
                  "axis": {"format": "%b", "tickMinStep": 28 * 24 * 3600000}, "title": f"Day ({YEAR})"},
            # From near the shortest day's time in shadow, so the shade the
            # building adds shows on a plot as tall as a row.
            "y": {"field": "hours", "type": "quantitative", "scale": {"zero": False}, "title": "In shadow (h)"},
            "color": {"field": "scenario_name", "type": "nominal", "title": "Scenario",
                      "scale": "SCENARIO_COLORS", "sort": "SCENARIO_ORDER", "legend": LEGEND},
            "strokeWidth": {"field": "scenario_name", "type": "nominal", "sort": "SCENARIO_ORDER",
                            "scale": {"range": [4, 1.5]}},
            "tooltip": [
                {"field": "scenario_name", "type": "nominal", "title": "Scenario"},
                {"field": "day", "type": "nominal", "title": "Day"},
                {"field": "in_shadow", "type": "nominal", "title": "In shadow"},
                {"field": "counted_from", "type": "nominal", "title": "Counted from"},
                {"field": "counted_to", "type": "nominal", "title": "To"},
            ],
        },
    })


def node(key, type_, x, y, content, goal, title=None, widgets=None, copied=None, size=None):
    metadata = {"keywords": []}
    if widgets:
        metadata["widgets"] = widgets
    if copied:
        metadata["copiedFrom"] = [nid(copied)]
    entry = {"id": nid(key), "type": type_, "x": x, "y": y, "content": content, "out": "DEFAULT",
             "in": "DEFAULT", "goal": goal}
    if metadata:
        entry["metadata"] = metadata
    if title:
        # The node's one name, what its header shows in place of its type's name.
        entry["title"] = title
    if size:
        entry["width"], entry["height"] = size
    return entry


#: How many data edges each node has taken so far: the next one goes on its
#: next input circle, so edges are written in their target's input order.
CIRCLES: dict[str, int] = {}


def edge(source, target, interaction=False):
    s, t = nid(source), nid(target)
    if interaction:
        return {"id": f"reactflow__edge-{s}in/out-{t}in/out", "source": s, "target": t,
                "sourceHandle": "in/out", "targetHandle": "in/out", "type": "Interaction"}
    circle = CIRCLES.get(target, 0)
    CIRCLES[target] = circle + 1
    handle = "in" if circle == 0 else f"in_{circle}"
    return {"id": f"reactflow__edge-{s}out-{t}{handle}", "source": s, "target": t, "sourceHandle": "out",
            "targetHandle": handle}


#: The dashboard in three columns: the three maps across the top; under them,
#: as tall as the Day widget's node, that node, the Map Editor under the map
#: it edits (so each scenario's frame holds its own tiles only) and the day's
#: plot; then, as tall again, the plot of every day over the table of the
#: months, which scrolls: a dashboard fits all its tiles in the window, so a
#: table tall enough for twelve rows would shrink every tile; by node key.
ROW_HEIGHT = 230
LAYOUT = {
    "base-shadow-map": {"dashboardPinned": True, "dashboardX": 0, "dashboardY": 0, "dashboardWidth": 420, "dashboardHeight": 380},
    "shadow-map": {"dashboardPinned": True, "dashboardX": 430, "dashboardY": 0, "dashboardWidth": 420, "dashboardHeight": 380},
    "added-map": {"dashboardPinned": True, "dashboardX": 860, "dashboardY": 0, "dashboardWidth": 420, "dashboardHeight": 380},
    "steps": {"dashboardPinned": True, "dashboardX": 0, "dashboardY": 390, "dashboardWidth": 250, "dashboardHeight": ROW_HEIGHT},
    "add-building": {"dashboardPinned": True, "dashboardX": 430, "dashboardY": 390, "dashboardWidth": 420, "dashboardHeight": ROW_HEIGHT},
    "plot": {"dashboardPinned": True, "dashboardX": 860, "dashboardY": 390, "dashboardWidth": 420, "dashboardHeight": ROW_HEIGHT},
    "year-plot": {"dashboardPinned": True, "dashboardX": 0, "dashboardY": 630, "dashboardWidth": 1280, "dashboardHeight": ROW_HEIGHT},
    "summary-view": {"dashboardPinned": True, "dashboardX": 0, "dashboardY": 870, "dashboardWidth": 1280, "dashboardHeight": ROW_HEIGHT},
}


#: The nodes of a scenario's chain, by key without the scenario's prefix.
CHAIN = ("ground-shade", "block-shade", "year-shade", "shadow-map")


def scenario_nodes(scenario: dict, top: int) -> list[dict]:
    """One scenario's chain, from its buildings to its map, on the canvas row
    *top*. The second scenario's nodes are copies of the first's
    (``copiedFrom``), titled alike but for its map."""
    p, c = scenario["prefix"], COLUMN
    original = SCENARIOS[0]["prefix"]
    copied = (lambda key: None) if scenario is SCENARIOS[0] else (lambda key: original + key)
    which = scenario["name"][0].lower() + scenario["name"][1:]

    def measure(key: str, y: int, goal: str, title: str, **values) -> dict:
        """A Measure Shade node with *values* picked, each step of the sun on its own."""
        return node(p + key, MEASURE_SHADE["type"], 2 * c, y, MEASURE_SHADE["content"], goal, title=title,
                    widgets=picked(MEASURE_SHADE["widgets"], as_one=0, **values), copied=copied(key))

    return [
        measure("ground-shade", top,
                f"Measure how long this scenario's buildings shade each {CELL_M} m cell of open ground on the day picked, "
                "in minutes and as a share of the day's window.",
                "Measure shade on the ground", measure_on="cells", spacing=CELL_M, by="period"),
        measure("block-shade", top + ROW,
                "Measure the share of Block 1259's open ground this scenario's buildings shade at each step of the day "
                "picked.", "Measure shade on Block 1259", measure_on="inside", spacing=BLOCK_CELL_M, by="time"),
        measure("year-shade", top + 2 * ROW,
                f"Measure the minutes this scenario's buildings shade Block 1259's open ground on each day of {YEAR}, on "
                "average.", "Measure shade on Block 1259 through the year", measure_on="inside", spacing=BLOCK_CELL_M,
                by="day"),
        node(p + "shadow-map", "curio.builtin/autk-grammar", 3 * c, top,
             shadow_map("shade_share", "Shadow (share of the day's window)", {"colorMapRange": [0, 1]}),
             f"Map the shadow on the open ground {which}, with the buildings, Block 1259 and the streets.",
             title=f"Map: {which}", copied=copied("shadow-map"), size=(980, 700)),
    ]


def build() -> dict:
    edits = massing()
    c = COLUMN
    without, with_building = SCENARIOS
    nodes = [
        # 1. The data and the day, fixed for both scenarios, on the left.
        node("buildings", "curio.builtin/data-loading", 0, 0, BUILDINGS,
             "Load NYC's building footprints around 1550 Bedford Avenue with their roof heights in metres.",
             title="Load existing buildings"),
        node("block", "curio.builtin/data-loading", 0, ROW, BLOCK,
             "Load Block 1259, across Eastern Parkway from the site, Franklin Avenue to Bedford Avenue, with New "
             "York's clock.", title="Load Block 1259 outline"),
        node("streets", "curio.builtin/data-loading", 0, 2 * ROW, STREETS,
             "Load NYC's street centerlines around the site, each drawn as wide as its roadway.", title="Load streets"),
        node("year-steps", SUN_STEPS["type"], c, -ROW, SUN_STEPS["content"],
             f"For every day of {YEAR}, count from {MARGIN_H} hours after sunrise to {MARGIN_H} hours before sunset in New "
             f"York time, in {STEP_MIN}-minute steps, with where the sun stands at each.",
             title="List the year's sun steps",
             widgets=picked(SUN_STEPS["widgets"], period="Whole year", first_day=f"{YEAR}-01-01",
                            hours="Sunrise to sunset", margin=MARGIN_H, step=STEP_MIN)),
        node("steps", SUN_STEPS["type"], c, 0, STEPS,
             f"For the day picked, an equinox or a solstice of {YEAR}, count from {MARGIN_H} hours after sunrise to "
             f"{MARGIN_H} hours before sunset in New York time, in {STEP_MIN}-minute steps, with where the sun stands at "
             "each.", title="List the day's sun steps",
             widgets=[{"name": "day", "type": "choice", "label": "Day", "default": DAY,
                       "options": {"choices": list(DAYS), "display": "radio"}}]),
        node("map-area", "curio.builtin/python-computation", c, ROW, MAP_AREA,
             "Make the box around every building, whose open ground is measured and which the maps load first, so "
             "Autark keeps their layers whole.", title="Map extent (keeps layers whole)"),
        # 2. The scenarios: without the proposed building above, with it below.
        *scenario_nodes(without, -2 * ROW),
        node("add-building", "curio.builtin/edit-features", c, 3 * ROW, edit_code(edits),
             "Add the proposed building on the vacant site, in two parts: its base to 135 ft, 30 ft back from Eastern "
             "Parkway, and its upper floors to 185 ft, set back above the base. Redraw or raise a part here before "
             "Commit edits.", title="Add proposed tower (1550 Bedford Ave)"),
        *scenario_nodes(with_building, 3 * ROW),
        # 3. The comparison, on the right.
        node("added", RASTER_CALCULATOR["type"], 4 * c + 400, 0, ADDED,
             "Subtract each open-ground cell's minutes in shadow without the proposed building from its minutes "
             "with it.", title="Shade the tower adds"),
        node("added-shown", "curio.builtin/python-computation", 5 * c + 400, 0, ADDED_SHOWN,
             "Top the shade the proposed building adds at its 90th percentile, for the map's color scale.",
             title="Keep added shade for the map"),
        node("added-map", "curio.builtin/autk-grammar", 6 * c + 400, -ROW,
             shadow_map("band_1", "Shade added (minutes)", {}),
             "Map the shade the proposed building adds that day, with Block 1259, the buildings and the streets.",
             title="Map: shade the tower adds", size=(980, 700)),
        node("plot", "curio.builtin/vis-vega", 5 * c + 400, ROW, plot(),
             "Plot the share of Block 1259's open ground in shadow through the day picked, a line per scenario, "
             "with the day's window.", title="Plot: shadow on Block 1259 through the day", size=(980, 500)),
        node("year-plot", "curio.builtin/vis-vega", 5 * c + 400, 2 * ROW + ROW // 2, year_plot(),
             f"Plot Block 1259's open ground's time in shadow on each day of {YEAR}, a line per scenario.",
             title=f"Plot: shadow on Block 1259 each day of {YEAR}", size=(980, 500)),
        node("compare", "curio.builtin/python-computation", 4 * c + 400, 4 * ROW, COMPARE,
             "Average the shade the proposed building adds to Block 1259's open ground a day over each month, with "
             "the standard deviation.", title="Compare the scenarios by month"),
        node("summary-view", "curio.builtin/vis-simple", 5 * c + 400, 4 * ROW, "",
             "Show, for each month, the shade the proposed building adds to Block 1259's open ground a day.",
             title="Table: shade added on Block 1259 by month", size=(980, 720)),
    ]
    edges = [
        # The block brings the place and its clock.
        edge("block", "year-steps"), edge("block", "steps"),
        edge("buildings", "map-area"),
        edge("buildings", "add-building"),
    ]
    for scenario, buildings in ((without, "buildings"), (with_building, "add-building")):
        p = scenario["prefix"]
        edges += [
            # The buildings, the sun's steps, and where to measure.
            edge(buildings, p + "ground-shade"), edge("steps", p + "ground-shade"), edge("map-area", p + "ground-shade"),
            edge(buildings, p + "block-shade"), edge("steps", p + "block-shade"), edge("block", p + "block-shade"),
            edge(buildings, p + "year-shade"), edge("year-steps", p + "year-shade"), edge("block", p + "year-shade"),
            edge("map-area", p + "shadow-map"), edge(p + "ground-shade", p + "shadow-map"),
            edge(buildings, p + "shadow-map"), edge("block", p + "shadow-map"), edge("streets", p + "shadow-map"),
        ]
    edges += [
        # Map Editor edits on the map of its own scenario.
        edge("add-building", "shadow-map", interaction=True),
        edge("base-ground-shade", "added"), edge("ground-shade", "added"),
        edge("added", "added-shown"),
        edge("map-area", "added-map"), edge("added-shown", "added-map"), edge("add-building", "added-map"),
        edge("block", "added-map"), edge("streets", "added-map"),
        # The scenario without the proposed building first: Curio stacks a
        # node's inputs in the order of its circles.
        edge("base-block-shade", "plot"), edge("block-shade", "plot"),
        edge("base-year-shade", "year-plot"), edge("year-shade", "year-plot"),
        edge("base-year-shade", "compare"), edge("year-shade", "compare"),
        edge("compare", "summary-view"),
    ]
    # A key that names no node would silently leave its tile off the dashboard.
    ids = {entry["id"] for entry in nodes}
    missing = [key for key in LAYOUT if nid(key) not in ids]
    assert not missing, f"LAYOUT names nodes the example does not have: {missing}"
    places = {nid(key): place for key, place in LAYOUT.items()}
    for entry in nodes:
        entry.update(places.get(entry["id"], {}))
    scenarios = []
    for scenario in SCENARIOS:
        # The Map Editor is the lever of the scenario with the proposed building.
        levers = ["add-building"] if scenario is with_building else []
        scenarios.append({"id": scenario["id"], "name": scenario["name"], "color": scenario["color"],
                          "description": scenario["description"],
                          "nodes": [nid(key) for key in levers + [scenario["prefix"] + k for k in CHAIN]]})
    spec = {"dataflow": {
        "categories": {"complexity": ["Beginner"]},
        "nodes": nodes,
        "edges": edges,
        "packages": [f"{RASTERS}@1", f"{SHADE}@1"],
        "datasets": [{"datasetId": DATA, "dirName": f"{DATA}@1", "origin": "imported", "producerNodeId": None,
                      "consumerNodeIds": [], "installedAt": STAMP}],
        "scenarios": scenarios,
        "name": NAME,
        "task": "",
        "timestamp": TIMESTAMP,
        "provenance_id": NAME,
    }}
    # Both scenarios in one set, each with the context and outcomes it uses.
    return with_sets(spec, "1550 Bedford Avenue shade")


def with_sets(spec: dict, name: str | None = None) -> dict:
    """*spec* with its scenarios in sets, each with its context and outcomes,
    as a save writes them; a lone set new to it is called *name* when given."""
    had = {s.get("id") for s in spec.get("dataflow", {}).get("scenarioSets") or []}
    normalize_spec_scenarios(spec)
    sets = spec.get("dataflow", {}).get("scenarioSets") or []
    if name and len(sets) == 1 and sets[0]["id"] not in had:
        sets[0]["name"] = name
    return spec


def main() -> None:
    OUT.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
