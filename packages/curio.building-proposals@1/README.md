# `curio.building-proposals@1`: Building Proposals

Designs for new buildings, in a layer of buildings. **Stack Blocks** stands one
to six blocks on each outline you mark and gives the layer back with them, so
the nodes after it see the city with the proposal in it.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its node is under **Building Proposals** in the Tools panel's **Node
Catalog** dropdown.

## Node

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.building-proposals/stack-blocks` | Stack Blocks | A layer of buildings, a GeoDataFrame in any coordinate system, with a column that marks the outlines to build on and one that identifies each building. Of an input that holds several layers, the one whose chip the code names | The same layer, in the same coordinate system, with a row for each block in place of each marked outline |

## Stack Blocks

```
[ Buildings ] ──► [ Map Editor ] ──► [ Stack Blocks ] ──► [ Autark: a map of the proposal ]
                        │
                        └─────► [ Autark: the map you draw on, linked to the Map Editor ]
```

1. Connect the buildings to a [Map Editor](../../docs/USAGE.md#the-map-editor-node)
   and the Map Editor to an Autark map of its own, and link those two with an
   interaction edge. It draws and picks on that map alone, never on one after
   Stack Blocks.
2. In the Map Editor, add a property
   `design`, a number, 0 by default. Then draw an outline, or pick a building,
   and set its `design` to 1. Remove what stands in the way of an outline you
   drew.
3. Connect the Map Editor to Stack Blocks too, and Stack Blocks to a second map,
   which shows the proposal.
4. Give the blocks on the node's **Widgets** tab, where it opens.

Its code holds these settings and one call of `stack_blocks`, from the
package's module `building_proposals`. When the Map Editor hands on several
layers, write the chip of the one with the buildings, such as
`[!! input_0:buildings !!]`, in place of `input_0` there. [Example
46](../../docs/examples/46-manhattan-new-towers.md) does so.

### Settings

A block is a place in three lists, from the ground up: its height, its width
and its depth. Heights of `[15, 60]`, widths of `[100, 50]` and depths of
`[100, 40]` are a tower of 60 m on a podium of 15 m, half as wide as it and 40
percent as deep.

| Widget | Default | What it holds |
|---|---|---|
| Block heights, ground up (`heights`) | `[40]` | A height for each block, from 1 to 500 m, for one to six blocks. A first 0 keeps the outline's own height |
| Block widths (`widths`) | `[100]` | A width for each block, none above the one before it. A shorter list goes on with its last width, and an empty one leaves the blocks as wide as the outline |
| Block depths (`depths`) | `[100]` | The same for the depths |
| Widths and depths in (`sizes`) | `percent` | **percent**, from 10 to 100, of the outline's box along the layer's axes, the width from west to east. **meters**, 1 or more, along the outline's own sides, the width along the side nearest to west to east |
| Floor height (`floor_height`) | 3.4 m | What the floor area is counted by. An Autark map counts a level at 3.4 m too |
| Floor area wanted (`floor_area`) | 0 | 0 leaves the heights as you gave them. Above 0, they are stretched by one factor until each design holds that many square meters. A height kept from the outline stays |
| Mark column (`mark_column`) | `design` | Marks an outline's row when it is true, a number but 0, or a text but 0, false, no or off |
| Building id column (`id_column`) | `building_id` | Rows that share an id are parts of one building |
| Height column (`height_column`) | `height` | The top of a part above the ground, in meters |
| Base column (`base_column`) | `min_height` | The bottom of a part above the ground, in meters. Missing is 0, unless `min_level` or `building:min_level` says the part starts some levels up |

In meters, a size above the outline's own side keeps it whole: 500 for both is a
base that fills the lot.

A visitor of a dashboard can change the lists, the choice and the numbers.

### The blocks

- Each stands in the middle of the outline's box, cut to the outline, so a
  courtyard stays open and no block hangs over the one below it.
- A building of several parts is one outline: its marked parts that stand on
  the ground, joined. The blocks replace every marked part, those above the
  ground too.
- In an OpenStreetMap layer, buildings that touch share one `building_id`, so
  marking one marks them all. To build on it alone, pick it in the **Parts**
  menu of the Map Editor's form and set its `design` there.
- Several marked outlines each get the blocks. For two designs in one city,
  use two Stack Blocks nodes, one after the other, each with a mark column of
  its own.
- Meters are those of the UTM zone the layer lies in, whatever its own
  coordinate system.
- A block a map could not draw, such as one with a strip thinner than a
  centimeter, comes with its corners on the map's grid and without the strip.

### What it gives

Every other row comes as it was. Each block's row keeps the id and the other
columns of the building it replaces, and says:

| Column | What it holds |
|---|---|
| `min_height`, `height` | The block's own bottom and top above the ground, in meters |
| `design_block` | Its place in the design, from 1 on the ground |
| `design_height` | The design's total height, in meters |
| `design_floor_area` | The design's floor area, in square meters: the area of each block times its height over the height of a floor. A part of a floor counts as a part |

The three `design_` columns are empty in every other row, and hold the same
totals on each block of a design, so read them from one block and never add
them up. An id a layer gives to each part, such as `osm_id`, repeats on the
blocks of one building: the building's id and `design_block` tell them apart.
The node's output says the same totals, a line for each design.

A block is flat, so the columns of a roof, such as `roof:shape`, are empty in
its row: a map would draw the old roof on every block. Its other columns still
tell of the building that stood there, `building:levels` among them.

To color the blocks alone on an Autark map, color its layer by `design_block`
(`"getFnv": "design_block"`) and name each block's number in `colorMapDomain`,
such as `["1", "2"]`, or up to `"6"` where the number of blocks can change:
every other building is white.

A house of 40 by 30 m with heights of `[35, 17.5]`, widths and depths of
`[100, 50]` and floors of 3.5 m is 52.5 m tall. Its first block holds ten
floors of 1,200 m² and its second five of 300 m²: 13,500 m².

## Where it comes from

The blocks are those of
[`building-massing.ts`](https://github.com/urban-toolkit/autark/blob/12fb678011d/usecases/src/shared/building-massing.ts),
which Autark's pages of two papers share. In percent, Stack Blocks gives the
same shapes and heights. The papers:

Paper: Nivan Ferreira, Marcos Lage, Harish Doraiswamy, Huy Vo, Luc Wilson, Heidi Werner, Muchan Park, Cláudio Silva. [Urbane: A 3D framework to support data driven decision making in urban development](https://doi.org/10.1109/VAST.2015.7347636). IEEE VAST, 2015.

Paper: Fabio Miranda, Harish Doraiswamy, Marcos Lage, Luc Wilson, Mondrian Hsieh, Cláudio T. Silva. [Shadow Accrual Maps: Efficient Accumulation of City-Scale Shadows Over Time](https://doi.org/10.1109/TVCG.2018.2802945). IEEE Transactions on Visualization and Computer Graphics, 2019.

What Autark's module does not do: take a whole layer and give it back with its
columns, sizes in meters along the outline's own sides, a first block that
keeps the outline's own height, and floor areas. It keeps the parts of a
building apart in a first block that is as wide and as deep as the outline,
where Stack Blocks joins them.

## Skill

The package ships one skill for Curio's agents,
[`skills/building-proposals/SKILL.md`](skills/building-proposals/SKILL.md): how
to mark the outlines, wire the node and read what it gives. Every agent on a
dataflow that uses Building Proposals lists it, and a run that writes a Stack
Blocks node is handed it
([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

Curio installs the package's Python libraries with it: `geopandas`, `numpy`,
`pandas`, `pyproj` and `shapely`, which Curio's own nodes use too. Add it from
the Node Catalog.
