#!/usr/bin/env python3
"""Write example 46, where to build in Manhattan and what two towers would take from it, and the dataflow that makes its streets.

Urbane (Ferreira et al., IEEE VAST 2015), on what Curio has:

- ``docs/examples/46-manhattan-new-towers.json``: neighborhoods and then buildings scored by weighted measures, and two
  towers of the same floor area on one lot, by what they take from the views of a landmark and from the sky over streets;
- ``docs/examples/dataflows/streets-and-their-sky.json``: a city's streets cut into pieces, and how much sky each sees.
  The first dataflow reads its result for Manhattan, the dataset ``data.nyc.manhattan-streets-sky@1``.

    python scripts/build_example_urbane.py [--out FOLDER]

The nodes of the shared packages come from their templates, so each opens as one dragged from the Node Catalog.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts")]

from tidy_example_layout import _template_index, tidy_layout  # noqa: E402

EXAMPLES = REPO / "docs" / "examples"
EXTRACT = "docs/examples/data/manhattan.osm.pbf"
INDICATORS, STREETS = "data.nyc.manhattan-indicators", "data.nyc.manhattan-streets-sky"
OPENSTREETMAP, PROPOSALS = "curio.openstreetmap", "curio.building-proposals"
PYTHON, LOADING, EDITOR, AUTARK, VEGA_LITE, NOTE = (
    "curio.builtin/" + kind for kind in ("python-computation", "data-loading", "edit-features", "autk-grammar", "vis-vega", "note"))


def packaged(package: str, name: str, *, layers: dict[str, str] | None = None, **values) -> dict:
    """A package's node as a new one opens, with *values* picked in its widgets and, of an input that brings several *layers*, the one it reads."""
    folder = REPO / "packages" / f"{package}@1"
    template = next(one for one in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["templates"] if one["id"] == name)
    unknown = set(values) - {widget["name"] for widget in template["widgets"]}
    assert not unknown, f"{name} has no widget {sorted(unknown)}"
    content = (folder / template["source"]).read_text(encoding="utf-8")
    for circle, layer in (layers or {}).items():
        assert content.count(circle) == 1, circle
        content = content.replace(circle, f"[!! {circle}:{layer} !!]")
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in template["widgets"]]
    return {"type": f"{package}/{name}", "content": content, "metadata": {"keywords": [], "widgets": widgets}}


#: The widgets that stand for a whole value of a document, written without quotes.
ALONE = ("opacity",)


def own(kind: str, content: str | dict, widgets: list | None = None) -> dict:
    """A built-in node with *content*, a grammar's document as its text."""
    text = content if isinstance(content, str) else json.dumps(content, indent=2, ensure_ascii=False)
    for name in ALONE:
        text = text.replace(f'"[!! {name} !!]"', f"[!! {name} !!]")
    return {"type": kind, "content": text, "metadata": {"keywords": [], **({"widgets": widgets} if widgets else {})}}


# ---------------------------------------------------------------------------
# The city: what both dataflows load
# ---------------------------------------------------------------------------

#: Autark's roads leave out the streets where only people walk, which are streets here.
WALKED = [{"name": "walked", "type": "polylines", "tags": [{"key": "highway", "value": "pedestrian"}]}]


def city(*layers: str, **more) -> dict:
    return {"data": [{
        "type": "osm", "pbfFileUrl": EXTRACT, "outputTableName": "city",
        "queryArea": {"geocodeArea": "New York", "areas": ["Manhattan"]}, "autoLoadLayers": {"layers": list(layers)}, **more,
    }]}


#: The part of the code that both dataflows have: the city's own meters, and a height for every piece.
STANDING = """\
# One system for all of it, in meters: the zone of UTM the city is in.
meters = ground.estimate_utm_crs()
ground, buildings = ground.to_crs(meters), buildings.to_crs(meters)

# A piece of a building with no known height stands 6 m above its base.
unknown = buildings["height"].isna()
buildings.loc[unknown, "height"] = buildings.loc[unknown, "min_height"] + 6
print(f"{int(unknown.sum()):,} of {len(buildings):,} pieces of buildings have no known height.")
"""

BUILDINGS_AND_STREETS = f"""\
import pandas as pd

ground, buildings = [!! input_0:city_surface !!], input_1
{STANDING}
# The streets where cars drive, and those where only people walk.
streets = pd.concat([[!! input_0:city_roads !!], [!! input_0:city_walked_polylines !!]]).to_crs(meters)
streets = streets[["osm_id", "name", "highway", "geometry"]].reset_index(drop=True)

ground = ground[["geometry"]]
ground.metadata, buildings.metadata, streets.metadata = {{"layerType": "surface"}}, {{"layerType": "buildings"}}, {{"layerType": "roads"}}
return {{"ground": ground, "buildings": buildings, "streets": streets}}
"""

STREET_PIECES = """\
import geopandas as gpd
import numpy as np
import shapely
from shapely.ops import substring

# The streets cut where they meet, and each stretch into equal pieces of about 125 m, none longer than 150 m. A camera
# stands 1.5 m above the middle of each.
about, most, eyes = [!! about !!], [!! most !!], [!! eyes !!]
streets = [!! input_0:streets !!].explode(index_parts=False).reset_index(drop=True)
corners, line = shapely.get_coordinates(streets.geometry, return_index=True)
again = np.r_[False, (line[1:] == line[:-1]) & (corners[1:] == corners[:-1]).all(axis=1)]
corners, line = corners[~again], line[~again]

# Streets meet at a corner that more than one line has, or one line twice.
_, place, times = np.unique(corners, axis=0, return_inverse=True, return_counts=True)
ends = np.r_[True, line[1:] != line[:-1]] | np.r_[line[1:] != line[:-1], True]
cuts = np.flatnonzero((times[place.ravel()] > 1) | ends)
rows, pieces = [], []
for start, end in zip(cuts[:-1], cuts[1:]):
    if line[start] != line[end]:
        continue
    stretch = shapely.LineString(corners[start:end + 1])
    count = max(1, int(np.floor(stretch.length / about + 0.5)), int(np.ceil(stretch.length / most)))
    pieces += [substring(stretch, k / count, (k + 1) / count, normalized=True) for k in range(count)]
    rows += [line[start]] * count

pieces = gpd.GeoDataFrame({"name": streets["name"].to_numpy()[rows]}, geometry=pieces, crs=streets.crs)
pieces.insert(0, "piece_id", np.arange(1, len(pieces) + 1))
pieces["length"] = pieces.length.round(1)
middle = pieces.interpolate(0.5, normalized=True)
cameras = pieces[["piece_id"]].set_geometry(gpd.points_from_xy(middle.x, middle.y, eyes, crs=pieces.crs))
print(f"{len(pieces):,} pieces of {pieces['length'].median():.0f} m, the middle one by length.")
pieces.metadata, cameras.metadata = {"layerType": "roads"}, {"layerType": "points"}
return {"pieces": pieces, "cameras": cameras}
"""

#: One look straight up through a lens of 90 degrees, 64 by 64 pixels, from each camera, and the share of it no building covers.
#: Counted by class, it works in the meters its cameras came in, where a count by type of layer would widen the streets by the map's
#: own projection. The cameras are points, so a query then gives each piece of street what its camera saw. It reads the pieces, which a node that
#: draws loads only when a view names them: the map names them and draws the streets alone.
SKY = {
    "compute": [{
        "type": "render", "outputTableName": "seen", "writeBack": True,
        "layers": [{"id": "buildings", "dataRef": "buildings", "type": "buildings"}],
        "viewpoints": {"dataRef": "cameras", "sampling": {"directions": 1, "pitchDeg": 90}}, "tileSize": 64,
        "aggregation": {"type": "classes", "by": "class", "includeBackground": True, "backgroundLayerType": "sky"},
    }],
    "data": [
        {
            "type": "sql", "after": "compute", "outputTableName": "street_sky", "layerType": "roads",
            "query": (
                "SELECT pieces.* EXCLUDE (properties), json_merge_patch(pieces.properties, json_object('sky', "
                "CAST(seen.properties->'compute'->'render'->'classes'->>'sky' AS DOUBLE))) AS properties "
                "FROM pieces JOIN seen ON (pieces.properties->>'piece_id') = (seen.properties->>'piece_id')"
            ),
        },
        *({"type": "drop", "after": "compute", "dataRef": table} for table in ("buildings", "cameras", "seen")),
    ],
    "map": {"style": "light", "layerRefs": [
        {"dataRef": "ground"}, {"dataRef": "pieces", "isSkip": True},
        {"dataRef": "street_sky", "title": "Share of sky seen from the street", "getFnv": "sky", "colorMapInterpolator": "interpolateYlGnBu", "colorMapRange": [0, 1], "width": 25, "isPick": True},
    ]},
}

