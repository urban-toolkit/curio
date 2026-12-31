#!/usr/bin/env python3
"""Write example 49, x-weather on 160 runs of a weather model: how likely was
the heavy rain of the night of 11 January 2011 in the mountains of Rio de
Janeiro, by each scheme of the model?

- Three nodes load: *Variables* says which two variables, *Runs of 2011* reads
  their runs, and *Places* the region to study. Nothing after them names a
  variable, a scheme, a place or a time (``test_x_weather_example.py`` holds
  that): the menus list what the runs hold, and each opens on a choice that is
  right for any runs, such as "the first".
- Ensemble Map and Ensemble Over Time are the nodes of
  ``packages/curio.ensembles@1``. They take their settings from other nodes, so
  they have no widget of their own here.
- Two maps are two scenarios, each with a menu for its scheme. A third map and
  every chart read both. The three maps share one lens, which people drag.

    python scripts/build_example_x_weather.py

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same file. It keeps the layout of the shipped file (``keep_canvas``), which
``scripts/tidy_example_layout.py --write`` made.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "49-x-weather-heavy-rain.json"
SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
STAMP = "2026-12-30T00:00:00Z"
DATASETS = ["data.x-weather.rain-2011", "data.x-weather.k-index-2011", "data.x-weather.runs-2011", "data.x-weather.variables-2011",
            "data.ibge.rio-de-janeiro-municipalities"]

# ---------------------------------------------------------------------------
# The nodes' code
# ---------------------------------------------------------------------------

VARIABLES_CODE = """\
# The two variables whose runs to load: one for the maps and the charts, and one to look at inside the lens.
return {"first": [!! first !!], "second": [!! second !!]}
"""

RUNS_CODE = """\
import pandas as pd

# 160 runs of the WRF model over the mountains north of Rio de Janeiro, at 25 times three hours apart.
held = {"Rain": curio_load_data("data.x-weather.rain-2011"), "K-index": curio_load_data("data.x-weather.k-index-2011")}
runs = curio_load_data("data.x-weather.runs-2011")

# What is known of each variable, with the limit the paper asks about.
variables = curio_load_data("data.x-weather.variables-2011").set_index("variable")
variables["usual"] = pd.Series({"Rain": 10.0, "K-index": 35.0})

first, second = input_0["first"], input_0["second"]
return {
    "first": held[first],
    "second": held[second],
    "runs": runs,
    "variables": variables.loc[[first, second]].reset_index(),
    "event": pd.DataFrame({"time": [pd.Timestamp("2011-01-12 01:00")], "title": ["The storm in the mountains of Rio de Janeiro"]}),
}
"""

PLACES_CODE = """\
import geopandas as gpd
from shapely.geometry import box

# The region to study, that of the paper's Figure 5.
area = gpd.GeoDataFrame({"name": ["around Nova Friburgo"]}, geometry=[box(-42.7425, -22.4544, -42.3541, -22.2029)], crs=4326)

# The borders of the municipalities where the runs are, as thin areas, 300 m wide.
frame = box(-43.0726, -22.58, -42.1405, -22.068)
places = curio_load_data("data.ibge.rio-de-janeiro-municipalities")
lines = gpd.GeoDataFrame({"name": places["name"]}, geometry=places.boundary, crs=places.crs).clip(frame)
borders = lines.set_geometry(lines.to_crs(lines.estimate_utm_crs()).simplify(50).buffer(150, resolution=1).to_crs(4326))

# A line around the place comes first: a map cuts what follows to its box.
extent = gpd.GeoDataFrame({"name": ["extent"]}, geometry=[frame.buffer(0.01, join_style="mitre").boundary], crs=4326)
return {"extent": extent, "borders": borders, "area": area}
"""

REGION_CODE = """\
return curio_edit_features(input_0, [
], key="name", layer="area", crs="EPSG:4326")
"""

EDGE_CODE = """\
# The edge of the drawn region as a thin area, for the maps, since an outline fades with its area. Its width is a share of the place's.
area, extent = input_0["area"], input_0["extent"]
metres = extent.estimate_utm_crs()
west, _, east, _ = extent.to_crs(metres).total_bounds
edge = area.to_crs(metres).boundary.buffer((east - west) / 300).to_crs(area.crs)

# The whole place as one plain sheet, which lies under the second variable in the lens: a cell with no value is gray there.
sheet = extent.set_geometry(extent.envelope)

# The line around the place stays first: a map cuts what follows to its box.
return {"extent": extent, "borders": input_0["borders"], "area": area, "edge": area.set_geometry(edge), "sheet": sheet}
"""

CHOICES_CODE = """\
import pandas as pd

# What there is to choose from in these runs, as texts for the menus below. The first texts of each list are right for any runs.
raster, table, event = input_0["first"], input_0["runs"], input_0["event"].iloc[0]

# How many runs have each scheme of each thing they differ in, in the order in which the table names them.
schemes = {}
for process in table.columns.drop("run"):
    names = table[process].dropna().convert_dtypes().astype(str)
    schemes[process] = {name: int(names.eq(name).sum()) for name in names.unique()}

# The times on the runs' own clock, and how many hours after the first each is.
stamps = sorted((pd.Timestamp(text) for text in {raster.tags(band)["time"] for band in raster.indexes}))
hours = {f"{stamp:%Y-%m-%d %H:%M}": (stamp - stamps[0]) / pd.Timedelta(hours=1) for stamp in stamps}

# What is known of the two variables, and the limits to pick from.
first, second = (
    {"variable": row["variable"], "unit": row["unit"], "means": row["means"], "usual": float(row["usual"]), "range": [float(end) for end in row["range"]],
     "limits": ["the usual one", "my own", *(f"{limit:g} {row['unit']}" for limit in row["limits"])]}
    for row in input_0["variables"].to_dict("records")
)
return {
    "processes": ["the first", *schemes], "schemes": schemes,
    "times": ["the storm", *hours], "hours": hours, "storm": {"time": str(event["time"]), "title": event["title"]},
    "limits": first["limits"], "lens_limits": second["limits"], "first": first, "second": second,
}
"""

SETTINGS_CODE = """\
# What the maps and the charts show, and from which limit on. The lens shows the second variable by settings of its own.
schemes, process = input_0["schemes"], [!! process !!]
process = next(iter(schemes)) if process == "the first" else process


