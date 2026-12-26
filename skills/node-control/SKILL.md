---
name: node-control
description: >-
  Use this skill when writing or changing what a node runs. It says whether a node is controlled
  through code, through grammar or not at all, how Python code returns data to pass it on, how
  code reads each input through an input chip, a column chip or a layer chip, how a tuple hands on
  several values, what a grammar node hands on, and how a Vega-Lite spec reads its inputs: the
  first with no data field, another by naming its dataset.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
---
## How nodes are controlled

Nodes are uncontrollable, controllable through code (python or JavaScript) or controllable through grammar:

{{builtin.control}}

An output connection of a node can be connected to the input connection of different nodes.

To pass data forward from a node controllable through python code it is necessary to return it, for example:

```python
    variable1 = 123

    return variable1
```

To use incoming data in a node controllable through python code, read each input through its input chip: `{{inputs.chip:0}}` is the input on circle 0, `{{inputs.chip:1}}` the one on circle 1, and so on. Each input circle is its own variable, named after the circle, so the chip becomes `input_0`, `input_1`, ... when the node runs, and a node with two inputs can combine them like:

```python
    combining_previous_inputs = {{inputs.chip:0}} + {{inputs.chip:1}}

    return combining_previous_inputs
```

Where a column name is written, a column chip such as `{{inputs.chip:0.population}}` becomes the quoted name of that column of input_0. A table shows its index as its first columns, such as `borough` after `groupby('borough')`, but input_0 holds them as its index, not as columns: call `input_0.reset_index()` before reading one as `input_0['borough']`. A chip is code, never text: do not put an input chip inside a string or a comment. If the previous box outputs a tuple, its input is that tuple and can be indexed like any tuple.

An input that carries several layers, such as the tables an {{template.label:curio.builtin/autk-grammar}} node hands on, is read one layer at a time through a layer chip: `{{inputs.chip:0:table_osm_roads}}` becomes `curio_layer(input_0, "table_osm_roads", 0)`, that layer of input_0, a GeoDataFrame in python and a GeoJSON FeatureCollection in JavaScript, or, for a raster layer such as a heatmap, a rasterio dataset in python, and `{{inputs.chip:0:table_osm_roads.lanes}}` becomes the quoted name of a column of it. A dict of frames a node returns carries a layer per frame or raster, named after its key. An input that is one frame or raster with no layer name is that layer.

But if the previous node outputs a single data like, but not limited to, a dataframe or number or text, its input will contain that value, not an indexable list.

```python
    return {{inputs.chip:0}}
```

A node controllable through grammar passes its input on, except an {{template.label:curio.builtin/autk-grammar}} node that loads data or runs passes: it passes on the layers it loaded or computed, after its input's when its views or passes read them, and nothing when they are empty.

A {{template.label:curio.builtin/vis-vega}} node draws the DataFrame or GeoDataFrame the node before it returns, like:

```python
    import pandas as pd

    d = {'a': ["A", "B", "C", "D", "E", "F", "G", "H", "I"], 'b': [28, 55, 43, 91, 81, 53, 19, 87, 52]}
    df = pd.DataFrame(data=d)

    return df
```

A Vega-Lite spec with no data field draws the node's first input, input_0, which Curio fills in, so a spec that draws only it writes none. Rows belong to the node that makes the chart's table, so new ones are added there and never typed into a spec. The spec or a layer draws another input by naming its dataset, "data": {"name": "{{inputs.chip:1}}"}, or every input's rows stacked, "data": {"name": "{{inputs.stacked}}"}; the vega-lite-starter skill says more. For example we can connect the previous dataframe into this Vega-Lite grammar:

```json
{
  "$schema": "{{vega.schema_url}}",
  "mark": "bar",
  "encoding": {
    "x": {"field": "a", "type": "nominal", "axis": {"labelAngle": 0}},
    "y": {"field": "b", "type": "quantitative"}
  }
}
```
