"""Shared tabular preview helpers for sandbox /get-preview and dataset catalog."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd

from utk_curio.sandbox.util.parsers import parseOutput
from utk_curio.common import json_text

logger = logging.getLogger(__name__)


_GEOJSON_GEOMETRY_TYPES = frozenset(
    {
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
    }
)


def _as_wkt(value: Any) -> Any:
    """Render a GeoJSON geometry dict as WKT, leaving everything else alone.

    A *secondary* geometry column (a ``centroid``, an ``envelope``) travels
    inside a feature's ``properties`` as a GeoJSON dict, so a preview table
    would otherwise show ``{'type': 'Point', 'coordinates': [0.67, 0.33]}`` in
    the cell. The parquet preview path already renders geometry columns as WKT
    (``load_parquet_frame``); this keeps the two agreeing, so the Data Catalog
    browser and the Data Pool table cannot drift apart.
    """
    if not isinstance(value, dict):
        return value
    if value.get("type") not in _GEOJSON_GEOMETRY_TYPES:
        return value
    if "coordinates" not in value and "geometries" not in value:
        return value
    try:
        from shapely.geometry import shape

        return shape(value).wkt
    except Exception:  # noqa: BLE001 - a preview must never be the thing that fails
        return value


def rows_from_parse_output(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert a ``parseOutput`` payload into row records for table UIs."""
    data_type = parsed.get("dataType")
    data = parsed.get("data")
    if data_type == "dataframe" and isinstance(data, dict) and data:
        columns = list(data.keys())
        first = data[columns[0]]
        if isinstance(first, dict):
            indices = list(first.keys())
        elif isinstance(first, list):
            indices = range(len(first))
        else:
            return []
        rows: list[dict[str, Any]] = []
        for index in indices:
            row: dict[str, Any] = {}
            for column in columns:
                column_data = data[column]
                if isinstance(column_data, dict):
                    row[column] = column_data.get(index)
                elif isinstance(column_data, list):
                    row[column] = column_data[index] if index < len(column_data) else None
                else:
                    row[column] = None
            rows.append(row)
        return rows

    if data_type == "geodataframe" and isinstance(data, dict):
        features = data.get("features") or []
        return [
            {
                key: _as_wkt(value)
                for key, value in (feature.get("properties") or {}).items()
            }
            for feature in features
        ]

    return []


def _layer_is_nonempty(layer: dict[str, Any]) -> bool:
    """Mirror the Data Pool's empty-tab drop (``useTableData`` ``tabd.filter``)."""
    if layer.get("dataType") == "geodataframe":
        features = (layer.get("data") or {}).get("features")
        return isinstance(features, list) and len(features) > 0
    if layer.get("dataType") == "dataframe":
        data = layer.get("data") or {}
        columns = list(data.keys()) if isinstance(data, dict) else []
        return bool(columns) and bool(data.get(columns[0]))
    return True


