#!/usr/bin/env python3
"""Write example 47, Shadow Accrual Maps on Central Park: how much sun do the
seven towers south of the park take from it?

    python scripts/build_example_shadow_accrual.py [--out <file>]

It is the paper's own study, on Autark's page of the paper, step by step
(issue #1894 maps each):

- Three scenarios change one thing, the towers: without them, as built, and half
  as tall with the floor area they have. Each is a Map Editor's list of edits,
  but for the city as built, and all three are measured by the same node.
- The nodes that load alone know the city: its extract, its box, its clock, the
  study area drawn on it, the towers, and in which months its shade is welcome.
  No other node names a place, a coordinate, a time zone or a zone of UTM
  (``test_shadow_accrual_example.py`` holds that).
- The sun, the shade and the buildings that cast it are the Shade package's
  nodes, their code and widgets read from ``packages/curio.shade@1``.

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

OUT = REPO / "docs" / "examples" / "47-central-park-tower-shadows.json"
NAME = "Central Park: the shade of the seven towers"
EXTRACT = "docs/examples/data/central_park_south.osm.pbf"
#: The ground that is measured, in meters of UTM zone 18N, and the box in degrees that holds it, which *City* loads.
WEST, SOUTH, EAST, NORTH = 585720, 4512720, 587640, 4514920
BOX = [-73.9848, 40.7596, -73.9612, 40.7801]

SHADE, OPENSTREETMAP, PROPOSALS = "curio.shade", "curio.openstreetmap", "curio.building-proposals"
PYTHON, EDITOR, AUTARK, VEGA_LITE, SIMPLE_VIEW, NOTE = (
    "curio.builtin/" + kind for kind in ("python-computation", "edit-features", "autk-grammar", "vis-vega", "vis-simple", "note"))

#: The colors Curio gives new scenarios, in turn (``SCENARIO_COLORS`` in ``backend/app/projects/scenarios.py``).
PALETTE = ["#3567c7", "#e86a3c", "#2f8f4a"]


def template(package: str, name: str) -> dict:
    """A package's node as a new one opens: its type, its content and its widgets."""
    folder = REPO / "packages" / f"{package}@1"
    held = next(one for one in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["templates"] if one["id"] == name)
    return {"type": f"{package}/{name}", "content": (folder / held["source"]).read_text(encoding="utf-8"), "widgets": held["widgets"]}


def packaged(package: str, name: str, *, layers: dict[str, str] | None = None, **values) -> dict:
    """A package's node with *values* picked in its widgets and, of an input that brings several *layers*, the one it reads."""
    node = template(package, name)
    unknown = set(values) - {widget["name"] for widget in node["widgets"]}
    assert not unknown, f"{name} has no widget {sorted(unknown)}"
    content = node["content"]
    for chip, layer in (layers or {}).items():
        assert content.count(f"[!! {chip} !!]") == 1, chip
        content = content.replace(f"[!! {chip} !!]", f"[!! {chip}:{layer} !!]")
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in node["widgets"]]
    return {"type": node["type"], "content": content, "metadata": {"keywords": [], "widgets": widgets}}


def own(kind: str, content: str | dict, widgets: list | None = None) -> dict:
    """A built-in node with *content*, a grammar's document as its text."""
    return {"type": kind, "content": content if isinstance(content, str) else document(content), "metadata": {"keywords": [], **({"widgets": widgets} if widgets else {})}}


#: The widgets that stand for a whole value of a document, written without quotes, so that a range stays a list.
ALONE = ("minutes", "change")


def document(spec: dict) -> str:
    text = json.dumps(spec, indent=2, ensure_ascii=False)
    for name in ALONE:
        text = text.replace(f'"[!! {name} !!]"', f"[!! {name} !!]")
    return text


# ---------------------------------------------------------------------------
# Loading: the only nodes that know the city
# ---------------------------------------------------------------------------

CITY = {"data": [{
    "type": "osm", "pbfFileUrl": EXTRACT, "outputTableName": "city", "queryArea": {"bbox": BOX},
    "autoLoadLayers": {"layers": ["surface", "parks", "water", "roads"]},
}]}

AREA = f"""\
import geopandas as gpd
from shapely.geometry import box

# The ground to measure, 53rd to 79th Street, in the meters of its UTM zone, so that it lies square to its cells.
area = gpd.GeoDataFrame({{"name": ["area"]}}, geometry=[box({WEST}, {SOUTH}, {EAST}, {NORTH})], crs=32618)

# The clock that its hours are counted on. Sun Steps reads it.
area["time_zone"] = "America/New_York"
return area
"""

CITY_LAYERS = """\
import zlib

# Every piece of a building gets a height. One that the source has none for takes the mean of the other buildings, each
# by its tallest piece, moved up or down from building to building by at most a quarter of it, or by one standard
# deviation where that is less.
buildings = input_0.copy()
known = buildings["height"] > buildings["min_height"]
tallest = buildings[known].groupby("building_id")["height"].max()
mean, most = tallest.mean(), min(tallest.mean() / 4, tallest.std(ddof=0))
draw = buildings["building_id"].map(lambda building: zlib.crc32(str(building).encode()) / 2**32)
estimate = (mean + most * (2 * draw - 1)).round(1)

# One whose base stands higher than that is as thick as it.
top = estimate.where(estimate > buildings["min_height"], buildings["min_height"] + estimate)
buildings["height"] = buildings["height"].where(known, top)
buildings["height_from"] = buildings["height_from"].where(known, "estimated")

# So that a map raises them to their heights.
buildings.metadata = {"layerType": "buildings"}
return buildings
"""

