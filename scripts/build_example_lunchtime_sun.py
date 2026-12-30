#!/usr/bin/env python3
"""Write example 54, where it is sunny at lunchtime, from its parts.

    python scripts/build_example_lunchtime_sun.py [--out <file>]

It shows the nodes of the Shade package on five kinds of place: a park's
ground, streets, benches, walls and roofs, and the buildings that shade the
park. All five read the same buildings and the same sun, so the day and the
hours are set once, in Sun Steps.

Four loading nodes alone name the city, the park and the file. No other node
names a place, a coordinate, a time zone or a zone of UTM, and no view writes a
day or an hour of its own, since both can change
(``test_lunchtime_sun.py`` holds both).

Each case is a note with the nodes after it, which
``scripts/tidy_example_layout.py`` lays in a row, one case under another.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts")]

from tidy_example_layout import _template_index, tidy_layout  # noqa: E402

OUT = REPO / "docs" / "examples" / "54-lunchtime-sun.json"
NAME = "Lunchtime sun: a park, its streets, benches and buildings"
EXTRACT = "docs/examples/data/lower_mnt.osm.pbf"
#: The buildings within about 900 m of the park. The whole extract gives the
#: same shade there, on each of the four days that Sun Steps names.
BOUNDS = [-74.0186, 40.7036, -73.9936, 40.7222]
SHADE, OPENSTREETMAP = "curio.shade", "curio.openstreetmap"
LOADING, PYTHON = "curio.builtin/data-loading", "curio.builtin/python-computation"
VEGA_LITE, AUTARK, NOTE = "curio.builtin/vis-vega", "curio.builtin/autk-grammar", "curio.builtin/note"

#: Sun and shade, the same in every chart, and the maps' scale: from yellow for no shade to dark blue for all of it.
SUN, SHADED, SCALE = "#f5c518", "#2b5c8a", "interpolateYlGnBu"
#: What stands and what lies around what a map measures.
GROUND, GREEN, STANDS = "#a3adb8", "#86a07c", "#dfe3e8"
#: What is clicked, or lit from another view.
LIT = "#111827"


def template(package: str, name: str) -> dict:
    """A package's node as a new one opens: its type, its content and its widgets."""
    folder = REPO / "packages" / f"{package}@1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    held = next(one for one in manifest["templates"] if one["id"] == name)
    return {"type": f"{package}/{name}", "content": (folder / held["source"]).read_text(encoding="utf-8"), "widgets": held["widgets"]}


def packaged(package: str, name: str, **values) -> dict:
    """A package's node with *values* picked in its widgets, and nothing else changed."""
    node = template(package, name)
    unknown = set(values) - {widget["name"] for widget in node["widgets"]}
    assert not unknown, f"{name} has no widget {sorted(unknown)}"
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in node["widgets"]]
    return {"type": node["type"], "content": node["content"], "metadata": {"keywords": [], "widgets": widgets}}


def own(kind: str, content: str | dict, widgets: list | None = None) -> dict:
    """A built-in node with *content*, a grammar's document as its text."""
    content = content if isinstance(content, str) else json.dumps(content, indent=2, ensure_ascii=False)
    return {"type": kind, "content": content, "metadata": {"keywords": [], **({"widgets": widgets} if widgets else {})}}


LIMIT = """
# The chart of the benches takes a row for each bench, day and step, and more than a week of them is more
# than a dashboard's page can carry.
if steps["day"].nunique() > 7:
    raise ValueError("Pick one day, or up to 7 with From the first day. The benches' chart draws each day and step.")
return steps
"""


def lunchtime() -> dict:
    """Sun Steps at lunchtime, its widgets as the package has them, for a day or up to a week."""
    node = packaged(SHADE, "sun-steps", period="March equinox", start="11:00", length=3)
    assert node["content"].count("return sun_steps(") == 1
    node["content"] = node["content"].replace("return sun_steps(", "steps = sun_steps(") + LIMIT
    return node


# ---------------------------------------------------------------------------
# Loading: the only nodes that know the city
# ---------------------------------------------------------------------------

