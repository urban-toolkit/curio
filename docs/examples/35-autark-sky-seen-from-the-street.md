# Example: Sky seen from the street with an Autark render pass

How much sky does each street around Wall Street see between its buildings? A render pass answers it on the
GPU: from each street, Autark draws the buildings in four directions, looking up at 45 degrees, and counts
how much of each frame is sky. The first `autk-grammar` node loads the surface, roads and buildings from a
local `.pbf` file, in meters; the second runs the render pass, which writes the streets as a new table with
their share of sky; and the third maps it between the buildings.

On average a street sees 0.39 of the sky in its four frames.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

## Pipeline overview

```mermaid
flowchart LR
  L[sky-data · autk-grammar<br/>data: Wall Street from PBF, in meters] --> C[sky-measure · autk-grammar<br/>compute: render pass]
  C --> M[sky-map · autk-grammar<br/>map: streets by share of sky]
```

The loader is a grammar node with only a `data` block, so it hands its tables on as a layer array. The
render pass reads two of them by name (`wall_st_roads`, `wall_st_buildings`) and writes a table of its own,
`street_sky`. A node with only a `compute` block hands on the tables it was given with the new one after
them, so the map draws the surface, `street_sky` and the buildings.

## Data

`docs/examples/data/lower_mnt.osm.pbf` is an OpenStreetMap extract for Lower Manhattan (© OpenStreetMap
contributors, ODbL 1.0), built by `scripts/build_example_pbfs.py`.

## Step 1: Load Wall Street from a PBF (`sky-data`)

The `data` block loads the box around Wall Street, west, south, east and north, from the extract: its
surface, its roads and its buildings, each with its height. The box runs about 560 m east to west, from
Broadway to Front Street, and 900 m north to south, from Peter Minuit Plaza to Maiden Lane, south of the
World Trade Center's towers. The load keeps 176 roads and 109 buildings in it, in 860 parts.

`workspaces` keeps the tables in `EPSG:32618`, the UTM zone of New York, whose unit is the meter on the
ground. A building's height is in meters, so the ground has to be too: in World Mercator, the system Autark
uses otherwise, a street in New York is a third wider than it is, and the buildings beside it hide less sky.
For another city, write its own zone here, beside its extract.

```json
"workspaces": [{ "coordinateFormat": "EPSG:32618", "precisionGrid": 0.01 }],
"data": [{
  "type": "osm",
  "pbfFileUrl": "docs/examples/data/lower_mnt.osm.pbf",
  "queryArea": { "bbox": [-74.0128, 40.7012, -74.0062, 40.7093] },
  "outputTableName": "wall_st",
  "autoLoadLayers": { "layers": ["surface", "roads", "buildings"] }
}]
```

## Step 2: The render pass (`sky-measure`)

The pass draws the buildings, raised to their heights, from each road of `wall_st_roads`: from the middle of
the road, on the ground, in four directions around it, each looking up at 45 degrees, into frames 64 pixels
square: 704 frames for the box's roads. It counts the share of each road's frames the buildings
cover and, with `includeBackground`, the share no layer covers, named `sky`.

```json
"compute": [{
  "type": "render",
  "outputTableName": "street_sky",
  "layers": [{ "id": "buildings", "dataRef": "wall_st_buildings", "type": "buildings" }],
  "viewpoints": { "dataRef": "wall_st_roads", "sampling": { "directions": 4, "pitchDeg": 45 } },
  "aggregation": { "type": "classes", "includeBackground": true, "backgroundLayerType": "sky" },
  "tileSize": 64
}]
```

The pass writes `street_sky`: the roads, each with its shares in `compute.render.classes`, such as
`{"buildings": 0.3, "sky": 0.7}`, which add up to 1. `wall_st_roads` stays as it was.

The pass has a node of its own because it measures in the coordinate system its tables come in. A node that
also draws a map would first bring them into the map's.

## Step 3: Map the share of sky (`sky-map`)

The map draws the surface in a light land colour, then `street_sky`, each road a line 16 units wide colored
by its share of sky: dark purple where the buildings close in, through green, to yellow where the road sees
more sky. The buildings come last, in gray and half see-through, so a street behind a tower still shows. Its
`camera` tilts the view the node frames it at, 30 degrees from straight down, facing 125 degrees, down Wall
Street and the streets that cross Broadway, so the towers stand up beside the streets they shade and the
streets stay in view between them.

```json
"map": { "camera": { "pitch": 30, "bearing": 125 }, "layerRefs": [
  { "dataRef": "wall_st_surface", "color": "#ece8dc" },
  { "dataRef": "street_sky", "title": "Share of sky seen from the street",
    "getFnv": "compute.render.classes.sky", "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis", "width": 16 },
  { "dataRef": "wall_st_buildings", "color": "#a9b0b5", "opacity": 0.5 }
]}
```

## Final result

A WebGPU map of the streets around Wall Street, each colored by the share of sky it sees between the
buildings: Hanover Street sees 0.08 of it and Exchange Place 0.06, where Broadway sees 0.53 and Whitehall
Street 0.72. A [render pass](../USAGE.md#render-passes) can also count each building's share of the frames, with
`"aggregation": {"type": "objects"}`, or look out from each building's windows, with the `building-windows`
strategy.
