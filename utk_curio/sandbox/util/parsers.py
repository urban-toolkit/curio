import pandas as pd
import contextlib
import json
import math
import re
import shutil
import threading
import zlib
import os
import sys
import time
import hashlib
import ast
import numpy as np

from pathlib import Path

#DuckDB imports:
import io
from utk_curio.common import json_zlib
from utk_curio.common.kept_sessions import account_of, is_kept_session
from utk_curio.sandbox.util import results
from utk_curio.sandbox.util.db import (
    SPILL_SUFFIX as STORE_SPILL_SUFFIX,
    connection_in_use,
    get_connection,
    get_db_path,
    get_read_connection,
    held_by_another_thread,
    init_db,
    keeps_outputs,
)
# Value <-> bytes conversion lives in codec.py, which deliberately has no access
# to the artifact store. Re-exported here so existing imports of these names
# from parsers keep working (worker.py seeds detect_kind into every node's
# namespace, and test_sandbox_namespace.py pins that).
from utk_curio.sandbox.util.codec import (
    MAP_EDITOR,
    NOT_KEPT_NOW,
    PARQUET_DECODE_SIDECAR_SUFFIX,
    PART_LABEL,
    SPILL_SUFFIX,
    FirstRows,
    TableNotWritten,
    _decode_object_cell_from_parquet,
    _duration_ticks,
    _encode_object_cell_for_parquet,
    _is_duration_column,
    _is_duration_dtype,
    _is_missing_value,
    _json_safe_value,
    _make_serializable,
    _object_column_needs_json_encoding,
    _parse_parquet_meta,
    _prepare_frame_for_parquet,
    _restore_frame_from_parquet,
    _serialize_parquet_meta,
    _write_dataframe_parquet,
    _write_geo_parquet,
    active_geometry_name,
    cannot_hand_on,
    frame_crs_name,
    frame_of_features,
    geojson_crs,
    is_geospatial_frame,
    detect_kind,
    holds_only_row_numbers,
    index_as_columns,
    index_levels,
    kept_geo_table_metadata,
    kept_table_metadata,
    make_json_safe,
    restore_geo_table_metadata,
    restore_table_metadata,
    rows_numbered_from_0,
    safe_json_loads,
    periods_and_intervals_as_text,
    spill_folder_beside,
    stored_crs_name,
    stored_index_levels,
    stored_table,
    text_of_each_value,
)
from utk_curio.sandbox.util.rasters import is_dataset


# Utility Functions
# transforms the whole input into a dict (json) in depth
# def toJsonInput(input):
#     print("here", input)
#     parsedJson = input
#     if(parsedJson['dataType'] == 'outputs'):
#         for key, elem in enumerate(parsedJson['data']):
#             parsedJson['data'][key] = toJsonInput(elem)

#     return parsedJson


def parse_primitive(data_type, data_value):
    try:
        return ast.literal_eval(data_value)
    except (ValueError, SyntaxError):
        return data_value

def parse_list(data_type, data_value, *, raster_from=None):
    values = []
    for elem in data_value:
        if type(elem) == dict and 'dataType' in elem:
            values.append(parseInput(elem, raster_from=raster_from))
        else:
            values.append(elem)
    return values

def parse_dataframe(data_value):
    df = pd.DataFrame(data_value)
    return df.astype(object).where(pd.notnull(df), np.nan)

def parse_geodataframe(data_value):
    # df = pd.DataFrame.from_dict(data_value)
    # df['geometry'] = df['geometry'].apply(wkt.loads)
    # gdf = gpd.GeoDataFrame(df, geometry='geometry')
    gdf = frame_of_features(data_value["features"])
    # Its layer's name, Autark layer type and workspace, which parseOutput
    # hands on, the label of the bundle part it was read from, and what a Map
    # Editor says of it.
    sent = data_value.get('metadata')
    kept = (
        {key: sent[key] for key in ('name', 'layerType', 'workspace', PART_LABEL, MAP_EDITOR) if key in sent}
        if isinstance(sent, dict) else {}
    )
    return restore_geo_table_metadata(gdf, kept)


def js_value_to_saveable_frame(value):
    """Best-effort convert a JS node's JSON result into a ``(kind, frame)`` pair
    to store as a frame artifact, or ``(None, None)`` when it isn't tabular.

    JS nodes return plain JSON, so - mirroring how ``parseInput`` reconstructs
    tabular inputs - a GeoJSON ``FeatureCollection`` becomes a GeoDataFrame and a
    non-empty list of record objects becomes a DataFrame. Anything else (scalars,
    plain dicts, lists of scalars) is not a dataset and yields ``(None, None)``.
    The ``js.dataset`` read makes it of a stored result (``reads/kinds.py``).
    """
    if (
        isinstance(value, dict)
        and value.get('type') == 'FeatureCollection'
        and isinstance(value.get('features'), list)
    ):
        return 'geodataframe', parse_geodataframe(value)
    if isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
        return 'dataframe', parse_dataframe(value)
    return None, None

# Parsing Functions
def parseInput(parsed_json, *, raster_from=None):
    # parsed_json = json.loads(input_str)

    data_type = parsed_json.get('dataType')
    data_value = parsed_json.get('data')

    if data_value is None and 'path' in parsed_json:
        # An output's name, whose value is not here to read.
        from utk_curio.sandbox.util.stored_inputs import NAME_FOR_A_VALUE

        raise KeyError(NAME_FOR_A_VALUE)
    if data_type in ['int', 'float', 'bool', 'dict', 'str']:
        return parse_primitive(data_type, data_value)
    elif data_type == 'list':
        return parse_list(data_type, data_value, raster_from=raster_from)
    elif data_type == 'dataframe':
        # With the part label its envelope carries beside its rows (parseOutput).
        return restore_table_metadata(parse_dataframe(data_value), parsed_json.get('metadata'))
    elif data_type == 'geodataframe':
        return parse_geodataframe(data_value)
    elif data_type == 'raster':
        # A file's name is a Python node's raster, which raster_from reads
        # from the output the envelope names (stored_inputs.raster_from_output)
        # or from the file staged for it (child.rebuild_input). Anything else
        # is the collection an Autark node hands on, kept as its envelope: a
        # Python node gets it as a rasterio dataset
        # (util/rasters.rasters_for_python), a JavaScript node as the JSON it is.
        if isinstance(data_value, str):
            if raster_from is None:
                from utk_curio.sandbox.util.stored_inputs import STORED_RASTER_BY_NAME

                raise KeyError(STORED_RASTER_BY_NAME)
            return raster_from(parsed_json)
        return parsed_json
    elif data_type == 'outputs':
        return tuple(parseInput(elem, raster_from=raster_from) for elem in data_value)

    return None


def _read_parquet_sidecar_meta(path):
    """Return ``(frame_metadata, encoded_object_columns)`` from a parquet file's
    ``<file>.decode.json`` decode sidecar, or ``(None, [])`` when it's absent."""
    import os

    meta_path = str(path) + PARQUET_DECODE_SIDECAR_SUFFIX
    if not os.path.exists(meta_path):
        return None, []
    with open(meta_path, encoding="utf-8") as handle:
        return _parse_parquet_meta(handle.read())


def restore_parquet_sidecar(frame, path, *, geometry_col=None):
    """Decode JSON-encoded object columns recorded in a parquet file's
    ``<file>.decode.json`` sidecar (written beside a saved table from its
    artifact's row by the Data Catalog's install, or by
    :func:`save_dataset_parquet`).

    No-op when the sidecar is absent or records no encoded columns — so it never
    touches columns that weren't encoded. Used by the preview and export paths
    so they show/emit real objects instead of raw JSON strings.
    """
    _frame_metadata, encoded_object_columns = _read_parquet_sidecar_meta(path)
    if encoded_object_columns:
        frame = _restore_frame_from_parquet(
            frame, encoded_object_columns, geometry_col=geometry_col, source=path
        )
    return frame


def load_dataset_parquet(path, rows=None):
    """Read a dataset parquet written by :func:`save_dataset_parquet`, restoring
    any JSON-encoded object columns recorded in the ``<file>.decode.json`` sidecar.

    Reads as a GeoDataFrame when the file is GeoParquet
    (``tabular_preview.is_geoparquet``), through ``reads/geo_open.py``,
    otherwise, or when geopandas refuses it, a plain DataFrame. The inverse
    of :func:`save_dataset_parquet`. With *rows*, its first *rows* rows alone,
    as the store's own table is read (``codec.stored_table``).
    """
    if rows is not None:
        frame_metadata, encoded_object_columns = _read_parquet_sidecar_meta(path)
        if parquet_is_geo(path):
            # A key geopandas refuses: the file is read as a plain table.
            with contextlib.suppress(Exception):
                return stored_table("geodataframe", path, encoded_object_columns, frame_metadata, rows=rows)
        return stored_table("dataframe", path, encoded_object_columns, frame_metadata, rows=rows)
    frame = geoparquet_frame(path)
    if frame is not None:
        geometry_col = active_geometry_name(frame)
    else:
        frame = rows_numbered_from_0(pd.read_parquet(path))
        geometry_col = None

    frame_metadata, _encoded = _read_parquet_sidecar_meta(path)
    frame = restore_parquet_sidecar(frame, path, geometry_col=geometry_col)
    if isinstance(frame_metadata, dict):
        # In ``__dict__``: an attribute set on a table names a column, and
        # would take the place of one called ``metadata``.
        restore_geo_table_metadata(frame, frame_metadata)

    return frame


def geoparquet_frame(path):
    """The GeoDataFrame the Parquet file at *path* holds when it is
    GeoParquet (:func:`parquet_is_geo`) and geopandas reads it, else None,
    for a plain table's read: the one test of every reader of a dataset's
    or a collection's Parquet (``catalog_helpers``, ``collections``). A
    server whose isolation is on reads it only in a process of its own
    (``geo_open.ReadInAChild``)."""
    from utk_curio.sandbox.reads import geo_open

    if not parquet_is_geo(path):
        return None
    try:
        return geo_open.geoframe(path)
    except Exception:  # noqa: BLE001 - a key geopandas refuses: the file is read as a plain table
        return None


