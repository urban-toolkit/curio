#!/usr/bin/env python3
"""Write examples 43 and 44, the neural view field on Lower Manhattan, and the
test dataflow that makes the views 43 learns from.

- The three begin with the same nodes that load: the city, its buildings, and
  one that shapes them and names each surface's class. Nothing after them names
  a place, a source or a coordinate system (``test_view_field_examples.py``
  holds that).
- 43, *What can be seen from where*, trains the View Field package's network on
  the views of ``data.curio.lower-manhattan-views``, asks it what the windows of
  a building see and what is seen from one place, and searches for places with a
  view one asks for, which Autark then looks from.
- 44, *What a new tower takes*, looks out of the windows around a building drawn
  on the map, with it and without it, in one compute pass of an Autark node.
- *Views of a city* measures the views that 43 learns from. An Autark node does
  it in the browser, so its result is kept as that dataset.

    python scripts/build_example_view_field.py
    python scripts/tidy_example_layout.py docs/examples/43-*.json docs/examples/44-*.json docs/examples/dataflows/views-of-a-city.json --write

AUTHORING-ONLY tooling. The output is deterministic, so a rerun rewrites the
same files. It keeps the places that the second script gave the nodes.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = REPO / "docs" / "examples"
FIELD, STREETMAP, VIEWS = "curio.view-field@1", "curio.openstreetmap@1", "data.curio.lower-manhattan-views"
SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
STAMP = "2026-11-17T00:00:00Z"
#: The area, from the tip of Manhattan up to Canal Street: west, south, east, north.
EXTRACT, BOX = "docs/examples/data/lower_mnt.osm.pbf", [-74.0194, 40.6988, -73.9900, 40.7190]

LOAD, PYTHON, AUTARK, CHART, EDITOR, EXPORT, NOTE = ("curio.builtin/" + kind for kind in (
    "data-loading", "python-computation", "autk-grammar", "vis-vega", "edit-features", "data-export", "note"))

#: What a surface is seen as, and its color. What lies past the data is told apart from the sky.
CLASSES = ["building", "tree", "water", "road", "sidewalk", "surface", "beyond", "sky"]
COLORS = {"building": "#b9b1a5", "tree": "#4f9d5d", "water": "#4a90c2", "road": "#77777f", "sidewalk": "#c9a66b", "surface": "#dfe3cf", "beyond": "#eef0f3", "sky": "#a9d3ee"}
PICKED, QUIET, VIOLET, GREEN = "#ff7f0e", "#c6ccd6", "#7b61b3", "#2ca02c"
#: The lens of the paper's views: 35 degrees, and what stands from 1 to 2,500 m away.
LENS = {"fov": 35, "clip": {"near": 1, "far": 2500}}
MARGINS = {"left": 60, "right": 60, "top": 70, "bottom": 20}


# ---------------------------------------------------------------------------
# A node, an edge, a widget
# ---------------------------------------------------------------------------

def node(name, kind, title, goal, content, *, widgets=(), selections=(), size=None, tile=None):
    """A node: *content* is its code, or its document, *size* its width and height, and *tile* its place on the dashboard."""
    held = {"keywords": [], **({"widgets": list(widgets)} if widgets else {}),
            **({"selections": [{"name": tag, "node": view, "column": column, "ids": []} for tag, view, column in selections]} if selections else {})}
    return {
        "id": name, "type": kind, "x": 0, "y": 0, "content": content if isinstance(content, str) else json.dumps(content, indent=2),
        **({} if kind == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}), "goal": goal, "metadata": held, "title": title,
        **(dict(zip(("width", "height"), size)) if size else {}),
        **(dict(zip(("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight"), tile), dashboardPinned=True) if tile else {}),
    }


def note(name, title, text, size, tile=None):
    return node(name, NOTE, title, "Say what this part shows.", text, size=size, tile=tile)


def of_package(package, template, name, title, goal, *, code=lambda text: text, values=None, **more):
    """A node of a package: its template's code and widgets, with the *values* set here."""
    folder = REPO / "packages" / package
    held = next(t for t in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["templates"] if t["id"] == template)
    values = values or {}
    widgets = [widget | ({"value": values[widget["name"]]} if widget["name"] in values else {}) for widget in held["widgets"]]
    return node(name, f"{package.split('@')[0]}/{template}", title, goal, code((folder / held["source"]).read_text(encoding="utf-8")), widgets=widgets, **more)


def widget(kind, name, label, default, **options):
    return {"name": name, "type": kind, "label": label, "default": default, **({"options": options} if options else {})}


def number(name, label, default, **options):
    return widget("number", name, label, default, **({"step": 1} | options))


def connected(*pairs):
    """An edge for each pair, in the order of the target's inputs: the first is input_0."""
    edges, inputs = [], {}
    for source, target in pairs:
        at = inputs[target] = inputs.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    return edges


def linked(*pairs):
    """An interaction edge for each pair: what is picked in one shows in the other."""
    return [{"id": f"reactflow__edge-{one}in/out-{other}in/out", "type": "Interaction", "source": one, "sourceHandle": "in/out", "target": other, "targetHandle": "in/out"}
            for one, other in pairs]


# ---------------------------------------------------------------------------
# The city, which only its loading nodes know
# ---------------------------------------------------------------------------

