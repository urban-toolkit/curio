# Example: Back Bay or the Loop, whose streets get more sun at the solstice?

On June 21, do the streets of Boston's Back Bay or of the Chicago Loop get more sun? Back Bay's do: a road
there gets 400 minutes on average, of the 780 between 7 AM and 8 PM, and one in the Loop 375.

Each area is loaded by a node of its own and measured with the nodes of the
[Shade package](../../packages/curio.shade@1/README.md), set the same way for both. One `autk-grammar` node
then draws four views in its body, arranged by its `layout`: a map of each area's roads colored by their
minutes of sun, side by side, and under each map a histogram of its roads' minutes of sun. Each histogram is
linked to its map's roads by `links`, so brushing bars lights those roads.

> [!NOTE]
> **WebGPU required**
> Autark and the Shade package measure and draw on the graphics card, through WebGPU. Run this example in a
> Chromium-based browser (Chrome / Edge) on a machine with a working GPU stack.

## Pipeline overview

```mermaid
flowchart LR
  A[back-bay-data<br/>Back Bay PBF and its clock<br/>workspace: boston] --> B[back-bay-sun · Sun Steps<br/>where the sun stands]
  A --> C[back-bay-shade · Measure Shade<br/>minutes of sun along each road]
  B --> C
  D[loop-data<br/>Loop PBF and its clock<br/>workspace: chicago] --> E[loop-sun · Sun Steps<br/>where the sun stands]
  D --> F[loop-shade · Measure Shade<br/>minutes of sun along each road]
  E --> F
  C --> N[two-cities-sun<br/>two maps, two linked histograms]
  F --> N
```

The two rows are the same nodes with the same settings. Only what the loading node brings is different: the
area, its clock and its buildings.

## Data

`docs/examples/data/back_bay.osm.pbf` and `docs/examples/data/chicago_loop.osm.pbf` are OpenStreetMap
extracts (© OpenStreetMap contributors, ODbL 1.0) built by `scripts/build_example_pbfs.py`, the ones
examples 06 and 07 load.

## Step 1: Load each area in its workspace (`back-bay-data`, `loop-data`)

Each node loads its area's surface, parks, water, roads and buildings from the extract, then a point with a
`time_zone`, which is how the city brings its clock:

```json
"data": [
  {
    "type": "osm", "pbfFileUrl": "docs/examples/data/back_bay.osm.pbf",
    "queryArea": { "geocodeArea": "Boston", "areas": ["Back Bay"] },
    "outputTableName": "table_osm", "workspace": "boston",
    "autoLoadLayers": { "layers": ["surface", "parks", "water", "roads", "buildings"] }
  },
  {
    "type": "geojson", "outputTableName": "place", "workspace": "boston",
    "geojsonObject": { "type": "FeatureCollection", "features": [
      { "type": "Feature", "geometry": { "type": "Point", "coordinates": [-71.0807, 42.3503] },
        "properties": { "time_zone": "America/New_York" } }
    ] }
  }
]
```

Autark cuts every table of a [workspace](../USAGE.md#workspaces) to the first table's area, and the two areas
are about 1,400 km apart. So each has a workspace of its own, `boston` and `chicago`, and its tables stay in it
through the nodes below. Both can hold a table of one name, such as `table_osm_roads`.

To compare two other areas, change these two nodes, and the workspaces and titles that the last node names.

## Step 2: List where the sun stands (`back-bay-sun`, `loop-sun`)

**Sun Steps** makes a row for each step of the hours you pick: where the sun stands over the area in the middle
of the step, and how many minutes the step lasts. The **Widgets** tab of both nodes is set to:

| Widget | Here |
|---|---|
| Days | June solstice |
| Hours of each day | By the clock |
| Start by the clock | `07:00` |
| Length by the clock | 13 h |
| Step | 15 min |

Each node counts by the clock its area brings, so the hours are 7 AM to 8 PM in both cities.

## Step 3: Measure each road's minutes of sun (`back-bay-shade`, `loop-shade`)

**Measure Shade** looks at the city from the sun, step by step, on the graphics card. A place that a building
hides from the sun is in shade for as long as the step lasts. Both nodes measure `along` each road, in pieces
of 4 m at most, and give the road their average in `sun_minutes`. A road that OpenStreetMap holds as a single
point has no length, and so no minutes.

Every building part casts shade. A part stands as tall as the map draws it: at its OSM `height`, else its
`building:height`, else its `levels` at 3.4 m each, else its `building:levels` at 3.4 m each, or 6 m above its
base when it has none of them.

One node brings the whole area, so the **Grammar** tab names the buildings and the roads by their layers' tags:

```json
"compute": [{
  "type": "shade", "outputTableName": "shade",
  "layers": [{ "id": "buildings", "dataRef": "[!! input_0:table_osm_buildings !!]", "type": "buildings" }],
  "sun": { "dataRef": "[!! input_1 !!]" },
  "receivers": { "dataRef": "[!! input_0:table_osm_roads !!]" }
}]
```

The pass names no workspace. It runs in the one its tables came in, and the node hands the measured roads on
there, as the table `shade`, beside the layers the map draws.

## Step 4: Four views, arranged and linked (`two-cities-sun`)

The node takes an area on each of its two inputs. It draws every map and plot of its document, each in a pane
of its own, maps first. Its `layout` is a grid of two columns, 8 pixels apart, so the two maps sit side by side
on the first row and the two histograms under them:

```json
"layout": { "type": "grid", "columns": 2, "gap": 8 }
```

- Each map has an `id`, `back_bay` and `loop`, and names the workspace it reads. It draws the area's surface,
  parks, water and buildings, and the roads of `shade` colored by `sun_minutes` on one range, 0 to 780 minutes,
  so a color means the same in both maps.
- Each histogram, `back_bay_sun` and `loop_sun`, counts the same roads in 13 bars, one for each hour, and lets
  you brush them (`"events": ["brushX"]`). Back Bay's has one bar more, `unknown`, for its road that is a single
  point.
- `links` joins each histogram to its own map: a link names the plot as its `source` and the map as its
  `target`, and the layer it lights is the map's layer of the plot's table, its roads with their sun.

```json
"links": [
  { "source": "back_bay_sun", "target": "back_bay" },
  { "source": "loop_sun", "target": "loop" }
]
```

The node is 1120 by 900 pixels, so each of its four panes is about 556 by 446: each map shows its whole area,
and each histogram its bars with their labels.

## What you see

The two maps show each area's roads over its buildings, colored by their minutes of sun on the one range both
legends read, 0 to 780 minutes. Brushing bars of a histogram lights the roads they hold on its own map alone,
and picking a road selects its bar. Each map has its own menu, legend and R key, which reframes the map you
clicked last.

Back Bay's streets get more sun. On June 21 its 735 roads get 400 minutes of sun on average, and the Loop's
2,120 roads 375, about 25 minutes less. In both areas most roads spend an hour or more of the 13 in a
building's shade: 88% of Back Bay's and 93% of the Loop's.

Back Bay leads although its tallest bar is the first: 170 of its roads get less than an hour. Of those, 126 are
corridors inside buildings, which OpenStreetMap keeps among the roads.

## Going further

- [Example 6](06-back-bay-road-sunlight.md) asks how the sun on Back Bay's roads changes with its buildings,
  and [example 7](07-autark-gpu-shader.md) draws the Loop alone, its map and its histogram in a node each.
- [Several views](../USAGE.md#several-views) says what `layout` and `links` can do.
