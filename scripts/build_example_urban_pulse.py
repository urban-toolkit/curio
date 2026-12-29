#!/usr/bin/env python3
"""Write example 48, Urban Pulse on the photos of two cities: which place in
San Francisco keeps the rhythm of Rockefeller Center?

- Each city is a scenario of eight nodes. Its two Data Loading nodes read one
  dataset, a bundle of its photos, its area and its known places, and nothing
  after them names a city: the code and the settings of the other six are the
  same in both boxes (``test_urban_pulse_example.py`` holds that).
- Activity Grids, Find Pulses and Similar Pulses are the package's own nodes,
  their code and widgets read from ``packages/curio.activity-pulses@1``.
- A Map Editor keeps the regions, the one around the place asked about and any
  drawn on the map, and Similar Pulses takes the pulses inside them as its
  references.
- The charts and the maps are linked: a brush in Ranks shows the beats of its
  pulses, and where they are, with no run.

    python scripts/build_example_urban_pulse.py

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same file. It keeps the layout of the shipped file (``keep_canvas``), which
``scripts/tidy_example_layout.py --write`` made.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "48-urban-pulse-city-rhythms.json"
PACKAGE = REPO / "packages" / "curio.activity-pulses@1"
SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
STAMP = "2026-12-27T00:00:00Z"

#: The colors Curio gives new scenarios, in turn (``SCENARIO_COLORS`` in
#: ``backend/app/projects/scenarios.py``). The charts give them to the areas in
#: the order of Similar's inputs, so a chart and a map agree, and a copy of a
#: scenario takes the next one by itself.
PALETTE = ["#3567c7", "#e86a3c", "#2f8f4a", "#7a4bd1", "#c0392b", "#2e6874", "#996300", "#a3417a"]
#: The two scenarios, in the order of Similar's inputs.
CITIES = {
    "new-york": {"name": "New York", "color": PALETTE[0], "asked": "Rockefeller Center"},
    "san-francisco": {"name": "San Francisco", "color": PALETTE[1], "asked": "None"},
}


def dataset(city: str) -> str:
    return f"data.urban-pulse.{city}-photos"


def places(city: str) -> list[str]:
    """The names in a city's dataset, for the menu of the place asked about."""
    path = REPO / "datasets" / f"{dataset(city)}@1" / "data" / "places.geojson"
    return [place["properties"]["name"] for place in json.loads(path.read_text(encoding="utf-8"))["features"]]


