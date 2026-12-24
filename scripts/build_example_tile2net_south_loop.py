#!/usr/bin/env python3
"""Write example 41, what a sidewalk network drawn from an aerial photo is
worth: Tile2Net on blocks of Chicago's South Loop that a person picks on Cook
County's photo, and four analyses of the network it finds.

- A Data Loading node reads the photo, an endpoint of the Discovery Catalog,
  and an Autark map streams it. The map's selected tiles are the blocks that
  Extract Sidewalks reads: its code holds them as the tag ``blocks``.
- Extract Sidewalks is the package's own node, its code and its widget read
  from ``packages/model.curio.tile2net@1``. Only the tiles its line names
  change.
- The analyses are those of the package's skill: the network's length by kind
  and its connected parts, OpenStreetMap's sidewalks beside it, Project
  Sidewalk's labels by line, and the shortest walk between two places.
- Every map opens on the sixteen windows of the blocks, at the same size
  (``CAMERA``), so they can be compared, and the photo's maps ask for the same
  tiles.
- The block picker, the comparison's map, the walk's two widgets and the
  network's map with its plot are pinned to the dashboard.

    python scripts/build_example_tile2net_south_loop.py [--photo <dataset id>] [--out <file>]

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same file. It keeps the layout saved on the canvas (``keep_canvas``).
``--photo`` names another dataset of the same photo, such as the one an add
from the Discovery Catalog makes, for a copy to try on a Curio that lacks the
shipped one; write that copy elsewhere, with ``--out``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples" / "41-tile2net-south-loop-sidewalks.json"
PACKAGE = REPO / "packages" / "model.curio.tile2net@1"
NAME = "Tile2Net: the South Loop's sidewalks from an aerial photo"
PHOTO = "data.cookcounty.aerial-photo-2025"
LABELS = "data.projectsidewalk.chicago-labels"
STAMP = "2026-12-23T00:00:00Z"

#: The node ids, which the tests and the walkthrough name.
LOADER = "loop-photo"
PICKER = "block-picker"
SIDEWALKS = "sidewalks"
MODEL = "model-view"
PARTS = "network-parts"
CHART = "length-chart"
OSM = "loop-osm"
AGAINST = "against-osm"
OSM_MAP = "osm-map"
BY_LINE = "loop-labels"
WALK = "loop-walk"
NETWORK = "network-map"
EXPORT = "network-file"

#: The blocks: the 256 photo tiles of zoom 19 of sixteen windows of zoom 17,
#: from LaSalle Street to Grant Park, between Jackson Boulevard and 11th Street.
BLOCKS = [f"19/{x}/{y}" for y in range(194864, 194880) for x in range(134520, 134536)]
#: Where every map opens: the middle of those windows. At this zoom they take
#: 446 px a side, so a map from 447 to 891 px a side shows them whole and asks
#: the photo's service for the same tiles.
CAMERA = {"center": [-87.626953, 41.873651], "zoom": 15.8}
#: The network's map, which has no photo: the same blocks at the same size, moved
#: up 72 px to leave its legend, five lines tall, room under them.
NETWORK_CAMERA = {"center": [-87.626953, 41.87233], "zoom": 15.8}

#: One color for each kind of line, on every map, in the plot and in the chart:
#: the first three of Dark2, d3's scheme, which a raster and a plot take by its
#: name alone. OpenStreetMap has its sixth.
KINDS = {"sidewalk": "#1b9e77", "crosswalk": "#d95f02", "sidewalk_connection": "#7570b3"}
OSM_COLOR = "#e6ab02"
WALK_COLOR = "#1d4ed8"
#: Picked and lit, on the network's map and in its plot alike.
PICKED = "#111111"

LOADER_CODE = """\
collection = curio_load_collection("{photo}")

return collection
"""


def streamed(chip: str) -> dict:
    """A map's photo, drawn from the input *chip* names, straight from its service."""
    return {"source": {"urlTemplate": chip, "attribution": ""}}


PICKER_SPEC = {
    "map": {
        "basemap": {**streamed("[!! input_0 !!]"), "isPick": True, "pickZoom": 19},
        "camera": CAMERA,
        "layerRefs": [],
    }
}