def normalize_pool_layers(payload: Any) -> list[dict[str, Any]] | None:
    """Normalize an autk-grammar pool output into per-layer table wrappers.

    Mirrors the Data Pool's ``useTableData`` normalization so the catalog
    preview shows the same per-layer tables the pool does. autk-grammar emits two
    shapes, both stored as a ``dict``/``list`` artifact (and zlib-compressed):

    - compute / data+compute (``layersToPoolWrapper``):
      ``{dataType: 'outputs', data: [{dataType: 'geodataframe', data: FC,
      layerName, layerType}, ...]}`` (or a single ``geodataframe`` wrapper).
    - data-only (``compileDataSpecToAutkDbJs``): a plain layer array
      ``[{name, type, geojson}, ...]``.

    Returns a list of ``{label, layerType, dataType, data}`` wrappers (each ready
    for :func:`rows_from_parse_output`), with empty layers dropped to match the
    pool. Returns ``None`` when ``payload`` is not a recognizable pool shape, so
    the caller falls back to a plain-JSON preview.
    """
    known = {"geodataframe", "dataframe"}

    def peel(rec: Any) -> Any:
        # parseOutput recursively wraps non-tabular values as {dataType, data};
        # peel those envelopes until a layer record or known wrapper surfaces.
        while (
            isinstance(rec, dict)
            and isinstance(rec.get("dataType"), str)
            and rec["dataType"] not in known
            and "data" in rec
        ):
            rec = rec["data"]
        return rec

    if (
        isinstance(payload, dict)
        and payload.get("dataType") == "outputs"
        and isinstance(payload.get("data"), list)
    ):
        items = payload["data"]
    elif isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and payload.get("dataType") in known:
        items = [payload]
    else:
        return None

    layers: list[dict[str, Any]] = []
    for item in items:
        if item is None:
            continue
        rec = peel(item)
        if not isinstance(rec, dict):
            continue
        geojson = rec.get("geojson")
        if isinstance(geojson, dict) and geojson.get("type") == "FeatureCollection":
            # data-only autk shape: {name, type, geojson}
            layer = {
                "label": rec.get("name"),
                "layerType": rec.get("type"),
                "dataType": "geodataframe",
                "data": geojson,
            }
        elif rec.get("dataType") in known:
            # pool wrapper: {dataType, data, layerName, layerType}
            layer = {
                "label": rec.get("layerName"),
                "layerType": rec.get("layerType"),
                "dataType": rec["dataType"],
                "data": rec.get("data"),
            }
        else:
            continue
        if _layer_is_nonempty(layer):
            layers.append(layer)

    return layers or None


def json_page(
    value: Any, *, row_limit: int, offset: int, part_index: int | None = None,
) -> dict[str, Any]:
    """The page of *value*, a node's list or dict as JSON gives it, that the
    Data Catalog's preview shows: ``row_limit`` rows from ``offset``, with
    ``totalRows``, how many it holds. A list's items are its rows, each one
    that is no dict shown as ``{"value": item}``; a dict is one row, and any
    other value one row ``{"value": value}``.

    An autk-grammar pool output (:func:`normalize_pool_layers`) is instead
    ``{"layers": [...]}``, each layer's ``label`` and ``dataType``, and the
    page of those the preview shows, as :func:`rows_from_parse_output` reads
    its rows: one layer's at ``offset``; with several, each one's first page,
    or only the page at ``offset`` of the one ``part_index`` names."""
    layers = normalize_pool_layers(value)
    if layers:
        def page_of(layer: dict[str, Any], start: int) -> dict[str, Any]:
            rows = rows_from_parse_output({"dataType": layer.get("dataType"), "data": layer.get("data")})
            return {"rows": rows[start:start + row_limit] if start < len(rows) else [], "totalRows": len(rows)}

        def paged(index: int, layer: dict[str, Any]) -> dict[str, Any]:
            if len(layers) == 1 or index == part_index:
                return page_of(layer, offset)
            return page_of(layer, 0) if part_index is None else {}

        return {"layers": [
            {"label": layer.get("label"), "dataType": layer.get("dataType"), **paged(index, layer)}
            for index, layer in enumerate(layers)
        ]}
    rows = value if isinstance(value, list) else [value] if isinstance(value, dict) else [{"value": value}]
    page = rows[offset:offset + row_limit]
    return {"rows": [row if isinstance(row, dict) else {"value": row} for row in page], "totalRows": len(rows)}


def geojson_page(value: Any, *, row_limit: int, offset: int) -> dict[str, Any]:
    """The page of *value*, a GeoJSON file's FeatureCollection as JSON gives
    it, that the Data Catalog's preview shows: ``row_limit`` features from
    ``offset``, each a row of its properties and its geometry's type
    (``geometry``), with ``totalRows``, how many features it holds,
    ``geometryType``, the type of the page's first geometry that has one,
    and ``crs``, the name of the coordinate system the collection names, if
    any. A value that is no object holds no features."""
    features = value.get("features", []) if isinstance(value, dict) else []
    rows = []
    geometry_type = None
    for feature in features[offset:offset + row_limit]:
        props = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        geometry_type = geometry_type or geom.get("type")
        rows.append({**props, "geometry": geom.get("type")})
    # ``crs`` is optional and may be present but null in RFC 7946 GeoJSON.
    crs = ((value.get("crs") or {}).get("properties") or {}).get("name") if isinstance(value, dict) else None
    return {"rows": rows, "totalRows": len(features), "geometryType": geometry_type, "crs": crs}