PARK = f"""\
import geopandas as gpd

# The place: one park of an OpenStreetMap extract, by its name.
parks = gpd.read_file("{EXTRACT}", layer="multipolygons", where="leisure = 'park'")
park = parks.loc[parks["name"] == "City Hall Park", ["name", "geometry"]].copy()

# The clock that its hours are counted on. Sun Steps reads it.
park["time_zone"] = "America/New_York"
return park
"""

STREETS = f"""\
import geopandas as gpd

# The named streets of an OpenStreetMap extract that lie on the ground, in its own words: no bridge and no tunnel.
lines = gpd.read_file("{EXTRACT}", layer="lines")
kinds = ["primary", "secondary", "tertiary", "residential", "unclassified", "living_street", "pedestrian"]
off_the_ground = lines["other_tags"].fillna("").str.contains('"(?:bridge|tunnel)"=>')
streets = lines[lines["highway"].isin(kinds) & lines["name"].notna() & ~off_the_ground]
return streets.rename(columns={{"name": "street"}})[["street", "geometry"]]
"""

BENCHES = f"""\
import geopandas as gpd

# The benches of an OpenStreetMap extract, each by its number there.
points = gpd.read_file("{EXTRACT}", layer="points")
benches = points[points["other_tags"].fillna("").str.contains('"amenity"=>"bench"')]
return benches.rename(columns={{"osm_id": "bench"}})[["bench", "geometry"]]
"""

# ---------------------------------------------------------------------------
# What is around the place
# ---------------------------------------------------------------------------

AROUND = """\
# The ground within some meters of the place, which is in it too: what a map shows, or what is kept of
# the streets and the buildings.
zone = input_0.estimate_utm_crs()
around = input_0.to_crs(zone).buffer([!! reach !!]).to_crs(input_0.crs)
return around.to_frame("geometry").assign(around="the place")
"""


def reach(meters: int) -> list:
    return [{"name": "reach", "type": "number", "label": "Meters around the place", "default": meters, "options": {"min": 1, "max": 1000, "step": 1, "units": "m"}}]


NEARBY = """\
# The buildings that reach into the area, each with all its pieces.
buildings, area = input_0, input_1
reaches = buildings.intersects(area.to_crs(buildings.crs).union_all())
nearby = buildings[buildings["building_id"].isin(buildings.loc[reaches, "building_id"])].copy()

# So that a map raises them to their heights.
nearby.metadata = {"layerType": "buildings"}
return nearby
"""

NEARBY_STREETS = """\
# The streets in the area, cut at its edge: a row for each, with all its lines. One that has under 40 m
# there only ends in it.
streets, area = input_0, input_1.to_crs(input_0.crs)
nearby = streets.clip(area).dissolve("street", as_index=False)
return nearby[nearby.to_crs(nearby.estimate_utm_crs()).length >= 40]
"""

PARK_BENCHES = """\
# The benches that stand in the place.
benches, place = input_0, input_1.to_crs(input_0.crs)
return benches[benches.within(place.union_all())]
"""

# ---------------------------------------------------------------------------
# The charts
# ---------------------------------------------------------------------------

VEGA = "https://vega.github.io/schema/vega-lite/v6.json"
#: The day and the hours in words, from the rows, which hold those of the steps
#: that count. The date and the hours are left out where the days differ in them.
WHEN = [
    {"joinaggregate": [{"op": "distinct", "field": "day", "as": "dates"}, {"op": "distinct", "field": "counted_from", "as": "starts"}]},
    {"calculate": "datum.period + (datum.day && datum.dates == 1 ? ' (' + timeFormat(toDate(datum.day + 'T12:00'), '%B %-d, %Y') + ')' : '')", "as": "on"},
    {"calculate": "datum.counted_from && datum.starts == 1 ? datum.counted_from + ' to ' + datum.counted_to : ''", "as": "from"},
]
TITLE, UNDER_IT = {"fontSize": 13, "fontWeight": 600}, {"fontSize": 11, "color": "#4b5563"}


def said(field: str, before: list, look: dict, line: int, **data) -> dict:
    """The text that the rows hold in *field*, the same in each, *line* lines
    above the plot: a title that follows the day. It is cut at the plot's own
    width, since a chart that fits its node gives way to a longer one until
    nothing of it is left."""
    return {
        **data,
        "transform": [*before, {"aggregate": [{"op": "count", "as": "rows"}], "groupby": [field]}],
        "mark": {"type": "text", "align": "left", "baseline": "bottom", "clip": False, "limit": {"expr": "width"}, **look},
        "encoding": {"text": {"field": field, "type": "nominal"}, "x": {"value": 0}, "y": {"value": 8 - 16 * line}},
    }