#: OpenStreetMap's lines and points made into shapes, and the ground cut so that nothing overlaps.
SHAPES_CODE = """import geopandas as gpd
import pandas as pd
import shapely

# Meters from the middle of a street to its edge, by kind, as Autark draws them.
HALF = {"motorway": 10, "motorway_link": 3.5, "trunk": 8, "trunk_link": 3.5, "primary": 6, "primary_link": 3, "secondary": 5, "secondary_link": 2.5, "tertiary": 4,
        "tertiary_link": 2, "unclassified": 3.5, "residential": 3.5, "service": 2.5, "living_street": 2.5, "road": 3.5, "track": 1.5, "path": 0.75}
land, streets = [!! input_0:city_surface !!], [!! input_0:city_roads !!]


def mapped(name):
    # A city can have no water, or no trees or sidewalks on its map. Its load then hands on no such table.
    try:
        return curio_layer(input_0, name)
    except LookupError:
        return land.iloc[:0]


water, walks, trees = mapped("city_water"), mapped("city_sidewalks_polylines"), mapped("city_trees_points")


def table(shapes, **columns):
    # To a centimeter, without the slivers that are nothing then.
    made = gpd.GeoDataFrame(columns, geometry=shapely.set_precision(list(shapes), 0.01), crs=land.crs)
    return made[made.area >= 0.1].reset_index(drop=True)


# A height OpenStreetMap does not give is 6 m, as an Autark map draws it. A building has one building_id and one name.
pieces = input_1.to_crs(land.crs)
base = pieces["min_height"].fillna(0)
named = pieces.groupby("building_id")["name"].transform("first").fillna("Building " + pieces["building_id"].str.split("/").str[-1])
buildings = table(pieces.geometry, part_id=(pieces["osm_type"] + "/" + pieces["osm_id"].astype(str)).to_numpy(), building_id=pieces["building_id"].to_numpy(),
                  name=named.to_numpy(), height=pieces["height"].fillna(base + 6).to_numpy(), min_height=base.to_numpy())

# A crown is 7 m wide, from 3 m up to its mapped height, or 9 m.
tall = pd.to_numeric(trees["height"], errors="coerce").fillna(9).clip(lower=4) if "height" in trees else pd.Series(9.0, trees.index)
crowns = table(shapely.buffer(trees.geometry.to_numpy(), 3.5, quad_segs=2), tree_id=[f"t{i}" for i in range(len(trees))], height=tall.to_numpy(), min_height=3.0)

# A sidewalk is 3 m wide and lies on a road, and both lie on the rest.
if "tunnel" in streets:
    streets = streets[streets["tunnel"].isna() | (streets["tunnel"] == "no")]
area = shapely.box(*pd.concat([land.geometry, water.geometry]).total_bounds)
sidewalk = shapely.union_all(walks.buffer(1.5, cap_style="flat").to_numpy())
road = shapely.union_all(streets.buffer(streets["highway"].map(HALF).fillna(3.5), cap_style="flat").to_numpy()).difference(sidewalk)
wet = shapely.union_all(water.geometry.make_valid().to_numpy()).difference(shapely.union(sidewalk, road))
parts = {"water": wet, "road": road, "sidewalk": sidewalk, "surface": area.difference(shapely.union_all([sidewalk, road, wet]))}
rows = [(name, part) for name, shape in parts.items() for part in shapely.get_parts(shape.intersection(area)) if part.geom_type == "Polygon"]
ground = table([part for _, part in rows], **{"class": [name for name, _ in rows]})
# What lies past the area, up to 2.6 km away, is told apart from the sky.
west, south, east, north = area.bounds
beyond = table([shapely.box(*sides) for sides in ((west - 2600, south - 2600, east + 2600, south), (west - 2600, north, east + 2600, north + 2600),
                                                  (west - 2600, south, west, north), (east, south, east + 2600, north))], **{"class": ["beyond"] * 4})
# The line around the city, which a map loads first: Autark cuts what comes after to it.
city = shapely.box(*pd.concat([ground.geometry, buildings.geometry, crowns.geometry]).total_bounds).buffer(1, join_style="mitre")
edge = gpd.GeoDataFrame({"name": ["Edge of the city"]}, geometry=[city.boundary], crs=land.crs)

buildings["class"], crowns["class"] = "building", "tree"
for made, kind in ((edge, "polylines"), (ground, "surface"), (beyond, "surface"), (buildings, "buildings"), (crowns, "buildings")):
    made.metadata = {"layerType": kind}
print(len(buildings), "pieces of", buildings["building_id"].nunique(), "buildings,", len(crowns), "trees,", ground["class"].value_counts().to_dict())
return {"edge": edge, "ground": ground, "beyond": beyond, "buildings": buildings, "trees": crowns}
"""


def city():
    """The three nodes with which each dataflow begins, and their edges."""
    nodes = [
        node("city-extract", AUTARK, "City", "Load the tip of Manhattan up to Canal Street from OpenStreetMap, in meters: ground, water, streets, trees and sidewalks.", {
            "workspaces": [{"coordinateFormat": "EPSG:32618", "precisionGrid": 0.01}],
            "data": [{"type": "osm", "pbfFileUrl": EXTRACT, "queryArea": {"bbox": BOX}, "outputTableName": "city",
                      "autoLoadLayers": {"layers": ["surface", "water", "roads"]},
                      "tagSets": [{"name": "trees", "type": "points", "tags": [{"key": "natural", "value": "tree"}]},
                                  {"name": "sidewalks", "type": "polylines", "tags": [{"key": "footway", "value": "sidewalk"}]}]}]}),
        of_package(STREETMAP, "openstreetmap-buildings", "extract-buildings", "Buildings of the area", "Load the area's buildings, a row for each piece, with one building_id for each building.",
                   values={"extract": EXTRACT, "bounds": BOX}),
        node("city-shapes", PYTHON, "Buildings, trees and ground", "Name each surface's class, and shape trees, sidewalks and roads, so that no piece of the ground overlaps another.", SHAPES_CODE),
    ]
    return nodes, [("city-extract", "city-shapes"), ("extract-buildings", "city-shapes")]


# ---------------------------------------------------------------------------
# Layers and passes that several nodes share
# ---------------------------------------------------------------------------

def ground(table, whole=False):
    """The ground, by class. A map first loads the line around the city, so that Autark cuts nothing to the ground's own pieces.
    One that stands at a place or draws windows sees its tables *whole* by itself."""
    kinds = ["surface", "road", "sidewalk", "water"]
    line = [] if whole else [{"dataRef": f"[!! {table}:edge !!]", "title": "Edge of the city", "isSkip": True}]
    return line + [{"dataRef": f"[!! {table}:ground !!]", "title": "Ground", "layerType": "surface", "getFnv": "class", "getFnvType": "categorical",
                    "colorMapDomain": kinds, "colorMapCategoryColors": [COLORS[kind] for kind in kinds], "stroke": False}]


def standing(table, **more):
    return [{"dataRef": f"[!! {table}:buildings !!]", "title": "Buildings", "color": COLORS["building"], **more},
            {"dataRef": f"[!! {table}:trees !!]", "title": "Trees", "color": COLORS["tree"]}]


def counted(table):
    """The city as a pass counts it: each layer by the class its rows name."""
    return [{"id": name, "dataRef": f"[!! {table}:{name} !!]", "type": kind, "classProperty": "class"}
            for name, kind in (("buildings", "buildings"), ("trees", "buildings"), ("ground", "surface"), ("beyond", "surface"))]


BY_CLASS = {"type": "classes", "by": "class", "includeBackground": True, "backgroundLayerType": "sky"}


def seen_from(places, table):
    """A render pass: what share of its view each class fills, from each place, in its direction."""
    return {"compute": [{"type": "render", "outputTableName": "seen", "layers": counted(table),
                         "viewpoints": {"dataRef": f"[!! {places} !!]", "direction": {"bearing": "bearing", "pitch": "pitch"}},
                         "camera": LENS, "tileSize": 64, "aggregation": BY_CLASS}]}


def standing_at(table):
    """A camera at the eye that the data gives, so that no map names a place."""
    return {"standAt": {"dataRef": f"[!! {table}:eye !!]", "direction": {"bearing": "bearing", "pitch": "pitch"}}}