def load_parquet_frame(path: Path) -> tuple[Any, int]:
    """Load a parquet file and return ``(frame, total_row_count)``.

    GeoParquet stores geometry as binary WKB. Reading it with plain pandas leaves
    the geometry column as raw bytes, which the preview later renders as unreadable
    replacement characters. We therefore read with geopandas (decoding WKB into
    shapely geometries) and convert geometry columns to human-readable WKT
    (e.g. ``POLYGON ((...))``) before serialization.

    Only a file :func:`is_geoparquet` calls GeoParquet is read so, by the
    test the agents' first rows of a dataset ask too: any other file is
    read as a plain table, whose index the preview shows.
    """
    import pyarrow.parquet as pq

    try:
        with pq.ParquetFile(path) as parquet_file:
            geo = is_geoparquet(parquet_file)
    except Exception:  # noqa: BLE001 - a file that does not read: pandas' read below says why
        geo = False
    try:
        if not geo:
            raise ValueError("not GeoParquet")
        # Import inside the try so a deployment without geopandas still previews
        # plain parquet via the pandas fallback below (an unguarded import would
        # break previews of EVERY parquet, even non-geo ones).
        import geopandas as gpd

        from utk_curio.sandbox.reads import geo_open

        frame = geo_open.geoframe(path)
    except Exception:
        # Not a GeoParquet file (no geo metadata), or geopandas is unavailable;
        # read as a plain DataFrame.
        logger.debug(
            "gpd.read_parquet failed for %s; reading as plain parquet",
            path,
            exc_info=True,
        )
        from utk_curio.sandbox.util.codec import rows_numbered_from_0
        from utk_curio.sandbox.util.parsers import restore_parquet_sidecar

        # A table with no columns holds its row numbers as its one column.
        frame = rows_numbered_from_0(pd.read_parquet(path))
        frame = restore_parquet_sidecar(frame, path)
        return frame, len(frame)

    from utk_curio.sandbox.util.parsers import restore_parquet_sidecar

    geometry_columns = [
        column for column in frame.columns if str(frame[column].dtype) == "geometry"
    ]
    geometry_col = geometry_columns[0] if geometry_columns else None
    # Decode JSON-encoded object columns from the <file>.decode.json sidecar so
    # list/dict columns render as real objects, not raw JSON text.
    frame = restore_parquet_sidecar(frame, path, geometry_col=geometry_col)
    if geometry_columns:
        # Drop GeoDataFrame typing and emit WKT strings so parseOutput serializes
        # the geometry as readable text instead of binary WKB. Drop its index
        # too: parseOutput shows a plain table's index levels as columns
        # (codec.index_as_columns), and a geo table's preview never showed
        # them.
        frame = pd.DataFrame(frame).reset_index(drop=True)
        for column in geometry_columns:
            frame[column] = gpd.GeoSeries(frame[column]).to_wkt()

    return frame, len(frame)


def is_geoparquet(parquet_file) -> bool:
    """Whether *parquet_file*, a ``pq.ParquetFile``, is GeoParquet, which the
    preview reads with geopandas and shows with no index
    (:func:`load_parquet_frame`): its ``geo`` key is a JSON object whose
    ``columns`` names a column the file holds, and whose ``primary_column``
    is one of them, as geopandas asks. pyarrow keeps the key of a file
    whose geometry column it drops, which geopandas refuses.

    The key is read where geopandas reads it: from the Arrow schema's
    metadata, else, when that holds no ``geo`` key, from the file's footer.
    pyarrow takes the schema's metadata from a stored ``ARROW:schema``, and
    leaves out a key that a writer added to the footer after it
    (``ParquetWriter.add_key_value_metadata``), as one that knows the key
    only once every row is written does.

    The preview's pages take no stored level of a file this test passes
    (:func:`_stored_levels`), and the agents' first rows of a dataset leave
    its index out (:func:`first_parquet_rows`). geopandas can still
    refuse a file this test passes, such as one whose key names an encoding
    it does not read: the preview then shows its index, and the first rows
    do not."""
    schema = parquet_file.schema_arrow
    metadata = schema.metadata
    if not metadata or b"geo" not in metadata:
        metadata = parquet_file.metadata.metadata
    raw = (metadata or {}).get(b"geo")
    if not raw:
        return False
    try:
        geo = json_text.loads(raw)
    except (ValueError, RecursionError):
        # A key that is no JSON, which geopandas refuses, or one nested too
        # deep to read: a plain table.
        return False
    columns = geo.get("columns") if isinstance(geo, dict) else None
    if not isinstance(columns, dict) or not isinstance(geo.get("primary_column"), str):
        return False
    return geo["primary_column"] in columns and any(name in columns for name in schema.names)


