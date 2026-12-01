"""Value <-> bytes conversion for Curio artifacts.

Split out of ``parsers.py`` so that converting a Python value to its stored
representation (and back) no longer drags in the artifact store. Nothing here
opens DuckDB, resolves a path under ``.curio/data``, or touches the shared
connection in ``util/db.py`` - it only maps values to parquet/JSON bytes and
reports what kind of thing a value is.

That separation is the point: ``parsers.py`` keeps the persistence half
(``save_to_duckdb`` / ``load_from_duckdb`` and the artifact path helpers) and
imports the conversion half from here. A process that must convert values
without any access to the artifact store can import this module alone.

``parsers.py`` re-exports every name below, so existing imports of
``detect_kind`` and friends from there keep working unchanged.
"""

import base64
import contextlib
import datetime
import json
import math
import os
import sys

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd


def make_json_safe(obj):
    if isinstance(obj, (dict, list)):
        return obj
    elif isinstance(obj, (np.integer, np.floating)):
        return obj.item()
    elif isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    elif obj is None:
        return None
    elif isinstance(obj, (float, int)) and pd.isnull(obj):  # Only apply pd.isnull to scalars
        return None
    return obj  # Fallback for str, bool, etc.

def safe_json_loads(val):
    try:
        if isinstance(val, str) and val.strip().startswith('{'):
            return json.loads(val)
    except Exception as e:
        print("Exception in safe_json_loads", e)
    return val

def active_geometry_name(frame):
    """The name of ``frame``'s active geometry column, or ``None``.

    ``frame.geometry`` raises ``AttributeError`` when a GeoDataFrame has no
    active geometry column -- which happens for real frames, e.g. one built from
    a plain DataFrame or one whose geometry column was dropped. Every caller
    here wants "the name, if there is one", never an exception, and the private
    attribute is the only way to ask without raising.
    """
    return getattr(frame, "_geometry_column_name", None)


def is_geospatial_frame(value):
    """True for a GeoDataFrame that actually has an active geometry column.

    A GeoDataFrame without one cannot be written as GeoParquet: ``to_parquet``
    emits 'geo' metadata with no ``primary_column``, and reading it back raises
    ``ValueError``. So the artifact saved but could never be loaded again.

    It is also not geospatial in any useful sense -- it is a table. Treating it
    as one everywhere (storage kind, reload, and the payload's ``dataType``)
    keeps those three answers consistent, which is what stops the value from
    changing shape as it moves through the system.
    """
    return isinstance(value, gpd.GeoDataFrame) and active_geometry_name(value) is not None


def _make_serializable(val):
    """Recursively convert numpy/pandas types to native Python types."""
    if isinstance(val, np.ndarray):
        return [_make_serializable(v) for v in val.tolist()]
    elif isinstance(val, tuple):
        return [_make_serializable(v) for v in val]
    elif isinstance(val, set):
        return [_make_serializable(v) for v in sorted(val, key=repr)]
    elif isinstance(val, bytes):
        return val.decode("utf-8", errors="replace")
    elif isinstance(val, (np.integer,)):
        return int(val)
    elif isinstance(val, (np.floating,)):
        return float(val)
    elif isinstance(val, (np.bool_,)):
        return bool(val)
    elif isinstance(val, (pd.Timestamp, datetime.datetime, datetime.date)):
        return val.isoformat()
    elif getattr(val, "__geo_interface__", None) is not None:
        # A shapely geometry sitting in an ordinary cell -- which is what every
        # secondary geometry column is (`gdf['centroid'] = gdf.centroid`), and
        # what a plain DataFrame holding shapely objects is made of. Without
        # this it falls through to `return val` and dies at `json.dumps` with
        # "Object of type Point is not JSON serializable".
        #
        # `__geo_interface__` *is* what `shapely.geometry.mapping()` returns, so
        # this needs no shapely import and works for anything implementing the
        # protocol. Recursing converts its coordinate tuples to lists.
        return _make_serializable(dict(val.__geo_interface__))
    elif isinstance(val, dict):
        return {k: _make_serializable(v) for k, v in val.items()}
    elif isinstance(val, list):
        return [_make_serializable(v) for v in val]
    return val

def _is_missing_value(val):
    if val is None:
        return True
    try:
        missing = pd.isna(val)
    except Exception:
        return False
    return isinstance(missing, (bool, np.bool_)) and bool(missing)

def _encode_object_cell_for_parquet(val):
    if _is_missing_value(val):
        return None
    normalized = _make_serializable(val)
    return json.dumps(normalized, ensure_ascii=False, default=str)