def parquet_is_geo(path) -> bool:
    """Whether the Parquet file at *path* is GeoParquet, by its key alone
    (``tabular_preview.is_geoparquet``); a file pyarrow cannot read is not.
    Export's read asks it of the file it exports (``kinds.geo_geojson``)."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util.tabular_preview import is_geoparquet

    try:
        with pq.ParquetFile(path) as parquet_file:
            return is_geoparquet(parquet_file)
    except Exception:  # noqa: BLE001 - a file pyarrow cannot read: pandas' read says why
        return False


def _json_cell(value):
    """One cell of a table as the JSON route sends it: as
    :func:`_make_serializable` gives it, with each NaN and infinity in it
    as ``None``.

    JSON has no such number, and the page's ``JSON.parse`` refuses the whole
    body for one bare ``Infinity``. One walk does both steps, so a table of
    finite cells pays for no second pass. A shapely geometry with a
    coordinate that is not finite is ``None``, as in a geometry column
    (:func:`finite_geojson`). A time goes as its ISO text at once. A cell
    that is not a number, a time, a text or a container goes to
    :func:`_make_serializable` as before."""
    if isinstance(value, (str, int)):
        return value
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_cell(sub) for key, sub in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_cell(sub) for sub in value]
    if isinstance(value, np.ndarray):
        return [_json_cell(sub) for sub in value.tolist()]
    if isinstance(value, set):
        return [_json_cell(sub) for sub in sorted(value, key=repr)]
    if getattr(value, "__geo_interface__", None) is not None:
        geometry = _json_cell(dict(value.__geo_interface__))
        return None if _has_lost_coordinate(geometry) else geometry
    return _make_serializable(value)


#: The GeoJSON geometry types whose ``coordinates`` hold numbers.
_COORDINATE_TYPES = frozenset({
    "Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon",
})


def _has_lost_coordinate(geometry):
    """Whether *geometry*, a GeoJSON geometry read with each NaN and
    infinity as ``None``, has a coordinate that is ``None``. A geometry
    with such a coordinate is not valid GeoJSON, and a reader such as
    ``GeoDataFrame.from_features`` refuses it."""
    if not isinstance(geometry, dict):
        return False
    if geometry.get("type") == "GeometryCollection":
        return any(_has_lost_coordinate(part) for part in geometry.get("geometries") or [])
    if geometry.get("type") not in _COORDINATE_TYPES:
        return False
    pending = [geometry.get("coordinates")]
    while pending:
        coordinates = pending.pop()
        if coordinates is None:
            return True
        if isinstance(coordinates, list):
            pending.extend(coordinates)
    return False


def finite_geojson(text):
    """The GeoJSON *text* that ``to_json()`` wrote, read as a dict that
    strict JSON can hold.

    ``to_json()`` writes a bare ``Infinity`` for an infinite property or
    coordinate, and ``NaN`` for a NaN coordinate. Each one reads as ``None``.
    A geometry with such a coordinate becomes ``null``: the feature and its
    properties stay, as for a missing geometry. A property that holds a
    geometry gets the same rule, whatever its label or its column's dtype:
    a secondary geometry column, or an ``object`` column of shapely
    geometries. The check of the geometries runs only when the text holds
    such a token, so a finite table pays for no pass over its features."""
    tokens = []

    def not_a_number(token):
        tokens.append(token)
        return None

    collection = json.loads(text, parse_constant=not_a_number)
    if tokens:
        for feature in collection.get("features") or []:
            if _has_lost_coordinate(feature.get("geometry")):
                feature["geometry"] = None
            properties = feature.get("properties") or {}
            for name, value in properties.items():
                if _has_lost_coordinate(value):
                    properties[name] = None
    return collection


def normalize_dataframe_for_json(df):
    """Convert DataFrame cells to JSON-safe Python values: a NaN or an
    infinity as ``None``, also inside a list or a dict a cell holds."""
    normalized = df.copy()

    for col in normalized.columns:
        if isinstance(normalized[col].dtype, (pd.PeriodDtype, pd.IntervalDtype)):
            # As text, as the Arrow route sends it (arrow_page_batch).
            normalized[col] = text_of_each_value(normalized[col])
        if _is_duration_column(normalized[col]):
            # A count of its unit, as the Arrow route's int64 cell reads.
            normalized[col] = _duration_ticks(normalized[col])
        if normalized[col].dtype == object:
            normalized[col] = normalized[col].apply(safe_json_loads)
        normalized[col] = normalized[col].apply(_json_cell)

    return normalized.astype(object).where(pd.notnull(normalized), None)


#: What ``infer_dtype`` calls an ``object`` column of dates, of times or of
#: durations, whose cells ``json.dumps`` refuses.
_TEMPORAL_OBJECT_CELLS = frozenset({"date", "datetime", "timedelta"})


def _temporal_positions(frame):
    """The positions of *frame*'s columns of times, dates or durations: a
    ``datetime64`` column, zoned or naive, a duration column, or an
    ``object`` column of dates, times or ``Timedelta`` cells, as a parquet
    date column reads back. Read from its dtypes: only an ``object`` column
    has its cells looked at."""
    return [
        position for position, dtype in enumerate(frame.dtypes)
        if pd.api.types.is_datetime64_any_dtype(dtype) or _is_duration_dtype(dtype)
        or (
            pd.api.types.is_object_dtype(dtype)
            and pd.api.types.infer_dtype(frame.iloc[:, position], skipna=True) in _TEMPORAL_OBJECT_CELLS
        )
    ]


def temporal_columns_for_json(frame):
    """*frame* with each column of times, dates or durations as the JSON
    route sends it (:func:`normalize_dataframe_for_json`): a time as its ISO
    text and a missing one as ``"NaT"``, a date as its ISO text, a duration
    as a count of its unit, and a missing date or duration as ``None``.

    What a JavaScript node gets of a table (``js_inputs.to_js_value``), whose
    ``json.dumps`` refuses a Timestamp, a Timedelta and a date. Every other
    column stays as it is, its NaN and its JSON-looking text included, and a
    frame without such a column is *frame* itself: what a node got of it
    before, it gets now.
    """
    positions = _temporal_positions(frame)
    if not positions:
        return frame
    frame = frame.copy(deep=False)
    for position in positions:
        # One column at a time, so a name two columns share is no matter. Put
        # back as the Series it is: an array of text would be read as pandas'
        # string type, whose missing value is NaN, not None.
        sent = normalize_dataframe_for_json(frame.iloc[:, [position]])
        frame.isetitem(position, sent.iloc[:, 0])
    return frame


def fix_json_strings(gdf):
    """Make every non-active column of a GeoDataFrame JSON-safe.

    Two things here are easy to get wrong. The column to skip is the frame's
    *active* geometry column, whatever it is called -- keying off the literal
    'geometry' mangles a frame whose geometry is named `geom`, and leaves a
    plain string column that happens to be called 'geometry' untouched when it
    should be processed.

    And a *secondary* geometry column (a `centroid`, an `envelope`) is a normal
    column here: it must not go through `safe_json_loads`, which only makes
    sense for strings, but it does need `_make_serializable` to turn its shapely
    objects into GeoJSON dicts.

    A duration column goes as a count of its unit, as a plain table's
    (:func:`normalize_dataframe_for_json`): `to_json()` refuses a Timedelta.
    """
    gdf = gdf.copy()
    active = active_geometry_name(gdf)

    for col in gdf.columns:
        if col == active:
            continue
        if _is_duration_column(gdf[col]):
            # A count of its unit, as the Arrow route's int64 cell reads.
            gdf[col] = _duration_ticks(gdf[col])
        if str(gdf[col].dtype) != 'geometry':
            gdf[col] = gdf[col].apply(safe_json_loads)
        gdf[col] = gdf[col].apply(_make_serializable)

    return gdf

def _frame_schema(frame):
    """Column name -> pandas dtype string, e.g. ``{'pop': 'int64'}``.

    The same shape the `data-summary` node already produces and renders. It
    travels with the payload so that consumers do not have to sniff values:
    telling a date from a string, or a zip code from a measurement, is exactly
    where guessing goes wrong.
    """
    return frame.dtypes.astype(str).to_dict()


def _frame_columns(frame):
    """The frame's columns, in its own order. ``schema`` and a DataFrame's
    ``data`` are JSON objects, whose order Flask's ``jsonify`` drops: it sorts
    their keys. A list keeps it, so a chip's preview and the header's lists
    show a frame's columns as its code made them."""
    return [str(column) for column in frame.columns]


def _is_frame_or_raster(value):
    """Whether *value* is a DataFrame, a GeoDataFrame, the first rows of one
    or a rasterio dataset: what JSON cannot carry, and ``parseOutput`` sends
    as an envelope."""
    return isinstance(value, (pd.DataFrame, FirstRows)) or is_dataset(value)


def _holds_frames(mapping):
    """Whether the dict *mapping* holds a frame or a raster: as one of its
    values, as an item of a list or tuple value, or in a dict value that holds
    one by this same test. That is a dict of frames, which the store keeps as
    ``dict_of_ids``. Lists are looked into one level only, so a large JSON
    dict, such as a FeatureCollection, costs a pass over its own values and
    its lists' items, never a walk of every coordinate."""
    for value in mapping.values():
        if _is_frame_or_raster(value):
            return True
        if isinstance(value, dict) and _holds_frames(value):
            return True
        if isinstance(value, (list, tuple)) and any(_is_frame_or_raster(item) for item in value):
            return True
    return False


def without_rows(value):
    """*value* with each table inside it, in a dict or a list, as its columns
    alone, with no rows: what a menu, or a dataset widget an input picks, reads
    of that input (``/get``'s ``withoutRows``). No text it takes is in a table,
    so a few words beside a large one are a small read. A table that is the
    whole value keeps its rows. Tables are looked for where
    :func:`_holds_frames` looks."""
    def inside(held):
        return held.iloc[:0] if isinstance(held, pd.DataFrame) else without_rows(held)

    if isinstance(value, dict):
        return {key: inside(cell) for key, cell in value.items()} if _holds_frames(value) else value
    if isinstance(value, (list, tuple)) and any(_is_frame_or_raster(item) for item in value):
        return type(value)(inside(item) for item in value)
    return value


def only(value, keys):
    """What the dict *value* holds under *keys*, but for a table or a raster:
    what the backend reads of a node's input before the node runs (``/get``'s
    ``only``), a few words that can stand beside megabytes. Nothing for a value
    that is no dict."""
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in keys if key in value and not _holds_frames({key: value[key]})}


def _raster_described(dataset):
    """What a chip's preview shows of the rasterio *dataset*
    (``rasters.described``), or None when GDAL cannot say: ``/get`` still
    sends the raster's file."""
    from utk_curio.sandbox.util.rasters import described

    try:
        return described(dataset)
    except Exception:  # noqa: BLE001 - a description is no reason to fail the read
        return None


# Output Functions
def parseOutput(output, stored_levels=None):
    """*output* as the JSON route sends it. *stored_levels*, for a plain
    table read from a stored file, is what that file stores of its index
    levels (:func:`stored_table_levels`): the envelope names them when they
    fit the table read (``codec.index_levels``), which a read of its first
    rows cannot tell by itself. The first rows of a table
    (``codec.FirstRows``), on their own or in a list, a tuple or a dict, go
    as the table does, marked as its preview: ``preview``, ``previewRows``,
    how many they are, and ``totalRows``, how many the table has."""
    import math
    json_output = {'data': '', 'dataType': ''}
    if isinstance(output, float) and not math.isfinite(output):
        # NaN / +Inf / -Inf are not valid JSON; emit null so simplejson-strict
        # clients (the e2e test client) can parse the response.
        json_output['data'] = None
        json_output['dataType'] = 'float'
    elif isinstance(output, (int, float, bool, str)):
        json_output['data'] = output
        json_output['dataType'] = type(output).__name__
    elif isinstance(output, list):
        json_output['data'] = [parseOutput(elem) for elem in output]
        json_output['dataType'] = type(output).__name__
    elif isinstance(output, dict):
        # A dict of frames is answered as a list or a tuple of them is: each
        # value as parseOutput answers it, under its key. Any other dict is
        # the JSON it already is.
        json_output['data'] = (
            {key: parseOutput(value) for key, value in output.items()}
            if _holds_frames(output) else output
        )
        json_output['dataType'] = type(output).__name__
    elif isinstance(output, pd.DataFrame) and not is_geospatial_frame(output):
        levels, resettable = index_levels(output, stored_levels)
        # Its index levels as its first columns, as the Arrow route reads
        # them from the stored file (codec.index_as_columns).
        table = index_as_columns(output, levels)
        clean_df = normalize_dataframe_for_json(table)
        json_output['data'] = clean_df.to_dict(orient='list')
        json_output['dataType'] = 'dataframe'
        json_output['schema'] = _frame_schema(table)
        json_output['columns'] = _frame_columns(table)
        # Which of those columns are its index levels, ``[]`` for row
        # numbers: the next node holds them as its index, not as columns,
        # and the chips in its header say so. And which of them its
        # ``reset_index()`` makes a column of that name, which their words
        # say how to read.
        json_output['indexColumns'] = levels
        json_output['resettableIndexColumns'] = resettable
        # The label of the bundle part it was read from, which a plain table
        # keeps alone (codec.kept_table_metadata), beside its rows: Data
        # Export's Part dropdown names the part by it.
        kept_table = kept_table_metadata(output)
        if kept_table:
            json_output['metadata'] = kept_table
    elif is_geospatial_frame(output):
        # A period or an interval as its text, as the Arrow route sends it
        # (arrow_page_batch): ``to_json`` refuses a Period.
        gdf = fix_json_strings(periods_and_intervals_as_text(output))
        # `is_geospatial_frame` guarantees an active column, so `.to_json()`,
        # `.crs` and `.geometry` are all safe from here on. A GeoDataFrame
        # without one took the `dataframe` branch above.
        active = active_geometry_name(output)
        geojson_dict = finite_geojson(gdf.to_json())
        # geopandas ≥1.0 removed the non-standard 'crs' key from to_json() output
        # (deprecated since 0.9, following RFC 7946). Re-inject it so that
        # JavaScript consumers (e.g. the autk-grammar behavior) can determine
        # the coordinate reference system without guessing from coordinate values.
        crs = geojson_crs(output.crs)
        if crs is not None:
            geojson_dict['crs'] = crs
        # Which column holds the geometry, under its own pandas name. Without
        # this the browser has to guess, and cannot tell a frame whose geometry
        # is called `geom` from one that has no geometry at all.
        geojson_dict['geometry_name'] = active
        json_output['data'] = geojson_dict
        json_output['dataType'] = 'geodataframe'
        # Top level, exactly as on the dataframe branch: the column types are a
        # property of the frame, not of the GeoJSON, and a consumer should not
        # have to know which branch it is on to read them.
        json_output['schema'] = _frame_schema(output)
        json_output['columns'] = _frame_columns(output)
        # The frame's own name, Autark layer type and workspace, the label of
        # the bundle part it was read from, and what a Map Editor says of it,
        # as the Arrow path sends them in its X-Curio-Frame-Metadata header.
        frame_metadata = getattr(output, 'metadata', None)
        sent = {**(frame_metadata if isinstance(frame_metadata, dict) else {})}
        if MAP_EDITOR in vars(output):
            sent[MAP_EDITOR] = vars(output)[MAP_EDITOR]
        kept = {key: sent[key] for key in ('name', 'layerType', 'workspace', PART_LABEL, MAP_EDITOR) if key in sent}
        if kept:
            json_output['data']['metadata'] = kept
    elif is_dataset(output):
        json_output['data'] = output.name
        json_output['dataType'] = 'raster'
        # What it is, beside its file, for a chip's preview: its size, its
        # bands and its CRS.
        meta = _raster_described(output)
        if meta is not None:
            json_output['meta'] = meta
    elif isinstance(output, tuple):
        json_output['data'] = [parseOutput(elem) for elem in output]
        json_output['dataType'] = 'outputs'
    elif isinstance(output, FirstRows):
        json_output = parseOutput(output.frame, output.levels)
        json_output['preview'] = True
        json_output['previewRows'] = len(output.frame)
        json_output['totalRows'] = output.total

    return json_output