WEIGHTS = """\
import pandas as pd

# How welcome shade is in each month, from -1, not at all, to 1.
weights = [!! weights !!]
if len(weights) != 12:
    raise ValueError(f"Give twelve weights, one for each month: there are {len(weights)}.")
return pd.DataFrame({"month": range(1, 13), "weight": weights}).clip({"month": 1, "weight": -1}, {"month": 12, "weight": 1})
"""
WEIGHTS_WIDGET = [{"name": "weights", "type": "number-list", "label": "Weight of each month, January to December", "default": [-1, -1, -0.5, 0, 0.5, 1, 1, 1, 0.5, 0, -0.5, -1]}]

#: The study area, the park south of 79th Street, as a person draws it on the map. The page draws a shape's numbers as those of its
#: layer, so each is in the system that the Map Editor would write it in: this one in the area's meters, since a layer that the node
#: makes takes the system of its input, and the towers' outlines in the degrees of the buildings.
STUDY_AREA = "Central Park south of 79th Street"
PARK_OUTLINE: list = [[587426, 4514510], [586935, 4513598], [586894, 4513528], [586708, 4513185], [586676, 4513202], [586662, 4513203], [586654, 4513196], [586629, 4513149], [586622, 4513147], [586616, 4513148], [585984, 4513491], [585981, 4513527], [585965, 4513553], [585977, 4513570], [586055, 4513723], [586691, 4514902], [587426, 4514510]]

#: The seven towers, by the id of their building, and each drawn again half as tall, on the ground its floor area then takes.
#: The tallest is marked, so that *Tower* builds its blocks.
TOWERS: list[dict] = [
    {"building_id": "relation/14745244", "name": "Central Park Tower", "height": 236.0,
     "outline": [[-73.9809106, 40.766122], [-73.9812826, 40.7662784], [-73.981216, 40.7663706], [-73.9813302, 40.7664184], [-73.981122, 40.7667049], [-73.9806346, 40.7664997], [-73.9806697, 40.7664513], [-73.9806015, 40.7664228], [-73.9807298, 40.7662438], [-73.9808004, 40.7662732], [-73.9809106, 40.766122]]},
    {"building_id": "way/261504064", "name": "111 West 57th Street", "height": 217.5,
     "outline": [[-73.9776669, 40.7648582], [-73.977518, 40.7650632], [-73.9773214, 40.7649813], [-73.9775744, 40.7646304], [-73.9777298, 40.7646948], [-73.9776233, 40.7648407], [-73.9776669, 40.7648582]]},
    {"building_id": "relation/15578644", "name": "432 Park Avenue", "height": 212.8,
     "outline": [[-73.9721792, 40.7616025], [-73.9719274, 40.7619561], [-73.9715212, 40.7617867], [-73.9717731, 40.7614358], [-73.9721792, 40.7616025]]},
    {"building_id": "way/261504062", "name": "53 West 53", "height": 160.0,
     "outline": [[-73.9786862, 40.7615855], [-73.9783921, 40.7619919], [-73.9783085, 40.7619578], [-73.9781089, 40.7622254], [-73.9776214, 40.7620256], [-73.9777776, 40.7618099], [-73.9778906, 40.7618568], [-73.9779305, 40.7618022], [-73.9778187, 40.7617553], [-73.9781092, 40.7613507], [-73.9786862, 40.7615855]]},
    {"building_id": "way/260283692", "name": "One57", "height": 153.0,
     "outline": [[-73.9786775, 40.7654005], [-73.9788433, 40.765174], [-73.9794284, 40.7654188], [-73.9790738, 40.7659093], [-73.9788077, 40.7657944], [-73.9789954, 40.7655339], [-73.9786775, 40.7654005]]},
    {"building_id": "way/636639123", "name": "220 Central Park South", "height": 145.0,
     "outline": [[-73.9805185, 40.7668887], [-73.9805911, 40.7667894], [-73.9806347, 40.7668069], [-73.9806565, 40.7667764], [-73.9810321, 40.7669329], [-73.9808698, 40.7671576], [-73.9805025, 40.7670048], [-73.9803367, 40.7672321], [-73.9801177, 40.7671401], [-73.9802436, 40.7669683], [-73.9804119, 40.7670391], [-73.9804991, 40.7669192], [-73.9805391, 40.7669357], [-73.9805609, 40.7669062], [-73.9805185, 40.7668887]]},
    {"building_id": "way/265345788", "name": "520 Park Avenue", "height": 118.8,
     "outline": [[-73.9702522, 40.7639455], [-73.9700017, 40.7642892], [-73.9697344, 40.7641778], [-73.969985, 40.7638341], [-73.9702522, 40.7639455]]},
]

HEADER = """\
# Map Editor writes this code from its edit list: each edit, in the
# order it was made, on the features whose key is one of its ids. It is
# written again when the list changes.
"""


