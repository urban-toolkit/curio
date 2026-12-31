"""Trips asked for by their two ends: which ones start in a place, which end in
it, and which go from one place to another.

The Match Trips node calls :func:`match_trips`. The rule is that of Autark's
TaxiVis (urban-toolkit/autark), which rebuilds the system of Ferreira and
others; ``SOURCE.json`` names its files and commit. Each step here is one of
its parts:

- the neighborhood of each end, in its data: the first area that holds the end
  (:func:`_where`);
- ``selectionSql``: a query takes the trips with an end in any of its places,
  at the end that counts, and those that go along any of its arrows
  (:func:`_taken`);
- ``shapeAt``: what an arrow starts or ends in, a drawn region before a place
  and the newest region before the others (:func:`_under`).

What differs from it:

- what a query asks for comes in the columns of layers of shapes, where Autark
  keeps clicks and drawings, so any node can write it;
- the place of an end is found here, from its coordinates. Autark's data has it
  from before the coordinates were rounded to five digits, so 138 of the
  289,794 ends in its sample are in another neighborhood there;
- records that give their places by name, an arrow that names its two places,
  and a trip that lacks an end are taken too;
- an outline that crosses itself is mended, where Autark refuses it.
"""

from typing import NamedTuple

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

#: What node code calls.
__all__ = ["match_trips"]

#: What ``counts`` says: which end of a trip has to lie in a place for the
#: query to take it, or that the query takes every trip, wherever it goes.
START, END, EITHER, ALL = "start", "end", "either", "all"
#: The one query there is when no layer asks for anything.
ALL_TRIPS = "All trips"
#: A table with none of these columns is no layer read here.
READ = {"place", "query", "counts"}
DEGREES = 4326
#: The most of anything that is said one by one.
MOST = 8