def template(name: str) -> tuple[str, dict]:
    """A node of the package: its code and its widgets."""
    held = next(t for t in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"] if t["id"] == name)
    return (PACKAGE / held["source"]).read_text(encoding="utf-8"), {"widgets": held["widgets"]}


# ---------------------------------------------------------------------------
# The nodes' code
# ---------------------------------------------------------------------------

PHOTOS_CODE = """\
# The photos with their local times, the area they cover, and its known places.
return curio_load_data("{dataset}")
"""

PLACES_CODE = """\
places = curio_load_data("{dataset}", part="places.geojson")

# The place asked about, as a region of 200 m around it. None asks about no place.
asked = places[places["name"] == [!! asked !!]]
around = asked.to_crs(places.estimate_utm_crs()).buffer(200).to_crs(4326)
return {"places": places, "regions": asked.set_geometry(around)}
"""

NAMES_CODE = """\
import geopandas as gpd

# Each pulse takes the name of the known place nearest to it, within 250 m, and
# a place names one pulse, the nearest. The others keep their number.
pulses, places = input_0["pulses"], input_1["places"].dropna(subset=["name"])
metres = pulses.estimate_utm_crs()
near = gpd.sjoin_nearest(pulses.to_crs(metres), places.to_crs(metres), max_distance=250, distance_col="away")
near = near.sort_values("away").drop_duplicates("pulse_id").drop_duplicates("name")
names = near.set_index("pulse_id")["name"].convert_dtypes().astype(str)  # a name can be a number
names = pulses["pulse_id"].map(names).fillna(pulses["pulse"])

return {"pulses": pulses.assign(name=names), "beats": input_0["beats"], "regions": input_1["regions"]}
"""

REGIONS_CODE = """\
return curio_edit_features(input_0, [
], key="name", layer="regions", new_layers=[{"name": "drawn", "geometry": "Polygon", "properties": []}], crs="EPSG:4326")
"""

TIME_CODE = """\
return [!! time !!]
"""

NOW_CODE = """\
from pathlib import Path

import rasterio

# One grid of the activity, for the map: the time chosen, as a share of the
# greatest value at any time of its kind, hour, weekday or month.
grids, time = input_0, input_1
if time not in grids.descriptions:
    raise ValueError(f"The activity has no grid for {time}. Choose another time, or All in Activity Grids.")
alike = [band for band, name in enumerate(grids.descriptions, 1) if name.split()[0] == time.split()[0]]
share = grids.read(grids.descriptions.index(time) + 1) / max(grids.read(band).max() for band in alike)
share[share < 0.01] = 0  # no value, so the streets show there

path = curio_output_file(f"{Path(grids.name).stem}-{time.replace(' ', '-')}.tif")
with rasterio.open(path, "w", **{**grids.profile, "count": 1}) as raster:
    raster.write(share, 1)
    raster.set_band_description(1, time)
return rasterio.open(path)
"""

ROWS_CODE = """\
# A row for each pulse and time step, with what the chart says of the pulse, and
# its ranks, by which a brush in Ranks finds it. The chart draws the kind of time
# chosen, hour, weekday or month, and its filter can ask about any of them.
(pulses, beats), time = input_0, input_1
ranks = [column for column in ("rank", "rank_hour", "rank_weekday", "rank_month") if column in pulses]
about = pulses[["pulse_id", "name", "area", "area_number", "number", *ranks, "is_reference", "reference_id", "reference", "distance", "nearness"]]
rows = beats[beats["resolution"] != "all"].drop(columns="pulse").merge(about, on="pulse_id")
rows["time"] = rows["resolution"] + " " + rows["label"]
rows["of_kind"] = rows["resolution"] == time.split()[0]
rows["chosen"] = rows["time"] == time
return rows
"""

GUIDE = """\
**Which place in San Francisco keeps the rhythm of Rockefeller Center?**

- **Time** sets the hour, weekday or month that the maps and the beats show.
- **Known places** asks about a place. On the canvas, a region drawn in **Regions** asks about any other.
- **Similarity** has the pulses of the other city by how far their rhythm is from the reference's.
- Brush in **Ranks**, or click in **Similarity**, to read the beats of those pulses and find them on the maps.

A pulse is a place that stands out from what lies around it. Its beats say when.
"""

STEPS = {"hour": [f"{hour:02d}" for hour in range(24)], "weekday": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
         "month": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]}
TIMES = [f"{kind} {step}" for kind, steps in STEPS.items() for step in steps]

# ---------------------------------------------------------------------------
# The views
# ---------------------------------------------------------------------------

#: What is picked, brushed or pointed at, on the maps and in the charts alike: apart from the first colors of the palette and from the greens of the activity.
LIT = "#b4008f"

MAP_SPEC = {
    "map": {
        "basemap": {"source": "osmLight"},
        "highlightColor": LIT,
        "layerRefs": [
            {"dataRef": "[!! input_1 !!]", "title": "Photos, share of the greatest: darkest from 0.2 up", "getFnv": "band_1",
             "colorMapInterpolator": "interpolateGreens", "colorMapRange": [0, 0.2],
             "transferFunction": {"mode": "far-zero", "opacityMin": 0.5, "opacityMax": 0.95, "gamma": 0.5}, "legend": True},
            {"dataRef": "regions", "title": "Place asked about", "color": "#333333", "opacity": 0.15, "stroke": "#111111"},
            {"dataRef": "drawn", "title": "Regions drawn", "color": "#333333", "opacity": 0.15, "stroke": "#111111"},
            {"dataRef": "pulses", "title": "Pulses, the 100 m around their cells", "color": "[!! scenario input_0 !!]", "opacity": 0.9, "pointSize": 100,
             "isPick": True, "selectFields": ["pulse_id"]},
        ],
    },
}

#: Whether another view, or this chart, picked a row's pulse.
PICKED = "datum.interacted === '1'"
#: An area's color, by its place among Similar's inputs: with its name in a legend, or without one, where the rows shown can be of one area alone.
AREA = {"field": "area", "type": "nominal", "title": None, "legend": {"orient": "top", "labelLimit": 240}, "sort": {"field": "area_number", "op": "min"}, "scale": {"range": PALETTE}}
AREA_COLOR = {"field": "area_number", "type": "nominal", "legend": None, "scale": {"domain": list(range(1, len(PALETTE) + 1)), "range": PALETTE}}