def each_line(table, axis, column, colored, top=1):
    """Parallel coordinates: a line for each row, colored by one of its shares."""
    return {"dataRef": table, "mark": "parallel-coordinates", "axis": [axis], "color": f"share_{colored}", "colorMapInterpolator": "interpolateViridis",
            "colorMapRange": [0, top], "margins": MARGINS, "events": ["brushY"], "selectFields": [column], "markColor": QUIET, "highlightColor": PICKED}


# ---------------------------------------------------------------------------
# 43: what can be seen from where
# ---------------------------------------------------------------------------

INDICES = ["greenness = tree", "openness = sky", "imageability = building",
           "enclosure = (building + tree) / (building + tree + road + sidewalk + surface)", "walkability = sidewalk / (road + sidewalk)", "serenity = water + sky"]

INDICES_CODE = """import re

import pandas as pd

views = [!! input_0:views !!].copy()
shares = pd.DataFrame(views.filter(like="share_")).rename(columns=lambda name: name.removeprefix("share_"))
# Each line is a name and a formula of the shares. Nothing over nothing counts as 0, and so does a class that no view shows.
for line in [!! formulas !!]:
    name, _, formula = line.partition("=")
    assert formula.strip(), f"Write each index as a name and a formula, such as: openness = sky. This line has none: {line}"
    absent = sorted(set(re.findall(r"[A-Za-z_]\\w*", formula)) - set(shares))
    if absent:
        print(f"{name.strip()}: no view shows {', '.join(absent)}, which counts as 0.")
    views[f"index_{name.strip()}"] = shares.assign(**dict.fromkeys(absent, 0.0)).eval(formula).fillna(0).round(4)
return views
"""

PICKED_CODE = """import geopandas as gpd
import numpy as np
import shapely

buildings = [!! input_0:buildings !!]
stand = set(buildings["building_id"])
picked = [one for one in [!! selection buildings !!] if one in stand]
if not picked:
    # Until someone picks: one by its height, the tallest first.
    tallest = buildings.groupby("building_id")["height"].max().sort_values(ascending=False)
    picked = [tallest.index[min(int([!! rank !!]), len(tallest)) - 1]]
picked = buildings[buildings["building_id"].isin(picked)].reset_index(drop=True)
picked.metadata = {"layerType": "buildings"}
# Where a map of them opens: from the southwest, far enough to hold them whole, and the lower they are the more from above.
west, south, east, north = picked.total_bounds
tall = picked["height"].max()
way, down, far = np.radians(60), np.radians(max(15, 45 - tall / 10)), 1.3 * max(tall, east - west, north - south) + 60
eye = shapely.Point((west + east) / 2 - far * np.cos(down) * np.sin(way), (south + north) / 2 - far * np.cos(down) * np.cos(way), tall / 2 + far * np.sin(down))
return {"picked": picked, "eye": gpd.GeoDataFrame({"bearing": [60.0], "pitch": [-np.degrees(down)]}, geometry=[eye], crs=picked.crs)}
"""

PLACE_CODE = """import geopandas as gpd
import numpy as np
import shapely

buildings, here, height, toward = [!! input_0:buildings !!], [!! place !!], float([!! height !!]), float([!! bearing !!])
eye = gpd.GeoSeries.from_xy([here["lon"]], [here["lat"]], crs=4326).to_crs(buildings.crs).iloc[0]
# A search for a building's name gives a place inside it. From there one looks out of its wall: the eye goes ahead to a meter in front of it.
there = buildings[(buildings["min_height"] <= height) & (buildings["height"] >= height)]
if there.contains(eye).any():
    ahead = shapely.LineString([eye, (eye.x + 9999 * np.sin(np.radians(toward)), eye.y + 9999 * np.cos(np.radians(toward)))])
    walls = there[there.intersects(ahead)].buffer(1).union_all()
    eye = shapely.get_point(shapely.shortest_line(ahead.difference(walls), eye), 0)
    print("This place lies in a building, so the eye stands a meter in front of its wall.")
return gpd.GeoDataFrame({"view_id": ["here"], "bearing": [toward], "pitch": [float([!! pitch !!])]}, geometry=[shapely.force_3d(eye, height)], crs=buildings.crs)
"""

ERRORS_CODE = """import pandas as pd

errors = [!! input_0:errors !!]
return errors.rename(columns={"field": "the field", "nearest": "the nearest views"}).melt("class", var_name="who", value_name="error")
"""

#: The area to search as the dataflow opens: the shore of the East River.
SEARCH_CODE = """return curio_edit_features(input_0, [
    {"op": "add", "layer": "area", "id": "new-1", "geometry": {"type": "Polygon", "coordinates": [[[583130, 4506230], [583420, 4506110], [583900, 4506260], [584330, 4506690], [584500, 4506900], [584180, 4507090], [583760, 4506700], [583330, 4506560], [583130, 4506230]]]}, "crs": "EPSG:32618", "values": {"name": "Along the East River"}},
], key="part_id", layer="buildings", keys={"trees": "tree_id"}, new_layers=[{"name": "area", "geometry": "Polygon", "properties": [{"name": "name", "type": "text"}]}], crs="EPSG:32618")
"""

STANDING_CODE = """ground, area = [!! input_0:ground !!], [!! input_0:area !!].union_all()
ground = ground[ground["class"].isin([!! standing !!]) & ground.intersects(area)].reset_index(drop=True)
return ground.set_geometry(ground.intersection(area))
"""

SEEN_CODE = """import json

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

# What Autark saw from each place, beside what the field said, for what was asked.
seen = [!! input_0:seen !!].reset_index(drop=True)
read = lambda cell: json.loads(cell) if isinstance(cell, str) else cell
of = lambda table, text: table[text] if text in table else table.eval(text)
shares = pd.DataFrame([read(cell)["render"]["classes"] for cell in seen["compute"]]).fillna(0.0)
said = pd.DataFrame(seen.filter(like="share_")).rename(columns=lambda name: name.removeprefix("share_"))
found, deep = seen.drop(columns=["compute", "wanted"]), np.full(len(seen), np.inf)
for text, (low, high) in read(seen["wanted"].iloc[0]).items():
    true = of(shares.reindex(columns=said.columns, fill_value=0.0), text)
    found[f"field_{text}"], found[f"autark_{text}"] = of(said, text).round(3), true.round(3)
    # How far inside what was asked a view lies, by the nearer end of its range.
    for depth in ([] if low is None else [true - low]) + ([] if high is None else [high - true]):
        deep = np.minimum(deep, depth)
found["check"] = np.where(deep >= 0, "as asked", "not quite")
# The best first, by whole points. Those alike stay in the field's own order.
found = found.iloc[np.argsort(-np.round(deep, 2), kind="stable")].reset_index(drop=True)
found["rank"] = np.arange(1, len(found) + 1)
# A small block at each eye, for the map.
blocks = gpd.GeoDataFrame(found[["view_id", "check"]].assign(height=found["eye"] + 24, min_height=found["eye"] + 6),
                          geometry=found.geometry.buffer(9, cap_style="square"), crs=found.crs)
blocks.metadata = {"layerType": "buildings"}
# Where the map of them opens: from the southeast, 35 degrees above them, far enough to hold them all in a square tile.
west, south, east, north = blocks.total_bounds
far, down, way = 1.25 * np.hypot(east - west, north - south) + 120, np.radians(35), np.radians(320)
eye = shapely.Point((west + east) / 2 - far * np.cos(down) * np.sin(way), (south + north) / 2 - far * np.cos(down) * np.cos(way), found["eye"].mean() + far * np.sin(down))
return {"found": found, "blocks": blocks, "eye": gpd.GeoDataFrame({"bearing": [320.0], "pitch": [-35.0]}, geometry=[eye], crs=found.crs)}
"""