# ---------------------------------------------------------------------------
# Example 46: loading
# ---------------------------------------------------------------------------

BUILDINGS_AND_GROUND = f"""\
ground, buildings = [!! input_0:city_surface !!], input_1
{STANDING}
buildings["part_id"] = buildings["osm_type"] + "/" + buildings["osm_id"].astype(str)
ground, buildings = ground[["geometry"]], buildings[["building_id", "part_id", "name", "height", "min_height", "geometry"]]
ground.metadata, buildings.metadata = {{"layerType": "surface"}}, {{"layerType": "buildings"}}
return {{"ground": ground, "buildings": buildings}}
"""

LOAD_INDICATORS = f"""\
# The neighborhoods where people live, what is where in them, and what each kind of it measures.
return curio_load_data("{INDICATORS}")
"""
LOAD_STREETS = f"""\
# Every piece of street with the share of sky seen from it, as the dataflow "A city's streets and the sky over them" gives it.
return curio_load_data("{STREETS}")
"""

OWN_POINTS = """\
import io

import geopandas as gpd
import pandas as pd

# One more measure, from points of your own: a CSV file with a longitude and a latitude in each row. Without a file it adds
# none. To take a dataset of the Data Catalog, a layer of points too, load it with curio_load_data in place of read_csv.
text, kind, how, value = [!! file !!], [!! kind !!], [!! how !!], [!! value !!]
rows = pd.read_csv(io.StringIO(text)) if text else None
if rows is None:
    points, measures = gpd.GeoDataFrame({"kind": [], "value": []}, geometry=[], crs=4326), pd.DataFrame({"kind": []})
    return {"points": points, "measures": measures}

if not hasattr(rows, "geometry"):
    where = {column.lower(): column for column in rows.columns}
    if not {"longitude", "latitude"} <= set(where):
        raise ValueError(f"The table needs a longitude and a latitude column. It has {', '.join(map(str, rows.columns))}.")
    rows = gpd.GeoDataFrame(rows, geometry=gpd.points_from_xy(rows[where["longitude"]], rows[where["latitude"]]), crs=4326)
if how != "count" and value not in rows:
    raise ValueError(f"Name the column to {'average' if how == 'mean' else 'add up'}: {', '.join(map(str, rows.columns.drop('geometry')))}.")
values = pd.to_numeric(rows[value], errors="coerce") if how != "count" else None
points = gpd.GeoDataFrame({"kind": kind, "value": values}, geometry=rows.geometry.centroid, index=rows.index).dropna(subset=["value"] if how != "count" else [])
print(f"{len(points):,} of {len(rows):,} rows have a place" + ("." if how == "count" else f" and a number in {value}."))
measures = pd.DataFrame([{"kind": kind, "label": kind, "unit": [!! unit !!], "how": how, "better": [!! better !!]}])
return {"points": points[points.geometry.notna()], "measures": measures}
"""
OWN_WIDGETS = [
    {"name": "file", "type": "file", "label": "CSV file", "default": ""},
    {"name": "kind", "type": "text", "label": "What the points are", "default": "Own points"},
    {"name": "how", "type": "choice", "label": "Each neighborhood gets their", "default": "count", "options": {"choices": ["count", "mean", "sum"], "display": "radio"}},
    {"name": "value", "type": "text", "label": "Column to average or add up", "default": ""},
    {"name": "unit", "type": "text", "label": "Unit", "default": ""},
    {"name": "better", "type": "choice", "label": "Better with", "default": "more", "options": {"choices": ["more", "less"], "display": "radio"}},
]

# ---------------------------------------------------------------------------
# Example 46: measuring and scoring
# ---------------------------------------------------------------------------

SCORE, SKY_KIND = "The score", "Sky"

#: What both nodes that measure do last: each measure under two columns, as it is and from 0 to 1 over the rows shown.
SCALED = """\
def scaled(values):
    # From 0 for the least to 1 for the most of them.
    least, most = values.min(), values.max()
    return ((values - least) / (most - least)).fillna(0) if most > least else values * 0.0
"""

NEIGHBORHOOD_MEASURES = f"""\
import pandas as pd

{SCALED}

# What each neighborhood has: its points of each kind, counted, averaged or added up, and the mean sky of its streets. What
# lies on a border, or crosses it, is of both sides.
data, streets, own = input_0, input_1, input_2
areas = data["areas"]
areas = areas.copy() if areas.crs.is_projected else areas.to_crs(areas.estimate_utm_crs())
sky = pd.DataFrame([{{"kind": "{SKY_KIND}", "label": "Sky seen from the streets", "unit": "share of the view", "how": "mean", "better": "more"}}])
measures = pd.concat([data["measures"], own["measures"], sky], ignore_index=True)
points = pd.concat([layer.to_crs(areas.crs).astype({{"kind": str}}) for layer in (data["points"], own["points"]) if len(layer)])
inside = points.sjoin(areas[["area_id", "geometry"]], predicate="intersects")
seen = streets.to_crs(areas.crs).sjoin(areas[["area_id", "geometry"]], predicate="intersects").assign(kind="{SKY_KIND}", value=lambda rows: rows["sky"])
held = pd.concat([inside[["area_id", "kind", "value"]], seen[["area_id", "kind", "value"]]])

# A count and a sum are per square kilometer, so that a neighborhood does not win by its size.
size = areas.area / 1e6 if [!! per_area !!] else 1
for one in measures.itertuples():
    groups = held.loc[held["kind"] == one.kind].groupby("area_id")["value"]
    found = areas["area_id"].map(groups.size() if one.how == "count" else groups.agg(one.how)).astype(float)
    areas[f"value_{{one.kind}}"] = found if one.how == "mean" else found.fillna(0) / size
    areas[f"measure_{{one.kind}}"] = scaled(areas[f"value_{{one.kind}}"])
kinds = measures["kind"].tolist()
return {{
    "areas": areas, "measures": measures, "names": [*sorted(areas["name"])],
    "kinds": ["{SCORE}", *kinds], "point_kinds": [kind for kind in kinds if kind != "{SKY_KIND}"],
}}
"""
PER_AREA = [{"name": "per_area", "type": "checkbox", "label": "Count per square kilometer", "default": True}]

WEIGHTS = """\
import pandas as pd

# How much each measure counts in the score, 1 in all at most. Below 0, less of it is better.
measures, weights = input_0["measures"].copy(), [!! weights !!]
sign = measures["better"].map({"more": 1, "less": -1}).fillna(0)
if not weights:
    # As it opens: equal, over the measures that say whether more or less of them is better.
    weights = list(sign / max(1, (sign != 0).sum()))
if len(weights) != len(measures):
    raise ValueError(f"Give {len(measures)} weights, one for each of these: {', '.join(measures['kind'])}.")
if sum(abs(weight) for weight in weights) > 1.000001:
    raise ValueError("The weights add up to more than 1, their signs aside.")
measures["weight"] = weights
# A measure of weight 0 leaves the plots, unless nobody says whether it is good or bad: that one is there to be read.
measures["in_plots"] = (measures["weight"] != 0) | (sign == 0) | (not [!! hide !!])
measures["order"] = range(1, len(measures) + 1)
return measures
"""
WEIGHTS_WIDGETS = [
    {"name": "weights", "type": "number-list", "label": "Weights, in the order of Measures. Empty is equal", "default": []},
    {"name": "hide", "type": "checkbox", "label": "Leave out of the plots what has no weight", "default": True},
]

#: The score of a table that has a scaled column for each measure, and what a map of it colors.
SCORED = """\
for one in measures.itertuples():
    has = rows[f"measure_{one.kind}"]
    rows["score"] = rows.get("score", 0.0) + abs(one.weight) * (1 - has if one.weight < 0 else has)
rows = rows.drop(columns=[f"measure_{one.kind}" for one in measures.itertuples() if not one.in_plots])
rows["shown"] = rows["score"] if shown == "The score" else rows[f"value_{shown}"]
"""
#: What both hand on: four digits of each measure, which are enough to read it by.
SHORT = """\
read = ["shown", *(column for column in scored if column.startswith("value_"))]
scored[read] = scored[read].map(lambda value: float(f"{value:.4g}"))
return scored
"""

