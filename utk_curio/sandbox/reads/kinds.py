"""The kinds of read ``reads.read`` makes, by name: each a function
``(values, options, folder)`` that runs in a read's child, or in the server's
process when its isolation is off, the same function either way.

*values* are the read's inputs as its child rebuilt them (``reads.artifact``,
``reads.node_input``, ``reads.file`` and ``reads.bytes_file`` as their
file's path, and ``reads.held_file`` as a file open to read),
*options* the read's plain JSON, and *folder* the read's own folder, where it
writes its files. Each returns
``(answer, files)``: the JSON the read answers with, and each file it wrote
in *folder* as ``(name, media type)``. A refusal is raised as
``rasters.RasterRefused`` or ``reads.ReadRefused``, with the status a route
answers.

A file a kind writes in *folder* is the read's own: an error of its write
that carries its number refuses the read as one that cannot be made now, 503
(``reads.written_now``), while an error of a file it reads keeps its answer.
The raster ``artifact.raster`` writes is GDAL's copy of the raster it reads,
checked whole as the write ends (``geo_open.copy_raster``): a write GDAL
stopped out of room, past a quota, for an input or output error or past the
largest file the process may write carries that number, so it refuses the
read 503 too, else, cut short with no number found, a 500 in
``codec.RasterNotWhole``'s words; any other error of GDAL's keeps the
answer its words give.
"""
from __future__ import annotations

import contextlib
import json
import math
import os