def titled(title: str, under: tuple = (), **data) -> list:
    """The lines above a chart: its title, the day, the hours, and what else is *under* them."""
    lines = [("title", [{"calculate": f"'{title}'", "as": "title"}], TITLE, {}), ("on", WHEN, UNDER_IT, data), ("from", WHEN, UNDER_IT, data),
             *((field, before, UNDER_IT, {}) for field, before in under)]
    return [said(field, before, look, len(lines) - at, **more) for at, (field, before, look, more) in enumerate(lines)]


def picks(field: str) -> list:
    """A click picks the marks that share *field*, and sends it to the linked views."""
    return [{"name": "pick", "select": {"type": "point", "fields": [field]}}]


def lit(value, other) -> dict:
    """*value* for what is clicked, or lit from another view."""
    return {"condition": [{"param": "pick", "empty": False, "value": value}, {"test": "datum.interacted === '1'", "value": value}], "value": other}


OUTLINED = {"stroke": lit(LIT, None), "strokeWidth": lit(2, 0)}
ROWS_AXIS = {"labelLimit": 150, "ticks": False, "domain": False}

STREETS_CHART = {
    "$schema": VEGA,
    "transform": [
        {"window": [{"op": "row_number", "as": "place"}], "sort": [{"field": "sun_minutes", "order": "descending"}]},
        {"filter": "datum.place <= 12"},
    ],
    "layer": [
        {
            "params": picks("street"),
            "transform": [{"fold": ["sun_minutes", "shade_minutes"], "as": ["part", "part_minutes"]}],
            "mark": {"type": "bar", "cursor": "pointer"},
            "encoding": {
                "x": {"field": "part_minutes", "type": "quantitative", "title": "Minutes, on average along the street"},
                "y": {"field": "street", "type": "nominal", "sort": {"field": "place", "op": "min"}, "title": None, "axis": ROWS_AXIS},
                "color": {"field": "part", "type": "nominal", "title": None, "scale": {"domain": ["sun_minutes", "shade_minutes"], "range": [SUN, SHADED]},
                          "legend": {"orient": "bottom", "labelExpr": "datum.value == 'sun_minutes' ? 'in the sun' : 'in shade'"}},
                "order": {"field": "part", "sort": "descending"},
                **OUTLINED,
                "tooltip": [{"field": "street", "title": "Street"}, {"field": "sun_minutes", "type": "quantitative", "title": "Minutes in the sun", "format": ".0f"},
                            {"field": "shade_minutes", "type": "quantitative", "title": "Minutes in shade", "format": ".0f"}],
            },
        },
        *titled("The sunniest streets"),
    ],
    "config": {"view": {"stroke": None}},
}

