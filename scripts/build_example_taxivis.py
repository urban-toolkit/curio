#!/usr/bin/env python3
"""Write example 51, TaxiVis on New York's taxi trips: where do taxis drop
people off, and pick hardly anyone up?

    python scripts/build_example_taxivis.py [--out <file>]

It is the port of the system of Ferreira and others, as Autark rebuilt it
(issue #1930 maps each step and view). Loading, computing and drawing are apart:

- *Trips* and *Places* alone know the city. No other node names a place, a date,
  a money or a zone of it, so another city's trips and areas in the two change
  nothing else.
- *Trips of each query* is the Trips package's own node, its code and widgets
  read from ``packages/curio.trips@1``.
- A chart's brush reaches a map by the name of the brushed column and its range.
  So the menus of *What trips are like* are widgets whose choices are columns, by
  their own names, and the dots of *Where trips start and end* carry the same
  columns. The code that makes both is written once here, ``SAMPLE``, so the two
  nodes draw the same trips with the same values.

AUTHORING-ONLY tooling. The output is deterministic.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts")]

from tidy_example_layout import _template_index, tidy_layout  # noqa: E402

OUT = REPO / "docs" / "examples" / "51-taxivis-new-york-trips.json"
NAME = "TaxiVis: where taxis drop people off and pick hardly anyone up"
PACKAGE = REPO / "packages" / "curio.trips@1"
TRIPS_DATA, PLACES_DATA = "data.nyc.yellow-taxi-trips-2013-01", "data.taxivis.new-york-neighborhoods"
STAMP = "2026-12-31T00:00:00Z"

LOADING, PYTHON, EDITOR, AUTARK, VEGA_LITE, EXPORT, NOTE = (
    "curio.builtin/" + kind for kind in ("data-loading", "python-computation", "edit-features", "autk-grammar", "vis-vega", "data-export", "note"))

#: Where a trip starts, blue, and where it ends, orange, as in the paper.
STARTS, ENDS = "#257de0", "#f47230"
#: The colors of the queries, by their numbers, the same in every chart and on every map. Blue and orange are kept for the two ends.
QUERIES = ["#6a4ce2", "#008a17", "#ee7fac", "#f2a600", "#00959c", "#a8123d", "#5fae00", "#9b2fae"]
#: What is picked, or lit from another view.
LIT = "#111827"
INK, SOFT = "#1e1f23", "#5b5b66"

# ---------------------------------------------------------------------------
# Loading: the only nodes that know the city
# ---------------------------------------------------------------------------

TRIPS = """\
# A row for each trip. Drop another city's trips here, and give their columns these names.
trips = curio_load_data([!! data !!]).rename(columns={
    "id": "trip", "pickup_t": "started", "dropoff_t": "ended",
    "px": "start_lon", "py": "start_lat", "dx": "end_lon", "dy": "end_lat",
})
trips = trips.astype({"started": "datetime64[us]", "ended": "datetime64[us]"})

# Its miles in kilometres, the money of its fares and tips, and the share of all trips that the file holds.
trips["distance"] = trips["distance"] * 1.609344
trips["currency"] = "US dollars"
trips["share"] = 0.01

# What follows from the two times is left out.
return trips.drop(columns=["duration", "dow", "hour"], errors="ignore")
"""

PLACES = """\
import geopandas as gpd
import shapely

# The areas that a trip can start or end in, a row for each one. Drop another city's areas here.
places = curio_load_data([!! data !!]).rename(columns={"name": "place"})
places["place"] = places["place"].replace({
    "LGA": "LaGuardia Airport", "JFK": "JFK Airport", "EWR": "Newark Airport", "Fort Green": "Fort Greene",
    "Kings Bridge": "Kingsbridge", "Nkew Gardens": "Kew Gardens", "Saintalbans": "St. Albans",
})

# What the dataflow asks about as it opens: the name of each place's query. Their rows go first, so the queries are
# numbered in this order.
asked = {
    "Harlem": "Harlem, East Harlem", "East Harlem": "Harlem, East Harlem", "Midtown": "Midtown", "Upper East Side": "Upper East Side",
    "East Village": "The Villages", "West Village": "The Villages", "Greenwich Village": "The Villages",
}
places["query"] = places["place"].map(asked)
turn = places["place"].map({place: turn for turn, place in enumerate(asked)}).fillna(len(asked))
places = places.iloc[turn.argsort(kind="stable")]

