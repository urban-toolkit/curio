"""The kinds of read ``reads.read`` makes, by name: each a function
``(values, options, folder)`` that runs in a read's child, or in the server's
process when its isolation is off, the same function either way.

*values* are the read's inputs as its child rebuilt them (``reads.artifact``,
``reads.node_input``, ``reads.file``), *options* the read's plain JSON, and
*folder* the read's own folder, where it writes its files. Each returns
``(answer, files)``: the JSON the read answers with, and each file it wrote
in *folder* as ``(name, media type)``. A refusal is raised as
``rasters.RasterRefused`` or ``reads.ReadRefused``, with the status a route
answers.
"""
from __future__ import annotations

import json
import os


def artifact_raster(values, options, folder):
    """What ``/raster`` answers: the raster a stored value is, or holds at
    ``part``, written as a GeoTIFF by GDAL with its nodata in the file, and
    what the route's header says of it (``rasters.raster_meta``). A raster
    larger than ``maxCells`` or ``maxSide`` is refused with that description
    before any of it is written."""
    from utk_curio.sandbox.reads import RASTER_FILE
    from utk_curio.sandbox.util import rasters

    dataset = rasters.raster_part(values[0], options.get("part"), options.get("name"))
    try:
        meta = rasters.checked_meta(dataset, max_cells=options.get("maxCells"), max_side=options.get("maxSide"))
        rasters.write_geotiff(dataset, os.path.join(folder, RASTER_FILE))
    finally:
        dataset.close()
    return meta, [(RASTER_FILE, "image/tiff")]


def artifact_envelope(values, options, folder):
    """What ``/get`` answers for a stored value that holds a raster, a
    bundle, a geo table or a node's JSON, parsed here: the envelope
    ``parsers.parseOutput`` makes of it,
    with the artifact's name (``filename``), written as the route writes
    JSON (``envelopes.envelope_json``). Each raster is named by the file its
    output names, as a read in the server names it
    (``envelopes.with_stored_names``). A geo table read as its first rows
    (``reads.FirstRows``) is answered as ``/get`` answers a page of a
    table: ``preview``, ``previewRows`` and ``totalRows`` beside them."""
    from utk_curio.sandbox.reads import ENVELOPE_FILE, FirstRows
    from utk_curio.sandbox.util import envelopes
    from utk_curio.sandbox.util.parsers import parseOutput

    value, total = values[0], None
    if isinstance(value, FirstRows):
        value, total = value.frame, value.total
    data = parseOutput(value)
    envelopes.with_stored_names(data, options.get("names") or {}, folder)
    data["filename"] = options.get("filename")
    if total is not None:
        data["preview"] = True
        data["previewRows"] = min(len(value), total)
        data["totalRows"] = total
    with open(os.path.join(folder, ENVELOPE_FILE), "w", encoding="utf-8") as handle:
        handle.write(envelopes.envelope_json(data))
    return None, [(ENVELOPE_FILE, "application/json")]