#DuckDB handlers:
def _make_id():
    """Generate a unique id: {timestamp}_{hash}."""
    timestamp = str(int(time.time() * 1000))  # millisecond precision to avoid collisions
    random_part = hashlib.sha256(os.urandom(16)).digest()[:4].hex()
    return f"{timestamp}_{random_part}"


def _shared_data_dir() -> Path:
    """The shared data folder (:func:`_shared_data_dir_named`), made first
    when it is not there."""
    data_dir = _shared_data_dir_named()
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def _shared_data_dir_named() -> Path:
    """The shared data folder, named and not made: ``CURIO_SHARED_DATA``,
    ``./.curio/data/`` when it is unset, read from the launch folder
    (``CURIO_LAUNCH_CWD``, the working folder when it is unset). The start
    with isolation off names it only to look beside it, where node code's
    DuckDB spilled (``account_folders.remove_spill_leftovers``), so a folder
    that cannot be made there stops no start; the first read or run that
    needs it makes it, or fails in its own words."""
    launch_dir = Path(os.environ.get("CURIO_LAUNCH_CWD", os.getcwd())).resolve()
    shared_data = os.environ.get("CURIO_SHARED_DATA", "./.curio/data/")
    return (launch_dir / shared_data).resolve()


def _stored_artifact_rel_path(art_id, suffix=".parquet"):
    return f"artifacts/{art_id}{suffix}"


def _resolve_stored_artifact_path(rel_path, *, create_parent=False) -> Path:
    """The file a row names, which must be the store's, or in the folder of an
    account's result (``util/results.py``)."""
    data_dir = _shared_data_dir()
    full_path = (data_dir / rel_path).resolve()
    if not full_path.is_relative_to(data_dir) and results.session_of(full_path) is None:
        raise PermissionError(f"Access to artifact path '{full_path}' is not allowed.")
    if create_parent:
        full_path.parent.mkdir(parents=True, exist_ok=True)
    return full_path


def _parquet_source(value_str, blob):
    if value_str:
        return _resolve_stored_artifact_path(value_str)
    if blob is None:
        raise ValueError("Artifact has no parquet payload")
    return io.BytesIO(blob)


#: What the file that keeps a dict or list output's JSON, compressed, is
#: named after its id (:meth:`ArtifactKeep.json_file`).
JSON_ARTIFACT_SUFFIX = ".json.zlib"


def _json_artifact_rel_path(art_id):
    return _stored_artifact_rel_path(art_id, JSON_ARTIFACT_SUFFIX)


def _json_of(value):
    """The JSON of *value*, a dict or list output, as the store keeps it:
    each number that is not finite written as null, and no bare ``NaN`` or
    ``Infinity`` anywhere. Raises ``TypeError`` for a value JSON cannot
    write, such as one that holds frames."""
    # allow_nan=False makes invalid floats a hard error instead of silently
    # emitting bare NaN/Infinity tokens; _json_safe_value scrubs them to null
    # first so a legitimate non-finite value persists as null rather than raising.
    return json.dumps(_json_safe_value(value), ensure_ascii=False, allow_nan=False).encode("utf-8")


#: The most JSON this sandbox reads of a dict or list output's compressed
#: file (:func:`_held_json`), read when a read is made: the size every read of
#: one in a server reads with (``json_zlib.MAX_JSON_BYTES``).
MAX_JSON_BYTES = json_zlib.MAX_JSON_BYTES


def _compress_into(target, handle):
    """Write the JSON *handle* reads into the open file *target*, compressed
    as the store keeps a dict or list output's, a part at a time as it is
    read, none of it parsed."""
    compressor = zlib.compressobj()
    for part in iter(lambda: handle.read(json_zlib.READ_BYTES), b""):
        target.write(compressor.compress(part))
    target.write(compressor.flush())


def _read_json_artifact(rel_path):
    """The value of the dict or list output kept at *rel_path*, its JSON
    read up to the limit (:func:`_held_json`). A server whose isolation is
    on parses it only in a read's own process (``geo_open.require``)."""
    from utk_curio.sandbox.reads import geo_open

    geo_open.require("json")
    return json.loads(_held_json(_resolve_stored_artifact_path(rel_path)).decode("utf-8"))


def _inline_json(text):
    """The value of a dict or list output a store row keeps inline, in
    ``value_json``, as rows did before the store kept one in a file. A
    server whose isolation is on parses it only in a read's own process
    (``geo_open.require``), as it parses one kept in its file
    (:func:`_read_json_artifact`)."""
    from utk_curio.sandbox.reads import geo_open

    geo_open.require("json")
    return json.loads(text)


def _held_json(path):
    """The JSON the compressed file *path* of a dict or list output holds,
    decompressed up to :data:`MAX_JSON_BYTES` of it (``json_zlib.decompressed``).
    Every read of one in this sandbox's process, or the backend's, reads it
    so: ``/get``, a run's input in process and its staging for a run of its
    own, and the outputs a wrapper names. One that holds more is refused, 400,
    in words that name the limit, and one whose compressed JSON is cut short
    or is not zlib's, 500, in words too (``reads.ReadRefused``)."""
    from utk_curio.sandbox.reads import ReadRefused

    try:
        return json_zlib.decompressed(path, MAX_JSON_BYTES)
    except json_zlib.JsonTooLarge as exc:
        raise ReadRefused(
            400, "too-large", f"This output holds more than {exc.limit} of JSON, more than Curio reads.",
        ) from exc
    except zlib.error as exc:
        raise ReadRefused(500, "unreadable", f"Could not decompress this output to read it: {exc}") from exc


def json_past_the_limit():
    """The refusal of a dict or list output's plain JSON that holds more than
    :data:`MAX_JSON_BYTES`, 400, in the words :func:`_held_json` refuses
    compressed JSON past it in (``reads.ReadRefused``)."""
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(
        400, "too-large",
        f"This output holds more than {json_zlib.limit_in_words(MAX_JSON_BYTES)} of JSON, more than Curio reads.",
    )


def output_past_the_limit(limit):
    """The refusal of a node's dict or list output that holds more than
    *limit* bytes of JSON, more than Curio keeps (:data:`MAX_JSON_BYTES`),
    400, in words that name the limit (``reads.ReadRefused``): a Python
    node's, as its run's own process wrote it (``staging.persist_output``),
    and a JavaScript node's, as Node wrote it (``worker.run_js_script``)."""
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(
        400, "too-large",
        f"This node's output holds more than {json_zlib.limit_in_words(limit)} of JSON, more than Curio keeps.",
    )


#: The keep this thread is in, which a keep it begins in it joins
#: (:class:`ArtifactKeep`).
_keeping = threading.local()


