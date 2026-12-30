# Example: Back Bay road sunlight when buildings change

This example asks how much sunlight each road of Boston's Back Bay gets on the June solstice, and how that
changes with the buildings. It measures the minutes of sunlight of every road with the nodes of the
[Shade package](../../packages/curio.shade@1/README.md), as [Example 7](07-autark-gpu-shader.md) does for the
Chicago Loop, in three scenarios: **Baseline**, with every building at its own height, **Twice as tall**,
with every building's height doubled, and **Two towers removed**, with two towers taken out: 200 Clarendon,
the tallest, and Raffles. The height factor is a widget on each scenario's shadow study, and the towers are
removed by a Map Editor node. The Vega-Lite package's Bars node charts each scenario's mean road sunlight,
and a Python node takes the sunlight each road loses when the buildings get twice as tall, which an Autark
map after it draws.

> [!NOTE]
> **WebGPU required**
> Autark and the Shade package measure and draw on the graphics card, through WebGPU. Run this example in a
> Chromium-based browser (Chrome / Edge) on a machine with a working GPU stack. `navigator.gpu` must be
> available.

## Pipeline overview

```mermaid
flowchart LR
  D["data · autk-grammar<br/>load Back Bay PBF and its clock"]
  P["data-pool"]
  S["Sun Steps<br/>where the sun stands"]
  BC["Baseline · Measure Shade<br/>height_factor 1"]
  BM["Baseline · autk-grammar<br/>map · roads by sunlight"]
  MC["Twice as tall · Measure Shade<br/>height_factor 2"]
  MM["Twice as tall · autk-grammar<br/>map · roads by sunlight"]
  TE["Two towers removed · Map Editor<br/>remove building_id 29623484, 29628154"]
  TB["Two towers removed · autk-grammar<br/>map · buildings by height"]
  TC["Two towers removed · Measure Shade<br/>height_factor 1"]
  TM["Two towers removed · autk-grammar<br/>map · roads by sunlight"]
  CC["Vega-Lite · Bars<br/>mean sunlight"]
  CD["Python<br/>sunlight change"]
  DM["autk-grammar<br/>map · roads by sunlight change"]
  D --> P
  D --> S
  P --> BC --> BM
  P --> MC --> MM
  P --> TE --> TC --> TM
  S --> BC
  S --> MC
  S --> TC
  P --> BM
  P --> MM
  TE --> TM
  TE --> TB
  TE <-. selections .-> TB
  BC --> CC
  MC --> CC
  TC --> CC
  BC --> CD
  MC --> CD
  CD --> DM
```

A single `data` node loads the PBF once, and a `data-pool` hands its layers to every scenario. One Sun Steps
node lists where the sun stands, for all three. The three scenarios are one scenario set, **Back Bay road
sunlight**. The loader, the pool and the sun's steps are its shared context: they sit outside all three
boxes, and all three read them. Each scenario's scenario-specific nodes are its shadow study, a Measure
Shade node, and its map, and in Two towers removed the Map Editor node before them and its map of the
buildings. In Twice as tall and in Two towers removed the shadow study and the map are copies of their
Baseline twins and name them, so the scenarios' nodes pair when they are compared. The chart of mean
sunlight, the sunlight change and its map are the set's shared outcomes: the chart reads all three
scenarios, and the change, which its map draws, reads Baseline and Twice as tall.

## Data