#: The classes the raster holds, by their codes: sidewalk, crosswalk and road,
#: in the first, second and eighth colors of Dark2, the kinds' green and orange
#: and a gray. Codes 4 to 8, which the raster never holds, take those between.
CLASS_CODES = ["0", "2", "4", "5", "6", "7", "8", "1"]
CLASSES = {"sidewalk": KINDS["sidewalk"], "crosswalk": KINDS["crosswalk"], "road": "#666666"}
MODEL_SPEC = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": [
        {
            "id": "classes",
            "basemap": streamed("[!! input_0 !!]"),
            "camera": CAMERA,
            "layerRefs": [
                {
                    "dataRef": "[!! input_1:classes !!]",
                    "title": "Class of each pixel",
                    "getFnv": "band_1",
                    "colorMapInterpolator": "schemeDark2",
                    "colorMapDomain": CLASS_CODES,
                    "opacity": 0.65,
                },
                {
                    # The areas of the crosswalks, which carry the legend: a
                    # raster's own names its codes.
                    "dataRef": "[!! input_1:crossing_polygons !!]",
                    "title": "Class",
                    "getFnv": "f_type",
                    "colorMapDomain": list(CLASSES),
                    "colorMapCategoryColors": list(CLASSES.values()),
                    "stroke": False,
                    "legend": True,
                },
            ],
        },
        {
            "id": "areas",
            "camera": CAMERA,
            "layerRefs": [
                {
                    "dataRef": "[!! input_1:confidence !!]",
                    "title": "Confidence, 255 for sure",
                    "getFnv": "band_1",
                    "colorMapInterpolator": "interpolateGreys",
                    "colorMapReverse": True,
                    "colorMapRange": [0, 255],
                    "transferFunction": {"opacityMin": 1, "opacityMax": 1},
                    "legend": True,
                },
                {"dataRef": "[!! input_1:coverage !!]", "title": "Blocks", "isSkip": True},
                {"dataRef": "[!! input_1:sidewalk_polygons !!]", "title": "Sidewalk areas", "color": KINDS["sidewalk"],
                 "opacity": 0.4, "stroke": False},
                {"dataRef": "[!! input_1:crossing_polygons !!]", "title": "Crosswalk areas", "color": KINDS["crosswalk"],
                 "opacity": 0.4, "stroke": False},
                {
                    "dataRef": "[!! input_1:pedestrian_network_map !!]",
                    "title": "Lines",
                    "getFnv": "f_type",
                    "colorMapDomain": list(KINDS),
                    "colorMapCategoryColors": list(KINDS.values()),
                    "width": 3,
                },
            ],
        },
    ],
}

#: The skill's lengths by kind and its connected parts, in one table: each line
#: is of one part, and the lines are counted by part and kind.
PARTS_CODE = """\
import networkx as nx
import pandas as pd
import shapely

lines = [!! input_0:pedestrian_network !!]
# Split the lines where they cross or touch, to the centimeter, in meters in
# the area's UTM zone: pieces meet where they share an end.
metric = lines.to_crs(lines.estimate_utm_crs())
graph = nx.MultiGraph()
for piece in shapely.get_parts(shapely.union_all(metric.geometry.values, grid_size=0.01)):
    graph.add_edge(piece.coords[0], piece.coords[-1], length_m=piece.length)

# The connected parts, the longest first, and each line's part, by its first corner.
parts = sorted(nx.connected_components(graph), key=lambda corners: -graph.subgraph(corners).size("length_m"))
part_of = {corner: part for part, corners in enumerate(parts, 1) for corner in corners}
starts = shapely.get_coordinates(shapely.set_precision(shapely.get_point(metric.geometry.values, 0), 0.01))
lines["part"] = [part_of.get(tuple(start)) for start in starts]

dangling = sum(1 for _, degree in graph.degree() if degree == 1)
print(f"{len(lines):,} lines, {lines['length_m'].sum() / 1000:.1f} km, in {len(parts)} parts, with {dangling} dangling ends")
return lines.groupby(["part", "f_type"], as_index=False).agg(lines=("segment_id", "size"), length_m=("length_m", "sum"))
"""