def settings(variable, shows, limit, own):
    \"\"\"One variable's settings for the nodes of Ensembles, and their words: of the runs in a cell, for a map, and of the cells of the region, for a chart.\"\"\"
    limit = variable["usual"] if limit == "the usual one" else own if limit == "my own" else float(limit.split()[0])
    measure = {"Mean": "mean", "Share that reaches the limit": "share"}.get(shows, "quantile")
    quantile = int(shows.split("%")[0]) if measure == "quantile" else 50
    spread = [!! spread !!] and measure != "share"
    limit_says = f"{limit:g} {variable['unit']}"
    says, cells_say = (
        f"share of the {of} that reach {limit_says}" if measure == "share"
        else f"spread of the {of} around their {shows.lower()}" if spread and of == "runs" else f"{shows.lower()} of the {of}"
        for of in ("runs", "cells")
    )
    return {"variable": variable["variable"], "means": variable["means"], "measure": measure, "quantile": quantile, "limit": limit, "spread": spread,
            "says": says, "cells_say": cells_say, "limit_says": limit_says, "unit": "%" if measure == "share" else variable["unit"],
            "value_unit": variable["unit"], "range": [0.0, 100.0] if measure == "share" else variable["range"]}


first = settings(input_0["first"], [!! shows !!], [!! limit !!], [!! own_limit !!])
second = settings(input_0["second"], [!! lens_shows !!], [!! lens_limit !!], [!! own_lens_limit !!])

# Inside the lens, all the runs count, or only those that reach the first variable's limit there.
second["given"] = first["limit"] if [!! given !!] else None
return {"process": process, "counts": schemes[process], "schemes": ["the first", "the second", *schemes[process]], "first": first, "second": second}
"""

TIME_CODE = """\
import pandas as pd

# The time that the maps and the charts show: the storm's, or the nearest to it that the runs have, or one of the list.
hours, storm, time = input_0["hours"], input_0["storm"], [!! time !!]
if time == "the storm":
    time = min(hours, key=lambda text: abs(pd.Timestamp(text) - pd.Timestamp(storm["time"])))
return pd.DataFrame({"time": [pd.Timestamp(time)], "hour": [hours[time]], "title": [storm["title"]]})
"""

SCHEME_CODE = """\
import pandas as pd

# The scheme of this map, by its place among those of the process or by its name, and what the map says of it.
counts, first, second, scheme = input_0["counts"], input_0["first"], input_0["second"], [!! scheme !!]
names = list(counts)
scheme = {"the first": names[0], "the second": names[min(1, len(names) - 1)]}.get(scheme, scheme)
return pd.DataFrame([{
    "scheme": scheme, "number": names.index(scheme) + 1, "runs": counts[scheme], "process": input_0["process"],
    "variable": first["variable"], "says": first["says"], "unit": first["unit"], "means": first["means"],
    "lens_variable": second["variable"], "lens_says": second["says"], "lens_given": None if second["given"] is None else first["limit_says"],
}])
"""

MAP_CODE = """\
from ensembles import ensemble_map

# The runs are input_0, the settings input_1, this map's scheme input_2 and the time input_3.
return ensemble_map(
    runs=input_0["first"], table=input_0["runs"], variables=input_0["variables"],
    output_file=curio_output_file,
    group_by=input_1["process"], group=input_2["scheme"], time=input_3["time"],
    measure=input_1["first"]["measure"], quantile=input_1["first"]["quantile"], limit=input_1["first"]["limit"],
    spread=input_1["first"]["spread"], variable=input_1["first"]["variable"],
)
"""

LENS_CODE = """\
from ensembles import ensemble_map

# As in Map of the scheme, for the second variable, which the lens shows. With a limit in "given", only the runs in which the
# first variable reaches it count, cell by cell.
given = input_1["second"]["given"]
return ensemble_map(
    runs=input_0["second"], table=input_0["runs"], variables=input_0["variables"],
    condition=None if given is None else input_0["first"], condition_limit=given,
    output_file=curio_output_file,
    group_by=input_1["process"], group=input_2["scheme"], time=input_3["time"],
    measure=input_1["second"]["measure"], quantile=input_1["second"]["quantile"], limit=input_1["second"]["limit"],
    spread=input_1["second"]["spread"], variable=input_1["second"]["variable"],
)
"""

DIFFERENCE_CODE = """\
from scout_rasters.raster_algebra import raster_calculate

# Map 1 less map 2, cell by cell. A cell with no value in one of them has none here.
return raster_calculate("subtract", [input_0, input_1], output_file=curio_output_file)
"""

OVER_TIME_CODE = """\
from ensembles import ensemble_over_time

# The runs are input_0, the settings input_1 and the drawn region input_2.
return ensemble_over_time(
    runs=input_0["first"], table=input_0["runs"], variables=input_0["variables"], area=input_2["area"],
    group_by=input_1["process"], measure=input_1["first"]["measure"], quantile=input_1["first"]["quantile"],
    limit=input_1["first"]["limit"], variable=input_1["first"]["variable"],
)
"""

BY_RUN_CODE = """\
# The table by run, for its chart: the measure, or how far the cells lie from it. Each scheme has a number, for its color.
runs, first = input_0["runs"], input_1["first"]
says = "spread of the cells around their " + runs["measure"] if first["spread"] else first["cells_say"]
return runs.assign(number=runs["group"].factorize()[0] + 1, shown=runs["spread"] if first["spread"] else runs["value"], says=says)
"""

BY_SCHEME_CODE = """\
# The table by scheme, for its charts, with the usual range of its values. Each scheme has a number, for its color, and all the runs together have 0.
groups, first = input_0["groups"], input_1["first"]
number = (groups["group"].factorize()[0] + 1) * groups["group"].ne("All")
return groups.assign(number=number, says=first["cells_say"], limit_says=first["limit_says"], usual_low=first["range"][0], usual_high=first["range"][1])
"""

BY_INTERVAL_CODE = """\
# The table by interval, for its chart. Each scheme has a number, for its color.
intervals = input_0["intervals"]
return intervals.assign(number=intervals["group"].factorize()[0] + 1, value_unit=input_1["first"]["value_unit"])
"""

GUIDE = """\
**How likely was the heavy rain of the night of 11 January 2011 in the mountains of Rio de Janeiro, by each scheme of the weather model?**

