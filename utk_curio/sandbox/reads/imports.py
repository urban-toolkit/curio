"""Imported vector files as the Data Catalog keeps them: a GeoPackage's layers,
an OpenStreetMap extract's layers and a shapefile, each as Parquet, its
geometry in longitude and latitude (EPSG:4326). The reads ``import.gpkg``,
``import.osm_pbf`` and ``import.shapefile`` (``kinds.py``) make them, and the
backend's importers (``backend/app/datasets/install/``) take what they write.

A read of several layers writes them in one file (:func:`pack_layers`): a
line of JSON that lists each layer, then each layer's Parquet in that order,
which :func:`unpack_layers` reads back.

Each Parquet file and the file of layers are the read's own: an error of
their write that carries its number refuses the read as one that cannot be
made now, 503 (``reads.written_now``), while an error of the file imported
keeps its answer. A layer whose read meets an open that cannot be made now,
raised with its number (``reads.CANNOT_OPEN_NOW``), or raises
``MemoryError``, refuses the read the same way, and no layer of the file is
imported
(``test_an_import_whose_layer_cannot_be_read_now_answers_503_and_imports_nothing``,
``test_an_import_whose_layer_runs_out_of_memory_answers_503_and_imports_nothing``).
A layer whose read fails otherwise is left out, with a line in the log:
the ``except Exception`` of the layer loop in :func:`gpkg_layers` and in
:func:`osm_pbf_layers` takes every other error
(``test_an_import_whose_layer_does_not_read_for_another_reason_leaves_it_out``).
GDAL's errors carry no number, so a layer GDAL cannot read now, out of open
files or of memory inside GDAL, is left out too. An import that names the
file's source (``discoverySource``) records it on each layer it imports,
with the file's ``contentSha256``, and a later add of the same file from
that source, a refresh among them, or an import of the same bytes that
names a source then answers that the file is already present, by that
record, reading no layer (for a CSV: ``test_storage_sources.py``'s
``test_adding_it_again_is_the_same_dataset``, ``test_acquire.py``'s
``test_refresh_forces_a_fetch_and_reports_unchanged`` and
``test_remote_import_provenance.py``'s
``test_the_same_bytes_from_a_remote_origin_answer_with_the_first``).
"""
from __future__ import annotations

import json
import logging
import os
import shutil

logger = logging.getLogger(__name__)

#: The most bytes the list of a file of layers may take (:func:`unpack_layers`).
MAX_LIST_BYTES = 1 << 20


def _refused(message):
    """The refusal of an import, in the words a page shows."""
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(422, "not-importable", message)


def _out_of_memory(layer):
    """The refusal of an import whose read of its layer *layer* raised
    ``MemoryError``: a read that cannot be made now, 503
    ``runner-unavailable``, as an ``ENOMEM`` under a read's address-space
    cap is (``reads.refusal_of``)."""
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(503, "runner-unavailable", f"The layer {layer} could not be read now: out of memory")


def gpkg_layers(src, folder) -> list:
    """Each layer of the GeoPackage at *src* as Parquet in *folder*: a
    spatial layer as GeoParquet in EPSG:4326 (:func:`_to_wgs84`), an
    attribute-only table as plain Parquet, kept rather than dropped.
    ``[(name, file, features, has geometry)]``; a layer that holds no rows
    is left out, and so is one whose read fails, which the log names, but
    for an open that cannot be made now, raised with its number
    (``reads.CANNOT_OPEN_NOW``), which refuses the read 503
    (``reads.refusal_of``), and a ``MemoryError``, which refuses it 503 too
    (:func:`_out_of_memory`). Refused 422 when the file's layers cannot be
    listed, whatever ``geo_open.layers`` raises, or none of them is
    importable."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, geo_open, written_now

    try:
        listed = [(str(name), geom) for name, geom in geo_open.layers(src)]
    except Exception as exc:  # noqa: BLE001
        raise _refused("Could not read the GeoPackage file - it may be corrupt or not a valid .gpkg.") from exc

    layers = []
    for index, (name, geom_type) in enumerate(listed):
        try:
            frame = geo_open.vector(src, layer=name, engine="pyogrio")
        except Exception as exc:  # noqa: BLE001 - skip a single unreadable layer
            if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
                raise  # the read cannot be made now: no layer is imported
            if isinstance(exc, MemoryError):
                raise _out_of_memory(name) from exc
            logger.warning("Skipping unreadable GeoPackage layer %s", name, exc_info=True)
            continue
        if len(frame) == 0:
            continue
        # list_layers reports None for a table with no geometry column.
        has_geometry = geom_type is not None and hasattr(frame, "crs")
        if has_geometry:
            frame = _to_wgs84(frame, name)
        out = os.path.join(folder, f"layer-{index}.parquet")
        with written_now():
            frame.to_parquet(out)
        layers.append((name, out, int(len(frame)), bool(has_geometry)))

    if not layers:
        raise _refused("The GeoPackage contains no importable layers.")
    return layers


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


def osm_pbf_layers(src, folder) -> list:
    """Each non-empty layer of the OpenStreetMap extract at *src* (points,
    lines, multipolygons, ...) as GeoParquet in *folder*, declared in
    EPSG:4326 when GDAL names no coordinate system, as every OSM layer is.
    ``[(name, file, features, True)]``; a layer whose read fails is left
    out, with a debug line in the log, but an open that cannot be made now,
    or a ``MemoryError``, refuses the read 503, as it does in
    :func:`gpkg_layers`. Refused 422
    when the file's layers cannot be listed, whatever ``geo_open.layers``
    raises, or no layer has features."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, geo_open, written_now

    try:
        names = [name for name, _geom in geo_open.layers(src)]
    except Exception as exc:  # noqa: BLE001
        raise _refused(
            "Could not read the OSM PBF file - it may be corrupt or not a valid OpenStreetMap PBF extract."
        ) from exc

    layers = []
    for index, name in enumerate(names):
        try:
            gdf = geo_open.vector(src, layer=name, engine="pyogrio")
        except Exception as exc:  # noqa: BLE001 - skip a single unreadable layer
            if isinstance(exc, OSError) and exc.errno in CANNOT_OPEN_NOW:
                raise  # the read cannot be made now: no layer is imported
            if isinstance(exc, MemoryError):
                raise _out_of_memory(name) from exc
            logger.debug("Skipping unreadable OSM layer %s", name, exc_info=True)
            continue
        if len(gdf) == 0:
            continue
        if gdf.crs is None:
            gdf = geo_open.with_crs(gdf, "EPSG:4326")
        out = os.path.join(folder, f"layer-{index}.parquet")
        with written_now():
            gdf.to_parquet(out)
        layers.append((name, out, int(len(gdf)), True))

    if not layers:
        raise _refused("The OSM PBF extract contains no importable features.")
    return layers