def _stored_levels(path: Path):
    """The index levels of the plain table at *path* as its file stores them
    (``codec.stored_index_levels``, with the file's statistics), which a
    page of its rows cannot tell. None for a geo table, whose preview shows
    no index (:func:`is_geoparquet`), and for a file whose schema or key
    does not read, an open that cannot be made now
    (``reads.CANNOT_OPEN_NOW``) among the reasons: the page is judged by
    itself then, for that page only."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util.codec import stored_index_levels

    try:
        with pq.ParquetFile(path) as parquet_file:
            if is_geoparquet(parquet_file):
                return None
            return stored_index_levels(parquet_file.schema_arrow, parquet_file.metadata)
    except Exception:  # noqa: BLE001 - a schema or key that does not read: the page is judged by itself
        return None


def preview_parquet_file(
    path: Path,
    *,
    row_limit: int,
    offset: int = 0,
    collection: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
    """Read a parquet page and serialize with ``parseOutput``. *collection*,
    for a collection's index, is its ``id`` and its ``entry``, where its
    files are: the page's rows are then the index's as node code gets it
    (``collections.collection_rows``). Any other page shows the index levels
    its file stores (:func:`_stored_levels`): the first page of an index
    with no name of 50 numbers, then ``'a'``, holds only numbers, which a
    page judged by itself takes for row numbers."""
    frame, total_rows = load_parquet_frame(path)
    if offset >= total_rows:
        page = frame.iloc[0:0]
    else:
        page = frame.iloc[offset : offset + row_limit]
    if collection is not None:
        from utk_curio.sandbox.util.collections import collection_rows

        parsed = parseOutput(collection_rows(page.copy(), collection.get("id"), collection.get("entry") or {}))
    else:
        parsed = parseOutput(page, _stored_levels(path))
    return rows_from_parse_output(parsed), total_rows, parsed


def first_parquet_rows(path: Path, limit: int) -> list[dict[str, Any]]:
    """The first *limit* rows of a Parquet file, by Arrow, reading no batch
    of rows past the first, so a large file costs one batch, plus one scan of
    the column of each index level the decode record lists, a batch at a
    time (below). Each value is as Arrow holds it: a date, a time, a
    duration, bytes, a decimal, an integer beside a missing value and an
    infinity as themselves, where the catalog's preview, which reads the
    whole file into pandas, gives the text of a date or a time, a count of a
    duration's unit, text for bytes, a float for such an integer and None for
    an infinity. A period or an interval is its text, as the preview shows it
    (``parsers.arrow_page_batch``). The import of the sandbox's parsers
    registers pandas' types for them with pyarrow before the file opens, so
    a fresh process gives no month as its number and no interval as a
    struct of its ends.

    A column or an index level that the file's ``.decode.json`` record
    lists, which the writer keeps as JSON text, is decoded by the cell
    decoder the preview's reader uses
    (``codec._decode_object_cell_from_parquet``), found by the name of its
    column in the file: only a file Curio wrote has a record, and its
    columns are called as the record lists them. A level is decoded all or
    nothing, as that reader decodes it: when any value in the file's whole
    column is no index label, a dict or a list that holds one, every value
    stays as its JSON text. Its column is scanned to tell, a batch at a
    time, and only its values whose text starts with ``{``, or starts with
    ``[`` and holds ``{``, are decoded, up to the first that is no label
    (``codec.level_holds_labels``). The values are not made fit for JSON,
    as the preview's are: a NaN in a list stays NaN.

    Each column is called as the preview shows it. The index levels come
    first, under ``codec.stored_index_columns``: pandas' own ``to_parquet``
    calls the column of a level with no name ``__index_level_0__``, which
    the preview shows as ``index``, and so the column of a level named as a
    column, which it shows as ``level_0``. A ``RangeIndex`` with a name,
    which pandas' own ``to_parquet`` keeps in the key alone, comes first
    too, from its start, stop and step (``codec.stored_range_level``). Any
    other column is called as ``pd.read_parquet`` calls it
    (``codec.stored_column_names``): ``status`` beside ``Status`` is
    ``status_1``. A geo table's index, which the preview does not show, is
    left out, by the test the preview asks (:func:`is_geoparquet`),
    and so are row numbers, which the preview does not show: a table with no
    columns, whose file holds only its row numbers
    (``codec.holds_only_row_numbers``), gives rows that hold nothing. The
    names are those the preview shows on Curio's files and on the shapes of
    pandas' and geopandas' files that ``test_sidecar_preview_export.py``
    pins. A file whose key names its labels otherwise than its reader does,
    as a key made by hand can, can be called otherwise."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util.codec import (
        _decode_object_cell_from_parquet,
        holds_only_row_numbers,
        level_holds_labels,
        stored_column_names,
        stored_index_columns,
        stored_range_level,
    )
    from utk_curio.sandbox.util.parsers import _read_parquet_sidecar_meta, arrow_page_batch, arrow_page_schema

    _frame_metadata, encoded = _read_parquet_sidecar_meta(path)
    decoded = {str(name) for name in encoded or []}
    with open(path, "rb") as handle:
        parquet_file = pq.ParquetFile(handle)
        schema = parquet_file.schema_arrow
        metadata = parquet_file.metadata
        if holds_only_row_numbers(schema, metadata):
            return [{} for _ in range(min(metadata.num_rows, limit))]
        geo = is_geoparquet(parquet_file)
        index = {} if geo else stored_index_columns(schema, metadata)
        columns = stored_column_names(schema)
        range_level = None if geo else stored_range_level(schema, metadata.num_rows)
        batch = next(parquet_file.iter_batches(batch_size=limit), None)
        if batch is None:
            return []
        rows = arrow_page_batch(batch, arrow_page_schema(batch.schema)).to_pylist()[:limit]
        # The readers decode a listed level all or nothing, by all its values.
        kept_as_text = {
            column for column, name in index.items()
            if name is not None and column in decoded and not level_holds_labels(parquet_file, column)
        }
    shown = [
        *((column, name) for column, name in index.items() if name is not None),
        *columns.items(),
    ]

    def cell(row, column):
        value = row[column]
        return _decode_object_cell_from_parquet(value) if column in decoded and column not in kept_as_text else value

    named = [{name: cell(row, column) for column, name in shown} for row in rows]
    if range_level is None:
        return named
    name, labels = range_level
    return [{name: label, **row} for label, row in zip(labels, named)]


def parquet_null_counts(path: Path) -> dict[str, int] | None:
    """Null count per top-level column, from the Parquet file's statistics.

    A column is left out when any row group has no null count for it, or when
    it is nested (its leaves count nulls, not the column's). ``None`` when the
    metadata cannot be read, an open that cannot be made now
    (``reads.CANNOT_OPEN_NOW``) among the reasons: the preview page then
    tells a column's nulls from its own rows
    (``DatasetPreviewService._infer_fields``), for that page only.
    """
    try:
        import pyarrow.parquet as pq

        metadata = pq.ParquetFile(path).metadata
    except Exception:  # noqa: BLE001
        return None
    counts: dict[str, int] = {}
    unknown: set[str] = set()
    for group_index in range(metadata.num_row_groups):
        group = metadata.row_group(group_index)
        for column_index in range(group.num_columns):
            column = group.column(column_index)
            name = column.path_in_schema
            stats = column.statistics
            if "." in name or stats is None or not stats.has_null_count:
                unknown.add(name.split(".")[0])
                continue
            counts[name] = counts.get(name, 0) + stats.null_count
    return {name: count for name, count in counts.items() if name not in unknown}
