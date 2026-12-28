---
name: vega-lite-views
description: >-
  Use this skill when reading, seeing or selecting in a Vega-Lite chart: what the chart shows, how
  it looks, which rows a person selected in it, or which rows to select in it for everyone. It
  says how the chart and its layers are named, what its output holds, which of its selections
  take rows by key values, what its picture shows, and how its interaction edges carry a
  selection to other views.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: vega
  curio-categories: view evaluate
---
## Vega-Lite views

### The chart and its layers

A {{template.label:curio.builtin/vis-vega}} node draws one chart from its spec, which node.read gives. The chart is the node's one view, so view.picture and view.select take no view for it. Its marks are drawn from its inputs, input_0, input_1 and so on, each the dataset named after its input circle; a spec or a layer that names none draws input_0. Its layers are the entries of the spec's "layer", each with its own mark, encoding and selections, known by their place in it. The charts of a package that draws with the same behavior, such as the Vega-Lite package's, are read the same way.

### What it hands on

A chart's output is the data it was given: node.output.read reads it as the canvas of the person you work for shows it, and node.read reads the spec that draws it.

### Its selections

A person selects in the chart through the selections its spec declares in "params", or in a layer's "params": a click picks marks by a point selection, and a drag draws an interval selection, a brush. The message of a person who selected carries the chart, the field that identifies its rows, the inputs they came on when the node has several, how many and their keys.

view.select selects rows in the chart for everyone by its key field: the "fields" of its point selection, such as "select": {"type": "point", "fields": ["zip"]}, in the spec's "params" or a layer's. Whether you name key values, a condition or the top rows, the selection is the key values of the rows they pick, never a brush. A chart whose selections are all intervals, or whose point selection has no "fields" and so matches rows by their position, has no field to name its rows by: view.select refuses it, and the fix is a point selection with "fields", which the {{agent.name:agent.curio.node-builder}} writes. A chart with several inputs selects and lights rows of its first input only.

### Its picture

view.picture shows the chart as the open tab of the person you work for draws it now, drawn by the chart's own view: its marks, axes, legend and titles over the results that tab holds, drawn smaller when the chart is large. Its amounts come from the rows, with node.output.read. What is written in the picture, such as an axis label, a title or a legend, and where it stands, is read off the picture. A chart that has drawn nothing yet has no picture.

### Its interaction edges

An Interaction edge on the chart's dot carries the chart's selection to the views it joins, and brings theirs to the chart. A linked chart shows the rows of the newest selection, made in it or in another view, in its column "interacted", "1" for a selected row and "0" otherwise, which its spec reads in a condition such as "datum.interacted === '1'", and any chart shows its own selection through the selection's name. A point selection with "fields" matches another view's rows by their values in those fields, one without them by position, and an interval by column name. A selection view.select makes lights the views linked to the chart too.
