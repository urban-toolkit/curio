"""A GTFS feed's table as the Data Catalog adds it: the read
``discovery.gtfs`` (``reads/kinds.py``), which the backend asks for once
per table (``backend/app/discovery/application/gtfs.py``).

- ``stops`` is points, from ``stop_lon`` and ``stop_lat``, in EPSG:4326. A stop
  GTFS lets go without coordinates (a generic node, a boarding area) keeps its
  row, with no geometry;
- ``shapes`` is lines, one per ``shape_id``, through its points in
  ``shape_pt_sequence`` order. A shape of one point is not a line and is left
  out;
- every other table is a table.

Every column is read as text, so an id keeps its leading zeros (``0042``), and
only the coordinate and sequence columns are cast to numbers. DuckDB reads the
table (``combine.duckdb_for_a_read``), as it does when a storage source's
files are combined: a big feed's ``stop_times.txt`` is hundreds of
megabytes, which a DataFrame would hold whole.
"""

from __future__ import annotations

import os

#: Read as numbers; every other column is text.
COORDINATE_COLUMNS = ("stop_lat", "stop_lon", "shape_pt_lat", "shape_pt_lon")
SEQUENCE_COLUMNS = ("stop_sequence", "shape_pt_sequence")

#: The table of the stops' rows that DuckDB writes in the read's folder on
#: the way to the stops' points.
STOPS_TABLE = "stops.table.parquet"

_CSV_OPTIONS = (
    "header=true, all_varchar=true, delim=',', quote='\"', escape='\"', "
    "null_padding=true, strict_mode=false"
)


def table(source, name: str, folder, dest) -> tuple[int, bool] | None:
    """The table of a GTFS feed named *name* (``stops``, ``shapes`` or
    another), the UTF-8 text file *source*, written as Parquet at *dest*:
    ``(rows, geometry)``, *geometry* true for points or lines, or None for
    a ``shapes.txt`` with no line of two points, which makes no layer.
    DuckDB spills into *folder*, the read's own.

    A file DuckDB cannot read as CSV, whose columns it does not describe for
    input it cannot read (``duckdb.InvalidInputException``), is refused 422
    ``not-csv``; one whose columns it does not describe for another error,
    out of memory among them, 422 ``not-read``; and one whose rows do not
    convert 422 ``not-converted``; each in words that name the table
    (``reads.ReadRefused``). What the read writes in *folder* is its own:
    the table at *dest*, the stops' table it writes on the way
    (:data:`STOPS_TABLE`), and what DuckDB spills. A write of them, DuckDB's
    open of either table or of a file it spills in, or its making of the
    folder it spills in (``combine.spill_folder``), that failed out of room
    or for an input or output error refuses the read 503, told by the
    error's number where pyarrow writes (``reads.written_now``) and by
    DuckDB's error, its words or its class, where DuckDB writes
    (``combine.written_by_duckdb_now``)."""
    import duckdb

    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.reads.combine import duckdb_for_a_read, spill_folder, written_by_duckdb_now

    con = duckdb_for_a_read(folder)
    try:
        try:
            columns = _columns(con, source)
        except duckdb.InvalidInputException as exc:
            raise ReadRefused(
                422, "not-csv", f"the GTFS feed's {name}.txt could not be read as CSV ({exc})",
            ) from exc
        except duckdb.Error as exc:
            raise ReadRefused(
                422, "not-read", f"the GTFS feed's {name}.txt could not be read ({exc})",
            ) from exc
        try:
            with written_by_duckdb_now(str(dest), os.path.join(folder, STOPS_TABLE), spill_folder(folder)):
                made = None
                if name == "shapes":
                    made = _shapes(con, source, columns, dest)
                elif name == "stops":
                    made = _stops(con, source, columns, folder, dest)
                if made is None and name != "shapes":
                    made = _table(con, source, columns, dest)
        except duckdb.Error as exc:
            raise ReadRefused(
                422, "not-converted", f"the GTFS feed's {name}.txt could not be converted ({exc})",
            ) from exc
    finally:
        con.close()
    return made


def _columns(con, source) -> dict[str, str]:
    """The table's columns: their names cleaned of spaces, each to its name in
    the file. A second column of the same name is numbered."""
    described = con.execute(
        f"DESCRIBE SELECT * FROM read_csv(?, {_CSV_OPTIONS})", [str(source)]
    ).fetchall()
    columns: dict[str, str] = {}
    for row in described:
        raw = str(row[0])
        clean = raw.replace("﻿", "").strip() or "column"
        name, n = clean, 1
        while name in columns:
            n += 1
            name = f"{clean}_{n}"
        columns[name] = raw
    return columns