def js_inputs(values, options, folder):
    """What a JavaScript node's run hands Node of its input: the input,
    read as an isolated Python node's is, split over the node's circles
    (``input_names.split_inputs``, *options*' ``slots`` and ``dataType``),
    as JSON (``js_inputs.inputs_json``), each raster named as the sandbox
    names it when it reads the input itself. Answers ``held``: whether each
    input, by its name, holds a value, which the run tells from the JSON
    without parsing it."""
    from utk_curio.sandbox.reads import INPUTS_FILE
    from utk_curio.sandbox.util import input_names
    from utk_curio.sandbox.util import js_inputs as inputs_of_js

    inputs = input_names.split_inputs(values[0], options.get("slots"), options.get("dataType") or "")
    text = inputs_of_js.inputs_json(inputs, names=options.get("names") or {}, folder=folder)
    with open(os.path.join(folder, INPUTS_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    held = {name: value is not None for name, value in inputs.items()}
    return {"held": held}, [(INPUTS_FILE, "application/json")]


def dataset_extent(values, options, folder):
    """A dataset's extent, ``[west, south, east, north]`` in WGS84, or None:
    the file *values* holds, of the format ``format`` names
    (``reads/extent.py``)."""
    from utk_curio.sandbox.reads import extent

    return extent.dataset_extent(values[0], options.get("format")), []


def bundle_zip(values, options, folder):
    """The zip of a dataset of several parts, as the Data Catalog's Export
    gives it (``bundle_zip.write_zip``), of the parts ``of`` says:

    - ``saved``: the bundle whose ``bundle.json`` *values* holds, its parts
      as it lists and labels them (``bundle_zip.saved_bundle_parts``);
    - ``layers``: a layer group, a dict of its ``layers`` by name, each read
      as ``curio_load_data`` reads its id from the file *values* holds at
      its place (``catalog_helpers.read_dataset``), a JSON layer up to
      :func:`_json_limit` of its JSON;
    - ``live``: a node's output of several ``parts`` in its ``container``,
      each a value the read is given, or read from the file *values* holds
      at its ``input`` as a node reads it (:func:`_stored_part`), a list or
      dict up to :func:`_json_limit` of its JSON.

    A part the zip cannot hold is refused, 400, saying which, as is one that
    holds more JSON than the limit, in words that name it. A part whose
    compressed JSON is cut short or is not zlib's is refused, 500, in words
    that say it could not be decompressed."""
    import functools
    import zlib

    from utk_curio.common import json_zlib
    from utk_curio.sandbox.reads import ZIP_FILE, ReadRefused
    from utk_curio.sandbox.util import bundle_zip as zips

    json_limit = _json_limit(options)

    def layers():
        from utk_curio.sandbox.util.catalog_helpers import read_dataset

        return "dict", [
            zips.Part(index=index, label=layer["name"], key=layer["name"], read=functools.partial(
                read_dataset, values[index], layer.get("format"), layer_type=layer.get("layerType"),
                json_limit=json_limit,
            ))
            for index, layer in enumerate(options.get("layers") or [])
        ]

    def live():
        return options.get("container"), [
            zips.Part(index=index, label=part["label"], key=part.get("key"),
                      read=functools.partial(_stored_part, part, values, json_limit))
            for index, part in enumerate(options.get("parts") or [])
        ]

    parts_of = {"saved": lambda: zips.saved_bundle_parts(values[0]), "layers": layers, "live": live}.get(options.get("of"))
    if parts_of is None:
        raise ReadRefused(400, "unknown-zip", f"there is no zip of {options.get('of')!r}")
    try:
        zips.write_zip(os.path.join(folder, ZIP_FILE), *parts_of())
    except json_zlib.JsonTooLarge as exc:
        raise ReadRefused(
            400, "too-large", f"A part of this dataset holds more than {exc.limit} of JSON, more than Export sends.",
        ) from exc
    except zlib.error as exc:
        raise ReadRefused(500, "unreadable", f"Could not decompress a part of this dataset: {exc}") from exc
    except ValueError as exc:
        raise ReadRefused(400, "not-a-zip", f"This dataset cannot be exported as a zip: {exc}") from exc
    return None, [(ZIP_FILE, "application/zip")]


def geo_preview(values, options, folder):
    """A page of the GeoParquet file *values* holds, as the Data Catalog's
    preview shows it (``tabular_preview.preview_parquet_file``): ``rowLimit``
    rows from ``offset``, a collection's index (``collection``: its ``id``
    and ``entry``) with its rows as node code gets them. Written as JSON,
    ``{rows, totalRows, schema}``, as the sandbox's routes write JSON
    (``envelopes.envelope_json``)."""
    from pathlib import Path

    from utk_curio.sandbox.reads import PREVIEW_FILE
    from utk_curio.sandbox.util import envelopes
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    rows, total, parsed = preview_parquet_file(
        Path(values[0]), row_limit=options.get("rowLimit", 50), offset=options.get("offset", 0),
        collection=options.get("collection"),
    )
    page = {"rows": rows, "totalRows": total, "schema": parsed.get("schema") or {}}
    with open(os.path.join(folder, PREVIEW_FILE), "w", encoding="utf-8") as handle:
        handle.write(envelopes.envelope_json(page))
    return None, [(PREVIEW_FILE, "application/json")]


def geo_geojson(values, options, folder):
    """The Data Catalog's Export of the GeoParquet file *values* holds: its
    GeoJSON, its object columns decoded first (``restore_parquet_sidecar``),
    answered ``{"geo": true}``. A file geopandas does not read, or that has
    no active geometry column, is answered ``{"geo": false}`` with no file:
    Export writes it as CSV."""
    from utk_curio.sandbox.reads import GEOJSON_FILE, geo_open
    from utk_curio.sandbox.util.codec import active_geometry_name
    from utk_curio.sandbox.util.parsers import finite_geojson, restore_parquet_sidecar

    try:
        frame = geo_open.geoframe(values[0])
    except Exception:  # noqa: BLE001 - not geospatial, no geo metadata: Export writes CSV
        return {"geo": False}, []
    # A GeoParquet file can still have no *active* geometry column. There is
    # no GeoJSON to write in that case (``to_json`` would raise).
    active = active_geometry_name(frame)
    if active is None:
        return {"geo": False}, []
    # Decode JSON-encoded object columns (the <file>.decode.json sidecar) so
    # list/dict properties export as real values, not double-encoded strings.
    frame = restore_parquet_sidecar(frame, values[0], geometry_col=active)
    # ``to_json`` serializes feature properties via ``json.dumps``, which
    # can't natively encode pandas/numpy temporal values (e.g. Timestamp).
    # Forward ``default=str`` so those fall back to their string form rather
    # than raising "Object of type Timestamp is not JSON serializable".
    text = frame.to_json(default=str)
    # ``to_json`` writes a bare Infinity, -Infinity or NaN for a float that
    # is not finite, which a strict GeoJSON reader refuses. The file gets
    # null in its place, as the preview does (``finite_geojson``). A file
    # that spells none of them stays as ``to_json`` wrote it.
    if "Infinity" in text or "NaN" in text:
        text = json.dumps(finite_geojson(text), allow_nan=False)
    with open(os.path.join(folder, GEOJSON_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return {"geo": True}, [(GEOJSON_FILE, "application/geo+json")]


def import_gpkg(values, options, folder):
    """The layers of the GeoPackage *values* holds, as the Data Catalog
    imports them (``imports.gpkg_layers``), in one file
    (``imports.pack_layers``)."""
    from utk_curio.sandbox.reads import LAYERS_FILE, imports

    imports.pack_layers(imports.gpkg_layers(values[0], folder), os.path.join(folder, LAYERS_FILE))
    return None, [(LAYERS_FILE, "application/octet-stream")]


def import_osm_pbf(values, options, folder):
    """The layers of the OpenStreetMap extract *values* holds, as the Data
    Catalog imports them (``imports.osm_pbf_layers``), in one file
    (``imports.pack_layers``)."""
    from utk_curio.sandbox.reads import LAYERS_FILE, imports

    imports.pack_layers(imports.osm_pbf_layers(values[0], folder), os.path.join(folder, LAYERS_FILE))
    return None, [(LAYERS_FILE, "application/octet-stream")]


def import_shapefile(values, options, folder):
    """The shapefile *values* holds, with its siblings, as the Data Catalog
    imports it (``imports.shapefile_parquet``), answered with how many
    ``features`` it holds."""
    from utk_curio.sandbox.reads import PARQUET_FILE, imports

    features = imports.shapefile_parquet(values[0], os.path.join(folder, PARQUET_FILE))
    return {"features": features}, [(PARQUET_FILE, "application/vnd.apache.parquet")]


def discovery_combine(values, options, folder):
    """The table the geo files *values* holds, a Discovery source's, combine
    into (``combine.combine_geo``), of the resource *options* names
    (``name``), with its template's ``captures`` and each file's ``relpath``
    and ``values`` (``files``): answered with its ``rows`` and ``columns``."""
    from utk_curio.sandbox.reads import COMBINED_FILE, combine

    rows, columns = combine.combine_geo(
        values, str(options.get("name") or ""), options.get("captures") or [], options.get("files") or [],
        os.path.join(folder, COMBINED_FILE),
    )
    return {"rows": rows, "columns": columns}, [(COMBINED_FILE, "application/vnd.apache.parquet")]


def discovery_area(values, options, folder):
    """The ``box`` the area *options* gives (``area``, a box in longitude and
    latitude) makes in the coordinate system a remote GeoParquet file's
    geometry column names (``crs``), as that file's footer gives it
    (``geo_open.area_box``). One that does not read is refused (422,
    ``unreadable-crs``) in pyproj's words."""
    from utk_curio.sandbox.reads import ReadRefused, geo_open

    try:
        box = geo_open.area_box(options.get("crs"), options.get("area"))
    except geo_open.UnreadableCrs as exc:
        raise ReadRefused(422, "unreadable-crs", str(exc)) from exc
    return {"box": list(box)}, []


def _json_limit(options) -> int:
    """The most JSON a zip's read decompresses of a part: the request's
    ``maxJsonBytes``, else the one every read of a compressed list or dict
    in a server reads with (``parsers.MAX_JSON_BYTES``)."""
    limit = options.get("maxJsonBytes")
    if limit is None:
        from utk_curio.sandbox.util import parsers

        limit = parsers.MAX_JSON_BYTES
    return limit


def _stored_part(part, values, json_limit):
    """The value a part of a node's output holds, as a node reads it
    (``parsers.load_from_duckdb``): the value the read is given
    (``value_json``), or the file *values* holds at its ``input``, read as
    ``read_as`` says: a frame from its Parquet with its encoded object
    columns (``encoded``) restored, a raster, or a list or dict from its
    JSON, compressed when its name ends in ``.zlib``, decompressed up to
    *json_limit* bytes (``json_zlib.decompressed``), which raises for one
    that holds more or cannot be decompressed (:func:`bundle_zip`)."""
    from pathlib import Path

    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import codec

    if "value_json" in part:
        return json.loads(part["value_json"])
    path = Path(values[part["input"]])
    read_as = part.get("read_as")
    if read_as == "geodataframe":
        frame = geo_open.geoframe(path)
        return codec._restore_frame_from_parquet(
            frame, part.get("encoded") or [], geometry_col=codec.active_geometry_name(frame),
        )
    if read_as == "dataframe":
        import pandas as pd

        return codec._restore_frame_from_parquet(pd.read_parquet(path), part.get("encoded") or [], source=path)
    if read_as == "raster":
        return geo_open.raster(path)
    from utk_curio.sandbox.reads import ReadRefused

    if read_as != "json":
        raise ReadRefused(400, "not-a-zip", f"A part of this output is a {read_as}, which a zip cannot hold.")
    if not path.name.endswith(".zlib"):
        return json.loads(path.read_bytes().decode("utf-8"))
    from utk_curio.common import json_zlib

    return json.loads(json_zlib.decompressed(path, json_limit).decode("utf-8"))


#: Each kind of read by its name.
KINDS = {
    "artifact.raster": artifact_raster,
    "artifact.envelope": artifact_envelope,
    "js.inputs": js_inputs,
    "dataset.extent": dataset_extent,
    "bundle.zip": bundle_zip,
    "geo.preview": geo_preview,
    "geo.geojson": geo_geojson,
    "import.gpkg": import_gpkg,
    "import.osm_pbf": import_osm_pbf,
    "import.shapefile": import_shapefile,
    "discovery.combine": discovery_combine,
    "discovery.area": discovery_area,
}


def media_thumbnail(values, options, folder):
    """The picture of a collection's file, *values*' one file, of the kind
    *options* names (``kind``: an image, a frame, a raster, a video or a
    recording): the image itself, a raster's bands, a video's frame or a
    recording's spectrogram (``media.drawn``), at most ``media.THUMB_EDGE``
    pixels on a side, written as a JPEG. A file with no such picture is
    refused, 415 ``no-picture``, and one that cannot be drawn, whose bytes
    are not a format its kind may be among them, 415 ``undrawable``, each in
    words a page shows."""
    from utk_curio.sandbox.reads import ReadRefused, media

    try:
        media.write_thumbnail(str(options.get("kind") or ""), values[0], os.path.join(folder, media.THUMBNAIL_FILE))
    except media.Unavailable as exc:
        raise ReadRefused(415, "no-picture", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a file that cannot be decoded is the read's answer
        raise ReadRefused(415, "undrawable", (str(exc).strip() or type(exc).__name__)[:200]) from exc
    return {}, [(media.THUMBNAIL_FILE, "image/jpeg")]


def collection_probe(values, options, folder):
    """What each of *values*, files of one collection, says of itself
    (``media.probe``), each read as the kind *options* gives it at its place
    (``kinds``): answered with ``details``, one object per file in their
    order (``media.as_json``), or null for a file whose size is not the one
    *options* gives it at its place (``sizes``), which is not whole yet. A
    file whose details cannot be read says why in its ``probe_error``."""
    from utk_curio.sandbox.reads import ReadRefused, media

    kinds = options.get("kinds")
    sizes = options.get("sizes") or [None] * len(values)
    if not isinstance(kinds, list) or not isinstance(sizes, list) or not len(kinds) == len(sizes) == len(values):
        raise ReadRefused(400, "bad-read", "a probe names the kind of each of its files")
    details = []
    for source, kind, size in zip(values, kinds, sizes):
        if size is not None and _size_of(source) != size:
            details.append(None)
            continue
        details.append(media.as_json(media.probe(str(kind), source)))
    return {"details": details}, []


def _size_of(source) -> int:
    """The size in bytes of *source*, a file open to read or a path."""
    if hasattr(source, "fileno"):
        return os.fstat(source.fileno()).st_size
    return os.path.getsize(source)


# The reads of a collection's files, each file taken open by the read
# (``reads.held_file``).
KINDS.update({
    "media.thumbnail": media_thumbnail,
    "collection.probe": collection_probe,
})