# A line around the part of the city that the maps show.
area = gpd.GeoDataFrame({"name": ["New York"]}, geometry=[shapely.box(-74.05, 40.62, -73.75, 40.88).boundary], crs=4326)
return {"area": area, "places": places[["place", "query", "geometry"]]}
"""


def dataset(value: str) -> list:
    return [{"name": "data", "type": "dataset", "label": "Data", "default": "", "value": value}]


# ---------------------------------------------------------------------------
# What is asked
# ---------------------------------------------------------------------------

#: The Map Editor's call. Each place gets the value ``counts``, as each region drawn has it, and the two layers to draw in are empty.
DRAWN = """\
return curio_edit_features(input_0, [
    {"op": "add_column", "layer": "places", "column": "counts", "value": "either"},
], key="place", layer="places", new_layers=[
    {"name": "regions", "geometry": "Polygon", "properties": [
        {"name": "query", "type": "text"},
        {"name": "counts", "type": "choice", "choices": ["either", "start", "end"], "default": "either"},
    ]},
    {"name": "arrows", "geometry": "LineString", "properties": [{"name": "query", "type": "text"}]},
], crs="EPSG:4326")
"""


def match_trips() -> tuple[str, str, list]:
    """Match Trips, as its package has it: its type, its code and its widgets."""
    (template,) = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]
    return f"curio.trips/{template['id']}", (PACKAGE / template["source"]).read_text(encoding="utf-8"), template["widgets"]


MATCH, MATCH_CODE, MATCH_WIDGETS = match_trips()

# ---------------------------------------------------------------------------
# What trips are like, and where they start and end: one sample, drawn twice
# ---------------------------------------------------------------------------

#: The amounts of a trip that *What trips are like* can show, each a column of this name.
AMOUNTS = ["minutes", "kilometres", "km an hour", "fare", "tip", "fare a km", "passengers", "hour of the day"]

SAMPLE = """\
# The amounts of each trip that a query takes, by the names that the menus of What trips are like show, in an order drawn
# at random, the same each time. A trip under 160 metres has no fare for a kilometre.
rides = matches.sample(frac=1, random_state=42).reset_index(drop=True)
minutes = (rides["ended"] - rides["started"]).dt.total_seconds() / 60
amounts = pd.DataFrame({
    "minutes": minutes.round(1),
    "kilometres": rides["distance"].round(2),
    "km an hour": (60 * rides["distance"] / minutes.where(minutes > 0)).round(1),
    "fare": rides["fare"],
    "tip": rides["tip"],
    "fare a km": (rides["fare"] / rides["distance"].where(rides["distance"] >= 0.16)).round(2),
    "passengers": rides["passengers"],
    "hour of the day": (rides["started"].dt.hour + rides["started"].dt.minute / 60).round(2),
})
# The farthest 1% of each amount is left out, or a few trips would squeeze the others into one bar.
farthest = amounts.drop(columns="hour of the day").quantile(0.99)
amounts = amounts.mask(amounts > farthest.reindex(amounts.columns))
turn = rides.groupby("number").cumcount()
"""

EACH_TRIP = """\
import pandas as pd

matches, queries = [!! input_0:matches !!], [!! input_0:queries !!]

""" + SAMPLE + """
# The trips that the scatter plot draws, 1,500 of each query, those that the histogram counts, up to 50,000 of each, and
# the queries.
rows = amounts.assign(number=rides["number"])
dots = rows.assign(match=rides["match"])[turn < 1500]
return dots, rows[turn < 50_000], queries[["query", "number"]].assign(currency=[!! input_0:trips !!]["currency"].iloc[0])
"""

TRIP_ENDS = """\
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

matches, queries, area = [!! input_0:matches !!], [!! input_0:queries !!], [!! input_1:area !!]

# How many trips start, and how many end, in each cell of a grid of 640 cells along the longer side of the area, each trip
# once. The darkest color is for the busiest 1% of the cells of both, and the others follow the square root.
crs = area.estimate_utm_crs()
west, south, east, north = area.to_crs(crs).total_bounds
size = max(east - west, north - south) / 640
shape = int(np.ceil((north - south) / size)), int(np.ceil((east - west) / size))
trips, cells = matches.drop_duplicates("trip"), np.zeros((2, *shape), "float32")
for band, end in enumerate(("start", "end")):
    points = gpd.GeoSeries(gpd.points_from_xy(trips[f"{end}_lon"], trips[f"{end}_lat"]), crs=4326).to_crs(crs)
    row, column = (north - points.y.to_numpy()) // size, (points.x.to_numpy() - west) // size
    there = (row >= 0) & (row < shape[0]) & (column >= 0) & (column < shape[1])
    np.add.at(cells[band], (row[there].astype(int), column[there].astype(int)), 1)
