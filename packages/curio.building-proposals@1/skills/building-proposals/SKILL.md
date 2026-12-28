---
name: building-proposals
description: >-
  Use this skill when a dataflow uses Building Proposals (curio.building-proposals@1) and a task
  designs, sizes, compares or measures a new building: a tower on a drawn outline or in place of a
  building, its setbacks, more floors on a building, its total height or floor area, or two towers
  of one floor area. It gives the Stack Blocks node's settings, how a Map Editor marks the outlines
  to build on, how to wire the node before a map and into scenarios, how to read the columns it
  adds, and what each of its stops means.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Building Proposals package, curio.building-proposals@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: stack-blocks
---
## Building Proposals, Stack Blocks

Stack Blocks, `curio.building-proposals/stack-blocks`, stands one to six blocks on each building outline a column marks, and gives the layer of buildings back with them. Its code calls `stack_blocks`, from the package's module `building_proposals`, which a Python Computation node cannot import: a design of blocks is always a Stack Blocks node. That code is the node's whole content. A plan or a node.create gives it none, and names only the widgets whose values differ from the ones below.

### What it takes

- One layer of buildings, a GeoDataFrame, in any coordinate system it names: longitude and latitude, a UTM zone or a map's own. Meters are worked out from where the layer lies. An input of several layers stops it: wire a Python Computation node between that returns the one with the buildings, such as `return [!! input_0:buildings !!]`.
- A mark, in the column `design`: 1 on each outline to build on, 0 or nothing on every other row. True and a text such as `yes` mark too; `no`, `false` and `off` do not.
- An id, in the column `building_id`. The marked rows of one id are one building: its parts on the ground, joined, are the outline, and the blocks replace all of them, those above the ground too.
- `height` and `min_height`, a part's top and base above the ground in meters, where the layer has them. A missing `min_height` is 0, unless `min_level` or `building:min_level` says the part starts some levels up.

### Mark the outlines in a Map Editor

Wire the buildings into a Map Editor and the Map Editor into Stack Blocks. The Map Editor's call draws an outline or picks a building, and marks it:

```python
return curio_edit_features(input_0, [
    {"op": "remove", "ids": [3]},
    {"op": "add", "id": 5, "geometry": {"type": "Polygon", "coordinates": [[[500004, 5000027], [500040, 5000027], [500040, 5000057], [500004, 5000057], [500004, 5000027]]]}, "values": {"design": 1}},
    {"op": "set", "ids": [2], "column": "design", "value": 1},
], key="building_id")
```

- For a person to draw or pick outlines, the Map Editor needs an Autark map of its own: a data edge from the Map Editor to that map, and an interaction edge between the two. The map after Stack Blocks is not one. Wire it whenever you add a Map Editor for outlines.
- An outline drawn over a building leaves it standing: remove what is in the way, as building 3 is here.
- `set` by `building_id` marks every row with that id, and the blocks replace them all. In an OpenStreetMap layer from an Autark node, buildings that touch share one `building_id`, so that is a whole row of houses. To build on one of them, mark it by its `osm_id` too: `{"op": "set", "where": "building_id == 7 and osm_id == 72", "column": "design", "value": 1}`. A row left without the mark stays as it is.
- Every marked outline gets the same blocks. For another design elsewhere in the city, wire a second Stack Blocks after the first, and mark its outlines in a column of their own, named in its `mark_column`.

### Its widgets

A block is a place in three lists, from the ground up.

| Widget | Type | Default | What it holds |
|---|---|---|---|
| `heights` | number-list | `[40]` | The height of each block, 1 to 500 m. They say how many blocks there are, one to six. A first 0 keeps the outline's own height |
| `widths`, `depths` | number-list | `[100]` | The size of each block, none above the one before it. A shorter list goes on with its last size, and an empty one leaves the blocks as wide, or as deep, as the outline |
| `sizes` | choice | `percent` | `percent`, 10 to 100, of the outline's box along the layer's axes, the width from west to east; or `meters`, 1 or more, along the outline's own sides, the width along the side nearest to west to east |
| `floor_height` | number | 3.4 | The height of a floor in meters, which the floor area is counted by |
| `floor_area` | number | 0 | Above 0, the square meters of floor each design is to hold: the heights given are stretched by one factor until it does. A height kept from the outline stays |
| `mark_column`, `id_column`, `height_column`, `base_column` | text | `design`, `building_id`, `height`, `min_height` | The layer's columns, where they have other names |