def lit(*params: str, on, off) -> dict:
    """A mark's look when a param of its chart or a linked view picks it, and when none does."""
    return {"condition": [*({"param": param, "empty": False, "value": on} for param in params), {"test": PICKED, "value": on}], "value": off}


def pane(kind: str, first: bool = False) -> dict:
    """The pulses by their rank over one kind of time and over all. A rank over one is at most the root of 3, and over all four, that of 12,
    so each axis leaves room for a picked point, which is larger, at its end: one past the pane's edge would move the panes beside it."""
    return {
        "name": f"by_{kind}", "width": 190, "height": 190,
        "mark": {"type": "point", "filled": True, "cursor": "pointer"},
        "encoding": {
            "x": {"field": f"rank_{kind}", "type": "quantitative", "title": f"Rank by {kind}", "scale": {"domain": [0, 1.85]}, "axis": {"grid": False, "tickCount": 4}},
            "y": {"field": "rank", "type": "quantitative", "title": "Rank over all" if first else None, "scale": {"domain": [0, 3.7]}, "axis": {"grid": False, "tickCount": 4, "labels": first}},
            "color": AREA,
            "opacity": lit("brush", "pick", on=1, off=0.45),
            "size": lit("pick", on=140, off=45),
            "stroke": lit("pick", on=LIT, off=None),
            "tooltip": [{"field": "name", "title": "Pulse"}, {"field": "area", "title": "Area"}, {"field": "rank", "title": "Rank over all", "format": ".2f"},
                        {"field": f"rank_{kind}", "title": f"Rank by {kind}", "format": ".2f"}],
        },
    }


PANES = ["by_hour", "by_weekday", "by_month"]
RANKS_SPEC = {
    "$schema": SCHEMA,
    "description": "Each pulse by its rank over the hours, the weekdays and the months, beside its rank over all. A brush in one pane lights the same pulses in the others.",
    "params": [
        {"name": "brush", "select": {"type": "interval"}, "views": PANES},
        {"name": "pick", "select": {"type": "point", "fields": ["pulse_id"]}, "views": PANES},
    ],
    "hconcat": [pane("hour", first=True), pane("weekday"), pane("month")],
}