class ArtifactKeep:
    """The one place that keeps an artifact in the store.

    Every output the sandbox keeps in its store is kept here alone, whatever
    its kind (a table, a geo table, a raster, a dict, a list or a value): the
    file the store writes or moves into its artifacts folder for it, when it
    has one, and its rows, each written with a kept table's reader tag in the
    one statement that adds it, all in one transaction, so a keep that fails
    at any step leaves no file, no folder DuckDB spilled in and no row.

    ``with ArtifactKeep(tag) as keep:`` begins a keep whose rows carry the
    reader tag *tag*, or none. Within it, :meth:`file` names a file its
    caller writes or moves in, :meth:`json_file` writes a dict or list
    output's JSON, :meth:`handed_on` gives a file of another output's a second
    name, and :meth:`row` adds a row. A keep begun within another on
    the same thread joins it: its files and rows are the outermost keep's,
    and when it fails, what it added goes. The rows are written as the
    outermost keep ends, in one transaction. When anything within the keep
    fails, or the rows' write or their commit fails or is stopped (a
    ``KeyboardInterrupt`` or ``SystemExit``, raised again as it is), its
    files go, each with the folder DuckDB spilled in beside it
    (``codec.spill_folder_beside``), and no row is kept. A failure out of
    room, past a quota, for an input or output error or past the largest
    file the process may write (:data:`NOT_KEPT_NOW`), told by an error's
    number or by DuckDB's words, is raised as ``codec.TableNotWritten``, in
    whose words a route answers 503 and a run fails; any other is raised as
    it is. The outermost keep holds the store's connection while it lasts
    (``db.connection_in_use``), so the store's sweep leaves the folders
    DuckDB spills in.

    A keep whose tag is a session that names an account
    (``kept_sessions.account_of``) keeps the output in the folder of that
    account's result instead, and never opens the store: its files are made
    there, and its rows go in the folder's record as it ends
    (``results.add``). One that fails takes the folder with it, but for a
    result an earlier keep left there, which stays as it was.
    """

    #: The one statement that adds a row, its reader tag among its values.
    _ADDS_A_ROW = (
        "INSERT INTO artifacts (id, node_id, kind, session_id, value_int, value_float, value_str, value_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
    )

    def __init__(self, tag=None):
        self._tag = tag
        self._in_an_account = account_of(tag) is not None
        self._outer = None
        self._hold = None
        self._files = []
        self._rows = []
        self._mark = (0, 0)

    def __enter__(self):
        outer = getattr(_keeping, "keep", None)
        if outer is not None:
            self._outer, self._files, self._rows = outer, outer._files, outer._rows
            self._mark = (len(self._files), len(self._rows))
            return self
        self._hold = contextlib.nullcontext() if self._in_an_account else connection_in_use()
        self._hold.__enter__()
        try:
            if self._in_an_account:
                keeps_outputs()
            else:
                init_db()
        except BaseException as error:
            # Whatever stopped the open, the store's connection is held no
            # longer; a stop that is no error is raised again as it is.
            self._hold.__exit__(None, None, None)
            unkept = _not_kept_now(error)
            if unkept is None or unkept is error:
                raise
            raise unkept from error
        _keeping.keep = self
        return self

    def __exit__(self, kind, error, trace):
        if self._outer is not None:
            if error is None:
                return False
            taken = self._take_back()
        else:
            try:
                if error is None:
                    error = self._rows_failure()
                    if error is None:
                        return False
                taken = self._take_back()
            finally:
                _keeping.keep = None
                self._hold.__exit__(None, None, None)
        unkept = _not_kept_now(error, taken)
        if unkept is not None and unkept is not error:
            raise unkept from error
        if kind is None:
            raise error
        return False

    def file(self, art_id, suffix=".parquet"):
        """The file in the store's artifacts folder that keeps *art_id*,
        named after it with *suffix*, its folder made: ``(name, path)``, the
        name its row keeps and its path. The keep's caller writes it there,
        or moves it in; it goes if the keep fails. In an account's result, a
        file of its folder, which its row names by its path."""
        if self._in_an_account:
            path = results.make(self._tag) / f"{art_id}{suffix}"
            name = str(path)
        else:
            name = _stored_artifact_rel_path(art_id, suffix)
            path = _resolve_stored_artifact_path(name, create_parent=True)
        self._files.append(path)
        return name, path

    def handed_on(self, art_id, name, *, raster=False):
        """What the row of *art_id* names, *name* being the file a run in this
        process opened a *raster* from, or a text it returned: that itself, but
        for a file of Curio's that can go before the output does, with another
        output or a dataset (``results.of_curios``). That one gets a second name
        in the folder of this output's own files
        (``output_files.run_output_dir``), as do those read with it
        (``results.read_with``), and the row names it there."""
        from utk_curio.sandbox.util.output_files import run_output_dir

        source = results.of_curios(name, raster=raster)
        if source is None:
            return name
        folder = run_output_dir(art_id, self._tag)
        own = folder.parents[1] if self._in_an_account else folder  # a whole result is its run's own
        if source.resolve().is_relative_to(own.resolve()):
            return str(own / source.resolve().relative_to(own.resolve()))
        for path in results.read_with(source, raster=raster):
            self._files.append(folder / path.relative_to(source.parent))
            results.second_name(path, self._files[-1])
        return str(folder / source.name)

    def json_file(self, art_id, handle):
        """Write the JSON *handle* reads into the file that keeps the dict or
        list output *art_id*, compressed a part at a time as it is read, none
        of it parsed (:func:`_compress_into`): the name its row keeps."""
        name, path = self.file(art_id, JSON_ARTIFACT_SUFFIX)
        with open(path, "wb") as target:
            _compress_into(target, handle)
        return name

    def row(self, art_id, kind, *, node_id=None, value_int=None, value_float=None, value_str=None, value_json=None):
        """Add the row of the artifact *art_id*, of *kind*, with the keep's
        reader tag: written as the outermost keep ends."""
        self._rows.append([art_id, node_id, kind, self._tag, value_int, value_float, value_str, value_json])

    def _rows_failure(self):
        """The error the keep's rows' write failed with (:meth:`_write_rows`),
        or None once they are written. A stop that is no error, Ctrl-C's
        ``KeyboardInterrupt`` or ``SystemExit``, takes the keep's files back
        too and is raised again as it is."""
        try:
            self._write_rows()
        except Exception as failed:
            return failed
        except BaseException:
            self._take_back()
            raise
        return None

    def _write_rows(self):
        """Write the keep's rows in one transaction, or none of them."""
        if not self._rows:
            return
        if self._in_an_account:
            results.add(self._tag, self._rows, self._files)
            return
        con = get_connection()
        con.execute("BEGIN TRANSACTION")
        try:
            for row in self._rows:
                con.execute(self._ADDS_A_ROW, row)
            con.execute("COMMIT")
        except BaseException:
            # No transaction stays open on this thread's cursor, whatever
            # stopped the write; a commit that failed has ended its own.
            with contextlib.suppress(Exception):
                con.execute("ROLLBACK")
            raise

    def _take_back(self):
        """Remove each file this keep, and each keep that joined it, named
        since it began, with the folder DuckDB spilled in beside it, and
        forget their rows: the paths of those files and folders."""
        files, rows = self._mark
        taken = []
        for path in reversed(self._files[files:]):
            with contextlib.suppress(OSError):
                path.unlink()
            shutil.rmtree(spill_folder_beside(path), ignore_errors=True)
            taken += [str(path), spill_folder_beside(path)]
        del self._files[files:]
        del self._rows[rows:]
        if self._in_an_account and self._outer is None:
            results.forget_unfinished(self._tag)
        return taken


def _not_kept_now(error, files=()):
    """The ``codec.TableNotWritten`` that *error*, raised as the store kept an
    output, stands for, or None: *error* itself when it is one, else one of
    :data:`NOT_KEPT_NOW` that *error*, or an error that caused it, carries as
    its number, or says in DuckDB's words for a write, a sync or a commit
    that failed, or for an open or a making of one of *files*, the keep's
    files and the folders DuckDB spills in beside them, or of the store's
    own (``combine.duckdb_write_error``)."""
    import duckdb

    from utk_curio.sandbox.reads.combine import duckdb_write_error

    if isinstance(error, TableNotWritten):
        return error
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        number = error.errno if isinstance(error, OSError) and error.errno in NOT_KEPT_NOW else None
        if number is None and isinstance(error, duckdb.Error):
            number = duckdb_write_error(error, (*files, *_store_files()), NOT_KEPT_NOW)
        if number is not None:
            return TableNotWritten(number, os.strerror(number))
        error = error.__cause__
    return None


def _store_files():
    """The store's database file, its log and the folder it spills in: what
    DuckDB's words name when its open or making of one fails."""
    try:
        path = get_db_path()
    except OSError:
        return ()
    return (path, f"{path}.wal", f"{path}{STORE_SPILL_SUFFIX}")


def save_to_duckdb(value, node_id=None, session_id=None, art_id=None):
    """
    Save a Python value to the artifacts table.

    The value is kept through the one place that keeps an artifact in the
    store (:class:`ArtifactKeep`): its file, when it has one, and its rows,
    each with a kept table's reader tag in the statement that adds it, or,
    when any part of its save fails, nothing of it.

    Args:
        value: the raw Python object (DataFrame, GeoDataFrame, int, str, list, dict, tuple, rasterio dataset, etc.)
               OR a parsed output dict (from parseOutput) for compatibility.
        node_id: the workflow node id that produced this artifact.
        session_id: Bearer token of the session that produced this artifact.
                    Used to scope artifact access so concurrent sessions are isolated.
        art_id: the id to store it as, when the run chose it before it ran
                (its output folder is named after it, util/output_files.py).

    Returns:
        str: the id of the new artifact row.

    Raises:
        codec.TableNotWritten: the store could not keep the value now, out of
            room, past a quota, for an input or output error or past the
            largest file the process may write (:data:`NOT_KEPT_NOW`): DuckDB's
            write of its table or its spill beside the table's file, Arrow's
            write of its geo table, the write of its JSON, or the write of its
            rows or their commit.
        codec.RasterNotWhole: the value is a GeoTIFF on disk that GDAL left
            cut short (``geo_open.refuse_cut_geotiff``).
    """
    with ArtifactKeep(session_id) as keep:
        art_id = art_id or _make_id()

        if value is None:
            keep.row(art_id, 'null', node_id=node_id)

        # --- Tuple: split into children + parent pointer row ---
        elif isinstance(value, tuple):
            child_ids = [save_to_duckdb(child, node_id=node_id, session_id=session_id) for child in value]
            keep.row(art_id, 'outputs', node_id=node_id, value_json=json.dumps(child_ids))

        # --- bool MUST come before int (bool is a subclass of int) ---
        elif isinstance(value, bool):
            keep.row(art_id, 'bool', node_id=node_id, value_int=1 if value else 0)

        elif isinstance(value, int):
            keep.row(art_id, 'int', node_id=node_id, value_int=value)

        elif isinstance(value, float):
            keep.row(art_id, 'float', node_id=node_id, value_float=value)

        elif isinstance(value, str):
            keep.row(art_id, 'str', node_id=node_id, value_str=keep.handed_on(art_id, value))

        elif isinstance(value, (list, dict)):
            kind = 'list' if isinstance(value, list) else 'dict'
            try:
                # fast path: JSON-native values (ints, strs, simple nested lists/dicts)
                held = _json_of(value)
            except TypeError:
                held = None
            if held is not None:
                keep.row(art_id, kind, node_id=node_id, value_str=keep.json_file(art_id, io.BytesIO(held)))
            elif kind == 'list':
                # fallback: the list holds DataFrames/GeoDataFrames/etc.: each
                # element saved as its own artifact, their ids stored here
                child_ids = [save_to_duckdb(child, node_id=node_id, session_id=session_id) for child in value]
                keep.row(art_id, 'list_of_ids', node_id=node_id, value_json=json.dumps(child_ids))
            else:
                child_id_map = {k: save_to_duckdb(v, node_id=node_id, session_id=session_id) for k, v in value.items()}
                keep.row(art_id, 'dict_of_ids', node_id=node_id, value_json=json.dumps(child_id_map))

        # --- GeoDataFrame MUST come before DataFrame (gpd.GeoDataFrame subclasses pd.DataFrame) ---
        elif is_geospatial_frame(value):
            prepared, encoded_object_columns = _prepare_frame_for_parquet(
                value,
                geometry_col=active_geometry_name(value),
            )
            rel_path, parquet_path = keep.file(art_id)
            # GeoParquet: CRS preserved automatically.
            _write_geo_parquet(prepared, parquet_path)
            # parquet drops Python-side attributes like ``gdf.metadata`` (set by
            # parse_geodataframe when upstream JSON carried a metadata.name), so
            # the frame's own metadata, never a column of that name, is kept in
            # value_json and restored on load (codec.kept_geo_table_metadata).
            meta_json = _serialize_parquet_meta(
                frame_metadata=kept_geo_table_metadata(value),
                encoded_object_columns=encoded_object_columns,
                crs=frame_crs_name(value),
            )
            keep.row(art_id, 'geodataframe', node_id=node_id, value_str=rel_path, value_json=meta_json)

        elif isinstance(value, pd.DataFrame):
            prepared, encoded_object_columns = _prepare_frame_for_parquet(value)
            rel_path, parquet_path = keep.file(art_id)
            # DuckDB spills beside the file, in a folder of the store's own
            # that no other write shares, while the keep holds the store's
            # connection, so the store's sweep leaves that folder
            # (forget_made_before).
            _write_dataframe_parquet(prepared, parquet_path, spill_folder=spill_folder_beside(parquet_path))
            # A plain table keeps only its bundle part's label (codec.PART_LABEL).
            meta_json = _serialize_parquet_meta(
                frame_metadata=kept_table_metadata(value),
                encoded_object_columns=encoded_object_columns,
            )
            keep.row(art_id, 'dataframe', node_id=node_id, value_str=rel_path, value_json=meta_json)

        elif is_dataset(value):
            # Kept by its file's path, once a GeoTIFF on disk is found whole,
            # the file only read: one cut short raises codec.RasterNotWhole,
            # and nothing of it is kept.
            from utk_curio.sandbox.reads import geo_open

            geo_open.refuse_cut_geotiff(value)
            keep.row(art_id, 'raster', node_id=node_id, value_str=keep.handed_on(art_id, value.name, raster=True))

        else:
            raise cannot_hand_on(value)

        return art_id