These are 160 runs of one model, each with another mix of its schemes.

- **Scheme** picks the runs of map 1 and of map 2. The third map is their difference.
- **Time** sets the hour of the maps and the charts.
- **Settings** compares the runs by another process, or with another measure or limit.
- Untick **Hide the lens** in **Maps** to see a second variable inside a frame. Drag it to look elsewhere.

A share counts runs, or cells. It is not the chance of rain.
"""

# ---------------------------------------------------------------------------
# The menus
# ---------------------------------------------------------------------------

def menu(name: str, label: str, default: str, choices: list[str] | None = None, at: str | None = None) -> dict:
    """A Choice widget: of the *choices* typed here, or of the list another node hands on *at* one of its inputs."""
    options = {"choices": choices, "display": "dropdown"} if choices else {"choicesFrom": at, "display": "dropdown"}
    return {"name": name, "type": "choice", "label": label, "default": default, "options": options}


def tick(name: str, label: str, default: bool = False) -> dict:
    return {"name": name, "type": "checkbox", "label": label, "default": default}


def number(name: str, label: str, default: float) -> dict:
    return {"name": name, "type": "number", "label": label, "default": default}


def ends(name: str, label: str, default: list[float]) -> dict:
    return {"name": name, "type": "range", "label": label, "default": default}


SHOWS = ["Share that reaches the limit", "Mean", "10% quantile", "50% quantile", "90% quantile"]
SETTINGS_WIDGETS = [
    menu("process", "Compare the runs by", "the first", at="input_0.processes"),
    menu("shows", "Show", SHOWS[0], SHOWS),
    menu("limit", "Limit", "the usual one", at="input_0.limits"),
    number("own_limit", "My own limit", 15),
    tick("spread", "Show how far the runs lie from the mean or the quantile, in its place"),
    menu("lens_shows", "Show inside the lens", SHOWS[0], SHOWS),
    menu("lens_limit", "Limit inside the lens", "the usual one", at="input_0.lens_limits"),
    number("own_lens_limit", "My own limit inside the lens", 30),
    tick("given", "Count inside the lens only the runs that reach the first limit"),
]
VARIABLES = ["Rain", "K-index"]

# ---------------------------------------------------------------------------
# The views
# ---------------------------------------------------------------------------

#: A color for each scheme, by its number, in an order whose neighbors stay apart for color-blind readers. Blue comes late:
#: it is the color of the rain on the maps. All the runs together, number 0, are black.
SCHEMES = ["#00b894", "#f47230", "#6a4ce2", "#f2a600", "#ee7fac", "#008a17", "#257de0", "#ec4647"]
INK, MUTED, RULE = "#191919", "#666666", "#c2c2c2"
SCHEME_COLOR = {"field": "number", "type": "nominal", "legend": None, "scale": {"domain": list(range(len(SCHEMES) + 1)), "range": [INK, *SCHEMES]}}


def named(at: int) -> dict:
    """The rows of one of a chart's inputs."""
    return {"name": f"[!! input_{at} !!]"}


def words(says: str, x: object = 0, y: float = 0, data: int | None = None, transform: list | None = None, **mark) -> dict:
    """A line of text from the first row of an input, at a place in the view."""
    return {
        **({} if data is None else {"data": named(data)}),
        "transform": [*(transform or []), {"window": [{"op": "row_number", "as": "line"}]}, {"filter": "datum.line === 1"}, {"calculate": says, "as": "text"}],
        "mark": {"type": "text", "align": "left", "baseline": "top", "fontSize": 12, "color": INK, **mark},
        "encoding": {"x": {"value": x if isinstance(x, (int, float)) else {"expr": x}}, "y": {"value": y}, "text": {"field": "text"}},
    }


def when(field: str, form: str) -> str:
    """A time as text: on the runs' own clock, as the tables hold it."""
    return f"timeFormat(toDate({field}), '{form}')"


DAY = "%a %d %b %Y, %H:%M"
#: A number on a scale with no needless zeros: 100, 7.5. With no digits named, Vega picks too few and writes 1e+2.
PLAIN = ".4~r"
#: The unit of a value after its number: 7.7% or 6.2 mm.
UNIT = "(datum.unit === '%' ? '%' : ' ' + datum.unit)"


def on_a_map(first: int) -> list[dict]:
    """Which map a row's scheme is on: ``on_1`` and ``on_2`` hold a value when it is on map 1 or map 2, whose schemes the inputs *first* and the next hold."""
    return [{"lookup": "group", "from": {"data": named(first + at), "key": "scheme", "fields": ["runs"]}, "as": [f"on_{at + 1}"]} for at in (0, 1)]


def at_the_time(data: int = 1) -> dict:
    """Marks the rows of the chosen time: ``now`` holds a value there."""
    return {"lookup": "hour", "from": {"data": named(data), "key": "hour", "fields": ["title"]}, "as": ["now"]}


def map_title(data: int, x: str, which: str, y: int, size: int = 12) -> list[dict]:
    """The heading of one map: its scheme's color, its name and how many runs have it."""
    return [
        {"data": named(data), "mark": {"type": "square", "size": 130, "opacity": 1}, "encoding": {"x": {"value": {"expr": f"{x} + 7"}}, "y": {"value": y + size / 2}, "color": SCHEME_COLOR}},
        words(f"'{which}: ' + datum.scheme + ', ' + datum.runs + ' runs'", f"{x} + 20", y, data, fontSize=size, fontWeight=600),
    ]


