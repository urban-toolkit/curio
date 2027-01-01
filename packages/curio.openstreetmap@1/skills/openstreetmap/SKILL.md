---
name: openstreetmap
description: >-
  Use this skill when a dataflow uses OpenStreetMap (curio.openstreetmap@1) and a task loads,
  counts, ranks, measures, maps or edits a city's buildings: one row or one id for each building,
  its towers and podiums with their heights, buildings drawn too low because nobody mapped their
  height, or only the blocks of a neighborhood. It gives the OpenStreetMap Buildings node's two
  settings, the extracts it reads, what its rows hold, how to fill a missing height in, how a map
  and a Map Editor take the rows, and what each of its stops means.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's OpenStreetMap package, curio.openstreetmap@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: openstreetmap-buildings
---
## OpenStreetMap, OpenStreetMap Buildings

OpenStreetMap Buildings, `curio.openstreetmap/openstreetmap-buildings`, loads the buildings of an OpenStreetMap extract, an `.osm.pbf` file, with a row for each piece of a building and one id for each building. It has no input. Its code calls `read_buildings`, from the package's module `openstreetmap_buildings`, which a Python Computation node cannot import. That code is the node's whole content: a plan or a node.create gives it none, and names only the widgets whose values differ from the ones below.

An Autark node can load an extract's buildings too, and that is enough for a map that only shows them. There, buildings that touch share one `building_id`, and a building's outline stands at its full height beside its parts. Load with OpenStreetMap Buildings when a step counts, ranks, measures, edits or removes one building at a time.

### Its widgets

| Widget | Type | Default | What it holds |
|---|---|---|---|
| `extract` | text | empty | The path of the `.osm.pbf` file |
| `bounds` | number-list | `[]`, the whole extract | A box, `[west, south, east, north]` in degrees, longitudes west of Greenwich and latitudes south of the equator below 0. A building that reaches into it comes whole |

The extracts Curio ships are in `docs/examples/data/`: `manhattan.osm.pbf` (all of Manhattan), `lower_mnt.osm.pbf` (Lower Manhattan), `central_park_south.osm.pbf` (Manhattan around Central Park South), `back_bay.osm.pbf` (Boston), `chicago_loop.osm.pbf`, `chicago_downtown.osm.pbf` and `west_loop.osm.pbf` (Chicago), and `niteroi.osm.pbf` (Niterói). Give the whole path, `docs/examples/data/lower_mnt.osm.pbf`.

For another place, the file is one of these:

- a file on the computer Curio runs on, by its path;
- a file of a Data Catalog collection, whose call then takes the place of the widget: `return read_buildings(curio_load_collection("<id>"), bounds=[!! bounds !!])`.

An OSM PBF a person imported into the Data Catalog is neither: the catalog keeps its layers, which do not say which building a part belongs to. Say so, and ask for the file's path.

### What its rows hold

A GeoDataFrame in longitude and latitude (EPSG:4326). A piece is a part of a building, such as a tower or its podium, or what its parts leave of its outline.

- `building_id`: the building, the same for all its pieces and at every run, a text such as `way/1050341484` or `relation/11519473`.
- `osm_type` and `osm_id`: what OpenStreetMap draws the piece as, at `openstreetmap.org/<osm_type>/<osm_id>`. No two rows share both.
- `name`: the building's name, else its address, else empty.
- `height` and `min_height`: the piece's top and its base, in meters above the ground.
- `height_from`: `mapped` for a height OpenStreetMap gives, `levels` for one counted at 3.4 m a level.

Count by `building_id`, never by rows: `input_0["building_id"].nunique()`. A building is as tall as its highest piece, `input_0.groupby("building_id")["height"].max()`. Its pieces can stand over one another, so its ground is their joined area, `input_0.to_crs(input_0.estimate_utm_crs()).dissolve("building_id").area`, never the sum of theirs.

### A height that is missing

Where OpenStreetMap gives no height, `height` and `height_from` are empty, and the run prints how many pieces have none. The node leaves them so on purpose: the node after it decides. An Autark map draws such a piece 6 m tall above its base, however tall its neighbors are, so before a map, or a step on shade or views, fill the heights in with a Python Computation node, or leave those rows out, and tell the person which. A height is counted from the ground, so one filled in stands on the piece's `min_height`:

```python
buildings = input_0.copy()
missing = buildings["height"].isna()
buildings.loc[missing, "height"] = buildings.loc[missing, "min_height"] + buildings["height"].median()
buildings.loc[missing, "height_from"] = "estimated"
buildings.metadata = {"layerType": "buildings"}
return buildings
```

### In a map and a Map Editor

An Autark node draws the rows as buildings, each piece from its base to its top. Fill the heights in first to color by them: the map colors a piece with none as the 6 m it draws.

```json
{"map": {"layerRefs": [{"dataRef": "[!! input_0 !!]", "layerType": "buildings", "title": "Height (m)", "getFnv": "height", "legend": true, "isPick": true, "selectFields": ["building_id"]}]}}
```

A Map Editor's `key` is `building_id`, whose ids are texts: `{"op": "remove", "ids": ["way/1050341484"]}` takes a whole building out, and leaves a neighbor that touches it. An edit of one piece names its `osm_id` too: `{"op": "set", "where": "building_id == 'relation/11519473' and osm_id == 286032709", "column": "height", "value": 200}`.

### When it stops

- *No extract is named*: give `extract` a path.
- *There is no extract at*: the path is misspelled, or the file is not on the computer Curio runs on.
- *The collection gives ... files*: hand it the row of one of them, such as `curio_load_collection("<id>").iloc[[0]]` for the first.
- *The extract holds no buildings*, or *No building of the extract reaches into the box*: another extract, or a box inside this one.
- *bounds is four numbers in degrees*: the order is west, south, east, north, so with longitudes below 0 the first number is the lower one.

*Left out, since their edges cross or are not all in the extract* is no stop: the run names shapes that OpenStreetMap, or whoever cut the extract, left unfinished.