CHART_SPEC = {
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "description": "The network's length in its two longest connected parts and in all the others, by kind of line.",
    "transform": [
        {"joinaggregate": [{"op": "max", "field": "part", "as": "parts"}, {"op": "sum", "field": "length_m", "as": "all"}]},
        {"calculate": "min(datum.part, 3)", "as": "rank"},
        {"calculate": "['Longest part', 'Second part', 'The other ' + (datum.parts - 2)][datum.rank - 1]", "as": "of"},
    ],
    "encoding": {
        "y": {"field": "of", "type": "nominal", "title": None, "sort": {"field": "rank", "op": "min"}, "axis": {"labelFontSize": 12}},
    },
    "layer": [
        {
            "mark": {"type": "bar", "height": {"band": 0.62}},
            "encoding": {
                "x": {"aggregate": "sum", "field": "length_m", "type": "quantitative", "title": "Length (m)"},
                "color": {"field": "f_type", "type": "nominal", "title": "Kind of line",
                          "scale": {"domain": list(KINDS), "range": list(KINDS.values())},
                          "legend": {"orient": "top"}},
                "tooltip": [
                    {"field": "of", "type": "nominal", "title": "Part"},
                    {"field": "f_type", "type": "nominal", "title": "Kind of line"},
                    {"aggregate": "sum", "field": "lines", "type": "quantitative", "title": "Lines"},
                    {"aggregate": "sum", "field": "length_m", "type": "quantitative", "title": "Length (m)", "format": ",.0f"},
                ],
            },
        },
        {
            "transform": [
                {"aggregate": [{"op": "sum", "field": "length_m", "as": "m"}, {"op": "max", "field": "all", "as": "all"}],
                 "groupby": ["of", "rank"]},
                {"calculate": "format(datum.m, ',.0f') + ' m, ' + format(datum.m / datum.all, '.0%')", "as": "label"},
                {"calculate": "datum.m * 1.3", "as": "room"},
            ],
            "encoding": {"x": {"field": "m", "type": "quantitative"}},
            "layer": [
                {"mark": {"type": "text", "align": "left", "dx": 6, "fontSize": 12}, "encoding": {"text": {"field": "label"}}},
                {"mark": {"type": "rule", "opacity": 0}, "encoding": {"x2": {"field": "room"}}},
            ],
        },
    ],
}

#: The Loop's box, the box its OpenStreetMap extract is cut at: west, south,
#: east and north.
LOOP = [-87.6382474, 41.8673, -87.6024757, 41.8906361]
OSM_SPEC = {
    "data": [
        {
            "type": "osm",
            "pbfFileUrl": "docs/examples/data/chicago_loop.osm.pbf",
            "queryArea": {"bbox": LOOP},
            "outputTableName": "osm",
            "tagSets": [
                {
                    "name": "sidewalks",
                    "type": "polylines",
                    "tags": [{"key": "footway", "value": "sidewalk"}, {"key": "footway", "value": "crossing"}],
                }
            ],
        }
    ]
}

#: The skill's comparison: a window that Tile2Net draws no line in counts for
#: neither side, and what lies beyond the extract does not either.
AGAINST_CODE = """\
import pandas as pd
from shapely import box

lines = [!! input_0:pedestrian_network !!]
tiles = [!! input_0:coverage !!]
# In meters, in the area's UTM zone, OpenStreetMap's lines cut to the tiles that
# Tile2Net draws lines from: none of a window with fewer than 13 of its 16.
utm = lines.estimate_utm_crs()
ours, osm = lines.to_crs(utm), [!! input_1:osm_sidewalks_polylines !!].to_crs(utm)
theirs = osm.clip(tiles[tiles["vectorized_context"]].to_crs(utm).union_all())
# A line is found by the other when at least half of it lies within 5 m of the
# other's lines.
theirs_near = theirs.intersection(ours.buffer(5).union_all()).length
# The extract is of the Loop alone, so a line that reaches beyond it is left out.
known = lines.within(box(*osm.to_crs(4326).total_bounds))
if not known.all():
    print(f"{(~known).sum()} of Tile2Net's {len(ours)} lines reach beyond this extract of OpenStreetMap and are left out")
ours = ours[known]
ours_near = ours.intersection(osm.buffer(5).union_all()).length
if len(ours):
    print(f"{ours_near.sum() / ours.length.sum():.0%} of Tile2Net's {ours.length.sum() / 1000:.1f} km lie within 5 m of OpenStreetMap's lines")
if len(theirs):
    print(f"{theirs_near.sum() / theirs.length.sum():.0%} of OpenStreetMap's {theirs.length.sum() / 1000:.1f} km lie within 5 m of Tile2Net's lines")
only_ours = ours.loc[ours_near / ours.length < 0.5, ["segment_id", "f_type", "length_m", "geometry"]]
only_theirs = theirs.loc[theirs_near / theirs.length < 0.5, ["geometry"]]
return pd.concat([
    only_ours.assign(found_by="Tile2Net only"),
    only_theirs.assign(found_by="OpenStreetMap only", length_m=only_theirs.length),
], ignore_index=True).to_crs(4326)
"""