def _select(columns: dict[str, str]) -> str:
    """Each column as text, the coordinates and sequences as numbers."""
    parts = []
    for name, raw in columns.items():
        if name in COORDINATE_COLUMNS:
            parts.append(f"TRY_CAST(trim({_ident(raw)}) AS DOUBLE) AS {_ident(name)}")
        elif name in SEQUENCE_COLUMNS:
            parts.append(f"TRY_CAST(trim({_ident(raw)}) AS BIGINT) AS {_ident(name)}")
        else:
            parts.append(f"{_ident(raw)} AS {_ident(name)}")
    return ", ".join(parts)


def _table(con, source, columns, dest) -> tuple[int, bool]:
    con.execute(
        f"COPY (SELECT {_select(columns)} FROM read_csv(?, {_CSV_OPTIONS})) "
        f"TO {_literal(str(dest))} (FORMAT parquet)",
        [str(source)],
    )
    rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(dest)]).fetchone()[0]
    return int(rows), False


def _stops(con, source, columns, folder, dest) -> tuple[int, bool] | None:
    """Stops as points. None when the table has no coordinates to make them."""
    if not {"stop_lat", "stop_lon"} <= set(columns):
        return None
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import shapely

    from utk_curio.sandbox.reads import written_now

    staged = os.path.join(folder, STOPS_TABLE)
    con.execute(
        f"COPY (SELECT {_select(columns)} FROM read_csv(?, {_CSV_OPTIONS})) "
        f"TO {_literal(staged)} (FORMAT parquet)",
        [str(source)],
    )
    frame = pd.read_parquet(staged)
    os.unlink(staged)
    lon = frame["stop_lon"].to_numpy(dtype=float, na_value=np.nan)
    lat = frame["stop_lat"].to_numpy(dtype=float, na_value=np.nan)
    placed = np.isfinite(lon) & np.isfinite(lat)
    geometry = np.full(len(frame), None, dtype=object)
    if placed.any():
        geometry[placed] = shapely.points(lon[placed], lat[placed])
    stops = gpd.GeoDataFrame(frame, geometry=gpd.GeoSeries(geometry, crs="EPSG:4326"))
    with written_now():
        stops.to_parquet(dest)
    return len(stops), True


def _shapes(con, source, columns, dest) -> tuple[int, bool] | None:
    """Shapes as lines, or None when no shape has two points. A ``shapes.txt``
    without the columns that make lines is a table.

    The points' table is dropped once its points are read. A failure before
    leaves it to the connection's close (:func:`table`), which takes it with
    its database: a drop after a fatal error would raise its own error over
    that one, on a database the fatal error ended, and the read would answer
    as the drop's error says."""
    needed = {"shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"}
    if not needed <= set(columns):
        return _table(con, source, columns, dest)
    import geopandas as gpd
    import numpy as np
    import shapely

    from utk_curio.sandbox.reads import written_now

    con.execute(
        "CREATE OR REPLACE TEMP TABLE _shape_points AS SELECT "
        f"{_ident(columns['shape_id'])} AS shape_id, "
        f"TRY_CAST(trim({_ident(columns['shape_pt_lon'])}) AS DOUBLE) AS x, "
        f"TRY_CAST(trim({_ident(columns['shape_pt_lat'])}) AS DOUBLE) AS y, "
        f"TRY_CAST(trim({_ident(columns['shape_pt_sequence'])}) AS BIGINT) AS seq "
        f"FROM read_csv(?, {_CSV_OPTIONS})",
        [str(source)],
    )
    con.execute(
        "DELETE FROM _shape_points WHERE shape_id IS NULL OR x IS NULL OR y IS NULL "
        "OR isnan(x) OR isnan(y)"
    )
    ids = [row[0] for row in con.execute(
        "SELECT shape_id FROM _shape_points GROUP BY shape_id ORDER BY shape_id"
    ).fetchall()]
    points = con.execute(
        "SELECT dense_rank() OVER (ORDER BY shape_id) - 1 AS g, x, y "
        "FROM _shape_points ORDER BY shape_id, seq NULLS LAST"
    ).fetchnumpy()
    con.execute("DROP TABLE IF EXISTS _shape_points")
    group = np.asarray(points["g"], dtype=np.int64)
    if not ids or group.size == 0:
        return None
    counts = np.bincount(group, minlength=len(ids))
    lines_kept = counts >= 2
    if not lines_kept.any():
        return None
    rows = lines_kept[group]
    coords = np.column_stack([
        np.asarray(points["x"], dtype=float)[rows],
        np.asarray(points["y"], dtype=float)[rows],
    ])
    renumbered = (np.cumsum(lines_kept) - 1)[group[rows]]
    lines = shapely.linestrings(coords, indices=renumbered)
    shapes = gpd.GeoDataFrame(
        {
            "shape_id": [ids[i] for i in np.flatnonzero(lines_kept)],
            "point_count": counts[lines_kept].astype("int64"),
        },
        geometry=gpd.GeoSeries(lines, crs="EPSG:4326"),
    )
    with written_now():
        shapes.to_parquet(dest)
    return len(shapes), True


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