STORED_CODE = """import pandas as pd

columns = ["view_id", "latent_1", "latent_2"]
stored = pd.DataFrame([!! input_0:views !!][columns]).assign(view="stored")
return pd.concat([stored, pd.DataFrame([!! input_1:found !!][columns]).assign(view="found")], ignore_index=True)
"""

CLOSENESS_CHART = {
    "$schema": SCHEMA,
    "description": "How far off a share is, for each class, at places held out: the field beside the mean of the nearest views.",
    "mark": {"type": "bar"},
    "encoding": {
        "y": {"field": "class", "type": "nominal", "sort": None, "title": None},
        "yOffset": {"field": "who", "sort": ["the field", "the nearest views"]},
        "x": {"field": "error", "type": "quantitative", "title": "Error at places held out", "axis": {"format": "%", "tickCount": 5}},
        "color": {"field": "who", "type": "nominal", "title": None, "sort": ["the field", "the nearest views"], "scale": {"range": [VIOLET, "#c9c4d6"]}, "legend": {"orient": "top"}},
        "tooltip": [{"field": "class"}, {"field": "who"}, {"field": "error", "format": ".1%"}],
    },
}

ANSWER_CHART = {
    "$schema": SCHEMA,
    "description": "How much of the view from one place each class fills, as the field says.",
    "transform": [{"fold": ["share_" + kind for kind in CLASSES], "as": ["column", "share"]}, {"filter": "isValid(datum.share)"}, {"calculate": "slice(datum.column, 6)", "as": "class"}],
    "layer": [{"mark": "bar"}, {"mark": {"type": "text", "align": "left", "dx": 4}, "encoding": {"text": {"field": "share", "format": ".0%"}, "color": {"value": "#45454F"}}}],
    "encoding": {
        "y": {"field": "class", "type": "nominal", "sort": None, "title": None},
        "x": {"field": "share", "type": "quantitative", "title": "Share of the view", "axis": {"format": "%", "tickCount": 5}},
        "color": {"field": "class", "type": "nominal", "legend": None, "scale": {"domain": CLASSES, "range": [COLORS[kind] for kind in CLASSES]}},
    },
}

LATENT_CHART = {
    "$schema": SCHEMA,
    "description": "The network's own order of the views: views that look alike lie near each other. Stored views and the ones found.",
    "params": [{"name": "move", "select": {"type": "interval"}, "bind": "scales"}, {"name": "pick", "select": {"type": "point", "fields": ["view_id"]}}],
    "transform": [{"filter": {"field": "view", "oneOf": "[!! kinds !!]"}}],
    "mark": {"type": "point", "filled": True, "cursor": "pointer"},
    "encoding": {
        "x": {"field": "latent_1", "type": "quantitative", "title": "First direction", "axis": {"grid": False}},
        "y": {"field": "latent_2", "type": "quantitative", "title": "Second direction", "axis": {"grid": False}},
        "size": {"condition": {"test": "datum.view === 'found'", "value": 45}, "value": 9},
        "opacity": {"condition": {"test": "datum.view === 'found' || datum.interacted === '1'", "value": 0.95}, "value": 0.35},
        "color": {"condition": [{"param": "pick", "empty": False, "value": PICKED}, {"test": "datum.interacted === '1'", "value": PICKED}],
                  "field": "view", "type": "nominal", "title": None, "scale": {"domain": ["stored", "found"], "range": [VIOLET, GREEN]}, "legend": {"orient": "top"}},
        "tooltip": [{"field": "view_id", "title": "View"}, {"field": "view", "title": "Kind"}],
    },
}