def match_trips(trips, layers=None, trip="trip", start=("start_lon", "start_lat"), end=("end_lon", "end_lat"),
                start_place=None, end_place=None):
    """Find the trips that each query takes: those that start or end in one of
    its places, and those that go from one place to another along one of its
    arrows. Each trip also gets the place it starts in and the one it ends in.

    *trips* is a table with a row for each trip, and *trip* names the column
    with its id. *start* and *end* each name two columns, the longitude and the
    latitude of that end in degrees, or one, the name of its place, for records
    that give no more than that: such an end stands at a point inside its
    place. *start_place* and *end_place* name the columns with the place of an
    end that is known already, beside its coordinates.

    *layers* holds layers of shapes by their names, or one layer. Their columns
    say what each row is. ``place`` names an area that ends can lie in.
    ``query`` names the query that the row asks for, and the rows of one query
    ask together, in whatever layer they are:

    - a row with a ``place`` asks for the trips with an end in that place, and
      an area without one, a drawn region, for those with an end inside it;
    - ``counts`` says which end has to lie there, ``start``, ``end`` or
      ``either``, which an empty one stands for. With ``all``, the row asks for
      every trip and needs no shape;
    - a line is an arrow. It asks for the trips from what its first point lies
      in to what its last point lies in: the newest drawn region there, else a
      place. With ``start_place`` and ``end_place`` a row names the two places
      of an arrow, and needs no line. A place or an area with one of them alone
      is the other end itself.

    A drawn region with no query asks for nothing, and an arrow can still start
    or end in it. A line with no query asks for nothing. With no query
    anywhere, there is one, ``All trips``, which takes every trip.

    An end that lies in two places belongs to the first of them, in the order
    of the layers and their rows. A trip that lacks an end counts by the other.

    It gives three tables. ``trips`` holds the trips as they came, each with
    its ``start_place`` and ``end_place``, empty where an end lies in no place.
    ``matches`` holds a row for each trip that a query takes, so a trip has as
    many rows as there are queries that take it:

    - ``match``: the row's own id, the query's number and the trip's id, such
      as ``2/144``;
    - ``query`` and ``number``: the query's name, and its number, from 1 in the
      order the queries come in;
    - ``starts_here`` and ``ends_here``: whether the query takes the trip by
      its start, and whether by its end. An arrow takes it by both;
    - the trip's own columns, with its two places.

    ``queries`` holds a row for each query: ``query``, ``number``, how many
    ``trips`` it takes, ``counts``, the end it asks about, ``start``, ``end``
    or ``either``, and as its shape the outlines of its places and regions and
    its arrows, all of them lines.

    It prints how many trips each query takes, and what may need mending, such
    as an arrow that ends in no place.
    """
    if not isinstance(trips, pd.DataFrame):
        raise TypeError(f"The trips come as one table, a row for each, and not as {type(trips).__name__}. Connect it to the first circle.")
    start, end = _columns(trips, start, "start"), _columns(trips, end, "end")
    ids = _ids(trips, trip)
    # The column with the place of each end, when the trips give it.
    given = [known or (columns[0] if len(columns) == 1 else None) for columns, known in ((start, start_place), (end, end_place))]

    places, said = _Places(), []
    rows = _rows(layers, places)
    shaped = set(rows["number"][rows["shape"].notna()])
    bare = [name for name, number in places.numbers.items() if number not in shaped]
    if bare and None in given:
        said.append(f"Places with no shape, so no end is found in them: {_listed(bare)}.")
    given = [places.numbered(_column(trips, name)) if name else None for name in given]
    # The drawn regions are numbered on from the places. One that two layers hold is one region.
    regions = (rows["number"] < 0) & (shapely.get_dimensions(rows["shape"].to_numpy()) == 2)
    rows.loc[regions, "number"] = pd.factorize(shapely.to_wkb(rows["shape"][regions].to_numpy()))[0] + len(places.values)
    starts = _where(trips, start, given[0], rows, places, said, "start")
    ends = _where(trips, end, given[1], rows, places, said, "end")
    written = [name for name in ("start_place", "end_place") if name in trips.columns and name not in (start_place, end_place)]
    if written:
        said.append(f"The trips have columns of their own named {_listed(written)}. The places found here are in their stead.")
    trips = trips.assign(start_place=places.named(starts.place), end_place=places.named(ends.place))

    asking = rows[rows["query"].notna()].groupby("query", sort=False)
    queries = [_taken(name, asked, rows, places, starts, ends, said) for name, asked in asking]
    if not queries:
        said.append("No row of a layer has a query, so there is one that takes every trip.")
        queries = [_Query(ALL_TRIPS, np.arange(len(trips)), *np.ones((2, len(trips)), bool), EITHER, None)]
    names, sizes = [query.name for query in queries], [len(query.row) for query in queries]
    row, number = np.concatenate([query.row for query in queries]), np.repeat(np.arange(1, len(queries) + 1), sizes)
    own = {
        "match": np.array([f"{of}/{one}" for of, one in zip(number, ids[row])], dtype=object),
        "query": np.repeat(np.array(names, dtype=object), sizes),
        "number": number,
        "starts_here": np.concatenate([query.by_start for query in queries]),
        "ends_here": np.concatenate([query.by_end for query in queries]),
    }
    hidden = [name for name in own if name in trips.columns]
    if hidden:
        said.append(f"The trips have columns of their own named {_listed(hidden)}. They are in the table trips alone.")
    counted = [f'"{name}" takes {size:,}' for name, size in zip(names, sizes)]
    print(f"{len(trips):,} trips. {_listed(counted, '; ')}.", *said[:MOST], sep="\n")
    return {
        "trips": trips,
        "matches": trips.iloc[row].reset_index(drop=True).assign(**own)[[*own, *(name for name in trips.columns if name not in own)]],
        "queries": gpd.GeoDataFrame({"query": names, "number": np.arange(1, len(queries) + 1), "trips": sizes, "counts": [query.counts for query in queries]},
                                    geometry=[query.lines for query in queries], crs=DEGREES),
    }


# ---------------------------------------------------------------------------
# What it is given
# ---------------------------------------------------------------------------

def _columns(trips, given, end):
    """The one or two columns that say where the *end* of a trip is."""
    columns = [given] if isinstance(given, str) else list(given)
    if len(columns) not in (1, 2):
        raise ValueError(f"The {end} of a trip is two columns, its longitude and its latitude, or one, the name of its place, and not "
                         f"{len(columns)}. Name them in the node's widgets.")
    for name in columns:
        _column(trips, name)
    return columns