BENCHES_CHART = {
    "$schema": VEGA,
    "transform": [
        {"calculate": "utchours(datum.time) * 60 + utcminutes(datum.time) + utcseconds(datum.time) / 60 - datum.minutes / 2", "as": "since_midnight"},
        {"calculate": "datetime(2000, 0, 1, 0, datum.since_midnight)", "as": "begins"},
        {"calculate": "datetime(2000, 0, 1, 0, datum.since_midnight + datum.minutes)", "as": "ends"},
        {"joinaggregate": [{"op": "sum", "field": "sun_minutes", "as": "sun"}, {"op": "sum", "field": "minutes", "as": "counted"}], "groupby": ["bench"]},
    ],
    "layer": [
        {
            "params": picks("bench"),
            "transform": [
                {"aggregate": [{"op": "mean", "field": "shade_share", "as": "share"}], "groupby": ["bench", "begins", "ends", "sun", "interacted"]},
                {"filter": "isValid(datum.share)"},
            ],
            "mark": {"type": "rect", "cursor": "pointer"},
            "encoding": {
                "x": {"field": "begins", "type": "temporal", "title": None, "axis": {"format": "%-I %p", "tickMinStep": 3600000, "grid": False}},
                "x2": {"field": "ends"},
                "y": {"field": "bench", "type": "nominal", "sort": {"field": "sun", "op": "max", "order": "descending"}, "axis": None},
                "color": {"field": "share", "type": "quantitative", "title": None, "scale": {"domain": [0, 1], "range": [SUN, SHADED], "interpolate": "rgb"},
                          "legend": {"orient": "bottom", "gradientLength": 160, "values": [0, 1], "labelExpr": "datum.value ? 'in shade' : 'in the sun'"}},
                **OUTLINED,
                "tooltip": [{"field": "bench", "title": "Bench"}, {"field": "begins", "type": "temporal", "title": "From", "format": "%-I:%M %p"},
                            {"field": "ends", "type": "temporal", "title": "To", "format": "%-I:%M %p"},
                            {"field": "share", "type": "quantitative", "title": "Share in shade", "format": ".0%"}],
            },
        },
        *titled("Each bench, the sunniest at the top", under=[("found", [
            {"aggregate": [{"op": "count", "as": "steps"}], "groupby": ["bench", "sun", "counted"]},
            {"calculate": "datum.sun >= datum.counted ? 1 : 0", "as": "always"},
            {"calculate": "datum.sun >= datum.counted / 2 ? 1 : 0", "as": "half"},
            {"aggregate": [{"op": "count", "as": "benches"}, {"op": "sum", "field": "always", "as": "always"}, {"op": "sum", "field": "half", "as": "half"}]},
            {"calculate": "'In the sun all the time: ' + datum.always + ' of ' + datum.benches + '. At least half of it: ' + datum.half + '.'", "as": "found"},
        ])]),
    ],
    "config": {"view": {"stroke": None}},
}

CASTERS_CHART = {
    "$schema": VEGA,
    "transform": [
        {"filter": "datum.rank <= 10"},
        {"calculate": "datum.name || 'Building ' + datum.building_id", "as": "building"},
    ],
    "layer": [
        {
            "params": picks("building_id"),
            "mark": {"type": "bar", "cursor": "pointer"},
            "encoding": {
                "x": {"field": "shade_minutes", "type": "quantitative", "title": "Minutes of shade on the park, and its part of it all"},
                "y": {"field": "building", "type": "nominal", "sort": {"field": "rank", "op": "min"}, "title": None, "axis": ROWS_AXIS},
                "color": {"value": SHADED},
                **OUTLINED,
                "tooltip": [{"field": "building", "title": "Building"}, {"field": "shade_minutes", "type": "quantitative", "title": "Minutes of shade", "format": ".1f"},
                            {"field": "share", "type": "quantitative", "title": "Of all the shade there", "format": ".0%"},
                            {"field": "shade_area", "type": "quantitative", "title": "Ground in its shade, on average (m²)", "format": ",.0f"}],
            },
        },
        {
            "mark": {"type": "text", "align": "left", "dx": 4, "fontSize": 11, "color": "#4b5563"},
            "encoding": {
                "x": {"field": "shade_minutes", "type": "quantitative"},
                "y": {"field": "building", "type": "nominal", "sort": {"field": "rank", "op": "min"}},
                "text": {"field": "share", "type": "quantitative", "format": ".0%"},
            },
        },
        *titled("Who shades the park most", data={"name": "[!! input_1 !!]"}),
    ],
    "config": {"view": {"stroke": None}},
}

# ---------------------------------------------------------------------------
# The maps. Each loads the area around the place first, as the ground, since
# Autark cuts every later layer to the first one's outline. What was measured
# goes by the name its node gives it, `shade` or `casters`: by its input's name,
# `input_1`, it would be loaded before the area.
# ---------------------------------------------------------------------------

#: A legend's title is a fixed text, so it names the node that says when.
WHEN_SET = "When: see Day and hours"
AREA = {"dataRef": "[!! input_0 !!]", "color": GROUND, "stroke": False, "title": "Ground"}
MEASURE = {"dataRef": "shade"}
SHARE = {"getFnv": "shade_share", "colorMapInterpolator": SCALE, "colorMapRange": [0, 1], "legend": True}


def flat(circle: int) -> dict:
    """The buildings as their footprints, so that none hides the ground."""
    return {"dataRef": f"[!! input_{circle} !!]", "layerType": "polygons", "color": STANDS, "stroke": False, "title": "Buildings"}


