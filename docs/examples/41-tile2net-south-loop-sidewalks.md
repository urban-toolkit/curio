# Example: How good is a sidewalk map drawn from an aerial photo?

Tile2Net, by VIDA-NYU, finds the sidewalks in an aerial photo and draws the pedestrian network from
them. How good is that network? Here a person picks blocks of Chicago's South Loop on Cook County's
photo of 2025, which the maps stream from the county's service. The **Extract Sidewalks** node runs
Tile2Net on those blocks, and four analyses say what its network is worth: how long it is and in how
many parts, what OpenStreetMap has that it missed and the reverse, where Project Sidewalk's volunteers
labeled its lines, and whether one can walk it. The block picker, the comparison with OpenStreetMap,
the network and the walk's two places are pinned to the dataflow's dashboard.

Paper: Maryam Hosseini, Andres Sevtsuk, Fabio Miranda, Roberto M. Cesar Jr., Claudio T. Silva. [Mapping the walk: A scalable computer vision approach for generating sidewalk network datasets from aerial imagery](https://doi.org/10.1016/j.compenvurbsys.2023.101950). Computers, Environment and Urban Systems, 2023.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

Tile2Net itself runs on the server, on its GPU when there is one. The model's weights, 578 MB, download
when Curio starts with `--with-examples`, or at the first run. The 256 tiles of the photo that the blocks
of this example hold come with Curio. The tiles of other blocks are downloaded from the county's service,
which sends as many in half a minute on a good day and in ten minutes or more on a slow one. With the
weights there, the example's blocks take the model about three minutes on a CPU and far less on a GPU:
on dev.urbantk.org's, the whole dataflow takes under half a minute.

## Pipeline overview

```mermaid
flowchart LR
  P[loop-photo · Data Loading<br/>Cook County's photo, an endpoint] --> B[block-picker · autk-grammar<br/>the blocks to read, picked on the photo]
  B --> S[sidewalks · Extract Sidewalks<br/>Tile2Net on the picked blocks]
  B --> V[model-view · autk-grammar<br/>what the model sees and keeps]
  S --> V
  S --> K[network-parts · Python<br/>length by kind of line and by part]
  K --> C[length-chart · Vega-Lite<br/>the parts, the longest first]
  O[loop-osm · autk-grammar<br/>OpenStreetMap's sidewalks and crossings] --> A[against-osm · Python<br/>the lines only one of the two has]
  S --> A
  B --> M[osm-map · autk-grammar<br/>those lines on the photo]
  A --> M
  S --> L[loop-labels · Python<br/>Project Sidewalk's labels by line]
  S --> W[loop-walk · Python<br/>the shortest walk between two places]
  S --> N[network-map · autk-grammar<br/>the network beside a plot of its labels]
  O --> N
  L --> N
  W --> N
  S --> E[network-file · Data Export<br/>every output as files]
```

The photo reaches the model and the other maps through the block picker, which hands on the endpoint it
draws.

## Data

- `data.cookcounty.aerial-photo-2025`, in the Data Catalog: Cook County's aerial photo of 2025, an
  endpoint of the Discovery Catalog with pixels of 0.15 m. The dataset holds the photo's address and no
  picture: a map streams the tiles in view from the county's service, and Curio keeps as files only the
  tiles that Extract Sidewalks reads. Credit: Cook County GIS 2025 Imagery.
- `docs/examples/data/chicago_loop.osm.pbf`: an OpenStreetMap extract for the Chicago Loop
  (© OpenStreetMap contributors, ODbL 1.0), built by `scripts/build_example_pbfs.py`.
- `data.projectsidewalk.chicago-labels`, in the Data Catalog: Project Sidewalk's 145,880 labels of
  Chicago and its suburbs, points with the type of what a volunteer marked, such as a curb ramp, a
  crosswalk, a signal or an obstacle. The file downloads on first use.
- `model.curio.tile2net`, in the Model Catalog: Tile2Net with its authors' weights.

## Step 1: Pick the blocks on the photo (`loop-photo`, `block-picker`)

`loop-photo` loads the photo's dataset by its id.

```python
collection = curio_load_collection("data.cookcounty.aerial-photo-2025")

return collection
```

`block-picker` draws the photo from its input. `isPick` lets a person select the photo's tiles, and
`pickZoom` says which ones: those of zoom 19, about 57 m a side here.

```json
"map": {
  "basemap": {
    "source": { "urlTemplate": "[!! input_0 !!]", "attribution": "" },
    "isPick": true,
    "pickZoom": 19
  },
  "camera": { "center": [-87.626953, 41.873651], "zoom": 15.8 }
}
```

The example opens with 256 tiles selected, a square of about 910 m from LaSalle Street to Grant Park,
between Jackson Boulevard and 11th Street. A double-click on the map drops the selected tiles under the
pointer, or adds them when some are missing, and `sidewalks` then asks for a run. As the map opens, one
double-click takes 64 tiles, a quarter of the square, or 16 on a screen with twice the pixels; zoom in to
take fewer. Every map of the photo opens at the same `camera`, so that they can be compared. When you pick
blocks elsewhere, drag the other maps there too, or write the blocks' middle as the `center` of each.

## Step 2: Find the sidewalks (`sidewalks`)

The node is Tile2Net's own, **Extract Sidewalks**, with one change: where its code names no tiles
(`tiles=None`), this one reads the tag `blocks`, the tiles selected on the block picker.

```python
from tile2net_sidewalks import run_tile2net

model = curio_load_model("model.curio.tile2net")
photo = curio_load_tiles(input_0, tiles=[!! selection blocks !!], zoom=19, most=16 * [!! max_windows !!])
return run_tile2net(photo, model, curio_output_file, max_windows=int([!! max_windows !!]))
```

The model reads the photo in windows of 4 by 4 tiles, so 256 tiles are sixteen windows. A window with
fewer than 13 of its 16 tiles picked gets no areas and no lines, and the node says so; keep at least one
window whole, since the analyses stop when there is no line at all. The node returns, each by its key:

- `classes` and `confidence`, two rasters: the class of each pixel, and how sure the model is of it, up
  to 255;
- `sidewalk_polygons` and `crossing_polygons`, the areas of 206 sidewalks and 97 crosswalks;
- `pedestrian_network`, 1,106 lines in longitude and latitude, each with its `segment_id`, its kind in
  `f_type` and its `length_m`, and `pedestrian_network_map`, the same lines in Autark's coordinates;
- `coverage`, the 256 tiles it read, and `provenance`, the recipe of the run.

## Step 3: What the model sees (`model-view`)

One node draws two maps. The left one shows the class of each pixel over the photo: sidewalks in green,
crosswalks in orange and roads in gray. The right one shows the confidence, white where the model is
sure and darker where it is less so, under the areas it keeps and the lines it draws from them.

```json
"map": [
  {
    "id": "classes",
    "layerRefs": [
      { "dataRef": "[!! input_1:classes !!]", "colorMapInterpolator": "schemeDark2",
        "colorMapDomain": ["0", "2", "4", "5", "6", "7", "8", "1"], "opacity": 0.65 }
    ]
  },
  {
    "id": "areas",
    "layerRefs": [
      { "dataRef": "[!! input_1:confidence !!]", "colorMapInterpolator": "interpolateGreys", "colorMapReverse": true },
      { "dataRef": "[!! input_1:coverage !!]", "isSkip": true },
      { "dataRef": "[!! input_1:sidewalk_polygons !!]", "color": "#1b9e77", "opacity": 0.4 },
      { "dataRef": "[!! input_1:crossing_polygons !!]", "color": "#d95f02", "opacity": 0.4 },
      { "dataRef": "[!! input_1:pedestrian_network_map !!]", "getFnv": "f_type", "width": 3 }
    ]
  }
]
```

A raster takes its colors from a scheme by the order of its values, so `colorMapDomain` puts 0, the
sidewalks, on `schemeDark2`'s green, 2, the crosswalks, on its orange and 1, the roads, on its gray. A
map cuts its later tables to the outline of its first areas, so the tiles come first and stay hidden
(`isSkip`).

The confidence is no warning of what the model misses. Along the sidewalks that OpenStreetMap maps
among the buildings, it averages 213 of 255 both where Tile2Net found them and where it did not.

## Step 4: How long, and in how many parts (`network-parts`, `length-chart`)

`network-parts` cuts the lines where they meet and follows them from one to the next. A part is a set of
lines that one can walk without leaving them.

```python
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
```

It prints what it found:

```
1,106 lines, 19.4 km, in 53 parts, with 269 dangling ends
```

17.0 km of the 19.4 are sidewalks, 1.6 km are the 121 crosswalks, and the short lines that join the two
make the rest. `length-chart` shows the two longest parts and all the others together:

- the longest, 9.3 km, holds Michigan and Wabash avenues and Grant Park;
- the second, 7.6 km, holds Clark, Dearborn and State streets;
- the other 51 share 2.5 km.

The two long parts come within 5 m of each other, on State Street's west sidewalk just south of 8th
Street, where two of the model's windows meet. That one gap keeps the network in two halves. A dangling
end is one where no other line goes on. 19 of the 269 lie at the edge of the blocks, and nine are only
tips, lines drawn up to 3 m past the junction they reach; at the others, a line stops.

## Step 5: Beside OpenStreetMap (`loop-osm`, `against-osm`, `osm-map`)

`loop-osm` reads the ways that OpenStreetMap tags as sidewalks and crossings into one table of lines.

```json
"data": [
  {
    "type": "osm",
    "pbfFileUrl": "docs/examples/data/chicago_loop.osm.pbf",
    "outputTableName": "osm",
    "tagSets": [
      {
        "name": "sidewalks",
        "type": "polylines",
        "tags": [{ "key": "footway", "value": "sidewalk" }, { "key": "footway", "value": "crossing" }]
      }
    ]
  }
]
```

`against-osm` cuts them to the tiles that Tile2Net draws lines from, measures how much of each side lies
within 5 m of the other, and keeps the lines that only one of the two has. The extract ends at Roosevelt
Road in the south and about 480 m west of LaSalle Street. Of blocks picked past its edge, the node leaves
Tile2Net's lines out and says how many, and the map of Step 8 has no yellow band there.

```python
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
```

It prints:

```
76% of Tile2Net's 19.4 km lie within 5 m of OpenStreetMap's lines
71% of OpenStreetMap's 22.0 km lie within 5 m of Tile2Net's lines
```

`osm-map`, **Only in Tile2Net, or only in OpenStreetMap**, draws those lines on the photo, over a dark
outline that carries them on roofs, trees and streets alike. A line is drawn whole when less than half of
it lies near the other's lines, so some yellow runs beside a piece that Tile2Net did find.

```json
"map": {
  "layerRefs": [
    { "dataRef": "[!! input_1 !!]", "title": "Outline", "color": "#111111", "width": 13 },
    { "dataRef": "[!! input_1 !!]", "title": "Found by", "getFnv": "found_by", "width": 7,
      "colorMapDomain": ["Tile2Net only", "OpenStreetMap only"], "colorMapCategoryColors": ["#38bdf8", "#e6ab02"] }
  ]
}
```

- **Tile2Net only**, in blue: 246 lines, 4.8 km. 3.3 km of them follow paths of Grant Park, which
  OpenStreetMap maps as footways without calling them sidewalks. A few follow no walkway at all: 77 m of
  them run beside the railway's tracks, east of Michigan Avenue.
- **OpenStreetMap only**, in yellow: 133 lines, 6.4 km. 5.8 km of them run among the buildings, three
  meters in ten of what OpenStreetMap maps there. Follow Federal Street south from Van Buren Street: it
  lies in the towers' shadow from end to end, and Tile2Net misses 735 of its 1,020 m of sidewalk. South
  of Balbo Drive, Michigan Avenue's east sidewalk runs under a row of trees, and Tile2Net draws it in
  pieces: 222 of its 390 m are missing.

## Step 6: Where volunteers labeled the lines (`loop-labels`)

Project Sidewalk's volunteers mark curb ramps, crosswalks, signals and problems on street-level
pictures. The node counts each label on the line nearest it, within 10 m.

```python
import geopandas as gpd
import pandas as pd

lines = [!! input_0:pedestrian_network !!]
labels = curio_load_data("data.projectsidewalk.chicago-labels")
tiles = [!! input_0:coverage !!]
# Project Sidewalk's labels in the tiles that Tile2Net draws lines from, each
# counted on the line nearest it, within 10 m, and on one line alone where two
# are as near, as at a corner.
utm = lines.estimate_utm_crs()
labels = labels.to_crs(utm).clip(tiles[tiles["vectorized_context"]].to_crs(utm).union_all())
near = gpd.sjoin_nearest(labels, lines.to_crs(utm)[["segment_id", "geometry"]], max_distance=10)
near = near[~near.index.duplicated()]
print(f"{len(near)} of the {len(labels)} labels in the blocks lie within 10 m of a line")
counts = pd.crosstab(near["segment_id"], near["label_type"])
counts["labels"] = counts.sum(axis=1)
out = lines.join(counts, on="segment_id")
out[list(counts.columns)] = out[list(counts.columns)].fillna(0).astype(int)
return out
```

It prints:

```
827 of the 884 labels in the blocks lie within 10 m of a line
```

About half of them, 402, lie on the 121 crosswalks, since most mark a curb ramp, a crosswalk or a
signal. Of the 57 that have no line near, 50 lie within 10 m of a sidewalk that only OpenStreetMap has:
volunteers labeled sidewalks there that Tile2Net does not draw.

## Step 7: A walk between two places (`loop-walk`)

The node finds the shortest way along the lines between two places, which its two widgets, **Walk from**
and **Walk to**, name.

```python
import geopandas as gpd
import networkx as nx
import numpy as np
import shapely

# The places a walk starts and ends at, as longitude and latitude.
PLACES = {
    "Auditorium Theatre": (-87.62527, 41.87608),
    "Congress Plaza Garden": (-87.62394, 41.87592),
    "Columbia College library": (-87.62451, 41.87358),
    "Hilton Chicago": (-87.62458, 41.8725),
    "8th Street Fountain": (-87.62335, 41.87189),
    "Logan Monument": (-87.62346, 41.87062),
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
```

From the Auditorium Theatre to Congress Plaza Garden, across Michigan Avenue, it prints:

```
Auditorium Theatre to Congress Plaza Garden: 423 m, 3.56 times the straight line
```

Whoever crosses at Ida B. Wells Drive walks 121 m. Tile2Net draws that crosswalk in two halves that stop
5.6 m apart, at the two sides of the island in the middle of the avenue, so its walk goes round by Van
Buren Street. To Logan Monument the walk is 884 m, 1.48 times the straight line.

Places on the network's two halves have no walk between them. Add
`"Harold Washington Library": (-87.62821, 41.87628),` to `PLACES` and the same name to a widget's
choices, and the node says so:

```
No walk joins Harold Washington Library and Congress Plaza Garden: they are on two parts of the network that do not meet.
```

## Step 8: The network, its labels and the walk (`network-map`)

The map draws the network by kind of line over a wide yellow band, OpenStreetMap's sidewalks, with the
walk in blue on top: a yellow band with no line on it is a sidewalk Tile2Net missed, unless its window
gets no lines (Step 2). Beside it, a plot has a dot for each line, by its length and its labels. `links`
ties the two by `segment_id`.

```json
{
  "map": {
    "layerRefs": [
      { "dataRef": "[!! input_0:coverage !!]", "title": "Blocks" },
      { "dataRef": "[!! input_1:osm_sidewalks_polylines !!]", "title": "OpenStreetMap", "opacity": 0.5, "width": 18 },
      { "dataRef": "[!! input_2 !!]", "title": "Lines", "getFnv": "f_type", "isPick": true, "selectFields": ["segment_id"] },
      { "dataRef": "[!! input_3 !!]", "title": "Walk", "color": "#1d4ed8", "width": 16 }
    ]
  },
  "plot": {
    "dataRef": "[!! input_2 !!]", "mark": "scatter", "axis": ["length_m", "labels"], "color": "f_type",
    "events": ["click", "brush"], "selectFields": ["segment_id"]
  },
  "links": [{ "source": "labels", "target": "network", "layer": "Lines" }]
}
```

A click on a dot, or a box drawn over several, turns their lines black on the map, and a double-click on
a line turns its dot black. The lines with the most labels are short ones at the corners. Draw a box over
the dots with 8 labels or more, and eight lines light up: three at Clark Street and Ida B. Wells Drive,
three on Van Buren Street and two near 9th Street.

## Step 9: The files (`network-file`)

A `Data Export` node hands on everything Extract Sidewalks returned. **Download south-loop.zip** holds
the network and the areas as GeoJSON, the classes and the confidence as GeoTIFF, and the run's recipe as
CSV. Its **Part** choice takes one of them alone.

## The dashboard

**Share → Open dashboard** opens the block picker beside the comparison, **Only in Tile2Net, or only in
OpenStreetMap**, over the walk's two choices and the network with its plot. A viewer who picks another
place gets another walk: the server runs the `loop-walk` node alone, and nothing of it changes the
dataflow or its saved outputs. The block picker shows there which blocks the network is of, and a
double-click on it starts no run: to read other blocks, pick them on the canvas and run the dataflow.

## What the network is worth

- **What it gets right.** Three quarters of its length lies where OpenStreetMap maps a sidewalk or a
  crossing too, and it finds 92% of those along State Street and 93% along Clark Street. It also draws
  3.3 km of Grant Park's paths, which OpenStreetMap's sidewalks lack.
- **What it gets wrong.** It misses sidewalks in the shade of towers and under trees, whole blocks of
  them on Federal Street, and its confidence does not say so. It draws a few where nobody walks, such as
  the two beside the railway's tracks. Its lines break: a gap of 5 m on State Street parts the network in
  two, and a crosswalk drawn in two halves on Michigan Avenue makes a walk of 121 m one of 423 m.
- **Whose findings they are.** Those gaps are the model's, not the city's. The sidewalks are there, on
  the photo and in OpenStreetMap, and so is the crosswalk. Before a number of such a network is read as
  one of the city, its gaps have to be looked at and closed.
