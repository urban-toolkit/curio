---
name: tile2net
description: >-
  Use this skill when a dataflow uses Tile2Net (model.curio.tile2net@1) and a task writes, wires or
  fixes its Extract Sidewalks node, which finds the sidewalks, crosswalks and roads of an aerial
  photo and draws the pedestrian network from them, or its Screen Tiles node, which screens each
  map tile for places where the sidewalk mask and its lines disagree, or reads, maps, reviews or
  analyzes what either returns. It gives each node's input and settings, how its code names the
  tiles of a photo, its outputs' tables and id columns, how to review the screen's tiles in an
  Autark plot and map with a findings layer, the analyses of the network, street-level images near
  its tiles, and what each of its stops means.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Tile2Net model package, model.curio.tile2net@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: extract-sidewalks screen-tiles
  curio-asks: sidewalk, sidewalks, crosswalk, tile2net
---
## Tile2Net, Extract Sidewalks and Screen Tiles

Tile2Net, by VIDA-NYU, is a model of the Model Catalog that finds the sidewalks, crosswalks and roads in an aerial photo and draws the pedestrian network from them. Its package has two nodes: Extract Sidewalks, `model.curio.tile2net/extract-sidewalks`, runs the model on a photo, and Screen Tiles, `model.curio.tile2net/screen-tiles`, screens the result's map tiles for places where the sidewalk mask and its lines disagree, for a person to review. Both call the package's module, `tile2net_sidewalks`, which a Python Computation node cannot import: the screen is always a Screen Tiles node.

### What Extract Sidewalks needs

- One input: an aerial photo of about 0.3 m a pixel, whose Data Loading node is wired into Extract Sidewalks, straight or through the map its tiles are selected on, which hands the photo on. It is a photo of tiles, which its service gives as map tiles, or an RGB GeoTIFF with 8-bit red, green and blue bands, a coordinate system and a georeferencing transform. A coarser photo runs, and the run prints a note: narrow sidewalks may be missed.
- A photo of tiles is an endpoint of the Discovery Catalog, which has aerial photos of several places. It is found as datasets are, and its `bounds` say where it lies: take the one that holds the place, and never say that it is the only one. Adding it to the Data Catalog downloads nothing, and it is then a dataset of one row, which its Data Loading node gives. An Autark node wired from that node draws the whole photo, and other layers over it, such as the network. Tile2Net reads zoom 19, so it needs a photo that has it: the USGS's photo of the United States stops at zoom 16.
- For another place, the photo is a GeoTIFF uploaded to the Data Catalog, or fetched from its link by the Discovery Catalog's Direct URL source.
- Its code names the photo's tiles in one line, then makes one call of `run_tile2net`, handed `curio_load_model("model.curio.tile2net")` and `curio_output_file`. Keep the call; change what it does through its widget.
- `max_windows`, a number, 48 by default: the most windows one run reads. The photo is read on the zoom-19 map tiles, about 57 m a side at Chicago's latitude, 4 by 4 tiles a window, so an area needs about one window for each 230 by 230 m there. A window takes about ten seconds on a CPU and far less with a GPU, so 48 windows take eight minutes or more where Curio runs on a CPU.
- `run_tile2net` reads at most `max_windows`. The package's `run_city_tile2net`, called with the same first three arguments, reads up to 16 batches of 48 windows in one run, for a city's photo where the run may take that long. Of a photo of tiles, one run takes at most 2,000 tiles, which is 125 windows: for them, leave `most` out of the line that names the tiles.

The first run downloads the weights, 578 MB, from Tile2Net's authors, checked against their digest, and later runs read them.

### The tiles its code names

Of a photo of tiles, the node reads the tiles its line of `curio_load_tiles` names. In place of `tiles=None`, give the tiles the person selects on a map of the photo:

```python
photo = curio_load_tiles(input_0, tiles=[!! selection tiles !!], zoom=19, most=16 * [!! max_windows !!])
```

The map is an Autark node wired from the photo's Data Loading node, whose `basemap` draws the photo with `"isPick": true` and `"pickZoom": 19`, as the document it starts with there does. A double-click selects the zoom-19 tiles inside the tile the map draws under the pointer: two zooms farther out, the 16 of a whole window. Only the person gives a node that selection, with Add selection in the node's Widgets tab, by `tile_id`, as the tag `tiles`: until it is there, leave `tiles=None` and ask for it. That map can draw the network too, as a layer without `isPick`, so that the double-clicks stay with the tiles; then wire the photo's Data Loading node straight into Extract Sidewalks.

