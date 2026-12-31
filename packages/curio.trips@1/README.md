# `curio.trips@1`: Trips

Which trips start in a place, which end in it, and which go from there to
another? This package asks a table of trips by their two ends: taxi rides,
shared bikes, flights.

It has one node, **Match Trips**, `curio.trips/match-trips`. It works on the
trips of any city, and it hands every column of theirs on.

Paper: Nivan Ferreira, Jorge Poco, Huy T. Vo, Juliana Freire, Cláudio T. Silva. [Visual Exploration of Big Spatio-Temporal Urban Data: A Study of New York City Taxi Trips](https://doi.org/10.1109/TVCG.2013.226). IEEE Transactions on Visualization and Computer Graphics, 2013.

The paper's system, TaxiVis, asks for trips with clicks, drawn regions and
arrows on a map. The rule here is that of Autark's TaxiVis, which rebuilds it.
[`sources/SOURCE.json`](sources/SOURCE.json) names its files and commit, and
what is different here.

## What the node takes

**On its first circle, the trips:** one table with a row for each. The widgets
name its columns:

| Widget | Default | What it names |
|---|---|---|
| **Trip** (`trip`) | `trip` | The column with the trip's id, which no other trip has |
| **Start** (`start`) | `["start_lon", "start_lat"]` | Where it starts: two columns, the longitude and then the latitude, in degrees, or one, the name of the place |
| **End** (`end`) | `["end_lon", "end_lat"]` | The same of where it ends |

A trip that lacks one of its ends is kept, and counts by the other.

**On its second circle, layers of shapes:** a dict of tables, each under its
name, or one table, in any coordinate system. The columns say what each row is:

| Column | What it says |
|---|---|
| `place` | The name of an area that ends can lie in |
| `query` | The name of the query that the row asks for. Rows with one name ask together, in whatever layer they are, and a trip that several of them take counts once |
| `counts` | Which end has to lie there: `start`, `end` or `either`, which an empty one means. Or `all`, for every trip |
| `start_place`, `end_place` | The names of the two places of an arrow |

| A row with a `query` | asks for the trips |
|---|---|
| and a `place` | that start or end in that place |
| that is an area with no `place`, such as a region drawn in a Map Editor | that start or end inside it |
| that is a line, an arrow | from what its first point lies in to what its last point lies in: the newest drawn region there, or else a place |
| with a `start_place` and an `end_place` | from the first to the second. It needs no line |
| that is a place or an area with one of the two | from it to the `end_place`, or from the `start_place` to it |
| whose `counts` is `all` | every one. It needs no shape |

- A row with no `query` asks for nothing. An arrow can still start or end in a
  drawn region that has none, as long as its layer has a column `counts`, by
  which the node tells such a region from any other area.
- With no `query` anywhere there is one, **All trips**.
- A table with none of `place`, `query` and `counts` is left alone, such as the
  border of a city.
- When the trips give no more than the names of their places, an end stands
  where its place does: where a station is, or at a point inside an area.

## What it returns

Three tables, each under its name.

**`trips`**, the trips as they came, each with `start_place` and `end_place`,
the places it starts and ends in. One is empty where an end lies in no place.

**`matches`**, a row for each trip that a query takes. A trip has a row for
each query that takes it:

| Column | What it holds |
|---|---|
| `match` | The row's own id: the query's number and the trip's id, such as `2/144` |
| `query`, `number` | The query's name, and its number, from 1 in the order they come |
| `starts_here`, `ends_here` | Whether the query takes the trip by its start, and whether by its end. An arrow takes it by both |
| the others | The trip's own columns, with `start_place` and `end_place` |

**`queries`**, a row for each query: `query`, `number`, how many `trips` it
takes, `counts`, the end it asks about, and, as its shape, the outlines of its
places and regions with its arrows. They are lines, so a map can draw them over
anything. A query that asks about one end takes no trip by the other, which
says nothing of how many there are: `counts` tells such an end, `start` or
`end`, from one where no trip lies. It is `either` for all the others.

Read one in the next node as `[!! input_0:trips !!]`, `[!! input_0:matches !!]`
or `[!! input_0:queries !!]`.

## An example

New York's taxi trips of January 2013, a sample of 1%, asked about two of its
neighborhoods. A Data Loading node for the trips:

```python
return curio_load_data("data.nyc.yellow-taxi-trips-2013-01")
```

One for the neighborhoods, which names two of them as queries:

```python
places = curio_load_data("data.taxivis.new-york-neighborhoods")
places = places.rename(columns={"name": "place"})
places["query"] = places["place"].where(places["place"].isin(["Harlem", "Midtown"]))
return {"places": places}
```

Match Trips takes both, with **Trip** `id`, **Start** `["px", "py"]` and **End**
`["dx", "dy"]`. Then a Python Computation node counts by each end:

```python
matches = [!! input_0:matches !!]
return matches.groupby("query", as_index=False)[["starts_here", "ends_here"]].sum()
```

Of the sample's trips, 546 start in Harlem and 1,285 end there. In Midtown they
are 24,330 and 23,636.

[Example 51](../../docs/examples/51-taxivis-new-york-trips.md) asks which places taxis bring more
people to than they take away, with maps, charts and a dashboard.

## What it does not say

- An end that lies in two places belongs to the first of them, in the order of
  the layers and their rows. Where outlines overlap, their order decides.
- An arrow says where trips start and where they end, not the way they take.
- A sum over `matches` counts a trip once for each query that takes it. Count
  all trips in `trips`.
- A drawn region takes all the trips of a place or none of them when the trips
  give their places by name.

## Functions

The node's code holds its settings and one call:

| Function | Module | What it does |
|---|---|---|
| `match_trips(trips, layers=None, trip="trip", start=("start_lon", "start_lat"), end=("end_lon", "end_lat"), start_place=None, end_place=None)` | `match_trips` | Finds the trips that each query takes and gives the three tables above. `start_place` and `end_place` name columns with the place of each end that is known already, beside its coordinates |

A Python Computation node cannot call it: use a Match Trips node.

## Size

144,897 trips over 132 neighborhoods take about half a second and 450 MB, with
four queries that take 104,304 of them.