def written(value) -> str:
    """*value* as the Map Editor writes it: Python, its texts in double quotes."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(key)}: {written(held)}" for key, held in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(written, value)) + "]"
    return json.dumps(value, ensure_ascii=False) if isinstance(value, str) else repr(value)


def edits(made: list[dict], tail: str) -> str:
    lines = "".join(f"    {written(edit)},\n" for edit in made)
    return f"{HEADER}return curio_edit_features(input_0, [\n{lines}], {tail})\n"


def study_area() -> str:
    drawn = {"op": "add", "id": 1, "layer": "study_area", "geometry": {"type": "Polygon", "coordinates": [PARK_OUTLINE]}, "values": {"name": STUDY_AREA}}
    layers = [{"name": "study_area", "geometry": "Polygon", "properties": [{"name": "name", "type": "text"}]}]
    return edits([drawn], f'key="name", new_layers={json.dumps(layers)}, crs="EPSG:32618"')


def proposal(*, again: bool) -> str:
    """The towers taken out and, with *again*, drawn again half as tall."""
    made = [{"op": "remove", "ids": [tower["building_id"] for tower in TOWERS], "label": "The seven towers"}]
    if again:
        for number, tower in enumerate(TOWERS):
            values = {"name": f"{tower['name']}, half as tall", "height": tower["height"], "min_height": None, **({"design": 1} if number == 0 else {})}
            made.append({"op": "add", "id": f"drawn/{number + 1}", "geometry": {"type": "Polygon", "coordinates": [tower["outline"]]}, "values": values, "label": values["name"]})
    return edits(made, 'key="building_id", crs="EPSG:4326"')


# ---------------------------------------------------------------------------
# Computing
# ---------------------------------------------------------------------------

ON_THE_AREA = """\
# The buildings that stand on the area, each with all its pieces. The others still cast shade on it.
buildings, area = input_0, input_1
reaches = buildings.intersects(area.to_crs(buildings.crs).union_all())
return buildings[buildings["building_id"].isin(buildings.loc[reaches, "building_id"])]
"""

TO_SHOW = """\
import numpy as np
import rasterio

# What a map colors: the measure chosen, with nothing on the ground where it is under the least minutes.
shade, buildings = [!! input_0:shade !!], input_1
bands = {"Gross": "shade_minutes", "Continuous": "longest_shade_minutes"}
band = bands.get([!! measure !!])
minutes = shade.read(shade.descriptions.index(band) + 1)
minutes[np.abs(minutes) < [!! least !!]] = np.nan

path = curio_output_file("shade-to-show.tif")
with rasterio.open(path, "w", **{**shade.profile, "count": 1}) as raster:
    raster.write(minutes, 1)
    raster.set_band_description(1, "minutes")
shown = {"ground": rasterio.open(path)}

# Walls and roofs by the same measure, so that one legend holds for both. The new table says again that it holds buildings.
if buildings is not None:
    shown["buildings"] = buildings.assign(minutes=buildings[band])
    shown["buildings"].metadata = {"layerType": "buildings"}
return shown
"""


def to_show(least: int) -> list:
    return [{"name": "measure", "type": "choice", "label": "Shade to show", "default": "Gross", "options": {"choices": ["Gross", "Continuous"], "display": "radio"}},
            {"name": "least", "type": "number", "label": "Hide ground with less than", "default": least, "options": {"min": 0, "max": 1440, "step": 5, "units": "min a day"}}]


AREA_SHADE = """\
import geopandas as gpd
import numpy as np
from rasterio.features import geometry_mask

# The shade on each study area in each scenario, and on the rest of the ground measured. Open ground alone counts, and
# the hours the sun is up. Shapes with one name are one area.
areas = [!! input_0:study_area !!].fillna({"name": "Another area"}).dissolve("name", as_index=False, sort=False)
scenarios, names = (input_1, input_2, input_3), [!! names !!]
if len(names) != len(scenarios):
    raise ValueError(f"Name each scenario, in the order of the circles: there are {len(scenarios)}, and {len(names)} names.")

rows = []
for number, (name, shade) in enumerate(zip(names, scenarios), start=1):
    share, minutes = (shade.read(shade.descriptions.index(band) + 1).astype(float) for band in ("shade_share", "shade_minutes"))
    hectares = abs(shade.transform.a * shade.transform.e) / 10_000
    places = areas.to_crs(shade.crs)
    within = {place: ~geometry_mask([shape], share.shape, shade.transform) for place, shape in zip(places["name"], places.geometry)}
    within["The rest of the ground"] = ~np.any(list(within.values()), axis=0)
    for (place, cells), shape in zip(within.items(), [*areas.geometry, None]):
        cells = cells & ~np.isnan(share)
        if not cells.any() and shape is not None:
            raise ValueError(f"{place} holds none of the open ground that was measured. Draw it on the ground the map colors.")
        if not cells.any():
            continue
        rows.append({
            "area": place, "number": number, "scenario": name, "open_ground_ha": cells.sum() * hectares, "shade_ha": share[cells].sum() * hectares,
            "mean_minutes": minutes[cells].mean(), "most_minutes": minutes[cells].max(), "geometry": shape,
        })
return {"scenarios": gpd.GeoDataFrame(rows, crs=areas.crs).round({"open_ground_ha": 1, "shade_ha": 1, "mean_minutes": 1, "most_minutes": 0})}
"""
NAMES_WIDGET = [{"name": "names", "type": "text-list", "label": "The scenarios, in the order of the circles", "default": ["Without the towers", "As built", "Half as tall"]}]

CHANGE = """\
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask

# What changes from one scenario to another, cell by cell, and in all on each study area.
areas, scenarios = [!! input_0:scenarios !!], (input_1, input_2, input_3)
first, second = [!! before !!], [!! after !!]
before, after = scenarios[first - 1], scenarios[second - 1]
if (before.shape, before.transform, before.crs) != (after.shape, after.transform, after.crs):
    raise ValueError("The two scenarios are measured on different cells. Give both the same area and spacing.")
if before.tags().get("sun_tolerance") != after.tags().get("sun_tolerance"):
    raise ValueError("The two scenarios take different directions of the sun as one. Give both the same Sun directions as one within.")

path = curio_output_file(f"change-in-shade-{first}-{second}.tif")
change = {}
with rasterio.open(path, "w", **before.profile) as raster:
    for number, band in enumerate(before.descriptions, start=1):
        change[band] = after.read(after.descriptions.index(band) + 1) - before.read(number)
        raster.write(change[band], number)
        raster.set_band_description(number, band)

# The totals: hectares count a cell by the share of the hours that it gains or loses.
share, minutes = (change[band].astype(float) for band in ("shade_share", "shade_minutes"))
hectares = abs(before.transform.a * before.transform.e) / 10_000
names = areas.drop_duplicates("number").set_index("number")["scenario"]
places = areas[areas["number"] == first]
drawn = places[places.geometry.notna()].to_crs(before.crs)
masks = {place: ~geometry_mask([shape], share.shape, before.transform) for place, shape in zip(drawn["area"], drawn.geometry)}
rows = []
for place in places["area"]:
    cells = masks.get(place, ~np.any(list(masks.values()), axis=0)) & ~np.isnan(minutes)
    gained, more = share[cells], pd.Series(minutes[cells])
    rows.append({
        "area": place, "from": names[first], "to": names[second],
        "added_ha": gained[gained > 0].sum() * hectares, "removed_ha": np.abs(gained[gained < 0]).sum() * hectares, "in_all_ha": gained.sum() * hectares,
        "past_30_minutes_ha": (more > 30).sum() * hectares, "past_60_minutes_ha": (more > 60).sum() * hectares,
        "mean_minutes": more.mean(), "most_minutes": more.max(),
    })
return {"changes": pd.DataFrame(rows).round(1), "shade": rasterio.open(path)}
"""
CHANGE_WIDGETS = [
    {"name": "before", "type": "number", "label": "From scenario", "default": 1, "options": {"min": 1, "max": 3, "step": 1}},
    {"name": "after", "type": "number", "label": "To scenario", "default": 2, "options": {"min": 1, "max": 3, "step": 1}},
]

MONTHS = """\
import calendar

import numpy as np
import pandas as pd

# The hectares in shade in each month, each cell counted by the share of the hours it is in shade, and the same times the
# weight of the month.
shade, weights = input_0, input_1.set_index("month")["weight"]
hectares = abs(shade.transform.a * shade.transform.e) / 10_000
rows = []
for number, band in enumerate(shade.descriptions, start=1):
    month = int(band.rsplit("_", 1)[1])
    rows.append({"month": month, "name": calendar.month_abbr[month], "shade_ha": float(np.nansum(shade.read(number)) * hectares), "weight": float(weights[month])})
table = pd.DataFrame(rows).sort_values("month")
return table.assign(weighted_ha=table["shade_ha"] * table["weight"]).round({"shade_ha": 2, "weighted_ha": 2})
"""

SCORE = """\
import rasterio

# The score of each spot: its share of shade in each month times the weight of the month, added up.
shade, weights = input_0, input_1.set_index("month")["weight"]
score = sum(shade.read(number) * weights[int(band.rsplit("_", 1)[1])] for number, band in enumerate(shade.descriptions, start=1))

path = curio_output_file("score-by-weight.tif")
with rasterio.open(path, "w", **{**shade.profile, "count": 1}) as raster:
    raster.write(score.astype("float32"), 1)
    raster.set_band_description(1, "score")
return rasterio.open(path)
"""

# ---------------------------------------------------------------------------
# The maps. Each loads the area first, as its ground, since Autark cuts every
# later layer to the first one's outline.
# ---------------------------------------------------------------------------

#: A shade map's ground is see-through where there is none, so the park, the water and the streets show there.
CLEAR = {"mode": "far-zero", "opacityMin": 0, "opacityMax": 0.95, "gamma": 0.6}
STANDS, OUTLINE, CLEARED, LIT = "#dfe3e8", "#304689", "#943b09", "#111827"
WHEN_SET = "When: see Days and hours"


def ground(city: int = 1) -> list:
    """The area, and the city's water, parks and roads on it."""
    return [
        {"dataRef": "[!! input_0 !!]", "layerType": "surface", "color": "#f4f3ef", "title": "Ground"},
        {"dataRef": f"[!! input_{city}:city_parks !!]", "color": "#cfe3c4", "title": "Parks"},
        {"dataRef": f"[!! input_{city}:city_water !!]", "color": "#bcd6e6", "title": "Water"},
        {"dataRef": f"[!! input_{city}:city_roads !!]", "color": "#ffffff", "title": "Streets"},
    ]


