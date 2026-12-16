"""The Discovery Catalog's combine of a source's files into one table: the
read ``discovery.combine`` (``reads/kinds.py``), which the backend asks for
(``backend/app/discovery/application/combine_tables.py``).

Each capture of the resource's template becomes a column (a ``route`` from
``{route}``, a ``day`` from ``{day:date}``), and ``source_file`` says which
file each row came from. Geo files are read with GDAL (``geo_open.vector``)
and combine into GeoParquet when their coordinate systems agree, in longitude
and latitude (:func:`combine_geo`). Table files, CSV, JSON, Parquet and the
Parquet parts of JSON Lines files (``json_lines.py``), are read by DuckDB,
their columns matched by name, a column a file lacks null in its rows
(:func:`combine_tables`).
"""
from __future__ import annotations

import contextlib
import errno
import os
from datetime import date, datetime

#: A column Curio adds whose name a file already uses (a capture, or
#: ``source_file``) keeps its value under this suffix, so neither is lost.
COLLISION_SUFFIX = "_from_path"

#: How DuckDB reads each format's files. A JSON Lines file's rows come as
#: Parquet parts (``json_lines.py``).
DUCKDB_READERS = {"csv": "read_csv", "json": "read_json", "parquet": "read_parquet", "jsonl": "read_parquet"}

#: Columns that exist only while table files are combined.
FILE_COLUMN = "__curio_file"
ROW_COLUMN = "__curio_row"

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


#: The folder, in a read's folder, that DuckDB spills in, made as it first
#: spills (:func:`spill_folder`).
SPILL_FOLDER = "duckdb"


def spill_folder(folder) -> str:
    """The folder DuckDB spills in as it writes into *folder*, a folder of
    the write's own: on a connection of :func:`duckdb_for_a_read`, and on
    the one a table of a run's output or of a JavaScript node's is written
    with, in the run's scratch directory or the read's folder
    (``child.serialize_output``, ``kinds.js_dataset``,
    ``codec._write_dataframe_parquet``)."""
    return os.path.join(str(folder), SPILL_FOLDER)


def duckdb_for_a_read(folder):
    """A DuckDB connection for a read of a Discovery job's files, which
    writes into *folder*: its memory :func:`duckdb_memory_mb`, its spill
    files in *folder* (:func:`spill_folder`), both named as it opens. The
    caller closes it."""
    import duckdb

    return duckdb.connect(config={"memory_limit": f"{duckdb_memory_mb()}MB", "temp_directory": spill_folder(folder)})


#: The errors of a write that leave a read unmade now, whatever the files it
#: reads hold: out of room (``ENOSPC``) and an input or output error
#: (``EIO``).
WRITE_ERRORS_NOW = (errno.ENOSPC, errno.EIO)

#: How DuckDB's words say a write of a file failed: ``Could not write file
#: "<path>": <why>``, *why* the C library's words for its error.
DUCKDB_WRITE_FAILED = 'Could not write file "'

#: How DuckDB's words say a sync of a file it wrote to the disk failed:
#: ``Could not fsync file "<path>": <why>``, *why* the C library's words for
#: its error; an input or output error it says otherwise
#: (:data:`DUCKDB_SYNC_FAILED_FATALLY`). They are told where DuckDB syncs a
#: table it writes: DuckDB 1.5.3 syncs no Parquet file a ``COPY`` writes
#: (``ParquetWriter::Finalize`` closes it with no sync), and every table
#: these reads have it write is one, so with 1.5.3 neither arises.
DUCKDB_SYNC_FAILED = 'Could not fsync file "'

#: What DuckDB says of a sync of a file it wrote to the disk that met an
#: input or output error (``EIO``), and that error alone: a fatal error,
#: ``duckdb.FatalException``, whose words, ``FATAL Error: fsync failed!``,
#: name neither the file nor the error (DuckDB 1.5.3,
#: ``LocalFileSystem::FileSync``). The database it was raised on answers no
#: query after it; each connection a read writes with is a database of its
#: own, closed before the read answers (:func:`duckdb_for_a_read`,
#: ``codec._write_dataframe_parquet``), so no later read meets that one.
DUCKDB_SYNC_FAILED_FATALLY = "fsync failed!"

#: How DuckDB's words say an open of a file failed: ``Cannot open file
#: "<path>": <why>``, *why* the C library's words for its error. They say so
#: of a file DuckDB reads as of one it is to write: only an open of a table
#: it is to write, or of a file it spills in, counts
#: (:func:`duckdb_write_error`).
DUCKDB_OPEN_FAILED = 'Cannot open file "'

