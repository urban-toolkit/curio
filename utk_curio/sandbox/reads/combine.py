"""The Discovery Catalog's combine of a source's geo files into one table:
the read ``discovery.combine`` (``reads/kinds.py``), which the backend asks
for (``backend/app/discovery/application/combine_tables.py``).

Each file is read with GDAL (``geo_open.vector``). Each capture of the
resource's template becomes a column (a ``route`` from ``{route}``, a ``day``
from ``{day:date}``), and ``source_file`` says which file each row came from.
The files combine into GeoParquet when their coordinate systems agree, in
longitude and latitude.
"""
from __future__ import annotations

import os
from datetime import date, datetime

#: A column Curio adds whose name a file already uses (a capture, or
#: ``source_file``) keeps its value under this suffix, so neither is lost.
COLLISION_SUFFIX = "_from_path"

#: The most memory DuckDB takes in a read of a Discovery job's files, in MB
#: (:func:`duckdb_for_a_read`).
DUCKDB_MEMORY_MB = 1024
#: The least, for a read whose budget is small.
DUCKDB_MEMORY_FLOOR_MB = 32


def duckdb_memory_mb(env=None) -> int:
    """The memory DuckDB takes in a read of a Discovery job's files, in MB:
    half the read's budget, a node run's (``CURIO_EXEC_MEMORY_MB``), at most
    :data:`DUCKDB_MEMORY_MB` and at least :data:`DUCKDB_MEMORY_FLOOR_MB`;
    :data:`DUCKDB_MEMORY_MB` when no budget is set."""
    env = os.environ if env is None else env
    try:
        budget = int(env.get("CURIO_EXEC_MEMORY_MB") or 0)
    except (TypeError, ValueError):
        budget = 0
    if budget <= 0:
        return DUCKDB_MEMORY_MB
    return max(DUCKDB_MEMORY_FLOOR_MB, min(DUCKDB_MEMORY_MB, budget // 2))


def duckdb_for_a_read(folder):
    """A DuckDB connection for a read of a Discovery job's files, which
    writes into *folder*: its memory :func:`duckdb_memory_mb`, its spill
    files in *folder*. The caller closes it."""
    import duckdb

    con = duckdb.connect()
    try:
        con.execute("SET memory_limit=?", [f"{duckdb_memory_mb()}MB"])
        con.execute("SET temp_directory=?", [os.path.join(str(folder), "duckdb")])
    except BaseException:
        con.close()
        raise
    return con


def derived_names(captures, data_columns) -> tuple[dict[str, str], str]:
    """The columns a combined table adds, clear of the files' own
    *data_columns*: the column of each capture *captures* names, by its
    name, and the column that names each row's file. Names are compared
    without case, as DuckDB and most readers of the result compare them."""
    taken = {str(column).lower() for column in data_columns}

    def claim(name: str) -> str:
        column = name
        while column.lower() in taken:
            column += COLLISION_SUFFIX
        taken.add(column.lower())
        return column

    named = {name: claim(name) for name in captures}
    return named, claim("source_file")


def capture_text(value):
    """A capture's value as a read's options carry it: a date or a time as
    its ISO text, anything else as it is."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def capture_value(text, kind: str):
    """A capture's value of the type *kind* (``date``, ``datetime``, ``int``
    or text), from what :func:`capture_text` made of it."""
    if kind == "date":
        return date.fromisoformat(text)
    if kind == "datetime":
        return datetime.fromisoformat(text)
    return text


def combine_geo(paths, name: str, captures, files, dest) -> tuple[int, list[str]]:
    """Write the geo files at *paths* as one GeoParquet table at *dest*, in
    longitude and latitude when they name a coordinate system: each row with
    a column for each of *captures* (``{name, type}``) holding the value its
    file's entry in *files* (``{relpath, values}``, in the order of *paths*)
    gives it, and its file's ``relpath``. *name* is the resource's, for the
    refusal of files in two coordinate systems (``reads.ReadRefused``, 422,
    ``crs-mismatch``). Returns the table's rows and its columns. The table
    at *dest* is the read's own: an error of its write that carries its
    number refuses the read 503 (``reads.written_now``)."""
    import geopandas as gpd
    import pandas as pd

    from utk_curio.sandbox.reads import ReadRefused, geo_open, written_now

    if len(files) != len(paths):
        raise ValueError(f"{len(paths)} files to combine, and {len(files)} entries naming them")
    frames = []
    crs = None
    for path, found in zip(paths, files):
        frame = geo_open.vector(path, engine="pyogrio")
        if crs is None:
            crs = frame.crs
        elif frame.crs is not None and crs is not None and frame.crs != crs:
            raise ReadRefused(
                422, "crs-mismatch",
                f"{name}: {found['relpath']} is in {frame.crs.to_string()}, "
                f"the others in {crs.to_string()}; declare the resource with datasets: per-file",
            )
        columns, source_column = derived_names([capture["name"] for capture in captures], frame.columns)
        for capture in captures:
            frame[columns[capture["name"]]] = capture_value(found["values"][capture["name"]], capture["type"])
        frame[source_column] = found["relpath"]
        frames.append(frame)
    combined = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=crs)
    if combined.crs is not None and combined.crs.to_epsg() != 4326:
        combined = geo_open.in_crs(combined, 4326)
    with written_now():
        combined.to_parquet(dest)
    return len(combined), [str(column) for column in combined.columns]