def session_may_read(stored_session, session_id) -> bool:
    """Whether *session_id* may read an artifact row tagged *stored_session*:
    its own, or a row that carries no reader tag.

    A row carries none when it was made before rows carried one, or when a
    keep made it for a run asked with no sign-in, which names no reader.
    Every other row carries its tag from the moment it exists: a keep writes
    the tag in the one statement that adds the row (:class:`ArtifactKeep`).

    A kept run's step (``common/kept_sessions.py``), a dashboard viewer's
    among them, also reads what that dataflow's other kept steps made. The
    backend runs each step in a session of its own and hands it only outputs
    of that dataflow: its run's earlier steps and the outputs kept from
    earlier runs. No session of another shape reads theirs, and they read no
    other session's. One that names an account's result reads that result
    (:func:`stored_row`), and here only a row with no tag.
    """
    if session_id is None or stored_session is None or stored_session == session_id:
        return True
    return account_of(session_id) is None and is_kept_session(session_id) and is_kept_session(stored_session)


def readable_artifacts(reads, sessions=()) -> list:
    """The artifact ids among *reads*, ``{id: the session it is read under,
    or a list of sessions}``, whose rows one of its sessions or of *sessions*,
    which every id is read under, may read (:func:`stored_row`).

    An id read under no session (None) is not among them, though a read under
    none reads any row. One read under a list reads a row that carries no
    session whatever the list holds, so an empty list reads only such a row.
    An id with no row is never among them. A kept run's session among
    *sessions* reads nothing: it could read what every kept run made in the
    store, so it reads only the ids it is named for."""
    shared = [session for session in sessions or () if session and not is_kept_session(session)]
    asked, found = {}, []
    for art_id, own in reads.items():
        if isinstance(own, str):
            own = [own] if own else None
        if not art_id or own is None:
            continue
        own = [session for session in own if session]
        if any(results.row(art_id, session) is not None for session in own):
            found.append(art_id)
        else:
            asked[art_id] = own + shared
    if not asked:
        return found
    placeholders = ",".join("?" for _ in asked)
    con = get_read_connection()
    try:
        rows = con.execute(
            f"SELECT id, session_id FROM artifacts WHERE id IN ({placeholders})", list(asked),
        ).fetchall()
    finally:
        con.close()
    return found + [
        art_id for art_id, stored in rows
        if stored is None or any(session_may_read(stored, session) for session in asked[art_id])
    ]


def stored_row(art_id, session_id=None):
    """The row of the artifact *art_id*, ``(kind, value_int, value_float,
    value_str, value_json, blob)``, as a read under *session_id* finds it: the
    one way every read of an output finds it. It is in the result of an
    account's that the session names (``util/results.py``), else in the store,
    when the session may read it there (:func:`session_may_read`).

    Raises ``KeyError`` for one that is in neither, or that the session may not
    read: reported as missing rather than forbidden, so a caller cannot probe
    for another session's artifacts."""
    kept = results.row(art_id, session_id)
    if kept is not None:
        return kept
    # Reuse the persistent R/W connection (sandbox) or open a fresh R/O connection
    # (backend), so one file is never open in two modes.
    con = get_read_connection()
    try:
        row = con.execute(
            "SELECT kind, value_int, value_float, value_str, value_json, blob, session_id "
            "FROM artifacts WHERE id = ?",
            [art_id]
        ).fetchone()
    finally:
        with contextlib.suppress(Exception):
            con.close()
    if row is None or not session_may_read(row[6], session_id):
        raise KeyError(f"No artifact with id {art_id}")
    return row[:6]


def load_from_duckdb(art_id, session_id=None, rows=None):
    """
    Load an artifact by id.

    If session_id is provided, the artifact must belong to that session (or have
    no session_id, for backward compatibility with pre-isolation artifacts):
    :func:`stored_row`.

    Returns the reconstructed Python value (DataFrame, GeoDataFrame, tuple, int, etc.).
    With *rows*, each table in it, at any depth, is its first *rows* rows alone,
    read from its file and no further (``codec.FirstRows``); anything else is whole.
    """
    kind, v_int, v_float, v_str, v_json, blob = stored_row(art_id, session_id)

    if kind == 'null':
        result = None
    elif kind == 'bool':
        result = bool(v_int)
    elif kind == 'int':
        result = v_int
    elif kind == 'float':
        result = v_float
    elif kind == 'str':
        result = v_str
    elif kind == 'list':
        result = _read_json_artifact(v_str) if v_str else _inline_json(v_json)
    elif kind == 'dict':
        result = _read_json_artifact(v_str) if v_str else _inline_json(v_json)
    elif kind in ('dataframe', 'geodataframe'):
        # With the .metadata attribute stashed at save time (see save_to_duckdb).
        frame_meta, encoded_object_columns = _parse_parquet_meta(v_json)
        result = stored_table(kind, _parquet_source(v_str, blob), encoded_object_columns, frame_meta, rows=rows)
    elif kind == 'raster':
        from utk_curio.sandbox.reads import geo_open

        result = geo_open.raster(v_str)
    elif kind == 'list_of_ids':
        result = [load_from_duckdb(cid, session_id=session_id, rows=rows) for cid in json.loads(v_json)]
    elif kind == 'dict_of_ids':
        result = {k: load_from_duckdb(cid, session_id=session_id, rows=rows) for k, cid in json.loads(v_json).items()}
    elif kind == 'outputs':
        result = tuple(load_from_duckdb(cid, session_id=session_id, rows=rows) for cid in json.loads(v_json))
    else:
        raise ValueError(f"Unknown kind: {kind}")

    return result


# Arrow type -> the dtype string the JSON path sends, for the cases the two
# spell differently. Everything else (int64, int32, bool, ...) is already the
# same word on both sides, so it passes through.
#
# Needed because the two writers disagree: a GeoDataFrame goes through pandas
# ``to_parquet`` and carries ``b'pandas'`` metadata with every dtype, while a
# DataFrame is written by DuckDB's ``COPY TO PARQUET``, whose ``b'pandas'``
# key, when it has one, names its index and its column labels alone. Rather than
# make the client guess from Arrow types -- where a mistake is silent and
# per-column -- the translation lives here, next to ``_frame_schema``, with a
# test comparing both kinds against what the JSON path actually sends.
_ARROW_DTYPE_NAMES = {
    "double": "float64",
    "float": "float32",
    "halffloat": "float16",
    "string": "str",
    "large_string": "str",
    "binary": "object",
    "large_binary": "object",
}


#: The pyarrow types that pandas gives its periods and intervals, in which a
#: stored table holds them (``codec._arrow_typed_columns``). Arrow JS reads
#: such a column as the values that pyarrow stores, a number for a period
#: and the two ends of an interval, so the Arrow route sends each value as
#: its text, as the JSON route does.
_SENT_AS_TEXT = frozenset({"pandas.period", "pandas.interval"})


def _sent_as_text(arrow_type):
    import pyarrow as pa

    return isinstance(arrow_type, pa.ExtensionType) and arrow_type.extension_name in _SENT_AS_TEXT


def arrow_page_schema(schema):
    """*schema*, a stored table's Arrow schema, as the Arrow route sends
    it: each column of periods or intervals as text
    (:func:`arrow_page_batch`). The schema's metadata stays."""
    import pyarrow as pa

    for position, field in enumerate(schema):
        if _sent_as_text(field.type):
            schema = schema.set(position, pa.field(field.name, pa.string()))
    return schema


def arrow_page_batch(batch, schema):
    """*batch*, rows of a stored table, as the Arrow route sends them under
    *schema* (:func:`arrow_page_schema`): each period or interval as its
    text, as the JSON route sends it (:func:`normalize_dataframe_for_json`).
    *batch* itself when it has no such column."""
    import pyarrow as pa

    if not any(_sent_as_text(field.type) for field in batch.schema):
        return batch
    columns = [
        pa.array(text_of_each_value(column.to_pandas()), type=pa.string())
        if _sent_as_text(field.type) else column
        for column, field in zip(batch.columns, batch.schema)
    ]
    return pa.RecordBatch.from_arrays(columns, schema=schema)


def _dtype_name_for(arrow_type):
    if _sent_as_text(arrow_type):
        # period[M], interval[int64, right]: the dtype the column reads back
        # as, which the JSON route names.
        return str(arrow_type.to_pandas_dtype())
    name = str(arrow_type)
    if name in _ARROW_DTYPE_NAMES:
        return _ARROW_DTYPE_NAMES[name]
    if name.startswith("timestamp["):
        # timestamp[us] -> datetime64[us], timezone suffix dropped the same
        # way ``frame.dtypes`` drops it for a naive column.
        unit = name[len("timestamp["):].split(",")[0].rstrip("]")
        return f"datetime64[{unit}]"
    if name.startswith("date"):
        return "object"
    if name.startswith("duration["):
        return f"timedelta64[{name[len('duration['):]}"
    return name


def arrow_frame_schema(table):
    """``{column: dtype}`` for an Arrow table, matching the JSON path's schema.

    The same mapping ``_frame_schema`` produces from a live DataFrame, which
    is what the JSON envelope sends as ``schema`` and what ``vegaBehavior``
    reads to choose a starter spec. Built without materialising anything, so
    the Arrow route keeps the property that makes it worth having.

    Two sources, because the two writers differ: a GeoDataFrame reaches
    parquet through pandas ``to_parquet`` and carries ``b'pandas'`` metadata,
    which is authoritative; a DataFrame is written by DuckDB's ``COPY TO
    PARQUET``, so its dtypes are derived from the Arrow types instead, its
    index levels' among them. Its ``b'pandas'`` key names its index levels
    and its column labels alone, and gives them no dtype
    (``codec._as_stored``).
    """
    # A pyarrow Schema or anything carrying one (a Table): the streamed route
    # has only the parquet file's schema, and reads no rows to answer this.
    schema = getattr(table, "schema", table)
    named = {}
    metadata = schema.metadata or {}
    raw = metadata.get(b"pandas") if b"geo" in metadata else None
    if raw:
        try:
            named = {
                column["name"]: column.get("numpy_type")
                for column in (json.loads(raw).get("columns") or [])
                if column.get("name") and column.get("numpy_type")
            }
        except (ValueError, AttributeError):
            named = {}
    if not named:
        named = {
            name: _dtype_name_for(schema.field(name).type)
            for name in schema.names
        }
    # Whichever source it came from, every geometry column needs the same
    # correction: GeoParquet stores them as WKB, so pandas metadata calls them
    # ``object`` and the Arrow type is binary, while the JSON path reports
    # geopandas' own ``geometry`` dtype. Say what the column means.
    #
    # All of them, not just the active one: a frame can carry a second
    # geometry column (``gdf["bbox"] = gdf.geometry.envelope``), and it is a
    # geometry in both paths.
    for column in _geoparquet_geometry_columns(schema):
        if column in named:
            named[column] = "geometry"
    return named


def _geoparquet_geometry_columns(table):
    """Every geometry column named by GeoParquet metadata, active or not."""
    schema = getattr(table, "schema", table)
    raw = (schema.metadata or {}).get(b"geo")
    if not raw:
        return ()
    try:
        metadata = json.loads(raw)
    except (ValueError, AttributeError):
        return ()
    columns = metadata.get("columns")
    if isinstance(columns, dict) and columns:
        return tuple(columns)
    primary = metadata.get("primary_column")
    return (primary,) if primary else ()