NEIGHBORHOOD_SCORE = f"""\
import pandas as pd

# The score of each neighborhood: what it has of each measure, from 0 to 1, times the measure's weight. Where less is
# better, what it does not have counts.
rows, measures, shown = input_0["areas"].copy(), input_1, [!! shown !!]
{SCORED}
rows = rows.sort_values("score", ascending=False)
rows.insert(2, "rank", range(1, len(rows) + 1))

# The average of them all is the first row, whose line the plot opens with. It gets a speck of a shape, since a plot and
# the map beside it light each other by counting the rows that have one.
speck = rows.union_all().centroid.buffer(0.5)
average = rows.drop(columns=["rank", "geometry"]).mean(numeric_only=True).to_frame().T.assign(name="Average", area_id="average", geometry=[speck])
scored = pd.concat([rows.iloc[:0], average, rows], ignore_index=True)[rows.columns].set_crs(rows.crs)
# Four digits of each measure are enough to read it by.
{SHORT}"""


def shown_widget(source: str) -> list[dict]:
    return [{"name": "shown", "type": "choice", "label": "Color the map by", "default": SCORE, "options": {"choicesFrom": source}}]


DENSITY = """\
import numpy as np
import rasterio
from scipy.ndimage import convolve

# How dense one kind of point is: a grid whose cells each add up the points within reach, by a Gaussian that gives the far
# ones less, per square kilometer. A kind that adds up values adds up those.
data, own, areas = input_0, input_1, input_2["areas"]
kind, cell, reach = [!! kind !!], [!! cell !!], [!! reach !!]
points = data["points"] if kind in set(data["points"]["kind"]) else own["points"]
points = points[points["kind"] == kind].to_crs(areas.crs)
adds = input_2["measures"].set_index("kind")["how"][kind] == "sum"
west, south, east, north = areas.total_bounds
columns, rows = int(np.ceil((east - west) / cell)), int(np.ceil((north - south) / cell))
edges = [north - cell * np.arange(rows, -1, -1), west + cell * np.arange(columns + 1)]
count = np.histogram2d(points.geometry.y, points.geometry.x, bins=edges, weights=points["value"] if adds else None)[0][::-1]

across = np.arange(-int(reach // cell), int(reach // cell) + 1) * cell
far = np.hypot(across[:, None], across)
near = np.where(far <= reach, np.exp(-0.5 * (far / (reach / 3))**2), 0)
density = convolve(count, near / near.sum(), mode="constant") / (cell / 1000)**2
density[density < density.max() / 200] = np.nan

path = curio_output_file("density.tif")
place = rasterio.transform.from_origin(west, north, cell, cell)
with rasterio.open(path, "w", driver="GTiff", width=columns, height=rows, count=1, dtype="float32", crs=areas.crs, transform=place, nodata=np.nan) as raster:
    raster.write(density.astype("float32"), 1)
    raster.set_band_description(1, "per_square_kilometer")

# The points themselves, as pins, unless there are too many to see.
pins = points if len(points) <= [!! pins !!] else points.iloc[:0]
print(f"{len(points):,} points of {kind}, {density[~np.isnan(density)].max():,.0f} per square kilometer at most" + ("." if len(pins) else "; no pins, there are too many."))
pins.metadata = {"layerType": "points"}
return {"density": rasterio.open(path), "pins": pins[["kind", "geometry"]]} if len(pins) else {"density": rasterio.open(path)}
"""
DENSITY_WIDGETS = [
    {"name": "kind", "type": "choice", "label": "Points", "default": "Subway", "options": {"choicesFrom": "input_2.point_kinds"}},
    {"name": "cell", "type": "number", "label": "Side of a cell", "default": 50, "options": {"min": 10, "units": "m"}},
    {"name": "reach", "type": "number", "label": "Reach, a quarter mile as it opens", "default": 402, "options": {"min": 20, "units": "m"}},
    {"name": "pins", "type": "number", "label": "Pins, when there are at most", "default": 3000, "options": {"min": 0}},
]

PICKED_BUILDINGS = """\
# The buildings of one neighborhood, each with all its pieces.
buildings, areas, picked = [!! input_0:buildings !!], input_1["areas"], [!! neighborhood !!]
area = areas[areas["name"] == picked]
held = buildings.loc[buildings.intersects(area.to_crs(buildings.crs).union_all()), "building_id"].unique()
buildings = buildings[buildings["building_id"].isin(held)]
print(f"{picked}: {len(held):,} buildings in {len(buildings):,} pieces.")
return buildings
"""

BUILDING_MEASURES = f"""\
import geopandas as gpd
import pandas as pd
import shapely

{SCALED}

# What each building has around it: the points of each kind within reach of its middle, and the mean sky of the streets
# whose middle is. A row is a piece of a building, and each has what its building has.
buildings, data, streets, own, reach = input_0, input_1, input_2, input_3, [!! reach !!]
sky = pd.DataFrame([{{"kind": "{SKY_KIND}", "how": "mean"}}])
measures = pd.concat([data["measures"], own["measures"], sky], ignore_index=True)
# A building goes by the name of its largest piece that has one, since a restaurant on its roof can have a name too, or else
# by its id.
largest_first = buildings.assign(bulk=buildings.area * (buildings["height"] - buildings["min_height"])).sort_values("bulk", ascending=False)
whole = largest_first.groupby("building_id", sort=False).agg(**{{"name": ("name", "first"), "value_Height (m)": ("height", "max")}})
whole["name"] = whole["name"].fillna(whole.index.to_series())
middle = buildings.groupby("building_id").geometry.apply(lambda pieces: shapely.centroid(shapely.geometrycollections(pieces.values))).loc[whole.index]
near = middle.buffer(reach).union_all().envelope

points = pd.concat([layer.to_crs(buildings.crs).astype({{"kind": str}}) for layer in (data["points"], own["points"]) if len(layer)])
points = points[points.within(near)]
streets = streets.to_crs(buildings.crs)
streets = streets[streets.intersects(near)].assign(kind="{SKY_KIND}", value=lambda rows: rows["sky"])
held = pd.concat([points[["kind", "value", "geometry"]], streets.set_geometry(streets.centroid)[["kind", "value", "geometry"]]], ignore_index=True)
at, which = shapely.STRtree(held.geometry.values).query(middle.values, predicate="dwithin", distance=reach)
pairs = held[["kind", "value"]].iloc[which].assign(building_id=whole.index[at])

for one in measures.itertuples():
    groups = pairs.loc[pairs["kind"] == one.kind].groupby("building_id")["value"]
    found = whole.index.to_series().map(groups.size() if one.how == "count" else groups.agg(one.how)).astype(float)
    whole[f"value_{{one.kind}}"] = found if one.how == "mean" else found.fillna(0)
    whole[f"measure_{{one.kind}}"] = scaled(whole[f"value_{{one.kind}}"])

# The menu of the landmark: the tallest of them, each once.
tallest = whole.sort_values("value_Height (m)", ascending=False).head(20)
names = tallest["name"].where(~tallest["name"].duplicated(keep=False), tallest["name"] + " (" + tallest.index + ")")
whole["landmark"] = names
buildings = buildings.drop(columns="name").merge(whole.reset_index(), on="building_id", how="left")
around = streets[["piece_id", "name", "sky", "geometry"]]
# A line around the buildings goes first, since a map cuts what it draws to the box of its first layer: the streets end there.
box = shapely.box(*buildings.total_bounds).buffer(50).envelope
edge = gpd.GeoDataFrame({{"name": ["The edge of the map"]}}, geometry=[box.boundary], crs=buildings.crs)
edge.metadata, buildings.metadata, around.metadata = {{"layerType": "polylines"}}, {{"layerType": "buildings"}}, {{"layerType": "roads"}}
return {{"edge": edge, "buildings": buildings, "streets": around, "kinds": ["{SCORE}", *measures["kind"]], "tallest": ["The tallest of them", *names]}}
"""
REACH = [{"name": "reach", "type": "number", "label": "What counts as near", "default": 300, "options": {"min": 10, "units": "m"}}]