def park(circle: int) -> dict:
    return {"dataRef": f"[!! input_{circle} !!]", "color": GREEN, "stroke": False, "title": "Park"}


GROUND_MAP = {"map": {"layerRefs": [
    AREA, flat(2),
    {**MEASURE, "getFnv": "shade_minutes", "colorMapInterpolator": SCALE, "legend": True, "title": f"Minutes in shade. {WHEN_SET}"},
]}}
STREETS_MAP = {"map": {"layerRefs": [
    AREA, park(3), flat(2),
    {**MEASURE, **SHARE, "width": 9, "isPick": True, "selectFields": ["street"], "title": f"Share of the time in shade. {WHEN_SET}"},
]}}
BENCHES_MAP = {"map": {"layerRefs": [
    AREA, park(3), flat(2),
    {**MEASURE, **SHARE, "pointSize": 4, "isPick": True, "selectFields": ["bench"], "title": f"Share of the time in shade. {WHEN_SET}"},
]}}
#: A map lifts its camera by its tallest building before it tilts, which leaves one in 3D small on its canvas. So these two
#: write how near they open. The second looks south over the park: the buildings that shade it stand behind it, clear of the legend.
WALLS_MAP = {"map": {"camera": {"pitch": 45, "zoom": 16.42}, "layerRefs": [
    AREA, park(2),
    {**MEASURE, **SHARE, "title": f"Share of the time in shade. {WHEN_SET}"},
]}}
CASTERS_MAP = {"map": {"camera": {"pitch": 64, "bearing": 180, "zoom": 16.3}, "layerRefs": [
    AREA, park(3), flat(2),
    {"dataRef": "casters", "getFnv": "shade_minutes", "colorMapInterpolator": "interpolateBlues", "legend": True, "isPick": True, "selectFields": ["building_id"],
     "title": f"Minutes of shade on the park. {WHEN_SET}"},
]}}

# ---------------------------------------------------------------------------
# The notes
# ---------------------------------------------------------------------------

QUESTION = """\
Five kinds of place, one day and the same hours. In every view yellow is sun and blue is shade.

1. **A park:** its open ground, in small squares
2. **Streets:** along each one around the park
3. **A few spots:** the park's benches, step by step
4. **Buildings:** their walls and roofs
5. **Who causes it:** the buildings that shade the park

**Day and hours** sets lunchtime for all five. A change is measured in your own browser, on its graphics card: with no WebGPU, the charts keep what was saved and the maps do not draw.
"""
CASES = {
    "case-park": ("1. A park", """\
Connect the **buildings** to the top circle of **Measure Shade**, the **day and hours** to the middle one, and the **park** to the bottom one.

**Measure on** is `cells`: its open ground, in squares of 2 m. A map colors them.
"""),
    "case-streets": ("2. Streets", """\
The same node, with **streets** on the bottom circle and **Measure on** at `along`.

Each street comes back with its minutes, for a map and a chart.
"""),
    "case-benches": ("3. A few spots", """\
The same node, with points on the bottom circle and **Measure on** at `points`.

**A result for each** `time` gives a row for each bench and step, for a chart. Such rows have no shape, so the map takes those of a second node, at `period`.
"""),
    "case-buildings": ("4. Buildings", """\
The same node, with **buildings** on the bottom circle too and **Measure on** at `surfaces`.

It measures every building it is given, so it gets those around the park alone.
"""),
    "case-casters": ("5. Who causes it", """\
**Shade Casters** takes the same three as case 1, and gives a row for each building that shades the park, the one that does most first.
"""),
}

# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