def open_tabular_arrow_from_duckdb(art_id, session_id=None, *, allow_geometry=False):
    """Open a tabular artifact's stored parquet payload, reading no rows.

    Supports kind in ('dataframe', 'geodataframe'); for GeoDataFrames the
    geometry column is binary WKB (GeoParquet's standard encoding). The Arrow
    route streams from the returned file batch by batch, so a fetch holds one
    batch at a time rather than the whole table (#408).

    Returns:
        (parquet_file, kind, frame_metadata, encoded_object_columns, crs),
        *crs* the name the table's coordinate system was stored with
        (``codec.stored_crs_name``), None for a table that has none.

    Raises:
        KeyError: artifact does not exist or belongs to a different session.
        ValueError: artifact kind is not tabular, or the table has no
            columns, whose file holds only its row numbers
            (``codec.holds_only_row_numbers``): the caller maps it to 415,
            and the page reads the table from the JSON route instead.
    """
    import pyarrow.parquet as pq

    kind, _v_int, _v_float, v_str, v_json, blob = stored_row(art_id, session_id)
    if kind not in ('dataframe', 'geodataframe'):
        raise ValueError(
            f"Arrow IPC only supports tabular kinds; got {kind!r}"
        )
    if kind == 'geodataframe' and not allow_geometry:
        # Geometry rides as binary WKB here, where the JSON path sends
        # GeoJSON. A client that cannot decode WKB would render nothing
        # and say nothing, so it has to ask for it explicitly
        # (X-Curio-Accept-Geometry: wkb) and gets a 415 otherwise. The
        # check comes before the file is opened, so the refusal costs nothing.
        raise ValueError(
            "Arrow IPC serves geodataframe geometry as WKB; send "
            "X-Curio-Accept-Geometry: wkb to accept it"
        )
    # pre_buffer off: it reads a whole row group's column chunks ahead,
    # which is most of what a streamed fetch would otherwise hold.
    parquet_file = pq.ParquetFile(_parquet_source(v_str, blob), pre_buffer=False)
    if holds_only_row_numbers(parquet_file.schema_arrow):
        # A table with no columns: the stream would carry the row
        # numbers no reader shows, and the page takes a stream with no
        # columns for a broken one.
        parquet_file.close()
        raise ValueError("Arrow IPC sends no table with no columns")
    frame_metadata, encoded_object_columns = _parse_parquet_meta(v_json)
    return parquet_file, kind, frame_metadata, encoded_object_columns, stored_crs_name(v_json)


#: The first four bytes of a TIFF, little- and big-endian, then of a BigTIFF.
_TIFF_SIGNATURES = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")

#: How a GDAL virtual raster starts, such as the VRT Mosaic Rasters writes.
_VRT_START = b"<VRTDataset"


def load_saved_output(path, name, rows=None):
    """A dataflow's saved output *name*, read in place from *path*, the file
    its owner's store holds for it, which the backend resolved
    (``projects/storage.saved_output_file``) and the only caller may send.
    Nothing is copied. With *rows*, each table in it is its first *rows* rows
    alone, as :func:`load_from_duckdb` reads one.

    That is the normal state for a saved output read outside the session that
    produced it: the artifact row is session-tagged (see
    :func:`load_from_duckdb`) and may have been pruned entirely, while this
    file is what the dataflow saved.

    The name alone does not say what the bytes are - a computed dataset is
    named after the JSON, parquet or raster artifact it was installed from,
    and a table saved before that keeps its generated
    ``<ms>_<hex>_output.parquet`` name - so the content is sniffed: a frame
    with its ``.decode.json``,
    a raster (a GeoTIFF or a VRT, opened as the store opens a raster
    artifact: a rasterio dataset), a JSON value, or a bundle's
    ``bundle.json``, which reads as the tuple, list or dict its parts make,
    from the dataset's own folder (two levels up, :func:`_load_bundle`).

    Raises ``KeyError`` when the file is not there or cannot be read, so
    callers treat it exactly like a missing artifact, but for a dict or list
    output's compressed JSON that holds more than the limit or cannot be
    decompressed, which is refused in words (:func:`_held_json`).
    """
    missing = KeyError(f"No artifact with id {name}")
    try:
        path = Path(path).resolve()
    except (OSError, TypeError, ValueError):
        raise missing
    if not path.is_file():
        raise missing
    if path.name == "bundle.json":
        return _load_bundle(path, path.parent.parent, missing, rows)
    return _decode_output_file(path, name, missing, rows)


def _is_parquet(header, path) -> bool:
    """Whether a saved output's file is Parquet, by its first bytes or by
    its name."""
    return header[:4] == b"PAR1" or path.name.endswith(".parquet")


def _is_raster(header) -> bool:
    """Whether a saved output's file is a raster, by its first bytes: a
    GeoTIFF or a VRT."""
    return header[:4] in _TIFF_SIGNATURES or header.lstrip().startswith(_VRT_START)


def saved_output_kind(path) -> str:
    """The kind of store row the saved output's file at *path* reads as,
    told as :func:`_decode_output_file` tells it, by its first bytes, its
    name and a Parquet file's key, without reading its value: ``raster``,
    ``geodataframe`` for GeoParquet (:func:`parquet_is_geo`),
    ``dataframe`` for any other Parquet, ``list`` for any other file, which
    it reads as a list or dict output's JSON, plain or compressed, whatever
    its name; ``""`` for a file it cannot open."""
    path = Path(path)
    try:
        with open(path, "rb") as handle:
            header = handle.read(64)
    except OSError:
        return ""
    if _is_parquet(header, path):
        return "geodataframe" if parquet_is_geo(path) else "dataframe"
    if _is_raster(header):
        return "raster"
    return "list"


def _decode_output_file(path, name, missing, rows=None):
    """The value the output file at *path* holds, the output being called
    *name*; ``missing`` raised for bytes this cannot decode. A table is, with
    *rows*, its first *rows* rows alone. A dict or list output's JSON,
    compressed or plain, is read up to the limit, and one that holds more, or
    cannot be decompressed, is refused in words (:func:`_held_json`,
    :func:`json_past_the_limit`). A server whose isolation is on parses a
    node's JSON, whatever its file's name, only in a read's own process
    (``geo_open.require``)."""
    with open(path, "rb") as handle:
        header = handle.read(64)

    # Parquet, by magic or by name. ``load_dataset_parquet`` reads GeoParquet as
    # a GeoDataFrame and restores the ``.decode.json`` sidecar, so object columns
    # come back as objects rather than JSON strings.
    if _is_parquet(header, path):
        try:
            return load_dataset_parquet(path, rows=rows)
        except Exception:
            raise missing

    # A raster, by its first bytes: what load_from_duckdb returns for one.
    if _is_raster(header):
        from utk_curio.sandbox.reads import geo_open

        try:
            return geo_open.raster(str(path))
        except Exception:
            raise missing

    # A node's JSON, whatever its file's name, as saved_output_kind tells
    # it: a server whose isolation is on parses it only in a read's own
    # process.
    from utk_curio.sandbox.reads import geo_open

    geo_open.require("json")

    # dict/list artifacts are stored zlib-compressed (see ArtifactKeep.json_file);
    # an installed copy of one keeps those bytes. They are read up to the
    # limit, and refused in words when they hold more or cannot be
    # decompressed (_held_json); plain JSON is read up to the same limit.
    if path.name.endswith(".json.zlib") or header[:1] == b"\x78":
        try:
            return json.loads(_held_json(path).decode("utf-8"))
        except ValueError:
            raise missing
    try:
        with open(path, "rb") as handle:
            held = handle.read(MAX_JSON_BYTES + 1)
    except OSError:
        raise missing
    if len(held) > MAX_JSON_BYTES:
        raise json_past_the_limit()
    try:
        value = json.loads(held.decode("utf-8"))
    except Exception:
        raise missing
    if _is_bundle_description(value, name):
        # A bundle's bundle.json describes the output and is never its value.
        raise missing
    return value


def _is_bundle_description(value, name) -> bool:
    """Whether *value* is the ``bundle.json`` of the bundle installed for the
    output *name* (``datasets/install/bundle.py`` names the output as its
    ``parentArtifactId``) rather than a value the output holds."""
    return (
        isinstance(value, dict)
        and value.get("parentArtifactId") == name
        and isinstance(value.get("parts"), list)
    )


def _is_install_placeholder(value, part) -> bool:
    """Whether *value* is what the bundle install writes for a part whose
    value it could not find (its artifact id and kind) rather than the value."""
    art_id = part.get("artifactId")
    return (
        bool(art_id)
        and isinstance(value, dict)
        and value.get("artifactId") == art_id
        and set(value) <= {"artifactId", "kind", "note"}
    )


def _load_bundle(bundle, data_dir, missing, rows=None):
    """The value a bundle holds, as the store gives it, read from a saved
    output's own dataset folder, *data_dir* being the folder it must lie in.
    Its parts go in the container its
    ``bundle.json`` records (``catalog_helpers.bundle_container``), a tuple,
    a list, or a dict with its keys in their order, and a tuple when it
    records none.

    Each part is read as ``curio_load_data`` reads one
    (``catalog_helpers.read_bundle_part``): a frame with its ``.decode.json``,
    a GeoTIFF with rasterio, a JSON value or a scalar as it was returned. With
    *rows*, a table, whose file is Parquet, is its first *rows* rows alone.
    Only the files ``listed_bundle_parts`` gives are read, the regular files
    inside the bundle's own folder: this read has no session check, so a part
    named anywhere else is not followed. A part that is not there, cannot be
    read, or is the install's placeholder for a value it could not find makes
    the whole output missing, never a shorter one, and so does a container
    that a bundle cannot be. A server whose isolation is on reads a bundle in
    a process of its own (``reads/geo_open.py``).
    """
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.catalog_helpers import (
        bundle_container,
        listed_bundle_parts,
        read_bundle_part,
    )
    from utk_curio.sandbox.util.rasters import close_datasets

    geo_open.require("bundle")
    try:
        bundle = bundle.resolve()
        bundle.relative_to(data_dir)
        spec = json.loads(bundle.read_text(encoding="utf-8"))
        named = spec["parts"]
    except (OSError, ValueError, KeyError, TypeError):
        raise missing
    listed = listed_bundle_parts(bundle)
    if not isinstance(named, list) or not named or len(listed) != len(named):
        raise missing
    values = []
    try:
        listed.sort(key=lambda item: item[0].get("index", 0))
        rebuild = bundle_container(spec, [part for part, _file in listed])
        for part, file in listed:
            values.append(
                load_dataset_parquet(file, rows=rows) if rows is not None and file.suffix == ".parquet"
                else read_bundle_part(str(file), part)
            )
            if _is_install_placeholder(values[-1], part):
                raise missing
        return rebuild(values)
    except Exception:
        close_datasets(values)
        raise missing


#: The most outputs one request names (``shape_saved_paths``): each input of a
#: kept run is named, so a run of more is a run that cannot read them all.
MAX_SAVED_PATHS = 1000


def shape_saved_paths(raw):
    """``{name: {"session", "path", "dataType"}}`` from a request: the
    inputs of the run's dataflow that the backend resolved for it
    (``execution/node_exec``). An output the dataflow's runs kept names the
    kept session that made it (``session``), which the run's own session
    cannot read (``common/kept_sessions.py``), and a saved output the file its
    owner's store holds (``path``); one that is both names both. Anything
    else is dropped, a session that is not a kept one among them."""
    if not isinstance(raw, dict):
        return {}
    shaped = {}
    for name, saved in list(raw.items())[:MAX_SAVED_PATHS]:
        if not (isinstance(name, str) and name and isinstance(saved, dict)):
            continue
        data_type = saved.get("dataType")
        data_type = data_type if isinstance(data_type, str) else ""
        found = {}
        if is_kept_session(saved.get("session")):
            found["session"] = saved["session"]
        if isinstance(saved.get("path"), str) and saved["path"]:
            found["path"] = saved["path"]
        if found:
            shaped[name] = {**found, "dataType": data_type}
    return shaped


def load_artifact(art_id, session_id=None, saved_paths=None, rows=None):
    """An artifact by id: under the session of the read first, then, for an
    output the runs of the run's dataflow kept, under the kept session that
    made it, and last, for a saved output, from the file its owner's store
    holds (*saved_paths*, see :func:`shape_saved_paths`), which does not say
    all that the row does, such as the name of a coordinate system. With
    *rows*, as a preview asks for it, each table in it, wherever it is read
    from, is its first *rows* rows alone (:func:`load_from_duckdb`).

    The one rule every reader of a saved output follows, ``/get`` and node
    inputs alike (#407, #408). The store is session-tagged, so after a reopen
    under a new sign-in it cannot serve an output the canvas is showing as done
    - nor when the row was pruned or the database is momentarily locked. The
    saved output's own file can (:func:`load_saved_output`), read in place.
    When neither has it, the store's error is the one raised: for a missing
    artifact that is the familiar "No artifact with id", and for a locked
    database it keeps the real diagnostic. A saved output refused in words,
    one whose compressed JSON holds more than the limit or cannot be
    decompressed (:func:`_held_json`), is refused with them.
    """
    try:
        return load_from_duckdb(art_id, session_id=session_id, rows=rows)
    except Exception as store_error:
        saved = (saved_paths or {}).get(art_id) or {}
        if saved.get("session"):
            try:
                return load_from_duckdb(art_id, session_id=saved["session"], rows=rows)
            except Exception as unread:
                if not saved.get("path") and not isinstance(unread, KeyError):
                    raise
        if saved.get("path"):
            with contextlib.suppress(KeyError):
                return load_saved_output(saved["path"], art_id, rows=rows)
        raise store_error


