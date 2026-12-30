# Example: Chicago Loop road sunlight on a June day

*How many minutes of sunlight does each road of the Chicago Loop get over the course of a June day, given
the shadows of every building around it?* This example measures it with the nodes of the
[Shade package](../../packages/curio.shade@1/README.md), colors the roads by it on a 3D map, and counts
them in a histogram. The map and the histogram are linked: brush the histogram, and its roads light up on
the map.

On average a road gets 375 minutes of sunlight, of the 780 between 7 AM and 8 PM on the June solstice.

> [!NOTE]
> **WebGPU required**
> Autark and the Shade package measure and draw on the graphics card, through WebGPU. Run this example in a
> Chromium-based browser (Chrome / Edge) on a machine with a working GPU stack.

## Pipeline overview

```mermaid
flowchart LR
  D[sh-data<br/>Chicago Loop PBF<br/>and its clock] --> S[sh-sun · Sun Steps<br/>where the sun stands]
  D --> C[sh-compute · Measure Shade<br/>minutes of sun along each road]
  S --> C
  C --> M[sh-map<br/>roads by minutes of sunlight]
  C --> P[sh-plot<br/>brushable histogram]
  P <-. brush .-> M
```

`sh-data` loads the Loop's OpenStreetMap layers and a point that names its time zone. `sh-sun` lists where
the sun stands through the day, and `sh-compute` measures each road's minutes of sun and hands the roads
on, with the layers the map draws. The interaction edge between `sh-plot` and `sh-map` carries the
histogram's brush to the matching roads.

## Data

`docs/examples/data/chicago_loop.osm.pbf` is an OpenStreetMap extract for the Chicago Loop (© OpenStreetMap
contributors, ODbL 1.0), built by `scripts/build_example_pbfs.py`.

## Step 1: Load the Loop and its clock (`sh-data`)

The `data` block loads the Loop's layers from the extract: 2,120 roads and 1,501 building parts among
them. DuckDB-WASM parses the PBF in Curio's sandbox, so there is no Overpass call at run time. The nodes
after it read the layers by name (`table_osm_roads`, `table_osm_buildings`), the named-layer case of
[Referencing Upstream Data in Autark Nodes](../ARCHITECTURE.md#referencing-upstream-data-in-autark-nodes).

A second source, after the extract, is a point in the Loop with a `time_zone`. It is how the city brings
its clock, so no other node names the city: to study another one, change this node alone.

```json
"data": [
  {
    "type": "osm",
    "pbfFileUrl": "docs/examples/data/chicago_loop.osm.pbf",
    "queryArea": { "geocodeArea": "Chicago", "areas": ["Loop"] },
    "outputTableName": "table_osm",
    "autoLoadLayers": { "layers": ["surface", "parks", "water", "roads", "buildings"] }
  },
  {
    "type": "geojson",
    "outputTableName": "place",
    "geojsonObject": { "type": "FeatureCollection", "features": [
      { "type": "Feature", "geometry": { "type": "Point", "coordinates": [-87.6278, 41.8819] },
        "properties": { "time_zone": "America/Chicago" } }
    ] }
  }
]
```

## Step 2: List where the sun stands (`sh-sun`)

**Sun Steps** makes a row for each step of the hours you pick: where the sun stands over the place in the
middle of the step, and how many minutes the step lasts. Its **Widgets** tab is set to:

| Widget | Here |
|---|---|
| Days | June solstice |
| Hours of each day | By the clock |
| Start by the clock | `07:00` |
| Length by the clock | 13 h |
| Step | 15 min |

That is 52 steps, from 7 AM to 8 PM by the Loop's clock. Pick another day or season under **Days**, such as
the December solstice, and run the dataflow again.

## Step 3: Measure each road's minutes of sun (`sh-compute`)

**Measure Shade** looks at the city from the sun, step by step, on the graphics card. A place that a
building hides from the sun is in shade for as long as the step lasts. Its widgets set what it measures:

| Widget | Here | |
|---|---|---|
| Measure on | `along` | The ground along each road |
| Spacing | 4 m | A road is measured in pieces, none longer than that, and gets their average |
| A result for each | `period` | One result for all the steps |
| Measures to give | `sun_minutes` | The minutes a road is in the sun |

Every building part casts shade. A part stands as tall as the map draws it: at its OSM `height`, else its
`building:height`, else its `levels` at 3.4 m each, else its `building:levels` at 3.4 m each, or 6 m above
its base when it has none of them.

The node has a circle for the buildings, one for the sun's steps and one for the place to measure. Here one
node loads the whole city, so its output goes to the first circle alone, and the **Grammar** tab names each
layer by its tag:

```json
"compute": [{
  "type": "shade", "outputTableName": "shade",
  "layers": [{ "id": "buildings", "dataRef": "[!! input_0:table_osm_buildings !!]", "type": "buildings" }],
  "sun": { "dataRef": "[!! input_1 !!]" },
  "receivers": { "dataRef": "[!! input_0:table_osm_roads !!]" }
}]
```

The measured roads are a new table, `shade`. The node hands it on beside the layers it does not drop, so
the map after it draws the roads over the city:

```json
"data": [
  { "type": "drop", "dataRef": "[!! input_0:table_osm_roads !!]", "after": "compute" },
  { "type": "drop", "dataRef": "[!! input_0:place !!]", "after": "compute" },
  { "type": "drop", "dataRef": "input_1", "after": "compute" }
]
```

## Step 4: Thematic map (`sh-map`)

The `map` block draws the surface, the parks, the water, the buildings, and the roads of `shade`, colored by
`sun_minutes`. `isPick` makes the roads the layer a double-click picks, and `isColorMap` shows the color
ramp at load.

```json
"map": { "layerRefs": [
  { "dataRef": "table_osm_surface" },
  { "dataRef": "table_osm_parks" },
  { "dataRef": "table_osm_water" },
  { "dataRef": "table_osm_buildings" },
  { "dataRef": "shade", "isPick": true, "isColorMap": true,
    "getFnv": "sun_minutes", "getFnvType": "quantitative", "defaultFnv": 0,
    "title": "Sunlight (minutes)" }
]}
```

## Step 5: Brushable histogram (`sh-plot`)

The `plot` block counts the roads by their minutes of sun in 13 bars, one for each hour of the 13. Brushing
the chart (`brushX`) selects roads, the table the plot reads, so the map lights the matching roads and
leaves the other layers as they are.

```json
"plot": {
  "dataRef": "shade", "mark": "bar", "axis": ["sun_minutes", "@transform"],
  "title": "Minutes of sunlight per road segment",
  "transform": { "preset": "binning-1d", "options": { "bins": 13 } },
  "events": ["brushX"]
}
```

## Going further

- [Example 6](06-back-bay-road-sunlight.md) asks the same of Boston's Back Bay, with its buildings twice as
  tall and with two towers taken out.
- The [Shade package](../../packages/curio.shade@1/README.md) also measures the open ground of a park,
  single points, and walls and roofs, and tells which buildings cast the shade.
- To write a shader of your own, see [Compute passes](../USAGE.md#compute-passes) and
  [example 8](08-autark-spatial-join-regression.md).
