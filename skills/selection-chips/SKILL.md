---
name: selection-chips
description: >-
  Use this skill when a node's code works on the rows a user selects in a view, by a brush or a
  click in a Vega-Lite chart or by a pick or a brush in an Autark map or plot, or on the tiles of
  a photo a user selects on a map. It says how a selection tag names its view and the column that
  identifies its rows, how dataflow.read lists the tags, and how code places a tag's reference to
  read the selected ids.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: code data-export data-summary edit-features vega autk-grammar
---
## Selection tags

A selection tag gives a node's code the rows selected in a view: a brush or a click in a {{template.label:curio.builtin/vis-vega}} chart, or a pick or a brush in an {{template.label:curio.builtin/autk-grammar}} map or plot. A tag belongs to the node whose code reads it, and names the view and the column whose values identify the view's rows, such as osm_id or building_id. Only the user adds one, in that node's Widgets tab once the view has run. dataflow.read lists each node's tags under "selections", each with its view, its column and how many ids it holds.

The node's code places a tag's reference where its ids are used: `{{selections.reference:picked}}` for the tag named picked. A run replaces it with the list of the selected rows' ids, each once, empty when nothing is selected, so the code reads the rows of its input that hold them in that column:

```python
    rows = {{inputs.chip:0}}
    picked = {{selections.reference:picked}}

    return rows[rows["osm_id"].isin(picked)]
```

On a map whose basemap has "isPick" the user selects tiles, by tile_id, for `curio_load_tiles({{inputs.chip:0}}, tiles={{selections.reference:tiles}})`. Their tag needs no run of the map: until it is there, write tiles=None and ask the user for it.

A tag holds at most {{selections.id_cap}} ids: a run that reads one whose view selected more fails. Never place a reference to a tag the node does not have, and never type the ids into the code in its place.

An agent's selection in a view (view.select) is that view's selection too: a tag on the view takes its ids from the asker's tab. node.output.read with selected: true reads the rows of an agent's selection; no tool reads a tag's ids.