#: The kinds of store row that hold other rows, whose ids ``value_json`` lists.
_HOLDING_KINDS = ("outputs", "list_of_ids", "dict_of_ids")


#: The kind of read ``reads/geo_open.py`` names for each kind of store row
#: whose value it reads: what :func:`artifact_read_in_a_child` asks of it.
_ROW_READS = {"raster": "raster", "geodataframe": "geoframe", "list": "json", "dict": "json"}


def artifact_read_in_a_child(art_id, session_id=None, saved_paths=None) -> bool:
    """Whether :func:`load_artifact` of *art_id*, with the same *session_id*
    and *saved_paths*, reads what this server reads only in a process of its
    own (``geo_open.in_a_child_only``): a raster, a bundle, a geo table or
    the JSON of a node's list or dict.
    Told where :func:`load_artifact` finds the output, from the store's rows,
    a saved output's first bytes and a Parquet file's key alone, with no
    value read: a row of such a kind (:data:`_ROW_READS`), or one that a
    tuple, list or dict of outputs holds, at any depth
    (:func:`load_from_duckdb`); else the rows of an output the dataflow's runs
    kept, under the tag the kept run gave them; else a saved output whose file
    is a bundle's ``bundle.json`` or holds such a kind
    (:func:`saved_output_kind`). An output neither has holds none: reading
    it fails as it always does."""
    from utk_curio.sandbox.reads import geo_open

    if not isinstance(art_id, str):
        return False
    kinds = frozenset(row for row, read in _ROW_READS.items() if geo_open.in_a_child_only(read))
    saved = (saved_paths or {}).get(art_id) or {}
    for session in (session_id, *([saved["session"]] if saved.get("session") else [])):
        with contextlib.suppress(Exception):  # any failure of the store's read, as load_artifact takes it
            return _rows_read_in_a_child(art_id, session, kinds)
    if not saved.get("path"):
        return False
    try:
        path = Path(saved["path"]).resolve()
    except (OSError, TypeError, ValueError):
        return False
    if not path.is_file():
        return False
    if path.name == "bundle.json":
        return geo_open.in_a_child_only("bundle")
    return saved_output_kind(path) in kinds


def _rows_read_in_a_child(art_id, session_id, kinds) -> bool:
    """Whether the store's row *art_id*, read under *session_id* as
    :func:`load_from_duckdb` reads it, is of one of *kinds* or holds one,
    at any depth, read from its kind and the ids it holds alone. Raises
    ``KeyError`` for a row that is not there, or that the session may not
    read."""
    kind, *_values, held, _blob = stored_row(art_id, session_id)
    if kind in kinds:
        return True
    return kind in _HOLDING_KINDS and any(
        _rows_read_in_a_child(part, session_id, kinds) for part in _parts_of(held)
    )


def stored_table_levels(art_id, session_id=None, saved_paths=None):
    """``(levels, resettable)`` of the plain table *art_id* as its file
    stores them (``codec.stored_index_levels``), read from the file's
    ``pandas`` key alone, the file found as :func:`load_artifact` finds the
    table: the store's, else the one of the kept session that made the
    output, else a saved output's own file (*saved_paths*). The Arrow
    route opens the store's file so (:func:`open_tabular_arrow_from_duckdb`).
    None when neither holds the file of a plain table with columns: the
    JSON route then judges the table it read (``codec.index_levels``)."""
    import pyarrow.parquet as pq

    def from_store(session):
        parquet_file = open_tabular_arrow_from_duckdb(art_id, session_id=session)[0]
        try:
            return stored_index_levels(parquet_file.schema_arrow)
        finally:
            parquet_file.close()

    saved = (saved_paths or {}).get(art_id) or {}
    for session in (session_id, *([saved["session"]] if saved.get("session") else [])):
        try:
            return from_store(session)
        except ValueError:
            # The store's row holds another kind, or a table with no columns.
            return None
        except Exception:  # noqa: BLE001 - no row this session may read, or no readable store
            continue  # as load_artifact does, the next place it may be in
    try:
        return stored_index_levels(pq.read_schema(saved["path"]))
    except Exception:  # noqa: BLE001 - no table's file there either
        return None


#: The kinds whose ``value_str`` names the file this store wrote the value to,
#: under ``artifacts/``. Any other kind keeps its value in the row, or, for a
#: raster, names a file: the node's own code's, which is never deleted here, or
#: the store's own (:func:`_kept_raster_file`).
_STORED_FILE_KINDS = ("dataframe", "geodataframe", "list", "dict")


def _stored_file(kind, value_str):
    """The file an artifact row's value lives in, or None when the row holds it."""
    if kind not in _STORED_FILE_KINDS or not isinstance(value_str, str):
        return None
    if not value_str.startswith("artifacts/"):
        return None
    try:
        return _resolve_stored_artifact_path(value_str)
    except PermissionError:
        return None


def _kept_raster_file(art_id, value_str):
    """The file the store keeps the raster *art_id* in, whose row names
    *value_str*: the one an isolated run's raster is moved into, named after
    its artifact (``staging.persist_output``). None for a row that names
    another file."""
    path = _file_under((_shared_data_dir() / "artifacts").resolve(), value_str)
    return path if path is not None and path.stem == str(art_id) else None


def _session_rows(con, session_ids):
    placeholders = ",".join("?" for _ in session_ids)
    return con.execute(
        "SELECT id, session_id, kind, value_str, octet_length(blob), "
        "strlen(CAST(value_json AS VARCHAR)) "
        f"FROM artifacts WHERE session_id IN ({placeholders})",
        list(session_ids),
    ).fetchall()


def describe_session_artifacts(session_ids) -> dict:
    """``{session id: {"bytes", "ids"}}``: the artifacts each session made, by
    id, and how many bytes they hold, the files they were written to, the file
    the store keeps a raster in among them, the files their runs wrote
    (``output_files``) and the values their rows keep; those of an account's
    result as its folder tells them (``results.describe``)."""
    from utk_curio.sandbox.util.output_files import folder_bytes

    session_ids = list(session_ids)
    described = {
        session_id: {"bytes": 0, "ids": []} if account_of(session_id) is None else results.describe(session_id)
        for session_id in session_ids
    }
    if not session_ids:
        return described
    init_db()
    con = get_connection()
    try:
        rows = _session_rows(con, session_ids)
    finally:
        con.close()
    for art_id, session_id, kind, value_str, blob_bytes, json_bytes in rows:
        size = (blob_bytes or 0) + (json_bytes or 0) + folder_bytes(str(art_id))
        path = _kept_raster_file(art_id, value_str) if kind == "raster" else _stored_file(kind, value_str)
        if path is not None:
            with contextlib.suppress(OSError):
                size += path.stat().st_size
        elif isinstance(value_str, str):
            size += len(value_str.encode("utf-8"))
        entry = described.setdefault(session_id, {"bytes": 0, "ids": []})
        entry["bytes"] += size
        entry["ids"].append(art_id)
    return described


def _rows_naming_run_files(con) -> list:
    """``(kind, value_str)`` of the rows that name a file in a run's folder."""
    from utk_curio.sandbox.util.output_files import outputs_root

    return con.execute(
        "SELECT kind, value_str FROM artifacts WHERE kind IN ('raster', 'str') AND starts_with(value_str, ?)",
        [str(outputs_root()) + os.sep],
    ).fetchall()


def _rasters_still_named(con, files) -> set:
    """Those of *files*, by the name a raster's row gave each, that a raster's
    row names now: a run in this process that handed a raster on kept the name
    it was opened by, before an output had one of its own
    (:meth:`ArtifactKeep.handed_on`)."""
    if not files:
        return set()
    placeholders = ",".join("?" for _ in files)
    return {name for (name,) in con.execute(
        f"SELECT value_str FROM artifacts WHERE kind = 'raster' AND value_str IN ({placeholders})", files,
    ).fetchall()}


def forget_session_artifacts(session_ids) -> int:
    """Delete every artifact the sessions made: its row, the file the store
    wrote its value to or keeps its raster in, and the folder of the files its
    run wrote, unless a remaining row names that raster or a file there; an
    account's result with its folder (``results.forget``). A raster's map
    tiles go with its file (``app/map_tiles.py``). Returns how many outputs
    went."""
    from utk_curio.sandbox.util.output_files import folders_named_by, forget_run_output

    session_ids = list(session_ids)
    if not session_ids:
        return 0
    forgotten = sum(results.forget(session) for session in session_ids if account_of(session) is not None)
    init_db()
    con = get_connection()
    try:
        rows = _session_rows(con, session_ids)
        placeholders = ",".join("?" for _ in session_ids)
        con.execute(f"DELETE FROM artifacts WHERE session_id IN ({placeholders})", session_ids)
        named = folders_named_by(_rows_naming_run_files(con))
        rasters = _rasters_still_named(con, [row[3] for row in rows if row[2] == "raster"])
    finally:
        con.close()
    for art_id, _session_id, kind, value_str, _blob, _json in rows:
        if kind == "raster":
            path = None if value_str in rasters else _kept_raster_file(art_id, value_str)
        else:
            path = _stored_file(kind, value_str)
        if path is not None:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
        if str(art_id) not in named:
            forget_run_output(str(art_id))
    return forgotten + len(rows)


#: An artifact id: the millisecond it was made, then a random part (``_make_id``).
_ARTIFACT_ID_MS = re.compile(r"(\d{13})_[0-9a-f]{8}")
#: The kinds whose row lists the artifacts it holds (``save_to_duckdb``).
_CONTAINER_KINDS = ("outputs", "list_of_ids", "dict_of_ids")
#: A file at the top of the shared data directory that nothing reads there,
#: which lives as the store's own files do, until its time is past the
#: sweep's cutoff: a table :func:`save_dataset_parquet` writes,
#: ``<ms>_<hex>_output.parquet``, a sidecar beside it (``.decode.json``,
#: ``.meta.json``), and a copy of a saved output named after its artifact. No
#: run writes one, node code is not given that function, and every reader of
#: a saved output reads the Data Catalog's file.
_UNREAD_TOP_FILE = re.compile(r"\d{13}_[0-9a-f]{8}(?:_output\.parquet)?(?:\.[A-Za-z0-9.]+)?")
#: What :func:`save_dataset_parquet` names a table it writes at the top of
#: the shared data directory: the millisecond it was made, a random part,
#: then ``_output.parquet``. DuckDB spills beside it in a folder of that
#: name and ``codec.SPILL_SUFFIX``.
_DATASET_FILE = re.compile(r"\d{13}_[0-9a-f]{8}_output\.parquet")
#: Where a load put the parts of a saved bundle it copied.
_LEFTOVER_BUNDLES = "bundles"
#: How many rows one ``DELETE`` names.
_DELETE_BATCH = 500
#: How much longer than the rest a kept run's rows are left to their entries,
#: which take the rows with them as they go; a row whose entry was never
#: written, or whose forget failed, goes this much later.
_KEPT_MARGIN_MS = 24 * 3600 * 1000


def _made_before(art_id, cutoff_ms) -> bool:
    match = _ARTIFACT_ID_MS.fullmatch(str(art_id))
    return match is not None and int(match.group(1)) < cutoff_ms