#: The two sides of the comparison, told apart by a color-blind person too and
#: on the photo, where a dark outline carries them.
SIDES = {"Tile2Net only": "#38bdf8", "OpenStreetMap only": OSM_COLOR}
OSM_MAP_SPEC = {
    "map": {
        "basemap": streamed("[!! input_0 !!]"),
        "camera": CAMERA,
        "layerRefs": [
            {"dataRef": "[!! input_1 !!]", "title": "Outline", "color": "#111111", "width": 13},
            {
                "dataRef": "[!! input_1 !!]",
                "title": "Found by",
                "getFnv": "found_by",
                "colorMapDomain": list(SIDES),
                "colorMapCategoryColors": list(SIDES.values()),
                "width": 7,
                "legend": True,
            },
        ],
    }
}

#: The skill's labels by line, the labels read here from the Data Catalog.
BY_LINE_CODE = f"""\
import geopandas as gpd
import pandas as pd

lines = [!! input_0:pedestrian_network !!]
labels = curio_load_data("{LABELS}")
tiles = [!! input_0:coverage !!]
# Project Sidewalk's labels in the tiles that Tile2Net draws lines from, each
# counted on the line nearest it, within 10 m, and on one line alone where two
# are as near, as at a corner.
utm = lines.estimate_utm_crs()
labels = labels.to_crs(utm).clip(tiles[tiles["vectorized_context"]].to_crs(utm).union_all())
near = gpd.sjoin_nearest(labels, lines.to_crs(utm)[["segment_id", "geometry"]], max_distance=10)
near = near[~near.index.duplicated()]
print(f"{{len(near)}} of the {{len(labels)}} labels in the blocks lie within 10 m of a line")
counts = pd.crosstab(near["segment_id"], near["label_type"])
counts["labels"] = counts.sum(axis=1)
out = lines.join(counts, on="segment_id")
out[list(counts.columns)] = out[list(counts.columns)].fillna(0).astype(int)
return out
"""

#: The places a walk starts and ends at, as longitude and latitude, each within
#: 35 m of the network.
PLACES = {
    "Auditorium Theatre": (-87.62527, 41.87608),
    "Congress Plaza Garden": (-87.62394, 41.87592),
    "Columbia College library": (-87.62451, 41.87358),
    "Hilton Chicago": (-87.62458, 41.8725),
    "8th Street Fountain": (-87.62335, 41.87189),
    "Logan Monument": (-87.62346, 41.87062),
}
WALK_WIDGETS = [
    {"name": name, "type": "choice", "label": label, "default": default,
     "options": {"choices": list(PLACES), "display": "dropdown"}}
    for name, label, default in (("walk_from", "Walk from", "Auditorium Theatre"), ("walk_to", "Walk to", "Congress Plaza Garden"))
]
#: The skill's shortest walk, between two named places.
WALK_CODE = """\
import geopandas as gpd
import networkx as nx
import numpy as np
import shapely

# The places a walk starts and ends at, as longitude and latitude.
PLACES = {
""" + "".join(f'    "{name}": {at},\n' for name, at in PLACES.items()) + """\
}
walk_from, walk_to = [!! walk_from !!], [!! walk_to !!]

lines = [!! input_0:pedestrian_network !!]
utm = lines.estimate_utm_crs()
# Split the lines where they cross or touch, to the centimeter, and keep the
# shorter of two pieces between the same ends.
graph = nx.Graph()
for piece in shapely.get_parts(shapely.union_all(lines.to_crs(utm).geometry.values, grid_size=0.01)):
    a, b = piece.coords[0], piece.coords[-1]
    if a != b and piece.length < graph.get_edge_data(a, b, {"length_m": np.inf})["length_m"]:
        graph.add_edge(a, b, length_m=piece.length, piece=piece)
corners = list(graph.nodes)
xy = np.array(corners)
ends = gpd.GeoSeries(gpd.points_from_xy(*zip(PLACES[walk_from], PLACES[walk_to])), crs=4326).to_crs(utm)
away = [np.hypot(xy[:, 0] - p.x, xy[:, 1] - p.y) for p in ends]
start, end = (corners[int(np.argmin(meters))] for meters in away)

# Two places that no line joins, or one with no line near it, have no walk: a
# table with no steps, which the map leaves out.
off = [name for name, meters in zip((walk_from, walk_to), away) if meters.min() > 50]
path = nx.shortest_path(graph, start, end, weight="length_m") if not off and nx.has_path(graph, start, end) else []
steps = [graph.edges[a, b] for a, b in zip(path, path[1:])]
if steps:
    length = sum(step["length_m"] for step in steps)
    print(f"{walk_from} to {walk_to}: {length:.0f} m, {length / np.hypot(start[0] - end[0], start[1] - end[1]):.2f} times the straight line")
elif walk_from == walk_to:
    print("Choose two different places for a walk.")
elif off:
    print(f"No line lies within 50 m of {' or '.join(off)}: pick the blocks around it.")
elif start == end:
    print(f"The same corner of the network is the nearest to {walk_from} and to {walk_to}.")
else:
    print(f"No walk joins {walk_from} and {walk_to}: they are on two parts of the network that do not meet.")
return gpd.GeoDataFrame(
    {"step": range(1, len(steps) + 1), "length_m": [s["length_m"] for s in steps]},
    geometry=[s["piece"] for s in steps], crs=utm,
).to_crs(4326)
"""

