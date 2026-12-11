"""Imported vector files as the Data Catalog keeps them: a GeoPackage's layers,
an OpenStreetMap extract's layers and a shapefile, each as Parquet, its
geometry in longitude and latitude (EPSG:4326). The reads ``import.gpkg``,
``import.osm_pbf`` and ``import.shapefile`` (``kinds.py``) make them, and the
backend's importers (``backend/app/datasets/install/``) take what they write.

A read of several layers writes them in one file (:func:`pack_layers`): a
line of JSON that lists each layer and names the layers the read left out,
then each layer's Parquet in that order, which :func:`unpack_layers` reads
back.

Each Parquet file and the file of layers are the read's own: an error of
their write that carries its number refuses the read as one that cannot be
made now, 503 (``reads.written_now``), while an error of the file imported
keeps its answer. A layer whose read meets an open that cannot be made now,
raised with its number (``reads.CANNOT_OPEN_NOW``), or runs out of memory,
refuses the read the same way, and no layer of the file is imported
(``test_an_import_whose_layer_cannot_be_read_now_answers_503_and_imports_nothing``,
``test_an_import_whose_layer_runs_out_of_memory_answers_503_and_imports_nothing``):
out of memory is Python's ``MemoryError``, Arrow's among them, or GDAL's
own, ``CPLE_OutOfMemoryError`` (:func:`_ran_out_of_memory`). So does a
layer that runs out of memory as it is put in longitude and latitude or
written as Parquet
(``test_an_import_whose_layer_runs_out_of_memory_as_it_is_imported_answers_503_and_imports_nothing``),
and so does a shapefile that runs out of memory as it is read, put in
longitude and latitude or written as Parquet (:func:`shapefile_parquet`;
``test_a_shapefile_import_that_runs_out_of_memory_answers_503_and_imports_nothing``).
A layer whose read fails otherwise is left out, with a line in the log:
the ``except Exception`` of the layer loop in :func:`gpkg_layers` and in
:func:`osm_pbf_layers` takes every other error
(``test_an_import_whose_layer_does_not_read_for_another_reason_leaves_it_out``).
GDAL's errors carry no number, so a layer GDAL cannot open now, out of
open files, is left out too. A file none of whose layers is imported is
refused 422, in words that name the layers left out when there are any
(:func:`left_out_named`;
``test_an_import_none_of_whose_layers_can_be_read_is_refused_in_words_that_name_them``).
The read names the layers it left out, and
the Data Catalog's import of such a file records no ``contentSha256`` of
it, so a later import of the file, or an add of it from its source, reads
it again (``mutations._as_imported``;
``test_an_import_that_leaves_a_layer_out_names_it_and_a_later_import_reads_the_file_again``).
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil

from utk_curio.common import json_text

logger = logging.getLogger(__name__)

#: The most bytes the list of a file of layers may take (:func:`unpack_layers`).
MAX_LIST_BYTES = 1 << 20

#: The most names of the layers a read left out that words name; they count
#: the others (:func:`left_out_named`).
NAMED_LAYERS = 10


def _refused(message):
    """The refusal of an import, in the words a page shows."""
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(422, "not-importable", message)


def left_out_named(left_out) -> str:
    """The words that name the layers *left_out*, which could not be read:
    ``the layer a``, or ``the layers a, b``, the first :data:`NAMED_LAYERS`
    of them and how many more
    (``test_the_words_that_name_the_layers_left_out_name_ten_and_count_the_others``).
    The refusal of a file none of whose layers is imported says them
    (:func:`_none_imported`), and so does the note of an import that left
    them out (``mutations._left_out_note``)."""
    named = ", ".join(str(name) for name in left_out[:NAMED_LAYERS])
    if len(left_out) > NAMED_LAYERS:
        named += f" and {len(left_out) - NAMED_LAYERS} more"
    return f"the layer {named}" if len(left_out) == 1 else f"the layers {named}"


def _none_imported(said, left_out):
    """The refusal of an import none of whose layers is imported, 422 in the
    words *said*, then those that name the layers it left out, *left_out*,
    when there are any (:func:`left_out_named`)."""
    if not left_out:
        return _refused(f"{said}.")
    return _refused(f"{said}: {left_out_named(left_out)} could not be read.")


def _out_of_memory(layer, doing="read"):
    """The refusal of an import whose layer *layer*, or with None its
    shapefile, ran out of memory (:func:`_ran_out_of_memory`) as it was
    *doing*: ``read``, or ``imported``, put in longitude and latitude or
    written as Parquet. A read that cannot be made now, 503
    ``runner-unavailable``, as an ``ENOMEM`` under a read's address-space
    cap is (``reads.refusal_of``)."""
    from utk_curio.sandbox.reads import ReadRefused

    what = "The shapefile" if layer is None else f"The layer {layer}"
    return ReadRefused(503, "runner-unavailable", f"{what} could not be {doing} now: out of memory")


def _ran_out_of_memory(exc) -> bool:
    """Whether *exc*, or an error it was raised from or while handling,
    ran out of memory: Python's ``MemoryError``, Arrow's among them, or
    GDAL's own, ``CPLE_OutOfMemoryError``, which pyogrio raises an error of
    its own while handling (``raise ... from None`` keeps it as its
    context). GDAL's is told by its name, as each binding of GDAL names
    it. The reads of a dataset's file ask it too
    (``kinds._the_files_own_answer``)."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, MemoryError) or type(exc).__name__ == "CPLE_OutOfMemoryError":
            return True
        exc = exc.__cause__ or exc.__context__
    return False