#: A chart or a map in 3D, and a map from above, whose ground is about as wide as it is high.
VIEW, FLAT = {"width": 560, "height": 440}, {"width": 500, "height": 440}
#: id, title, goal, what it is, and its size on the canvas where it is not the default. A note opens each case, and the nodes
#: up to the next note are the case's.
NODES = [
    ("the-question", "Where is it sunny at lunchtime?", "Say what the dataflow shows.", own(NOTE, QUESTION), {"width": 480, "height": 420}),
    ("city-buildings", "Buildings", "Load the buildings within about 900 m of the park, each with its height.",
     packaged(OPENSTREETMAP, "openstreetmap-buildings", extract=EXTRACT, bounds=BOUNDS), {}),
    ("the-park", "The park", "Load the park, with the clock its hours are counted on.", own(LOADING, PARK), {}),
    ("day-and-hours", "Day and hours", "List where the sun stands over the park, step by step, from 11 AM to 2 PM.",
     lunchtime(), {"height": 520}),
    ("around-the-park", "Around the park", "Take the park and the ground within 100 m of it, which the maps show.", own(PYTHON, AROUND, reach(100)), {}),
    ("nearby-buildings", "Buildings around the park", "Keep the buildings in that area.", own(PYTHON, NEARBY), {}),

    ("case-park", None, "Say how case 1 is connected.", None, {}),
    ("ground-shade", "Shade on the ground", "Measure for how long each 2 m square of the park's open ground is in shade.",
     packaged(SHADE, "measure-shade", spacing=2), {}),
    ("ground-map", "1. The park, square by square", "Draw the minutes in shade on the park's ground.", own(AUTARK, GROUND_MAP), FLAT),

    ("case-streets", None, "Say how case 2 is connected.", None, {}),
    ("city-streets", "Streets", "Load the named streets that lie on the ground.", own(LOADING, STREETS), {}),
    ("nearby-streets", "Streets around the park", "Keep the streets in that area, a row for each.", own(PYTHON, NEARBY_STREETS), {}),
    ("street-shade", "Shade along the streets", "Measure for how long each street is in the sun, on average along it.",
     packaged(SHADE, "measure-shade", measure_on="along", measures=["shade_minutes", "sun_minutes", "shade_share"]), {}),
    ("streets-map", "2. Streets on the map", "Draw each street by its share of the time in shade.", own(AUTARK, STREETS_MAP), FLAT),
    ("streets-chart", "2. The sunniest streets", "Rank the streets by their minutes in the sun.", own(VEGA_LITE, STREETS_CHART), VIEW),

    ("case-benches", None, "Say how case 3 is connected.", None, {}),
    ("city-benches", "Benches", "Load the benches.", own(LOADING, BENCHES), {}),
    ("park-benches", "Benches in the park", "Keep the benches that stand in the park.", own(PYTHON, PARK_BENCHES), {}),
    ("bench-steps", "Shade on the benches, step by step", "Find whether each bench is in the sun or in shade at each step.",
     packaged(SHADE, "measure-shade", measure_on="points", by="time", measures=["sun_minutes", "shade_share"]), {}),
    ("bench-shade", "Shade on the benches", "Measure for how long each bench is in shade.",
     packaged(SHADE, "measure-shade", measure_on="points"), {}),
    ("benches-chart", "3. Benches through the hours", "Show when each bench is in the sun and when in shade.", own(VEGA_LITE, BENCHES_CHART), VIEW),
    ("benches-map", "3. Benches on the map", "Draw each bench by its share of the time in shade.", own(AUTARK, BENCHES_MAP), FLAT),

    ("case-buildings", None, "Say how case 4 is connected.", None, {}),
    ("building-shade", "Shade on walls and roofs", "Measure for how long the walls and the roof of each building are in shade.",
     packaged(SHADE, "measure-shade", measure_on="surfaces"), {}),
    ("buildings-map", "4. Walls and roofs in 3D", "Draw each building by the share of the time its walls and roof are in shade.", own(AUTARK, WALLS_MAP), VIEW),

    ("case-casters", None, "Say how case 5 is connected.", None, {}),
    ("park-casters", "Who shades the park", "Find the buildings that shade the park's open ground, and how much each.",
     packaged(SHADE, "shade-casters"), {}),
    ("casters-chart", "5. The buildings that shade it most", "Rank the buildings by the shade they cast on the park.", own(VEGA_LITE, CASTERS_CHART), VIEW),
    ("far-around-the-park", "Far around the park", "Take the park and the ground as far as the buildings are loaded, from where they can shade it.",
     own(PYTHON, AROUND, reach(900)), {}),
    ("casters-map", "5. Those buildings on the map", "Draw the buildings that shade the park, behind it as one looks south.", own(AUTARK, CASTERS_MAP), VIEW),
]
MEASURED = [("ground-shade", "the-park"), ("street-shade", "nearby-streets"), ("bench-steps", "park-benches"), ("bench-shade", "park-benches"),
            ("building-shade", "nearby-buildings"), ("park-casters", "the-park")]