#: The nearest pulses named over a row: five over one reference, or over the one row that more than four share, as those of a region drawn over half a city do.
NAMED = "datum.references === 2 ? 3 : datum.references === 3 || datum.references === 4 ? 1 : 5"
SIMILARITY_SPEC = {
    "$schema": SCHEMA,
    "description": "A row for each reference, with every pulse it is the nearest reference of at the distance between their beats. More than four references share one row.",
    "view": {"stroke": None},
    "transform": [
        {"calculate": "datum.is_reference ? 1 : 0", "as": "asked"},
        {"joinaggregate": [{"op": "sum", "field": "asked", "as": "references"}]},
        {"calculate": "datum.references > 4 ? 'every reference' : datum.reference_id", "as": "row"},
        {"calculate": NAMED, "as": "named"},
    ],
    "encoding": {
        "x": {"field": "distance", "type": "quantitative", "title": "Distance between the beats (0: the same rhythm)", "scale": {"domainMin": 0},
              "axis": {"grid": False, "tickMinStep": 1, "format": "d"}},
        "y": {"field": "row", "type": "nominal", "axis": None, "scale": {"type": "band"}, "bandPosition": 0.85},
    },
    "layer": [
        {
            "params": [{"name": "pick", "select": {"type": "point", "fields": ["pulse_id"]}}],
            "mark": {"type": "point", "filled": True, "cursor": "pointer"},
            "encoding": {
                "color": AREA_COLOR,
                "opacity": lit("pick", on=1, off=0.6),
                "size": lit("pick", on=160, off=70),
                "stroke": lit("pick", on=LIT, off=None),
                "tooltip": [{"field": "name", "title": "Pulse"}, {"field": "area", "title": "Area"}, {"field": "distance", "title": "Distance", "format": ".2f"},
                            {"field": "reference", "title": "From"}, {"field": "nearness", "title": "Its place in the order"}],
            },
        },
        {
            "transform": [{"filter": "datum.is_reference"}, {"window": [{"op": "row_number", "as": "place"}], "groupby": ["row"]}, {"filter": "datum.place === 1"},
                          {"calculate": "datum.references > 4 ? datum.references + ' references' : datum.name", "as": "says"}],
            "mark": {"type": "text", "align": "left", "dx": -5, "dy": -16, "fontSize": 12, "fontWeight": 600},
            "encoding": {"text": {"field": "says"}},
        },
        {
            "transform": [{"filter": "datum.nearness"}, {"window": [{"op": "row_number", "as": "place"}], "sort": [{"field": "distance"}], "groupby": ["row"]},
                          {"filter": "datum.place <= datum.named"},
                          {"calculate": "datum.name + ', ' + format(datum.distance, '.2f') + (datum.references > 4 ? ' from ' + datum.reference : '')", "as": "says"}],
            "mark": {"type": "text", "align": "left", "dx": -5, "dy": {"expr": "-15 * (datum.named - datum.place) - 16"}, "fontSize": 12},
            "encoding": {"text": {"field": "says"}},
        },
        {
            "transform": [
                {"calculate": "datum.nearness ? 1 : 0", "as": "matched"},
                {"aggregate": [{"op": "sum", "field": "asked", "as": "asked"}, {"op": "sum", "field": "matched", "as": "matched"}], "groupby": ["area", "area_number"]},
                {"window": [{"op": "row_number", "as": "line"}], "sort": [{"field": "area_number"}]},
                {"calculate": "datum.area + ': ' + (datum.asked ? datum.asked + (datum.asked > 1 ? ' references' : ' reference') : datum.matched ? '' : 'no reference')"
                              " + (datum.asked && datum.matched ? ', ' : '') + (datum.matched ? datum.matched + ' pulses compared' : '')", "as": "says"},
            ],
            "mark": {"type": "text", "align": "right", "baseline": "top", "dy": {"expr": "16 * (datum.line - 1)"}, "fontSize": 12, "fontWeight": 600},
            "encoding": {"x": {"value": "width"}, "y": {"value": 0}, "text": {"field": "says"}, "color": AREA_COLOR},
        },
        {
            "transform": [{"aggregate": [{"op": "max", "field": "references", "as": "references"}]}, {"filter": "!datum.references"}],
            "mark": {"type": "text", "align": "left", "baseline": "top", "color": "#666666", "fontSize": 12, "text": "Ask about a known place, or draw a region around a pulse."},
            "encoding": {"x": {"value": 0}, "y": {"value": 0}},
        },
    ],
}

#: The rows that Beats draws, of the kind of time chosen: of the pulses picked in a linked view, else of those its menu says, and of them those whose beats
#: at the chosen times, of any kind, are as asked.
SHOWN = ("datum.of_kind && (datum.any_picked ? datum.picked : !datum.any_asked || show === 'The strongest' ? datum.number < 5"
         " : show === 'The references' ? datum.is_reference : datum.near <= 5) && datum.met === datum.of ? 1 : 0")