def _column(trips, name):
    if name not in trips.columns:
        raise ValueError(f"The trips have no column {name!r}. Their columns are {', '.join(map(str, trips.columns))}: name the ones with a "
                         "trip's id, its start and its end in the node's widgets.")
    return trips[name]


def _ids(trips, trip):
    """The id of each trip, as text."""
    ids = _column(trips, trip)
    twice = ids[ids.duplicated()]
    if ids.isna().any() or len(twice):
        what = "Some trips have no id" if ids.isna().any() else f"Two trips have the id {_text(twice.iloc[0])}"
        raise ValueError(f"{what} in the column {trip!r}. Each trip needs one of its own: name another column, or number the trips where "
                         "they are loaded.")
    return np.array([_text(one) for one in ids.tolist()], dtype=object)


def _text(value):
    """A name as text, a whole number without its fraction; None for one that is missing or blank."""
    if pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip() or None


class _Places:
    """The places' names, numbered from 0 in the order they come. Two names are
    one when they read the same as text, so 12 is 12.0, and each keeps the
    value it first came with, so a table of the places can be joined by it."""

    def __init__(self):
        self.numbers, self.values = {}, []

    def numbered(self, column):
        """The number of each name of *column*, -1 for a missing one."""
        codes, found = pd.factorize(column)
        numbers = []
        for value in found.tolist():
            name = _text(value)
            if name is not None and name not in self.numbers:
                self.numbers[name] = len(self.values)
                self.values.append(value)
            numbers.append(self.numbers.get(name, -1))
        return np.array([*numbers, -1])[codes]

    def named(self, numbers):
        """The names that *numbers* stand for, as they came."""
        return pd.Series(self.values, dtype=None if self.values else object).reindex(numbers).array


def _rows(layers, places):
    """The rows of every layer read here, in their order: what each asks, as
    text, the ``number`` of its place, -1 for none, and its ``shape``."""
    asks = ["query", "counts", "start_place", "end_place"]
    rows = [pd.DataFrame(columns=[*asks, "layer", "number", "shape"], dtype=object)]
    for name, layer in _tables(layers):
        if layer.empty or not READ & set(layer.columns):
            continue
        read = pd.DataFrame({column: [_text(value) for value in layer[column].tolist()] if column in layer.columns else None for column in asks},
                            index=range(len(layer)), dtype=object)
        read["counts"] = [(value or EITHER).lower() for value in read["counts"]]
        unknown = set(read["counts"]) - {START, END, EITHER, ALL}
        if unknown:
            raise ValueError(f"In {name}, counts says which end of a trip counts, {START}, {END} or {EITHER}, or {ALL} for every trip. It "
                             f"cannot be {' or '.join(sorted(unknown))}.")
        rows.append(read.assign(layer=name, number=places.numbered(layer["place"]) if "place" in layer.columns else -1, shape=_shapes(layer, name)))
    return pd.concat(rows, ignore_index=True)


def _tables(layers):
    """Each table that *layers* holds, with what to call it."""
    if isinstance(layers, pd.DataFrame):
        return [("the layer", layers)]
    if not isinstance(layers, (dict, list, tuple, type(None))):
        raise TypeError(f"The layers of shapes come as a dict of tables, or as one table, and not as {type(layers).__name__}. Connect the node "
                        "that gives the places to the second circle.")
    tables = []
    for key, held in layers.items() if isinstance(layers, dict) else enumerate(layers or (), 1):
        if isinstance(held, pd.DataFrame):
            told = getattr(held, "__dict__", {}).get("metadata") or {}
            tables.append((f"the layer {key if isinstance(key, str) else told.get('name') or key}", held))
        elif isinstance(held, dict) and "geojson" in held:
            raise TypeError(f"The layer {held.get('name')} comes from an Autark node, as GeoJSON. In this node's code, write its chip in place of "
                            f"input_1, [!! input_1:{held.get('name')} !!], and it comes as a table.")
        elif isinstance(held, (dict, list, tuple)):
            tables += _tables(held)
    return tables