#: How DuckDB's words say it could not make a folder, as the one it spills
#: in (:func:`spill_folder`): ``Failed to create directory "<path>": <why>``,
#: *why* the C library's words for its error (DuckDB 1.5.3,
#: ``LocalFileSystem::CreateDirectory``).
DUCKDB_FOLDER_FAILED = 'Failed to create directory "'


def duckdb_write_error(error, tables=(), numbers=WRITE_ERRORS_NOW) -> int | None:
    """The error among *numbers*, :data:`WRITE_ERRORS_NOW` unless a caller
    names others (``codec.NOT_KEPT_NOW``), that DuckDB's *error* says a
    write of a file met, a sync of what it wrote to the disk, or an open or
    a making of one of *tables*, the paths of the tables it is to write and
    of the folder it spills in, or of a file in a folder of them, one DuckDB
    opens nothing else in: told by the C library's words for it, which
    DuckDB's words end with (:data:`DUCKDB_WRITE_FAILED`,
    :data:`DUCKDB_SYNC_FAILED`, :data:`DUCKDB_OPEN_FAILED`,
    :data:`DUCKDB_FOLDER_FAILED`), and, for a sync's input or output error,
    by the fatal error DuckDB raises for it alone
    (:data:`DUCKDB_SYNC_FAILED_FATALLY`). A fatal error that says a write
    failed so is told as one (DuckDB 1.5.3 and 2.0.1 raise one for a
    checkpoint of a database file that could not be written). None for any
    other error of DuckDB's, an open of any other file among them."""
    import duckdb

    said = str(error).rstrip()
    if isinstance(error, duckdb.FatalException) and said.endswith(f": {DUCKDB_SYNC_FAILED_FATALLY}"):
        return errno.EIO
    number = next((number for number in numbers if said.endswith(f": {os.strerror(number)}")), None)
    if number is None or DUCKDB_WRITE_FAILED in said or DUCKDB_SYNC_FAILED in said:
        return number
    for failed in (DUCKDB_OPEN_FAILED, DUCKDB_FOLDER_FAILED):
        named = _named(said, number, failed)
        if named is not None and any(
            named == str(table) or named.startswith(os.path.join(str(table), "")) for table in tables
        ):
            return number
    return None


def _named(said, number, failed) -> str | None:
    """The path DuckDB's words *said* say it could not open or make for the
    error *number*, after the words *failed* (:data:`DUCKDB_OPEN_FAILED`,
    :data:`DUCKDB_FOLDER_FAILED`), or None for words of another failure."""
    start = said.find(failed)
    end = f'": {os.strerror(number)}'
    if start < 0 or not said.endswith(end):
        return None
    return said[start + len(failed):len(said) - len(end)]


@contextlib.contextmanager
def written_by_duckdb_now(*tables):
    """A block in which DuckDB writes files of a read's own: a table a
    ``COPY`` writes in the read's folder, with what DuckDB spills there, on
    a connection of :func:`duckdb_for_a_read` or on the one a JavaScript
    node's table is written with (``codec._write_dataframe_parquet``),
    *tables* the paths of the tables it is to write and of the folder it
    spills in (:func:`spill_folder`), or the folder it writes them in where
    it opens nothing else. DuckDB's
    errors carry no number, but the words of a write that failed, of a sync
    of what it wrote to the disk, of an open, or of a folder it could not
    make, end with the C library's for its error, and a sync's input or
    output error is the fatal error DuckDB raises for it alone: a write or a
    sync, or an open or a making of a table or a folder of *tables* or of a
    file in that folder, that failed out of room or for an input or output
    error (:func:`duckdb_write_error`) says nothing of the files the read
    reads, and refuses the read as ``reads.written_now`` refuses a write
    whose error carries that number, 503 ``runner-unavailable``, in its
    words. Any other error is raised as it is, an open of a file the read
    reads among them."""
    import duckdb

    from utk_curio.sandbox.reads import written_now

    try:
        yield
    except (duckdb.IOException, duckdb.FatalException) as exc:
        number = duckdb_write_error(exc, tables)
        if number is None:
            raise
        with written_now():
            raise OSError(number, os.strerror(number)) from exc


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