SAME_KIND = {"field": "label", "type": "ordinal", "sort": {"field": "step", "op": "min"}, "scale": {"type": "band"}}
BEAT = {
    "field": "beat", "type": "nominal", "title": None, "legend": {"orient": "top", "symbolStrokeColor": "#8a938a", "symbolSize": 110},
    "scale": {"domain": ["Significant maximum", "Maximum", "No maximum"], "range": ["#1b6e36", "#c7e9c0", "#ffffff"]},
}
BEATS_WIDTH, ROW, STRIP = 640, 62, 52
BEATS_SPEC = {
    "$schema": SCHEMA,
    "description": "The beats of some pulses: how much goes on around each at each hour, weekday or month, over a circle that says whether the pulse is a maximum then.",
    "params": [
        {"name": "show", "value": "[!! show !!]"}, {"name": "order", "value": "[!! order !!]"}, {"name": "values", "value": "[!! values !!]"},
        {"name": "times", "value": "[!! times !!]"}, {"name": "there", "value": "[!! there !!]"},
    ],
    "transform": [
        {"calculate": f"{PICKED} ? 1 : 0", "as": "picked"},
        {"calculate": "datum.is_reference ? 0 : datum.nearness || 1e6", "as": "near"},
        {"calculate": "indexof(times, datum.time) >= 0 ? 1 : 0", "as": "filtered"},
        {"calculate": "datum.filtered && (there === 'Significant there' ? datum.significant : there === 'A maximum there' ? datum.maximum : !datum.maximum) ? 1 : 0", "as": "meets"},
        {"joinaggregate": [{"op": "max", "field": "picked", "as": "any_picked"}, {"op": "min", "field": "near", "as": "nearest"}, {"op": "distinct", "field": "pulse_id", "as": "pulses"}]},
        {"calculate": "datum.nearest === 0", "as": "any_asked"},
        {"joinaggregate": [{"op": "sum", "field": "filtered", "as": "of"}, {"op": "sum", "field": "meets", "as": "met"}], "groupby": ["pulse_id"]},
        {"calculate": "datum.is_reference ? datum.rank : 0", "as": "own_rank"},
        {"joinaggregate": [{"op": "max", "field": "own_rank", "as": "asker_rank"}], "groupby": ["reference_id"]},
        {"calculate": SHOWN, "as": "shown"},
    ],
    "vconcat": [
        {
            "width": BEATS_WIDTH, "height": 34, "view": {"stroke": None},
            "layer": [
                {
                    "transform": [
                        {"calculate": "datum.shown && datum.step === 0 ? 1 : 0", "as": "one"},
                        {"aggregate": [{"op": "sum", "field": "one", "as": "shown"}, {"op": "max", "field": "pulses", "as": "pulses"}, {"op": "max", "field": "any_picked", "as": "any_picked"},
                                       {"op": "max", "field": "of_kind", "as": "any_of_kind"}]},
                        {"calculate": "(datum.any_picked ? 'Picked: ' : 'Shown: ') + datum.shown + ' of ' + datum.pulses + ' pulses'"
                                      " + (datum.shown ? '' : datum.any_of_kind ? '. None is as the menus ask.' : '. None has beats of this kind of time.')", "as": "says"},
                    ],
                    "mark": {"type": "text", "align": "left", "baseline": "top", "color": "#666666", "fontSize": 12},
                    "encoding": {"x": {"value": 0}, "y": {"value": 0}, "text": {"field": "says"}},
                },
                {
                    "transform": [
                        {"filter": "datum.chosen"}, {"aggregate": [{"op": "max", "field": "events", "as": "events"}], "groupby": ["area", "area_number", "time"]},
                        {"window": [{"op": "row_number", "as": "line"}], "sort": [{"field": "area_number"}]},
                        {"calculate": "datum.area + ', ' + datum.time + ': ' + format(datum.events, ',') + ' photos'", "as": "says"},
                    ],
                    "mark": {"type": "text", "align": "right", "baseline": "top", "fontSize": 12, "fontWeight": 600},
                    "encoding": {"x": {"value": BEATS_WIDTH}, "y": {"field": "line", "type": "quantitative", "axis": None, "scale": {"domain": [1, 2], "range": [0, 16]}},
                                 "text": {"field": "says"}, "color": AREA_COLOR},
                },
            ],
        },
        {
            "transform": [
                {"filter": "datum.shown"},
                {"calculate": "order === 'By similarity' && datum.any_asked", "as": "by_reference"},
                {"calculate": "datum.by_reference ? -datum.asker_rank : 0", "as": "group"},
                {"calculate": "datum.by_reference && datum.reference_id || ''", "as": "asker"},
                {"calculate": "datum.by_reference ? datum.near : datum.number", "as": "first"},
                {"window": [{"op": "dense_rank", "as": "place"}],
                 "sort": [{"field": "group"}, {"field": "asker"}, {"field": "first"}, {"field": "area_number"}, {"field": "pulse_id"}]},
                {"joinaggregate": [{"op": "max", "field": "activity", "as": "greatest"}]},
                {"calculate": "values === 'Photos' ? datum.activity / datum.greatest : datum.share", "as": "high"},
                {"calculate": "datum.significant ? 'Significant maximum' : datum.maximum ? 'Maximum' : 'No maximum'", "as": "beat"},
            ],
            "facet": {"row": {"field": "pulse_id", "type": "nominal", "sort": {"field": "place", "op": "min"}, "header": None}},
            "spacing": 26,
            "spec": {
                "width": BEATS_WIDTH, "height": ROW, "view": {"stroke": None},
                "encoding": {"x": {**SAME_KIND, "title": "Local time", "axis": {"orient": "top", "offset": 16, "labelAngle": 0, "ticks": False, "domain": False}}},
                "layer": [
                    {"transform": [{"filter": "datum.chosen"}], "mark": {"type": "rect", "color": "#000000", "opacity": 0.07}, "encoding": {"y": {"value": 0}, "y2": {"value": ROW}}},
                    {"mark": {"type": "area", "opacity": 0.18},
                     "encoding": {"y": {"field": "high", "type": "quantitative", "axis": None, "scale": {"domain": [0, 1], "range": [40, 2]}}, "color": AREA_COLOR}},
                    {"mark": {"type": "line", "strokeWidth": 1.6},
                     "encoding": {"y": {"field": "high", "type": "quantitative"}, "color": AREA_COLOR}},
                    {"mark": {"type": "circle", "size": 105, "opacity": 1, "stroke": "#8a938a", "strokeWidth": 0.8}, "encoding": {"y": {"value": STRIP}, "fill": BEAT}},
                    {"transform": [{"filter": "datum.step === 0"}], "mark": {"type": "text", "align": "left", "baseline": "bottom", "fontSize": 12, "fontWeight": 600},
                     "encoding": {"x": {"value": 0}, "y": {"value": -3}, "text": {"field": "name"}}},
                    {"transform": [{"filter": "datum.step === 0 && datum.nearness"}, {"calculate": "'distance ' + format(datum.distance, '.2f') + ' from ' + datum.reference", "as": "far"}],
                     "mark": {"type": "text", "align": "right", "baseline": "bottom", "fontSize": 11, "color": "#666666"},
                     "encoding": {"x": {"value": BEATS_WIDTH}, "y": {"value": -3}, "text": {"field": "far"}}},
                    {"params": [{"name": "pointed", "select": {"type": "point", "fields": ["pulse_id"], "on": "pointerover", "clear": False}}],
                     "mark": {"type": "rect", "fill": "transparent"},
                     "encoding": {"y": {"value": -16}, "y2": {"value": ROW},
                                  "tooltip": [{"field": "name", "title": "Pulse"}, {"field": "area", "title": "Area"}, {"field": "time", "title": "Local time"},
                                              {"field": "activity", "title": "Photos around it, weighed", "format": ",.0f"}, {"field": "share", "title": "Share of the greatest", "format": ".0%"},
                                              {"field": "beat", "title": "Beat"}, {"field": "rank", "title": "Rank over all", "format": ".2f"}]}},
                ],
            },
        },
    ],
}
#: A widget that stands for a whole value is written without quotes, so a list stays one.
ALONE = {f'"[!! {name} !!]"': f"[!! {name} !!]" for name in ("show", "order", "values", "times", "there")}