SHOWN_SPEC = {
    "$schema": SCHEMA,
    "description": "What the three maps show: the time, the measure of each variable, and the scheme of each map.",
    "view": {"stroke": None},
    "layer": [
        *map_title(0, "0", "Map 1", 0, 14), *map_title(1, "width / 3", "Map 2", 0, 14),
        words("'Map 1 less map 2, in ' + (datum.unit === '%' ? 'points' : datum.unit)", "2 * width / 3", 0, 0, fontSize=14, fontWeight=600),
        words(f"datum.title + ', ' + {when('datum.time', DAY)}", 0, 34, 2, fontSize=14, fontWeight=600),
        words("datum.variable + ', ' + datum.means + ': ' + datum.says + ' in each cell.'", 0, 58, 0),
        words("'Inside the lens: ' + datum.lens_variable + ', ' + datum.lens_says"
              " + (datum.lens_given ? ', of those that reach ' + datum.lens_given + ' of ' + datum.variable + ' there.' : '.')", 0, 77, 0, color=MUTED),
    ],
}

#: The three sheets of the runs' chart: the cells, a box around the chosen time and a frame around the schemes on the maps.
RUN_CELLS = {
    "mark": {"type": "rect"},
    "encoding": {
        "color": {
            "condition": {"test": "!datum.shown", "value": "#f7f7f7"},
            "field": "shown", "type": "quantitative", "title": None, "scale": {"type": "sqrt", "scheme": "[!! colors !!]"},
            "legend": {"gradientLength": 200, "gradientThickness": 12, "labelColor": MUTED, "format": PLAIN},
        },
        "tooltip": [{"field": "about", "title": "Run"}, {"field": "time", "type": "temporal", "title": "Local time", "format": DAY},
                    {"field": "shown", "title": "Value", "format": ".1f"}, {"field": "says", "title": "Measure"}, {"field": "unit", "title": "Unit"}],
    },
}
TIME_BOX = {
    "transform": [{"filter": "datum.now"}, {"aggregate": [{"op": "count", "as": "cells"}], "groupby": ["time"]}],
    "mark": {"type": "rect", "fill": None, "stroke": INK, "strokeWidth": 1.5}, "encoding": {"x": {"value": 0}, "x2": {"value": "width"}},
}
MAP_FRAME = {
    "transform": [{"filter": "datum.on_1 || datum.on_2"}, {"aggregate": [{"op": "count", "as": "cells"}]}],
    "mark": {"type": "rect", "fill": None, "stroke": INK, "strokeWidth": 2.5},
    "encoding": {"x": {"value": 0}, "x2": {"value": "width"}, "y": {"value": 0}, "y2": {"value": "height"}},
}
RUNS_SPEC = {
    "$schema": SCHEMA,
    "description": "A matrix for each scheme, with a column for each of its runs and a row for each time.",
    "transform": [
        at_the_time(), *on_a_map(2),
        {"calculate": "datum.group + (datum.on_1 && datum.on_2 ? '  (maps 1 and 2)' : datum.on_1 ? '  (map 1)' : datum.on_2 ? '  (map 2)' : '')", "as": "called"},
    ],
    "vconcat": [
        {"width": 900, "height": 30, "view": {"stroke": None},
         "layer": [words("datum.variable + ' over the region, in each run and at each time: ' + datum.says + (datum.unit === '%' ? ', in %' : ', in ' + datum.unit)")]},
        {
            "facet": {"column": {"field": "called", "type": "nominal", "title": None, "sort": {"field": "number", "op": "min"},
                                 "header": {"labelAnchor": "start", "labelFontSize": 13, "labelFontWeight": 600, "labelColor": INK, "labelPadding": 6}}},
            "spacing": 14,
            "resolve": {"scale": {"x": "independent"}},
            "spec": {
                "width": {"step": 7}, "height": {"step": 8}, "view": {"stroke": RULE},
                "encoding": {
                    "x": {"field": "run", "type": "ordinal", "axis": None},
                    "y": {"field": "time", "type": "ordinal", "title": None,
                          "axis": {"labelExpr": when("datum.value", "%d %b, %H:%M"), "labelOverlap": "parity", "labelColor": MUTED, "ticks": False, "domain": False, "labelPadding": 6}},
                },
                "layer": [RUN_CELLS, TIME_BOX, MAP_FRAME],
            },
        },
    ],
}

