"""Value <-> bytes conversion for Curio artifacts.

Split out of ``parsers.py`` so that converting a Python value to its stored
representation (and back) no longer drags in the artifact store. Nothing here
resolves a path under ``.curio/data`` or touches the shared connection in
``util/db.py``, which it does not import, nor ``parsers.py``: it maps values
to parquet/JSON bytes, writes a table to the file its caller names with a
DuckDB of its own, in memory, that spills in the folder its caller names
(:func:`_write_dataframe_parquet`), and reports what kind of thing a value is.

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
import errno
import functools
import json
import math
import os
import re

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd

from utk_curio.sandbox.util.rasters import is_dataset


def _register_pandas_arrow_types():
    """Register pandas' pyarrow types for periods and intervals,
    ``pandas.period`` and ``pandas.interval``, in this process.

    A stored table holds a column of periods or of intervals in these types
    (:func:`_arrow_typed_columns`). pyarrow reads such a column in its type
    only when the type is registered when it opens the file, and pandas
    registers the types only when it first converts such a column, or when
    ``pd.read_parquet`` runs. So a fresh process that opened the file with
    pyarrow alone, as the Arrow route and the JSON preview do, read a month
    as its number (``648``) and an interval as a struct of its two ends.
    Each reader of a stored table imports this module, so this module
    registers the types when it loads. A conversion of one value of each
    type registers it through pandas' public API.
    """
    import pyarrow as pa

    pa.array(pd.period_range("2024-01", periods=1, freq="M").array)
    pa.array(pd.arrays.IntervalArray.from_breaks([0, 1]))


_register_pandas_arrow_types()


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
    """*val* parsed as JSON when it is text that starts with ``{``, past its
    white space, and is JSON, else *val* itself. Text that starts with ``{``
    and is no JSON, such as a template, stays as it is, and nothing is
    printed for it: a table can hold it in thousands of cells."""
    try:
        if isinstance(val, str) and val.strip().startswith('{'):
            return json.loads(val)
    except Exception:  # noqa: BLE001 - text that is no JSON stays as it is
        return val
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


def frame_of_features(features):
    """The GeoDataFrame of *features*, a FeatureCollection's. With no features
    it has its geometry column too, which ``from_features`` of geopandas
    before 1.2 makes from the rows it reads: a layer with no rows, such as a
    new one in Map Editor with nothing drawn in it yet, is a geo table
    (:func:`is_geospatial_frame`), so it keeps its layer's name and coordinate
    system, and can be written as GeoJSON."""
    return gpd.GeoDataFrame.from_features(features, columns=None if features else ["geometry"])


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

def text_of_each_value(series):
    """*series* as the text of each value, an ``object`` column, a missing
    value as None: how the page shows a period or an interval, and how the
    file holds an index level of them. The column is built as ``object``:
    pandas' ``map`` infers a column of text, which holds a missing value as
    NaN."""
    return pd.Series(
        [None if _is_missing_value(value) else str(value) for value in series.astype(object)],
        index=series.index, name=series.name, dtype=object,
    )


def periods_and_intervals_as_text(frame):
    """*frame* with each column of periods or of intervals as the text of
    each value, a missing value as None (:func:`text_of_each_value`): how
    the JSON route, the Arrow route (``parsers.arrow_page_batch``) and a
    JavaScript node send such a column. *frame* itself when it has none.

    A missing interval is a float NaN, which ``json.dumps`` writes as
    ``NaN``, so a JavaScript node got ``NaN`` where both routes send
    ``null``. A GeoDataFrame stays a GeoDataFrame.
    """
    positions = [
        position for position, dtype in enumerate(frame.dtypes)
        if isinstance(dtype, (pd.PeriodDtype, pd.IntervalDtype))
    ]
    if not positions:
        return frame
    frame = frame.copy(deep=False)
    for position in positions:
        frame.isetitem(position, text_of_each_value(frame.iloc[:, position]))
    return frame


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
      back as its values already, a category of text as a category. An
      encoded column is named by its label.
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
      are. Each index level is made storable too
      (:func:`_prepare_index_for_parquet`). An encoded column, or an index
      level held as JSON text, is named by the name of its column in the
      file (:func:`_stored_column_names`), which is text and which no other
      column has.

    The columns are taken by position, so a label that two columns share,
    or a label that is not text, is no matter.
    """
    prepared = frame
    encoded_object_columns = []
    loses = _duckdb_refuses_category if geometry_col is None else _geoparquet_loses_category
    names = _stored_column_names(frame.columns) if geometry_col is None else list(frame.columns)

    for position, dtype in enumerate(frame.dtypes):
        if geometry_col is not None and names[position] == geometry_col:
            continue
        plain = loses(dtype)
        if not (plain or dtype == object or str(dtype) == "geometry"):
            continue  # no cell of this column needs a change
        column = frame.iloc[:, position]
        if plain:
            column = _plain_values(column)
        is_geometry = str(column.dtype) == "geometry"
        if geometry_col is not None and is_geometry:
            continue  # a secondary geometry column, written as GeoParquet
        needs_encoding = (
            (geometry_col is None and is_geometry)
            or (column.dtype == object and _object_column_needs_json_encoding(column))
        )
        if needs_encoding:
            column = column.apply(_encode_object_cell_for_parquet)
            encoded_object_columns.append(names[position])
        if plain or needs_encoding:
            if prepared is frame:
                prepared = frame.copy(deep=False)
            prepared.isetitem(position, column)

    if geometry_col is None and not _only_row_numbers(prepared.index):
        prepared, encoded_levels = _prepare_index_for_parquet(prepared)
        encoded_object_columns.extend(encoded_levels)

    return prepared, encoded_object_columns

def _serialize_parquet_meta(frame_metadata=None, encoded_object_columns=None, crs=None):
    payload = {}
    if frame_metadata:
        payload["frame_metadata"] = frame_metadata
    if encoded_object_columns or crs:
        # Beside a system's name even when empty: a payload with neither of
        # these two keys is read as an older row's own metadata.
        payload["encoded_object_columns"] = encoded_object_columns or []
    if crs:
        payload["crs"] = crs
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

def stored_crs_name(meta_json):
    """The name of its coordinate system a geo table was stored with
    (:func:`crs_name`), from its row's *meta_json*, or None: it had none, or
    the row is from before tables were stored with one."""
    try:
        payload = json.loads(meta_json or "null")
    except ValueError:
        return None
    # An older row's own metadata has no such list, and a "crs" in it is the user's.
    return payload.get("crs") if isinstance(payload, dict) and "encoded_object_columns" in payload else None

#: What pyproj calls a system whose definition gives it no name.
NO_CRS_NAME = "unknown"

def short_crs_name(name):
    """*name*, what a coordinate system calls itself, cut to the 120
    characters a stored table keeps of it, which every answer of its rows
    carries in a header; None for no text."""
    return (name.strip()[:120] or None) if isinstance(name, str) else None

def crs_name(crs):
    """What names *crs*, a frame's own coordinate system, wherever a table in
    it is stored: the EPSG code PROJ finds for it (``EPSG:26916``), else its
    code of another authority (``ESRI:102003``), else, for a projected system
    no code is found for, what it calls itself. None for no system, and for
    one in degrees with no code: the page reads a table in either by its
    numbers.

    A projected system in 3D, and any system beside a vertical one, is named by
    its horizontal part, which says where its shapes lie. A shift to another
    datum that is all zeros (``+towgs84=0,0,0,0,0,0,0``) moves nothing and is
    left out; PROJ finds no code for a system with any other."""
    if crs is None:
        return None
    if crs.is_compound:
        crs = crs.sub_crs_list[0]
    # A shift by a grid has no numbers.
    shift = crs.coordinate_operation.towgs84 if crs.is_bound else None
    if shift and not any(shift):
        crs = crs.source_crs
    if crs.is_projected and len(crs.axis_info) == 3:
        crs = crs.to_2d()
    return _searched_crs_name(crs)

@functools.lru_cache(maxsize=100)
def _searched_crs_name(crs):
    """What :func:`crs_name` finds for *crs*. The last hundred names are kept,
    each by its system's definition, as pyproj tells two systems apart: PROJ
    can search its database for seconds for one, and a node can return a
    hundred tables in one system."""
    from utk_curio.sandbox.util.input_layers import system_code

    epsg = crs.to_epsg()
    found = ("EPSG", epsg) if epsg else crs.to_authority()
    code = "%s:%s" % found if found else None
    if system_code(code):
        return code
    if not crs.is_projected:
        return None
    name = short_crs_name(crs.name)
    return NO_CRS_NAME if name is None or system_code(name) else name

def frame_crs_name(frame):
    """:func:`crs_name` of a geo table's own system, or None when its geometry
    column is gone or holds no shapes, for which geopandas has no ``crs``."""
    try:
        return crs_name(frame.crs)
    except AttributeError:
        return None

def geojson_crs(crs):
    """*crs* as the GeoJSON ``crs`` of a table in it (:func:`crs_name`): a code
    as its OGC urn, and a system with no code by what it calls itself, marked
    ``projected``, for which the page draws no map (``utils/geoCrs.ts``). None
    when it has no name."""
    from utk_curio.sandbox.util.input_layers import system_code

    name = crs_name(crs)
    if name is None:
        return None
    if system_code(name) is None:
        return {"type": "name", "properties": {"name": name, "projected": True}}
    return {"type": "name", "properties": {"name": "urn:ogc:def:crs:" + name.replace(":", "::")}}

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

def kept_geo_table_metadata(frame):
    """What a geo table keeps of its ``metadata`` wherever it is stored: the
    whole of it, its layer's name and type among it, each numpy number in it
    a number of JSON's (:func:`_json_numbers`), or None when it has none. Read
    from ``__dict__``, as :func:`kept_table_metadata` reads a plain table's:
    an attribute lookup would give a column named ``metadata``."""
    metadata = getattr(frame, "__dict__", {}).get("metadata")
    return _json_numbers(metadata) if metadata else None

#: Why a geo table whose ``metadata`` nests deeper than :func:`_json_numbers`
#: walks is not kept.
METADATA_NESTED_TOO_DEEP = "the geo table's metadata is nested too deep to write as JSON"

def _json_numbers(value):
    """*value*, a frame's ``metadata``, with each numpy number in it, at any
    depth and as a key, the Python number JSON writes as a number, and each
    number that is not finite None (:func:`_json_safe_value`).

    A ``metadata`` nested deeper than this walk goes, about 1,000 levels, or
    one that holds itself, is refused in words
    (:data:`METADATA_NESTED_TOO_DEEP`, ``ValueError``), as
    :func:`_json_safe_value` refuses a value: a node's run fails in them, and
    the store keeps nothing of the table. The refusal adds no frame to the
    walk, so it takes every value it took before."""
    if isinstance(value, (np.integer, np.floating, np.bool_)):
        value = value.item()
    try:
        if isinstance(value, dict):
            return {
                key.item() if isinstance(key, (np.integer, np.floating, np.bool_)) else key: _json_numbers(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [_json_numbers(item) for item in value]
    except RecursionError:
        # From None: a node's run shows its traceback, whose last line says
        # these words, not Python's own error.
        raise ValueError(METADATA_NESTED_TOO_DEEP) from None
    return _json_safe_value(value)

def restore_table_metadata(frame, frame_metadata):
    """*frame*, a plain table read back, with the part label its stored
    *frame_metadata* holds (:func:`kept_table_metadata`)."""
    kept = part_label_only(frame_metadata)
    if kept:
        frame.__dict__["metadata"] = kept
    return frame

#: The key of a geo table's ``metadata``, in the store and in the GeoJSON a
#: page reads (``frameOf`` in ``utils/grammarInput.ts``), that holds what a Map
#: Editor says of the table beside it (``feature_edits._noted``): ``name``, the
#: one its map shows the table by, which a map after it reads the table by
#: too; ``made``, true of a layer drawn there; and ``single``, true of the one
#: table the node had, beside such a layer, which a map after it loads in the
#: place it has with none (``autkSourcesFrom`` in ``utils/autkInput.ts``). A
#: frame read back holds it as an attribute of this name, apart from its
#: ``metadata``, which node code reads; no store keeps that attribute.
MAP_EDITOR = "curioMapEditor"

def map_editor_note(held) -> dict:
    """What a Map Editor says of a table (:data:`MAP_EDITOR`), from what holds
    it: a frame's ``__dict__``, or a ``metadata``. Empty for any other."""
    note = held.get(MAP_EDITOR) if isinstance(held, dict) else None
    return note if isinstance(note, dict) else {}

def restore_geo_table_metadata(frame, metadata):
    """*frame*, a geo table read back, with the *metadata* it was stored with,
    what a Map Editor says of it (:data:`MAP_EDITOR`) taken out of it."""
    if isinstance(metadata, dict) and MAP_EDITOR in metadata:
        metadata = dict(metadata)
        frame.__dict__[MAP_EDITOR] = metadata.pop(MAP_EDITOR)
    if metadata:
        frame.__dict__["metadata"] = metadata
    return frame

def rows_numbered_from_0(frame):
    """*frame*, a plain table read back from its file, with a ``RangeIndex``
    from 0 when it has no columns and its index is row numbers
    (:func:`_only_row_numbers`): the file of such a table holds its row
    numbers as its one column (:data:`ROW_NUMBERS_COLUMN`), which pyarrow
    reads back as an index of integers. These readers number its rows so,
    as a table of row numbers with columns reads back: the store's
    (:func:`_restore_frame_from_parquet`), a saved output's read in place
    (``parsers.load_dataset_parquet``), the one ``curio_load_data`` reads
    a dataset with (``catalog_helpers._read_parquet``), and the catalog's
    preview (``tabular_preview.load_parquet_frame``). A dataset's loader
    line that reads its file by path with ``pd.read_parquet``
    (``catalog_item.loader_snippet``) gets the same labels, 0 to n-1, as an
    ``int64`` index."""
    if frame.shape[1] == 0 and _only_row_numbers(frame.index):
        return frame.set_axis(pd.RangeIndex(len(frame)), axis=0)
    return frame

def _restore_frame_from_parquet(frame, encoded_object_columns, geometry_col=None, source=None, whole=None):
    """*frame*, a table read back from its file, with each column that the
    file holds as JSON text (:func:`_prepare_frame_for_parquet`) as its
    values again.

    A plain table (``geometry_col`` None) names such a column by the name of
    its column in the file (:func:`_stored_column_names`), which the readers
    get again from the labels that pyarrow reads back. A label that is not
    text was named by itself before the file kept the labels: the name of
    its column in the file is its text, so such a file decodes too. A geo
    table names such a column by its label. An index level is named by its
    column in the file too, which the ``pandas`` key of *source*, the file
    (a path, a file object or its Arrow schema), names
    (:func:`_decode_index_levels`). *whole*, when *frame* holds the file's
    first rows alone, is the file as a ``pq.ParquetFile``, by whose whole
    column a level is decoded or kept as its text.

    With no column named, each ``object`` column that holds JSON objects is
    decoded, as a file written before the decode record had them.

    A plain table with no columns gets its rows numbered from 0
    (:func:`rows_numbered_from_0`).
    """
    if geometry_col is None:
        frame = rows_numbered_from_0(frame)
    if encoded_object_columns:
        if geometry_col is None:
            wanted = {str(name) for name in encoded_object_columns}
            names = _stored_column_names(frame.columns)
            positions = [position for position, name in enumerate(names) if name in wanted]
        else:
            positions = [
                position for position, label in enumerate(frame.columns)
                if label in encoded_object_columns
            ]
        for position in positions:
            frame.isetitem(position, frame.iloc[:, position].apply(_decode_object_cell_from_parquet))
        if geometry_col is None:
            # No level is called as a column is (_index_names_shown).
            frame = _decode_index_levels(frame, wanted.difference(names), source, whole)
        return frame

    for position, dtype in enumerate(frame.dtypes):
        if geometry_col is not None and frame.columns[position] == geometry_col:
            continue
        if dtype == object:
            frame.isetitem(position, frame.iloc[:, position].apply(safe_json_loads))

    return frame

class FirstRows:
    """The first rows of a stored table, as a preview reads them
    (:func:`stored_table`): *frame*, those rows; *total*, the rows the table
    has; and *levels*, what the file of a plain table stores of its index
    levels (:func:`stored_index_levels`), which a few rows cannot tell."""

    def __init__(self, frame, total, levels=None):
        self.frame = frame
        self.total = total
        self.levels = levels

def stored_table(kind, source, encoded_object_columns, frame_metadata, rows=None):
    """The table of *kind*, ``dataframe`` or ``geodataframe``, that the
    Parquet file *source*, a path or a file object, keeps, with what the
    store keeps beside it: *encoded_object_columns*, the columns the file
    holds as JSON text (:func:`_restore_frame_from_parquet`), and
    *frame_metadata*. The one read of a stored table, the server's
    (``parsers.load_from_duckdb``) and that of a run's or a read's own
    process (``child.rebuild_input``). A geo table is opened where
    ``reads/geo_open.py`` allows it.

    With *rows*, its first *rows* rows alone (:class:`FirstRows`), read from
    the file and no further. An index level the file keeps as JSON text is
    then decoded, or kept as its text, as its whole column in the file
    decides (:func:`level_holds_labels`, which scans that column a batch at a
    time), as a read of the whole table does: a dict past the first rows
    keeps it as text."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    if kind == "geodataframe":
        from utk_curio.sandbox.reads import geo_open

        frame = geo_open.geoframe(source, rows=rows)
        frame = _restore_frame_from_parquet(
            frame, encoded_object_columns, geometry_col=active_geometry_name(frame),
        )
        restore_geo_table_metadata(frame, frame_metadata)
        return frame if rows is None else FirstRows(frame, pq.read_metadata(source).num_rows)
    if rows is None:
        frame = _restore_frame_from_parquet(pd.read_parquet(source), encoded_object_columns, source=source)
        return restore_table_metadata(frame, frame_metadata)
    with pq.ParquetFile(source) as parquet_file:
        schema, total = parquet_file.schema_arrow, parquet_file.metadata.num_rows
        batches = [next(parquet_file.iter_batches(batch_size=rows))] if rows > 0 and total > 0 else []
        frame = _restore_frame_from_parquet(
            pa.Table.from_batches(batches, schema=schema).to_pandas(),
            encoded_object_columns, source=schema, whole=parquet_file,
        )
    return FirstRows(restore_table_metadata(frame, frame_metadata), total, stored_index_levels(schema))

# Suffix for the parquet object-column decode sidecar. Distinct from
# ``file_meta``'s ``<file>.meta.json`` counts sidecar. They live next to the
# same data file and must not clobber each other.
PARQUET_DECODE_SIDECAR_SUFFIX = ".decode.json"

#: Why a list or dict nested deeper than :func:`_json_safe_value` walks is
#: not written as JSON.
NESTED_TOO_DEEP_TO_WRITE = "the value is nested too deep to write as JSON"

def _json_safe_value(value):
    """Recursively replace JSON-invalid floats (NaN, +Inf, -Inf) with ``None``.

    ``json.dumps`` defaults to ``allow_nan=True``, which emits bare ``NaN`` /
    ``Infinity`` tokens, accepted by Python's lenient ``json.loads`` on the
    round-trip back, but *invalid* JSON that the browser's strict parser (and any
    other conformant reader, e.g. a published bundle part) rejects. Scrub the
    value here so artifacts are always valid JSON at rest. ``np.float64`` is a
    ``float`` subclass so it is covered; ``np.float32`` and friends are caught via
    the explicit ``np.floating`` check.

    A list or dict nested deeper than this walk goes, about 1,000 levels
    (Python's recursion limit), or one that holds itself, is refused in
    words (:data:`NESTED_TOO_DEEP_TO_WRITE`, ``ValueError``), though
    Python's parser reads JSON about 10,000 levels deep. The refusal adds
    no frame to the walk, so it takes every value it took before.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.floating):
        return float(value) if np.isfinite(value) else None
    try:
        if isinstance(value, dict):
            return {key: _json_safe_value(sub) for key, sub in value.items()}
        if isinstance(value, (list, tuple)):
            return [_json_safe_value(sub) for sub in value]
    except RecursionError:
        # From None: a node's run shows its traceback, whose last line says
        # these words, not Python's own error.
        raise ValueError(NESTED_TOO_DEEP_TO_WRITE) from None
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


#: The names pyarrow gives the columns of the index levels it stores with no
#: name, and pandas' own ``to_parquet`` the column of a level named as a
#: column (``set_index('borough', drop=False)``). A level kept in such a
#: column reads back with no name when the ``name`` of its entry in the
#: ``pandas`` key is the column's name or None, and under that ``name``,
#: its own, otherwise (:func:`_level_name`). A ``RangeIndex`` kept in the key
#: alone reads back under its name, such a name among them, and
#: :func:`_index_names_shown` shows a level named so as one with no name.
_GENERATED_INDEX_NAME = re.compile(r"^__index_level_\d+__$")


def _index_names_shown(level_names, column_names):
    """The names of index levels called *level_names* beside columns called
    *column_names* (text): what the page shows the levels as, and the names
    of their columns in the stored file.

    A level with a name is shown under the text of that name. A level with
    no name, an empty name or a name that pyarrow keeps for itself
    (``__index_level_0__``) is ``index``, or ``level_<n>`` in a
    ``MultiIndex``, as ``reset_index`` names it. When a column, or a level
    before it, holds that name (DuckDB reads names with no case), the level
    is ``level_<n>``, with ``_1``, ``_2``, ... added until the name is free.
    Names are compared as DuckDB compares them, with no case in A to Z
    (:data:`_ASCII_SMALL`). So no level takes the name of a column, and
    DuckDB renames no column.
    """
    taken = {name.translate(_ASCII_SMALL) for name in column_names}
    shown_names = []
    for position, name in enumerate(level_names):
        shown = "" if name is None else str(name)
        if not shown or _GENERATED_INDEX_NAME.match(shown):
            shown = "index" if len(level_names) == 1 else f"level_{position}"
        if shown.translate(_ASCII_SMALL) in taken:
            base = shown = f"level_{position}"
            count = 0
            while shown.translate(_ASCII_SMALL) in taken:
                count += 1
                shown = f"{base}_{count}"
        taken.add(shown.translate(_ASCII_SMALL))
        shown_names.append(shown)
    return shown_names


#: Each ASCII capital to its small letter: how DuckDB compares two column
#: names with no case. DuckDB keeps ``Straße`` beside ``Strasse``, and
#: ``Émile`` beside ``émile``.
_ASCII_SMALL = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _stored_column_names(labels):
    """The names of the columns with the labels *labels* in the stored file:
    what the page shows them as, on the JSON route as on the Arrow route.

    Each name is the text of its label (a label ``0`` is ``0``, a tuple is
    its text). An empty label is ``C<n>``, as DuckDB names the first one,
    and so is a missing one (None or NaN), which pyarrow can read back as
    either. DuckDB named a missing label ``nan`` and a second empty label
    ``_1``. When a column before it holds that name, compared with no ASCII
    case because DuckDB compares names so (:data:`_ASCII_SMALL`), ``_1``,
    ``_2``, ... is added until the name is free: ``Status`` and ``status``
    are ``Status`` and ``status_1``, and two columns ``a`` are ``a`` and
    ``a_1``. A file written before the file kept the labels has no key, and
    DuckDB gave its columns names that are not empty and that no other
    column has with no ASCII case. This function gives such names back as
    they are, so such a file reads back under its own names. The
    writer gives DuckDB these names, so DuckDB renames no column, and the
    file's ``pandas`` key gives each column its label again
    (:func:`_labels_as_stored`). A reader gets the same names from the
    labels that it reads back.

    Each name remembers the last number that it took, so a table of
    thousands of columns of one label gets its names in one pass.
    """
    taken = set()
    last_number = {}
    names = []
    for position, label in enumerate(labels):
        name = label if isinstance(label, str) else "" if _is_missing_value(label) else str(label)
        if not name:
            name = f"C{position}"
        key = name.translate(_ASCII_SMALL)
        if key in taken:
            # Each number below the last one was taken, and stays taken.
            number = last_number.get(key, 0)
            while True:
                number += 1
                candidate = f"{name}_{number}"
                if candidate.translate(_ASCII_SMALL) not in taken:
                    break
            last_number[key] = number
            name = candidate
        taken.add(name.translate(_ASCII_SMALL))
        names.append(name)
    return names


def _only_row_numbers(index):
    """Whether *index* holds only the numbers of rows: one level, with no
    name, whose labels are integers, in any dtype (a category, objects or
    sparse values of integers among them, which the file holds as
    integers). A table read from a file numbers its rows from 0, and a
    filter, a sort, a slice or ``pd.concat`` of it leaves the numbers of
    the rows it kept. They say nothing about a row but where it was, so no
    reader shows them, and the next node gets the rows numbered from 0.

    Objects are judged by the labels they hold, not by the categories that
    a category could hold: a category of integers beside a category of text
    it does not use holds row numbers, as the file holds them."""
    if isinstance(index, pd.MultiIndex) or index.name is not None:
        return False
    dtype = index.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        dtype = dtype.categories.dtype
    if isinstance(dtype, pd.SparseDtype):
        dtype = dtype.subtype
    if pd.api.types.is_integer_dtype(dtype):
        return True
    if dtype != object:
        return False
    return pd.api.types.infer_dtype(np.asarray(index, dtype=object), skipna=True) == "integer"


def index_column_names(frame):
    """The names of *frame*'s index levels as columns: what the page shows
    them as, and what a CSV export writes them as. ``[]`` for row numbers
    (:func:`_only_row_numbers`), a ``RangeIndex`` with no name among them.
    An index with a name is shown, a ``RangeIndex`` too.

    The names come from :func:`_index_names_shown`, beside the names of
    *frame*'s columns in the stored file (:func:`_stored_column_names`).
    """
    if _only_row_numbers(frame.index):
        return []
    return _index_names_shown(list(frame.index.names), _stored_column_names(frame.columns))


def _made_columns(empty, levels):
    """Those of *levels*, the names the page shows the index levels of
    *empty* as, that pandas' ``reset_index()`` makes a column of under
    exactly that name: the next node reads each so after
    ``input_0.reset_index()``. None when ``reset_index()`` raises, which it
    does when a level's name is a column's. A level whose name is not that
    text makes another column: one called ``2023`` a column labelled with
    the number, one with an empty name a column called ``""``. *empty* is
    the table with no rows, so no row is read."""
    if not levels or empty.index.nlevels != len(levels):
        return []
    try:
        made = list(empty.reset_index().columns[:len(levels)])
    except Exception:  # noqa: BLE001 - reset_index() raises, so it makes no level a column
        return []
    return [name for name, label in zip(levels, made) if isinstance(label, str) and label == name]


def index_levels(frame, stored=None):
    """``(levels, resettable)`` of *frame*, a plain table: the names the
    page shows its index levels as (:func:`index_column_names`), and those
    of them that the next node's ``reset_index()`` makes a column of under
    exactly that name (:func:`_made_columns`).

    *stored* is what the file *frame* was read from stores
    (:func:`stored_index_levels`), which a read of its first rows cannot
    tell: an index with no name of ``[1, 2, 'a']`` is a level, and its
    first two rows look like row numbers. It is taken when it fits
    *frame*: as many levels as *frame*'s index has, or none for row
    numbers. A file another writer made can keep an index its key names as
    no level, as pandas' own ``to_parquet`` keeps a ``RangeIndex`` with a
    name, and *frame* is judged by itself then. Of the readers that hand
    *stored*, only the Data Catalog's preview meets such a file, one
    uploaded to the catalog: the writer keeps every level but row numbers
    as a column (:func:`_index_as_stored`), so no file Curio writes
    reaches that branch.

    Nor is *stored* taken when one of its levels has the name of one of
    *frame*'s columns as :func:`index_as_columns` names them, or of another
    level, with no ASCII case (:data:`_ASCII_SMALL`): the page would hold
    two columns of one name, which fails it. The key's names are judged
    beside the columns a reader names (:func:`stored_index_columns`), so
    only a file whose labels its key and its reader name apart reaches
    this branch, and *frame* is judged by itself then.
    """
    if stored is not None:
        levels = stored[0]
        if (len(levels) == frame.index.nlevels) if levels else _only_row_numbers(frame.index):
            folded = [str(level).translate(_ASCII_SMALL) for level in levels]
            taken = {name.translate(_ASCII_SMALL) for name in _stored_column_names(frame.columns)} if levels else set()
            if len(set(folded)) == len(folded) and taken.isdisjoint(folded):
                return stored
    levels = index_column_names(frame)
    return levels, _made_columns(frame.iloc[:0], levels)


def _pandas_key(schema):
    """The ``pandas`` key of the file whose Arrow schema is *schema*, as a
    dict: None when the file has none, or one that is no JSON object."""
    raw = (schema.metadata or {}).get(b"pandas")
    if not raw:
        return None
    try:
        key = json.loads(raw)
    except ValueError:
        # A key that is no JSON names no index: the file's columns are the
        # table's own.
        return None
    return key if isinstance(key, dict) else None


def _index_fields(schema, key):
    """The names of the columns of the file whose Arrow schema is *schema*
    that its ``pandas`` key *key* names as the index levels, in their
    order. pandas' own ``to_parquet`` keeps a ``RangeIndex`` in the key
    alone, in no column."""
    named = key.get("index_columns")
    if not isinstance(named, list):
        return []
    fields = set(schema.names)
    return [name for name in named if isinstance(name, str) and name in fields]


def _key_entry(key, field):
    """The entry of the ``pandas`` key *key* for the file's column *field*:
    the last whose ``field_name`` it is, as pyarrow takes it, or None."""
    entries = key.get("columns")
    return next(
        (column for column in reversed(entries if isinstance(entries, list) else [])
         if isinstance(column, dict) and column.get("field_name") == field),
        None,
    )


def _distinct_with_no_case(names):
    """Whether *names*, text, are none of them empty and no two of them one
    name with no ASCII case (:data:`_ASCII_SMALL`): :func:`_stored_column_names`
    gives such names back as they are. All of them are folded in one pass,
    so a file of thousands of columns asks it cheaply."""
    if "" in names:
        return False
    folded = "\0".join(names).translate(_ASCII_SMALL).split("\0")
    return len(folded) == len(names) and len(set(folded)) == len(names)


def _names_read(schema, key, held=()):
    """The names that a reader of the file whose Arrow schema is *schema*
    and whose ``pandas`` key is *key* gives its columns but *held*, those of
    its index levels: :func:`_stored_column_names` of the label the key
    gives each column back, as :func:`index_as_columns` names the columns
    of the table read: the label ``status`` beside ``Status`` is
    ``status_1``, and an empty or missing label at position n is ``C<n>``.
    The writer calls each column so, so a file it made gives the columns'
    own names.

    When the key's ``column_indexes`` says the labels are text
    (:func:`_labels_read_as_text`), each label is the ``name`` of its
    column's entry, else the column's own name. Any other labels are taken
    from the table with no rows that pyarrow reads from the file, which
    casts them by that ``column_indexes``: the text ``"False"`` of pandas'
    own ``to_parquet`` is the label ``True``, as ``bool("False")`` is, and
    ``"('n', '2023')"`` is ``('n', 2023)``. When pyarrow cannot read the
    file, they come from the entries. These are a reader's names on
    Curio's files and on the pandas files the tests pin; a key made by hand
    can give a column a label otherwise."""
    names = [name for name in schema.names if name not in held]
    if isinstance(key, dict) and not _labels_read_as_text(key):
        empty = _empty_frame(schema)
        if empty is not None and empty.shape[1] == len(names):
            return _stored_column_names(empty.columns)
    entries = key.get("columns") if isinstance(key, dict) else None
    labels_of = {}
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and "name" in entry and isinstance(entry.get("field_name"), str):
            # A column's last entry, as pyarrow takes it.
            labels_of[entry["field_name"]] = entry["name"]
    labels = [labels_of.get(name, name) for name in names]
    if labels == names and _distinct_with_no_case(names):
        return names
    return _stored_column_names(labels)


def _level_name(key, field):
    """The own name of the index level that a file keeps in its column
    *field*, from its ``pandas`` key *key*: the column's name, but for a
    column pyarrow calls ``__index_level_<n>__``. pandas' own
    ``to_parquet`` calls the column of a level with no name, or of one
    named as a column (``set_index('borough', drop=False)``), so, and its
    entry in the key holds the level's own name, which pyarrow reads back.
    The writer calls each level's column by the name the page shows it as
    (:func:`_index_names_shown`), which is never such a name."""
    if not _GENERATED_INDEX_NAME.match(field):
        return field
    entry = _key_entry(key, field)
    name = None if entry is None else entry.get("name")
    return name if name is None or isinstance(name, (str, int, float, bool)) else field


def _null_count(metadata, field):
    """How many values of the column *field* are missing in the parquet file
    whose metadata is *metadata*, summed over the statistics of its row
    groups: None when *metadata* is None, or when the statistics of a row
    group count no missing value of the column."""
    if metadata is None:
        return None
    paths = metadata.schema
    position = next((index for index in range(len(paths)) if paths.column(index).path == field), None)
    if position is None:
        return None
    count = 0
    for group in range(metadata.num_row_groups):
        statistics = metadata.row_group(group).column(position).statistics
        if statistics is None or not statistics.has_null_count:
            return None
        count += statistics.null_count
    return count


def _stores_row_numbers(schema, key, fields, metadata=None):
    """Whether the index that the file whose Arrow schema is *schema* stores
    in its columns *fields* is row numbers (:func:`_only_row_numbers`): one
    level with no name, of integers. pyarrow calls such a level's column
    ``__index_level_0__`` and reads it back with no name. The writer stores
    row numbers so only for a table with no columns
    (:data:`ROW_NUMBERS_COLUMN`); pandas' own ``to_parquet`` stores any
    index of integers that is no ``RangeIndex`` so. A level of text is no
    row numbers, whatever its column is called.

    Nor is a level of integers that the statistics in *metadata*, the
    file's, count a missing value of: pandas' own ``to_parquet`` stores an
    index of nullable integers (``Int64``) as integers, and pyarrow reads it
    back with a missing value as floats, which a reader shows. Without such
    a count the level is judged by its type alone, so the writer's own row
    numbers stay row numbers."""
    import pyarrow as pa

    if len(fields) != 1 or not _GENERATED_INDEX_NAME.match(fields[0]):
        return False
    entry = _key_entry(key, fields[0])
    if entry is not None and entry.get("name") not in (None, fields[0]):
        # A level with a name of its own, which pyarrow reads back.
        return False
    kind = schema.field(fields[0]).type
    if pa.types.is_dictionary(kind):
        kind = kind.value_type
    return pa.types.is_integer(kind) and not _null_count(metadata, fields[0])


def _stored_index(schema, metadata=None):
    """``(key, columns)``: the ``pandas`` key of the file whose Arrow schema
    is *schema*, as a dict (None when it has none), and
    :func:`stored_index_columns` of the file, whose metadata is
    *metadata*."""
    key = _pandas_key(schema)
    if key is None:
        return None, {}
    fields = _index_fields(schema, key)
    if not fields:
        return key, {}
    if _stores_row_numbers(schema, key, fields, metadata):
        return key, {fields[0]: None}
    shown = _index_names_shown(
        [_level_name(key, field) for field in fields], _names_read(schema, key, set(fields)),
    )
    return key, dict(zip(fields, shown))


def stored_index_columns(schema, metadata=None):
    """``{column: name}`` for each column of the file whose Arrow schema is
    *schema* that holds an index level, in the index's order: the name the
    page shows the level as, or None for row numbers, which no reader shows
    (:func:`_stores_row_numbers`, which counts a level's missing values in
    *metadata*, the file's, when given). ``{}`` when the file's ``pandas``
    key names no level.

    Each level is shown by its own name beside the names a reader gives the
    file's other columns (:func:`_level_name`, :func:`_names_read`,
    :func:`_index_names_shown`), as both routes of ``/get`` show it. The
    writer calls each level's column by the name the page shows it as, so a
    name is its column's: a level named ``np.float32(0.1)`` is ``0.1``,
    which a reader of the rows shows as ``0.10000000149011612``. A file
    pandas' own ``to_parquet`` wrote calls the column of a level with no
    name, or of one named as a column, ``__index_level_<n>__``: a level
    with no name is shown as ``index``, and ``set_index('borough',
    drop=False)`` as ``level_0``.
    """
    return _stored_index(schema, metadata)[1]


def stored_column_names(schema):
    """``{column: name}`` for each column of the file whose Arrow schema is
    *schema* that holds no index level, in the file's order: the name a
    reader of the file's rows shows it by (:func:`_names_read`), which the
    catalog's preview shows on the files :func:`_names_read` names.
    ``status`` beside ``Status`` is ``status_1``, and an empty label at
    position n is ``C<n>``. A file the writer made gives each column its
    own name."""
    key = _pandas_key(schema) or {}
    held = set(_index_fields(schema, key)) if key else set()
    others = [name for name in schema.names if name not in held]
    return dict(zip(others, _names_read(schema, key, held)))


def stored_range_level(schema, rows):
    """``(name, labels)`` of the ``RangeIndex`` with a name that pandas' own
    ``to_parquet`` keeps in the ``pandas`` key alone, in no column, of the
    file whose Arrow schema is *schema* and which holds *rows* rows: the
    name the page shows it as, beside the names a reader gives the file's
    columns (:func:`_index_names_shown`, :func:`_names_read`), and its
    labels, a ``range``. None when the key keeps no such index: pyarrow
    reads a ``RangeIndex`` with no name as row numbers, and leaves out one
    whose length is not the file's. The writer keeps a plain table's
    ``RangeIndex`` with a name as a column (:func:`_index_as_stored`), so of
    the plain tables only a file another writer made holds one, such as a
    file uploaded to the Data Catalog. A GeoDataFrame, which Curio saves
    with geopandas' ``to_parquet``, keeps it in the key alone too, and no
    reader of a geo table's rows in the catalog shows its index."""
    key = _pandas_key(schema)
    named = None if key is None else key.get("index_columns")
    if not isinstance(named, list) or len(named) != 1 or not isinstance(named[0], dict):
        return None
    kept = named[0]
    bounds = [kept.get(part) for part in ("start", "stop", "step")]
    if kept.get("kind") != "range" or not isinstance(kept.get("name"), (str, int, float, bool)):
        return None
    if not all(type(bound) is int for bound in bounds) or bounds[2] == 0 or len(range(*bounds)) != rows:
        return None
    return _index_names_shown([kept["name"]], _names_read(schema, key))[0], range(*bounds)


def stored_index_levels(schema, metadata=None):
    """``(levels, resettable)`` of the plain table whose file has the Arrow
    schema *schema*, from the file's ``pandas`` key, with no row read: the
    names the page shows its index levels as (:func:`stored_index_columns`,
    with *metadata*, the file's, when given), and those of them that the
    next node's ``reset_index()`` makes a column of under exactly that name
    (:func:`_resettable_levels`). ``([], [])`` for row numbers, which the
    writer stores as no level, or as the one column of a table with no
    columns (:func:`_index_as_stored`). Both routes of ``/get`` name a
    stored table's levels so.
    """
    key, index = _stored_index(schema, metadata)
    levels = [name for name in index.values() if name is not None]
    if not levels:
        return [], []
    return levels, _resettable_levels(schema, key, list(index), levels)


#: The ``pandas_type`` and ``numpy_type`` of column labels, in a ``pandas``
#: key's ``column_indexes``, that pyarrow reads back as text: pandas' own
#: ``to_parquet`` of labels of text, and the writer's of labels of text
#: with a name (:func:`_labels_as_stored`).
_TEXT_LABEL_TYPES = frozenset({"unicode", "string", "object"})
_TEXT_LABEL_NUMPY_TYPES = frozenset({"str", "string", "object"})


def _labels_read_as_text(key):
    """Whether the key's ``column_indexes`` is ``[]`` or one level of text,
    so that pyarrow reads the column labels of a file whose ``pandas`` key
    is *key* back as their entries' ``name`` itself. Labels of any other
    key are read back from pyarrow: it casts labels of one level of another
    type (booleans, numbers, dates) from that text to the type, and reads
    the labels of several levels, a ``pivot_table``'s, as the tuples the
    text holds, each part cast by its level's type. Some of those keys are
    read as their text all the same, such as labels of numbers and text,
    which pyarrow does not cast."""
    column_indexes = key.get("column_indexes", [])
    if not isinstance(column_indexes, list) or len(column_indexes) > 1:
        return False
    return not column_indexes or (
        isinstance(column_indexes[0], dict)
        and column_indexes[0].get("pandas_type") in _TEXT_LABEL_TYPES
        and column_indexes[0].get("numpy_type") in _TEXT_LABEL_NUMPY_TYPES
    )


def _resettable_levels(schema, key, fields, levels):
    """Those of *levels*, the names the page shows the index levels kept in
    the columns *fields* as, that the next node's ``reset_index()`` makes a
    column of under exactly that name (:func:`_made_columns`), on the table
    with no rows that pyarrow reads from the file whose Arrow schema is
    *schema* and whose ``pandas`` key is *key*: none when pyarrow cannot
    read the key.

    Labels of several levels, a ``pivot_table``'s, make each level a
    column labelled by a tuple, which is no name. With labels of text, the
    table is cut to the columns ``reset_index()`` can ask of
    (:func:`_cut_for_reset_index`), and pyarrow converts no other column.
    Labels of any other kind are the whole table's: pandas finds a name
    among them by their dtype, ``1`` as ``True`` among objects, and a
    date's text among dates.
    """
    column_indexes = key.get("column_indexes", [])
    if isinstance(column_indexes, list) and len(column_indexes) > 1:
        return []
    cut = _cut_for_reset_index(schema, key, fields)
    empty = None if cut is None else _empty_frame(cut)
    if empty is None:
        empty = _empty_frame(schema)
    return [] if empty is None else _made_columns(empty, levels)


class _LastEmptyFrame:
    """The schema :func:`_empty_frame` read last, and its answer, so the
    names of a file's columns and of its levels read the table once. Both
    are one tuple, ``last``, swapped whole, so a thread that reads it gets a
    schema with that schema's own answer. The schema is the key itself,
    compared by ``is``: the tuple holds it, so no other schema takes its id,
    and its metadata, the ``pandas`` key among it, is part of it."""

    def __init__(self):
        self.last = (None, None)


_EMPTY_FRAMES = _LastEmptyFrame()


def _empty_frame(schema):
    """The table with no rows that pyarrow reads from a file whose Arrow
    schema is *schema*, or None when it cannot read its ``pandas`` key.
    The same table goes to each caller that asks of the same schema
    (:class:`_LastEmptyFrame`), so no caller changes it: they ask it of its
    column labels, and :func:`_made_columns` of its index too, through
    ``nlevels`` and ``reset_index()``, which makes a new table."""
    last_schema, last = _EMPTY_FRAMES.last
    if last_schema is schema:
        return last
    try:
        empty = schema.empty_table().to_pandas()
    except Exception:  # noqa: BLE001 - pyarrow cannot read the key: no table to ask
        empty = None
    _EMPTY_FRAMES.last = (schema, empty)
    return empty


def _cut_for_reset_index(schema, key, fields):
    """The Arrow schema of the file whose schema is *schema* and whose
    ``pandas`` key is *key*, cut to the columns that ``reset_index()`` can
    find a level's name among: the index levels' columns *fields*, and each
    column whose label is ``index``, ``level_<n>``, or a level's own name
    or column. Among labels of text, ``reset_index()`` asks only whether a
    name is one of them, so no other column changes what it makes. The key
    stays whole, so pyarrow reads each entry of it as it does for the
    whole table. None when the labels are not all text, or *key* is not as
    pandas and the writer write one; the whole table is read then."""
    import pyarrow as pa

    if not _labels_read_as_text(key):
        return None
    entries = key.get("columns")
    if not isinstance(entries, list):
        return None
    by_field = {}
    for entry in entries:
        field = entry.get("field_name") if isinstance(entry, dict) and "name" in entry else None
        if not isinstance(field, str) or not field:
            return None
        # pyarrow takes a column's last entry, as here.
        by_field[field] = entry
    names = schema.names
    if any(field not in by_field for field in fields) or len(set(names)) != len(names):
        return None
    index_columns = key["index_columns"]
    asked = {"index", *fields, *(f"level_{position}" for position in range(len(index_columns)))}
    for level in [*(by_field[field] for field in fields), *(d for d in index_columns if isinstance(d, dict))]:
        if isinstance(level.get("name"), str):
            asked.add(level["name"])
    held = set(fields)
    kept = []
    for position, name in enumerate(names):
        if name in held:
            kept.append(position)
            continue
        entry = by_field.get(name)
        label = name if entry is None else entry["name"]
        if not isinstance(label, str):
            return None
        if label in asked:
            kept.append(position)
    return pa.schema([schema.field(position) for position in kept], metadata={b"pandas": schema.metadata[b"pandas"]})


def _level_values(index, position):
    """The values of level *position* of *index*, one for each row, as an
    array. A ``MultiIndex`` level of integers or booleans with a missing
    entry gives pandas' nullable type of the level, with ``<NA>`` for that
    entry. ``get_level_values`` gives such a level as floats, and a float
    changes an integer above 2**53."""
    if not isinstance(index, pd.MultiIndex):
        return index.array
    level = index.levels[position]
    codes = index.codes[position]
    dtype = level.dtype
    if isinstance(dtype, np.dtype) and dtype.kind in "iub" and (codes == -1).any():
        if dtype.kind == "b":
            nullable = "boolean"
        else:
            nullable = f"{'UInt' if dtype.kind == 'u' else 'Int'}{dtype.itemsize * 8}"
        return level.astype(nullable).array.take(codes, allow_fill=True)
    return index.get_level_values(position).array


def _with_levels_as_columns(frame, level_names, column_names):
    """*frame* with its index levels as its first columns, called
    *level_names*, then its own columns, called *column_names*, and a
    ``RangeIndex``. The frame is put together by position, so a label that
    two columns share, or a label that is not text, is no matter."""
    width = len(level_names)
    flat = frame.set_axis(range(width, width + frame.shape[1]), axis=1).reset_index(drop=True)
    for position in reversed(range(width)):
        flat.insert(0, position, _level_values(frame.index, position))
    flat.columns = pd.Index([*level_names, *column_names], tupleize_cols=False)
    return flat


def index_as_columns(frame, names=None):
    """*frame* as the page shows it, on the JSON route as on the Arrow
    route, and as a JavaScript node gets it: its index levels as its first
    columns, named by :func:`index_column_names`, then each column under
    its name in the stored file (:func:`_stored_column_names`), and a
    ``RangeIndex`` in place of its index. *frame* itself when its index is
    row numbers (:func:`_only_row_numbers`), which no reader shows, and each
    label is the text of its name.

    *names*, when given, names the levels instead (:func:`index_levels`):
    those the file *frame* was read from stores, ``[]`` for row numbers.

    The columns keep their order. A JSON object has no two keys of one
    name, and a key is text, so the page cannot show the labels themselves.
    """
    names = index_column_names(frame) if names is None else names
    columns = _stored_column_names(frame.columns)
    if names:
        return _with_levels_as_columns(frame, names, columns)
    if all(isinstance(label, str) and label == name for label, name in zip(frame.columns, columns)):
        return frame
    return frame.set_axis(pd.Index(columns, dtype=object), axis=1)


def named_levels_as_columns(frame):
    """``(table, names)``: *frame* with a column after its own for each level of
    its row labels that has a name, such as ``street`` after
    ``dissolve(by="street")``, as the page shows a geo table, and the names of
    those levels. The labels stay as they are, and a category's are the values
    they are in the column. A ``RangeIndex`` has none, as a stored geo table
    keeps its numbers in no column, and a level named as one of the columns is
    not shown by that name."""
    index = frame.index
    names = [] if isinstance(index, pd.RangeIndex) else [
        name for name in index.names if name is not None and name not in frame.columns and index.names.count(name) == 1
    ]
    if not names:
        return frame, names
    shown = frame.copy(deep=False)
    shown.__dict__["metadata"] = frame.__dict__.get("metadata")
    for name in names:
        level = index.get_level_values(name)
        shown[name] = pd.Index(level.tolist()) if isinstance(level.dtype, pd.CategoricalDtype) else level
    return shown, names


def _as_label(value):
    """*value*, decoded from JSON, as an index label: a list as a tuple.
    A dict raises ``TypeError``, because an index label must be hashable."""
    if isinstance(value, list):
        return tuple(_as_label(item) for item in value)
    if isinstance(value, dict):
        raise TypeError("a dict is not an index label")
    return value


def _index_level_for_parquet(level):
    """``(level, encoded)``: *level*, an index level as a Series, as DuckDB
    can store it, and whether the stored values are JSON text that the
    readers decode (:func:`_restore_frame_from_parquet`).

    * A category that DuckDB cannot register
      (:func:`_duckdb_refuses_category`) goes as its plain values.
    * A sparse level goes as its dense values.
    * A level of periods, intervals or complex numbers goes as the text of
      each value, such as ``2024-01``, ``(0, 2]`` and ``(1+2j)``. A level of
      geometries goes as the WKT of each value, as the Data Catalog's
      preview shows a geometry. DuckDB refuses these types, and no two
      distinct values have the same text.
    * A level of objects that a column holds as JSON
      (:func:`_object_column_needs_json_encoding`) goes as JSON text, as
      such a column does. JSON keeps the labels ``1`` and ``"1"`` apart.
    * A level of objects with no value, as a filter that keeps no row
      leaves, or whose values are all missing, goes as text. DuckDB types a
      column of no value as integers, which every reader but the Arrow
      route would take for row numbers (:func:`_only_row_numbers`).
    * Any other level goes as it is, as a column of its values does.

    A missing value goes as None.
    """
    if _duckdb_refuses_category(level.dtype):
        level = _plain_values(level)
    if isinstance(level.dtype, pd.SparseDtype):
        level = level.sparse.to_dense()
    dtype = level.dtype
    if dtype == object and not level.notna().any():
        return level.astype("string"), False
    if str(dtype) == "geometry":
        return pd.Series(gpd.GeoSeries(level).to_wkt(), dtype=object), False
    if (
        isinstance(dtype, (pd.PeriodDtype, pd.IntervalDtype))
        or (isinstance(dtype, np.dtype) and dtype.kind not in "biufmMOSU")
        or (dtype == object and pd.api.types.infer_dtype(level, skipna=True) in ("period", "interval", "complex"))
    ):
        return text_of_each_value(level), False
    if dtype == object and _object_column_needs_json_encoding(level):
        return pd.Series(level.map(_encode_object_cell_for_parquet), dtype=object), True
    return level, False


def _prepare_index_for_parquet(frame):
    """``(frame, encoded)``: *frame* with each index level as DuckDB can
    store it (:func:`_index_level_for_parquet`), and the names of the file's
    columns that hold a level as JSON text. The readers find those levels
    by these names (:func:`_decode_index_levels`). *frame* itself, and no
    names, when DuckDB can store each level as it is."""
    index = frame.index
    arrays = []
    encoded_positions = []
    changed = False
    for position in range(index.nlevels):
        values = pd.Series(_level_values(index, position))
        stored, encoded = _index_level_for_parquet(values)
        changed = changed or stored is not values
        arrays.append(stored)
        if encoded:
            encoded_positions.append(position)
    if not changed:
        return frame, []
    if isinstance(index, pd.MultiIndex):
        stored_index = pd.MultiIndex.from_arrays(arrays, names=index.names)
    else:
        stored_index = pd.Index(arrays[0], name=index.name, tupleize_cols=False)
    frame = frame.set_axis(stored_index, axis=0)
    if not encoded_positions:
        return frame, []
    names = _index_names_shown(list(index.names), _stored_column_names(frame.columns))
    return frame, [names[position] for position in encoded_positions]


def _level_fields(source):
    """The names of the columns that the parquet file *source* (a path, a
    file object or its Arrow schema) holds its index levels in, in the
    index's order, from its ``pandas`` key: ``[]`` when the key names none.
    None when its schema does not read."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    try:
        schema = source if isinstance(source, pa.Schema) else pq.read_schema(source)
    except Exception:  # noqa: BLE001 - a schema that does not read names no column: the levels are found by name
        return None
    key = _pandas_key(schema)
    return [] if key is None else _index_fields(schema, key)


def _decoded_level(values):
    """*values*, all of an index level that the writer keeps as JSON text
    (:func:`_index_level_for_parquet`), decoded as index labels: a list as
    a tuple. None when any of them is no label, a dict or a list that holds
    one: the whole level stays as its JSON text, because an index label
    must be hashable. The Python readers that hold all of such a level ask
    this of it through :func:`_decode_index_levels` (the next node, the
    catalog's preview, ``curio_load_data``); a reader of its first rows
    asks :func:`level_holds_labels` of its column in the file."""
    try:
        return [_as_label(_decode_object_cell_from_parquet(value)) for value in values]
    except TypeError:
        return None


#: The JSON text that can decode to a dict, or to a list that holds one:
#: text that starts with ``{``, or starts with ``[`` and holds ``{``, after
#: the white space ``json.loads`` skips (:func:`level_holds_labels`).
_MAY_HOLD_A_DICT = r"^[ \t\n\r]*(\{|\[[\s\S]*\{)"


def level_holds_labels(parquet_file, column):
    """Whether the column *column* of *parquet_file*, a ``pq.ParquetFile``
    that keeps an index level there as JSON text, holds index labels alone:
    what :func:`_decoded_level` decides of all its values, decided without
    holding them. The agents' first rows of a dataset
    (``tabular_preview.first_parquet_rows``) and the read of a stored table's
    first rows (:func:`stored_table`) ask this, and keep the level as its
    JSON text when it is False, as a reader of the whole level does.

    The column is read a batch at a time, never whole. Only text that
    starts with ``{``, or starts with ``[`` and holds ``{``, after JSON's
    white space, can decode to a dict or to a list that holds one, in JSON
    as in :func:`safe_json_loads`, which decodes only text that starts with
    ``{``; the writer's text of a text label starts with a quote. Each batch
    of text is filtered so by ``pyarrow.compute`` (``_MAY_HOLD_A_DICT``),
    after a cheaper pass that keeps only the text that holds ``{``, and
    only the values it keeps are decoded, by :func:`_decoded_level`. Text
    of any type but ``string``, such as ``string_view`` or a dictionary of
    text, is read as ``large_string`` first. A missing value, which the
    filters drop, is a label to :func:`_decoded_level` too. The scan stops
    at the first value that is no label. A column of any other type, which
    the writer does not make, has each of its values decoded, batch by
    batch: a struct reads as a dict with no text to filter."""
    import pyarrow as pa
    import pyarrow.compute as pc

    for batch in parquet_file.iter_batches(batch_size=PARQUET_ROW_GROUP_ROWS, columns=[column]):
        values = batch.column(0)
        held = values.type.value_type if pa.types.is_dictionary(values.type) else values.type
        if pa.types.is_string(held) or pa.types.is_large_string(held) or pa.types.is_string_view(held):
            if values.type != pa.string():
                values = values.cast(pa.large_string())
            values = values.filter(pc.match_substring(values, "{"))
            if len(values):
                values = values.filter(pc.match_substring_regex(values, _MAY_HOLD_A_DICT))
        if len(values) and _decoded_level(values.to_pylist()) is None:
            return False
    return True


def _decode_index_levels(frame, encoded_levels, source=None, whole=None):
    """*frame*, a table read back from its file, with each index level that
    the file holds as JSON text (:func:`_prepare_index_for_parquet`) as its
    values again: the name of the level's column in the file is in
    *encoded_levels*, as the decode record lists it. *source*, that file (a
    path, a file object or its Arrow schema), names the column of each
    level (:func:`_level_fields`), and the key is read only when the record
    lists a level. Without it, each level is named as a reader of *frame*
    shows it (:func:`index_column_names`), which is the name of its column
    but for a level named by a numpy float: the writer keeps a level named
    ``np.float32(0.1)`` in a column ``0.1``, which reads back named
    ``0.10000000149011612``. A list comes back as a tuple. A level that
    holds a dict stays as its JSON text, all of it, because an index label
    must be hashable (:func:`_decoded_level`).

    *whole*, when *frame* holds the first rows of the file alone, is the
    file as a ``pq.ParquetFile``: a level found by its column then stays as
    its text when the column holds a dict past those rows
    (:func:`level_holds_labels`), as a read of the whole file keeps it."""
    if not encoded_levels:
        return frame
    names = None if source is None else _level_fields(source)
    if names is None or len(names) != frame.index.nlevels:
        names = index_column_names(frame)
    positions = [position for position, name in enumerate(names) if name in encoded_levels]
    if not positions:
        return frame
    index = frame.index
    arrays = [_level_values(index, position) for position in range(index.nlevels)]
    columns = set() if whole is None else set(whole.schema_arrow.names)
    for position in positions:
        if names[position] in columns and not level_holds_labels(whole, names[position]):
            continue
        labels = _decoded_level(arrays[position])
        if labels is not None:
            arrays[position] = labels
    if isinstance(index, pd.MultiIndex):
        restored = pd.MultiIndex.from_arrays(arrays, names=index.names)
    else:
        restored = pd.Index(arrays[0], dtype=object, name=index.name, tupleize_cols=False)
    return frame.set_axis(restored, axis=0)


#: The one column of the file of a table with no columns whose index is row
#: numbers (:func:`_index_as_stored`): its row numbers, integers, under the
#: name that pyarrow gives an index level it stores with no name. The writer
#: stores no other column under this name with the key naming it as the
#: index alone: an index level is stored under the name the page shows it
#: as, which is never this one (:func:`_index_names_shown`). pandas' own
#: ``to_parquet`` of a table with no columns and an index of text with no
#: name, as a file uploaded to the Data Catalog can be, stores that index so
#: too: its text is no row numbers (:func:`holds_only_row_numbers`).
ROW_NUMBERS_COLUMN = "__index_level_0__"


def _index_as_stored(frame, names):
    """``(frame, index_columns, entries)``: *frame* with its columns called
    *names* (:func:`_stored_column_names`) and its index as pandas'
    ``to_parquet`` stores it, and the ``index_columns`` and the level
    entries of the ``pandas`` key that make pyarrow read the index back.
    ``index_columns`` is ``[]`` for row numbers (:func:`_only_row_numbers`):
    pyarrow gives a file with no key a ``RangeIndex`` from 0 by 1, so the
    rows read back numbered from 0.

    A table with no columns whose index is row numbers (``pd.DataFrame()``,
    ``df[[]]``) is one column of its row numbers from 0,
    :data:`ROW_NUMBERS_COLUMN`, which the key names as an index with no
    name: DuckDB stores no table with no columns ("Need a DataFrame with at
    least one column"). pyarrow reads that column back as the index, so the
    table reads back with no columns and its rows, and the readers number
    them from 0 (:func:`_restore_frame_from_parquet`). The Arrow route
    sends no such file (:func:`holds_only_row_numbers`).

    Any other index, a named ``RangeIndex`` among them, is its levels as the
    first columns of the file, as the Arrow route shows them, under the
    names that the page shows (:func:`_index_names_shown`), and
    the key names those columns as the index, under the levels' own names.
    Each level's entry asks pyarrow to restore no type, so a level reads
    back as a column of its values does.
    """
    index = frame.index
    if _only_row_numbers(index):
        if frame.shape[1] == 0:
            stored = pd.DataFrame({ROW_NUMBERS_COLUMN: np.arange(len(frame), dtype="int64")})
            entry = {"name": None, "field_name": ROW_NUMBERS_COLUMN,
                     "pandas_type": "object", "numpy_type": "object", "metadata": None}
            return stored, [ROW_NUMBERS_COLUMN], [entry]
        return frame.set_axis(pd.Index(names, dtype=object), axis=1), [], []
    shown = _index_names_shown(list(index.names), names)
    flat = _with_levels_as_columns(frame, shown, names)
    for position in range(len(shown)):
        stored, _encoded = _index_level_for_parquet(flat.iloc[:, position])
        flat.isetitem(position, stored)
    entries = [
        {"name": _key_value(name), "field_name": field,
         "pandas_type": "object", "numpy_type": "object", "metadata": None}
        for name, field in zip(index.names, shown)
    ]
    return flat, shown, entries


def holds_only_row_numbers(schema, metadata=None):
    """Whether *schema*, the Arrow schema of a stored table's file, is that
    of a table with no columns: its one column is the row numbers that the
    writer stores in their place (:data:`ROW_NUMBERS_COLUMN`), integers,
    which its ``pandas`` key names as the index with no name
    (:func:`_index_as_stored`). A reader of the file's columns shows none
    of it. A column of text under that name is an index of text, which a
    reader shows, and so is one of integers that the statistics in
    *metadata*, the file's, when given, count a missing value of
    (:func:`_stores_row_numbers`)."""
    if list(schema.names) != [ROW_NUMBERS_COLUMN]:
        return False
    key = _pandas_key(schema)
    return (
        key is not None
        and _index_fields(schema, key) == [ROW_NUMBERS_COLUMN]
        and _stores_row_numbers(schema, key, [ROW_NUMBERS_COLUMN], metadata)
    )


def _labels_as_stored(labels, names):
    """``(entries, column_indexes)``: the entries of the ``pandas`` key that
    make pyarrow read the columns called *names* in the file back under
    their *labels* (``frame.columns``), and the key's description of the
    levels of the labels. ``([], [])`` when each label is the text of its
    name and the labels have no name: pyarrow then reads each name back as
    its label, as with no key.

    pyarrow gives each column the ``name`` of the entry whose
    ``field_name`` is the column's name in the file. A label that is text,
    a number, a boolean or None is that ``name`` as it is, so the label
    ``0`` reads back as ``0`` beside the label ``"t"``. A label of a
    ``MultiIndex`` (a ``pivot_table`` of several values) is the text of its
    tuple, which pyarrow reads with ``ast.literal_eval``. Each level of the
    labels gives its dtype (:func:`_labels_dtype`), and pyarrow gives the
    labels of that level this dtype again: dates as dates. Any other label
    reads back as its text.

    Each entry asks pyarrow to restore no type, as an index level's does,
    so each column keeps the type that the file gives it.

    pyarrow cannot read back each set of labels apart: it reads the labels
    ``1`` and ``1.0`` both as ``1.0``. The readers then named the two
    columns ``1.0`` and ``1.0_1``, which the file does not hold, and
    decoded the wrong column. So the key holds the labels only when pyarrow
    reads them back under the names of their columns
    (:func:`_labels_read_back`). Else each column goes under its name, and
    the next node gets the name as its label, as it did before the file
    kept the labels.
    """
    multi = isinstance(labels, pd.MultiIndex)
    if not multi and labels.name is None and all(
        isinstance(label, str) and label == name for label, name in zip(labels, names)
    ):
        return [], []
    if multi:
        values = [repr(tuple(_literal_part(part) for part in label)) for label in labels]
        # A level with a missing label holds None in the key: such a level
        # is given no dtype, as an integer cannot be None.
        levels = [
            (level, bool((codes == -1).any())) for level, codes in zip(labels.levels, labels.codes)
        ]
    else:
        values = [_key_value(label) for label in labels]
        levels = [(labels, False)]
    entries = [
        {"name": value, "field_name": name,
         "pandas_type": "object", "numpy_type": "object", "metadata": None}
        for value, name in zip(values, names)
    ]
    column_indexes = [
        {"name": _key_value(level_name), "field_name": _key_value(level_name),
         "pandas_type": "object", "numpy_type": "object" if missing else _labels_dtype(level),
         "metadata": None}
        for (level, missing), level_name in zip(levels, labels.names)
    ]
    read_back = _labels_read_back(entries, column_indexes, names)
    if read_back is None or _stored_column_names(read_back) != list(names):
        return [], []
    return entries, column_indexes


def _labels_read_back(entries, column_indexes, names):
    """The column labels that pyarrow reads back from a file whose columns
    are called *names* and whose ``pandas`` key holds *entries* and
    *column_indexes* (:func:`_labels_as_stored`), or None when pyarrow
    cannot read them, such as an integer level that holds ``"nan"``.
    pyarrow itself reads an empty table of these columns, so the answer is
    the readers' answer."""
    import pyarrow as pa

    key = {"index_columns": [], "column_indexes": column_indexes, "columns": entries}
    schema = pa.schema(
        [pa.field(name, pa.null()) for name in names], metadata={"pandas": json.dumps(key)},
    )
    try:
        return schema.empty_table().to_pandas().columns
    except Exception:  # noqa: BLE001 - any failure means pyarrow cannot read these labels
        return None


def _labels_dtype(level):
    """The dtype, as text, that pyarrow gives the column labels of *level*
    when it reads them back: their own dtype when it is of numbers,
    booleans, text, times or durations, which pyarrow casts the labels
    to, and ``object`` for any other dtype, whose labels keep the values
    that the key holds."""
    dtype = level.dtype
    if (isinstance(dtype, np.dtype) and dtype.kind in "iufbmM") or isinstance(
        dtype, (pd.DatetimeTZDtype, pd.StringDtype)
    ):
        return str(dtype)
    return "object"


def _literal_part(value):
    """*value*, a part of a ``MultiIndex`` column label, as the text of its
    tuple holds it (:func:`_labels_as_stored`): text, a number, a boolean
    or None as it is, a missing value (NaN, NaT) as None, and any other
    value, a time among them, as its text."""
    if _is_missing_value(value):
        return None
    value = _key_value(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _key_value(value):
    """*value*, an index level's name or a column's label, as the
    ``pandas`` key holds it: None, text, a number or a boolean as it is, as
    pandas' ``to_parquet`` writes it, and any other value as its text."""
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _as_stored(frame):
    """``(frame, pandas_key)``: *frame* as the writer hands it to DuckDB,
    and the ``pandas`` key that makes pyarrow read back its index
    (:func:`_index_as_stored`) and its column labels
    (:func:`_labels_as_stored`). ``(frame, None)`` when the file needs no
    key.

    Each column goes under its name in the file
    (:func:`_stored_column_names`), which is text and which no other column
    has, so DuckDB renames no column. Before, DuckDB named each column by
    the text of its label, and added ``_1`` to a name that a column before
    it held with no case. The label ``0`` then read back as ``"0"``, and
    ``status`` beside ``Status`` read back as ``status_1``: the decode
    record named neither, so their objects read back as JSON text.
    """
    names = _stored_column_names(frame.columns)
    label_entries, column_indexes = _labels_as_stored(frame.columns, names)
    frame, index_columns, index_entries = _index_as_stored(frame, names)
    if not index_columns and not label_entries:
        return frame, None
    return frame, json.dumps({
        "index_columns": index_columns,
        "column_indexes": column_indexes,
        "columns": [*index_entries, *label_entries],
    })


def _parquet_key_values(frame):
    """``(frame, key_values)``: *frame* as the writer hands it to DuckDB,
    and the key-value metadata the parquet file holds beside it, ``{}``
    when the file needs none. pyarrow reads the file back by these keys:

    * ``pandas`` makes the index read back as the index, and each column
      under its label (:func:`_as_stored`).
    * ``ARROW:schema`` makes a column of durations, periods or intervals
      read back in its type (:func:`_arrow_typed_columns`). When the file
      has this key, pyarrow takes the schema's metadata from it and not
      from the file, so the schema holds the ``pandas`` key too, as pandas'
      ``to_parquet`` writes it.
    """
    frame, pandas_key = _as_stored(frame)
    frame, arrow_schema = _arrow_typed_columns(frame)
    key_values = {}
    if pandas_key:
        key_values["pandas"] = pandas_key
    if arrow_schema is not None:
        schema = arrow_schema.with_metadata(key_values) if key_values else arrow_schema
        key_values["ARROW:schema"] = base64.b64encode(schema.serialize().to_pybytes()).decode("ascii")
    return frame, key_values


def _duckdb_keeps(storage_type):
    """Whether a parquet file that DuckDB writes from a column of the Arrow
    type *storage_type* reads back in that type: integers, floats, times
    in milliseconds with no zone, times in microseconds or nanoseconds,
    zoned or not, and a struct of them. DuckDB writes a time in seconds,
    and a zoned time in milliseconds, in microseconds, and a duration as a
    parquet INTERVAL. pyarrow then cannot read back the type that the
    ``ARROW:schema`` key gives the column, and the column read back as a
    struct of each interval's ends."""
    import pyarrow as pa

    if pa.types.is_struct(storage_type):
        return all(_duckdb_keeps(storage_type.field(i).type) for i in range(storage_type.num_fields))
    if pa.types.is_timestamp(storage_type):
        return storage_type.unit in ("us", "ns") or (storage_type.unit == "ms" and storage_type.tz is None)
    return pa.types.is_integer(storage_type) or pa.types.is_floating(storage_type)


def _arrow_typed_columns(frame):
    """``(frame, arrow_schema)``: *frame* with each column of durations,
    periods or intervals as values that DuckDB writes, and the pyarrow
    schema whose ``ARROW:schema`` key makes pyarrow read those columns back
    in their own types. ``(frame, None)`` when *frame* has no such column.

    * A duration column is numpy's, pyarrow's (``pd.ArrowDtype``), a
      category of either, or one of ``Timedelta`` cells
      (:func:`_is_duration_column`): each reads back as numpy
      ``timedelta64``. DuckDB writes a duration as a parquet INTERVAL, which
      pyarrow reads as 12 bytes a cell. So the column goes as int64 counts
      of its own unit, as pandas' ``to_parquet`` stores it.
    * A column of periods (``dt.to_period('M')``) or of intervals
      (``pd.arrays.IntervalArray``) goes as the values of pandas' own
      pyarrow type for it, ``pandas.period`` (the number of each period) or
      ``pandas.interval`` (the left and right ends of each interval), as
      pandas' ``to_parquet`` stores it. DuckDB refuses both types, so such
      a table failed to store with "Data type 'period[M]' not recognized".
      An interval whose ends DuckDB does not write back in their type
      (:func:`_duckdb_keeps`), such as durations, or that pyarrow cannot
      convert, such as zoned times on pyarrow 24, goes as the text of each
      interval, as an index level of intervals does.

    So every pyarrow read of the file gives these types back, the Arrow
    route's among them. The key's other fields are of the null type, which
    pyarrow restores nothing from: those columns keep the types the parquet
    file gives them.
    """
    durations = _duration_positions(frame)
    extensions = [
        position for position, dtype in enumerate(frame.dtypes)
        if isinstance(dtype, (pd.PeriodDtype, pd.IntervalDtype))
    ]
    if not durations and not extensions:
        return frame, None
    import pyarrow as pa

    frame = frame.copy(deep=False)
    fields = [pa.field(str(name), pa.null()) for name in frame.columns]
    for position in durations:
        column = _as_timedelta64(frame.iloc[:, position])
        unit = np.datetime_data(column.dtype)[0]
        fields[position] = fields[position].with_type(pa.duration(unit))
        frame.isetitem(position, _duration_ticks(column))
    for position in extensions:
        column = frame.iloc[:, position]
        try:
            arrow = pa.array(column.array)
        except (TypeError, pa.ArrowException):
            arrow = None
        if arrow is None or not _duckdb_keeps(arrow.storage.type):
            frame.isetitem(position, text_of_each_value(column))
            continue
        fields[position] = fields[position].with_type(arrow.type)
        frame.isetitem(position, pd.Series(pd.arrays.ArrowExtensionArray(arrow.storage), index=column.index))
    return frame, pa.schema(fields)


def _sql_text(text):
    """*text* as a DuckDB string literal."""
    return "'" + text.replace("'", "''") + "'"


#: What the folder a table spills in beside its file is named after it
#: (:func:`spill_folder_beside`).
SPILL_SUFFIX = ".spill"


def spill_folder_beside(path) -> str:
    """The folder DuckDB spills in as it writes the table *path* into a
    folder other writes share, the store's: beside it and named after it,
    so no other write spills there (:data:`SPILL_SUFFIX`)."""
    return f"{path}{SPILL_SUFFIX}"


#: The errors that leave an output unkept now, whatever it holds: out of room
#: (``ENOSPC``), past a quota (``EDQUOT``), an input or output error
#: (``EIO``), and a file grown past the largest the process may write
#: (``EFBIG``). A keep that fails for one raises :class:`TableNotWritten`
#: (``parsers.ArtifactKeep``), and so does a node's own write of its output
#: in its run's folder, with isolation on (``child.serialize_output``).
NOT_KEPT_NOW = (errno.ENOSPC, errno.EDQUOT, errno.EIO, errno.EFBIG)


class TableNotWritten(OSError):
    """A table :func:`_write_dataframe_parquet` could not write now: DuckDB's
    write of it, its open of it, its sync of it to the disk, its making of
    the folder it spills in, or its open or write of a file there, failed out
    of room or for an input or output error, or, for a write that names them
    (*numbers*, :data:`NOT_KEPT_NOW`), past a quota or the largest file the
    process may write, that error's number its ``errno``
    (``combine.duckdb_write_error``). It says nothing of the frame: a read
    refuses it 503, as any write of its own that carries a number
    (``reads.written_now``), and a node's run fails in its words. So is a geo
    table that :func:`_write_geo_parquet` could not write now, its write or
    open by Arrow failing so, a node's list or dict output whose JSON, or a
    raster it returned from outside its run's own folder, its run could not
    write in that folder (``child.serialize_output``), and any
    output the store could not keep now, its file's write, its row's or their
    commit failing for an error of :data:`NOT_KEPT_NOW`
    (``parsers.ArtifactKeep``): a route that keeps one answers 503 in its
    words."""

    def __str__(self):
        return f"This node's output could not be written now: {self.strerror}"


class RasterNotWhole(OSError):
    """A GeoTIFF GDAL left cut short, with no error that names why: one
    Curio's own code wrote (``geo_open.copy_raster``, ``geo_open.new_geotiff``)
    or one a node returns (``geo_open.refuse_cut_geotiff``). A node's run
    fails in its words, as in :class:`TableNotWritten`'s, and nothing of it
    is stored."""

    def __init__(self):
        super().__init__(
            "This node's output could not be written whole: GDAL's write of the raster stopped before its end"
        )


def _write_dataframe_parquet(frame, parquet_path, *, spill_folder, numbers=None):
    """Write *frame* to *parquet_path* as Parquet with a DuckDB of its own,
    in memory (:func:`_writer_config`), which spills what that memory cannot
    hold in *spill_folder*, a folder its caller names and no other write
    spills in at once: DuckDB makes it as it first spills there and removes
    it as it closes. Each DuckDB connection the backend and the sandbox make
    that can write or spill names the folder it spills in as it opens, as
    ``sandbox/tests/test_duckdb_spill_folders.py`` keeps it: this one for
    each table DuckDB writes from a frame, a run's in the run's own folder, a
    read's in the read's folder and the store's beside its file, a Discovery
    job's read in the read's folder (``combine.duckdb_for_a_read``), and the
    store's database beside its file (``db._connect_with_retry``). A write that
    names none is refused, ``TypeError`` or ``ValueError``, before DuckDB
    opens. A write, or a spill, that DuckDB says failed for an error of
    *numbers*, out of room or for an input or output error unless its caller
    names others (``combine.WRITE_ERRORS_NOW``, :data:`NOT_KEPT_NOW`), raises
    :class:`TableNotWritten`."""
    if not spill_folder:
        raise ValueError("A table's write names the folder DuckDB spills in: spill_folder.")
    frame, key_values = _parquet_key_values(frame)
    writer = duckdb.connect(database=":memory:", config={**_writer_config(), "temp_directory": str(spill_folder)})
    try:
        options = f"FORMAT PARQUET, ROW_GROUP_SIZE {PARQUET_ROW_GROUP_ROWS}"
        if key_values:
            pairs = ", ".join(f"{_sql_text(key)}: {_sql_text(value)}" for key, value in key_values.items())
            options += f", KV_METADATA {{{pairs}}}"
        writer.register("curio_frame", frame)
        escaped_path = str(parquet_path).replace("'", "''")
        try:
            writer.execute(f"COPY curio_frame TO '{escaped_path}' ({options})")
        except (duckdb.IOException, duckdb.FatalException) as exc:
            from utk_curio.sandbox.reads.combine import WRITE_ERRORS_NOW, duckdb_write_error

            number = duckdb_write_error(exc, (str(parquet_path), str(spill_folder)), numbers or WRITE_ERRORS_NOW)
            if number is None:
                raise
            raise TableNotWritten(number, os.strerror(number)) from exc
    finally:
        with contextlib.suppress(Exception):
            writer.unregister("curio_frame")
        writer.close()


def _write_geo_parquet(frame, parquet_path, *, numbers=None):
    """Write *frame*, a geo table, to *parquet_path* as GeoParquet with Arrow
    (GeoPandas' ``to_parquet``), which keeps its coordinate system. Arrow's
    errors carry their number: a write, or an open of the file, that failed
    for an error of *numbers*, out of room or for an input or output error
    unless its caller names others (``combine.WRITE_ERRORS_NOW``,
    :data:`NOT_KEPT_NOW`), raises :class:`TableNotWritten`, as DuckDB's does
    for a table with no geometry (:func:`_write_dataframe_parquet`), and
    another error is raised as it is."""
    try:
        frame.to_parquet(parquet_path, row_group_size=PARQUET_ROW_GROUP_ROWS)
    except OSError as exc:
        from utk_curio.sandbox.reads.combine import WRITE_ERRORS_NOW

        if exc.errno not in (numbers or WRITE_ERRORS_NOW):
            raise
        raise TableNotWritten(exc.errno, os.strerror(exc.errno)) from exc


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
    if is_dataset(obj): return 'raster'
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