BUILDING_SCORE = f"""\
import pandas as pd

# The score of each building, as a neighborhood's: what it has of each measure times the measure's weight.
rows, measures, shown = input_0["buildings"].copy(), input_1, [!! shown !!]
{SCORED}
# A building has a row for each of its pieces. The first of them stands for it where a view counts buildings.
rows["one_row"] = (~rows["building_id"].duplicated()).astype(int)
rows = rows.sort_values(["score", "building_id"], ascending=[False, True])

# The average of them all is the first row, whose line the plot opens with, with a speck of a shape, as a neighborhood's.
one_each = rows[rows["one_row"] == 1]
speck = {{"geometry": [one_each.union_all().centroid.buffer(0.1)], "height": 0.1, "min_height": 0.0}}
average = one_each.drop(columns=["one_row", "geometry", "height", "min_height"]).mean(numeric_only=True).to_frame().T.assign(name="Average", building_id="average", one_row=1, **speck)
scored = pd.concat([rows.iloc[:0], average, rows], ignore_index=True)[rows.columns].set_crs(rows.crs)
scored.metadata = {{"layerType": "buildings"}}
# Four digits of each measure are enough to read it by.
{SHORT}"""

AROUND = """\
import geopandas as gpd
import shapely

# The landmark, and the buildings that stand within reach of it: what can be seen from it. One of them can be marked as
# the site of a design, with a 1 under design.
buildings, measured, picked, reach = [!! input_0:buildings !!], input_1["buildings"], [!! landmark !!], [!! reach !!]
tall = measured.dropna(subset=["landmark"]).sort_values("value_Height (m)", ascending=False)
landmark_id = tall["building_id"].iloc[0] if picked == "The tallest of them" else tall.loc[tall["landmark"] == picked, "building_id"].iloc[0]
landmark = buildings[buildings["building_id"] == landmark_id]
near = buildings.loc[buildings.dwithin(landmark.union_all(), reach), "building_id"].unique()
around = buildings[buildings["building_id"].isin(near) & (buildings["building_id"] != landmark_id)].assign(design=0)
print(f"{tall.loc[tall['building_id'] == landmark_id, 'landmark'].iloc[0]}, {landmark['height'].max():.0f} m tall, with {len(near) - 1:,} buildings within {reach:,} m.")

# The ground they all stand on, a little wider, with the landmark in the middle, where the maps then look. A line around it
# goes first, since a map cuts what it draws to the box of its first layer.
west, south, east, north = buildings[buildings["building_id"].isin(near)].total_bounds
middle = landmark.union_all().centroid
box = middle.buffer(150 + max(middle.x - west, east - middle.x, middle.y - south, north - middle.y)).envelope
ground, edge = [!! input_0:ground !!].clip(box), gpd.GeoDataFrame({"name": ["The edge of the map"]}, geometry=[box.boundary], crs=buildings.crs)
edge.metadata, ground.metadata, around.metadata, landmark.metadata = {"layerType": "polylines"}, {"layerType": "surface"}, {"layerType": "buildings"}, {"layerType": "buildings"}
return {"edge": edge, "ground": ground, "around": around, "landmark": landmark}
"""
AROUND_WIDGETS = [
    {"name": "landmark", "type": "choice", "label": "Landmark", "default": "The tallest of them", "options": {"choicesFrom": "input_1.tallest"}},
    {"name": "reach", "type": "number", "label": "What is seen from it", "default": 1500, "options": {"min": 100, "units": "m"}},
]

CAMERAS = """\
import geopandas as gpd
import numpy as np
import pandas as pd

# Where to look from. From the landmark: up the middle of its largest piece, by volume, at 10% to 95% of the height from the
# ground to its top. From the streets near the site: 1.5 m above the middle of each piece of street, straight up.
around, landmark = [!! input_0:around !!], [!! input_0:landmark !!]
streets, eyes, near = input_1.to_crs(around.crs), [!! eyes !!], [!! near !!]
largest = landmark.loc[(landmark.area * (landmark["height"] - landmark["min_height"])).idxmax()]
foot = landmark["min_height"].min()
heights = foot + np.linspace(0.1, 0.95, eyes) * (largest["height"] - foot)
middle = largest.geometry.centroid
from_landmark = gpd.GeoDataFrame({"eye": range(1, eyes + 1)}, geometry=gpd.points_from_xy([middle.x] * eyes, [middle.y] * eyes, heights), crs=around.crs)

site = around[around["design"].fillna(0).astype(float) != 0]
if site.empty:
    raise ValueError("No building is marked as the site. In Site, pick one and set its design to 1, or draw an outline with a design of 1.")
at = streets.interpolate(0.5, normalized=True)
close = at.dwithin(site.union_all(), near)
pieces, at = streets[close], at[close]
# A line around all that the maps of what changes draw, with the site in its middle, where they look. It goes first, since a
# map cuts what it draws to the box of its first layer.
west, south, east, north = pd.concat([around.geometry, landmark.geometry]).total_bounds
center = site.union_all().centroid
box = center.buffer(150 + max(center.x - west, east - center.x, center.y - south, north - center.y)).envelope
edge = gpd.GeoDataFrame({"name": ["The edge of the map"]}, geometry=[box.boundary], crs=around.crs)
on_the_street = pieces[["piece_id", "name"]].set_geometry(gpd.points_from_xy(at.x, at.y, [1.5] * len(at)), crs=around.crs)
print(f"{eyes} heights up {largest['name'] or 'the landmark'}, from {heights[0]:.0f} to {heights[-1]:.0f} m, and {len(pieces)} pieces of street within {near} m of the site.")
edge.metadata, from_landmark.metadata, on_the_street.metadata, pieces.metadata = {"layerType": "polylines"}, {"layerType": "points"}, {"layerType": "points"}, {"layerType": "roads"}
return {"around_the_site": edge, "eyes": from_landmark, "places": on_the_street, "pieces": pieces}
"""
CAMERA_WIDGETS = [
    {"name": "eyes", "type": "number", "label": "Heights up the landmark", "default": 8, "options": {"min": 1, "max": 50, "step": 1}},
    {"name": "near", "type": "number", "label": "Streets near the site", "default": 300, "options": {"min": 10, "units": "m"}},
]


# ---------------------------------------------------------------------------
# Example 46: two designs
# ---------------------------------------------------------------------------

#: What a pass measured moves from *compute* to columns of its own. One more names a building or a piece of street alike, by which
#: the list of changes and the maps light each other.
PLACE_OF_A_BUILDING = "'compute', NULL, 'place_id', properties->>'building_id'"
PLACE_OF_A_STREET = "'compute', NULL, 'place_id', 'street/' || (pieces.properties->>'piece_id')"


#: What the design does to a building's view, or to the sky over a street, in the words and the colors of the maps.
SEEN = {"Loses view": "#dc2626", "Gains view": "#2563eb", "The new building": "#eab308", "Other buildings": "#cbd5e1"}
SKY_SEEN = {"Loses sky": "#dc2626", "Gains sky": "#2563eb", "Under 1 point": "#94a3b8"}

#: Both passes draw the city as it is and with the design. The first looks out from the landmark, and counts how much of all it
#: sees each building fills. The second looks straight up from the streets near the site, and counts the sky. The queries after
#: them give each building and each piece of street what was measured of it, and the class a map colors it by.
IMPACT = {
    "compute": [
        {
            "type": "impact", "outputTableName": "view_change", "writeBack": True,
            "layers": [{"id": "buildings", "dataRef": "around", "afterRef": "input_1", "type": "buildings", "objectIdProperty": "building_id"}],
            "viewpoints": {"dataRef": "eyes", "sampling": {"directions": 36}},
            "camera": {"fov": 45, "clip": {"near": 1, "far": 1500}}, "tileSize": 96,
            "aggregation": {"type": "objects"},
        },
        {
            "type": "impact", "outputTableName": "sky_change", "writeBack": True,
            "layers": [
                {"id": "buildings", "dataRef": "around", "afterRef": "input_1", "type": "buildings"},
                {"id": "landmark", "dataRef": "landmark", "type": "buildings"},
            ],
            "viewpoints": {"dataRef": "places", "sampling": {"directions": 1, "pitchDeg": 90}}, "tileSize": 64,
            "aggregation": {"type": "classes", "includeBackground": True, "backgroundLayerType": "sky"},
        },
    ],
    "data": [
        {
            "type": "sql", "after": "compute", "outputTableName": "buildings", "layerType": "buildings",
            "query": (
                f"SELECT * EXCLUDE (properties), json_merge_patch(properties, properties->'compute', json_object({PLACE_OF_A_BUILDING}, "
                "'shown', CASE WHEN (properties->>'design_block') IS NOT NULL THEN 'The new building' WHEN (properties->'compute'->>'result_pixels') = 'loss' THEN 'Loses view' "
                "WHEN (properties->'compute'->>'result_pixels') = 'gain' THEN 'Gains view' ELSE 'Other buildings' END)) AS properties "
                "FROM view_change WHERE (properties->'compute'->>'stands') <> 'before'"
            ),
        },
        {
            "type": "sql", "after": "compute", "outputTableName": "streets", "layerType": "roads",
            "query": (
                f"SELECT pieces.* EXCLUDE (properties), json_merge_patch(pieces.properties, sky_change.properties->'compute', json_object({PLACE_OF_A_STREET}, "
                "'shown', CASE (sky_change.properties->'compute'->>'result_sky') WHEN 'loss' THEN 'Loses sky' WHEN 'gain' THEN 'Gains sky' ELSE 'Under 1 point' END)) AS properties "
                "FROM pieces JOIN sky_change ON (pieces.properties->>'piece_id') = (sky_change.properties->>'piece_id')"
            ),
        },
        *({"type": "drop", "after": "compute", "dataRef": table} for table in ("around", "input_1", "eyes", "places", "pieces", "view_change", "sky_change")),
    ],
}