#: The lines' layer alone has the legend: one that several layers share takes no click.
LINE_COLOR = {"field": "called", "type": "nominal", "title": None, "sort": {"field": "number", "op": "min"}, "scale": {"range": [INK, *SCHEMES]}, "legend": None}
LINES_SPEC = {
    "$schema": SCHEMA,
    "description": "The value of each scheme at every time, over all the cells of its runs in the region, with that of all the runs in black.",
    "params": [{"name": "bands", "value": "[!! bands !!]"}, {"name": "usual", "value": "[!! usual !!]"}],
    "transform": [{"calculate": "datum.number ? datum.group : 'All the runs'", "as": "called"}],
    "resolve": {"legend": {"color": "independent"}},
    "encoding": {
        "x": {"field": "time", "type": "temporal", "title": None, "axis": {"format": "%d %b, %H:%M", "grid": False, "tickCount": 6, "labelColor": MUTED, "domainColor": RULE, "tickColor": RULE}},
        "color": LINE_COLOR,
        "opacity": {"condition": {"param": "on", "value": 1}, "value": 0.08},
    },
    "layer": [
        # The ends of the usual range, drawn clear, keep it in view. Without the tick, they lie on the line.
        {"transform": [{"calculate": "usual ? datum.usual_low : datum.value", "as": "from"}, {"calculate": "usual ? datum.usual_high : datum.value", "as": "to"}, {"fold": ["from", "to"], "as": ["end", "at"]}],
         "mark": {"type": "point", "tooltip": None}, "encoding": {"y": {"field": "at", "type": "quantitative"}, "opacity": {"value": 0}}},
        # A share has no spread, and so no band: its area has no height.
        {"transform": [{"calculate": "bands && isValid(datum.low) ? datum.low : datum.value", "as": "from"}, {"calculate": "bands && isValid(datum.high) ? datum.high : datum.value", "as": "to"}],
         "mark": {"type": "area", "tooltip": None}, "encoding": {"y": {"field": "from", "type": "quantitative"}, "y2": {"field": "to"}, "opacity": {"condition": {"param": "on", "value": 0.15}, "value": 0}}},
        {"data": named(1), "mark": {"type": "rule", "strokeWidth": 1.2}, "encoding": {"x": {"field": "time", "type": "temporal"}, "color": {"value": INK}, "opacity": {"value": 1}}},
        {"data": named(1), "transform": [{"calculate": when("datum.time", "%d %b, %H:%M"), "as": "text"}],
         "mark": {"type": "text", "baseline": "bottom", "dy": -4, "fontSize": 12, "fontWeight": 600}, "encoding": {"x": {"field": "time", "type": "temporal"}, "y": {"value": 0}, "color": {"value": INK}, "opacity": {"value": 1}, "text": {"field": "text"}}},
        {**words("datum.variable + ' over the region: ' + datum.says + (datum.unit === '%' ? ', in %' : ', in ' + datum.unit)", y=-38),
         "encoding": {"x": {"value": 0}, "y": {"value": -38}, "text": {"field": "text"}, "color": {"value": INK}, "opacity": {"value": 1}}},
        {"params": [{"name": "on", "select": {"type": "point", "fields": ["called"], "toggle": "true"}, "bind": "legend"}],
         "mark": {"type": "line", "strokeWidth": 2.2, "strokeJoin": "round", "point": {"size": 26, "filled": True}},
         "encoding": {
             "color": {**LINE_COLOR, "legend": {"orient": "bottom", "symbolType": "stroke", "symbolStrokeWidth": 3, "labelFontSize": 12, "labelLimit": 220}},
             "y": {"field": "value", "type": "quantitative", "title": None, "scale": {"zero": False}, "axis": {"gridColor": "#e7e7e7", "labelColor": MUTED, "domain": False, "ticks": False, "tickCount": 5, "format": PLAIN}},
             "tooltip": [{"field": "called", "title": "Scheme"}, {"field": "time", "type": "temporal", "title": "Local time", "format": DAY}, {"field": "value", "title": "Value", "format": ".1f"},
                         {"field": "measure", "title": "Measure"}, {"field": "unit", "title": "Unit"}, {"field": "runs_reached", "title": "Runs that reach the limit"}]}},
    ],
}

#: The columns of the values' table: where each starts, its heading and its text.
RANGE_TEXT = "isValid(datum.low) ? format(datum.low, '.1f') + ' to ' + format(datum.high, '.1f') : ''"
ROW = {"field": "row", "type": "quantitative", "axis": None, "scale": {"domain": [0, 6], "range": [40, 184]}}


def column(x: object, says: str, align: str = "left", **mark) -> dict:
    return {"transform": [{"calculate": says, "as": "text"}],
            "mark": {"type": "text", "align": align, "baseline": "middle", "fontSize": 13, "color": INK, **mark}, "encoding": {"x": {"value": {"expr": x}}, "y": ROW, "text": {"field": "text"}}}


def heading(x: object, says: str, align: str = "left") -> dict:
    return words(says, x, 28, align=align, color=MUTED)


VALUES_SPEC = {
    "$schema": SCHEMA,
    "description": "The value of each scheme at the chosen time, both ends of its band, the map it is on and how many of its runs reach the limit.",
    "view": {"stroke": None},
    "transform": [
        at_the_time(), *on_a_map(2), {"filter": "datum.now"},
        {"calculate": "datum.number ? datum.group : 'All the runs'", "as": "called"},
        {"calculate": "datum.number || 1e6", "as": "place"},
        {"window": [{"op": "row_number", "as": "row"}], "sort": [{"field": "place"}]},
    ],
    "layer": [
        words(f"datum.variable + ' over the region, ' + {when('datum.time', '%d %b, %H:%M')} + ': ' + datum.says"),
        heading("0", "'Scheme'"), heading("0.26 * width", "'On'"), heading("0.49 * width", "'Value'", "right"),
        heading("0.67 * width", "isValid(datum.low) ? 'Band' : ''", "right"), heading("width", "'Runs that reach ' + datum.limit_says", "right"),
        {"mark": {"type": "square", "size": 130, "opacity": 1}, "encoding": {"x": {"value": 7}, "y": ROW, "color": SCHEME_COLOR}},
        column("20", "datum.called"), column("0.26 * width", "datum.on_1 && datum.on_2 ? 'both' : datum.on_1 ? 'map 1' : datum.on_2 ? 'map 2' : ''", color=MUTED),
        column("0.49 * width", f"format(datum.value, '.1f') + {UNIT}", "right", fontWeight=600),
        column("0.67 * width", RANGE_TEXT, "right", color=MUTED), column("width", "datum.runs_reached + ' of ' + datum.runs", "right"),
    ],
}