Or give the tiles' ids, where one of zoom 17 names the 16 tiles of a whole window:

```python
photo = curio_load_tiles(input_0, tiles=["17/33632/48716", "17/33633/48716"], zoom=19, most=16 * [!! max_windows !!])
```

or a box, its west, south, east and north in degrees:

```python
photo = curio_load_tiles(input_0, bounds=(-87.6269, 41.8758, -87.6243, 41.8777), zoom=19, most=16 * [!! max_windows !!])
```

- Change nothing else of the line. Curio reads it before the node runs, to download the tiles, so write out the tag, the ids or the box, never code that works them out.
- A window is one tile of zoom 17. The box above holds the 16 tiles of `17/33632/48716`. An id of zoom 19, such as `19/134528/194864`, names one tile.
- Name whole windows: Tile2Net draws no polygon and no line in a window when more than a quarter of it is black or has no picture, so one black pixel is enough where 4 of its 16 tiles are missing. A box cuts the windows at its edge, so make it 0.003 degrees wider than the area on each side, about a window, and every window of the area is whole.
- The tiles may lie apart, in a box of at most 768 windows, about 40 km² at Chicago's latitude. Only the windows that hold a picture are run and count against `max_windows`.
- A GeoTIFF comes out of the line as it went in, so its code needs no change.

### What Extract Sidewalks returns

A dict, each part read by its key with a chip, such as `[!! input_0:pedestrian_network !!]`:

- `pedestrian_network`: the network's lines in longitude and latitude (EPSG:4326), one line a row: `segment_id`, `f_type` (`sidewalk`, `crosswalk` or `sidewalk_connection`, a short line that joins a crosswalk to a sidewalk), `length_m`, its length on the ground in meters, and its geometry. Analyses read this one.
- `pedestrian_network_map`: the same lines in Autark's map coordinates (EPSG:3395, to the centimeter), with `segment_id` and `f_type`: the one a map draws and a Map Editor edits.
- `sidewalk_polygons`, each with `sidewalk_id` and `f_type`, and `crossing_polygons`, each with `crossing_id` and `f_type`: the areas the model found, in longitude and latitude, each a polygon or several (MultiPolygon). A map draws them as they are.
- `coverage`: one row per map tile (of a photo of tiles, each tile the code names), in Web Mercator (EPSG:3857): `tile_id` (`19/x/y`), `tile_x`, `tile_y`, `zoom`, `coverage_fraction` (the share of the tile the photo covers, 0 where it has no picture), `sidewalk_pixels`, `vectorized_context` (false where more than a quarter of its window is black, as outside the photo: its pixels have classes, and no polygon or line is drawn from them) and the tile's square.
- `classes`: a GeoTIFF on the zoom-19 Web Mercator grid, each pixel's class: 0 sidewalk, 1 road, 2 crosswalk, 3 background, 255 where the photo has none. `confidence`: 255 times the probability of that class, 0 where the photo has none. A map draws each by its band, `band_1`.
- `provenance`: one row, `run_id` and `recipe`, the photo, the weights and every setting of the run as JSON text.

Each id comes from its feature's shape: `seg-`, `sw-` or `cw-` and 12 hexadecimal digits, with `-2`, `-3` and on for a shape that repeats. A rerun gives each feature the id it had on the same photo with the same torch build and device, so a Map Editor's edits by `segment_id` find their lines again. On another build or device, a pixel near a tie between two classes can move a line, and a Map Editor then reports an edit of it as matching no feature, never applying it to another line.

## Screen Tiles

Wire the photo's Data Loading node to its first circle and Extract Sidewalks to its second: the photo must be the one Extract Sidewalks read. Its code names the photo's tiles in one line, `photo = curio_load_tiles(input_0, tiles=None, zoom=19)`, then makes one call of `screen_tiles`. Of a photo of tiles, copy into that line the `tiles` or the `bounds` of Extract Sidewalks' line, word for word. A selection tag is one node's own: where Extract Sidewalks has one, the person adds one of the same map to Screen Tiles too. Its widgets:

- `seed`, a number, 709 by default: fixes every draw, so a rerun gives the same screen.
- `excluded`, a text list, empty by default: tiles kept out of the screen with their neighbors, each by its `tile_id`, such as tiles already reviewed.