def artifact_raster(values, options, folder):
    """What ``/raster`` answers: the raster a stored value is, or holds at
    ``part``, written as a GeoTIFF by GDAL with its nodata in the file, and
    what the route's header says of it (``rasters.raster_meta``). A raster
    larger than ``maxCells`` or ``maxSide`` is refused with that description
    before any of it is written. A write that fails for want of room, or
    another error with its number, is refused 503 (``reads.written_now``),
    else, cut short with no number found, a 500 in
    ``codec.RasterNotWhole``'s words, and leaves no file."""
    from utk_curio.sandbox.reads import RASTER_FILE, written_now
    from utk_curio.sandbox.util import rasters

    dataset = rasters.raster_part(values[0], options.get("part"), options.get("name"))
    try:
        meta = rasters.checked_meta(dataset, max_cells=options.get("maxCells"), max_side=options.get("maxSide"))
        with written_now():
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
    from utk_curio.sandbox.reads import ENVELOPE_FILE, FirstRows, written_now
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
    with written_now(), open(os.path.join(folder, ENVELOPE_FILE), "w", encoding="utf-8") as handle:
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
    from utk_curio.sandbox.reads import INPUTS_FILE, written_now
    from utk_curio.sandbox.util import input_names
    from utk_curio.sandbox.util import js_inputs as inputs_of_js

    inputs = input_names.split_inputs(values[0], options.get("slots"), options.get("dataType") or "")
    text = inputs_of_js.inputs_json(inputs, names=options.get("names") or {}, folder=folder)
    with written_now(), open(os.path.join(folder, INPUTS_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    held = {name: value is not None for name, value in inputs.items()}
    return {"held": held}, [(INPUTS_FILE, "application/json")]


def js_dataset(values, options, folder):
    """The table a JavaScript node's stored list or dict output, *values*,
    is (``parsers.js_value_to_saveable_frame``), which the node saves as a
    frame output of its own, written as a run's frame output is
    (``child.serialize_output``). Answers that output's descriptor, which the
    server keeps as a run's (``staging.persist_output``), or None for a value
    that is no table. The table is the read's own: a write of it, or
    DuckDB's open of it, that failed out of room or for an input or output
    error refuses the read 503, told by the error's number where Arrow
    writes it, a table with geometry (``reads.written_now``), and by
    DuckDB's words where DuckDB writes it, a table with none, in *folder*,
    where DuckDB opens no other file but those it spills in the read's
    spill folder there (``combine.spill_folder``), whose making, or an open
    of a file in it, that failed out of room or for an input or output
    error refuses the read 503 too (``combine.written_by_duckdb_now``)."""
    from utk_curio.sandbox.isolation.child import serialize_output
    from utk_curio.sandbox.reads import written_now
    from utk_curio.sandbox.reads.combine import spill_folder, written_by_duckdb_now
    from utk_curio.sandbox.util.parsers import js_value_to_saveable_frame

    _kind, frame = js_value_to_saveable_frame(values[0])
    if frame is None:
        return None, []
    spills_in = spill_folder(folder)
    with written_now(), written_by_duckdb_now(folder, spills_in):
        made = serialize_output(frame, folder, spill_folder=spills_in)
    return made, [(made["file"], "application/vnd.apache.parquet")]


def js_result(values, options, folder):
    """A JavaScript node's result line of another layout than its wrapper
    writes (``worker._js_result``), the file *values* holds, parsed here.
    Answers what it tells of its run but its value (:func:`result_told`).
    Its value, when the line holds one, is written as compact JSON
    (``reads.RESULT_VALUE_FILE``), which the server keeps unparsed when it
    is a list or dict: by ``json.dumps``, whose encoder takes a level of
    nesting as the parser does, so a value as deep as the line was read is
    written, its text held whole while it is written. None, with no file,
    for text that is no JSON object, such as JSON nested too deep to read."""
    from utk_curio.sandbox.reads import RESULT_VALUE_FILE, geo_open, written_now

    geo_open.require("json")
    try:
        with open(values[0], encoding="utf-8") as handle:
            run_result = json.load(handle)
    except (ValueError, RecursionError):
        return None, []
    if not isinstance(run_result, dict):
        return None, []
    told = result_told(run_result)
    if "value" not in run_result:
        return told, []
    # Not json.dump, whose encoder, written in Python, stops at about 1,000
    # levels. The value goes once its text is made.
    text = json.dumps(run_result.pop("value"), ensure_ascii=False, separators=(",", ":"))
    with written_now(), open(os.path.join(folder, RESULT_VALUE_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return told, [(RESULT_VALUE_FILE, "application/json")]


def result_told(run_result) -> dict:
    """What the JSON object *run_result* of a JavaScript node's result line
    of another layout tells of its run but its value: whether it succeeded,
    and its logs and its error when the line holds them, as text, a log
    line or an error that is not text as its JSON. The same whether the
    line was parsed in a read (:func:`js_result`) or by the server
    (``worker._js_result``)."""
    told = {"success": bool(run_result.get("success"))}
    logs = run_result.get("logs")
    if logs is not None:
        told["logs"] = [_as_text(line) for line in (logs if isinstance(logs, list) else [logs])]
    if run_result.get("error") is not None:
        told["error"] = _as_text(run_result["error"])
    return told


def _as_text(value) -> str:
    """*value* as text: itself when it is text, else its JSON."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def json_wrapper(values, options, folder):
    """What a node's one input whose stored list or dict is the JSON file
    *values* holds reads beside it, when it is an ``outputs`` wrapper: the
    outputs it names, whether an element it holds itself holds a Python
    node's raster, and where each that is one was read from
    (``stored_inputs.wrapper_refs``); None for any other value and for text
    that is no JSON, or JSON nested too deep to read. Only that answer leaves
    the read; the value is parsed here."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.stored_inputs import wrapper_refs

    geo_open.require("json")
    try:
        with open(values[0], encoding="utf-8") as handle:
            value = json.load(handle)
    except (ValueError, RecursionError):
        return None, []
    return wrapper_refs(value), []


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
    that say it could not be decompressed.

    The zip and the files it is made of on the way are the read's own: an
    error of their write that carries its number refuses the read 503
    (``reads.written_now``), while an error of a part's read keeps the
    answer of the file it reads (``reads.refusal_of``). A GeoTIFF part is
    copied from its file as the zip is written: an error of that file's
    open keeps the answer of the file, and one of the copy from it, once
    open, counts as the zip's."""
    import dataclasses
    import functools
    import zlib

    from utk_curio.common import json_zlib
    from utk_curio.sandbox.reads import ZIP_FILE, ReadRefused, refusal_of, written_now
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

    def its_own(read):
        # A part's read, within the zip's write: its error keeps its answer.
        try:
            return read()
        except OSError as exc:
            raise ReadRefused(**refusal_of(exc)) from exc

    def its_file(name):
        # The open of a GeoTIFF part's file, as its read is.
        return its_own(functools.partial(open, name, "rb"))

    parts_of = {"saved": lambda: zips.saved_bundle_parts(values[0]), "layers": layers, "live": live}.get(options.get("of"))
    if parts_of is None:
        raise ReadRefused(400, "unknown-zip", f"there is no zip of {options.get('of')!r}")
    try:
        held_in, parts = parts_of()
        with written_now():
            zips.write_zip(os.path.join(folder, ZIP_FILE), held_in, [
                part if part.read is None
                else dataclasses.replace(part, read=functools.partial(its_own, part.read), opened=its_file)
                for part in parts
            ])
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
    """A page of the Parquet file *values* holds, GeoParquet or not, as the
    Data Catalog's preview shows it (``tabular_preview.preview_parquet_file``):
    ``rowLimit`` rows from ``offset``, a collection's index (``collection``:
    its ``id`` and ``entry``) with its rows as node code gets them, and the
    null counts the file's statistics hold
    (``tabular_preview.parquet_null_counts``). Written as JSON, ``{rows,
    totalRows, schema, nullCounts}``, as the sandbox's routes write JSON
    (``envelopes.envelope_json``)."""
    from pathlib import Path

    from utk_curio.sandbox.reads import PREVIEW_FILE, written_now
    from utk_curio.sandbox.util import envelopes
    from utk_curio.sandbox.util.tabular_preview import parquet_null_counts, preview_parquet_file

    rows, total, parsed = preview_parquet_file(
        Path(values[0]), row_limit=options.get("rowLimit", 50), offset=options.get("offset", 0),
        collection=options.get("collection"),
    )
    page = {
        "rows": rows, "totalRows": total, "schema": parsed.get("schema") or {},
        "nullCounts": parquet_null_counts(Path(values[0])),
    }
    with written_now(), open(os.path.join(folder, PREVIEW_FILE), "w", encoding="utf-8") as handle:
        handle.write(envelopes.envelope_json(page))
    return None, [(PREVIEW_FILE, "application/json")]


def json_preview(values, options, folder):
    """A page of the JSON file *values* holds, a dataset saved from a node's
    list or dict, compressed as the store keeps one or plain, as the Data
    Catalog's preview shows it (``tabular_preview.json_page``): ``rowLimit``
    rows from ``offset``, of the layer ``partIndex`` names in an autk-grammar
    pool output of several. Up to :func:`_json_limit` of its JSON is read;
    a file that holds more is refused, 400, in words that name the limit.
    Written as JSON, as the sandbox's routes write JSON
    (``envelopes.envelope_json``), up to ``maxPageBytes`` of it, 16 MiB
    unless the request names less (``protocol.MAX_MANIFEST_BYTES``, the
    most of a read's own JSON a server parses): a page that holds more, as
    a dict's one row can, is refused, 400, in words that name that size."""
    from utk_curio.sandbox.util.tabular_preview import json_page

    return _page_of_json(values, options, folder, lambda value: json_page(
        value, row_limit=options.get("rowLimit", 50), offset=options.get("offset", 0),
        part_index=options.get("partIndex"),
    ))


def geojson_preview(values, options, folder):
    """A page of the GeoJSON file *values* holds, as the Data Catalog's
    preview shows it (``tabular_preview.geojson_page``): ``rowLimit``
    features from ``offset``, each its properties and its geometry's type,
    with how many it holds, its geometry type and the coordinate system it
    names. Read, refused and written as :func:`json_preview` reads, refuses
    and writes a JSON dataset's page."""
    from utk_curio.sandbox.util.tabular_preview import geojson_page

    return _page_of_json(values, options, folder, lambda value: geojson_page(
        value, row_limit=options.get("rowLimit", 50), offset=options.get("offset", 0),
    ))


def _page_of_json(values, options, folder, page_of):
    """The page ``page_of(value)`` gives of the JSON the file *values* holds
    (:func:`json_preview`), written in *folder* as :data:`PREVIEW_FILE`."""
    from utk_curio.common import json_zlib
    from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES
    from utk_curio.sandbox.reads import PREVIEW_FILE, ReadRefused, geo_open, written_now
    from utk_curio.sandbox.util import envelopes

    geo_open.require("json")
    try:
        text = _json_text(values[0], _json_limit(options))
    except json_zlib.JsonTooLarge as exc:
        raise ReadRefused(
            400, "too-large", f"This dataset holds more than {exc.limit} of JSON, more than a preview reads.",
        ) from exc
    page = envelopes.envelope_json(page_of(json.loads(text))).encode("utf-8")
    most = min(options.get("maxPageBytes") or MAX_MANIFEST_BYTES, MAX_MANIFEST_BYTES)
    if len(page) > most:
        raise ReadRefused(400, "too-large", page_past_the_limit(most))
    with written_now(), open(os.path.join(folder, PREVIEW_FILE), "wb") as handle:
        handle.write(page)
    return None, [(PREVIEW_FILE, "application/json")]


def page_past_the_limit(most) -> str:
    """The words a preview's page of a JSON dataset that holds more than
    *most* bytes of JSON is refused in."""
    from utk_curio.common import json_zlib

    return f"A page of this dataset holds more than {json_zlib.limit_in_words(most)} of JSON, more than a preview shows."


def _json_text(path, limit) -> str:
    """The JSON text of the file at *path*, up to *limit* bytes of it:
    decompressed when it is compressed as the store keeps a dict or list
    output (``json_zlib.decompressed``), else as it is. A file that holds
    more raises ``json_zlib.JsonTooLarge``."""
    import zlib

    from utk_curio.common import json_zlib

    try:
        return json_zlib.decompressed(path, limit).decode("utf-8")
    except zlib.error:
        # Not zlib's data: a plain JSON file, read below as it is.
        pass
    with open(path, "rb") as handle:
        held = handle.read(limit + 1)
    if len(held) > limit:
        raise json_zlib.JsonTooLarge(os.path.basename(path), json_zlib.limit_in_words(limit))
    return held.decode("utf-8")


def geo_geojson(values, options, folder):
    """The Data Catalog's Export of the Parquet file *values* holds. A
    GeoParquet file (``parsers.parquet_is_geo``) is written as its GeoJSON,
    its object columns decoded first (``restore_parquet_sidecar``), answered
    ``{"geo": true}``. A file that is not GeoParquet, that geopandas does
    not read, or that has no active geometry column is written as CSV
    (:func:`_csv_of`), answered ``{"geo": false}``. A file that cannot be
    opened now (``reads.CANNOT_OPEN_NOW``) says nothing of it: that error is
    raised, as a read that cannot be made now (``reads.refusal_of``), but
    not in the key test (``parsers.parquet_is_geo``), which reads any error
    as a plain table: a GeoParquet file whose key cannot be read now, but
    whose table can, is written as CSV."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, GEOJSON_FILE, geo_open, written_now
    from utk_curio.sandbox.util.codec import active_geometry_name
    from utk_curio.sandbox.util.parsers import finite_geojson, parquet_is_geo, restore_parquet_sidecar

    if not parquet_is_geo(values[0]):
        return _csv_of(values[0], folder)
    try:
        frame = geo_open.geoframe(values[0])
    except Exception as exc:  # noqa: BLE001 - not geospatial, no geo metadata: Export writes CSV
        if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
            raise
        return _csv_of(values[0], folder)
    # A GeoParquet file can still have no *active* geometry column. There is
    # no GeoJSON to write in that case (``to_json`` would raise).
    active = active_geometry_name(frame)
    if active is None:
        return _csv_of(values[0], folder)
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
    with written_now(), open(os.path.join(folder, GEOJSON_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return {"geo": True}, [(GEOJSON_FILE, "application/geo+json")]


def _csv_of(path, folder):
    """Export's CSV of the Parquet file at *path*, read as a plain table,
    its object columns decoded first (``restore_parquet_sidecar``). A table
    Curio stored keeps its index (``codec._index_as_stored``): its levels
    are columns of the CSV, as the preview shows them
    (``exports.write_csv``). Written in *folder*, answered
    ``{"geo": false}``."""
    import pandas as pd

    from utk_curio.sandbox.reads import CSV_FILE, written_now
    from utk_curio.sandbox.util.exports import write_csv
    from utk_curio.sandbox.util.parsers import restore_parquet_sidecar

    text = write_csv(restore_parquet_sidecar(pd.read_parquet(path), path))
    with written_now(), open(os.path.join(folder, CSV_FILE), "wb") as handle:
        handle.write(text.encode("utf-8"))
    return {"geo": False}, [(CSV_FILE, "text/csv")]


def parquet_first_rows(values, options, folder):
    """The first ``limit`` rows of the Parquet file *values* holds, as the
    agents sample a dataset (``tabular_preview.first_parquet_rows``).
    Written as JSON, ``{rows}``: a value JSON holds as itself, NaN and an
    infinity among them, and each other value as :func:`_value_as_json`
    gives it."""
    from pathlib import Path

    from utk_curio.sandbox.reads import FIRST_ROWS_FILE, written_now
    from utk_curio.sandbox.util.tabular_preview import first_parquet_rows

    rows = first_parquet_rows(Path(values[0]), int(options["limit"]))
    text = json.dumps({"rows": rows}, default=_value_as_json)
    with written_now(), open(os.path.join(folder, FIRST_ROWS_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return None, [(FIRST_ROWS_FILE, "application/json")]


def output_match(values, options, folder):
    """The key values of the rows of the stored table *values* holds that a
    selection names, as ``matches.matched`` finds them from *options*:
    written as JSON, ``match.json``."""
    from utk_curio.sandbox.reads import MATCH_FILE, matches, written_now

    text = json.dumps(matches.matched(values[0], options, folder), ensure_ascii=False, allow_nan=False)
    with written_now(), open(os.path.join(folder, MATCH_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return None, [(MATCH_FILE, "application/json")]


def output_check(values, options, folder):
    """The checks *options* names run on the whole stored table *values*
    holds, as ``checks.checked`` runs them: written as JSON,
    ``check.json``."""
    from utk_curio.sandbox.reads import CHECK_FILE, checks, written_now

    text = json.dumps(checks.checked(values[0], options, folder), ensure_ascii=False, allow_nan=False)
    with written_now(), open(os.path.join(folder, CHECK_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return None, [(CHECK_FILE, "application/json")]


def map_network(values, options, folder):
    """The one ask *options* holds of the layers a map draws from the node's
    input *values* holds, as ``networks.answered`` answers it: written as
    JSON, ``network.json``."""
    from utk_curio.sandbox.reads import NETWORK_FILE, networks, written_now

    text = json.dumps(networks.answered(values[0], options, folder), ensure_ascii=False, allow_nan=False)
    with written_now(), open(os.path.join(folder, NETWORK_FILE), "w", encoding="utf-8") as handle:
        handle.write(text)
    return None, [(NETWORK_FILE, "application/json")]


def _value_as_json(value):
    """A value of a Parquet file's first rows that JSON does not hold, as
    their JSON writes it: pandas' own missing value as null, else its text,
    as the agents show a cell (``upstream_schema._kept``)."""
    import pandas as pd

    return None if value is pd.NA or value is pd.NaT else str(value)


def import_gpkg(values, options, folder):
    """The layers of the GeoPackage *values* holds, as the Data Catalog
    imports them (``imports.gpkg_layers``), in one file that names the
    layers left out too (``imports.pack_layers``)."""
    from utk_curio.sandbox.reads import LAYERS_FILE, imports

    layers, left_out = imports.gpkg_layers(values[0], folder)
    imports.pack_layers(layers, left_out, os.path.join(folder, LAYERS_FILE))
    return None, [(LAYERS_FILE, "application/octet-stream")]


def import_osm_pbf(values, options, folder):
    """The layers of the OpenStreetMap extract *values* holds, as the Data
    Catalog imports them (``imports.osm_pbf_layers``), in one file that
    names the layers left out too (``imports.pack_layers``)."""
    from utk_curio.sandbox.reads import LAYERS_FILE, imports

    layers, left_out = imports.osm_pbf_layers(values[0], folder)
    imports.pack_layers(layers, left_out, os.path.join(folder, LAYERS_FILE))
    return None, [(LAYERS_FILE, "application/octet-stream")]


def import_shapefile(values, options, folder):
    """The shapefile *values* holds, with its siblings, as the Data Catalog
    imports it (``imports.shapefile_parquet``), answered with how many
    ``features`` it holds."""
    from utk_curio.sandbox.reads import PARQUET_FILE, imports

    features = imports.shapefile_parquet(values[0], os.path.join(folder, PARQUET_FILE))
    return {"features": features}, [(PARQUET_FILE, "application/vnd.apache.parquet")]


def discovery_combine(values, options, folder):
    """The table the files *values* holds, a Discovery source's, combine
    into, of the resource *options* names (``name``), with its template's
    ``captures`` and each file's ``relpath`` and ``values`` (``files``):
    table files of the ``format`` *options* gives, a CSV read as its
    ``csv`` options say (``combine.combine_tables``), and geo files when it
    gives none (``combine.combine_geo``). Table files *options* gives a
    ``geo`` for, the parts of remote GeoParquet files an area kept, are
    written as GeoParquet with that metadata, its geometry column's box
    ``extent`` (``remote_parquet.with_geo``). Answered with its ``rows``
    alone: the answer travels in a header beside the file (``api``'s
    ``/read``), and a table's column names are as many as its files
    hold."""
    from utk_curio.sandbox.reads import COMBINED_FILE, combine, remote_parquet

    name, captures, files = str(options.get("name") or ""), options.get("captures") or [], options.get("files") or []
    dest = os.path.join(folder, COMBINED_FILE)
    if options.get("format") is None:
        rows, _columns = combine.combine_geo(values, name, captures, files, dest)
        return {"rows": rows}, [(COMBINED_FILE, "application/vnd.apache.parquet")]
    target = dest if options.get("geo") is None else os.path.join(folder, "combined-rows.parquet")
    rows, _columns = combine.combine_tables(
        values, name, str(options["format"]), captures, files, target, csv=options.get("csv"),
    )
    if target != dest:
        remote_parquet.with_geo(target, dest, options["geo"], options["extent"])
        os.unlink(target)
    return {"rows": rows}, [(COMBINED_FILE, "application/vnd.apache.parquet")]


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
    """The most JSON a read decompresses of a zip's part or of a previewed
    dataset: the request's ``maxJsonBytes``, else the one every read of a
    compressed list or dict in a server reads with
    (``parsers.MAX_JSON_BYTES``)."""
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
    "js.dataset": js_dataset,
    "js.result": js_result,
    "json.wrapper": json_wrapper,
    "dataset.extent": dataset_extent,
    "bundle.zip": bundle_zip,
    "geo.preview": geo_preview,
    "json.preview": json_preview,
    "geojson.preview": geojson_preview,
    "parquet.first_rows": parquet_first_rows,
    "output.match": output_match,
    "output.check": output_check,
    "map.network": map_network,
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
    words a page shows (:func:`_a_pictures_refusal`). A picture drawn that
    cannot be written, for an error that carries its number, is refused as
    a read that cannot be made now, 503 ``runner-unavailable``
    (``media.write_thumbnail``)."""
    from utk_curio.sandbox.reads import media

    with _a_pictures_refusal():
        media.write_thumbnail(str(options.get("kind") or ""), values[0], os.path.join(folder, media.THUMBNAIL_FILE))
    return {}, [(media.THUMBNAIL_FILE, "image/jpeg")]


def media_picture(values, options, folder):
    """The picture an agent sees of a collection's file, *values*' one
    file, of the kind *options* names (``kind``), drawn as its thumbnail is
    but at most ``media.PICTURE_EDGE`` pixels on a side, and written as a
    JPEG of at most ``media.PICTURE_BYTES`` (``media.write_picture``): a
    video's frame is the one shown ``at`` seconds from its start, a number
    from 0 to its duration, or with no ``at`` its poster's. An ``at`` that
    is no such number, or that names a file of another kind, is refused,
    400 ``bad-read``. With ``area`` (:func:`_area`), the picture is of the
    part of it that bounds, drawn as large. A raster or a video whose header
    gives more pixels
    than ``media.MAX_THUMB_SOURCE_PIXELS`` is refused before any of it is
    read, as an image larger than that is, and so is a time past the
    video's end, 415 ``no-picture``; any other refusal is a thumbnail's
    (:func:`media_thumbnail`)."""
    from utk_curio.sandbox.reads import ReadRefused, media

    kind, at, area = str(options.get("kind") or ""), options.get("at"), _area(options)
    if at is not None and (kind != "video" or not _seconds(at)):
        raise ReadRefused(400, "bad-read", "a time, in seconds from 0, names a video's frame and no other picture")
    with _a_pictures_refusal():
        media.write_picture(kind, values[0], os.path.join(folder, media.PICTURE_FILE), at=at, area=area)
    return {}, [(media.PICTURE_FILE, "image/jpeg")]


def _area(options) -> tuple | None:
    """The part of a picture *options* names (``area``), four fractions from
    0 to 1: its left, top, right and bottom sides (``media.is_area``), or
    None for the whole. Refused, 400 ``bad-read``, for anything else."""
    from utk_curio.sandbox.reads import ReadRefused, media

    area = options.get("area")
    if area is not None and not media.is_area(area):
        raise ReadRefused(400, "bad-read", "a part of a picture is its left, top, right and bottom sides, each a "
                                           "fraction from 0 to 1, the left before the right and the top before the bottom")
    return None if area is None else tuple(area)


def _seconds(value) -> bool:
    """Whether *value* is a time in seconds a read takes: a finite number
    from 0, no boolean."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def artifact_raster_picture(values, options, folder):
    """The picture an agent sees of the raster a stored value is, or holds
    at ``part``, read as ``artifact.raster`` reads it for ``/raster``
    (``rasters.raster_part``), and what the route's header says of it
    (``rasters.raster_meta``): its bands stretched as a raster's thumbnail
    is (``media.stretched``), at most ``media.PICTURE_EDGE`` pixels on a
    side, written as a JPEG of at most ``media.PICTURE_BYTES``
    (``media.fitted_jpeg``); with ``area`` (:func:`_area`), the part of it
    that bounds, drawn as large. The caller sets ``maxCells`` and ``maxSide``,
    whole numbers from 1, else the read is refused, 400 ``bad-read``: a
    raster larger than either is refused with its description before any
    of it is read, 413 ``too-large``, as ``artifact.raster`` refuses one,
    and so is one of more cells than ``media.MAX_THUMB_SOURCE_PIXELS``, 415
    ``no-picture``. A raster that cannot be drawn is refused, 415
    ``undrawable``; a picture drawn that cannot be written, for an error
    that carries its number, 503 ``runner-unavailable``
    (``reads.written_now``)."""
    from utk_curio.sandbox.reads import ReadRefused, media, written_now
    from utk_curio.sandbox.util import rasters

    bounds = (options.get("maxCells"), options.get("maxSide"))
    if not all(type(bound) is int and bound > 0 for bound in bounds):
        raise ReadRefused(400, "bad-read", "a raster's picture names the most cells and the longest side it draws")
    area = _area(options)
    dataset = rasters.raster_part(values[0], options.get("part"), options.get("name"))
    try:
        meta = rasters.checked_meta(dataset, max_cells=bounds[0], max_side=bounds[1])
        with _a_pictures_refusal():
            made = media.fitted_jpeg(
                media.stretched(dataset, edge=media.PICTURE_EDGE, max_pixels=media.MAX_THUMB_SOURCE_PIXELS, area=area),
                closer=area is not None,
            )
    finally:
        dataset.close()
    with written_now("The picture this read drew"), open(os.path.join(folder, media.PICTURE_FILE), "wb") as target:
        target.write(made)
    return meta, [(media.PICTURE_FILE, "image/jpeg")]


@contextlib.contextmanager
def _a_pictures_refusal():
    """A block that draws a picture (``media.drawn``): a file with no such
    picture is refused, 415 ``no-picture``, and one that cannot be drawn,
    whose bytes are not a format its kind may be among them, 415
    ``undrawable``, each in words a page shows. A refusal of the read's own
    is raised as it is."""
    from utk_curio.sandbox.reads import ReadRefused, media

    try:
        yield
    except ReadRefused:
        raise
    except media.Unavailable as exc:
        raise ReadRefused(415, "no-picture", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a file that cannot be decoded is the read's answer
        raise ReadRefused(415, "undrawable", _words_of(exc)) from exc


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
# (``reads.held_file``), and the picture an agent sees of a raster output.
KINDS.update({
    "media.thumbnail": media_thumbnail,
    "media.picture": media_picture,
    "collection.probe": collection_probe,
    "artifact.raster_picture": artifact_raster_picture,
})


@contextlib.contextmanager
def _the_files_own_answer():
    """A block that reads a dataset's file: an error of it is the file's
    own, refused 422 in its words, ``not-utf-8`` for text that is not
    UTF-8 and ``unreadable`` for another, so the backend tells it from a
    read refused with a 5xx status, one that can be made again later
    (``backend/app/reads.not_made_now``). A refusal of the read's own, and
    an open that cannot be made now (``reads.CANNOT_OPEN_NOW``) for
    another reason than memory, which ``reads.refusal_of`` answers 503,
    are raised as they are. An error that ran out of memory, as an import's
    read tells it (``imports._ran_out_of_memory``: a ``MemoryError``, or
    GDAL's own) or an ``ENOMEM`` raised with its number
    (``reads.out_of_memory_by_number``), as a read's process meets past its
    address-space cap (``RLIMIT_AS``), says nothing of the file either: it
    is refused 503 ``runner-unavailable`` (:func:`_out_of_memory`). Another
    error with its number (an ``OSError``'s), an input or output error among
    them, is refused 422 ``unreadable`` too, its ``meta`` marked with that
    number (``reads.ERROR_NUMBER``), by which the record of a saved output's
    rows, which must read them, refuses its install for it
    (``backend/app/reads.error_number``)."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, ERROR_NUMBER, ReadRefused, imports, out_of_memory_by_number

    try:
        yield
    except ReadRefused:
        raise
    except UnicodeDecodeError as exc:
        raise ReadRefused(422, "not-utf-8", _words_of(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a file that cannot be read is the read's answer
        if out_of_memory_by_number(exc):
            raise _out_of_memory() from exc
        if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
            raise
        if imports._ran_out_of_memory(exc):
            raise _out_of_memory() from exc
        numbered = isinstance(exc, OSError) and isinstance(exc.errno, int)
        raise ReadRefused(422, "unreadable", _words_of(exc), {ERROR_NUMBER: exc.errno} if numbered else None) from exc


def _out_of_memory():
    """The refusal of a read that ran out of memory as it read a dataset's
    file (``imports._ran_out_of_memory``, ``reads.out_of_memory_by_number``): a
    read that cannot be made now, 503 ``runner-unavailable``, as an
    ``ENOMEM`` under a read's address-space cap is (``reads.refusal_of``),
    its ``meta`` marked (``reads.OUT_OF_MEMORY``)."""
    from utk_curio.sandbox.reads import OUT_OF_MEMORY, ReadRefused

    return ReadRefused(
        503, "runner-unavailable", "The dataset's file could not be read now: out of memory", {OUT_OF_MEMORY: True},
    )


def _words_of(exc) -> str:
    """The words of the error *exc*, at most 200 characters, else its
    name."""
    return (str(exc).strip() or type(exc).__name__)[:200]


def dataset_count(values, options, folder):
    """The rows of the dataset file *values* holds, of the format ``format``
    names (``csv``, ``json`` or ``geojson``), counted as ``counts.counted``
    counts them, at most ``maxJsonBytes`` of its JSON read: answered
    ``{rows, features}``. A file that cannot be counted is refused as
    :func:`_the_files_own_answer` says."""
    from utk_curio.sandbox.reads import ReadRefused, counts

    most = options.get("maxJsonBytes")
    if not isinstance(most, int) or isinstance(most, bool) or most < 0:
        raise ReadRefused(400, "bad-read", "a count names the most JSON it reads")
    with _the_files_own_answer():
        rows, features = counts.counted(values[0], str(options.get("format") or ""), most)
    return {"rows": rows, "features": features}, []


def media_refs(values, options, folder):
    """The media URLs the rows of a saved output's data file, *values*' one
    file, hold, of the format ``format`` names: a JSON file's, parsed whole
    (``saved_rows.refs_in_json``), a dict or list output's the store keeps
    compressed (``json.zlib``), decompressed first up to
    ``json_zlib.MAX_JSON_BYTES``, or a Parquet file's, a batch of rows at a
    time (``saved_rows.refs_in_parquet``), answered as ``saved_rows.named``
    groups them, ``{folders, files}``. A file that does not read as its
    format is refused as :func:`_the_files_own_answer` says."""
    from utk_curio.sandbox.reads import ReadRefused
    from utk_curio.sandbox.util import saved_rows

    fmt = options.get("format")
    if fmt not in ("json", "json.zlib", "parquet"):
        raise ReadRefused(400, "bad-read", "a read of a saved output's media names its format")
    with _the_files_own_answer():
        if fmt == "json":
            refs = saved_rows.refs_in_json(values[0])
        elif fmt == "json.zlib":
            refs = saved_rows.refs_in_json(values[0], compressed=True)
        else:
            refs = saved_rows.refs_in_parquet(values[0], capped=False)
    return saved_rows.named(refs), []


def carry_paths(values, options, folder):
    """The carried Parquet table *values* holds, with each ``path`` value
    that lies in a run's own folder pointed at the same file of the folder
    of runs' folders ``keptFolder`` names, in the media folder of the
    account a copy goes into (``saved_rows.pointed``): written as
    ``paths.parquet`` a row group at a time (``saved_rows.write_pointed``),
    answered ``{"changed": true}``. A table whose paths change none of them,
    or that has no ``path`` column of text, is answered ``{"changed":
    false}`` with no file. A table that cannot be read is refused as
    :func:`_the_files_own_answer` says; a file of its own it cannot write,
    503 (``reads.written_now``)."""
    from utk_curio.sandbox.reads import ReadRefused, written_now
    from utk_curio.sandbox.util import saved_rows

    kept_folder = options.get("keptFolder")
    if not isinstance(kept_folder, str) or not os.path.isabs(kept_folder):
        raise ReadRefused(400, "bad-read", "a read that points a copy's paths names the folder they point into")
    with _the_files_own_answer():
        if not saved_rows.paths_to_point(values[0], kept_folder):
            return {"changed": False}, []
    with written_now():
        handle = open(os.path.join(folder, saved_rows.PATHS_FILE), "wb")
    try:
        with _the_files_own_answer():
            saved_rows.write_pointed(values[0], kept_folder, handle)
    finally:
        with written_now():
            handle.close()
    return {"changed": True}, [(saved_rows.PATHS_FILE, "application/vnd.apache.parquet")]


# The reads of a dataset's file the Data Catalog makes as it imports, saves,
# publishes, installs and copies one: its rows, the media URLs they hold,
# and a carried table's paths.
KINDS.update({
    "dataset.count": dataset_count,
    "media.refs": media_refs,
    "carry.paths": carry_paths,
})


def discovery_osm_layer(values, options, folder):
    """The OpenStreetMap layer file *values* holds, which Autark's loader
    wrote for a Discovery add, as the add keeps it
    (``osm_layers.layer_geojson``): its positions moved to WGS84 unless
    *options* says the service answered in longitude and latitude
    (``wgs84``), its numeric tags written as numbers."""
    from utk_curio.sandbox.reads import OSM_LAYER_FILE, osm_layers, written_now

    blob = osm_layers.layer_geojson(values[0], in_wgs84=bool(options.get("wgs84")))
    with written_now(), open(os.path.join(folder, OSM_LAYER_FILE), "wb") as target:
        target.write(blob)
    return None, [(OSM_LAYER_FILE, "application/geo+json")]


def discovery_gtfs(values, options, folder):
    """One table of a GTFS feed, *values*' one file, of the name *options*
    gives it (``name``), as the Data Catalog adds it (``gtfs.table``):
    written as Parquet and answered with ``layer`` true, its ``rows`` and
    whether it holds ``geometry``, points or lines; answered with ``layer``
    false and no file for a ``shapes.txt`` with no line of two points."""
    from utk_curio.sandbox.reads import GTFS_FILE, gtfs

    made = gtfs.table(values[0], str(options.get("name") or ""), folder, os.path.join(folder, GTFS_FILE))
    if made is None:
        return {"layer": False}, []
    rows, geometry = made
    return {"layer": True, "rows": rows, "geometry": geometry}, [(GTFS_FILE, "application/vnd.apache.parquet")]


def discovery_metadata(values, options, folder):
    """A Discovery collection's index, the first of *values*, with the
    metadata tables the rest of *values* hold joined on, written as the Data
    Catalog keeps it (``collection_index.joined_index``), of the resource
    *options* names: answered with whether it carries positions (``gps``)
    and what the collection's block says of its rows (``summary``)."""
    from utk_curio.sandbox.reads import INDEX_FILE, collection_index

    answer = collection_index.joined_index(values, options, os.path.join(folder, INDEX_FILE))
    return answer, [(INDEX_FILE, "application/vnd.apache.parquet")]


def discovery_json_lines(values, options, folder):
    """The next part of the rows of the JSON Lines file *values* holds, a
    Discovery source's, as Parquet (``json_lines.part``): the rows of its
    lines from *options*' byte ``offset`` on, the first of them line
    ``line`` + 1, up to the line that brings the part to ``rowsPerPart`` rows
    or to the rows of ``bytesPerPart`` bytes of lines, a line longer than
    ``maxLineBytes`` skipped, each line read as the resource's ``options``
    say (``json_rows.read_options``), the file named ``relpath`` where a line
    is skipped. Answered with the byte
    the next part starts at (``offset``, null at the end of the file), the
    last line read (``line``) and what the lines gave and skipped
    (``skipped``, ``json_lines.Skipped.as_json``, each reason and column by
    its place, ``json_lines.Places``); no file when they gave no row."""
    from utk_curio.sandbox.reads import JSON_LINES_FILE, json_lines, json_rows

    rows = json_rows.read_options(options.get("options") or {})
    max_line_bytes = int(options["maxLineBytes"])
    offset, line, skipped, written = json_lines.part(
        values[0], str(options.get("relpath") or ""), rows,
        os.path.join(folder, JSON_LINES_FILE), offset=int(options["offset"]), line=int(options["line"]),
        rows_per_part=int(options["rowsPerPart"]), bytes_per_part=int(options["bytesPerPart"]),
        max_line_bytes=max_line_bytes,
    )
    places = json_lines.Places.of(rows, max_line_bytes)
    answer = {"offset": offset, "line": line, "skipped": skipped.as_json(places)}
    return answer, ([(JSON_LINES_FILE, "application/vnd.apache.parquet")] if written else [])


def discovery_parquet_footer(values, options, folder):
    """What the footer of a remote Parquet file of *options*' ``size``
    bytes says, read from the bytes of its end *values* holds, the remote
    file's own from byte ``start`` on (``remote_parquet.footer``): its
    ``geo`` metadata, its rows' box columns (``covering``) and each row
    group's span and box (``groups``). Writes no file."""
    from utk_curio.sandbox.reads import remote_parquet

    return remote_parquet.footer(values[0], size=int(options["size"]), start=int(options["start"])), []


def discovery_parquet_rows(values, options, folder):
    """The rows of the remote GeoParquet files *options*' ``parts`` name, of
    the bytes of their footers and row groups *values* holds, that meet each
    part's area, written as GeoParquet (``remote_parquet.area_rows``):
    answered with the ``rows`` kept, the ``part`` whose ``geo`` metadata
    the file carries and the box of the rows kept (``extent``); no file
    when it kept none."""
    from utk_curio.sandbox.reads import AREA_FILE, remote_parquet

    answer = remote_parquet.area_rows(values, options, os.path.join(folder, AREA_FILE))
    return answer, ([(AREA_FILE, "application/vnd.apache.parquet")] if answer["rows"] else [])


# The reads of the files a Discovery job downloads, each with a node run's
# memory budget (``runner.RUN_BUDGET_READS``).
KINDS.update({
    "discovery.osm_layer": discovery_osm_layer,
    "discovery.gtfs": discovery_gtfs,
    "discovery.metadata": discovery_metadata,
    "discovery.json_lines": discovery_json_lines,
    "discovery.parquet_footer": discovery_parquet_footer,
    "discovery.parquet_rows": discovery_parquet_rows,
})


def map_tiles_open(values, options, folder):
    """What a node's output, *values*' one, is to a map drawn from map tiles:
    a raster's description, or the files the rows of a raster collection name
    (``reads/map_tiles.py``'s ``open_output``)."""
    from utk_curio.sandbox.reads import map_tiles

    return map_tiles.open_output(values, options, folder)


def map_tiles_files(values, options, folder):
    """The description of a raster collection's files side by side, from its
    index (``map_tiles.open_files``)."""
    from utk_curio.sandbox.reads import map_tiles

    return map_tiles.open_files(values, options, folder)


def map_tiles_overviews(values, options, folder):
    """The smaller copies a large source's tiles of a low zoom are drawn
    from, written as a TIFF (``map_tiles.build_overviews``)."""
    from utk_curio.sandbox.reads import map_tiles

    return map_tiles.build_overviews(values, options, folder)


def map_tiles_block(values, options, folder):
    """A block of map tiles, each written as a WebP
    (``map_tiles.read_block``)."""
    from utk_curio.sandbox.reads import map_tiles

    return map_tiles.read_block(values, options, folder)


# The reads map tiles are made with. A block and the overviews have a budget
# and a time limit of their own (``runner.READ_BUDGETS``).
KINDS.update({
    "map_tiles.open": map_tiles_open,
    "map_tiles.files": map_tiles_files,
    "map_tiles.overviews": map_tiles_overviews,
    "map_tiles.block": map_tiles_block,
})
