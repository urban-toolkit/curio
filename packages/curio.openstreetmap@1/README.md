# `curio.openstreetmap@1`: OpenStreetMap

OpenStreetMap's data from an extract, an `.osm.pbf` file. Its one node,
**OpenStreetMap Buildings**, loads the buildings: one id for each building, and
the pieces it stands as, each with its height and its base in meters.

Once the package is in a dataflow (**Add to project** in the Node Catalog
drawer), its node is under **OpenStreetMap** in the Tools panel's **Node
Catalog** dropdown.

## Node

| Canonical id | Label | Input | Output |
|---|---|---|---|
| `curio.openstreetmap/openstreetmap-buildings` | OpenStreetMap Buildings | None: it loads the extract its widget names | A GeoDataFrame in longitude and latitude (EPSG:4326), one row for each piece of a building |

## Settings

The node's **Widgets** tab holds its settings:

| Widget | Default | What it sets |
|---|---|---|
| Path of the extract (`extract`) | empty | The `.osm.pbf` file to read |
| Box: west, south, east, north (`bounds`) | `[]`, the whole extract | Four numbers in degrees, such as `[-74.013, 40.702, -74.007, 40.708]`. Every building that reaches into the box is kept whole |

The extract can be:

- **One that comes with Curio,** by its path, such as
  `docs/examples/data/lower_mnt.osm.pbf`.
  [`build_example_pbfs.py`](../../scripts/build_example_pbfs.py) builds them.
- **A file on your computer,** when Curio runs on it: its path from the folder
  you started Curio in.
- **A file of a collection** in your Data Catalog, which a storage source's
  [`files` resource](../../docs/DISCOVERY-CATALOG.md#workflows) gives. In the
  **Code** tab, write the collection in place of the widget:

  ```python
  return read_buildings(curio_load_collection("<id>"), bounds=[!! bounds !!])
  ```

This node cannot read an `.osm.pbf` you import or drop on the canvas. The Data
Catalog keeps
[its layers](../../docs/DATA-CATALOG.md#multi-layer-imports-osm-pbf-and-geopackage),
which do not say which building a part belongs to, and not the file.

## Output

| Column | What it holds |
|---|---|
| `building_id` | The building, the same for all its pieces and at every run: `relation/<id>` of the building relation that lists its outline, else the outline's own, `way/<id>` or `relation/<id>` |
| `osm_type`, `osm_id` | What OpenStreetMap draws the piece as, `way` or `relation` and its number. No two rows share both |
| `name` | The building's name, else its address |
| `height`, `min_height` | The piece's top and its base, in meters above the ground |
| `height_from` | `mapped` for a height OpenStreetMap gives, `levels` for one counted from its levels, 3.4 m each |

An [Autark map](../../docs/USAGE.md#autark-node) draws the rows as buildings,
each piece from its base to its top. A
[Map Editor](../../docs/USAGE.md#the-map-editor-node) edits them by
`building_id`, the whole building at once, or one piece by its `osm_id`.

### Heights that are missing

A height that OpenStreetMap does not give is empty, and so is its
`height_from`. The node prints how many pieces have none. **The next node
decides what they are:** an Autark map draws such a piece 6 m tall above its
base, whatever stands around it. To fill them in first, connect a **Python
Computation** node, which here gives each the median height of the others:

```python
buildings = input_0.copy()
missing = buildings["height"].isna()
buildings.loc[missing, "height"] = buildings.loc[missing, "min_height"] + buildings["height"].median()
buildings.loc[missing, "height_from"] = "estimated"
buildings.metadata = {"layerType": "buildings"}
return buildings
```

## Which pieces a building has

OpenStreetMap draws a building as an *outline*, and can draw *parts* of it on
the same ground, each with a height of its own: a tower, its podium, a roof on
top.

- **A part** belongs to the outline of the building relation that lists it,
  wherever that outline is, else to the smallest outline that holds it, nine
  tenths of it or more. What a relation lists as a part beside an outline is a
  part too when it is tagged as a building. A part with no outline, such as a
  shop across two buildings, is a building of its own.
- **It describes the ground under it** when it has a height and starts below the
  outline's roof. One that starts at most 1 m below the roof stands on the
  building.
- **The outline keeps the ground that no part of its own describes,** at its own
  height. Strips narrower than 2 m go, and so does an outline with nothing left.
- **An outline with no height** keeps that ground with none. So does one as tall
  as a part that describes it, within 0.1 m: that height is the part's.
- **A part with no height** goes: its ground stays its outline's.

Pillars (`man_made=pillar`) and what lies under the ground
(`location=underground`) are left out, and so is a shape whose edges cross or are
not all in the extract, which the node names.

The heights are read as Curio reads them everywhere: `height`, else
`building:height`, else 3.4 m a level of `levels` or `building:levels`, and the
base from `min_height`, else 3.4 m a level of `min_level` or
`building:min_level`, else the ground. A value that is no number, such as
`4.0;11.6`, counts as none.

## Limits

- The buildings are as good as the extract. Where people have mapped few
  heights, most pieces have none.
- An extract cut at a box holds the buildings on its edge as they were cut.
- The node reads the whole extract, for a box too. Cut the extract of a state or
  a country down to its city first.

## Skills

The package ships one skill for Curio's agents,
[`skills/openstreetmap/SKILL.md`](skills/openstreetmap/SKILL.md): when to load
buildings with this node, what its rows hold, and what to do with a missing
height. Every agent on a dataflow that uses the package lists it, and a run that
writes the node is handed it
([a package's skills](../../docs/NODE-CATALOG.md#6-the-manifest)).

## Setup

Curio installs the package's Python libraries with it: `osmium`, which reads the
extract, `geopandas`, `numpy`, `pandas` and `shapely`. Lower Manhattan's extract,
5 MB with 20,607 buildings, takes 2 seconds and about 250 MB of memory.