#: The network over OpenStreetMap's sidewalks, a wide band, with the walk on
#: top. The blocks come first, since a map cuts every later table to the first.
#: The legend names the band and the walk beside the kinds of line.
LINES = {**KINDS, "OpenStreetMap": OSM_COLOR, "walk": WALK_COLOR}
NETWORK_SPEC = {
    "layout": {"type": "horizontal", "gap": 8},
    "map": {
        "id": "network",
        "style": "light",
        "highlightColor": PICKED,
        "camera": NETWORK_CAMERA,
        "layerRefs": [
            {"dataRef": "[!! input_0:coverage !!]", "title": "Blocks", "color": "#e2e8f0", "stroke": False},
            {"dataRef": "[!! input_1:osm_sidewalks_polylines !!]", "title": "OpenStreetMap", "color": OSM_COLOR,
             "opacity": 0.5, "width": 18},
            {
                "dataRef": "[!! input_2 !!]",
                "title": "Lines",
                "getFnv": "f_type",
                "colorMapDomain": list(LINES),
                "colorMapCategoryColors": list(LINES.values()),
                "width": 9,
                "isPick": True,
                "selectFields": ["segment_id"],
                "legend": True,
            },
            {"dataRef": "[!! input_3 !!]", "title": "Walk", "color": WALK_COLOR, "width": 16},
        ],
    },
    "plot": {
        "id": "labels",
        "dataRef": "[!! input_2 !!]",
        "mark": "scatter",
        "title": "Project Sidewalk's labels by line",
        "axis": ["length_m", "labels"],
        "axisLabels": ["Length of the line (m)", "Labels within 10 m"],
        "color": "f_type",
        "categoricalColorMapInterpolator": "schemeDark2",
        "colorMapDomain": list(KINDS),
        "highlightColor": PICKED,
        "events": ["click", "brush"],
        "selectFields": ["segment_id"],
        "width": "auto",
        "height": 590,
        # Autark's own margins but for the left, 40: it places the left title by
        # the canvas's zoom, so there a dataflow just opened cut its letters.
        "margins": {"left": 50, "right": 20, "top": 80, "bottom": 50},
    },
    "links": [{"source": "labels", "target": "network", "layer": "Lines"}],
}

TEMPLATE = next(t for t in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]
                if t["id"] == "extract-sidewalks")
SIDEWALKS_CODE = (PACKAGE / TEMPLATE["source"]).read_text(encoding="utf-8")
assert SIDEWALKS_CODE.count("tiles=None") == 1, "Extract Sidewalks names its tiles another way now."
SIDEWALKS_CODE = SIDEWALKS_CODE.replace("tiles=None", "tiles=[!! selection blocks !!]")
EXPORT_CODE = (REPO / "packages" / "curio.builtin@1" / "sources" / "data-export.py").read_text(encoding="utf-8")
EXPORT_WIDGETS = [
    {"name": "file_name", "type": "text", "label": "File name", "default": "south-loop"},
    {"name": "part", "type": "text", "label": "Part", "default": ""},
]