def drawn_area(circle: int, **more) -> dict:
    """The study area, under what is measured, so that it changes none of its colors."""
    return {"dataRef": f"[!! input_{circle}:study_area !!]", "layerType": "polygons", "color": OUTLINE, "opacity": 0.25, "stroke": OUTLINE, "title": "Study area", **more}


def on_map(layers: list, **more) -> dict:
    return {"map": {"basemap": {"source": "osmLight"}, "highlightColor": LIT, **more, "layerRefs": layers}}


#: One view for all the maps, which stand side by side. A map lifts its camera by its tallest building before it tilts, which leaves
#: the city small on its canvas, so this says how near it opens.
CAMERA = {"pitch": 45, "zoom": 15}
ORANGES = {"colorMapInterpolator": "interpolateOranges", "colorMapRange": "[!! minutes !!]"}
SHADE_MAP = on_map([
    *ground(), drawn_area(3, isPick=True, selectFields=["id"]),
    {"dataRef": "[!! input_2:ground !!]", "getFnv": "minutes", **ORANGES, "transferFunction": CLEAR, "legend": True, "title": f"Minutes in shade a day. {WHEN_SET}"},
    {"dataRef": "[!! input_2:buildings !!]", "layerType": "buildings", "getFnv": "minutes", **ORANGES, "title": "Walls and roofs, by the same minutes"},
], camera=CAMERA)
RANGE_WIDGET = [{"name": "minutes", "type": "range", "label": "Colors run from, to (minutes)", "default": [0, 480]}]

CASTERS_MAP = on_map([
    *ground(), drawn_area(3),
    {"dataRef": "casters", "layerType": "buildings", "getFnv": "shade_minutes", "colorMapInterpolator": "interpolateBlues", "legend": True,
     "isPick": True, "selectFields": ["building_id"], "title": f"Minutes of shade a day on the study area. {WHEN_SET}"},
], camera=CAMERA)

CHANGE_MAP = on_map([
    *ground(), drawn_area(3),
    {"dataRef": "[!! input_2:ground !!]", "getFnv": "minutes", "colorMapInterpolator": "interpolateRdBu", "colorMapReverse": True, "colorMapCenter": 0, "colorMapRange": "[!! change !!]",
     "transferFunction": CLEAR, "legend": True, "title": f"Minutes in shade a day, added or removed. {WHEN_SET}"},
], camera=CAMERA)
CHANGE_RANGE = [{"name": "change", "type": "range", "label": "Colors run from, to (minutes)", "default": [-90, 90]}]

SCORE_MAP = on_map([
    *ground(), drawn_area(3),
    {"dataRef": "[!! input_2 !!]", "getFnv": "score", "colorMapInterpolator": "interpolateRdBu", "colorMapCenter": 0, "legend": True,
     "title": "Score over the year: blue where shade is welcome"},
], camera=CAMERA)

PROPOSED = on_map([
    *ground(),
    {"dataRef": "[!! input_2 !!]", "layerType": "polygons", "color": CLEARED, "stroke": False, "title": "Cleared sites"},
    {"dataRef": "[!! input_3 !!]", "layerType": "buildings", "color": STANDS, "isPick": True, "selectFields": ["building_id"], "title": "Buildings"},
], camera=CAMERA)

# ---------------------------------------------------------------------------
# The charts
# ---------------------------------------------------------------------------

VEGA = "https://vega.github.io/schema/vega-lite/v6.json"
SHADED, SUNNY = "#c2410c", "#1d4ed8"
TOP_BUILDINGS = {
    "$schema": VEGA,
    "title": {"text": "Who shades the study area most", "anchor": "start", "fontSize": 13},
    "transform": [{"filter": "datum.rank <= 8"}, {"calculate": "datum.name || 'Building ' + datum.building_id", "as": "building"}],
    "encoding": {"y": {"field": "building", "type": "nominal", "sort": {"field": "rank", "op": "min"}, "title": None, "axis": {"labelLimit": 170, "ticks": False, "domain": False}}},
    "layer": [
        {
            "params": [{"name": "pick", "select": {"type": "point", "fields": ["building_id"]}}],
            "mark": {"type": "bar", "cursor": "pointer"},
            "encoding": {
                "x": {"field": "shade_minutes", "type": "quantitative", "title": "Minutes of its shade a day, on average over the open ground"},
                "color": {"field": "shade_minutes", "type": "quantitative", "legend": None, "scale": {"scheme": "blues", "domainMin": 0}},
                "stroke": {"condition": [{"param": "pick", "empty": False, "value": LIT}, {"test": "datum.interacted === '1'", "value": LIT}], "value": None},
                "strokeWidth": {"value": 2},
                "tooltip": [{"field": "building", "title": "Building"}, {"field": "shade_minutes", "type": "quantitative", "title": "Minutes of shade a day", "format": ".1f"},
                            {"field": "share", "type": "quantitative", "title": "Of all the shade there", "format": ".0%"},
                            {"field": "shade_area", "type": "quantitative", "title": "Ground in its shade, on average (m²)", "format": ",.0f"}],
            },
        },
        {
            "mark": {"type": "text", "align": "left", "dx": 4, "fontSize": 11, "color": "#4b5563"},
            "encoding": {"x": {"field": "shade_minutes", "type": "quantitative"}, "text": {"field": "shade_minutes", "type": "quantitative", "format": ".1f"}},
        },
    ],
    "config": {"view": {"stroke": None}},
}
MONTH_AXIS = {"field": "name", "type": "ordinal", "sort": {"field": "month", "op": "min"}, "title": None, "axis": {"labelAngle": 0}}
SHADE_BY_MONTH = {
    "$schema": VEGA,
    "title": {"text": "Shade on the study area, month by month", "anchor": "start", "fontSize": 13},
    "mark": {"type": "bar", "color": SHADED},
    "encoding": {
        "x": MONTH_AXIS,
        "y": {"field": "shade_ha", "type": "quantitative", "title": "Hectares in shade, on average"},
        "tooltip": [{"field": "name", "title": "Month"}, {"field": "shade_ha", "type": "quantitative", "title": "Hectares in shade", "format": ".1f"}],
    },
}
WEIGHTED = {
    "$schema": VEGA,
    "title": {"text": "The same shade, by how welcome it is", "anchor": "start", "fontSize": 13},
    "mark": "bar",
    "encoding": {
        "x": MONTH_AXIS,
        "y": {"field": "weighted_ha", "type": "quantitative", "title": "Hectares in shade times the month's weight"},
        "color": {"condition": {"test": "datum.weighted_ha < 0", "value": SHADED}, "value": SUNNY},
        "tooltip": [{"field": "name", "title": "Month"}, {"field": "weight", "type": "quantitative", "title": "Weight"},
                    {"field": "weighted_ha", "type": "quantitative", "title": "Hectares times weight", "format": ".1f"}],
    },
}