CHANGES = """\
import geopandas as gpd
import pandas as pd

# What each design changes, the buildings and then the streets, the largest changes first, and each design in a few
# numbers. All are percents: of what the landmark sees, and of the sky over a street. Beside a building's part of the view
# is the share of the looks it shows in, as a text, since a street has none.
names, rows, totals = [!! names !!], [], []
looks = lambda shares: (shares * 100).map("{:.1f}".format)
if len(names) != 2:
    raise ValueError(f"Name the two designs, in the order of the circles. There are {len(names)} names.")
for design, given in zip(names, (input_0, input_1)):
    buildings, streets = curio_layer(given, "buildings"), curio_layer(given, "streets")
    new = buildings[buildings["shown"] == "The new building"]
    # A building has a row for each of its pieces, and counts once.
    once = buildings[buildings["shown"] != "The new building"].drop_duplicates("building_id")
    changed = once[once["shown"] != "Other buildings"]
    seen = changed[changed["before_pixels"] > 0]
    rows.append(gpd.GeoDataFrame({"design": design, "what": "Building", "name": changed["name"].fillna(changed["building_id"]), "before": changed["before_pixels"] * 100,
                                  "after": changed["after_pixels"] * 100, "change": changed["change_pixels"], "looks before": looks(changed["before_looks"]),
                                  "looks after": looks(changed["after_looks"]), "place_id": changed["place_id"]}, geometry=changed.geometry, crs=changed.crs))
    moved = streets[streets["shown"] != "Under 1 point"]
    rows.append(gpd.GeoDataFrame({"design": design, "what": "Street", "name": moved["name"].fillna("A street with no name"), "before": moved["before_sky"] * 100,
                                  "after": moved["after_sky"] * 100, "change": moved["change_sky"], "looks before": "", "looks after": "", "place_id": moved["place_id"]}, geometry=moved.geometry, crs=moved.crs))
    under = streets[streets["before_sky"] > 0]
    totals += [
        (design, "Height (m)", new["design_height"].max()), (design, "Floor area (m2)", new["design_floor_area"].max()),
        (design, "Buildings that lose view of the landmark", (changed["shown"] == "Loses view").sum()),
        (design, "Of these, seen in fewer looks", ((changed["shown"] == "Loses view") & (changed["result_looks"] == "loss")).sum()),
        (design, "Buildings that gain view", (changed["shown"] == "Gains view").sum()),
        (design, "Mean change of their view (%)", (seen["after_pixels"] / seen["before_pixels"] - 1).mean() * 100),
        (design, "Pieces of street that lose sky", (streets["shown"] == "Loses sky").sum()),
        (design, "Mean change of the sky over the streets (%)", (under["after_sky"] / under["before_sky"] - 1).mean() * 100),
    ]
listed = pd.concat(rows)
listed = listed.iloc[listed["change"].abs().argsort()[::-1]].sort_values("what", kind="stable")
facts = gpd.GeoDataFrame(pd.DataFrame(totals, columns=["design", "name", "after"]).assign(what="Design"), geometry=[None] * len(totals), crs=listed.crs)
return pd.concat([facts, listed], ignore_index=True)
"""
DESIGN_NAMES = [{"name": "names", "type": "text-list", "label": "The designs, in the order of the circles", "default": ["Wide", "Slender"]}]

# ---------------------------------------------------------------------------
# Example 46: views
# ---------------------------------------------------------------------------

VEGA = "https://vega.github.io/schema/vega-lite/v5.json"
LIT, PLAIN, BLUE, RED, GRAY = "#1d4ed8", "#c5ced6", "#2563eb", "#dc2626", "#9ca3af"
#: What every map stands on: OpenStreetMap's light tiles, with its parks and its water.
STREET_MAP = {"style": "light", "basemap": {"source": "osmLight"}, "highlightColor": LIT}
#: A page has one color for the marks of all its Autark plots, and one for those that are lit.
PLOT = {"markColor": PLAIN, "highlightColor": LIT}
TILTED, CLOSE = {"pitch": 35}, {"pitch": 45, "zoom": 15}
#: The maps of what changes are seen from the southwest: there the new building does not hide behind what loses view, and the legend
#: does not cover it.
ACROSS = {"pitch": 40, "zoom": 15.3, "bearing": 68}
#: What a map loads first and does not show: the line around all that it draws.
EDGE = {"dataRef": "edge", "title": "The edge of the map", "isSkip": True}


def streets_by_sky(source: str, width: int) -> dict:
    return {"dataRef": source, "title": "Share of sky seen from the streets", "getFnv": "sky", "colorMapInterpolator": "interpolateGreys", "colorMapReverse": True, "colorMapRange": [0, 1], "width": width}


#: The plot opens with its first row lit, the average. An axis runs from the least to the most of its measure.
def measures_plot(source: str, key: str, what: str) -> dict:
    return {"id": "measures", "dataRef": source, "title": f"Each line is a {what}, blue the average", "mark": "parallel-coordinates", "tickFormats": [".1f", ".1f"], "margins": {"left": 40, "right": 30, "top": 64, "bottom": 20}, "axis": [{"startsWith": "measure_", "domain": [0, 1]}], "selection": [0], "events": ["brushY"],
            "selectFields": [key], **PLOT}


NEIGHBORHOOD_MAP = {
    "layout": {"type": "vertical", "gap": 10},
    "map": {"id": "map", **STREET_MAP, "layerRefs": [
        {"dataRef": "city_surface"},
        {"dataRef": "input_1", "title": "What the map is colored by: see Neighborhood score", "getFnv": "shown", "getFnvType": "quantitative", "colorMapInterpolator": "interpolateYlGnBu",
         "opacity": 0.8, "legend": True, "isPick": True, "selectFields": ["area_id"]},
    ]},
    "plot": measures_plot("input_1", "area_id", "neighborhood"),
    "links": [{"source": "measures", "target": "map"}],
}
BUILDING_MAP = {
    "layout": {"type": "vertical", "gap": 10},
    "map": {"id": "map", **STREET_MAP, "camera": TILTED, "layerRefs": [
        EDGE, streets_by_sky("streets", 6),
        {"dataRef": "input_1", "title": "What the map is colored by: see Building score", "layerType": "buildings", "getFnv": "shown", "getFnvType": "quantitative",
         "colorMapInterpolator": "interpolateYlGnBu", "opacity": "[!! opacity !!]", "legend": True, "isPick": True, "selectFields": ["building_id"]},
    ]},
    "plot": measures_plot("input_1", "building_id", "building"),
    "links": [{"source": "measures", "target": "map"}],
}
OPACITY = [{"name": "opacity", "type": "slider", "label": "How solid the buildings are", "default": 1, "options": {"min": 0.1, "max": 1, "step": 0.05}}]


def best_first(title: str, key: str, columns: list[str], *only: dict) -> dict:
    """A table of the rows by their score, with every measure as it is, and without the average, which has no place among them."""
    return {"plot": {"dataRef": "input_0", "mark": "table", "title": title, "axis": [*columns, "score", {"startsWith": "value_"}], "columnFormats": {"score": ".3f"},
                     "filter": [{"attribute": key, "op": "!=", "value": "average"}, *only],
                     "transform": {"preset": "sort", "options": {"column": "score", "direction": "desc"}}, "events": ["click"], "selectFields": [key], **PLOT}}