BEATS_WIDGETS = [
    {"name": "show", "type": "choice", "label": "Show", "default": "The references and their nearest",
     "options": {"choices": ["The references and their nearest", "The references", "The strongest"], "display": "dropdown"}},
    {"name": "order", "type": "choice", "label": "Order", "default": "By similarity", "options": {"choices": ["By similarity", "By rank"], "display": "dropdown"}},
    {"name": "values", "type": "choice", "label": "Values", "default": "Share of the greatest", "options": {"choices": ["Share of the greatest", "Photos"], "display": "dropdown"}},
    {"name": "times", "type": "multi-select", "label": "Only pulses that at", "default": [], "options": {"choices": TIMES}},
    {"name": "there", "type": "choice", "label": "are", "default": "Significant there",
     "options": {"choices": ["Significant there", "A maximum there", "No maximum there"], "display": "dropdown"}},
]


def document(spec: dict) -> str:
    text = json.dumps(spec, indent=2, ensure_ascii=False)
    for quoted, alone in ALONE.items():
        text = text.replace(quoted, alone)
    return text


# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

LOADING, PYTHON, EDITOR, AUTARK, CHART = ("curio.builtin/" + kind for kind in ("data-loading", "python-computation", "edit-features", "autk-grammar", "vis-vega"))
GRIDS, GRIDS_HELD = template("activity-grids")
PULSES, PULSES_HELD = template("find-pulses")
SIMILAR, SIMILAR_HELD = template("similar-pulses")
OF_PACKAGE = "curio.activity-pulses/"