# ---------------------------------------------------------------------------
# The dataflow
# ---------------------------------------------------------------------------

QUESTION = """\
**How much sun do the seven towers built south of Central Park take from it, which buildings shade it the most, and would shorter towers of the same floor area take less?**

Three scenarios answer it, from the same city, days and hours: the city **without the towers**, **as built**, and with towers **half as tall** that hold the same floor area.

- **Days and hours** sets when. It opens on November and December, from 8 AM to 4 PM.
- **Shade to show** switches between the mean shade of a day and the longest without a break.
- **Change in shade** compares two scenarios, by their number.
- **Study area** and **Proposal** are Map Editors: draw another area, or change the buildings, on the map each is linked to.
"""

CALENDAR = {"period": "From the first day", "first_day": "2026-11-01", "days": 61, "start": "08:00", "length": 8}
YEAR = {"period": "Whole year", "first_day": "2026-01-01", "start": "08:00", "length": 8}
GROUND = {"measures": ["shade_minutes", "longest_shade_minutes", "shade_share"]}
VIEW, WIDE = {"width": 760, "height": 640}, {"width": 620, "height": 360}


def nodes() -> list[tuple]:
    """Each node's id, title and goal, what it is, and its size on the canvas where it is not the default."""
    def shade_of(scenario: str) -> dict:
        return packaged(SHADE, "measure-shade", **GROUND)

    return [
        ("the-question", "The shade of the seven towers", "Say what the dataflow asks and how to use it.", own(NOTE, QUESTION), {"width": 560, "height": 420}),
        ("the-area", "Area", "Name the ground to measure and the clock its hours are counted on.", own(PYTHON, AREA), {}),
        ("city-ground", "City", "Load the parks, the water and the streets, for the maps.", own(AUTARK, CITY), {}),
        ("city-buildings", "Buildings", "Load the buildings, those around the area too, each with one id.", packaged(OPENSTREETMAP, "openstreetmap-buildings", extract=EXTRACT), {}),
        ("city-layers", "City layers", "Give every piece of a building a height.", own(PYTHON, CITY_LAYERS), {}),
        ("study-area", "Study area", "Draw the area to study on the map of the shade.", own(EDITOR, study_area()), {"width": 640, "height": 560}),
        ("month-weights", "Month weights", "Say in which months shade is welcome.", own(PYTHON, WEIGHTS, WEIGHTS_WIDGET), {}),

        ("days-and-hours", "Days and hours", "List where the sun stands over the area, step by step.", packaged(SHADE, "sun-steps", **CALENDAR), {"height": 520}),
        ("twelve-months", "Twelve months", "List where the sun stands on every day of the year, at the same hours.", packaged(SHADE, "sun-steps", **YEAR), {"height": 520}),

        ("without-proposal", "Proposal", "Remove the seven towers.", own(EDITOR, proposal(again=False)), {"width": 640, "height": 560}),
        ("without-city", "Proposed city", "Draw the city to edit it.", own(AUTARK, PROPOSED), VIEW),
        ("without-shade", "Shade in the period", "Measure how long the open ground is in shade.", shade_of("without"), {}),
        ("built-shade", "Shade in the period", "Measure how long the open ground is in shade.", shade_of("built"), {}),
        ("half-proposal", "Proposal", "Remove the seven towers. Draw each again, half as tall with the floor area it has.", own(EDITOR, proposal(again=True)), {"width": 640, "height": 560}),
        ("half-city", "Proposed city", "Draw the city to edit it.", own(AUTARK, PROPOSED), VIEW),
        ("half-tower", "Tower", "Stand the tallest one's blocks on its outline.", packaged(PROPOSALS, "stack-blocks", heights=[TOWERS[0]["height"]] if TOWERS else [40]), {}),
        ("half-shade", "Shade in the period", "Measure how long the open ground is in shade.", shade_of("half"), {}),

        ("buildings-on-the-area", "Buildings on the area", "Keep the buildings that stand on the area, each whole.", own(PYTHON, ON_THE_AREA), {}),
        ("shade-on-buildings", "Shade on the buildings", "Measure how long the walls and the roof of each building are in shade.",
         packaged(SHADE, "measure-shade", measure_on="surfaces", spacing=8, measures=["shade_minutes", "longest_shade_minutes"]), {}),
        ("what-to-show", "Shade to show", "Pick the measure the map colors, and hide ground with little of it.", own(PYTHON, TO_SHOW, to_show(0)), {}),
        ("shade-map", "Shade", "Draw the shade on the ground and on the buildings, on one scale.", own(AUTARK, SHADE_MAP, RANGE_WIDGET), VIEW),

        ("study-area-shade", "Study area shade", "Add up the shade on each study area in each scenario.", own(PYTHON, AREA_SHADE, NAMES_WIDGET), {}),
        ("change-in-shade", "Change in shade", "Take one scenario's shade from another's, cell by cell and in all.", own(PYTHON, CHANGE, CHANGE_WIDGETS), {}),
        ("what-changed", "Shade to show", "Pick the measure the map colors, and hide ground where it changes little.", own(PYTHON, TO_SHOW, to_show(30)), {}),
        ("change-map", "Shade added and removed", "Draw the shade that one scenario adds to another, or takes from it.", own(AUTARK, CHANGE_MAP, CHANGE_RANGE), VIEW),
        ("totals-table", "Totals", "Show the shade on each study area, and what changes there.", own(SIMPLE_VIEW, ""), WIDE),

        ("who-casts-it", "Who casts it", "Find the buildings that shade the study area, and how much each.",
         packaged(SHADE, "shade-casters", layers={"input_2": "study_area"}), {}),
        ("casters-map", "Who shades the area", "Draw each building by how much it shades the study area.", own(AUTARK, CASTERS_MAP), VIEW),
        ("top-buildings", "Top buildings", "Rank the buildings that shade the study area most.", own(VEGA_LITE, TOP_BUILDINGS), WIDE),

        ("shade-each-month", "Shade each month", "Measure the share of each month's hours that the study area is in shade.",
         packaged(SHADE, "measure-shade", layers={"input_2": "study_area"}, by="month", measures=["shade_share"]), {}),
        ("month-by-month", "Month by month", "Add up the shade of each month, and weigh it.", own(PYTHON, MONTHS), {}),
        ("shade-by-month", "Shade by month", "Show the hectares in shade in each month.", own(VEGA_LITE, SHADE_BY_MONTH), WIDE),
        ("weighted-shade", "Weighted shade", "Show the same times the weight of the month.", own(VEGA_LITE, WEIGHTED), WIDE),
        ("score-by-weight", "Score", "Add up each spot's shade over the year by the weights.", own(PYTHON, SCORE), {}),
        ("score-map", "Score of each spot", "Draw where shade is welcome over the year and where it is not.", own(AUTARK, SCORE_MAP), VIEW),
    ]