- A tower of 60 m on a podium of 15 m: `heights` `[15, 60]`, `widths` `[100, 50]`, `depths` `[100, 50]`.
- Three more floors on a building as it stands: mark it, `heights` `[0, 10.2]`.
- A tower of 25 by 40 m on a lot turned against the map: `sizes` `meters`, `widths` `[25]`, `depths` `[40]`. In percent the box runs along the map's axes, so on such a lot it cuts corners off. A size above the lot's own side keeps it whole: `widths` `[500, 25]`, `depths` `[500, 40]` is that tower on a base that fills the lot.
- A wide and a slender tower with the same floor area: the same `floor_area` in both, and other `widths` and `depths`. The heights follow.

A block stands in the middle of the outline's box, cut to the outline, so a courtyard stays open. None is wider or deeper than the one below it: a tower that widens as it rises is not a design it makes.

### Wire it into a map and into scenarios

An Autark node after it draws the layer as buildings. Color it by `design_block` and name each block's number in `colorMapDomain`, here for a design of two: only the blocks have a color, and every other building is white. A block whose number is not named is white too, so name them up to `"6"` when the number of blocks can change, as on a dashboard. Without the numbers, the map reads the other buildings' empty cells as 0 and colors them too.

```json
{"map": {"layerRefs": [{"dataRef": "[!! input_0 !!]", "layerType": "buildings", "title": "Block", "getFnv": "design_block", "colorMapDomain": ["1", "2"], "legend": true, "isPick": true, "selectFields": ["building_id"]}]}}
```

To compare designs, give each scenario's box its own Stack Blocks, and its own Map Editor when the outlines differ, all fed by the same buildings. What measures the city, such as its shade or its views, takes each scenario's layer as it takes the city's.

### Read what it gives

The layer in its own coordinate system, every other row as it came, and in each marked outline's place a row for each block, with the id and the other columns of the building it replaces, and:

- `min_height` and `height`: the block's own bottom and top above the ground. The block itself is `height` minus `min_height` high.
- `design_block`: its place in the design, from 1 on the ground.
- `design_height`: the design's total height in meters.
- `design_floor_area`: the design's floor area in square meters, the area of each block times its height over `floor_height`, a part of a floor counted as a part.

A block is flat, so the columns of a roof (`roof:shape` and the like) are empty in its row. Its other columns still tell of the building that stood there, `building:levels` among them: a design's floors come from `design_floor_area` and never from those.

The three `design_` columns are empty in every other row. Each block of a design holds the same totals, so read them from its first block and never add them up:

```python
first = input_0[input_0["design_block"] == 1]

return first[["building_id", "design_height", "design_floor_area"]].reset_index(drop=True)
```

An id a layer gives to each part, such as `osm_id`, repeats on the blocks of one building. `building_id` and `design_block` tell the blocks apart. The node's output says each design's blocks, height and floor area in a line.

### When it stops

- *The layer has no column design* or *No outline is marked*: nothing says where to build. Mark an outline in the Map Editor above it, or name the column that marks it in `mark_column`.
- *The layer has no column building_id* or *A marked outline has no building_id*: the blocks would carry no id. A Map Editor writes the id of an area it adds in its `key` column, so give its call `key="building_id"`, or name the column that holds the ids in `id_column`.
- *no area of it stands on the ground*: the marked rows are all above the ground, or lines or points. Mark the building's parts on the ground too, or draw the outline as an area.
- *is wider than the block below it*, or *deeper*: lower that size, or raise the one before it in the list.
- *has nothing to stand on*: the block fits into a courtyard, or between the arms of an outline. Make it wider or deeper.
- *is to keep the outline's own height*: a first height of 0, on an outline with none, or with parts of several heights. Give the first block a height.
- *To hold ... square meters of floor*: with these widths and depths a block would be under 1 m or over 500 m high. Change the floor area or the sizes.
- *The input holds several layers*: wire in the buildings alone, as above.
- *The layer names no coordinate system*: say which it is in the node that makes the layer, with `set_crs`.