def city_nodes(city: str, top: int) -> list[tuple]:
    """The nodes of one city's box: id, type, title, goal, content, x, y, width, height and what its metadata holds."""
    asked = {"name": "asked", "type": "choice", "label": "Ask about", "default": CITIES[city]["asked"], "options": {"choices": ["None", *places(city)], "display": "dropdown"}}
    return [
        (f"{city}-photos", LOADING, "Photos", "Load the photos with their local times, and the area they cover.",
         PHOTOS_CODE.replace("{dataset}", dataset(city)), 0, top, 570, 300, {}),
        (f"{city}-places", LOADING, "Known places", "Load the places people know, and the one asked about as a region around it.",
         PLACES_CODE.replace("{dataset}", dataset(city)), 1380, top + 420, 570, 330, {"widgets": [asked]}),
        (f"{city}-activity", OF_PACKAGE + "activity-grids", "Activity", "Spread the photos over a grid, once for each hour, weekday and month.", GRIDS, 690, top, 570, 330, GRIDS_HELD),
        (f"{city}-pulses", OF_PACKAGE + "find-pulses", "Pulses", "Find the places that stand out, and when each does.", PULSES, 1380, top, 570, 330, PULSES_HELD),
        (f"{city}-names", PYTHON, "Names", "Name each pulse after the known place nearest to it.", NAMES_CODE, 2070, top, 570, 330, {}),
        (f"{city}-regions", EDITOR, "Regions", "Add a layer for regions people draw on the map, beside the region of the place asked about. The pulses inside them are the references.",
         REGIONS_CODE, 2760, top, 640, 560, {}),
        (f"{city}-now", PYTHON, "Activity at this time", "Take the grid of the chosen time for the map.", NOW_CODE, 2070, top + 420, 570, 330, {}),
        (f"{city}-map", AUTARK, "Pulse map", "Draw the activity at the chosen time, the pulses and the regions.", document(MAP_SPEC), 3520, top, 900, 750, {}),
    ]


SHARED = [
    ("pulse-guide", "curio.builtin/note", "Places with the same rhythm", "Say what the dataflow shows and how to use it.", GUIDE, -690, 0, 570, 480, {}),
    ("chosen-time", PYTHON, "Time", "Choose the hour, the weekday or the month that the maps and the beats show.", TIME_CODE, 1380, 870, 570, 260,
     {"widgets": [{"name": "time", "type": "choice", "label": "Time", "default": "hour 14", "options": {"choices": TIMES, "display": "dropdown"}}]}),
    ("similar-rhythms", OF_PACKAGE + "similar-pulses", "Similar", "Find the pulses whose beats are nearest to those of the references.", SIMILAR, 4560, 870, 570, 330, SIMILAR_HELD),
    ("beat-rows", PYTHON, "Beat rows", "Take the beats of every pulse, and mark the kind of time chosen.", ROWS_CODE, 5250, 870, 570, 330, {}),
    ("rank-panes", CHART, "Ranks", "Set each pulse's rank by hour, by weekday and by month beside its rank over all.", document(RANKS_SPEC), 5250, 0, 800, 340, {}),
    ("distance-chart", CHART, "Similarity", "Set the pulses by how far their beats are from the reference's.", document(SIMILARITY_SPEC), 5250, 470, 800, 330, {}),
    ("beat-chart", CHART, "Beats", "Show when each pulse beats: the picked ones, or the references and their nearest.", document(BEATS_SPEC), 5940, 870, 800, 830, {"widgets": BEATS_WIDGETS}),
]
#: source, target, in the order of the target's inputs: the first is input_0.
EDGES = [
    edge for city in CITIES for edge in (
        (f"{city}-photos", f"{city}-activity"), (f"{city}-activity", f"{city}-pulses"),
        (f"{city}-pulses", f"{city}-names"), (f"{city}-places", f"{city}-names"), (f"{city}-names", f"{city}-regions"),
        (f"{city}-activity", f"{city}-now"), ("chosen-time", f"{city}-now"),
        (f"{city}-regions", f"{city}-map"), (f"{city}-now", f"{city}-map"), (f"{city}-regions", "similar-rhythms"),
    )
] + [("similar-rhythms", "rank-panes"), ("similar-rhythms", "distance-chart"), ("similar-rhythms", "beat-rows"), ("chosen-time", "beat-rows"), ("beat-rows", "beat-chart")]
MAPS = [f"{city}-map" for city in CITIES]
#: Each Map Editor with its map, and the views that show one selection.
LINKED = [(f"{city}-regions", f"{city}-map") for city in CITIES] + [
    (chart, other) for chart, others in (("rank-panes", ["beat-chart", *MAPS]), ("distance-chart", ["beat-chart", *MAPS]), ("beat-chart", MAPS)) for other in others]