def _shapes(layer, name):
    """The shapes of a layer in degrees, with every outline whole; None for a row with none."""
    column = getattr(layer, "geometry", None)
    if not isinstance(column, gpd.GeoSeries) or (column.isna() | column.is_empty).all():
        return np.full(len(layer), None)
    if column.crs is None:
        raise ValueError(f"{name[0].upper()}{name[1:]} has no coordinate system, so nothing says where its shapes lie. Set it in the node that "
                         "makes the layer, for example with set_crs(4326) for longitude and latitude.")
    shapes = np.array(column.to_crs(DEGREES).array, dtype=object)
    shapes[shapely.is_empty(shapes)] = None
    crossed = (shapely.get_dimensions(shapes) == 2) & ~shapely.is_valid(shapes)
    shapes[crossed] = shapely.make_valid(shapes[crossed], method="structure", keep_collapsed=False)
    return shapes


# ---------------------------------------------------------------------------
# Where the ends are
# ---------------------------------------------------------------------------

class _Ends(NamedTuple):
    """Where one end of every trip is: the number of its *place*, -1 for none,
    and what each drawn region holds, as pairs of *held* and *region*. A region
    holds ends by their own coordinates, or whole places when that is all the
    trips give; *what* is the end, or the place, of each trip."""

    place: np.ndarray
    what: np.ndarray
    held: np.ndarray
    region: np.ndarray

    def inside(self, number):
        """Which trips have this end in a place, or in a drawn region, by its number."""
        return (self.place == number) | np.isin(self.what, self.held[self.region == number])


def _where(trips, columns, place, rows, places, said, end):
    """Where the *end* of each trip is, by the *columns* it is given in. *place*
    holds the numbers of the places when the trips give them, else they are
    found here."""
    areas = rows[rows["number"] >= 0]
    numbers, shapes = areas["number"].to_numpy(int), areas["shape"].to_numpy()
    if len(columns) == 2:
        points, what = _points(trips, columns), np.arange(len(trips))
        missing = int(shapely.is_missing(points).sum())
    else:
        # A place stands at a point inside its first shape.
        there = ~shapely.is_missing(shapes)
        first = dict(zip(numbers[there][::-1], shapes[there][::-1]))
        points = shapely.point_on_surface(np.array([first.get(number) for number in range(len(places.values))], dtype=object))
        what, missing = place, int((place < 0).sum())
    if missing:
        said.append(f"Trips with no {end}: {missing:,}. They count by the other end.")
    held, area = shapely.STRtree(shapes).query(points, predicate="intersects").reshape(2, -1)
    drawn = numbers[area] >= len(places.values)
    if place is None:
        first = np.full(len(trips), len(areas))
        np.minimum.at(first, held[~drawn], area[~drawn])
        place = np.append(numbers, -1)[first]
        if places.values and missing < len(trips) and (place < 0).all():
            said.append(f"No trip has its {end} in any of the places. In the node's widgets, the longitude comes first and then the latitude.")
    return _Ends(place, what, held[drawn], numbers[area[drawn]])


def _points(trips, columns):
    """The point of each end, None where its longitude or its latitude is missing or nowhere on Earth."""
    lon, lat = (pd.to_numeric(trips[name], errors="coerce").to_numpy(dtype=float, na_value=np.nan) for name in columns)
    there = (np.abs(lon) <= 180) & (np.abs(lat) <= 90)
    if not there.any() and trips[columns].notna().any(axis=None):
        raise ValueError(f"The columns {columns[0]!r} and {columns[1]!r} hold no longitude from -180 to 180 and latitude from -90 to 90. Turn "
                         "them into degrees where the trips are loaded, or name other columns in the node's widgets.")
    points = np.full(len(trips), None)
    points[there] = shapely.points(lon[there], lat[there])
    return points


# ---------------------------------------------------------------------------
# What each query takes
# ---------------------------------------------------------------------------

class _Query(NamedTuple):
    """A query: the *row* of each trip it takes, whether it takes it by its
    start and whether by its end, the end it asks about, and what it asks
    about, as lines."""

    name: str
    row: np.ndarray
    by_start: np.ndarray
    by_end: np.ndarray
    counts: str
    lines: shapely.Geometry | None


