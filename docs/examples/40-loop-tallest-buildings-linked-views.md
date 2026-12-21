# Example: Where are the Loop's tallest buildings?

Which buildings tower over Chicago's Loop, and where do they stand? A `Python Computation` node loads
SCOUT's buildings of the Loop, with their heights, from the Data Catalog and keeps those at least as
tall as its **Minimum height** slider, the tallest first. A `Vega-Lite` node charts their heights and
an `autk-grammar` node draws the buildings in 3D. The chart and the map are linked by the buildings'
id: a click on a bar lights its building on the map, and a pick on a building lights its bar. The
slider, the chart and the map are pinned to the dataflow's dashboard, where anyone with its link can
move the slider.

> [!NOTE]
> **WebGPU required**
> Autark relies on WebGPU. Run this example in a Chromium-based browser (Chrome / Edge) on a machine
> with a working GPU stack.

## Pipeline overview

```mermaid
flowchart LR
  T[tall-buildings · Python<br/>buildings at least the minimum height] --> C[height-chart · Vega-Lite<br/>heights, the tallest first]
  T --> M[building-map · autk-grammar<br/>the buildings in 3D]
  C <-.-> M
```

Both views read the Python node's output, so its rows are the ones the server holds. The dotted edge
is an interaction edge: it carries selections between the two views, never data.

## Data

- `data.scout.loop-buildings`, in the Data Catalog: SCOUT's 123 buildings of the Chicago Loop, from
  SCOUT (urban-toolkit/scout), as footprints with a `height` in meters and a `building_id` from 0 to
  122. 81 of them are 7 m tall, and the tallest reach 234 m.

## Step 1: Load the buildings and keep the tall ones (`tall-buildings`)

The node loads the dataset by its id, as example 24's loader does, and keeps the buildings at least as
tall as its `min_height` widget, the tallest first, a tie in height by `building_id`. It marks the
frame as buildings, so an Autark map raises each footprint to its height.

```python
# SCOUT's Chicago Loop buildings, with their heights in meters.
buildings = curio_load_data("data.scout.loop-buildings")

# The buildings at least as tall as the minimum height, the tallest first.
tall = buildings[buildings["height"] >= [!! min_height !!]]
tall = tall.sort_values(["height", "building_id"], ascending=[False, True], ignore_index=True)

# Mark the frame as buildings, so an Autark map extrudes each footprint
# to its height.
tall.metadata = {"layerType": "buildings"}
return tall
```

The widget is a slider, **Minimum height**, from 0 to 230 m in steps of 10 m, at 100 m to start
with. A run writes its value where the code reads `[!! min_height !!]`. At 230 m, its most, the four
tallest buildings remain.

## Step 2: The heights, the tallest first (`height-chart`)

A bar per building, sorted by height. The point selection `pick` names `building_id` in its `fields`,
so a click on a bar selects that building by its id, the selection the interaction edge carries to
the map. A bar turns red when it is picked, and when a pick on the map marks its row as
`interacted`.

```json
{
  "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
  "params": [{ "name": "pick", "select": { "type": "point", "fields": ["building_id"] } }],
  "mark": { "type": "bar", "cursor": "pointer" },
  "encoding": {
    "x": { "field": "building_id", "type": "nominal", "sort": "-y", "title": "Building" },
    "y": { "field": "height", "type": "quantitative", "title": "Height (m)" },
    "color": {
      "condition": [
        { "param": "pick", "empty": false, "value": "#e45756" },
        { "test": "datum.interacted === '1'", "value": "#e45756" }
      ],
      "value": "#4c78a8"
    }
  }
}
```

## Step 3: The buildings in 3D (`building-map`)

The map draws its input, the buildings, raised to their heights and colored by height on a fixed
scale from 0 to 240 m, so a building keeps its color whatever the minimum height. Its layer picks,
and `selectFields` names `building_id`, so a double click on a building selects it by its id. A
building the chart picks lights in the map's `highlightColor`, the chart's red.