INTERVAL = {"field": "interval", "type": "nominal", "title": None, "sort": {"field": "from_order", "op": "min", "order": "descending"}, "axis": {"domain": False, "ticks": False, "labelPadding": 4, "labelFontSize": 12}}
BARS_SPEC = {
    "$schema": SCHEMA,
    "description": "The share of each interval of values, over all the cells of a scheme's runs in the region: map 1's scheme to the left and map 2's to the right, before, at and after the chosen time, from the top down.",
    "transform": [
        at_the_time(), *on_a_map(2),
        {"window": [{"op": "dense_rank", "as": "step"}], "sort": [{"field": "hour"}]},
        {"calculate": "datum.now ? datum.step : 0", "as": "chosen_step"}, {"joinaggregate": [{"op": "max", "field": "chosen_step", "as": "at"}]},
        {"filter": "abs(datum.step - datum.at) <= 1"},
        {"fold": ["on_1", "on_2"], "as": ["side", "held"]}, {"filter": "datum.held"},
        {"calculate": "datum.side === 'on_1' ? -datum.share : datum.share", "as": "length"},
        {"calculate": "isValid(datum.from) ? datum.from : -1e9", "as": "from_order"},
        {"calculate": f"{when('datum.time', '%d %b, %H:%M')} + (datum.now ? ', the chosen time' : '')", "as": "called"},
    ],
    "vconcat": [
        # The words start above the names of the intervals.
        {"width": 440, "height": 48, "view": {"stroke": None}, "layer": [
            words("datum.variable + ' over the region, in ' + datum.value_unit + ': share of the cells of a scheme\\'s runs in each interval, in %'", -60),
            *map_title(2, "-60", "Left, map 1", 30), *map_title(3, "200", "Right, map 2", 30),
        ]},
        {
            "facet": {"field": "called", "type": "nominal", "title": None, "sort": {"field": "hour", "op": "min"},
                      "header": {"labelAnchor": "middle", "labelFontSize": 13, "labelFontWeight": 600, "labelColor": INK}},
            "columns": 1,
            "spacing": 14,
            "spec": {
                "width": 440, "height": {"step": 24}, "view": {"stroke": None},
                "encoding": {"x": {"field": "length", "type": "quantitative", "scale": {"domain": [-122, 122]}, "axis": None}},
                "layer": [
                    {"mark": {"type": "bar", "height": {"band": 0.72}, "cornerRadiusEnd": 3},
                     "encoding": {"y": INTERVAL, "color": SCHEME_COLOR, "tooltip": [{"field": "group", "title": "Scheme"}, {"field": "interval", "title": "Interval"}, {"field": "unit", "title": ""}, {"field": "share", "title": "Share of the cells, %", "format": ".1f"}]}},
                    {"transform": [{"calculate": "format(datum.share, '.1f') + '%'", "as": "text"}],
                     "mark": {"type": "text", "align": {"expr": "datum.side === 'on_1' ? 'right' : 'left'"}, "dx": {"expr": "datum.side === 'on_1' ? -5 : 5"}, "fontSize": 11, "color": INK}, "encoding": {"y": INTERVAL, "text": {"field": "text"}}},
                    {"mark": {"type": "rule", "color": RULE}, "encoding": {"x": {"datum": 0}}},
                ],
            },
        },
    ],
}
#: Cells of 0 are clear, where no run reaches the limit or the two maps agree, and all others let a little of the streets through.
ZERO_IS_CLEAR = {"mode": "far-zero", "opacityMin": 0, "opacityMax": 0.85, "gamma": 0.0001}
#: The line around the place, which a map with areas needs: Autark cuts every table to the outlines of the first one, when that one holds areas.
EXTENT = {"dataRef": "extent", "title": "Extent", "isSkip": True}
BORDERS = {"dataRef": "borders", "title": "Borders", "color": "#7a7a7a", "stroke": False}
EDGE = {"dataRef": "edge", "title": "Region", "color": INK, "stroke": False}


def one_map(map_id: str, title: str, lens: dict | str, values: int, in_lens: int, colors: dict, lens_colors: dict) -> dict:
    """One of the three maps: the first variable, and in the lens a gray sheet with the second one over it. A cell with no value shows the sheet."""
    return {
        "id": map_id,
        "lens": lens,
        "basemap": {"source": "osmLight"},
        "layerRefs": [
            {"dataRef": f"[!! input_{values} !!]", "title": title, "getFnv": "band_1", **colors, "transferFunction": ZERO_IS_CLEAR},
            {"dataRef": "sheet", "title": "No value in the lens", "color": "#b5b5b5", "stroke": False, "isLens": True},
            {"dataRef": f"[!! input_{in_lens} !!]", "title": f"Lens on {title.lower()}", "getFnv": "band_1", **lens_colors,
             "transferFunction": {"opacityMin": 1, "opacityMax": 1}, "isLens": True},
            EXTENT, BORDERS, EDGE,
        ],
    }


MEASURE = {"colorMapInterpolator": "interpolate[!! colors !!]", "colorMapRange": "[!! scale !!]"}
LENS_MEASURE = {"colorMapInterpolator": "interpolate[!! lens_colors !!]", "colorMapRange": "[!! lens_scale !!]"}
CHANGE, LENS_CHANGE = ({"colorMapInterpolator": scheme, "colorMapCenter": 0} for scheme in ("interpolatePRGn", "interpolateBrBG"))
#: One lens for the three maps: it starts at the drawn region, and people drag it from there.
LENS = {"dataRef": "area", "isSkip": "[!! hidden !!]"}
MAPS_SPEC = {
    "layout": {"type": "horizontal", "gap": 10},
    "map": [
        one_map("map-1", "Map 1", LENS, 0, 3, MEASURE, LENS_MEASURE),
        one_map("map-2", "Map 2", "map-1", 1, 4, MEASURE, LENS_MEASURE),
        one_map("map-1-less-map-2", "Map 1 less map 2", "map-1", 2, 5, CHANGE, LENS_CHANGE),
    ],
}
LINES_WIDGETS = [tick("bands", "Bands of twice the spread, for a mean or a quantile", True), tick("usual", "Keep the usual range of the values in view")]
RUNS_WIDGETS = [menu("colors", "Colors", "blues", ["blues", "purples", "greens", "greys", "viridis"])]
MAPS_WIDGETS = [
    # Low shares are most of a map, so the scale ends where the storm's hour does. At other hours a few cells lie past it, which the label says.
    ends("scale", "Scale of maps 1 and 2: a cell past its end has the darkest color", [0, 30]), menu("colors", "Their colors", "Blues", ["Blues", "Purples", "Greens", "Greys", "Viridis"]),
    tick("hidden", "Hide the lens", True),
    ends("lens_scale", "Scale of maps 1 and 2 inside the lens", [0, 100]), menu("lens_colors", "Their colors inside the lens", "Reds", ["Reds", "Oranges", "YlOrBr", "Greys", "Viridis"]),
]
REGION_SPEC = {"map": {
    "basemap": {"source": "osmLight"},
    "layerRefs": [EXTENT, BORDERS, {"dataRef": "area", "title": "Region", "color": "#f47230", "opacity": 0.45, "stroke": INK, "isPick": True}],
}}
#: A widget that stands for a whole value is written without quotes, so a list or a tick stays one.
ALONE = ("scale", "lens_scale", "hidden", "bands", "usual")