NEIGHBORHOOD_TABLE = best_first("The neighborhoods, the best first", "area_id", ["rank", "name"])
BUILDING_TABLE = best_first("The buildings of the neighborhood, the best first", "building_id", ["name"], {"attribute": "one_row", "op": "==", "value": 1})

DENSITY_MAP = {"map": {**STREET_MAP, "layerRefs": [
    {"dataRef": "city_surface"},
    {"dataRef": "[!! input_1:density !!]", "getFnv": "per_square_kilometer", "colorMapInterpolator": "interpolateYlOrRd", "opacity": 0.75, "legend": True, "title": "Per square kilometer: see Density"},
]}}

EXISTING = {"map": {**STREET_MAP, "camera": CLOSE, "layerRefs": [
    EDGE, {"dataRef": "ground"}, {"dataRef": "around", "title": "The buildings around the landmark", "color": GRAY, "isPick": True, "selectFields": ["building_id"]},
    {"dataRef": "landmark", "title": "The landmark", "color": "#0f766e"},
]}}

def by_class(source: str, title: str, colors: dict, **more) -> dict:
    """A layer colored by its classes, each in its own color."""
    return {"dataRef": source, "title": title, "getFnv": "shown", "getFnvType": "categorical", "colorMapDomain": list(colors), "colorMapCategoryColors": list(colors.values()), **more}


WHAT_CHANGES = {"map": {**STREET_MAP, "camera": ACROSS, "layerRefs": [
    {**EDGE, "dataRef": "around_the_site"}, {"dataRef": "ground"},
    by_class("streets", "Sky over the streets", SKY_SEEN, width=10),
    {"dataRef": "landmark", "title": "The landmark", "color": "#0f766e"},
    by_class("buildings", "The view from the landmark", SEEN, legend=True, isPick=True, selectFields=["place_id"]),
]}}

CHANGES_BY_ROW = {"plot": {
    "dataRef": "input_0", "mark": "table", "title": "What each tower changes, in percent", "axis": ["design", "what", "name", "before", "after", "change", "looks before", "looks after"],
    "filter": [{"attribute": "what", "op": "!=", "value": "Design"}],
    "columnFormats": {"before": ".3f", "after": ".3f", "change": "+.3f"}, "events": ["click"], "selectFields": ["place_id"], **PLOT,
}}


def chart_of(title: str, **spec) -> dict:
    return {"$schema": VEGA, "title": {"text": title, "anchor": "start", "fontSize": 13}, **spec, "config": {"view": {"stroke": None}}}


def bar_picked(key: str) -> dict:
    """The outline of a bar that is clicked, or whose row a linked view lights."""
    return {"stroke": {"condition": [{"param": "pick", "empty": False, "value": LIT}, {"test": "datum.interacted === '1'", "value": LIT}], "value": None}, "strokeWidth": {"value": 2}}


MEASURES = chart_of(
    "What is measured, and how much it counts",
    transform=[{"calculate": "datum.weight > 0 ? 'More is better' : datum.weight < 0 ? 'Less is better' : 'Shown, not scored'", "as": "way"}],
    layer=[
        {
            "mark": {"type": "bar"},
            "encoding": {
                "y": {"field": "label", "type": "nominal", "sort": {"field": "order", "op": "min"}, "title": None, "axis": {"labelLimit": 300, "ticks": False, "domain": False}},
                "x": {"field": "weight", "type": "quantitative", "title": "Weight in the score, below 0 where less is better"},
                "color": {"field": "way", "type": "nominal", "title": None, "legend": {"orient": "bottom"}, "scale": {"domain": ["More is better", "Less is better", "Shown, not scored"], "range": [BLUE, RED, GRAY]}},
                "tooltip": [{"field": "label", "title": "Measure"}, {"field": "unit", "title": "Unit"}, {"field": "how", "title": "Each place gets their"},
                            {"field": "weight", "type": "quantitative", "title": "Weight", "format": ".3f"}],
            },
        },
        {"mark": {"type": "rule", "color": "#6b7280"}, "encoding": {"x": {"datum": 0}}},
    ],
)

RANKING = chart_of(
    "Neighborhoods by their score",
    transform=[{"filter": "isValid(datum.rank)"}],
    params=[{"name": "pick", "select": {"type": "point", "fields": ["area_id"]}}],
    mark={"type": "bar", "cursor": "pointer"},
    encoding={
        "y": {"field": "name", "type": "nominal", "sort": {"field": "rank", "op": "min"}, "title": None, "axis": {"labelLimit": 270, "labelFontSize": 9, "ticks": False, "domain": False}},
        "x": {"field": "score", "type": "quantitative", "title": "Score, from 0 to the sum of the weights"},
        "color": {"field": "score", "type": "quantitative", "legend": None, "scale": {"scheme": "yellowgreenblue"}},
        **bar_picked("area_id"),
        "tooltip": [{"field": "name", "title": "Neighborhood"}, {"field": "rank", "title": "Rank"}, {"field": "score", "type": "quantitative", "title": "Score", "format": ".3f"}],
    },
)