def grammar(document: dict) -> str:
    return json.dumps(document, indent=2)


AUTARK = "curio.builtin/autk-grammar"
PYTHON = "curio.builtin/python-computation"
#: id, type, title, goal, content, x, y, width, height, and what its metadata
#: holds. The places are the ones ``scripts/tidy_example_layout.py`` gives for
#: these sizes, this order and the wires below: after a change of any, write
#: the file, tidy it with ``--write``, and put its places here.
NODES = [
    (LOADER, "curio.builtin/data-loading", "County's photo",
     "Read Cook County's aerial photo of 2025, an endpoint of the Discovery Catalog, whose service streams it to the maps.",
     LOADER_CODE, 0, 1322, 570, 350, {}),
    (PICKER, AUTARK, "Pick the blocks",
     "Stream the photo, on which a double-click picks the blocks for Tile2Net to read or drops them.",
     grammar(PICKER_SPEC), 690, 1617, 550, 560, {}),
    (SIDEWALKS, "model.curio.tile2net/extract-sidewalks", "Sidewalks",
     "Find the sidewalks, crosswalks and roads of the picked blocks with Tile2Net, and draw the network from them.",
     SIDEWALKS_CODE, 1360, 1084, 570, 350,
     {"widgets": TEMPLATE["widgets"],
      "selections": [{"name": "blocks", "node": PICKER, "column": "tile_id", "ids": BLOCKS}]}),
    (MODEL, AUTARK, "What the model sees, and the areas and lines it keeps",
     "Draw the class of each pixel over the photo, beside the model's confidence under the areas and the lines drawn from it.",
     grammar(MODEL_SPEC), 2050, 2150, 1195, 660, {}),
    (EXPORT, "curio.builtin/data-export", "Export",
     "Hand on all that the model returned as files: the network and the areas as GeoJSON, the classes and the confidence as GeoTIFF.",
     EXPORT_CODE, 2385, 0, None, None, {"widgets": EXPORT_WIDGETS}),
    (PARTS, PYTHON, "Kinds and parts",
     "Count the network's lines and their length by kind and by connected part, and its dangling ends.",
     PARTS_CODE, 2385, 430, None, None, {}),
    (CHART, "curio.builtin/vis-vega", "Length by part",
     "Chart the length of the network's two longest parts and of all the others, by kind of line.",
     grammar(CHART_SPEC), 3688, 372, 550, 350, {}),
    (OSM, AUTARK, "OpenStreetMap",
     "Load the sidewalks and crossings that OpenStreetMap maps in the Loop from the repository's extract.",
     grammar(OSM_SPEC), 0, 1752, 570, 350, {}),
    (AGAINST, PYTHON, "Against OSM",
     "Keep the lines that Tile2Net alone or OpenStreetMap alone has: less than half of each lies within 5 m of the other's lines.",
     AGAINST_CODE, 2385, 1720, None, None, {}),
    (OSM_MAP, AUTARK, "Only in Tile2Net, or only in OpenStreetMap",
     "Draw the lines that Tile2Net alone has and those that OpenStreetMap alone has on the photo.",
     grammar(OSM_MAP_SPEC), 3646, 1592, 632, 720, {}),
    (BY_LINE, PYTHON, "Labels by line",
     "Count Project Sidewalk's labels on the line nearest each, within 10 m.",
     BY_LINE_CODE, 2385, 860, None, None, {}),
    (WALK, PYTHON, "The walk",
     "Find the shortest walk between two places on the network, or say that none joins them.",
     WALK_CODE, 2385, 1290, None, None, {"widgets": WALK_WIDGETS}),
    (NETWORK, AUTARK, "The network, its labels and a walk",
     "Draw the network by kind of line over OpenStreetMap's sidewalks, with the walk on top, beside each line's length and labels.",
     grammar(NETWORK_SPEC), 3365, 802, 1195, 710, {}),
]
#: source, target, in the order of the target's inputs: the first is input_0.
EDGES = [
    (LOADER, PICKER), (PICKER, SIDEWALKS),
    (PICKER, MODEL), (SIDEWALKS, MODEL),
    (SIDEWALKS, PARTS), (PARTS, CHART),
    (SIDEWALKS, AGAINST), (OSM, AGAINST), (PICKER, OSM_MAP), (AGAINST, OSM_MAP),
    (SIDEWALKS, BY_LINE), (SIDEWALKS, WALK),
    (SIDEWALKS, NETWORK), (OSM, NETWORK), (BY_LINE, NETWORK), (WALK, NETWORK),
    (SIDEWALKS, EXPORT),
]
#: The dashboard, across 1280 px: the blocks beside the comparison, then the
#: walk's two widgets in place of its code, beside the network and its plot.
LAYOUT = {
    PICKER: {"dashboardX": 0, "dashboardY": 0, "dashboardWidth": 635, "dashboardHeight": 500},
    OSM_MAP: {"dashboardX": 645, "dashboardY": 0, "dashboardWidth": 635, "dashboardHeight": 500},
    WALK: {"dashboardX": 0, "dashboardY": 510, "dashboardWidth": 280, "dashboardHeight": 650},
    NETWORK: {"dashboardX": 290, "dashboardY": 510, "dashboardWidth": 990, "dashboardHeight": 650},
}
assert set(LAYOUT) <= {node[0] for node in NODES}, "A key that names no node would silently leave its tile off."