def _parts_of(value_json) -> list:
    """The artifact ids a container row holds."""
    try:
        parts = json.loads(value_json) if isinstance(value_json, str) else value_json
    except (TypeError, ValueError):
        return []
    if isinstance(parts, dict):
        parts = list(parts.values())
    return [str(part) for part in parts or [] if part] if isinstance(parts, list) else []


def _file_under(folder: Path, value_str):
    """The file *value_str* names, when it is inside *folder*; else None."""
    if not isinstance(value_str, str) or not value_str:
        return None
    try:
        path = Path(value_str)
        path = (path if path.is_absolute() else _shared_data_dir() / path).resolve()
        path.relative_to(folder)
    except (OSError, ValueError):
        return None
    return path


def _older_than(path: Path, cutoff_ms) -> bool:
    """Whether *path* was last written, and last moved or linked, before
    *cutoff_ms*. A file's own time can be set by whoever wrote it; the change
    of its entry, which a move into the store makes, cannot."""
    try:
        status = path.lstat()
    except OSError:
        return False
    return max(status.st_mtime, status.st_ctime) * 1000 < cutoff_ms


def forget_made_before(cutoff_ms, keep=()) -> int:
    """Delete what the store holds that was made before *cutoff_ms*. A kept
    run's artifacts (``common/kept_sessions.py``) go with their entries, so
    they are left a day longer (:data:`_KEPT_MARGIN_MS`), and then go too, but
    those of the sessions *keep*, whose entries outlive that. Returns how many
    outputs went.

    - An artifact goes with its row: by the time in its id, and a part of a
      tuple, list or dict output by its whole output's, so a bundle goes whole.
      A part belongs to one output: every writer of such a row stores its
      parts anew (``save_to_duckdb``, ``staging.persist_output``).
    - Only what is under ``artifacts/`` is removed: the files the store wrote
      the values to, a raster's own file when it is there, and any file there
      that nothing has used since the cutoff. A file a remaining row names
      stays, and a file the Data Catalog linked keeps its other name.
    - So is a folder DuckDB spilled in there beside a table it wrote
      (``<file>.spill``, ``codec.spill_folder_beside``), or beside a table
      :func:`save_dataset_parquet` wrote at the top of the shared data
      directory (:data:`_DATASET_FILE`), which a process stopped as DuckDB
      wrote leaves, whatever its age, at a sweep no other thread holds the
      store's connection at (``db.held_by_another_thread``).
      A keep of an output (:class:`ArtifactKeep`) holds it while it lasts,
      and :func:`save_dataset_parquet` while DuckDB may spill, so none of
      those folders is then in use, and a later
      write spills in a folder named after its own table
      (``test_store_sweep.py``).
    - The folder of the files a run wrote (``output_files``) goes with the
      run's row, or past the cutoff when no row was stored for it, unless a
      remaining row names a file in it.
    - So do the files at the top of the shared data directory that nothing
      reads there (:data:`_UNREAD_TOP_FILE`, :data:`_LEFTOVER_BUNDLES`), a
      table :func:`save_dataset_parquet` writes among them, once their time
      is past the cutoff.
    - A result in an account's folder goes whole, by its folder's own time and
      as late as a kept run's rows (``results.forget_older``).
    """
    init_db()
    con = get_connection()
    artifacts = (_shared_data_dir() / "artifacts").resolve()
    try:
        rows = con.execute(
            "SELECT id, session_id, kind, value_str, value_json FROM artifacts"
        ).fetchall()
        holder = {}
        for art_id, _session, kind, _value_str, value_json in rows:
            if kind in _CONTAINER_KINDS:
                for part in _parts_of(value_json):
                    holder.setdefault(part, str(art_id))
        sessions = {str(art_id): session for art_id, session, *_rest in rows}

        def whole(art_id):
            seen = set()
            while art_id in holder and art_id not in seen:
                seen.add(art_id)
                art_id = holder[art_id]
            return art_id

        going, staying = set(), set(keep)
        for art_id, *_rest in rows:
            art_id = str(art_id)
            top = whole(art_id)
            made_in = {sessions.get(top), sessions.get(art_id)}
            kept = any(is_kept_session(session) for session in made_in)
            if not made_in & staying and _made_before(top, cutoff_ms - _KEPT_MARGIN_MS if kept else cutoff_ms):
                going.add(art_id)
        ordered = sorted(going)
        for start in range(0, len(ordered), _DELETE_BATCH):
            batch = ordered[start:start + _DELETE_BATCH]
            con.execute(
                f"DELETE FROM artifacts WHERE id IN ({','.join('?' for _ in batch)})", batch,
            )
    finally:
        con.close()

    def row_file(kind, value_str):
        if kind in _STORED_FILE_KINDS:
            return _stored_file(kind, value_str)
        return _file_under(artifacts, value_str) if kind == "raster" else None

    # Two passes: a raster an in-process run rebuilt is one file, named by
    # every row that returned it, so a row that goes removes its file only
    # when no remaining row, a kept run's among them, names it too.
    staying_ids, staying_files = set(), set()
    for art_id, _session, kind, value_str, _value_json in rows:
        if str(art_id) not in going:
            staying_ids.add(str(art_id))
            path = row_file(kind, value_str)
            if path is not None:
                staying_files.add(path)
    for art_id, _session, kind, value_str, _value_json in rows:
        path = row_file(kind, value_str) if str(art_id) in going else None
        if path is not None and path not in staying_files:
            with contextlib.suppress(OSError):
                path.unlink()
    spilled = []
    if artifacts.is_dir():
        for path in artifacts.iterdir():
            if path.name.endswith(SPILL_SUFFIX) and path.is_dir() and not path.is_symlink():
                spilled.append(path)
                continue
            if not path.is_file() or path.name.split(".")[0] in staying_ids:
                continue
            if path.resolve() not in staying_files and _older_than(path, cutoff_ms):
                with contextlib.suppress(OSError):
                    path.unlink()
    shared = _shared_data_dir()
    for path in shared.iterdir() if shared.is_dir() else ():
        name = path.name
        if name.endswith(SPILL_SUFFIX) and _DATASET_FILE.fullmatch(name[:-len(SPILL_SUFFIX)]):
            if path.is_dir() and not path.is_symlink():
                spilled.append(path)
    # A folder DuckDB spilled in beside a table it wrote here, or at the top
    # of the shared data directory, which a process stopped as DuckDB wrote
    # leaves. Such a write holds the store's connection while DuckDB may
    # spill (ArtifactKeep, save_dataset_parquet): while no other thread
    # holds it, none of these folders is in use, and a later write spills in
    # a folder named after its own table.
    if spilled and not held_by_another_thread():
        for folder in spilled:
            shutil.rmtree(folder, ignore_errors=True)

    # The folder of the files a run wrote (``output_files``) goes with its
    # row, and one no row was stored for goes once its time is past the
    # cutoff. A folder a remaining row names a file in stays.
    from utk_curio.sandbox.util import output_files

    every_id = {str(art_id) for art_id, *_rest in rows}
    named = staying_ids | output_files.folders_named_by(
        (kind, value_str) for art_id, _session, kind, value_str, _value_json in rows
        if str(art_id) not in going
    )
    runs = output_files.outputs_root()
    if runs.is_dir() and not runs.is_symlink():
        for folder in runs.iterdir():
            if not output_files.is_artifact_id(folder.name) or folder.name in named:
                continue
            if folder.is_symlink() or not folder.is_dir():
                continue
            if folder.name in going or (folder.name not in every_id and _older_than(folder, cutoff_ms)):
                shutil.rmtree(folder, ignore_errors=True)

    for path in shared.iterdir() if shared.is_dir() else ():
        if path.is_file() and _UNREAD_TOP_FILE.fullmatch(path.name) and _older_than(path, cutoff_ms):
            with contextlib.suppress(OSError):
                path.unlink()
    bundles = shared / _LEFTOVER_BUNDLES
    if bundles.is_dir() and not bundles.is_symlink():
        for folder in bundles.iterdir():
            if folder.is_dir() and not folder.is_symlink() and _older_than(folder, cutoff_ms):
                shutil.rmtree(folder, ignore_errors=True)
        with contextlib.suppress(OSError):
            bundles.rmdir()
    return len(going) + results.forget_older(cutoff_ms - _KEPT_MARGIN_MS, keep)


def save_dataset_parquet(output, kind):
    """Save a DataFrame or GeoDataFrame as a named Parquet file in the shared data
    directory (top-level, not inside ``artifacts/``).

    No run calls it, and node code is not given it: a saved output is its
    artifact's own file, which the Data Catalog links with the decode the
    artifact's row keeps (``backend/app/datasets/install/bundle.install_node_output``).
    Nothing reads a file it writes there, and the store's sweep removes the
    table and its sidecar once their time is past the cutoff, as it does the
    store's own files (:func:`forget_made_before`, :data:`_UNREAD_TOP_FILE`).

    A table it could not write now, out of room or for an input or output
    error, is not saved and is said in the words of a node's output not
    written now (``codec.TableNotWritten``), whether DuckDB writes it or,
    for a geo table, Arrow. A save that fails, for that or another error,
    keeps nothing: what it wrote of the table and of its sidecar goes as it
    fails. DuckDB spills beside the file, in
    ``<file>.spill``, and the write holds the store's connection while it
    may, as :func:`save_to_duckdb`'s does: the store's sweep leaves that
    folder while the write goes on, and removes one a process stopped as
    DuckDB wrote left (:func:`forget_made_before`).

    Args:
        output: the raw Python object (DataFrame or GeoDataFrame).
        kind:   the Curio kind string ('dataframe' or 'geodataframe').

    Returns:
        str: The bare filename (e.g. ``1718123456789_ab12cd34_output.parquet``), or
             ``None`` if saving failed or the kind is not tabular.
    """
    if kind not in ('dataframe', 'geodataframe'):
        return None

    data_dir = _shared_data_dir()
    timestamp = str(int(time.time() * 1000))
    rand = hashlib.sha256(os.urandom(8)).digest()[:4].hex()
    filename = f"{timestamp}_{rand}_output.parquet"
    full_path = data_dir / filename
    sidecar = data_dir / (filename + PARQUET_DECODE_SIDECAR_SUFFIX)

    try:
        if is_geospatial_frame(output):
            # GeoParquet preserves CRS and geometry column automatically.
            prepared, encoded_object_columns = _prepare_frame_for_parquet(
                output, geometry_col=active_geometry_name(output)
            )
            _write_geo_parquet(prepared, full_path)
            meta_json = _serialize_parquet_meta(
                frame_metadata=kept_geo_table_metadata(output),
                encoded_object_columns=encoded_object_columns,
                crs=frame_crs_name(output),
            )
        else:
            prepared, encoded_object_columns = _prepare_frame_for_parquet(output)
            # DuckDB spills beside the file, in a folder named after it. The
            # write holds the store's connection while DuckDB may spill there,
            # so the store's sweep leaves that folder (forget_made_before).
            with connection_in_use():
                _write_dataframe_parquet(prepared, full_path, spill_folder=spill_folder_beside(full_path))
            meta_json = _serialize_parquet_meta(
                encoded_object_columns=encoded_object_columns,
            )
        # Object columns (dict/list cells) are JSON-encoded for parquet; the artifacts
        # path stashes the decode list in DuckDB, but a named dataset file has no such
        # row, so persist it in a ``<file>.decode.json`` sidecar instead. Without it the
        # columns reload as JSON strings instead of the original objects. (Distinct
        # from file_meta's ``.meta.json`` counts sidecar so neither clobbers the other.)
        if meta_json:
            sidecar.write_text(meta_json, encoding="utf-8")
        return filename
    except Exception as exc:
        # A failed save keeps nothing: what it wrote of the table, or of its
        # sidecar, before it failed goes now, not at the store's sweep.
        for written in (full_path, sidecar):
            with contextlib.suppress(OSError):
                written.unlink()
        print(f"[save_dataset_parquet] Could not save dataset file: {exc}", file=sys.stderr)
        return None

