---
name: trips
description: >-
  Use this skill when a dataflow uses Trips (curio.trips@1) and a task asks which taxi rides, shared
  bikes, flights or other journeys start in a place, end there, or go from one place to another, or
  writes, wires, sets, fixes or reads its Match Trips node. It gives the two tables the node takes,
  how a row of a layer asks for journeys by a place, a drawn region, an arrow or all of them, the
  columns of its three tables, how to count, chart and map what each query takes, what each of its
  messages asks for, and what the counts do not say, also when nobody names the package.
license: MIT
compatibility: Written for Curio's agents, on a dataflow that uses Curio's Trips package, curio.trips@1.
metadata:
  author: curio
  version: "1.0.0"
  curio-templates: match-trips
---
## Trips and Match Trips

Its one node, `curio.trips/match-trips`, takes a table of trips and layers of shapes, and gives the trips that each query takes: those with an end in one of its places, and those along one of its arrows. It knows no city and no amount: it hands every column of the trips on. A Python Computation node cannot call its function, `match_trips`, and none should search for the area that holds a point or join the two ends itself: the step is always a Match Trips node.

### Wire it

| Circle | What |
|---|---|
| 0, the top one | the trips: one table, a row for each |
| 1 | the layers: a dict of tables, each under its name, or one table |

Keep the node's call as it is, and name the trips' columns in its widgets, with node.settings.write:

| Widget | Type | Default | What it holds |
|---|---|---|---|
| `trip` | text | `trip` | the column with the trip's id, which no other trip has |
| `start` | list of texts | `["start_lon", "start_lat"]` | two columns, the longitude and then the latitude, in degrees, or one, the name of the place |
| `end` | list of texts | `["end_lon", "end_lat"]` | the same of its end |

Set the widgets to the table's own names rather than rename its columns. When a table has both the coordinates and the names of its stations, take the coordinates: a drawn region then finds each end where it is.

Leave trips out before the node, by day, hour, distance or price, in a Python Computation node on circle 0. Its queries all see the trips that are left.

### Ask

The columns of a layer say what each of its rows is. A table with none of `place`, `query` and `counts` is left alone, such as a city's border.

| To ask for | The row has |
|---|---|
| the trips of a place | `place`, its name, and `query`, the query's name |
| the trips of a region that has no name | its shape and `query`, with no `place` |
| the trips from one place to another | `query`, `start_place` and `end_place`, or a line drawn from inside the first to inside the second |
| every trip, beside other queries | `query`, and `counts` set to `all`. It needs no shape |

- **`counts` says which end has to lie there:** `start`, `end` or `either`, which an empty one means.
- **Rows with one `query` ask together,** in one layer or in several, and a trip that several of them take counts once. So a group of neighborhoods is one name on each of their rows.
- **With no `query` anywhere,** there is one query, `All trips`.
- The layer with the `place` names is where every end is looked up, so hand on all the places, those that ask for nothing too, with `query` empty.

A loading node that asks about two of its places:

```python
places = curio_load_data("<the dataset of the areas>").rename(columns={"<its name column>": "place"})
places["query"] = places["place"].where(places["place"].isin(["<one>", "<another>"]))
return {"places": places}
```

**To let a person draw the questions,** put a Map Editor between that node and circle 1, with two new layers: `regions`, of polygons, with the properties `query` (text) and `counts` (a choice of `either`, `start` and `end`, whose default is `either`), and `arrows`, of lines, with `query`. Both can stay empty. Keep the default of `counts`: by that column the node knows a region that has no query yet, and an arrow can start or end in it.

### Read what it gives

A dict of three tables, each by its key: `[!! input_0:matches !!]`.

- `matches`, a row for each trip that a query takes: `match`, an id of its own; `query` and `number`, the query's name and its number from 1; `starts_here` and `ends_here`, whether the query takes the trip by its start and whether by its end; then the trip's columns, with `start_place` and `end_place`.
- `trips`, all the trips that came in, with `start_place` and `end_place`, empty where an end lies in no place.
- `queries`, a row for each query: `query`, `number`, how many `trips` it takes, `counts`, the end it asks about (`start`, `end` or `either`), and its outlines and arrows as lines. Where `counts` is `start`, say nothing of the trips that end there: they were not asked for. The same goes for `end` and those that start there.

Which one to count in:

- What starts in a query's places against what ends there: the sums of `starts_here` and of `ends_here` in `matches`, by `query`.
- Every place of the city, asked about or not: the rows of `trips`, by `start_place` or by `end_place`.
- **Never add up the rows of `matches` over several queries as so many trips.** A trip has a row for each query that takes it. Count its different ids.
- When the table is a sample, say so, and divide a count by the sample's share for an estimate.

How many trips start in each query's places for every 100 that end there:

```python
matches = [!! input_0:matches !!]
ends = matches.groupby(["number", "query"], as_index=False)[["starts_here", "ends_here"]].sum()
ends["starts_for_100_ends"] = 100 * ends["starts_here"] / ends["ends_here"].where(ends["ends_here"] > 0)
return ends
```

### Draw it

- A Vega-Lite chart reads one table and no dict, so put a Python Computation node between, such as `return [!! input_0:matches !!]`, and count there: a city's trips are too many rows for a page.
- Color by `query` in every chart and map, in the order of `number`, so a query keeps its color.
- A map of the ends needs points: `gpd.GeoDataFrame(table, geometry=gpd.points_from_xy(table["start_lon"], table["start_lat"]), crs=4326)`, one layer for the starts and one for the ends. Draw a few thousand by a seed, or count them in cells.
- `queries` draws over them as lines. A query of every trip has none.
- `match` names one row and no other: pick by it, or by `start_place` and `end_place`, which are empty in some rows, so fill them first.

### What a count does not say

- It counts trips, and not people or vehicles. Few starts can mean few vehicles to take, or few people who look for one: the table cannot tell which.
- An arrow says where trips start and end, and not the way they take.
- An end that lies in two places belongs to the first, in the order of the rows. Where outlines overlap, their order decides.
- With few trips a ratio swings: with 50 starts and 100 ends it is right to about a third.

### Its messages

- *The trips have no column ...*: set `trip`, `start` and `end` to the names the message lists.
- *Two trips have the id ...*: name another column, or number the trips where they are loaded.
- *... hold no longitude from -180 to 180 and latitude from -90 to 90*: the columns hold meters or text. Turn them into degrees in the node that loads them.
- *No trip has its start in any of the places*: most often the latitude is named first. Or the places are those of another city.
- *An arrow of ... ends in no place*: draw it again from inside a place or a region to inside another, or name the two in `start_place` and `end_place`.
- *A row of ... has neither a place nor an area*: give it one, or set its `counts` to `all`.
- *Places with no shape*: nothing is wrong with the node. No end can be found in them.
- *No row of a layer has a query*: every trip is taken. To ask about a place, write a `query` on its row.
- *The layer ... has no coordinate system*: set it where the layer is made, with `set_crs`.