def _decode_object_cell_from_parquet(val):
    if _is_missing_value(val):
        return None
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return safe_json_loads(val)
    return val

#: What ``infer_dtype`` calls the categories of a category column DuckDB
#: registers, beside categories of numbers, booleans, naive timestamps or
#: durations.
_CATEGORIES_DUCKDB_REGISTERS = frozenset({"string", "bytes", "empty", "integer", "floating", "boolean"})


def _duckdb_refuses_category(dtype):
    """Whether *dtype* is a category DuckDB cannot register: of zoned
    timestamps, dates, times, decimals, intervals, periods or mixed values,
    which ``register`` refuses with "Unable to cast Python instance". A
    category of text, numbers, booleans, naive timestamps or durations it
    registers."""
    if not isinstance(dtype, pd.CategoricalDtype) or dtype.categories is None:
        return False
    categories = dtype.categories
    if pd.api.types.is_numeric_dtype(categories.dtype) or pd.api.types.is_bool_dtype(categories.dtype):
        return False
    if isinstance(categories.dtype, np.dtype) and categories.dtype.kind in "mM":
        return False
    return pd.api.types.infer_dtype(categories, skipna=True) not in _CATEGORIES_DUCKDB_REGISTERS


def _geoparquet_loses_category(dtype):
    """Whether *dtype* is a category GeoParquet does not read back as its
    values: of durations, which read back as float counts of their unit, or
    of zoned timestamps, which read back without their zone."""
    if not isinstance(dtype, pd.CategoricalDtype) or dtype.categories is None:
        return False
    categories = dtype.categories.dtype
    return isinstance(categories, pd.DatetimeTZDtype) or _is_duration_dtype(categories)


def _plain_values(series):
    """*series*, a category column, as its plain values: zoned timestamps
    and durations in their own dtype, any other values as Python objects, a
    missing one as None."""
    dtype = series.dtype.categories.dtype
    if isinstance(dtype, pd.DatetimeTZDtype) or _is_duration_dtype(dtype):
        return series.astype(dtype)
    values = series.astype(object)
    return values.where(values.notna(), None)


def _prepare_frame_for_parquet(frame, geometry_col=None):
    """Make *frame* writable as parquet, reporting which columns were encoded.

    ``geometry_col`` tells the two storage paths apart, and they want opposite
    things from a geometry column:

    * **GeoParquet** (``geometry_col`` given): every geometry column is written
      natively, the active one and any secondary ``centroid`` / ``bbox`` beside
      it, so none of them is touched here. A category of durations or of zoned
      timestamps (:func:`_geoparquet_loses_category`) is written as its plain
      values, which it reads back as they are; any other category it reads
      back as its values already, a category of text as a category.
    * **Plain parquet via duckdb** (``geometry_col`` is ``None``): duckdb has no
      geometry type and raises ``Not implemented Error: Data type 'geometry' not
      recognized``. A plain DataFrame can still hold geometry-dtype columns -
      ``pd.DataFrame(gdf)`` keeps them, and assigning a GeoSeries onto an
      ordinary frame creates one - so those are JSON-encoded like any other
      unserializable cell and decoded back on the way out. Nor can duckdb
      register a category of zoned timestamps, dates, times, decimals,
      intervals, periods or mixed values (:func:`_duckdb_refuses_category`):
      such a column is written as its plain values, as a category of text
      reads back as text, and those values are encoded as a plain column's
      are.
    """
    prepared = frame
    encoded_object_columns = []
    loses = _duckdb_refuses_category if geometry_col is None else _geoparquet_loses_category
    plain_categories = {col for col, dtype in frame.dtypes.items() if loses(dtype)}

    for col in prepared.columns:
        if geometry_col is not None and col == geometry_col:
            continue
        if col in plain_categories:
            if prepared is frame:
                prepared = frame.copy(deep=False)
            prepared[col] = _plain_values(prepared[col])
        is_geometry = str(prepared[col].dtype) == "geometry"
        if geometry_col is not None and is_geometry:
            continue  # a secondary geometry column, written as GeoParquet
        needs_encoding = (
            (geometry_col is None and is_geometry)
            or (prepared[col].dtype == object
                and _object_column_needs_json_encoding(prepared[col]))
        )
        if needs_encoding:
            if prepared is frame:
                prepared = frame.copy(deep=False)
            prepared[col] = prepared[col].apply(_encode_object_cell_for_parquet)
            encoded_object_columns.append(col)

    return prepared, encoded_object_columns

def _serialize_parquet_meta(frame_metadata=None, encoded_object_columns=None):
    payload = {}
    if frame_metadata:
        payload["frame_metadata"] = frame_metadata
    if encoded_object_columns:
        payload["encoded_object_columns"] = encoded_object_columns
    return json.dumps(payload) if payload else None