```json
"map": {
  "highlightColor": "#e45756",
  "layerRefs": [
    {
      "dataRef": "[!! input_0 !!]",
      "isPick": true,
      "selectFields": ["building_id"],
      "getFnv": "height",
      "getFnvType": "quantitative",
      "colorMapInterpolator": "interpolateViridis",
      "colorMapRange": [0, 240],
      "title": "Building height (m)"
    }
  ]
}
```

## The dashboard

The three nodes are pinned to the dashboard: **Share → Open dashboard** opens it. The Python node's
tile shows its **Minimum height** slider in place of its code, in a column on the left, and the chart
and the map stand beside it. Moving the slider runs the Python node on the server with the new
value, and the chart and the map draw the buildings it keeps. A viewer's change never changes the
dataflow or its saved outputs.

## What you see

At 100 m the node keeps 37 of the 123 buildings. The chart's tallest bars are buildings 3 and 68, at
234 m, then 23 and 85, at 230 m, and 0, at 203.61 m; the shortest it keeps is building 44, at 101 m.
The map draws the 37 buildings in 3D, from purple to yellow as they rise, under a legend titled
"Building height (m)" that runs from 0 to 240. A click on building 3's bar turns it red and lights
building 3 on the map, and a double click on a building on the map turns its bar red. On the
dashboard, the slider at 230 m leaves the four tallest buildings, 3, 68, 23 and 85, in the chart and
on the map; at 0 m all 123 show.

## With the agents

The **View Analyst** works with the chart, the map and the dashboard, the **Node Builder** with the
Python node's settings, and the **Evaluator** tests what the dataflow made. All three are in the
**Agent palette**, ready to drag onto a node or onto the canvas, and each one's chat opens from its
badge.

1. **What the chart shows.** Dropped on the chart and asked which buildings it shows, the View
   Analyst reads the chart's data, the 37 buildings of 100 m or more, and looks at the chart as your
   tab draws it. Its chat shows you the picture it saw, which only you see, and its answer names
   buildings 3 and 68, at 234 m, as the tallest.
2. **The 20 tallest, selected.** Asked to select the 20 tallest buildings in the chart, it selects
   them from your results, for everyone in the dataflow. Its change lands at once, with its
   **Undo**: their bars turn red, the map lights the same buildings, and every tab of the dataflow
   shows the selection, under a badge that names the agent and who asked. Buildings 36 and 78 are
   both 140.8 m tall; the chart lists 36 first, so the 20 end at building 36.
3. **The dashboard.** Asked to pin the minimum height, the chart and the map, it pins the three
   nodes to the dashboard, each where it stood. Asked to try the minimum height at 230 m and at
   0 m, it runs the dashboard as a visitor's move of the slider does and says what the chart and the
   map show: 4 buildings at 230 m, all 123 at 0 m. A try keeps nothing, so the dashboard opens at
   100 m, on its 37 buildings.
4. **The minimum height, set.** With **Run stale nodes automatically** on in the **View** menu, the
   Node Builder, dropped on the Python node and asked to set the minimum height to 200 m, sets its
   slider, and your tab runs the node, the chart and the map again: buildings 3, 68, 23, 85 and 0
   remain.
5. **The Python node, tested.** Asked whether the dataflow finds where the Loop's tallest buildings
   stand, the **Evaluator** on the canvas tests the Python node first. It tries the node on the
   server as it is, at 100 m, then at its slider's two ends, each time with two checks on what the
   node makes: every height is there and at least the minimum height. The node keeps 37 buildings
   as it is, all 123 at 0 m and the 4 tallest at 230 m. The Evaluator reads the chart's and the
   map's data only to see that both draw the node's rows. Its answer opens with what it ran and
   what failed, and ends with a report card: the verdict, Right, and a row for each try, its checks
   all passed. A try keeps nothing, so the slider still reads 100 m.