The screen measures each tile the photo covers at one seeded point on its sidewalk mask: what the photo shows there (`Green`, `Dark`, `Light`, `Mixed` or `Gray` pixels, the road near the strip of mask around the point, `Road` or `Edge`, a crosswalk, `Cross`, or the strip's shape, `Bend` or `Fork`), and whether more than a fifth of the mask within 5 m of the point, the strip, lies over 2 m from a sidewalk line: a disagreement between the mask and its lines. It works on blocks of 3 by 3 tiles, each measured at its middle tile, and a look, one or two of those words, whose blocks disagree more often than matched blocks without it, in at least three blocks, becomes a candidate, titled by its words, such as `Green + Road`. It returns a dict:

- `tiles`: one row per tile the photo covers, its square in Autark's map coordinates: `tile_id`; `case_id`, `A01` to `A06` for the six spot checks the screen keeps apart, `T` and a number for the others; `sidewalk_pixels`; `uncertain_pixels`, those the model was less than 200/255 sure of; `unresolved`, 1 for a tile it could not measure, with its `reason` (`incomplete raster`, `vectorization skipped`, `no interior sidewalk mask` or `focal mask below 4 m²`); `strip_pixels`, the strip's pixels, and `unsupported_pixels`, those over 2 m from a sidewalk line; `flagged`, 1 when the tile shows a candidate's look and disagrees; and one column per candidate, named by its title: 1 when the tile shows its look, 0 when not, -1 when unresolved.
- `candidates`: `candidate_id`, `title`, `condition` (its look in words), `discrepancy` (the disagreement), `blocks`, `tiles` (those that show its look), `with_signal` and `without_signal` (how many of its blocks disagree, and how many of the matched blocks without its look do) and `pairs`.
- `screen`: one row, `run_id`, `snapshot`, `status`, `audit_ids` and `unresolved`, the count of each reason as JSON.

A tile disagrees when its `unsupported_pixels` are more than a fifth of its `strip_pixels`. A disagreement is between the mask and its lines, not a verified error, and a candidate is a pattern for people to check: the status says *saturation unestablished*, so never report a disagreement, a flag or a candidate as an error, a cause or a rate. A small area holds few blocks: below 108 it screens those it has and its status says *insufficient exploration blocks*.

### A review, with nodes Curio has

A Map Editor hands on all its input holds, so give it each table alone, through a Python Computation node: one wired from Extract Sidewalks, `return [!! input_0:pedestrian_network_map !!]`, and one wired from Screen Tiles, `return [!! input_0:tiles !!]`. Wire both into a Map Editor, the network on its first circle, whose call keeps the judgments in a new layer, `findings`, in these words:

```python
return curio_edit_features([input_0, input_1], [], key="segment_id", layer="input_0", keys={"input_1": "tile_id"}, new_layers=[{"name": "findings", "geometry": "Polygon", "properties": [{"name": "verdict", "type": "choice", "required": True, "choices": ["Looks right", "Unclear", "Mapping issue"]}, {"name": "discrepancy", "type": "choice", "choices": ["Missing or broken", "Extra mapping", "Misaligned", "Wrong connection", "Other issue"]}, {"name": "condition", "type": "choice", "choices": ["Driveway apron", "Open paving", "Tree canopy", "Shadows", "Raised curb", "Crossing", "Unpaved edge", "Other", "Condition unclear"]}, {"name": "observation", "type": "text"}, {"name": "tile_id", "type": "text"}]}], by_input=True)
```

A finding is drawn around the place judged, with its verdict, for a mapping issue what differs from the photo and what is visible there, the tile, and an observation in words. Wire the Map Editor into an Autark node, with a data edge and an interaction edge, whose document draws the tiles, the network and the findings on a map and the tiles in a parallel coordinates plot, linked by `tile_id`:

```json
{
  "layout": {"type": "grid", "columns": 2, "gap": 8},
  "map": {"id": "review-map", "layerRefs": [
    {"dataRef": "[!! input_0:input_1 !!]", "title": "Tiles", "isPick": true, "selectFields": ["tile_id"], "opacity": 0.3},
    {"dataRef": "[!! input_0:input_0 !!]", "title": "Network", "selectFields": ["segment_id"]},
    {"dataRef": "[!! input_0:findings !!]", "title": "Findings"}
  ]},
  "plot": {"mark": "parallel-coordinates", "id": "review-plot", "dataRef": "[!! input_0:input_1 !!]",
    "axis": ["sidewalk_pixels", "uncertain_pixels", "strip_pixels", "unsupported_pixels", "flagged"],
    "events": ["brushY"], "selectFields": ["tile_id"]},
  "links": [{"source": "review-plot", "target": "review-map", "layer": "Tiles"}]
}
```

Tiles brushed in the plot light on the map. Add a candidate's column to the plot's `axis` to brush by its look. To select on the map with view.select, name the layer, Tiles or Network.

### The reviewer's job

Asked to group what the screen found, read `tiles` and `candidates`, look at the tiles that disagree on the map, and name at most three groups, each a look the photo shows with the same disagreement on the same kind of feature, such as sidewalk lines that leave the mask under trees. A group needs at least two tiles, each a case of its own, that show both; name as its contrast the tiles of the same look whose lines agree, or none when the screen holds none, and count a feature two tiles show once. Title each group by its look and its disagreement, such as *Tree canopy: line off the mask*, and select its tiles in the plot by `tile_id` with view.select, one group at a time, for the person to judge. Leave out a look that recurs without the same disagreement. Assume no cause and no rate across the city, never a sidewalk under trees or shadows the photo does not show, and keep a group that rests on the photo alone provisional. With no such group, say so and select nothing.

### Where the network's lines do not join up

The Network Fixer, one of Curio's agents, checks the network a map draws and selects the places where its lines do not join up, on the review map in the Network layer, by `segment_id`. When asked, it mends them, as edits of the review's Map Editor. It finds five kinds of problem: an end that stops short, a crossing with no shared corner, an end on a line with no corner there, a line drawn twice and a part cut off from the rest.

The check sees the lines alone, while a finding's `discrepancy` compares them with the photo. So look at the place on the photo before naming or mending one:

- an end that stops short may be *Missing or broken*, or no mistake;
- a crossing with no shared corner, or an end on a line with no corner there, may be *Wrong connection*, or only a corner missing in the data;
- a line drawn twice is often *Extra mapping*;
- a part cut off from the rest may be *Missing or broken* or *Extra mapping*.

The check never finds what is *Misaligned*: only the photo shows it.

### Proposals of other models

A model that proposes features for this network, such as missing sidewalks, gives each proposal `proposal_id`, `model`, `score` (0 to 1), `tile_id` (the zoom-19 tile it lies in, `19/x/y`) and `review_status` (`unreviewed`, then `accepted` or `rejected`), in a layer of its own. An accepted proposal becomes a Map Editor `add` edit on the layer it adds to.

## Analyses of the network

Each is a Python Computation node wired from Extract Sidewalks. The length of each kind of line, which a Vega-Lite bar chart draws (`length_m` by `f_type`):

```python
lines = [!! input_0:pedestrian_network !!]

return lines.groupby("f_type", as_index=False).agg(lines=("segment_id", "size"), length_m=("length_m", "sum"))
```

Its connected parts, each with its junctions and its dangling ends, those at the photo's edge among them. Lines meet where they touch, so the network is split there first, with networkx, which the package installs:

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
parts = [
    {
        "length_m": sum(length for _, _, length in part.edges(data="length_m")),
        "junctions": sum(1 for _, degree in part.degree() if degree >= 3),
        "dangling_ends": sum(1 for _, degree in part.degree() if degree == 1),
    }
    for part in (graph.subgraph(corners) for corners in nx.connected_components(graph))
]
return pd.DataFrame(parts).sort_values("length_m", ascending=False, ignore_index=True)
```

The shortest walk between two points, each moved to the nearest junction or end, over the same split network. Two points on different parts have no walk: networkx stops with *No path between*. Make START and END widgets for a person to change:

```python
import geopandas as gpd
import networkx as nx
import numpy as np
import shapely

# Where the walk starts and ends, as longitude and latitude.
START = (-87.6510, 41.8870)
END = (-87.6447, 41.8815)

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
ends = gpd.GeoSeries(gpd.points_from_xy(*zip(START, END)), crs=4326).to_crs(utm)
start, end = (corners[int(np.argmin(np.hypot(xy[:, 0] - p.x, xy[:, 1] - p.y)))] for p in ends)
path = nx.shortest_path(graph, start, end, weight="length_m")
steps = [graph.edges[a, b] for a, b in zip(path, path[1:])]
return gpd.GeoDataFrame(
    {"step": range(1, len(steps) + 1), "length_m": [s["length_m"] for s in steps]},
    geometry=[s["piece"] for s in steps], crs=utm,
).to_crs(4326)
```

A comparison with OpenStreetMap: wire, as the second input, a Data Loading node of OpenStreetMap's mapped sidewalks and crossings, `footway=sidewalk` and `footway=crossing` from the Discovery Catalog's OpenStreetMap source (Features by tag), downloaded for a box that holds every tile of the photo that the model read: a line beyond the box would count as one OpenStreetMap lacks. A line is found by the other source when at least half of it lies within 5 m of the other's lines. OpenStreetMap's lines reach past the photo: cut to the tiles the model drew lines from, none beyond them counts as missed:

```python
import pandas as pd

lines = [!! input_0:pedestrian_network !!]
tiles = [!! input_0:coverage !!]
osm = input_1[input_1.geom_type.isin(["LineString", "MultiLineString"])]
# In meters, in the area's UTM zone, OpenStreetMap's lines cut to the tiles the
# model drew lines from. A line is found by the other when at least half of it
# lies within 5 m of the other's lines.
utm = lines.estimate_utm_crs()
ours, osm = lines.to_crs(utm), osm.to_crs(utm)
theirs = osm.clip(tiles[tiles["vectorized_context"]].to_crs(utm).union_all())
ours_near = ours.intersection(osm.buffer(5).union_all()).length / ours.length
theirs_near = theirs.intersection(ours.buffer(5).union_all()).length / theirs.length
only_ours = ours.loc[ours_near < 0.5, ["segment_id", "f_type", "length_m", "geometry"]]
only_theirs = theirs.loc[theirs_near < 0.5, ["geometry"]]
return pd.concat([
    only_ours.assign(found_by="Tile2Net only"),
    only_theirs.assign(found_by="OpenStreetMap only", length_m=only_theirs.length),
], ignore_index=True).to_crs(4326)
```

Project Sidewalk's labels per line: wire, as the second input, a Data Loading node of a city's labels, such as Chicago's, `data.projectsidewalk.chicago-labels`: points with `label_type` (`CurbRamp`, `NoCurbRamp`, `Obstacle`, `SurfaceProblem` and others), `severity`, and `agree_count` and `disagree_count`, its validators' votes. Each label counts on the line nearest it, within 10 m, on one line alone where two are as near, as at a corner, and each line gets a column per label type and their sum, `labels`:

```python
import geopandas as gpd
import pandas as pd

lines = [!! input_0:pedestrian_network !!]
# Each label counts on the line nearest it, within 10 m, and on one line alone
# where two are as near, as at a corner.
utm = lines.estimate_utm_crs()
near = gpd.sjoin_nearest(input_1.to_crs(utm), lines.to_crs(utm)[["segment_id", "geometry"]], max_distance=10)
near = near[~near.index.duplicated()]
counts = pd.crosstab(near["segment_id"], near["label_type"])
counts["labels"] = counts.sum(axis=1)
out = lines.join(counts, on="segment_id")
out[list(counts.columns)] = out[list(counts.columns)].fillna(0).astype(int)
return out
```

## Street-level images

The Discovery Catalog's Mapillary source (Street-level images) and Google Street View source (Street View images) add the photos taken along an area's streets to the Data Catalog as a collection; each needs its key, a Mapillary access token or a Google Maps API key, saved in API Settings. A Data Loading node loads the collection (`curio_load_collection`), one row per photo, where it was taken in `gps_lon` and `gps_lat`, and a Simple View shows its rows. To see the photos near the tiles a person picks on the review map, wire the collection's Data Loading node and the tiles' Python Computation node into a Python Computation node, and have the person add a selection tag, `picked`, on the map's Tiles layer by `tile_id`, in that node's Widgets tab:

```python
import geopandas as gpd

picked = [!! selection picked !!]
tiles = input_1[input_1["tile_id"].isin(picked)].to_crs(4326)
photos = input_0.dropna(subset=["gps_lon", "gps_lat"])
images = gpd.GeoDataFrame(
    photos.drop(columns="geometry", errors="ignore"),
    geometry=gpd.points_from_xy(photos["gps_lon"], photos["gps_lat"]), crs=4326,
)
# Within about 20 m of a picked tile, in the area's UTM zone.
utm = tiles.estimate_utm_crs()
return images[images.to_crs(utm).intersects(tiles.to_crs(utm).buffer(20).union_all())]
```

A Simple View wired from it shows those photos.

## When it stops

- *Install the pinned Tile2Net weights (satellite_2021.pth) before running this node*, *Curio could not download satellite_2021.pth, a file of the weights of model.curio.tile2net*, *Curio could not write the weights of model.curio.tile2net*, or *The weights of model 'model.curio.tile2net' are not on this Curio*: the first run's download failed, for the reason the message gives. Whoever runs this Curio can fetch them once, with `python scripts/fetch_model_weights.py model.curio.tile2net`. No change to the dataflow helps: say so, and change no node.
- *The installed Tile2Net weights do not match the pinned checksum*, or *The Tile2Net checkpoint holds something other than the network's weights*: the file in place is not the one Tile2Net's authors publish, and is not loaded; whoever runs this Curio fetches the weights again as above.
- *Tile2Net loads its weights with torch 2.6 or later*: this Curio's torch is older, and whoever runs it upgrades torch.
- *Load a georeferenced RGB GeoTIFF with a defined CRS*, *The orthophoto needs a valid georeferencing transform*, *Load an RGB GeoTIFF with identifiable red, green and blue bands*, or *Load an 8-bit RGB GeoTIFF for the pinned Tile2Net model*: the input is not such a photo; load an aerial photo as above.
- Curio stops a node before it runs when its line of `curio_load_tiles` names no tile, too many, or a zoom the photo does not have, and says what to do there. For too many in Extract Sidewalks, name or select fewer, or raise `max_windows`, which `most` follows, up to the 125 windows one run takes. *No tile is selected*: the person double-clicks tiles on the map, then runs the node again.
- *Tile2Net reads an RGB GeoTIFF, or the tiles curio_load_tiles gives, and this table is neither*: the code has no line of `curio_load_tiles`, or hands the function `input_0` in place of what that line gives. Write the line above, and hand `photo` to the function. When it is there, the input is no photo: wire in the photo's Data Loading node.
- *Tile2Net reads tiles of zoom 19, and these are of zoom N*: write `zoom=19` in the line of `curio_load_tiles`.
- *The orthophoto CRS could not be projected to the Tile2Net grid*, *The mapped area must lie within one continuous Web Mercator extent*, *The selected area contains no Tile2Net tiles*, or *The selected orthophoto contains no usable RGB coverage on the Tile2Net grid*: the photo covers no area of the map Tile2Net reads, or no tile the code names has a picture: name tiles that lie on the photo.
- *The selected area needs N Tile2Net inference windows. Load an orthophoto covering up to M windows for this run, or raise Maximum windows per run*: set `max_windows` to N or more where the run's time allows, or load a smaller area. `run_city_tile2net`'s *The city workflow supports up to 16 batches of 48 windows*: load a smaller area.
- *The selected tiles fall in N Tile2Net windows of 4 by 4 tiles, and this run reads at most M*: name tiles that lie closer together, so that they fill fewer windows, or set `max_windows` to N or more where the run's time allows.
- *The selected tiles lie in a box of N Tile2Net windows, and this node reads a box of at most 768*: name tiles that lie closer together, and read the others with a second Extract Sidewalks node.
- *Tile 19/x/y is no 8-bit picture with red, green and blue*: the photo has no color pictures Tile2Net can read; use another photo of the place.
- *The pictures of these tiles are gone*: the input holds tiles another node read, whose pictures are there only while that node runs. Wire in the photo's Data Loading node, and name the tiles in this node's own line.
- *Tile2Net note: 2 of the 5 windows draw no polygon and no line*, which a run prints and does not stop at: those windows have too few tiles with a picture. Name each window that matters whole, by its id of zoom 17. For a box, it counts the windows at its edge.
- *The orthophoto window is too large to resample for a single tile*: the photo is far finer than 0.3 m a pixel; load it resampled to about 0.3 m.
- *max_windows is a whole number of windows, 1 or more*: set the widget to such a number.
- *Screen Tiles needs at least 7 whole blocks of 3 by 3 tiles with sidewalks*: name a larger area in both nodes, since 7 blocks take 63 tiles, or keep fewer tiles out.
- *Use a JSON array of excluded z19 x_y strings*: an entry of `excluded` names no tile; write each as its `tile_id`, such as `19/134493/194847`.
- Screen Tiles' *These are not the tiles this extraction read*: its line of `curio_load_tiles` names other tiles than Extract Sidewalks' did when it last ran. Copy the `tiles` or the `bounds` from there. When both name the same already, run Extract Sidewalks again first: the map's selection, or the photo its service gives, has changed since.
- *Check the aerial, class and confidence rasters against this extraction*, *Tile counts do not match the supplied class and confidence rasters*, or *Check duplicate or out-of-grid Tile2Net coverage*: Screen Tiles' circles do not hold one photo and the extraction made from it; wire the photo Extract Sidewalks read and Extract Sidewalks itself.