def combine_tables(paths, name: str, fmt: str, captures, files, dest, *, csv=None) -> tuple[int, list[str]]:
    """Write the table files at *paths*, of the format *fmt*
    (:data:`DUCKDB_READERS`), as one Parquet table at *dest* with DuckDB
    (:func:`duckdb_for_a_read`), each file's rows in their order and the
    files in the order of their ``relpath``: each row with a column for each
    of *captures* (``{name, type}``) holding the value its file's entry in
    *files* (``{relpath, values}``, in the order of *paths*) gives it, and
    its file's ``relpath``. A CSV is read with *csv*'s ``delimiter`` and
    ``header``. Files DuckDB cannot read are refused (422, ``not-read``), a
    file with a column the combine uses (422, ``column-clash``), and files
    it cannot combine (422, ``not-combined``), each in words that name the
    resource *name*. The table at *dest*, and what DuckDB spills as it
    writes it, are the read's own: a write of them, DuckDB's open of the
    table or of a file it spills in, or its making of the folder it spills
    in (:func:`spill_folder`), that failed out of room or for an input or
    output error refuses the read 503 (:func:`written_by_duckdb_now`).
    Returns the table's rows and its columns."""
    import duckdb

    from utk_curio.sandbox.reads import ReadRefused

    if len(files) != len(paths):
        raise ValueError(f"{len(paths)} files to combine, and {len(files)} entries naming them")
    reader = DUCKDB_READERS[fmt]
    paths = [str(path) for path in paths]
    folder = os.path.dirname(str(dest))
    con = duckdb_for_a_read(folder)
    try:
        options = f"union_by_name=true, filename={_sql_literal(FILE_COLUMN)}"
        if fmt == "csv":
            csv = csv or {}
            delimiter = csv.get("delimiter")
            header = csv.get("header", True)
            options += f", header={'true' if header else 'false'}"
            if isinstance(delimiter, str) and len(delimiter) == 1:
                options += ", delim=" + _sql_literal(delimiter)
        source = f"{reader}(?, {options})"
        try:
            described = con.execute(f"DESCRIBE SELECT * FROM {source}", [paths]).fetchall()
        except duckdb.Error as exc:
            raise ReadRefused(422, "not-read", f"{name}: the files could not be read as {fmt} ({exc})") from exc
        data_columns = [row[0] for row in described if row[0] != FILE_COLUMN]
        clash = next((c for c in data_columns if c.lower() in (FILE_COLUMN, ROW_COLUMN)), None)
        if clash is not None:
            raise ReadRefused(422, "column-clash", f"{name}: a file has a column {clash!r}, which combining uses")
        columns, source_column = derived_names([capture["name"] for capture in captures], data_columns)

        # The files table's own columns are positional, so no name a file or a
        # capture uses can meet them; the output names are the aliases.
        con.execute(
            "CREATE TABLE _files (p VARCHAR, s VARCHAR"
            + "".join(f", c{i} {_sql_type(capture['type'])}" for i, capture in enumerate(captures))
            + ")"
        )
        rows = [
            [path, found["relpath"]]
            + [capture_value(found["values"][capture["name"]], capture["type"]) for capture in captures]
            for path, found in zip(paths, files)
        ]
        if rows:
            placeholders = ", ".join("?" for _ in rows[0])
            con.executemany(f"INSERT INTO _files VALUES ({placeholders})", rows)
        captured = "".join(
            f", f.c{i} AS {_ident(columns[capture['name']])}" for i, capture in enumerate(captures)
        )
        # The scan keeps each file's rows in order, and the sort does not: it
        # is only by file. So the rows are numbered as they are read, and
        # sorted by file and then by that number.
        # COPY takes its target as a literal; it is the read's own path.
        with written_by_duckdb_now(str(dest), spill_folder(folder)):
            con.execute(
                f"COPY (SELECT t.* EXCLUDE ({FILE_COLUMN}, {ROW_COLUMN}){captured}, "
                f"f.s AS {_ident(source_column)} "
                f"FROM (SELECT *, row_number() OVER () AS {ROW_COLUMN} FROM {source}) t "
                f"JOIN _files f ON t.{FILE_COLUMN} = f.p "
                f"ORDER BY f.s, t.{ROW_COLUMN}) TO {_sql_literal(str(dest))} (FORMAT parquet)",
                [paths],
            )
        count = con.execute("SELECT count(*) FROM read_parquet(?)", [str(dest)]).fetchone()[0]
        names = [r[0] for r in con.execute("DESCRIBE SELECT * FROM read_parquet(?)", [str(dest)]).fetchall()]
    except duckdb.Error as exc:
        raise ReadRefused(422, "not-combined", f"{name}: the files could not be combined ({exc})") from exc
    finally:
        con.close()
    return int(count), names


def _sql_type(capture_type: str) -> str:
    return {"int": "BIGINT", "date": "DATE", "datetime": "TIMESTAMP"}.get(capture_type, "VARCHAR")


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