#: From, to, in the order of each node's circles from the top.
EDGES = [
    ("the-park", "day-and-hours"), ("the-park", "around-the-park"),
    ("city-buildings", "nearby-buildings"), ("around-the-park", "nearby-buildings"),
    ("city-streets", "nearby-streets"), ("around-the-park", "nearby-streets"),
    ("city-benches", "park-benches"), ("the-park", "park-benches"),
    *((source, node) for node, place in MEASURED for source in ("city-buildings", "day-and-hours", place)),
    *((source, "ground-map") for source in ("around-the-park", "ground-shade", "nearby-buildings")),
    *((source, "streets-map") for source in ("around-the-park", "street-shade", "nearby-buildings", "the-park")),
    ("street-shade", "streets-chart"),
    ("bench-steps", "benches-chart"),
    *((source, "benches-map") for source in ("around-the-park", "bench-shade", "nearby-buildings", "the-park")),
    *((source, "buildings-map") for source in ("around-the-park", "building-shade", "the-park")),
    ("park-casters", "casters-chart"), ("day-and-hours", "casters-chart"),
    ("the-park", "far-around-the-park"),
    *((source, "casters-map") for source in ("far-around-the-park", "park-casters", "city-buildings", "the-park")),
]
#: The views that light each other.
LINKED = [("streets-chart", "streets-map"), ("benches-chart", "benches-map"), ("casters-chart", "casters-map")]
#: The dashboard: where each pinned node stands, x, y, width and height.
LAYOUT = {
    "the-question": (0, 0, 560, 470), "day-and-hours": (570, 0, 430, 470), "ground-map": (1010, 0, 530, 470), "buildings-map": (1550, 0, 600, 470),
    "streets-chart": (0, 480, 530, 470), "streets-map": (540, 480, 530, 470), "benches-chart": (1080, 480, 530, 470), "benches-map": (1620, 480, 530, 470),
    "casters-chart": (0, 960, 930, 470), "casters-map": (940, 960, 1210, 470),
}


def build() -> dict:
    nodes = []
    for node_id, title, goal, made, size in NODES:
        if made is None:
            title, note = CASES[node_id]
            made, size = own(NOTE, note), {"width": 420, "height": 260}
        ports = {} if made["type"] == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}
        pinned = {}
        if node_id in LAYOUT:
            left, top, wide, high = LAYOUT[node_id]
            pinned = {"dashboardPinned": True, "dashboardX": left, "dashboardY": top, "dashboardWidth": wide, "dashboardHeight": high}
        nodes.append({"id": node_id, "type": made["type"], "x": 0, "y": 0, **size, "content": made["content"], **ports,
                      "goal": goal, "metadata": made["metadata"], "title": title, **pinned})
    edges, circles = [], {}
    for source, target in EDGES:
        at = circles[target] = circles.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out",
                      "target": target, "targetHandle": circle})
    for source, target in LINKED:
        edges.append({"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source,
                      "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"})
    flow = {"dataflow": {
        "categories": {"city": ["New York"], "topic": ["Heat and climate", "Mobility and streets"], "complexity": ["Intermediate"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "Where is it sunny at lunchtime? The nodes of the Shade package measure sun and shade at five kinds of place around City Hall Park "
            "in Lower Manhattan, from the same buildings and the same hours: the park's open ground, the streets around it, its benches, the "
            "walls and roofs of the buildings beside it, and the buildings that shade it. Sun Steps sets the day and the hours once, for all "
            "five. Its settings and every view are pinned to the dashboard."
        ),
        "task": "Show where it is sunny at lunchtime in and around a park, and which buildings shade it.",
        "timestamp": 0,
        "provenance_id": "lunchtime-sun",
        "packages": [f"{OPENSTREETMAP}@1", f"{SHADE}@1"],
        "datasets": [],
    }}
    places, report = tidy_layout(flow["dataflow"], _template_index())
    assert not report["overlaps"], report
    for node in nodes:
        node["x"], node["y"] = places[node["id"]]
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 54.")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    out = parser.parse_args().out
    out.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