`docs/examples/data/back_bay.osm.pbf` is an OpenStreetMap extract for Boston's Back Bay (© OpenStreetMap
contributors, ODbL 1.0), built by `scripts/build_example_pbfs.py`. The data node requests the layers the maps
draw and the shadow studies measure: `surface`, `parks`, `water`, `roads`, and `buildings`. Anything missing
from the PBF is skipped quietly. The nodes after it reference these layers by name (`table_osm_roads`,
`table_osm_buildings`), the named-layer case of
[Referencing Upstream Data in Autark Nodes](../ARCHITECTURE.md#referencing-upstream-data-in-autark-nodes).

A second source, after the extract, is a point in Back Bay with a `time_zone`. It is how the city brings its
clock, so no node after the loader has to know where the city is.

```json
"data": [
  {
    "type": "osm",
    "pbfFileUrl": "docs/examples/data/back_bay.osm.pbf",
    "queryArea": { "geocodeArea": "Boston", "areas": ["Back Bay"] },
    "outputTableName": "table_osm",
    "autoLoadLayers": {
      "layers": ["surface", "parks", "water", "roads", "buildings"]
    }
  },
  {
    "type": "geojson",
    "outputTableName": "place",
    "geojsonObject": { "type": "FeatureCollection", "features": [
      { "type": "Feature", "geometry": { "type": "Point", "coordinates": [-71.0807, 42.3503] },
        "properties": { "time_zone": "America/New_York" } }
    ] }
  }
]
```

## Scenarios

| Scenario | Colour | Scenario-specific nodes | height_factor | Minutes of sunlight a road, on average |
| --- | --- | --- | --- | --- |
| Baseline | blue | Shadow study, Roads by sunlight | 1 | 400 |
| Twice as tall | orange | copies of the two, each naming its twin | 2 | 318 |
| Two towers removed | green | Two towers removed (a Map Editor node) and Buildings by height, then copies of the two | 1 | 408 |

The minutes are of the 780 between 7 AM and 8 PM.

The Scenario Catalog drawer's **In project** tab (**Scenario** in the top bar) lists the three in
the set's panel, and each one's details list the loader, the pool and the sun's steps as the shared context
it reads. On the canvas, collapse each scenario with the **Collapse** button above its frame and press
**Run All**: each scenario is one box, what they share runs once for all three, and each box
shows the latest output of its nodes, its shadow study and its maps, once they are done.
Double-click a box to expand it in place.

## Removing two towers

In Two towers removed, a Map Editor node sits between the pool and the shadow study. It edits
the `table_osm_buildings` layer, picked in its list of layers, and hands on the other layers as
they came. It also feeds **Buildings by height**, a map of the buildings, and an interaction edge
links the two: a building picked on the map is picked in the node, and what the node picks lights
up on the map. Its list holds one edit, made by clicking the two towers on that map
(shift-click adds the second) and pressing **Remove**: 200 Clarendon (240.8 m) and Raffles (136 m),
matched on their `building_id`. Its code holds that list:

```python
# Map Editor writes this code from its edit list: each edit, in the
# order it was made, on the features whose key is one of its ids. It is
# written again when the list changes.
return curio_edit_features(input_0, [
    {"op": "remove", "ids": [29623484, 29628154]},
], key="building_id", layer="table_osm_buildings")
```

A building's parts share its `building_id`, so the edit removes every part of both towers: 200
Clarendon's four and Raffles' three.

## The sun's steps

**Sun Steps** lists where the sun stands over Back Bay every 15 minutes, from 7 AM to 8 PM on the June
solstice, by the clock the loader brings. Its **Widgets** tab sets the days, the hours and the step. Pick
another day there, such as the December solstice, and run the dataflow again: all three scenarios follow.

## The shadow study and its height factor

Each scenario's shadow study is a **Measure Shade** node, and all three hold the same document. It looks at the
city from the sun, step by step, on the graphics card, and a piece of road that a building hides is in shade
for as long as the step lasts. A road is measured `along` its length, in pieces of 4 m at most, and gets their
average in `sun_minutes`. A road that OpenStreetMap holds as a single point has no length, and so no minutes.

The city comes in on the node's first circle and the sun's steps on its second, so the document names the
buildings and the roads by their layers' tags. It drops both inputs at the end: a shadow study hands on its
roads alone, in a table named `shade`, which a chart can read.

```json
"compute": [{
  "type": "shade",
  "outputTableName": "shade",
  "layers": [{
    "id": "buildings",
    "dataRef": "[!! input_0:table_osm_buildings !!]",
    "type": "buildings",
    "heightScale": [!! height_factor !!]
  }],
  "sun": { "dataRef": "[!! input_1 !!]", "tolerance": [!! as_one !!] },
  "receivers": { "dataRef": "[!! input_0:table_osm_roads !!]" }
}],
"data": [
  { "type": "drop", "dataRef": "input_0", "after": "compute" },
  { "type": "drop", "dataRef": "input_1", "after": "compute" }
]
```

Each shadow study's **Widgets** tab sets what it measures. Its **Building heights times**, `height_factor` in
the document, is the number that tells the scenarios apart: Baseline keeps the default, 1, and Twice as tall
sets it to 2. The document places it as `[!! height_factor !!]`, which a run replaces with the widget's
value, and every building stands that many times as tall, from the same base.

Every building part casts shade. A part stands as tall as the map draws it: at its OSM `height`, else its
`building:height`, else its `levels` at 3.4 m each, else its `building:levels` at 3.4 m each, or 6 m above its
base when it has none of them.

## Render

Each scenario's map takes the city on its first circle, from the pool or from the Map Editor node, and its
shadow study's roads on its second. It draws the full layer stack with the roads as the colour-map / pick
layer, coloured by `sun_minutes`:

```json
"map": { "layerRefs": [
  { "dataRef": "table_osm_surface" },
  { "dataRef": "table_osm_parks" },
  { "dataRef": "table_osm_water" },
  { "dataRef": "table_osm_buildings" },
  { "dataRef": "shade",
    "isPick": true, "isColorMap": true,
    "getFnv": "sun_minutes", "getFnvType": "quantitative", "defaultFnv": 0,
    "title": "Sunlight (minutes)" }
]}
```

## Comparing the scenarios

**Mean sunlight** is a **Bars** node of the Vega-Lite package (`curio.vega-lite@1`). A chart reads one
table on each of its inputs, and its three take the three shadow studies, in the order the dataflow
lists the scenarios. It reads their roads stacked as one table, `[!! inputs !!]`, each road under the
`scenario` and `scenario_name` of the box its input comes from, and draws a bar for each scenario's
mean `sun_minutes`, in the scenario's colour: rename or recolour a scenario, and the chart follows. Its
widgets set what it draws: **Y column** `sun_minutes`, **Combine** `mean`, and **Y axis title** `mean
of sunlight`. Twice as tall's bar is the lowest and Two towers removed's the highest.

**Sunlight change** is a Python node that takes Baseline's shadow study on its first input and Twice as
tall's on its second:

```python
# Twice as tall's minutes of sunlight minus Baseline's, road by road: what each
# road loses where the taller buildings' shadows reach it. Both measured the
# same roads from the pool, so each road is matched by its shape, and a shape
# that repeats by its order.
import numpy as np

before = input_0
after = input_1


def shapes(roads):
    # Each road's shape, and how many roads before it have the same one.
    wkb = roads.geometry.to_wkb()
    return list(zip(wkb, wkb.groupby(wkb).cumcount()))


row_of = {shape: row for row, shape in enumerate(shapes(after))}
pairs = [(row, row_of[shape]) for row, shape in enumerate(shapes(before)) if shape in row_of]
roads = before.iloc[[row for row, _ in pairs]].reset_index(drop=True)
taller = after.iloc[[row for _, row in pairs]].reset_index(drop=True)
# A road that is one point has no length to measure, so it has no minutes.
change = taller["sun_minutes"].astype(float) - roads["sun_minutes"].astype(float)
# The shadow study writes each road's minutes twice, in a column and in the
# compute values it writes its outputs under, and both become the change.
roads["sun_minutes"] = change
roads["compute"] = [
    {**values, "sun_minutes": None if np.isnan(minutes) else minutes}
    for values, minutes in zip(roads["compute"], change)
]
roads.insert(1, "change", np.where(change.fillna(0) != 0, "changed", "unchanged"))
return roads
```

The node matches the roads by their shapes: both scenarios read the same roads from the pool.
Each road keeps its `osm_id` and holds Twice as tall's sunlight minus Baseline's, in `sun_minutes`
and in the `compute` values the shadow study writes, and `change` says whether it changed. A road loses 82
minutes on average, and none loses six hours.

**Roads by sunlight change**, an Autark node after it, draws that difference: it colours each road
by its `sun_minutes` on a red, yellow and blue scale from -360 to 360 minutes. A road that loses
sunlight is red, deepest at six hours lost; a road with no change is pale yellow; and a road that
gains sunlight, which happens when Twice as tall's `height_factor` is set below 1, is blue.

```json
"map": { "layerRefs": [
  { "dataRef": "[!! input_0 !!]",
    "getFnv": "sun_minutes", "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateRdYlBu",
    "colorMapRange": [-360, 360],
    "title": "Sunlight change (minutes)" }
]}
```

## Final result

Three maps of Back Bay's road network, coloured by minutes of June-solstice sunlight, one per
scenario; a bar chart where Twice as tall has the lowest mean road sunlight and Two towers removed
the highest; and a map of the sunlight each road loses in Twice as tall, which is zero wherever no
taller building's shadow reaches it.