def _taken(name, asked, rows, places, starts, ends, said):
    """What the rows *asked* of the query *name* take together."""
    by_start, by_end = np.zeros((2, len(starts.place)), bool)
    about, arrows, names = [], [], list(places.numbers)
    # The one end that every row asks about. An arrow asks about both.
    counts = {row.counts if not (row.start_place or row.end_place) and row.counts in (START, END) and shapely.get_dimensions(row.shape) != 1 else EITHER for row in asked.itertuples()}
    for row in asked.itertuples():
        if row.counts == ALL:
            by_start[:] = by_end[:] = True
        elif row.start_place or row.end_place or (row.number < 0 and shapely.get_dimensions(row.shape) == 1):
            one, other = _joined(row, rows, places)
            if one is None or other is None:
                lost = [f"{does} in {f'{called}, which is no place here' if called else 'no place'}" for does, called, number in
                        (("starts", row.start_place, one), ("ends", row.end_place, other)) if number is None]
                said.insert(0, f"An arrow of \"{name}\" {', and '.join(lost)}, so it takes no trip. Draw it from inside a place or a region to "
                               "inside another, or name its two places in start_place and end_place.")
                continue
            goes = [names[number] if number < len(names) else "a drawn region" for number in (one, other)]
            said.append(f"An arrow of \"{name}\" goes from {goes[0]} to {goes[1]}.")
            along = starts.inside(one) & ends.inside(other)
            by_start |= along
            by_end |= along
            about += [one, other]
            arrows.append(row.shape if shapely.get_dimensions(row.shape) == 1 else None)
        elif row.number >= 0:
            if row.counts != END:
                by_start |= starts.inside(row.number)
            if row.counts != START:
                by_end |= ends.inside(row.number)
            about.append(row.number)
        else:
            said.insert(0, f"A row of \"{name}\" in {row.layer} has neither a place nor an area, so it takes no trip. Give it one, or set its "
                           f"counts to {ALL} to ask for every trip.")
    taken = np.flatnonzero(by_start | by_end)
    # A shape that two layers hold is drawn once.
    shapes = dict.fromkeys([*rows["shape"][rows["number"].isin(about)], *arrows])
    return _Query(name, taken, by_start[taken], by_end[taken], counts.pop() if len(counts) == 1 else EITHER, _lines(list(shapes)))


def _joined(arrow, rows, places):
    """The numbers of what an arrow starts in and what it ends in, None for
    nothing. A place or an area that names one end is the other."""
    named = [places.numbers.get(called) if called else None for called in (arrow.start_place, arrow.end_place)]
    if arrow.number >= 0:
        return [number if called else arrow.number for called, number in zip((arrow.start_place, arrow.end_place), named)]
    parts = shapely.get_parts(arrow.shape) if shapely.get_dimensions(arrow.shape) == 1 else [None]
    points = shapely.get_point(parts[0], 0), shapely.get_point(parts[-1], -1)
    return [number if called else _under(point, rows, len(places.values))
            for called, number, point in zip((arrow.start_place, arrow.end_place), named, points)]


def _under(point, rows, first_region):
    """The number of what *point* lies in: the newest drawn region there, or else the first place."""
    there = rows["number"][(rows["number"] >= 0) & shapely.intersects(rows["shape"].to_numpy(), point)]
    if there.empty:
        return None
    return there.max() if there.max() >= first_region else there.iloc[0]


def _lines(shapes):
    """The outlines of areas, and lines as they are, in one shape; None for none."""
    parts = shapely.get_parts(np.array(shapes, dtype=object))
    size = shapely.get_dimensions(parts)
    lines = [*shapely.get_parts(shapely.boundary(parts[size == 2])), *shapely.get_parts(parts[size == 1])]
    return shapely.multilinestrings(lines) if lines else None


def _listed(items, between=", "):
    """The first of *items*, and how many more there are."""
    return between.join([*items[:MOST], *([f"and {len(items) - MOST:,} more"] if len(items) > MOST else [])])