SUN_AND_PLACE = ("days-and-hours", "the-area")
#: From, to, in the order of each node's circles from the top.
EDGES = [
    ("city-buildings", "city-layers"), ("the-area", "study-area"), ("the-area", "days-and-hours"), ("the-area", "twelve-months"),
    ("city-layers", "without-proposal"), ("city-layers", "half-proposal"), ("half-proposal", "half-tower"),
    *((source, "without-city") for source in ("the-area", "city-ground", "city-layers", "without-proposal")),
    *((source, "half-city") for source in ("the-area", "city-ground", "city-layers", "half-proposal")),
    *((source, "without-shade") for source in ("without-proposal", *SUN_AND_PLACE)),
    *((source, "built-shade") for source in ("city-layers", *SUN_AND_PLACE)),
    *((source, "half-shade") for source in ("half-tower", *SUN_AND_PLACE)),
    ("city-layers", "buildings-on-the-area"), ("the-area", "buildings-on-the-area"),
    *((source, "shade-on-buildings") for source in ("city-layers", "days-and-hours", "buildings-on-the-area")),
    ("built-shade", "what-to-show"), ("shade-on-buildings", "what-to-show"),
    *((source, "shade-map") for source in ("the-area", "city-ground", "what-to-show", "study-area")),
    *((source, "study-area-shade") for source in ("study-area", "without-shade", "built-shade", "half-shade")),
    *((source, "change-in-shade") for source in ("study-area-shade", "without-shade", "built-shade", "half-shade")),
    ("change-in-shade", "what-changed"),
    *((source, "change-map") for source in ("the-area", "city-ground", "what-changed", "study-area")),
    ("study-area-shade", "totals-table"), ("change-in-shade", "totals-table"),
    *((source, "who-casts-it") for source in ("city-layers", "days-and-hours", "study-area")),
    *((source, "casters-map") for source in ("the-area", "city-ground", "who-casts-it", "study-area")),
    ("who-casts-it", "top-buildings"),
    *((source, "shade-each-month") for source in ("city-layers", "twelve-months", "study-area")),
    *((source, node) for node in ("month-by-month", "score-by-weight") for source in ("shade-each-month", "month-weights")),
    ("month-by-month", "shade-by-month"), ("month-by-month", "weighted-shade"),
    *((source, "score-map") for source in ("the-area", "city-ground", "score-by-weight", "study-area")),
]
#: Each Map Editor with the map it edits on, and the chart that lights its buildings on the map.
LINKED = [("study-area", "shade-map"), ("without-proposal", "without-city"), ("half-proposal", "half-city"), ("top-buildings", "casters-map")]