def build(photo: str = PHOTO) -> dict:
    nodes = []
    for node_id, typ, title, goal, content, x, y, width, height, held in NODES:
        size = {"width": width, "height": height} if width else {}
        pinned = {"dashboardPinned": True, **LAYOUT[node_id]} if node_id in LAYOUT else {}
        nodes.append({
            "id": node_id, "type": typ, "x": x, "y": y, **size,
            "content": content.replace("{photo}", photo) if node_id == LOADER else content,
            "out": "DEFAULT", "in": "DEFAULT", "goal": goal, "metadata": {"keywords": [], **held}, "title": title, **pinned,
        })
    edges, inputs = [], {}
    for source, target in EDGES:
        at = inputs[target] = inputs.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out",
                      "target": target, "targetHandle": circle})
    return {"dataflow": {
        "categories": {"city": ["Chicago"], "topic": ["Mobility and streets"], "complexity": ["Advanced"]},
        "nodes": nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "Tile2Net finds the sidewalks, crosswalks and roads of blocks of Chicago's South Loop that a person picks "
            "on Cook County's aerial photo of 2025, which the maps stream from the county's service, and draws the "
            "pedestrian network from them. One node maps what the model sees and how sure it is, and four analyses say "
            "what the network is worth: its length by kind of line and in how many parts, the lines that it or "
            "OpenStreetMap alone has, Project Sidewalk's labels along each line, in a plot linked to the map, and the "
            "shortest walk between two named places. The block picker, the comparison's map, the walk's two choices and "
            "the network's map are pinned to the dashboard, and an export hands on every output as files."
        ),
        "task": "See how good a sidewalk map a model draws from an aerial photo of Chicago's South Loop.",
        "timestamp": 0,
        "provenance_id": "tile2net-south-loop-sidewalks",
        "packages": [PACKAGE.name],
        "datasets": [{"datasetId": dataset, "dirName": f"{dataset}@1", "origin": "imported", "producerNodeId": None,
                      "consumerNodeIds": [], "installedAt": STAMP} for dataset in (photo, LABELS)],
    }}


#: What a save on the canvas sets on a node: kept from the shipped file.
CANVAS_KEYS = ("x", "y", "width", "height")


def keep_canvas(flow: dict) -> dict:
    """Keep the layout arranged on the canvas and saved into the shipped file
    (each node's place and size). A node the file does not have keeps its own
    place."""
    if not OUT.exists():
        return flow
    old = {n["id"]: n for n in json.loads(OUT.read_text(encoding="utf-8"))["dataflow"].get("nodes") or []}
    for n in flow["dataflow"]["nodes"]:
        if n["id"] not in old:
            continue
        for key in CANVAS_KEYS:
            if key in old[n["id"]]:
                n[key] = old[n["id"]][key]
            else:
                n.pop(key, None)
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 41.")
    parser.add_argument("--photo", default=PHOTO, help="another dataset of the same photo, for a copy to try elsewhere")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    args = parser.parse_args()
    if args.photo != PHOTO and args.out.resolve() == OUT:
        parser.error("a copy with another photo is not the shipped file: name another one with --out")
    args.out.write_text(json.dumps(keep_canvas(build(args.photo)), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