LANDMARKS = chart_of(
    "The tallest buildings of the neighborhood",
    transform=[{"filter": "datum.one_row === 1 && isValid(datum.landmark)"}],
    params=[{"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}],
    mark={"type": "bar", "cursor": "pointer"},
    encoding={
        "y": {"field": "landmark", "type": "nominal", "sort": "-x", "title": None, "axis": {"labelLimit": 210, "ticks": False, "domain": False}},
        "x": {"field": "value_Height (m)", "type": "quantitative", "title": "Height (m)"},
        "color": {"value": "#64748b"},
        **bar_picked("building_id"),
        "tooltip": [{"field": "landmark", "title": "Building"}, {"field": "value_Height (m)", "type": "quantitative", "title": "Height (m)", "format": ".0f"}, {"field": "score", "type": "quantitative", "title": "Score", "format": ".3f"}],
    },
)

#: Each number of a design against the other's: a bar as long as its share of the larger, since each has a unit of its own.
DESIGNS = chart_of(
    "The two designs, number by number",
    transform=[
        {"filter": "datum.what === 'Design'"}, {"window": [{"op": "row_number", "as": "order"}]}, {"calculate": "abs(datum.after)", "as": "size"},
        {"joinaggregate": [{"op": "max", "field": "size", "as": "most"}, {"op": "min", "field": "order", "as": "place"}], "groupby": ["name"]},
        {"calculate": "datum.most > 0 ? datum.size / datum.most : 0", "as": "share"},
    ],
    encoding={
        "y": {"field": "name", "type": "nominal", "sort": {"field": "place", "op": "min"}, "title": None, "axis": {"labelLimit": 420, "ticks": False, "domain": False}},
        "yOffset": {"field": "design", "type": "nominal", "sort": {"field": "order", "op": "min"}},
        "x": {"field": "share", "type": "quantitative", "axis": None, "scale": {"domain": [0, 1.25]}},
    },
    layer=[
        {"mark": {"type": "bar"}, "encoding": {
            "color": {"field": "design", "type": "nominal", "title": None, "sort": {"field": "order", "op": "min"}, "scale": {"range": ["#0ea5e9", "#f59e0b"]}, "legend": {"orient": "right"}},
            "tooltip": [{"field": "design", "title": "Design"}, {"field": "name", "title": "What"}, {"field": "after", "type": "quantitative", "title": "Value", "format": ",.2~f"}],
        }},
        {"mark": {"type": "text", "align": "left", "dx": 4, "fontSize": 11, "color": "#374151"}, "encoding": {"text": {"field": "after", "type": "quantitative", "format": ",.2~f"}}},
    ],
)

QUESTION = """\
## Where would a new tower go in Manhattan, and what would it take from the city?

- **Weights** says how much each measure counts. Its order is that of **Measures**, and below 0 less is better.
- **Picked buildings** opens a neighborhood by its name.
- **Around the landmark** picks what the views are of. **Site** marks where the new building stands.
- **Tower** shapes each design. Both have the same floor area, so that the two can be compared.
"""


ABOUT = [
    {"name": "about", "type": "number", "label": "Length of a piece, about", "default": 125, "options": {"min": 5, "units": "m"}},
    {"name": "most", "type": "number", "label": "Length of a piece, at most", "default": 150, "options": {"min": 5, "units": "m"}},
    {"name": "eyes", "type": "number", "label": "Height of the camera", "default": 1.5, "options": {"min": 0, "units": "m"}},
]


def small_nodes() -> list[tuple]:
    return [
        ("city-ground", "City", "Load the ground and the streets.", own(AUTARK, city("surface", "roads", tagSets=WALKED)), {}),
        ("city-buildings", "Manhattan's buildings", "Load the buildings, each with one id and a height for each of its pieces.", packaged(OPENSTREETMAP, "openstreetmap-buildings", extract=EXTRACT), {}),
        ("buildings-and-streets", "Buildings and streets", "Say what stands where no height is known, and which ways are streets.", own(PYTHON, BUILDINGS_AND_STREETS), {}),
        ("street-pieces", "Street pieces", "Cut the streets into pieces, with a camera over the middle of each.", own(PYTHON, STREET_PIECES, ABOUT), {}),
        ("sky", "Sky", "Measure how much sky each piece of street sees.", own(AUTARK, SKY), {"width": 760, "height": 640}),
    ]


SMALL_EDGES = [
    ("city-ground", "buildings-and-streets"), ("city-buildings", "buildings-and-streets"), ("buildings-and-streets", "street-pieces"),
    ("buildings-and-streets", "sky"), ("street-pieces", "sky"),
]


#: The building at 113 Greenwich Street, on a lot that has built less than half of what it may.
SITE = "way/278033596"
NEIGHBORHOOD = "Financial District-Battery Park City"
#: Two towers of 220,000 square feet on that lot, each on a base of 5 m that fills it: 80 by 120 feet, and 65 by 65.
FLOOR_AREA = 20439
WIDE_TOWER = {"heights": [5, 71], "widths": [500, 24.38], "depths": [500, 36.58], "sizes": "meters", "floor_area": FLOOR_AREA}
SLENDER_TOWER = {"heights": [5, 163], "widths": [500, 19.81], "depths": [500, 19.81], "sizes": "meters", "floor_area": FLOOR_AREA}

SITE_EDITS = f"""\
# A Map Editor writes this code: each edit made on the map it is linked to is a line of it.
return curio_edit_features(input_0, [
    {{"op": "set", "layer": "around", "ids": ["{SITE}"], "column": "design", "value": 1, "label": "The site of the new building"}},
], key="building_id", layer="around")
"""


def picked(widgets: list[dict], **values) -> list[dict]:
    """*widgets* with *values* picked in them."""
    assert set(values) <= {widget["name"] for widget in widgets}
    return [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]


def tower(shape: dict) -> dict:
    return packaged(PROPOSALS, "stack-blocks", layers={"input_0": "around"}, **shape)


NEIGHBORHOODS = [{"name": "neighborhood", "type": "choice", "label": "Neighborhood", "default": "", "options": {"choicesFrom": "input_1.names"}}]
PAIR, WIDE, EDITED = {"width": 1000, "height": 1000}, {"width": 620, "height": 420}, {"width": 640, "height": 560}
VIEW = {"width": 760, "height": 640}


def nodes() -> list[tuple]:
    return [
        ("the-question", "Where to build in Manhattan", "Say what the dataflow asks and how to use it.", own(NOTE, QUESTION), {"width": 560, "height": 420}),
        ("city-ground", "City", "Load the ground that the maps stand on.", own(AUTARK, city("surface")), {}),
        ("city-buildings", "Manhattan's buildings", "Load the buildings, each with one id and a height for each of its pieces.", packaged(OPENSTREETMAP, "openstreetmap-buildings", extract=EXTRACT), {}),
        ("buildings-and-ground", "Buildings and ground", "Bring the buildings into meters, and say what stands where no height is known.", own(PYTHON, BUILDINGS_AND_GROUND), {}),
        ("indicators", "Manhattan's neighborhoods and points", "Load the neighborhoods, and what is where in them.", own(LOADING, LOAD_INDICATORS), {}),
        ("street-sky", "Streets and their sky", "Load every piece of street with the sky it sees.", own(LOADING, LOAD_STREETS), {}),
        ("own-points", "Own points", "Add a measure from points of one's own.", own(LOADING, OWN_POINTS, OWN_WIDGETS), {}),

        ("neighborhood-measures", "Neighborhood measures", "Count what each neighborhood has of each kind.", own(PYTHON, NEIGHBORHOOD_MEASURES, PER_AREA), {}),
        ("measure-weights", "Weights", "Say how much each measure counts, and whether less of it is better.", own(PYTHON, WEIGHTS, WEIGHTS_WIDGETS), {}),
        ("measures-chart", "Measures", "Show what is measured, with its unit and its weight.", own(VEGA_LITE, MEASURES), WIDE),
        ("neighborhood-score", "Neighborhood score", "Add up the measures of each neighborhood by their weights.", own(PYTHON, NEIGHBORHOOD_SCORE, shown_widget("input_0.kinds")), {}),
        ("neighborhood-map", "Neighborhood map", "Draw the neighborhoods by a measure, beside every measure of each.", own(AUTARK, NEIGHBORHOOD_MAP), PAIR),
        ("neighborhood-table", "Neighborhood table", "List the neighborhoods with what each has.", own(AUTARK, NEIGHBORHOOD_TABLE), WIDE),
        ("neighborhood-ranking", "Ranking", "Rank the neighborhoods by their score.", own(VEGA_LITE, RANKING), {"width": 620, "height": 560}),
        ("point-density", "Density", "Spread one kind of point over a grid.", own(PYTHON, DENSITY, DENSITY_WIDGETS), {}),
        ("density-map", "Density map", "Draw how dense one kind of point is.", own(AUTARK, DENSITY_MAP), VIEW),

        ("picked-buildings", "Picked buildings", "Keep the buildings of one neighborhood.", own(PYTHON, PICKED_BUILDINGS, picked(NEIGHBORHOODS, neighborhood=NEIGHBORHOOD)), {}),
        ("building-measures", "Building measures", "Count what each building has around it.", own(PYTHON, BUILDING_MEASURES, REACH), {}),
        ("building-score", "Building score", "Add up the measures of each building by the same weights.", own(PYTHON, BUILDING_SCORE, shown_widget("input_0.kinds")), {}),
        ("building-map", "Building map", "Draw the buildings by a measure, beside every measure of each.", own(AUTARK, BUILDING_MAP, OPACITY), PAIR),
        ("building-table", "Building table", "List the buildings with what each has around it.", own(AUTARK, BUILDING_TABLE), {"width": 620, "height": 350}),
        ("landmarks", "Landmarks", "Show the tallest buildings, one of which the views are of.", own(VEGA_LITE, LANDMARKS), WIDE),

        ("around-the-landmark", "Around the landmark", "Keep what can be seen from the landmark.", own(PYTHON, AROUND, AROUND_WIDGETS), {}),
        ("tower-site", "Site", "Set the building that the design replaces.", own(EDITOR, SITE_EDITS), EDITED),
        ("existing", "Existing", "Draw the city as it is, to pick the site on.", own(AUTARK, EXISTING), VIEW),
        ("view-cameras", "Cameras", "Say where to look from, up the landmark and along the streets.", own(PYTHON, CAMERAS, CAMERA_WIDGETS), {}),

        ("wide-tower", "Tower", "Stand the blocks of a wide tower on the site.", tower(WIDE_TOWER), {}),
        ("wide-impact", "Impact", "Measure what the tower takes from the views and from the sky.", own(AUTARK, IMPACT), {}),
        ("wide-changes", "What changes", "Draw what loses and what gains.", own(AUTARK, WHAT_CHANGES), VIEW),
        ("slender-tower", "Tower", "Stand the blocks of a slender tower on the site.", tower(SLENDER_TOWER), {}),
        ("slender-impact", "Impact", "Measure what the tower takes from the views and from the sky.", own(AUTARK, IMPACT), {}),
        ("slender-changes", "What changes", "Draw what loses and what gains.", own(AUTARK, WHAT_CHANGES), VIEW),

        ("design-changes", "Changes", "List what each design changes, and put each design in a few numbers.", own(PYTHON, CHANGES, DESIGN_NAMES), {}),
        ("designs-chart", "Designs side by side", "Compare the two designs.", own(VEGA_LITE, DESIGNS), {"width": 820, "height": 380}),
        ("changes-by-row", "Changes by row", "List the buildings and the streets that change.", own(AUTARK, CHANGES_BY_ROW), {"width": 620, "height": 380}),
    ]


#: From, to, in the order of each node's circles from the top.
EDGES = [
    *((source, "buildings-and-ground") for source in ("city-ground", "city-buildings")),
    *((source, "neighborhood-measures") for source in ("indicators", "street-sky", "own-points")),
    ("neighborhood-measures", "measure-weights"), ("measure-weights", "measures-chart"),
    *((source, "neighborhood-score") for source in ("neighborhood-measures", "measure-weights")),
    *((source, "neighborhood-map") for source in ("city-ground", "neighborhood-score")), ("neighborhood-score", "neighborhood-table"), ("neighborhood-score", "neighborhood-ranking"),
    *((source, "point-density") for source in ("indicators", "own-points", "neighborhood-measures")), *((source, "density-map") for source in ("city-ground", "point-density")),
    *((source, "picked-buildings") for source in ("buildings-and-ground", "neighborhood-measures")),
    *((source, "building-measures") for source in ("picked-buildings", "indicators", "street-sky", "own-points")),
    *((source, "building-score") for source in ("building-measures", "measure-weights")),
    *((source, "building-map") for source in ("building-measures", "building-score")), ("building-score", "building-table"), ("building-score", "landmarks"),
    *((source, "around-the-landmark") for source in ("buildings-and-ground", "building-measures")),
    ("around-the-landmark", "tower-site"), ("tower-site", "existing"), *((source, "view-cameras") for source in ("tower-site", "street-sky")),
    *(pair for name in ("wide", "slender") for pair in (("tower-site", f"{name}-tower"), ("view-cameras", f"{name}-impact"), (f"{name}-tower", f"{name}-impact"), ("tower-site", f"{name}-impact"), (f"{name}-impact", f"{name}-changes"))),
    ("wide-impact", "design-changes"), ("slender-impact", "design-changes"), ("design-changes", "designs-chart"), ("design-changes", "changes-by-row"),
]
#: The views that light each other, and the Map Editor with the map it edits on.
LINKED = [
    ("neighborhood-ranking", "neighborhood-map"), ("neighborhood-map", "neighborhood-table"), ("neighborhood-ranking", "neighborhood-table"),
    ("landmarks", "building-map"), ("building-map", "building-table"), ("landmarks", "building-table"),
    ("tower-site", "existing"), ("changes-by-row", "wide-changes"), ("changes-by-row", "slender-changes"),
]
SHARED, COMPARED = ["tower-site", "view-cameras"], ["design-changes", "designs-chart", "changes-by-row"]
SCENARIOS = [
    ("wide", "Wide tower", "80 by 120 feet, with 220,000 square feet of floors.", "#3567c7"),
    ("slender", "Slender tower", "65 by 65 feet, with the same floors.", "#e86a3c"),
]
#: The dashboard: where each pinned node stands, x, y, width and height. The page fits them all into the window, so they lie twice as
#: wide as high, as a window is, and none is larger than what it holds needs: the smaller they are together, the larger is their text.
#: From the left: the question and the weights, the neighborhoods, the buildings of one, each map over its plot, its color and its
#: table, and both rankings. Below are the two designs, each in a frame of its own, 18 wide and 46 above it, beside what tells them
#: apart. *Density* and its map stay on the canvas. So does *Picked buildings*: the towers stand in one neighborhood, and nobody can
#: mark a lot of another on a dashboard.
LAYOUT = {
    "the-question": (0, 0, 470, 280), "measure-weights": (0, 290, 470, 190), "measures-chart": (0, 490, 470, 440),
    "neighborhood-map": (480, 0, 1000, 670), "neighborhood-score": (480, 680, 240, 250), "neighborhood-table": (730, 680, 750, 250),
    "building-map": (1490, 0, 1000, 670), "building-score": (1490, 680, 240, 250), "building-table": (1740, 680, 750, 250),
    "neighborhood-ranking": (2500, 0, 560, 470), "landmarks": (2500, 480, 560, 450),
    "wide-tower": (18, 1004, 290, 480), "wide-changes": (318, 1004, 700, 480), "slender-tower": (1074, 1004, 290, 480), "slender-changes": (1374, 1004, 700, 480),
    "around-the-landmark": (2102, 940, 260, 320), "designs-chart": (2372, 940, 688, 320), "changes-by-row": (2102, 1270, 958, 232),
}


def urbane() -> dict:
    return flow_of(
        nodes(), EDGES, LINKED, LAYOUT,
        name="Manhattan: where to build, and what a tower would take",
        description=(
            "Which neighborhood of Manhattan suits a new tower, by the measures one cares about? And of two towers with the same floor area on one lot, which takes more from the views of a landmark "
            "and from the sky over the streets? The method of the paper Urbane: neighborhoods and then buildings scored by weighted measures, on maps, tables and parallel coordinates that light each other, "
            "and two scenarios that draw the city from the landmark and from the streets, with a tower and without it, and count what changes."
        ),
        task="Rank neighborhoods and buildings by weighted measures, and compare what two towers take from the views and the sky.",
        provenance_id="manhattan-new-towers",
        categories={"city": ["New York"], "topic": ["Building and energy", "Land use"], "complexity": ["Advanced"]},
        packages=[f"{PROPOSALS}@1", f"{OPENSTREETMAP}@1"],
        datasets=[{"datasetId": held, "dirName": f"{held}@1", "origin": "imported", "producerNodeId": None, "consumerNodeIds": [], "installedAt": "2026-12-30T00:00:00Z"} for held in (INDICATORS, STREETS)],
        scenarios=[
            {"id": f"s-{key}", "name": name, "color": color, "description": about, "nodes": [f"{key}-tower", f"{key}-impact", f"{key}-changes"], "set": "set-towers", "context": SHARED, "outcomes": COMPARED}
            for key, name, about, color in SCENARIOS
        ],
        scenarioSets=[{"id": "set-towers", "name": "Two towers of the same floor area"}],
    )


def flow_of(nodes: list[tuple], edges: list[tuple], linked: list[tuple], layout: dict, **about) -> dict:
    """A dataflow of *nodes*, each its id, title, goal, what it is and its size, with *edges* in the order of each node's circles."""
    made_nodes = []
    for node_id, title, goal, made, size in nodes:
        ports = {} if made["type"] == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}
        pinned = {}
        if node_id in layout:
            left, top, wide, high = layout[node_id]
            pinned = {"dashboardPinned": True, "dashboardX": left, "dashboardY": top, "dashboardWidth": wide, "dashboardHeight": high}
        made_nodes.append({"id": node_id, "type": made["type"], "x": 0, "y": 0, **size, "content": made["content"], **ports,
                           "goal": goal, "metadata": made["metadata"], "title": title, **pinned})
    made_edges, circles = [], {}
    for source, target in edges:
        at = circles[target] = circles.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        made_edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    for source, target in linked:
        made_edges.append({"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source, "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"})
    flow = {"nodes": made_nodes, "edges": made_edges, "timestamp": 0, **about}
    places, report = tidy_layout(flow, _template_index())
    assert not report["overlaps"], report
    for node in made_nodes:
        node["x"], node["y"] = places[node["id"]]
    return {"dataflow": flow}


def small() -> dict:
    return flow_of(
        small_nodes(), SMALL_EDGES, [], {},
        name="A city's streets and the sky over them",
        description=(
            "How much sky does each stretch of a city's streets see? The streets are cut where they meet and into pieces of about 125 m, and a camera over the middle "
            "of each looks straight up through the buildings. Example 46 reads what this gives for Manhattan."
        ),
        task="Measure how much sky each stretch of street sees.",
        provenance_id="streets-and-their-sky",
        categories={"city": ["New York"], "topic": ["Mobility and streets"], "complexity": ["Beginner"]},
        packages=[f"{OPENSTREETMAP}@1"], datasets=[],
    )


FLOWS = {"46-manhattan-new-towers.json": urbane, "dataflows/streets-and-their-sky.json": small}


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 46 and the dataflow that makes its streets.")
    parser.add_argument("--out", type=Path, default=EXAMPLES, help="the folder to write to; the shipped examples' own without it")
    out = parser.parse_args().out
    for name, made in FLOWS.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_text(json.dumps(made(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {out / name}")


if __name__ == "__main__":
    main()