def field_example():
    loading, edges = city()
    by_class = widget("choice", "colored", "Color by", "sky", choices=CLASSES)
    lines = number("lines", "Lines to draw", 1000, min=1)
    few = [{"attribute": "sample", "op": "<", "value": "[!! lines !!]"}]
    shown = "Share of the view: [!! shown !!]"
    nodes = [
        note("what-is-seen", "What can be seen from where", """**What does a window see, and where else could you stand to see the river?**

A small network, the view field, learned from 74,020 looks what can be seen from anywhere here.

- **Facades:** choose what to show, such as sky.
- **Look from here:** choose a place, a height and a direction. In a building, you look out of its wall.
- **Find Views:** choose what to look for. Autark then looks from each place found, and says which are as asked.

What the field says is an estimate, off by about 8 points out of a window and 11 at street level.
""", (480, 420), (0, 0, 420, 400)),
        *loading,

        note("part-learning", "1. Learn", """**Train View Field** learns the looks in **Views of the city**, and holds a tenth of the places out.

The charts show those places: what is seen there, six indices of it, and how far off the network is beside the mean of the nearest looks.
""", (420, 260)),
        node("kept-views", LOAD, "Views of the city", "Load what Autark saw from 22,701 places of the area, in random directions.",
             f"""# 74,020 looks from 22,701 places, as the dataflow "Views of a city" makes them.\nreturn curio_load_data("{VIEWS}")\n"""),
        of_package(FIELD, "train-view-field", "field-training", "Train View Field", "Learn what can be seen from anywhere, with a tenth of the places held out."),
        node("class-errors", PYTHON, "Errors by class", "Put each class's error, the field's and the nearest views', in one table.", ERRORS_CODE),
        node("field-closeness", CHART, "How close the field comes", "Compare the field's error with that of taking the nearest views.", CLOSENESS_CHART, tile=(0, 410, 420, 350)),
        node("index-formulas", PYTHON, "View indices", "Work out greenness, openness and others from the shares.", INDICES_CODE, widgets=[widget("text-list", "formulas", "Indices", INDICES)]),
        node("view-shares", AUTARK, "Shares", "Show what each view held out sees. A brush on an axis says what to look for.",
             {"plot": {"title": "Each line is a view", "filter": few,
                       **each_line("[!! input_0:views !!]", {"startsWith": "share_", "domain": [0, 1], "except": "[!! hidden !!]"}, "view_id", "[!! colored !!]")}},
             widgets=[widget("checkbox-group", "hidden", "Hide", ["beyond"], choices=CLASSES), by_class, lines], size=(820, 400)),
        node("index-plot", AUTARK, "Indices", "Show the indices of each view held out, colored as in Shares.",
             {"plot": {"title": "Each line is a view", "filter": few, **each_line("[!! input_0 !!]", {"startsWith": "index_", "domain": [0, 1]}, "view_id", "[!! colored !!]")}},
             widgets=[by_class, lines], size=(820, 400)),

        note("part-windows", "2. Ask about a building", """Pick a building on **City map**, or take one by its height in **Picked buildings**. Then run the steps below it.

Each window is asked for ten points on it, straight out. One with a wall right in front of it has no view, and stays gray.
""", (420, 220)),
        node("city-map", AUTARK, "City map", "Draw the city. A pick on a building asks what its windows see.",
             {"map": {"camera": {"zoom": 14.9, "pitch": 55, "bearing": 29}, "highlightColor": PICKED, "showUi": {"legend": False},
                      "layerRefs": [*ground("input_0"), *standing("input_0", isPick=True, selectFields=["building_id"])]}}, size=(700, 460)),
        node("chosen-buildings", PYTHON, "Picked buildings", "Take the buildings picked on the city map, or one by its height.", PICKED_CODE,
             widgets=[number("rank", "With nothing picked, by height: number", 1, min=1)], selections=[("buildings", "city-map", "building_id")]),
        node("facade-windows", AUTARK, "Windows", "Place windows on the walls of the picked buildings, in rows of about 3.5 m.",
             {"compute": [{"type": "windows", "dataRef": "[!! input_0:picked !!]", "rowHeight": 3.5, "columns": ["building_id", "name"], "outputTableName": "windows"}]}),
        of_package(FIELD, "estimate-views", "window-estimates", "What windows see", "Ask the field what each window sees, straight out, as the mean of a few points on it."),
        node("window-facades", AUTARK, "Facades", "Color each window by how much of a class it sees. A brush on an axis lights the windows inside it.", {
            "layout": {"type": "horizontal", "gap": 8},
            "map": {"id": "facade-map", "highlightColor": PICKED, "camera": standing_at("input_2"),
                    "layerRefs": [*ground("input_1", whole=True), *standing("input_1"),
                                  {"dataRef": "[!! input_0 !!]", "layerType": "windows", "replaces": "building_id", "title": shown, "isPick": True, "selectFields": ["windowId"],
                                   "getFnv": "share_[!! shown !!]", "getFnvType": "quantitative", "colorMapInterpolator": "interpolateViridis", "colorMapRange": [0, "[!! top !!]"], "legend": True}]},
            # A window with no view has no line, and a brush at the top of the first axis would take it all the same. The filter
            # compares as text, where an empty value is "null": compared as a number it is 0.
            "plot": {"id": "facade-plot", "title": "Each line is a window", "filter": [{"attribute": "share_[!! shown !!]", "op": "!=", "value": "null"}],
                     **each_line("[!! input_0 !!]", {"startsWith": "share_", "domain": [0, 1], "except": ["beyond"]}, "windowId", "[!! shown !!]", "[!! top !!]")},
            "links": [{"source": "facade-plot", "target": "facade-map", "layer": shown}]},
             widgets=[widget("choice", "shown", "Class to show", "sky", choices=CLASSES), widget("slider", "top", "Color up to", 1, min=0.1, max=1, step=0.1)], size=(1400, 560), tile=(430, 0, 1420, 760)),

        note("part-place", "3. Ask about one place", "Choose a place, a height and a direction. In a building, you look out of its wall. The field says at once how much of the view each class fills.\n", (420, 180)),
        node("one-place", PYTHON, "Look from here", "Choose a place, a height and a direction to ask about.", PLACE_CODE, widgets=[
            widget("location", "place", "Place", {"lat": 40.7080, "lon": -74.0018}), number("height", "Height", 80, min=0, units="m"),
            widget("slider", "bearing", "Looking toward", 135, min=0, max=360, step=5, units="degrees"), number("pitch", "Tilt", 0, min=-5, max=5, units="degrees")],
             size=(560, 420), tile=(1860, 0, 440, 390)),
        of_package(FIELD, "estimate-views", "one-estimate", "Seen from here", "Ask the field what is seen from there."),
        node("one-answer", CHART, "What is seen from here", "Show how much of the view each class fills.", ANSWER_CHART, size=(560, 380), tile=(1860, 400, 440, 360)),

        note("part-search", "4. Ask backwards", """Where can such a view be had? Draw an area, or a line, on **Search map**, and say in **Find Views** what to look for, or brush the axes of **Shares**.

**Seen from there** checks each place found with Autark. A click on a row of **Views found** and a run of **Look from a view** take you there.
""", (420, 280)),
        node("search-area", EDITOR, "Where to look", "Draw an area or a line to search in, on the search map.", SEARCH_CODE, size=(680, 460)),
        node("search-map", AUTARK, "Search map", "The map on which the area is drawn.",
             {"map": {"camera": {"zoom": 14.6}, "highlightColor": PICKED, "showUi": {"legend": False},
                      "layerRefs": [*ground("input_0"), {"dataRef": "[!! input_0:buildings !!]", "title": "Buildings", "color": COLORS["building"], "layerType": "polygons", "stroke": False},
                                    {"dataRef": "[!! input_0:area !!]", "title": "Where to look", "color": VIOLET, "opacity": 0.35}]}}, size=(620, 460)),
        node("ground-to-stand", PYTHON, "Ground to stand on", "Keep the ground in the area drawn that one can stand on.", STANDING_CODE,
             widgets=[widget("checkbox-group", "standing", "Stand on", ["surface", "road", "sidewalk"], choices=["surface", "road", "sidewalk", "water"])]),
        of_package(FIELD, "find-views", "view-search", "Find Views", "Ask the field backwards: from where, in the area drawn, can such a view be had?",
                   code=lambda text: text.replace("    conditions=", "    brushed=[!! selection brushed !!],\n    conditions="), values={"look_for": "water", "share": [30, 60]},
                   selections=[("brushed", "view-shares", "view_id")], size=(560, 720), tile=(0, 770, 420, 620)),
        node("search-check", AUTARK, "Seen from there", "Let Autark look from each place found, through the same lens.", seen_from("input_0", "input_1")),
        node("estimate-and-truth", PYTHON, "Estimated and seen", "Set what Autark saw from each place beside what the field said.", SEEN_CODE),
        node("found-places", AUTARK, "Places found", "Draw the places found, and which of them Autark confirms.",
             {"map": {"camera": standing_at("input_1"), "highlightColor": PICKED,
                      "layerRefs": [*ground("input_0", whole=True), *standing("input_0", opacity=0.55),
                                    {"dataRef": "[!! input_1:blocks !!]", "title": "Places found", "isPick": True, "selectFields": ["view_id"], "getFnv": "check", "getFnvType": "categorical",
                                     "colorMapDomain": ["as asked", "not quite"], "colorMapCategoryColors": [VIOLET, "#d9b3c9"], "legend": True}]}}, size=(760, 480), tile=(430, 770, 640, 620)),
        node("found-table", AUTARK, "Views found", "List the views found, the best first. A pick chooses where to stand.",
             {"plot": {"title": "The best first, by what Autark sees", "dataRef": "[!! input_0:found !!]", "mark": "table",
                       "axis": ["rank", "check", {"startsWith": "field_"}, {"startsWith": "autark_"}, "eye", "bearing"],
                       "events": ["click"], "selectFields": ["view_id"], "highlightColor": PICKED, "markColor": QUIET}}, size=(700, 380), tile=(1700, 770, 600, 620)),
        node("standing-view", AUTARK, "Look from a view", "Stand at the picked place and look its way.",
             {"map": {"showUi": {"legend": False},
                      "camera": {"standAt": {"dataRef": "[!! input_0:found !!]", "key": "view_id", "picked": "[!! selection place !!]", "direction": {"bearing": "bearing", "pitch": "pitch"}, "fov": 35}},
                      "style": {"background": COLORS["sky"], "surface": COLORS["surface"], "parks": COLORS["tree"], "water": COLORS["water"], "roads": COLORS["road"],
                                "buildings": COLORS["building"], "points": VIOLET, "polylines": VIOLET, "polygons": COLORS["surface"]},
                      "layerRefs": [*ground("input_1", whole=True), {"dataRef": "[!! input_1:beyond !!]", "title": "Past the data", "layerType": "surface", "color": COLORS["beyond"], "stroke": False},
                                    *standing("input_1")]}},
             selections=[("place", "found-table", "view_id")], size=(620, 460), tile=(1080, 770, 610, 620)),
        node("stored-and-found", PYTHON, "Stored and found views", "Put the views held out and the views found in one table.", STORED_CODE),
        node("latent-map", CHART, "Latent map", "Lay the views out by the network's last layer.", LATENT_CHART,
             widgets=[widget("checkbox-group", "kinds", "Show", ["stored", "found"], choices=["stored", "found"])], size=(620, 460)),
    ]
    edges += [
        ("kept-views", "field-training"), ("field-training", "class-errors"), ("class-errors", "field-closeness"),
        ("field-training", "view-shares"), ("field-training", "index-formulas"), ("index-formulas", "index-plot"),
        ("city-shapes", "city-map"), ("city-shapes", "chosen-buildings"), ("chosen-buildings", "facade-windows"),
        ("field-training", "window-estimates"), ("facade-windows", "window-estimates"), ("city-shapes", "window-estimates"),
        ("window-estimates", "window-facades"), ("city-shapes", "window-facades"), ("chosen-buildings", "window-facades"),
        ("city-shapes", "one-place"), ("field-training", "one-estimate"), ("one-place", "one-estimate"), ("city-shapes", "one-estimate"), ("one-estimate", "one-answer"),
        ("city-shapes", "search-area"), ("search-area", "search-map"), ("search-area", "ground-to-stand"),
        ("field-training", "view-search"), ("ground-to-stand", "view-search"), ("city-shapes", "view-search"),
        ("view-search", "search-check"), ("city-shapes", "search-check"), ("search-check", "estimate-and-truth"),
        ("city-shapes", "found-places"), ("estimate-and-truth", "found-places"), ("estimate-and-truth", "found-table"),
        ("estimate-and-truth", "standing-view"), ("city-shapes", "standing-view"),
        ("field-training", "stored-and-found"), ("estimate-and-truth", "stored-and-found"), ("stored-and-found", "latent-map"),
    ]
    links = [("search-area", "search-map"), ("view-shares", "index-plot"), ("view-shares", "latent-map"), ("index-plot", "latent-map"),
             ("found-places", "found-table"), ("found-places", "latent-map"), ("found-table", "latent-map")]
    return {
        "categories": {"city": ["New York"], "topic": ["Building and energy", "Greenery"], "complexity": ["Advanced"]},
        "nodes": nodes, "edges": connected(*edges) + linked(*links), "name": "What can be seen from where",
        "description": (
            "What does each window of a building see, and where else could you stand to see the river, trees or sky? The network of the neural view field learns from "
            "74,020 looks around Lower Manhattan how much of a view is building, tree, water or sky, and says it for any place, height and direction. One map colors the "
            "windows of a picked building by what they see. A search goes the other way: it finds places in a drawn area with a view one asks for, and Autark looks from "
            "each of them and says which are as asked. A table, a map and a view from the picked place show them. The facades, the search and what it found are pinned to the dashboard."
        ),
        "task": "Say what each window of a building sees, and find where else one could stand to see the river, trees or sky.",
        "timestamp": 0, "provenance_id": "view-field-lower-manhattan", "packages": [STREETMAP, FIELD],
        "datasets": [{"datasetId": VIEWS, "dirName": f"{VIEWS}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [], "installedAt": STAMP}],
    }


# ---------------------------------------------------------------------------
# 44: what a new tower takes
# ---------------------------------------------------------------------------

PROPOSAL_CODE = """return curio_edit_features(input_0, [
    {"op": "add", "layer": "buildings", "id": "new-1", "geometry": {"type": "Polygon", "coordinates": [[[584240, 4506840], [584285, 4506840], [584285, 4506885], [584240, 4506885], [584240, 4506840]]]}, "crs": "EPSG:32618", "values": {"building_id": "new-1", "name": "New tower", "height": 100, "min_height": 0, "class": "building"}},
], key="part_id", layer="buildings", keys={"trees": "tree_id"}, crs="EPSG:32618")
"""

AROUND_CODE = """import geopandas as gpd
import numpy as np
import shapely

# The city as loaded, and as edited. What stands in one alone, or in another shape, height or base, is the proposal.
before, after = [!! input_0:buildings !!], [!! input_1:buildings !!]
key = lambda rows: rows["part_id"].astype(str) + " " + rows["height"].astype(str) + " " + rows["min_height"].astype(str) + " " + rows.geometry.to_wkb(hex=True)
stays = key(before).isin(key(after))
stands, removed, added = before[stays], before[~stays], after[~key(after).isin(key(before))]
assert len(removed) + len(added), "The proposal changes nothing. Draw a building on the city map, or take one away."
# A building drawn with a shape and a height alone stands on the ground.
added = added.assign(**{"class": "building", "min_height": added["min_height"].fillna(0)})
site = shapely.union_all([*removed.geometry, *added.geometry])
# A building counts whole when any part of it is that near.
near = stands[stands["building_id"].isin(stands.loc[stands.distance(site) <= [!! distance !!], "building_id"])]
assert len(near), "No other building stands within [!! distance !!] m of the proposal. Raise Within, or draw it nearer to one."
print(f"{len(added)} new, {len(removed)} gone, {near['building_id'].nunique()} buildings within [!! distance !!] m")
city = {"ground": [!! input_0:ground !!], "beyond": [!! input_0:beyond !!], "trees": [!! input_0:trees !!]}
for name, rows in {"buildings": stands, "near": near, "removed": removed, "added": added}.items():
    city[name] = rows.reset_index(drop=True)
    city[name].metadata = {"layerType": "buildings"}
# Where the map of the losses opens: from the east, 38 degrees above the site, far enough to hold the buildings around it.
west, south, east, north = near.total_bounds
far, down, way = 1.6 * max(east - west, north - south), np.radians(38), np.radians(260)
eye = shapely.Point(site.centroid.x - far * np.cos(down) * np.sin(way), site.centroid.y - far * np.cos(down) * np.cos(way), 30 + far * np.sin(down))
city["eye"] = gpd.GeoDataFrame({"bearing": [260.0], "pitch": [-38.0]}, geometry=[eye], crs=stands.crs)
return city
"""

LOSS_CODE = """import pandas as pd

change = [!! input_0:change !!]
rows = pd.DataFrame(change.drop(columns="geometry")).melt(["building_id", "name"], [c for c in change if c.startswith("result_")], "class", "result")
rows["class"] = rows["class"].str.removeprefix("result_")
# A building that loses nothing is in it too, with 0. So the chart has its rows when a proposal takes nothing from anyone.
lost = rows.assign(windows=rows["result"] == "loss").groupby(["building_id", "name", "class"])["windows"].sum().reset_index()
lost["total"] = lost.groupby("building_id")["windows"].transform("sum")
# The chart has a bar for each name, so buildings of one name get their number too.
twice = lost.groupby("name")["building_id"].transform("nunique") > 1
lost.loc[twice, "name"] += " (" + lost["building_id"].str.split("/").str[-1] + ")"
return lost.sort_values(["total", "building_id", "windows"], ascending=[False, True, False], ignore_index=True)
"""

CHANGE_CODE = """change = [!! input_0:change !!]
# Five numbers name the wall a window stands on. The map draws a roof over walls it knows from corner to corner.
wall = ["sourceFeatureIndex", "geometryIndex", "polygonIndex", "ringIndex", "edgeIndex"]
return change[["windowId", "building_id", *wall, "center", "normal", "width", "height", *(c for c in change if c.startswith("change_")), "geometry"]].round(2)
"""

LOSS_CHART = {
    "$schema": SCHEMA,
    "description": "The buildings with the most windows that lose a view, by what they lose. A click lights a building's windows on the map.",
    "params": [{"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}],
    "transform": [{"window": [{"op": "dense_rank", "as": "rank"}], "sort": [{"field": "total", "order": "descending"}, {"field": "building_id"}]}, {"filter": "datum.rank <= 15"}],
    "mark": {"type": "bar", "cursor": "pointer"},
    "encoding": {
        "y": {"field": "name", "type": "nominal", "sort": {"field": "total", "op": "max", "order": "descending"}, "title": None, "axis": {"labelLimit": 180}},
        "x": {"field": "windows", "type": "quantitative", "title": "Windows that lose over one point, by class", "scale": {"domain": {"unionWith": [0, 1]}}, "axis": {"tickMinStep": 1}},
        "color": {"field": "class", "type": "nominal", "title": None, "scale": {"domain": CLASSES, "range": [COLORS[kind] for kind in CLASSES]}, "legend": {"orient": "top", "columns": 4}},
        "opacity": {"condition": [{"param": "pick", "empty": False, "value": 1}, {"test": "datum.interacted === '1'", "value": 1}], "value": 0.75},
        "tooltip": [{"field": "name", "title": "Building"}, {"field": "class", "title": "Class"}, {"field": "windows", "title": "Windows"}],
    },
}


def tower_example():
    loading, edges = city()
    alone = {"type": "buildings", "classProperty": "class"}
    nodes = [
        note("what-is-lost", "What a new tower takes", """**What does a new tower take from the windows around it?**

The tower, in violet, is 100 m high. Autark looks out of the 4,963 windows within 80 m of it, with the tower and without it. A third of them stand against another building, and have no view to lose.

- **Class to show** chooses what the colors count. Rust is a loss, blue a gain.
- Click a bar to light the windows of its building, or a window to find its bar.

On the canvas, draw another building in **Proposal**, or take one away, and run the steps below it.
""", (480, 400), (0, 0, 520, 330)),
        *loading,
        node("tower-proposal", EDITOR, "Proposal", "Draw the new building, or take one away, on the city map.", PROPOSAL_CODE, size=(680, 460)),
        node("proposal-map", AUTARK, "City map", "The map on which the proposal is drawn.",
             {"map": {"camera": {"zoom": 16, "pitch": 58, "bearing": 320}, "highlightColor": PICKED, "showUi": {"legend": False},
                      "layerRefs": [*ground("input_0"), *standing("input_0", isPick=True, selectFields=["building_id"])]}}, size=(700, 460)),
        node("near-the-proposal", PYTHON, "Around the proposal", "Tell what the proposal adds and takes away, and take the buildings near it.", AROUND_CODE,
             widgets=[number("distance", "Within", 80, min=10, max=1000, step=10, units="m")]),
        node("windows-around", AUTARK, "Windows", "Place windows on their walls, in rows of about 3.5 m.",
             {"compute": [{"type": "windows", "dataRef": "[!! input_0:near !!]", "rowHeight": 3.5, "columns": ["building_id", "name"], "outputTableName": "windows"}]}),
        node("view-impact", AUTARK, "View impact", "Look out of each window in both cities, and measure what changes.",
             {"compute": [{"type": "impact", "outputTableName": "change",
                           "layers": [*counted("input_1"), {"id": "removed", "dataRef": "[!! input_1:removed !!]", "afterRef": None, **alone},
                                      {"id": "added", "dataRef": None, "afterRef": "[!! input_1:added !!]", **alone}],
                           "viewpoints": {"dataRef": "[!! input_0:windows !!]", "direction": {"vector": "normal", "turns": [-30, 0, 30]}},
                           "camera": LENS, "tileSize": 64, "aggregation": BY_CLASS, "limit": {"classes": 1}}]}),
        node("loss-by-class", PYTHON, "Loss of each building", "Count, for each building and class, the windows that lose more than one point.", LOSS_CODE),
        node("window-changes", PYTHON, "Change at each window", "Keep of each window what the map draws: its building, its wall, its size and its changes.", CHANGE_CODE),
        node("lost-views", AUTARK, "What windows lose", "Color each window by how much of a class it loses, in rust, or gains, in blue.",
             {"map": {"camera": standing_at("input_1"), "highlightColor": PICKED,
                      "layerRefs": [*ground("input_1", whole=True), *standing("input_1"), {"dataRef": "[!! input_1:added !!]", "title": "Proposal", "color": VIOLET},
                                    {"dataRef": "[!! input_0 !!]", "layerType": "windows", "replaces": "building_id", "title": "Change of [!! shown !!] (points)", "isPick": True,
                                     "selectFields": ["building_id"], "getFnv": "change_[!! shown !!]", "getFnvType": "quantitative", "colorMapInterpolator": "interpolateRdBu",
                                     "colorMapRange": "[!! scale !!]", "legend": True}]}},
             widgets=[widget("choice", "shown", "Class to show", "sky", choices=CLASSES), widget("range", "scale", "Colors, from and to (points)", [-20, 20])], size=(860, 560), tile=(530, 0, 1100, 840)),
        node("loss-chart", CHART, "Loss by building", "Compare the buildings by how many of their windows lose a view.", LOSS_CHART, size=(620, 460), tile=(0, 340, 520, 500)),
    ]
    edges += [("city-shapes", "tower-proposal"), ("tower-proposal", "proposal-map"), ("city-shapes", "near-the-proposal"), ("tower-proposal", "near-the-proposal"),
              ("near-the-proposal", "windows-around"), ("windows-around", "view-impact"), ("near-the-proposal", "view-impact"), ("view-impact", "loss-by-class"),
              ("view-impact", "window-changes"), ("window-changes", "lost-views"), ("near-the-proposal", "lost-views"), ("loss-by-class", "loss-chart")]
    return {
        "categories": {"city": ["New York"], "topic": ["Building and energy"], "complexity": ["Intermediate"]},
        "nodes": nodes, "edges": connected(*edges) + linked(("tower-proposal", "proposal-map"), ("lost-views", "loss-chart")), "name": "What a new tower takes",
        "description": (
            "What does a new tower take from the windows around it? A building drawn on the map stands in one city and not in the other, and one compute pass of an Autark "
            "node looks out of each window near it in both. It says how much more or less of the view is sky, water, trees or anything else. A map colors the windows by "
            "what they lose, and a chart counts them for each building, linked to the map. Another building is drawn, or one taken away, on the city map. The map, its "
            "settings and the chart are pinned to the dashboard."
        ),
        "task": "Measure what a new tower takes from the windows around it.",
        "timestamp": 0, "provenance_id": "views-a-tower-takes", "packages": [STREETMAP], "datasets": [],
    }


# ---------------------------------------------------------------------------
# The views that 43 learns from
# ---------------------------------------------------------------------------

SHARES_CODE = """import json

import pandas as pd

seen = [!! input_0:seen !!]
shares = pd.DataFrame([(json.loads(row) if isinstance(row, str) else row)["render"]["classes"] for row in seen["compute"]]).fillna(0.0)
return seen.drop(columns="compute").assign(**{f"share_{name}": shares[name].astype("float32") for name in shares})
"""


def views_of_a_city():
    nodes, edges = city()
    held = next(t for t in json.loads((REPO / "packages/curio.builtin@1/manifest.json").read_text(encoding="utf-8"))["templates"] if t["id"] == "data-export")
    nodes += [
        of_package(FIELD, "sample-views", "places-to-look-from", "Sample Views", "Choose places and directions to look from."),
        node("each-view", AUTARK, "What each view shows", "Draw each view and count what share of it each class fills.", seen_from("input_0", "input_1")),
        node("named-shares", PYTHON, "Shares of each view", "Give each class's share the name that training reads.", SHARES_CODE),
        node("views-file", EXPORT, "Views", "Hand on the views as a file.", (REPO / "packages/curio.builtin@1" / held["source"]).read_text(encoding="utf-8"),
             widgets=[held["widgets"][0] | {"value": "views"}, held["widgets"][1]]),
    ]
    edges += [("city-shapes", "places-to-look-from"), ("places-to-look-from", "each-view"), ("city-shapes", "each-view"), ("each-view", "named-shares"), ("named-shares", "views-file")]
    return {
        "categories": {"city": ["New York"], "topic": ["Building and energy"], "complexity": ["Beginner"]},
        "nodes": nodes, "edges": connected(*edges), "name": "Views of a city",
        "description": (
            "What can be seen from thousands of places of a city? Sample Views chooses where to look from, in the open, out of walls and at a person's height, and a render pass of "
            "an Autark node says how much of each view is building, tree, water, road, sidewalk or sky. The table it exports is what Train View Field learns from: example 43's "
            "dataset is this dataflow's, for Lower Manhattan. Another city goes in its first three nodes."
        ),
        "task": "Measure what is seen from thousands of places of a city, for the view field to learn.",
        "timestamp": 0, "provenance_id": "views-of-a-city", "packages": [STREETMAP, FIELD], "datasets": [],
    }


DATAFLOWS = {
    EXAMPLES / "43-view-field-lower-manhattan.json": field_example,
    EXAMPLES / "44-views-a-tower-takes.json": tower_example,
    EXAMPLES / "dataflows" / "views-of-a-city.json": views_of_a_city,
}


def written(out: Path, build) -> dict:
    """The dataflow of *build*, as the file holds it: a chip that stands for a number or a list, and for no text, has no quotes
    around it, and a node keeps the place it has in the shipped file."""
    flow = build()
    old = {n["id"]: n for n in json.loads(out.read_text(encoding="utf-8"))["dataflow"]["nodes"]} if out.exists() else {}
    for held in flow["nodes"]:
        for name in ("top", "scale", "hidden", "lines", "kinds", "selection place"):
            held["content"] = held["content"].replace(f'"[!! {name} !!]"', f"[!! {name} !!]")
        held.update({key: old[held["id"]][key] for key in ("x", "y") if held["id"] in old})
    return {"dataflow": flow}


if __name__ == "__main__":
    for path, maker in DATAFLOWS.items():
        path.write_text(json.dumps(written(path, maker), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(REPO)}")