def _parse_parquet_meta(meta_json):
    if not meta_json:
        return None, []

    try:
        payload = json.loads(meta_json)
    except Exception:
        return None, []

    if isinstance(payload, dict) and (
        "frame_metadata" in payload or "encoded_object_columns" in payload
    ):
        return payload.get("frame_metadata"), payload.get("encoded_object_columns", [])

    # Backward compatibility: older geodataframe rows stored only ``gdf.metadata``.
    return payload, []

#: The key of a frame's ``metadata`` that holds the label of the bundle part it
#: was read from (``catalog_helpers._read_bundle``), which a zip of the frames
#: names their files after (``bundle_zip``). It names no layer: a layer's name
#: is ``metadata["name"]`` alone.
PART_LABEL = "partLabel"

def part_label_only(metadata):
    """``{"partLabel": <label>}`` of *metadata*, a frame's, or None when it
    holds no part label."""
    label = metadata.get(PART_LABEL) if isinstance(metadata, dict) else None
    return {PART_LABEL: label} if isinstance(label, str) and label else None

def kept_table_metadata(frame):
    """What a plain table keeps of its ``metadata`` wherever it is stored: its
    part label alone (a geo table keeps the whole of it, its layer's name and
    type). Read from ``__dict__``: an attribute lookup would give a column
    named ``metadata``."""
    return part_label_only(getattr(frame, "__dict__", {}).get("metadata"))

def restore_table_metadata(frame, frame_metadata):
    """*frame*, a plain table read back, with the part label its stored
    *frame_metadata* holds (:func:`kept_table_metadata`)."""
    kept = part_label_only(frame_metadata)
    if kept:
        frame.__dict__["metadata"] = kept
    return frame

def _restore_frame_from_parquet(frame, encoded_object_columns, geometry_col=None):
    if encoded_object_columns:
        for col in encoded_object_columns:
            if col in frame.columns:
                frame[col] = frame[col].apply(_decode_object_cell_from_parquet)
        return frame

    for col in frame.columns:
        if geometry_col is not None and col == geometry_col:
            continue
        if frame[col].dtype == object:
            frame[col] = frame[col].apply(safe_json_loads)

    return frame

# Suffix for the parquet object-column decode sidecar. Distinct from
# ``file_meta``'s ``<file>.meta.json`` counts sidecar. They live next to the
# same data file and must not clobber each other.
PARQUET_DECODE_SIDECAR_SUFFIX = ".decode.json"