def shapefile_parquet(shp, dest) -> int:
    """The shapefile at *shp*, with the ``.dbf`` and ``.shx`` beside it and
    its ``.prj`` and ``.cpg`` when they are there, as GeoParquet in EPSG:4326
    at *dest*; how many features it holds."""
    from utk_curio.sandbox.reads import geo_open, written_now

    frame = geo_open.vector(shp)
    if frame.crs is not None and frame.crs.to_epsg() != 4326:
        frame = geo_open.in_crs(frame, 4326)
    with written_now():
        frame.to_parquet(dest)
    return int(len(frame))


def pack_layers(layers, path) -> None:
    """Write *layers*, ``[(name, file, features, has geometry)]``, into the
    one file *path*: a line of JSON that lists each layer's ``name``, the
    ``bytes`` of its file, its ``features`` and whether it has a
    ``geometry``, then each file's bytes in that order. Each file is
    removed once it is in. Every one of these files is the read's own
    (``reads.written_now``)."""
    from utk_curio.sandbox.reads import written_now

    with written_now():
        listing = [
            {"name": str(name), "bytes": os.path.getsize(file), "features": int(features), "geometry": bool(geometry)}
            for name, file, features, geometry in layers
        ]
        with open(path, "wb") as target:
            target.write(json.dumps(listing).encode("utf-8") + b"\n")
            for _name, file, _features, _geometry in layers:
                with open(file, "rb") as source:
                    shutil.copyfileobj(source, target, 1 << 20)
                os.remove(file)


def unpack_layers(path) -> list:
    """The layers :func:`pack_layers` wrote into the file at *path*:
    ``[(name, Parquet bytes, features, has geometry)]``. Raises
    ``ValueError`` for a file that is not one: a list longer than
    :data:`MAX_LIST_BYTES` or not of layers, or sizes that do not add up to
    the file's."""
    with open(path, "rb") as source:
        size = os.fstat(source.fileno()).st_size
        line = source.readline(MAX_LIST_BYTES + 1)
        if not line.endswith(b"\n"):
            raise ValueError("the converted file's list of layers is cut short or too long")
        listing = json.loads(line)
        if not isinstance(listing, list) or not all(_a_layer(entry) for entry in listing):
            raise ValueError("the converted file does not list its layers")
        if sum(entry["bytes"] for entry in listing) != size - len(line):
            raise ValueError("the converted file's layers do not add up to its size")
        return [
            (entry["name"], source.read(entry["bytes"]), entry["features"], entry["geometry"])
            for entry in listing
        ]


def _a_layer(entry) -> bool:
    """Whether *entry* of a list of layers names one, as
    :func:`pack_layers` writes it."""
    return (
        isinstance(entry, dict) and isinstance(entry.get("name"), str)
        and type(entry.get("bytes")) is int and entry["bytes"] >= 0
        and type(entry.get("features")) is int and entry["features"] >= 0
        and type(entry.get("geometry")) is bool
    )