def document(spec: dict) -> str:
    text = json.dumps(spec, indent=2, ensure_ascii=False)
    for name in ALONE:
        text = text.replace(f'"[!! {name} !!]"', f"[!! {name} !!]")
    return text


# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

LOADING, PYTHON, EDITOR, AUTARK, CHART, NOTE = (
    "curio.builtin/" + kind for kind in ("data-loading", "python-computation", "edit-features", "autk-grammar", "vis-vega", "note"))
CALCULATOR, ENSEMBLE_MAP, OVER_TIME = "curio.rasterization/raster-calculator", "curio.ensembles/ensemble-map", "curio.ensembles/ensemble-over-time"


def scheme_nodes(which: str, place: str) -> list[tuple]:
    """The three nodes of one map's box."""
    return [
        (f"{which}-scheme", PYTHON, "Scheme", "Choose the scheme that this map shows.", SCHEME_CODE, {"widgets": [menu("scheme", "Scheme", place, at="input_0.schemes")]}),
        (f"{which}-runs", ENSEMBLE_MAP, "Map of the scheme", "Measure the first variable over the runs with this scheme, in each cell.", MAP_CODE, {}),
        (f"{which}-lens", ENSEMBLE_MAP, "Inside the lens", "Measure the second variable over the same runs, for the lens.", LENS_CODE, {}),
    ]


MAPS = {
    "map-1": {"name": "Map 1", "color": "#2e6874", "place": "the first"},
    "map-2": {"name": "Map 2", "color": "#996300", "place": "the second"},
}


def shared_nodes() -> list[tuple]:
    return [
        ("runs-guide", NOTE, "Guide", "Say what the dataflow shows and how to use it.", GUIDE, {}),
        ("two-variables", PYTHON, "Variables", "Choose the variable of the maps and the charts, and the one inside the lens.", VARIABLES_CODE,
         {"widgets": [menu("first", "Maps and charts", "Rain", VARIABLES), menu("second", "Inside the lens", "K-index", VARIABLES)]}),
        ("runs-2011", LOADING, "Runs of 2011", "Load the 160 runs of the two variables, with the table of the runs, that of the variables and the hour of the storm.", RUNS_CODE, {}),
        ("region-and-borders", LOADING, "Places", "Load the region to study and the borders of the municipalities.", PLACES_CODE, {}),
        ("drawn-region", EDITOR, "Drawn region", "Keep the region to study, which people redraw on the map.", REGION_CODE, {}),
        ("region-map", AUTARK, "Region map", "Draw the region and the borders, to edit the region on.", document(REGION_SPEC), {}),
        ("region-edge", PYTHON, "Edge and sheet", "Take the edge of the region as a thin area, and a plain sheet for the lens.", EDGE_CODE, {}),
        ("menu-choices", PYTHON, "Choices", "List what there is to choose from in the runs, for the menus.", CHOICES_CODE, {}),
        ("measure-settings", PYTHON, "Settings", "Choose the process to compare the runs by, the measure and the limits.", SETTINGS_CODE, {"widgets": SETTINGS_WIDGETS}),
        ("chosen-time", PYTHON, "Time", "Choose the time that the maps and the charts show.", TIME_CODE, {"widgets": [menu("time", "Time", "the storm", at="input_0.times")]}),
        ("map-difference", CALCULATOR, "Difference", "Subtract map 2 from map 1.", DIFFERENCE_CODE, {}),
        ("lens-difference", CALCULATOR, "Lens difference", "Subtract map 2 from map 1, for the lens.", DIFFERENCE_CODE, {}),
        ("three-maps", AUTARK, "Maps", "Draw map 1, map 2 and their difference, with the second variable in one lens.", document(MAPS_SPEC), {"widgets": MAPS_WIDGETS}),
        ("runs-and-schemes", OVER_TIME, "Runs and schemes", "Measure the first variable over the region at every time, by run, by scheme and by interval.", OVER_TIME_CODE, {}),
        ("by-run", PYTHON, "By run", "Take the table by run for its chart.", BY_RUN_CODE, {}),
        ("by-scheme", PYTHON, "By scheme", "Take the table by scheme for its charts.", BY_SCHEME_CODE, {}),
        ("by-interval", PYTHON, "By interval", "Take the table by interval for its chart.", BY_INTERVAL_CODE, {}),
        ("shown-now", CHART, "Shown now", "Say what the maps show: the scheme, the measure and the time.", document(SHOWN_SPEC), {}),
        ("run-matrices", CHART, "Runs by time", "Show every run at every time, scheme by scheme.", document(RUNS_SPEC), {"widgets": RUNS_WIDGETS}),
        ("scheme-lines", CHART, "Schemes over time", "Draw a line for each scheme over time, and one for all the runs.", document(LINES_SPEC), {"widgets": LINES_WIDGETS}),
        ("time-values", CHART, "Values at this time", "List each scheme's value at the chosen time.", document(VALUES_SPEC), {}),
        ("interval-bars", CHART, "Distribution", "Show how the values of both schemes are spread before, at and after the chosen time.", document(BARS_SPEC), {}),
    ]