#: The dashboard: x, y, width and height of each tile. What both cities share comes first, then each city's own tiles, with room for the frame
#: and the name the page puts around a scenario's. A tile under 200 by 150 would open at the page's own size, over its neighbors. A map is wide enough
#: for its whole credit beside its legend.
TILES = {
    "pulse-guide": (0, 0, 670, 270), "chosen-time": (680, 0, 210, 270), "similar-rhythms": (900, 0, 240, 270),
    "new-york-places": (0, 334, 545, 150), "san-francisco-places": (595, 334, 545, 150),
    "new-york-map": (0, 494, 545, 480), "san-francisco-map": (595, 494, 545, 480),
    "distance-chart": (0, 1010, 1140, 260), "rank-panes": (1180, 0, 740, 330), "beat-chart": (1180, 340, 740, 930),
}


def build() -> dict:
    nodes = []
    for node_id, typ, title, goal, content, x, y, width, height, held in [*(node for at, city in enumerate(CITIES) for node in city_nodes(city, at * 1250)), *SHARED]:
        pinned = dict(zip(("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"), TILES[node_id]), dashboardPinned=True) if node_id in TILES else {}
        ports = {} if typ.endswith("/note") else {"out": "DEFAULT", "in": "DEFAULT"}
        nodes.append({"id": node_id, "type": typ, "x": x, "y": y, "width": width, "height": height, "content": content, **ports,
                      "goal": goal, "metadata": {"keywords": [], **held}, "title": title, **pinned})
    edges, inputs = [], {}
    for source, target in EDGES:
        at = inputs[target] = inputs.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    edges += [{"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source, "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"}
              for source, target in LINKED]
    scenarios = [{
        "id": f"s-{city}", "name": held["name"], "color": held["color"], "description": f"The photos of {held['name']}, and the place asked about there.",
        "nodes": [node[0] for node in city_nodes(city, 0)], "set": "set-cities", "context": ["chosen-time"],
        "outcomes": ["similar-rhythms", "beat-rows", "rank-panes", "distance-chart", "beat-chart"],
    } for city, held in CITIES.items()]
    return {"dataflow": {
        "categories": {"city": [held["name"] for held in CITIES.values()], "topic": ["Mobility and streets"], "complexity": ["Advanced"]},
        "nodes": nodes, "edges": edges,
        "name": "Urban Pulse: places with the same rhythm in two cities",
        "description": (
            "Which place in San Francisco keeps the rhythm of Rockefeller Center? Urban Pulse finds the places that stand out in a city, its pulses, and "
            "when each does, here from the places and times of 903,477 photos. Each city is a scenario: its photos are spread over a grid for each hour, "
            "weekday and month, its pulses are found and named, and a map draws them over the activity at the time chosen. The pulses inside a region, the "
            "one of the place asked about or one drawn on the map, are the references, and the pulses of the other city are set by how far their beats are "
            "from theirs. A brush in the ranks shows the beats of its pulses and lights them on both maps. The maps, the charts and their menus are pinned to the dashboard."
        ),
        "task": "Find the places of one city that keep the rhythm of a place in another.",
        "timestamp": 0, "provenance_id": "urban-pulse-city-rhythms",
        "packages": [PACKAGE.name],
        "datasets": [{"datasetId": dataset(city), "dirName": f"{dataset(city)}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [], "installedAt": STAMP} for city in CITIES],
        "scenarios": scenarios, "scenarioSets": [{"id": "set-cities", "name": "Two cities"}],
    }}


#: What a save on the canvas sets on a node: kept from the shipped file.
CANVAS_KEYS = ("x", "y", "width", "height")


def keep_canvas(flow: dict) -> dict:
    """Keep the layout arranged on the canvas and saved into the shipped file. A node the file does not have keeps its own place."""
    if OUT.exists():
        old = {node["id"]: node for node in json.loads(OUT.read_text(encoding="utf-8"))["dataflow"]["nodes"]}
        for node in flow["dataflow"]["nodes"]:
            node.update({key: old[node["id"]][key] for key in CANVAS_KEYS if key in old.get(node["id"], {})})
    return flow


if __name__ == "__main__":
    OUT.write_text(json.dumps(keep_canvas(build()), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