SHARED = ["city-buildings", "city-layers", "the-area", "days-and-hours"]
COMPARED = ["study-area-shade", "change-in-shade", "what-changed", "change-map", "totals-table"]
SCENARIOS = [
    ("without", "Without the seven towers", "The city with the seven towers taken out.", ["without-proposal", "without-city", "without-shade"], [*SHARED, "city-ground"], COMPARED),
    ("built", "As built", "The city as it stands, with the shade on its walls and roofs too, on a map.",
     ["built-shade", "buildings-on-the-area", "shade-on-buildings", "what-to-show", "shade-map"], [*SHARED, "city-ground", "study-area"], COMPARED),
    ("half", "Half as tall", "The seven towers half as tall, each on the ground its floor area then takes.",
     ["half-proposal", "half-city", "half-tower", "half-shade"], [*SHARED, "city-ground"], COMPARED),
]
#: The dashboard: where each pinned node stands, x, y, width and height. The page fits them all into the window, so they lie twice as
#: wide as high, as a window is, and none is larger than what it holds needs: the smaller they are together, the larger is their text.
#: From the left: the city as built, what the towers add, who casts the shade, and the year by its months. The page draws a frame
#: around the two tiles of "As built", 18 wide and 46 above them. The two maps of the proposed cities stay on the canvas: each draws a
#: whole city, 22 MB together, of the 25 MB that a page may carry.
LAYOUT = {
    "the-question": (0, 0, 480, 360), "days-and-hours": (490, 0, 300, 360), "totals-table": (830, 0, 1290, 360),
    "what-to-show": (18, 420, 754, 170), "shade-map": (18, 600, 754, 672),
    "change-in-shade": (830, 370, 315, 190), "what-changed": (1155, 370, 315, 190), "change-map": (830, 570, 640, 720),
    "casters-map": (1480, 370, 640, 600), "top-buildings": (1480, 980, 640, 310),
    "month-weights": (2130, 0, 560, 150), "shade-by-month": (2130, 160, 560, 330), "weighted-shade": (2130, 500, 560, 330), "score-map": (2130, 840, 560, 450),
}


def build() -> dict:
    made_nodes = []
    for node_id, title, goal, made, size in nodes():
        ports = {} if made["type"] == NOTE else {"out": "DEFAULT", "in": "DEFAULT"}
        pinned = {}
        if node_id in LAYOUT:
            left, top, wide, high = LAYOUT[node_id]
            pinned = {"dashboardPinned": True, "dashboardX": left, "dashboardY": top, "dashboardWidth": wide, "dashboardHeight": high}
        made_nodes.append({"id": node_id, "type": made["type"], "x": 0, "y": 0, **size, "content": made["content"], **ports,
                           "goal": goal, "metadata": made["metadata"], "title": title, **pinned})
    edges, circles = [], {}
    for source, target in EDGES:
        at = circles[target] = circles.get(target, -1) + 1
        circle = f"in_{at}" if at else "in"
        edges.append({"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "sourceHandle": "out", "target": target, "targetHandle": circle})
    for source, target in LINKED:
        edges.append({"id": f"reactflow__edge-{source}in/out-{target}in/out", "type": "Interaction", "source": source, "sourceHandle": "in/out", "target": target, "targetHandle": "in/out"})
    flow = {"dataflow": {
        "categories": {"city": ["New York"], "topic": ["Heat and climate", "Building and energy"], "complexity": ["Advanced"]},
        "nodes": made_nodes,
        "edges": edges,
        "name": NAME,
        "description": (
            "How much sun do the seven towers built south of Central Park take from it, which buildings shade it the most, and would shorter towers of the same floor "
            "area take less? The study of Shadow Accrual Maps, with the nodes of the Shade package: three scenarios measure how long the open ground is in shade in "
            "November and December, without the towers, as built, and half as tall with the floor area they have. Maps show the shade on the ground and on the buildings, what the "
            "towers add, and who shades the park. Charts and a map weigh the shade of each month by how welcome it is."
        ),
        "task": "Measure the shade that proposed towers add to a park, and compare it with shorter towers of the same floor area.",
        "timestamp": 0,
        "provenance_id": "central-park-tower-shadows",
        "packages": [f"{PROPOSALS}@1", f"{OPENSTREETMAP}@1", f"{SHADE}@1"],
        "datasets": [],
        "scenarios": [
            {"id": f"s-{key}", "name": name, "color": color, "description": about, "nodes": held, "set": "set-towers",
             "context": [node["id"] for node in made_nodes if node["id"] in context], "outcomes": outcomes}
            for (key, name, about, held, context, outcomes), color in zip(SCENARIOS, PALETTE)
        ],
        "scenarioSets": [{"id": "set-towers", "name": "The seven towers"}],
    }}
    places, report = tidy_layout(flow["dataflow"], _template_index())
    assert not report["overlaps"], report
    for node in made_nodes:
        node["x"], node["y"] = places[node["id"]]
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description="Write example 47.")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write; the shipped file without it")
    out = parser.parse_args().out
    out.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