@contextlib.contextmanager
def _imported_in_memory(layer):
    """A block that puts the layer *layer*, or with None a shapefile, in
    longitude and latitude and writes it as Parquet: an error of it that ran
    out of memory (:func:`_ran_out_of_memory`) refuses the read 503
    (:func:`_out_of_memory`); any other is raised as it is."""
    try:
        yield
    except Exception as exc:
        if _ran_out_of_memory(exc):
            raise _out_of_memory(layer, "imported") from exc
        raise


def gpkg_layers(src, folder) -> tuple:
    """Each layer of the GeoPackage at *src* as Parquet in *folder*: a
    spatial layer as GeoParquet in EPSG:4326 (:func:`_to_wgs84`), an
    attribute-only table as plain Parquet, kept rather than dropped.
    ``([(name, file, features, has geometry)], [name left out])``: a layer
    that holds no rows is not imported, and one whose read fails is left
    out, which the log names, and named among those left out, but for an
    open that cannot be made now, raised with its number
    (``reads.CANNOT_OPEN_NOW``), which refuses the read 503
    (``reads.refusal_of``), and a read, a move to longitude and latitude or
    a write that runs out of memory, which refuses it 503 too
    (:func:`_out_of_memory`). Refused 422 when the file's layers cannot be
    listed, whatever ``geo_open.layers`` raises, or none of them is
    importable, in words that name those left out (:func:`_none_imported`)."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, geo_open, written_now

    try:
        listed = [(str(name), geom) for name, geom in geo_open.layers(src)]
    except Exception as exc:  # noqa: BLE001
        raise _refused("Could not read the GeoPackage file - it may be corrupt or not a valid .gpkg.") from exc

    layers, left_out = [], []
    for index, (name, geom_type) in enumerate(listed):
        try:
            frame = geo_open.vector(src, layer=name, engine="pyogrio")
        except Exception as exc:  # noqa: BLE001 - leave out a single unreadable layer
            if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
                raise  # the read cannot be made now: no layer is imported
            if _ran_out_of_memory(exc):
                raise _out_of_memory(name) from exc
            logger.warning("Skipping unreadable GeoPackage layer %s", name, exc_info=True)
            left_out.append(name)
            continue
        if len(frame) == 0:
            continue
        # list_layers reports None for a table with no geometry column.
        has_geometry = geom_type is not None and hasattr(frame, "crs")
        out = os.path.join(folder, f"layer-{index}.parquet")
        with _imported_in_memory(name):
            if has_geometry:
                frame = _to_wgs84(frame, name)
            with written_now():
                frame.to_parquet(out)
        layers.append((name, out, int(len(frame)), bool(has_geometry)))

    if not layers:
        raise _none_imported("The GeoPackage contains no importable layers", left_out)
    return layers, left_out


def _to_wgs84(gdf, layer_name: str):
    """Reproject *gdf* to EPSG:4326, or declare it when it says nothing.

    Declaring a coordinate system on a layer that already has one is a
    relabel, not a transform, so the two cases are kept strictly apart:
    declare only when ``crs is None``. Relabelling a layer authored in
    another system would move it to a different place on Earth.
    """
    from utk_curio.sandbox.reads import geo_open

    if gdf.crs is None:
        logger.info("GeoPackage layer %s declares no CRS; assuming EPSG:4326", layer_name)
        return geo_open.with_crs(gdf, "EPSG:4326")
    try:
        already = gdf.crs.to_epsg() == 4326
    except Exception:  # noqa: BLE001
        # An exotic CRS with no EPSG code still reprojects.
        already = False
    return gdf if already else geo_open.in_crs(gdf, "EPSG:4326")


def osm_pbf_layers(src, folder) -> tuple:
    """Each non-empty layer of the OpenStreetMap extract at *src* (points,
    lines, multipolygons, ...) as GeoParquet in *folder*, declared in
    EPSG:4326 when GDAL names no coordinate system, as every OSM layer is.
    ``([(name, file, features, True)], [name left out])``: a layer whose
    read fails is left out, with a debug line in the log, and named among
    those left out, but an open that cannot be made now, or a read, a
    declaration or a write that runs out of memory, refuses the read 503,
    as it does in :func:`gpkg_layers`. Refused 422 when the file's layers
    cannot be listed, whatever ``geo_open.layers`` raises, or no layer has
    features, in words that name those left out (:func:`_none_imported`)."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, geo_open, written_now

    try:
        names = [name for name, _geom in geo_open.layers(src)]
    except Exception as exc:  # noqa: BLE001
        raise _refused(
            "Could not read the OSM PBF file - it may be corrupt or not a valid OpenStreetMap PBF extract."
        ) from exc

    layers, left_out = [], []
    for index, name in enumerate(names):
        try:
            gdf = geo_open.vector(src, layer=name, engine="pyogrio")
        except Exception as exc:  # noqa: BLE001 - leave out a single unreadable layer
            if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
                raise  # the read cannot be made now: no layer is imported
            if _ran_out_of_memory(exc):
                raise _out_of_memory(name) from exc
            logger.debug("Skipping unreadable OSM layer %s", name, exc_info=True)
            left_out.append(name)
            continue
        if len(gdf) == 0:
            continue
        out = os.path.join(folder, f"layer-{index}.parquet")
        with _imported_in_memory(name):
            if gdf.crs is None:
                gdf = geo_open.with_crs(gdf, "EPSG:4326")
            with written_now():
                gdf.to_parquet(out)
        layers.append((name, out, int(len(gdf)), True))

    if not layers:
        raise _none_imported("The OSM PBF extract contains no importable features", left_out)
    return layers, left_out