busiest = np.quantile(cells[cells > 0], 0.99) if cells.any() else 1
path = curio_output_file("where-trips-start-and-end.tif")
with rasterio.open(path, "w", driver="GTiff", height=shape[0], width=shape[1], count=2, dtype="float32", nodata=0, compress="deflate",
                   crs=crs, transform=rasterio.transform.from_origin(west, north, size, size)) as raster:
    raster.write(np.sqrt(cells / busiest).clip(0, 1))

""" + SAMPLE + """
# The two ends of the trips that the scatter plot draws, with the same amounts, by which a brush there lights them here.
dots, ends = amounts.assign(match=rides["match"])[turn < 1500], {}
for end in ("start", "end"):
    lon, lat = rides.loc[dots.index, f"{end}_lon"], rides.loc[dots.index, f"{end}_lat"]
    ends[f"{end}s"] = gpd.GeoDataFrame(dots, geometry=gpd.points_from_xy(lon, lat), crs=4326)[lon.notna() & lat.notna()]
return {"area": area, "density": rasterio.open(path), "queries": queries[queries.geometry.notna()], **ends}
"""

# ---------------------------------------------------------------------------
# The maps
# ---------------------------------------------------------------------------

#: The line around the area goes first and does not show: a map keeps of its other layers what lies in the box of the first one.
AREA = {"dataRef": "area", "isSkip": True, "title": "The area shown"}
#: The queries' colors on a map, by their numbers, as text.
BY_QUERY = {"getFnv": "number", "getFnvType": "categorical", "colorMapDomain": [str(n) for n in range(1, len(QUERIES) + 1)], "colorMapCategoryColors": QUERIES}


def a_map(layers: list, **more) -> dict:
    return {**more, "basemap": {"source": "osmLight"}, "highlightColor": LIT, "layerRefs": [AREA, *layers]}


QUERY_MAP = {"map": a_map([
    {"dataRef": "places", "title": "Places", "color": "#8fa3b8", "opacity": 0.25, "stroke": "#5f7387", "isPick": True, "selectFields": ["place"]},
    {"dataRef": "regions", "title": "Regions", "color": QUERIES[0], "opacity": 0.3, "stroke": QUERIES[0]},
    {"dataRef": "arrows", "title": "Arrows", "color": LIT, "width": 60},
])}


def ends_map(table: str, band: int, title: str, color: str) -> dict:
    """One of the two maps: a band of the raster under the dots of one end of the sampled trips."""
    return a_map([
        {"dataRef": "density", "title": title, "getFnv": f"band_{band}", "colorMapInterpolator": "interpolateYlOrRd", "colorMapRange": [0, 1], "legend": True},
        {"dataRef": "queries", "title": "What is asked about", **BY_QUERY, "width": 60},
        {"dataRef": table, "title": "1,500 trips of each query", "color": color, "opacity": 0.35, "pointSize": 60, "isPick": True, "selectFields": ["match"]},
    ], id=table)


END_MAPS = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": [ends_map("starts", 1, "Trips that start here, from few to many", STARTS), ends_map("ends", 2, "Trips that end here, from few to many", ENDS)],
}

# ---------------------------------------------------------------------------
# The charts
# ---------------------------------------------------------------------------

VEGA = "https://vega.github.io/schema/vega-lite/v6.json"
#: The text of every chart: a dashboard shows it at about two thirds of this size.
CONFIG = {
    "view": {"stroke": None},
    "axis": {"labelFontSize": 13, "titleFontSize": 13, "titleFontWeight": 400, "labelColor": SOFT, "titleColor": SOFT, "gridColor": "#ececee", "domainColor": "#c9c9cf", "tickColor": "#c9c9cf"},
}
QUERY_COLOR = {"field": "number", "type": "nominal", "legend": None, "scale": {"domain": list(range(1, len(QUERIES) + 1)), "range": QUERIES}}


def key(table: str, width: int) -> dict:
    """The queries' names beside their colors, in one row, from the table that holds them. It stands in for a legend, whose
    colors would follow the queries that a brush leaves."""
    return {
        "data": {"name": table}, "width": width, "height": 16,
        "transform": [{"joinaggregate": [{"op": "count", "as": "queries"}]}],
        "encoding": {"x": {"field": "number", "type": "ordinal", "axis": None, "scale": {"type": "band"}, "bandPosition": 0}},
        "layer": [
            {"mark": {"type": "square", "size": 110, "opacity": 1, "xOffset": 6}, "encoding": {"color": QUERY_COLOR}},
            {"mark": {"type": "text", "align": "left", "dx": 17, "fontSize": 13, "color": INK, "limit": {"expr": f"{width} / datum.queries - 24"}},
             "encoding": {"text": {"field": "query", "type": "nominal"}}},
        ],
    }


#: The menus of *What trips are like*, as its document names them: each is a column's own name.
AMOUNT, ACROSS, UP = "[!! amount !!]", "[!! across !!]", "[!! up !!]"
PANE_WIDTH, PANE_HEIGHT = 300, 182
#: How many trips of a query each bar has, as a share of those of the query that are counted.
SHARES = [
    {"aggregate": [{"op": "count", "as": "trips"}], "groupby": ["number", "from", "to"]},
    {"joinaggregate": [{"op": "sum", "field": "trips", "as": "of"}], "groupby": ["number"]},
    {"calculate": "datum.trips / datum.of", "as": "share"},
    {"calculate": "(datum.from + datum.to) / 2", "as": "middle"},
    {"impute": "share", "key": "middle", "value": 0, "groupby": ["number"]},
]
BARS = {
    "data": {"name": "input_1"}, "width": PANE_WIDTH, "height": PANE_HEIGHT,
    "transform": [{"filter": f"isValid(datum['{AMOUNT}'])"}, {"bin": {"maxbins": "[!! bars !!]"}, "field": AMOUNT, "as": ["from", "to"]}],
    "encoding": {
        "x": {"field": "middle", "type": "quantitative"},
        "y": {"field": "share", "type": "quantitative", "title": None, "axis": {"format": "%", "tickCount": 4}},
        "color": QUERY_COLOR,
    },
    "layer": [
        {
            "data": {"name": "input_0"},
            "transform": [{"aggregate": [{"op": "max", "field": AMOUNT, "as": AMOUNT}]}],
            "params": [{"name": "stretch", "select": {"type": "interval", "encodings": ["x"]}}],
            "mark": {"type": "rule", "opacity": 0},
            "encoding": {"x": {"field": AMOUNT, "type": "quantitative", "title": f"{AMOUNT}, as a share of each query's trips"}, "y": {"value": 0}, "color": {"value": INK}},
        },
        {"transform": SHARES, "mark": {"type": "line", "interpolate": "step", "strokeWidth": 1.5, "opacity": 0.25}},
        {"transform": [{"filter": {"param": "box"}}, *SHARES], "mark": {"type": "line", "interpolate": "step", "strokeWidth": 2}},
    ],
}
POINTS = {
    "data": {"name": "input_0"}, "width": PANE_WIDTH, "height": PANE_HEIGHT,
    "transform": [{"filter": f"isValid(datum['{ACROSS}']) && isValid(datum['{UP}'])"}],
    "encoding": {
        "x": {"field": ACROSS, "type": "quantitative", "title": f"{ACROSS}, and {UP} upward"},
        "y": {"field": UP, "type": "quantitative", "title": None, "axis": {"tickCount": 5}},
    },
    "layer": [
        {"params": [{"name": "box", "select": {"type": "interval"}}], "mark": {"type": "circle", "size": 10, "opacity": 0.12, "color": "#8b8b95"}},
        {"transform": [{"filter": {"param": "stretch"}}], "mark": {"type": "circle", "size": 14, "opacity": 0.5}, "encoding": {"color": QUERY_COLOR}},
    ],
}
SAID = {
    "data": {"name": "input_2"}, "width": 2 * PANE_WIDTH + 80, "height": 14,
    "transform": [{"filter": "datum.number === 1"}, {"calculate": "'Drag over the bars or the dots to light those trips on the maps. The farthest 1% is left out. Money: ' + datum.currency + '.'", "as": "says"}],
    "mark": {"type": "text", "align": "left", "fontSize": 12, "color": SOFT},
    "encoding": {"x": {"value": 0}, "text": {"field": "says", "type": "nominal"}},
}
AMOUNT_PANES = {
    "$schema": VEGA,
    "vconcat": [key("input_2", 2 * PANE_WIDTH + 80), {"hconcat": [BARS, POINTS], "spacing": 26}, SAID],
    "spacing": 8,
    "config": CONFIG,
}


def menu(name: str, label: str, default: str, choices: list) -> dict:
    return {"name": name, "type": "choice", "label": label, "default": default, "options": {"choices": choices, "display": "dropdown"}}


AMOUNT_MENUS = [
    menu("amount", "Amount, on the left", "minutes", AMOUNTS),
    {"name": "bars", "type": "number", "label": "Bars, at the most", "default": 30, "options": {"min": 2, "max": 200, "step": 1}},
    menu("across", "Across, on the right", "hour of the day", AMOUNTS),
    menu("up", "Up, on the right", "minutes", AMOUNTS),
]
#: The widgets that stand for a whole value of a document, written without quotes.
ALONE = ["bars"]


def document(spec: dict) -> str:
    text = json.dumps(spec, indent=2, ensure_ascii=False)
    for name in ALONE:
        text = text.replace(f'"[!! {name} !!]"', f"[!! {name} !!]")
    return text


# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

#: id, type, title, goal, content, its widgets, its width and height on the canvas.
NODES = [
    ("taxi-records", LOADING, "Trips", "Load the trips, each with its two ends, its times and its amounts.", TRIPS, dataset(TRIPS_DATA), None),
    ("city-places", LOADING, "Places", "Load the places that a trip can start or end in, those asked about first, and the area that the maps show.", PLACES, dataset(PLACES_DATA), None),
    ("drawn-queries", EDITOR, "Queries", "Ask for trips on the map: by a place, by a region drawn on it, or by an arrow from one to another.", DRAWN, [], (640, 560)),
    ("query-map", AUTARK, "Query map", "Draw the places, the regions and the arrows, to edit them on.", document(QUERY_MAP), [], (900, 780)),
    ("matched-trips", MATCH, "Trips of each query", "Find the trips that each query takes, by where they start and end.", MATCH_CODE, MATCH_WIDGETS, None),
    ("amounts-of-trips", PYTHON, "Each trip", "Work out the amounts of each trip, and draw a sample of each query.", EACH_TRIP, [], None),
    ("amount-panes", VEGA_LITE, "What trips are like", "Show one amount of the trips as a histogram, and two of them against each other.", document(AMOUNT_PANES), AMOUNT_MENUS, (800, 590)),
    ("trip-ends", PYTHON, "Starts and ends", "Count the trips that start and that end in each cell of a grid, and take the ends of the sample.", TRIP_ENDS, [], None),
    ("end-maps", AUTARK, "Where trips start and end", "Draw where the trips start beside where they end.", document(END_MAPS), [], (1000, 620)),
]
#: From, to, in the order of each node's circles from the top: the first is input_0.
EDGES = [
    ("city-places", "drawn-queries"), ("drawn-queries", "query-map"),
    ("taxi-records", "matched-trips"), ("drawn-queries", "matched-trips"),
    ("matched-trips", "amounts-of-trips"), ("amounts-of-trips", "amount-panes"),
    ("matched-trips", "trip-ends"), ("drawn-queries", "trip-ends"), ("trip-ends", "end-maps"),
]
#: The views that light each other: a node, or one map of it, by its id.
LINKED = [("drawn-queries", "query-map"), ("amount-panes", "end-maps@starts"), ("amount-panes", "end-maps@ends")]
#: The dashboard: where each pinned node stands, x, y, width and height.
LAYOUT = {"amount-panes": (1010, 0, 800, 590), "end-maps": (0, 0, 1000, 620)}


def build() -> dict:
    nodes = []
    for node_id, typ, title, goal, content, widgets, size in NODES:
        ports = {} if typ == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}
        pinned = dict(zip(("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"), LAYOUT[node_id]), dashboardPinned=True) if node_id in LAYOUT else {}
        nodes.append({"id": node_id, "type": typ, "x": 0, "y": 0, **(dict(zip(("width", "height"), size)) if size else {}), "content": content, **ports,
                      "goal": goal, "metadata": {"keywords": [], **({"widgets": widgets} if widgets else {})}, "title": title, **pinned})
    edges, circles = [], {}
    for source, target in EDGES:
        at = circles[target] = circles.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    for ends in LINKED:
        (source, _, one), (target, _, other) = (end.partition("@") for end in ends)
        handles = [f"in/out@{view}" if view else "in/out" for view in (one, other)]
        edges.append({"id": f"reactflow__edge-{source}{handles[0]}-{target}{handles[1]}", "type": "Interaction", "source": source, "sourceHandle": handles[0],
                      "target": target, "targetHandle": handles[1]})
    flow = {"dataflow": {
        "categories": {"city": ["New York"], "topic": ["Mobility and streets"], "complexity": ["Advanced"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": "Where do taxis drop people off, and pick hardly anyone up?",
        "task": "Find where taxis drop people off and pick hardly anyone up.",
        "timestamp": 0,
        "provenance_id": "taxivis-new-york-trips",
        "packages": [PACKAGE.name],
        "datasets": [{"datasetId": held, "dirName": f"{held}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [], "installedAt": STAMP}
                     for held in (TRIPS_DATA, PLACES_DATA)],
    }}
    places, report = tidy_layout(flow["dataflow"], _template_index())
    assert not report["overlaps"], report
    for node in nodes:
        node["x"], node["y"] = places[node["id"]]
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 51.")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    out = parser.parse_args().out
    out.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