#: source, target, in the order of the target's inputs: the first is input_0.
EDGES = [
    ("two-variables", "runs-2011"), ("region-and-borders", "drawn-region"), ("drawn-region", "region-map"), ("drawn-region", "region-edge"),
    ("runs-2011", "menu-choices"), ("menu-choices", "measure-settings"), ("menu-choices", "chosen-time"),
    *(edge for which in MAPS for edge in (
        ("measure-settings", f"{which}-scheme"),
        *((source, f"{which}-{step}") for step in ("runs", "lens") for source in ("runs-2011", "measure-settings", f"{which}-scheme", "chosen-time")),
    )),
    *((f"{which}-runs", "map-difference") for which in MAPS), *((f"{which}-lens", "lens-difference") for which in MAPS),
    ("map-1-runs", "three-maps"), ("map-2-runs", "three-maps"), ("map-difference", "three-maps"),
    ("map-1-lens", "three-maps"), ("map-2-lens", "three-maps"), ("lens-difference", "three-maps"), ("region-edge", "three-maps"),
    ("runs-2011", "runs-and-schemes"), ("measure-settings", "runs-and-schemes"), ("drawn-region", "runs-and-schemes"),
    ("runs-and-schemes", "by-run"), ("measure-settings", "by-run"), ("runs-and-schemes", "by-scheme"), ("measure-settings", "by-scheme"),
    ("runs-and-schemes", "by-interval"), ("measure-settings", "by-interval"),
    ("map-1-scheme", "shown-now"), ("map-2-scheme", "shown-now"), ("chosen-time", "shown-now"),
    ("by-run", "run-matrices"), ("chosen-time", "run-matrices"), ("map-1-scheme", "run-matrices"), ("map-2-scheme", "run-matrices"),
    ("by-scheme", "scheme-lines"), ("chosen-time", "scheme-lines"),
    ("by-scheme", "time-values"), ("chosen-time", "time-values"), ("map-1-scheme", "time-values"), ("map-2-scheme", "time-values"),
    ("by-interval", "interval-bars"), ("chosen-time", "interval-bars"), ("map-1-scheme", "interval-bars"), ("map-2-scheme", "interval-bars"),
]
LINKED = [("drawn-region", "region-map")]
#: The dashboard: x, y, width and height of each tile. Its page fits them all into the window, so they lie wider than high.
TILES = {
    # To the left, the question, its answer, and what is asked. Each map's scheme has the frame of its scenario around it, with its name above.
    "runs-guide": (0, 0, 690, 260), "time-values": (0, 270, 480, 280), "two-variables": (490, 270, 200, 280),
    "map-1-scheme": (18, 606, 200, 150), "map-2-scheme": (262, 606, 200, 150), "chosen-time": (488, 606, 202, 150),
    "measure-settings": (0, 784, 690, 606),
    # In the middle, under what they show, the maps, wide and high enough that their legends cover no cell and no credit, and every run.
    "shown-now": (710, 0, 1500, 160), "three-maps": (710, 170, 1500, 775), "run-matrices": (710, 955, 1500, 435),
    # To the right, the schemes over time, and how the values are spread before, at and after the time.
    "scheme-lines": (2230, 0, 600, 605), "interval-bars": (2230, 615, 600, 775),
}
#: Width and height of a node on the canvas, by type, but for those of SIZES.
SIZE = {LOADING: (570, 330), PYTHON: (570, 330), EDITOR: (640, 520), AUTARK: (900, 600), CHART: (800, 420), NOTE: (570, 420),
        CALCULATOR: (570, 260), ENSEMBLE_MAP: (570, 330), OVER_TIME: (570, 330)}
SIZES = {
    "runs-guide": (570, 400), "measure-settings": (570, 400), "three-maps": (1500, 500), "region-map": (700, 520),
    "shown-now": (1100, 190), "run-matrices": (1400, 400), "scheme-lines": (760, 500), "time-values": (640, 290), "interval-bars": (600, 760),
}


def build() -> dict:
    nodes = []
    for at, (node_id, typ, title, goal, content, held) in enumerate([*shared_nodes(), *(node for which, one in MAPS.items() for node in scheme_nodes(which, one["place"]))]):
        width, height = SIZES.get(node_id, SIZE[typ])
        pinned = dict(zip(("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"), TILES[node_id]), dashboardPinned=True) if node_id in TILES else {}
        ports = {} if typ == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}
        nodes.append({"id": node_id, "type": typ, "x": 700 * at, "y": 0, "width": width, "height": height, "content": content, **ports,
                      "goal": goal, "metadata": {"keywords": [], **held}, "title": title, **pinned})
    edges, inputs = [], {}
    for source, target in EDGES:
        at = inputs[target] = inputs.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    edges += [{"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source, "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"}
              for source, target in LINKED]
    scenarios = [{
        "id": f"s-{which}", "name": one["name"], "color": one["color"], "description": f"The runs of the scheme that {one['name'].lower()} shows.",
        "nodes": [node[0] for node in scheme_nodes(which, one["place"])], "set": "set-schemes",
        "context": ["two-variables", "runs-2011", "region-and-borders", "drawn-region", "menu-choices", "measure-settings", "chosen-time"],
        "outcomes": ["map-difference", "lens-difference", "three-maps", "shown-now", "run-matrices", "time-values", "interval-bars"],
    } for which, one in MAPS.items()]
    return {"dataflow": {
        "categories": {"city": ["Nova Friburgo"], "topic": ["Heat and climate"], "complexity": ["Advanced"]},
        "nodes": nodes, "edges": edges,
        "name": "x-weather: heavy rain in 160 weather runs",
        "description": (
            "How likely was the heavy rain of the night of 11 January 2011 in the mountains of Rio de Janeiro, by each scheme of the weather model? x-weather "
            "compares 160 runs of one model, each with another mix of its schemes. Two maps show the share of the runs of two schemes that reach a limit of rain "
            "in each cell, and a third their difference. A lens that people drag over the maps shows a second variable, the K-index. Over a region drawn on "
            "the map, a matrix shows every run at every time, a line each scheme over time, and bars how the rain is spread. Menus change the process, the "
            "schemes, the measure, the limits, the time and the variables. The maps, the charts and their menus are pinned to the dashboard."
        ),
        "task": "Compare how many runs of a weather model reach a limit, by each scheme of the model.",
        "timestamp": 0, "provenance_id": "x-weather-heavy-rain",
        "packages": ["curio.ensembles@1", "curio.rasterization@1"],
        "datasets": [{"datasetId": name, "dirName": f"{name}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [], "installedAt": STAMP} for name in DATASETS],
        "scenarios": scenarios, "scenarioSets": [{"id": "set-schemes", "name": "Two schemes"}],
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