def shapefile_parquet(shp, dest) -> int:
    """The shapefile at *shp*, with the ``.dbf`` and ``.shx`` beside it and
    its ``.prj`` and ``.cpg`` when they are there, as GeoParquet in EPSG:4326
    at *dest*; how many features it holds. A read, a move to longitude and
    latitude or a write that runs out of memory refuses the read 503, as a
    GeoPackage's layer does (:func:`_out_of_memory`); any other error of its
    read is raised as it is."""
    from utk_curio.sandbox.reads import geo_open, written_now

    try:
        frame = geo_open.vector(shp)
    except Exception as exc:  # noqa: BLE001 - only running out of memory is answered here
        if _ran_out_of_memory(exc):
            raise _out_of_memory(None) from exc
        raise
    with _imported_in_memory(None):
        if frame.crs is not None and frame.crs.to_epsg() != 4326:
            frame = geo_open.in_crs(frame, 4326)
        with written_now():
            frame.to_parquet(dest)
    return int(len(frame))


def pack_layers(layers, left_out, path) -> None:
    """Write *layers*, ``[(name, file, features, has geometry)]``, into the
    one file *path*: a line of JSON whose ``layers`` lists each layer's
    ``name``, the ``bytes`` of its file, its ``features`` and whether it
    has a ``geometry``, and whose ``leftOut`` names the layers *left_out*,
    then each file's bytes in that order. Each file is removed once it is
    in. Every one of these files is the read's own
    (``reads.written_now``)."""
    from utk_curio.sandbox.reads import written_now

    with written_now():
        listing = [
            {"name": str(name), "bytes": os.path.getsize(file), "features": int(features), "geometry": bool(geometry)}
            for name, file, features, geometry in layers
        ]
        with open(path, "wb") as target:
            head = {"layers": listing, "leftOut": [str(name) for name in left_out]}
            target.write(json.dumps(head).encode("utf-8") + b"\n")
            for _name, file, _features, _geometry in layers:
                with open(file, "rb") as source:
                    shutil.copyfileobj(source, target, 1 << 20)
                os.remove(file)


def unpack_layers(path) -> tuple:
    """The layers :func:`pack_layers` wrote into the file at *path*, and
    the names of those it left out: ``([(name, Parquet bytes, features,
    has geometry)], [name left out])``. Raises ``ValueError`` for a file
    that is not one: a list longer than :data:`MAX_LIST_BYTES` or not of
    layers and names, or sizes that do not add up to the file's."""
    with open(path, "rb") as source:
        size = os.fstat(source.fileno()).st_size
        line = source.readline(MAX_LIST_BYTES + 1)
        if not line.endswith(b"\n"):
            raise ValueError("the converted file's list of layers is cut short or too long")
        head = json_text.loads(line)
        if not _a_listing(head):
            raise ValueError("the converted file does not list its layers")
        listing = head["layers"]
        if sum(entry["bytes"] for entry in listing) != size - len(line):
            raise ValueError("the converted file's layers do not add up to its size")
        return [
            (entry["name"], source.read(entry["bytes"]), entry["features"], entry["geometry"])
            for entry in listing
        ], list(head["leftOut"])


def _a_listing(head) -> bool:
    """Whether *head*, the first line of a file of layers, lists its layers
    and names those left out, as :func:`pack_layers` writes it."""
    return (
        isinstance(head, dict)
        and isinstance(head.get("layers"), list) and all(_a_layer(entry) for entry in head["layers"])
        and isinstance(head.get("leftOut"), list) and all(isinstance(name, str) for name in head["leftOut"])
    )


def _a_layer(entry) -> bool:
    """Whether *entry* of a list of layers names one, as
    :func:`pack_layers` writes it."""
    return (
        isinstance(entry, dict) and isinstance(entry.get("name"), str)
        and type(entry.get("bytes")) is int and entry["bytes"] >= 0
        and type(entry.get("features")) is int and entry["features"] >= 0
        and type(entry.get("geometry")) is bool
    )