def _json_safe_value(value):
    """Recursively replace JSON-invalid floats (NaN, +Inf, -Inf) with ``None``.

    ``json.dumps`` defaults to ``allow_nan=True``, which emits bare ``NaN`` /
    ``Infinity`` tokens, accepted by Python's lenient ``json.loads`` on the
    round-trip back, but *invalid* JSON that the browser's strict parser (and any
    other conformant reader, e.g. a published bundle part) rejects. Scrub the
    value here so artifacts are always valid JSON at rest. ``np.float64`` is a
    ``float`` subclass so it is covered; ``np.float32`` and friends are caught via
    the explicit ``np.floating`` check.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.floating):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _json_safe_value(sub) for key, sub in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(sub) for sub in value]
    return value

def _object_column_needs_json_encoding(series):
    inferred = pd.api.types.infer_dtype(series, skipna=True)
    return inferred not in {
        "empty",
        "string",
        "unicode",
        "bytes",
        "integer",
        "floating",
        "boolean",
        "date",
        "datetime",
        "datetime64",
        "timedelta",
        "timedelta64",
        "decimal",
    }

#: Rows per parquet row group in every artifact the sandbox writes (#408).
#:
#: The Arrow route streams an artifact batch by batch, in batches of this same
#: size, and what one fetch holds depends on both numbers. Measured on a
#: 200k-polygon artifact, a fetch peaks at 17 MB of Arrow memory this way
#: against 88 MB with the defaults (the whole frame as one row group, which is
#: ``to_parquet``'s choice below a million rows, read in 64k-row batches).
PARQUET_ROW_GROUP_ROWS = 16_384

#: The most one COPY of one frame may reserve, in MB (#334).
#:
#: DuckDB's defaults assume it owns the machine: ``threads`` follows the host's
#: core count and ``memory_limit`` is ~80% of system RAM. Serialization runs
#: inside the isolated child's RLIMIT_AS cap (the interpreter's footprint plus
#: ``--exec-memory-mb``), so on a many-core host those defaults reserved enough
#: address space that writing ``pd.DataFrame({'a': [1, 2, 3]})`` failed with
#: "Failed to allocate block of 32768 bytes". Measured on 8 cores: 7040 KB of
#: peak RSS per write by default, 496 KB bounded to this.
#:
#: Not a ceiling on the frame: ``register`` is zero-copy and COPY streams row
#: groups, so a 150 MB frame writes through a 256 MB limit in half a second.
#: Insertion order is deliberately left alone - row order is part of a node's
#: output, whatever DuckDB's own out-of-memory advice suggests.
_WRITER_MEMORY_CAP_MB = 256

#: The writer's share of a child budget smaller than twice the cap.
#:
#: The cap above was a fixed number while ``--exec-memory-mb`` was a knob, so
#: an operator lowering the budget to fit more parallelism on a small host
#: (USAGE.md sells the ceiling as budget x parallelism) handed the child less
#: headroom than DuckDB had been told it could spend. That is #334's shape
#: again with the host swapped for a stale constant, so the two numbers are
#: now derived from each other instead of set independently.
#:
#: Half, because the writer is one of several things sharing the child's
#: address space - the frame it is serializing is still live, and ``register``
#: is zero-copy - so it must not be most of it.
_WRITER_BUDGET_DIVISOR = 2

#: Below this DuckDB has no workable arena, so a budget that would derive less
#: gets this instead. The operator-facing guard is the floor on
#: ``--exec-memory-mb`` in ``cli/environment.py``; this one only catches a raw
#: ``CURIO_EXEC_MEMORY_MB`` set past it.
_WRITER_MEMORY_FLOOR_MB = 32


def _writer_memory_limit_mb(env=None):
    """The writer's budget, derived from the child's (#334)."""
    env = os.environ if env is None else env
    try:
        child_mb = int(env.get("CURIO_EXEC_MEMORY_MB") or 0)
    except (TypeError, ValueError):
        # Same fallback as IsolationConfig.from_environment: an unparseable
        # value means "unset", not "zero".
        child_mb = 0
    if child_mb <= 0:
        return _WRITER_MEMORY_CAP_MB
    derived = child_mb // _WRITER_BUDGET_DIVISOR
    return max(_WRITER_MEMORY_FLOOR_MB, min(_WRITER_MEMORY_CAP_MB, derived))


def _writer_config(env=None):
    """DuckDB settings for one write, sized against the child's budget."""
    return {"threads": 1, "memory_limit": f"{_writer_memory_limit_mb(env)}MB"}


def _is_duration_dtype(dtype):
    """Whether a column of *dtype* holds durations: numpy's ``timedelta64``,
    pyarrow's ``duration`` (``pd.ArrowDtype``), or a category of either."""
    if isinstance(dtype, pd.CategoricalDtype) and dtype.categories is not None:
        dtype = dtype.categories.dtype
    return isinstance(dtype, (np.dtype, pd.ArrowDtype)) and dtype.kind == "m"


def _holds_timedeltas(series):
    """Whether *series*, an ``object`` column, holds ``Timedelta`` cells
    (or ``datetime.timedelta`` ones), missing cells beside them."""
    return pd.api.types.infer_dtype(series, skipna=True) == "timedelta"


def _is_duration_column(series):
    """Whether *series* holds durations: of a duration dtype
    (:func:`_is_duration_dtype`), or an ``object`` column of ``Timedelta``
    cells."""
    dtype = series.dtype
    if _is_duration_dtype(dtype):
        return True
    return pd.api.types.is_object_dtype(dtype) and _holds_timedeltas(series)


def _as_timedelta64(series):
    """*series*, a duration column (:func:`_is_duration_column`), as numpy
    ``timedelta64``: pyarrow's duration and a category's in their own unit,
    ``Timedelta`` cells in the unit pandas gives them, a missing cell as
    NaT."""
    dtype = series.dtype
    if isinstance(dtype, np.dtype) and dtype.kind == "m":
        return series
    if pd.api.types.is_object_dtype(dtype):
        return pd.to_timedelta(series)
    if isinstance(dtype, pd.CategoricalDtype):
        return _as_timedelta64(series.astype(dtype.categories.dtype))
    return series.astype(dtype.numpy_dtype)


def _duration_ticks(series):
    """*series*, a duration column, as nullable int64 counts of its own unit,
    a NaT as ``<NA>``."""
    series = _as_timedelta64(series)
    ticks = pd.Series(series.to_numpy().view("int64"), index=series.index, dtype="Int64")
    return ticks.mask(series.isna())


def _duration_positions(frame):
    """The positions of *frame*'s duration columns (:func:`_is_duration_column`),
    read from its dtypes: only an ``object`` column has its cells looked at,
    so a frame of thousands of numeric columns builds no Series for them."""
    return [
        position for position, dtype in enumerate(frame.dtypes)
        if _is_duration_dtype(dtype)
        or (pd.api.types.is_object_dtype(dtype) and _holds_timedeltas(frame.iloc[:, position]))
    ]


def _durations_as_ticks(frame):
    """``(frame, arrow_schema)``: *frame* with each duration column as int64
    counts of its own unit, and the base64 ``ARROW:schema`` that makes
    pyarrow read those columns back as durations. ``(frame, None)`` when
    *frame* has no duration column.

    A duration column is numpy's, pyarrow's (``pd.ArrowDtype``), a category
    of either, or one of ``Timedelta`` cells (:func:`_is_duration_column`):
    each reads back as numpy ``timedelta64``.

    DuckDB writes a duration as a parquet INTERVAL, which pyarrow reads as 12
    bytes a cell. pandas' ``to_parquet`` stores a duration as int64 with this
    key, so every pyarrow read of the file gives durations back, the Arrow
    route's among them. The key's other fields are of the null type, which
    pyarrow restores nothing from: those columns keep the types the parquet
    file gives them.
    """
    durations = _duration_positions(frame)
    if not durations:
        return frame, None
    import pyarrow as pa

    frame = frame.copy(deep=False)
    fields = [pa.field(str(name), pa.null()) for name in frame.columns]
    for position in durations:
        column = _as_timedelta64(frame.iloc[:, position])
        unit = np.datetime_data(column.dtype)[0]
        fields[position] = fields[position].with_type(pa.duration(unit))
        frame.isetitem(position, _duration_ticks(column))
    schema = pa.schema(fields).serialize().to_pybytes()
    return frame, base64.b64encode(schema).decode("ascii")


def _write_dataframe_parquet(frame, parquet_path):
    frame, arrow_schema = _durations_as_ticks(frame)
    options = f"FORMAT PARQUET, ROW_GROUP_SIZE {PARQUET_ROW_GROUP_ROWS}"
    if arrow_schema:
        options += f", KV_METADATA {{'ARROW:schema': '{arrow_schema}'}}"
    writer = duckdb.connect(database=":memory:", config=_writer_config())
    try:
        writer.register("curio_frame", frame)
        escaped_path = str(parquet_path).replace("'", "''")
        writer.execute(f"COPY curio_frame TO '{escaped_path}' ({options})")
    finally:
        with contextlib.suppress(Exception):
            writer.unregister("curio_frame")
        writer.close()

def detect_kind(obj):
    """Return the Curio 'kind' string for a Python object (no conversion)."""
    if obj is None: return 'null'
    # bool MUST come before int
    if isinstance(obj, bool): return 'bool'
    if isinstance(obj, int): return 'int'
    if isinstance(obj, float): return 'float'
    if isinstance(obj, str): return 'str'
    if isinstance(obj, list): return 'list'
    if isinstance(obj, dict): return 'dict'
    # GeoDataFrame MUST come before DataFrame
    if is_geospatial_frame(obj): return 'geodataframe'
    if isinstance(obj, pd.DataFrame): return 'dataframe'
    if 'rasterio' in sys.modules and isinstance(obj, sys.modules['rasterio'].io.DatasetReader): return 'raster'
    if isinstance(obj, tuple): return 'outputs'
    return 'unknown'


#: What a node can hand on to the nodes after it, as a node that returned
#: anything else is told.
NODE_CAN_RETURN = (
    "a table (a DataFrame or GeoDataFrame), a raster (an open rasterio dataset), "
    "a number, text, true or false, a list, a dict or a tuple made from it"
)


def named_type(value) -> str:
    """What *value* is, by its library and class: ``a pandas DataFrame``,
    ``an int``."""
    kind = type(value)
    library = (getattr(kind, "__module__", None) or "").split(".")[0]
    name = kind.__name__ if library in ("", "builtins") or library.startswith("_") else f"{library} {kind.__name__}"
    article = "an" if name[:1].lower() in "aeiox" else "a"
    return f"{article} {name}"


def cannot_hand_on(value) -> TypeError:
    """The error a node fails with when it returned *value*, which Curio
    cannot store (``detect_kind`` says ``unknown``), or a list, dict or tuple
    holding it: what *value* is, by its library and class, and what a node
    can return. In process and in the isolated child alike."""
    return TypeError(f"A node cannot hand on {named_type(value)}. Return {NODE_CAN_RETURN}.")
