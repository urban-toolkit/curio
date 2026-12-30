"""Where the sandbox and the backend open a raster or a dataset's file, an
image, a video or a recording, or build a coordinate system from what a file
says: these functions alone.

Node code's helpers, a node run's inputs and each kind of read
(``reads/kinds.py``) open through them. In a server whose isolation is on,
the sandbox's or the backend's, a function of a kind :data:`IN_A_CHILD` names
raises :class:`ReadInAChild` instead of opening, and the route makes that
read in a process of its own (``reads.read``). Everywhere else, in a node
run's child, in a read's child and in a server whose isolation is off, each
function opens as it always did.

A server marks itself as it starts (:func:`mark_server`): the sandbox's
routes and the backend's app factory, each with what says whether its
isolation is on.

A coordinate system an authority code names (:func:`authority_crs`), as a
layer's value names its own, what the page places a layer in one on the map
by (:func:`authority_crs_on_the_map`), and the transform between two of
Curio's own (:func:`autark_workspace_to_wgs84`) read no file, and are built
in any process.

Curio's own code writes a raster through :func:`copy_raster`,
:func:`copy_with_levels` and :func:`new_geotiff` alone (:func:`raster` opens
one to read only): each
writes a GeoTIFF into a file of its own making and checks it whole as the
write ends (:func:`whole_geotiff`), since GDAL writes the last part of a
GeoTIFF as it closes the file and raises nothing when that write fails. A
raster a node returns is checked before it is stored, by reading it alone
(:func:`refuse_cut_geotiff`).

The JSON of a node's list or dict output is parsed by ``util/parsers.py``
and by the JSON reads of ``reads/kinds.py``, a saved output's rows the read
``media.refs`` reads among them (``util/saved_rows.py``), each after
:func:`require` of the kind ``json``, and, up to 1 MiB, by
``util/staging.py`` to tell an
outputs wrapper (``staging.WRAPPER_PARSED_HERE``). A GeoJSON dataset the
read ``dataset.count`` counts is parsed after it too (``reads/counts.py``).
Only the sandbox's own isolation holds the parse :func:`require` marks to a
read's process (:data:`SANDBOX_ONLY`).
"""
from __future__ import annotations

import contextlib
import math
import os
import struct
import threading

#: The kinds of read a server whose isolation is on makes in a child only:
#: rasters, bundles, whose parts can be rasters, geo tables, vector files,
#: coordinate systems built from what a file names, the JSON of a node's
#: list or dict output, and images, videos and recordings.
IN_A_CHILD = frozenset({"raster", "bundle", "geoframe", "vector", "crs", "json", "media"})

#: The kinds of :data:`IN_A_CHILD` that only the sandbox's isolation makes
#: in a child only: the JSON of a node's output. Of a dataset saved from
#: one, the backend's preview and zip are reads of the sandbox
#: (``json.preview``, which hands it a page of at most 16 MiB, and
#: ``bundle.zip``), its row count is the read ``dataset.count``, which reads
#: the dataset's bytes alone (``common/json_bytes.json_items``), and the
#: media URLs its rows hold are the read ``media.refs``.
SANDBOX_ONLY = frozenset({"json"})

#: The coordinate system autk-db keeps every layer in (World Mercator).
AUTARK_WORKSPACE_CRS = "EPSG:3395"


class ReadInAChild(BaseException):
    """A read of *kind* asked of a server whose isolation is on, which makes
    it in a process of its own.

    Not an ``Exception``: a handler that turns each ``Exception`` into an
    answer of its own passes it on to the route that sends the read to a
    child, and a read nothing sends there fails instead of being made."""

    def __init__(self, kind: str):
        super().__init__(f"a read of a {kind} is made in a process of its own")
        self.kind = kind


_servers: dict = {}
_servers_lock = threading.Lock()


def mark_server(name: str, isolation_on) -> None:
    """Mark this process as the server *name*, whose isolation is on while
    ``isolation_on()`` says so."""
    with _servers_lock:
        _servers[name] = isolation_on


def in_a_child_only(kind: str) -> bool:
    """Whether a read of *kind* is made in a child only, here: while the
    isolation of a server this process is says so, the sandbox's alone for
    a kind :data:`SANDBOX_ONLY` names."""
    if kind not in IN_A_CHILD:
        return False
    with _servers_lock:
        marks = [mark for name, mark in _servers.items() if name == "sandbox" or kind not in SANDBOX_ONLY]
    return any(isolation_on() for isolation_on in marks)


def require(kind: str) -> None:
    """Raise :class:`ReadInAChild` for a read of *kind* that this process
    makes in a child only (:func:`in_a_child_only`)."""
    if in_a_child_only(kind):
        raise ReadInAChild(kind)


def raster(path, **options):
    """The raster at *path*, opened with rasterio to read: a mode other than
    ``"r"`` is refused, since a raster is written by :func:`copy_raster` or
    :func:`new_geotiff` alone. One whose tags name the file its smaller
    copies are in (GDAL's domain ``OVERVIEWS``) is opened with none of them,
    so it is its own cells at any size it is read at."""
    if options.get("mode", "r") != "r":
        raise ValueError("geo_open.raster opens a raster to read; copy_raster or new_geotiff writes one")
    require("raster")
    import rasterio

    dataset = rasterio.open(path, **options)
    if not dataset.tags(ns="OVERVIEWS"):
        return dataset
    dataset.close()
    return rasterio.open(path, **{**options, "overview_level": "NONE"})


def files_of(dataset) -> list:
    """The files the open raster *dataset* is read from, as GDAL lists them:
    its own first, then those a VRT reads and those that lie beside it. Of
    one opened with none of its smaller copies (:func:`raster`) GDAL lists
    its own file alone, so that one is opened once more as it is, for the
    list and for none of its cells."""
    files = dataset.files
    if len(files) > 1 or not dataset.tags(ns="OVERVIEWS"):
        return files
    require("raster")
    import rasterio
    from rasterio.errors import RasterioIOError

    with contextlib.suppress(RasterioIOError):
        with rasterio.open(dataset.name) as as_it_is:
            files = as_it_is.files
    return files


def copy_raster(dataset, path, *, made=None, numbers=None, **options) -> None:
    """Write the open raster *dataset* to *path* as a GeoTIFF with GDAL, its
    creation options as *options* name them, checked whole as the write
    ends (:func:`_written_whole`). *made*, when given, is a descriptor open
    on the empty file at *path* its caller made to be written; else that
    file is made here."""
    if options.setdefault("driver", "GTiff") != "GTiff":
        raise ValueError("copy_raster writes a GeoTIFF")
    require("raster")
    import rasterio.shutil

    _written_whole(path, lambda: rasterio.shutil.copy(dataset, path, **options), made=made, numbers=numbers)


def new_geotiff(path, cells, *, descriptions=(), tags=None, numbers=None, **profile) -> None:
    """Write *cells*, an array of bands, rows and columns, to *path* as a new
    GeoTIFF with rasterio, its size, number type, coordinate system,
    transform, nodata and creation options as *profile* names them, each
    band described by its entry of *descriptions* that is not None, and the
    dataset's *tags* set when given: checked whole as the write ends
    (:func:`_written_whole`)."""
    require("raster")
    import rasterio

    _written_whole(
        path, lambda: _filled(rasterio.open(path, "w", driver="GTiff", **profile), cells, descriptions, tags),
        made=None, numbers=numbers,
    )


def _filled(target, cells, descriptions, tags) -> None:
    """Write *cells* into *target*, a new raster open to write, each band
    described by its entry of *descriptions* that is not None and the
    dataset's *tags* set when given, then close it (:func:`new_geotiff`)."""
    with target:
        target.write(cells)
        for index, description in enumerate(descriptions, start=1):
            if description is not None:
                target.set_band_description(index, description)
        if tags is not None:
            target.update_tags(**tags)


#: How many bytes :func:`_why_gdal_stopped` writes past the end of a file
#: GDAL's write stopped in.
_PROBE_BYTES = 64 * 1024


def _written_whole(path, write, *, made, numbers) -> None:
    """Have *write* write the GeoTIFF at *path* with GDAL, into the file
    open as *made*, or into one made here (a file already at *path*
    removed first, as GDAL's own write replaces it), and leave it there only
    once it holds every block whole (:func:`whole_geotiff`): GDAL writes the
    last part of a GeoTIFF as it closes the file, and raises nothing when
    that write fails.

    A write that fails raises ``codec.TableNotWritten`` for an error of
    *numbers* (``codec.NOT_KEPT_NOW`` when None), the error
    :func:`_why_gdal_stopped` finds, as a table's write does; else the
    write's own error, or, for a file GDAL left cut short or one that does
    not read back, ``codec.RasterNotWhole``. A write that fails leaves no
    file."""
    from utk_curio.sandbox.util import codec

    numbers = codec.NOT_KEPT_NOW if numbers is None else numbers
    if made is None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666)
        except OSError as unmade:
            if unmade.errno not in numbers:
                raise
            raise codec.TableNotWritten(unmade.errno, os.strerror(unmade.errno)) from unmade
    else:
        fd = made
    try:
        try:
            try:
                write()
            except Exception as unwritten:
                number = _why_gdal_stopped(fd, numbers)
                if number is None:
                    raise
                raise codec.TableNotWritten(number, os.strerror(number)) from unwritten
            try:
                whole = whole_geotiff(path)
            except OSError:
                # A file whose read back fails is not whole either.
                whole = False
            if not whole:
                number = _why_gdal_stopped(fd, numbers)
                if number is not None:
                    raise codec.TableNotWritten(number, os.strerror(number))
                raise codec.RasterNotWhole()
        finally:
            # Closed before a failed write's file is removed: Windows removes
            # no file a descriptor holds open.
            if made is None:
                os.close(fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        raise


def _why_gdal_stopped(fd, numbers):
    """The error of *numbers* a write by GDAL into the file open as *fd*
    stopped for, or None.

    GDAL raises a failed write with a message alone (``CPLE_FileIOError``,
    "I/O error"), the C library's error number nowhere in it, and a write
    that fails as it closes the file it raises not at all
    (:func:`whole_geotiff` finds that one). Either way its file, which GDAL
    removes when it raises, is still open here at the size GDAL reached, so
    a write of :data:`_PROBE_BYTES` past its end fails for that same error
    now when GDAL stopped out of room, past a quota, or within that many
    bytes of the largest file the process may write. The file is one its
    write made (:func:`_written_whole`): no other file is written to.
    """
    zeros = memoryview(bytes(_PROBE_BYTES))
    try:
        end = os.fstat(fd).st_size
        written = 0
        while written < len(zeros):
            count = _write_at(fd, zeros[written:], end + written)
            if not count:
                return None
            written += count
    except OSError as stopped:
        return stopped.errno if stopped.errno in numbers else None
    return None


#: The tags of a TIFF directory that say where each block of its image
#: starts in the file (StripOffsets, TileOffsets), and how many bytes each
#: holds (StripByteCounts, TileByteCounts).
_BLOCK_OFFSETS = (273, 324)
_BLOCK_SIZES = (279, 325)

#: The number types those tags are written in, by their TIFF type, as
#: libtiff reads them: BYTE, SHORT, LONG, SBYTE, SSHORT, SLONG, LONG8 and
#: SLONG8.
_COUNT_TYPES = {1: "u1", 3: "u2", 4: "u4", 6: "i1", 8: "i2", 9: "i4", 16: "u8", 17: "i8"}

#: The bytes a value of each TIFF type takes, by its type: what places a
#: tag's values in the file once they do not fit its entry.
_TYPE_BYTES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}

#: The most entries a TIFF directory holds, as libtiff reads one, and the
#: most directories :func:`whole_geotiff` reads of a file.
_MAX_ENTRIES = 4096
_MAX_DIRECTORIES = 65536

#: How many blocks :func:`whole_geotiff` reads the places of at a time.
_BLOCKS_AT_A_TIME = 65536

#: The most directory entries, and the most blocks, :func:`whole_geotiff`
#: reads of one file in all: past either it judges no more of the file, so
#: a file of many directories, or of directories that name the same bytes
#: again, takes no longer to judge than one of a few million blocks.
_MOST_ENTRIES = 1 << 20
_MOST_BLOCKS = 1 << 24


class _Unreadable(Exception):
    """A part of a TIFF file :func:`whole_geotiff` reads that is not there,
    or not what a TIFF holds."""


def whole_geotiff(path, *, sparse_ok=False) -> bool:
    """Whether the GeoTIFF at *path* holds each block its image directories
    name: read from the file's own bytes, its directories followed from its
    header, each one's block offsets and sizes read, a few at a time, and
    nothing written.

    The file must have a directory that names its blocks, each directory's
    entries and the values they place in the file must lie within it, and
    each block must end within the file and have an offset and a size,
    neither zero, as GDAL writes every block of a file it writes without
    ``SPARSE_OK``. With *sparse_ok*, a block with neither an offset nor a
    size is one never written, as a sparse GeoTIFF leaves it (GDAL's
    ``SPARSE_OK=TRUE``, a COG writer, another tool), a directory that names
    its blocks' offsets alone has each of them within the file, and only
    the values of the offsets and sizes are looked for in the file; a block
    with one of an offset and a size alone is cut short. A file whose
    header, a directory or an array of offsets or sizes is not within it,
    or does not read, is not whole. A file's directories are judged in
    order until one would take the blocks judged past :data:`_MOST_BLOCKS`,
    or the entries read past :data:`_MOST_ENTRIES`; it and the rest are not
    judged, so an image of more blocks than that is not judged at all. An
    error of the file's open or read is raised."""
    require("raster")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        size = os.fstat(fd).st_size
        judged = 0
        for offsets, sizes in _image_directories(fd, size, sparse_ok):
            judged += offsets[3]
            if judged > _MOST_BLOCKS:
                break
            if not _blocks_within(fd, size, offsets, sizes, sparse_ok):
                return False
        return True
    except _Unreadable:
        return False
    finally:
        os.close(fd)


def _read(fd, size, at, count):
    """*count* bytes of the file open as *fd*, of *size* bytes, at *at*."""
    if at < 0 or count < 0 or at + count > size:
        raise _Unreadable(f"{count} bytes at {at} of a file of {size}")
    data = _read_at(fd, count, at)
    if len(data) != count:
        raise _Unreadable(f"{count} bytes at {at} read short")
    return data


def _read_at(fd, count, at):
    """Up to *count* bytes of the descriptor *fd* from *at*, read as
    ``media._read_at`` reads them: by a positioned read where the system has
    one, else by a seek and a read, as on Windows, whose Python has no
    ``os.pread``. The descriptor is one call's own, so nothing moves it
    between the two."""
    if hasattr(os, "pread"):
        return os.pread(fd, count, at)
    os.lseek(fd, at, os.SEEK_SET)
    return os.read(fd, count)


def _write_at(fd, data, at):
    """How many bytes of *data* a write to the descriptor *fd* at *at*
    wrote: by a positioned write where the system has one, else by a seek
    and a write, as on Windows, whose Python has no ``os.pwrite``. The
    descriptor is one call's own, so nothing moves it between the two."""
    if hasattr(os, "pwrite"):
        return os.pwrite(fd, data, at)
    os.lseek(fd, at, os.SEEK_SET)
    return os.write(fd, data)


def _image_directories(fd, size, sparse_ok):
    """Each image directory's ``(offsets, sizes)`` of the TIFF open as *fd*,
    of *size* bytes, each ``(byte order, BigTIFF, type, count, value field)``
    as its entry holds it. A directory that names neither is skipped. One
    that names its sizes alone is not whole; one that names its offsets
    alone is not whole either, but with *sparse_ok*, where its sizes are
    None. Raises :class:`_Unreadable` for a header or a directory that does
    not read, an entry's values past the file's end (but with
    *sparse_ok*), or a file with no directory that names its blocks. Reads
    no directory past its first
    :data:`_MOST_ENTRIES` entries in all."""
    head = _read(fd, size, 0, 8)
    order = {b"II": "<", b"MM": ">"}.get(head[:2])
    if order is None:
        raise _Unreadable("no TIFF byte order")
    magic = struct.unpack(order + "H", head[2:4])[0]
    if magic == 42:
        big, at = False, struct.unpack(order + "I", head[4:8])[0]
    elif magic == 43:
        width, zero, at = struct.unpack(order + "HHQ", _read(fd, size, 4, 12))
        if (width, zero) != (8, 0):
            raise _Unreadable("no BigTIFF header")
        big = True
    else:
        raise _Unreadable("no TIFF magic number")
    count_format, entry_size, place_format = (order + "Q", 20, order + "Q") if big else (order + "H", 12, order + "I")
    count_size, place_size = struct.calcsize(count_format), struct.calcsize(place_format)
    if not at:
        raise _Unreadable("no directory")
    seen = set()
    images = read = 0
    # A chain that comes back to a directory read before ends there.
    while at and at not in seen and len(seen) < _MAX_DIRECTORIES:
        seen.add(at)
        entries = struct.unpack(count_format, _read(fd, size, at, count_size))[0]
        if entries > _MAX_ENTRIES:
            raise _Unreadable(f"a directory of {entries} entries")
        read += entries
        if read > _MOST_ENTRIES:
            break
        body = _read(fd, size, at + count_size, entries * entry_size + place_size)
        held = {}
        for index in range(entries):
            entry = body[index * entry_size:(index + 1) * entry_size]
            tag, kind = struct.unpack(order + "HH", entry[:4])
            count = struct.unpack(place_format, entry[4:4 + place_size])[0]
            field = entry[4 + place_size:]
            length = count * _TYPE_BYTES.get(kind, 0)
            if not sparse_ok and length > len(field) and struct.unpack(place_format, field)[0] + length > size:
                raise _Unreadable(f"the values of tag {tag} past the file's end")
            if tag in _BLOCK_OFFSETS + _BLOCK_SIZES:
                held[tag] = (order, big, kind, count, field)
        offsets = held.get(_BLOCK_OFFSETS[0]) or held.get(_BLOCK_OFFSETS[1])
        sizes = held.get(_BLOCK_SIZES[0]) or held.get(_BLOCK_SIZES[1])
        if sizes and not offsets or offsets and not sizes and not sparse_ok:
            raise _Unreadable("a directory with block offsets or sizes alone")
        if offsets:
            images += 1
            yield offsets, sizes
        at = struct.unpack(place_format, body[-place_size:])[0]
    if not images:
        raise _Unreadable("no directory names its blocks")


def _blocks_within(fd, size, offsets, sizes, sparse_ok) -> bool:
    """Whether each block one directory's *offsets* and *sizes* name ends
    within the file open as *fd*, of *size* bytes, and has an offset and a
    size, or, with *sparse_ok*, neither; with *sparse_ok* and no *sizes*,
    whether each offset lies within the file (:func:`whole_geotiff`)."""
    import numpy as np

    if sizes is not None and offsets[3] != sizes[3]:
        raise _Unreadable("block offsets and sizes differ in count")
    for start in range(0, offsets[3], _BLOCKS_AT_A_TIME):
        count = min(_BLOCKS_AT_A_TIME, offsets[3] - start)
        where = _block_values(fd, size, offsets, start, count)
        if sizes is None:
            if (where > size).any():
                return False
            continue
        length = _block_values(fd, size, sizes, start, count)
        unplaced, empty = where == 0, length == 0
        if (unplaced != empty).any() or (not sparse_ok and unplaced.any()):
            return False
        if ((where > size) | (length > size - np.minimum(where, size))).any():
            return False
    return True


def _block_values(fd, size, entry, start, count):
    """Values *start* to *start + count* of the array of block offsets or
    sizes *entry* holds (:func:`_image_directories`), as unsigned 64-bit
    numbers: within its value field, or at the place it names."""
    import numpy as np

    order, big, kind, total, field = entry
    if kind not in _COUNT_TYPES:
        raise _Unreadable(f"block offsets or sizes of TIFF type {kind}")
    number = np.dtype(order + _COUNT_TYPES[kind])
    if total * number.itemsize <= len(field):
        data = field[start * number.itemsize:(start + count) * number.itemsize]
    else:
        place = struct.unpack(order + ("Q" if big else "I"), field)[0]
        data = _read(fd, size, place + start * number.itemsize, count * number.itemsize)
    values = np.frombuffer(data, dtype=number)
    if number.kind == "i" and (values < 0).any():
        raise _Unreadable("a block offset or size below zero")
    return values.astype("u8")


def refuse_cut_geotiff(dataset) -> None:
    """Raise ``codec.RasterNotWhole`` for the raster *dataset*, open or
    closed, when it is a GeoTIFF read from a file on disk that is not whole,
    a sparse file's blocks never written left as whole (:func:`whole_geotiff`
    with ``sparse_ok``). Any other raster (a VRT, one in GDAL's virtual
    files, one of another driver), and a file this process cannot open or
    read, passes as it is. The file is only read.

    A server whose isolation is on (:func:`in_a_child_only`) returns at
    once, the file unread: it stores no raster a node returned in its own
    process, and the child that ran the node judged it before naming it
    (``child._raster_output``)."""
    if in_a_child_only("raster"):
        return
    name = getattr(dataset, "name", "") or ""
    if getattr(dataset, "driver", None) != "GTiff" or not name or name.startswith("/vsi"):
        return
    try:
        whole = not os.path.isfile(name) or whole_geotiff(name, sparse_ok=True)
    except OSError:
        # Not judged: what cannot be read here is stored as it is.
        whole = True
    if whole:
        return
    from utk_curio.sandbox.util import codec

    raise codec.RasterNotWhole()


def netcdf(path, **options):
    """The NetCDF file at *path*, opened with xarray."""
    require("raster")
    import xarray

    return xarray.open_dataset(path, **options)


def geoframe(path, *, rows=None, **options):
    """The GeoParquet file at *path*, read as a GeoDataFrame: its first
    *rows* rows alone when *rows* is given, read a batch at a time and no
    further (:func:`_first_rows`)."""
    require("geoframe")
    import geopandas

    source = path if rows is None else _first_rows(path, rows)
    return geopandas.read_parquet(source, **options)


def _first_rows(path, rows):
    """The first *rows* rows of the Parquet file at *path*, with its schema
    and the metadata it keeps (its ``geo`` and ``pandas`` keys), as a
    Parquet file in memory: what pyarrow reads of its first batch alone."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    with pq.ParquetFile(path) as source:
        schema = source.schema_arrow
        batches = []
        if rows > 0 and source.metadata.num_rows > 0:
            batches = [next(source.iter_batches(batch_size=rows))]
        table = pa.Table.from_batches(batches, schema=schema)
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink)
    return pa.BufferReader(sink.getvalue())


def vector(path, **options):
    """The GeoJSON, shapefile or GeoPackage layer at *path*, read with GDAL
    as a GeoDataFrame."""
    require("vector")
    import geopandas

    return geopandas.read_file(path, **options)


def vector_info(path, **options):
    """What GDAL says of the vector file at *path*: its layer's extent and
    coordinate system among it."""
    require("vector")
    import pyogrio

    return pyogrio.read_info(path, **options)


def layers(path):
    """The layers of the vector file at *path*, as GDAL lists them: each
    one's name and geometry type, None for a table with no geometry."""
    require("vector")
    import pyogrio

    return pyogrio.list_layers(path)


def with_crs(frame, crs):
    """*frame* declared in the coordinate system *crs* names, its
    coordinates left as they are, for a frame whose file named none."""
    require("crs")
    return frame.set_crs(crs)


def in_crs(frame, crs):
    """*frame* with its coordinates turned into the coordinate system *crs*
    names."""
    require("crs")
    return frame.to_crs(crs)


def geometry_in_crs(geometry, crs, into):
    """The GeoJSON *geometry*, whose coordinates are in the coordinate system
    *crs* names, in the one *into* names: corner by corner, what each holds
    after its x and y kept. None when a corner has no place there."""
    require("crs")
    from pyproj import Transformer

    move = Transformer.from_crs(crs, into, always_xy=True).transform

    def moved(value):
        if value and isinstance(value[0], (int, float)):
            return [*move(value[0], value[1]), *value[2:]]
        return [moved(part) for part in value]

    def finite(value):
        return all(map(finite, value)) if isinstance(value, list) else value is None or math.isfinite(value)

    coordinates = moved(geometry["coordinates"])
    return {**geometry, "coordinates": coordinates} if finite(coordinates) else None


def crs_to_wgs84_box(crs, box):
    """*box*, ``[west, south, east, north]`` in the coordinate system *crs*
    names (a file's own words for it), in longitude and latitude
    (OGC:CRS84)."""
    require("crs")
    from pyproj import CRS, Transformer

    west, south, east, north = box
    source = CRS.from_user_input(crs)
    target = CRS.from_user_input("OGC:CRS84")
    if source.equals(target) or source.equals(CRS.from_epsg(4326)):
        return [west, south, east, north]
    transformer = Transformer.from_crs(source, target, always_xy=True)
    return list(transformer.transform_bounds(west, south, east, north))


class UnreadableCrs(ValueError):
    """A coordinate system pyproj cannot build from what names it, in
    pyproj's words."""


def area_box(crs, box):
    """*box*, ``[west, south, east, north]`` in longitude and latitude
    (OGC:CRS84), in the coordinate system *crs* names, a GeoParquet geometry
    column's ``crs`` (PROJJSON, or text): the box itself when that system is
    longitude and latitude. Raises :class:`UnreadableCrs` for a *crs* pyproj
    cannot read."""
    require("crs")
    from pyproj import CRS, Transformer

    box = tuple(float(value) for value in box)
    try:
        target = CRS.from_json_dict(crs) if isinstance(crs, dict) else CRS.from_user_input(crs)
    except Exception as exc:  # noqa: BLE001 - pyproj's own words
        raise UnreadableCrs(str(exc)) from exc
    lonlat = CRS("OGC:CRS84")
    if target.equals(lonlat, ignore_axis_order=True):
        return box
    moved = Transformer.from_crs(lonlat, target, always_xy=True).transform_bounds(*box, densify_pts=21)
    return tuple(float(value) for value in moved)


def geojson_crs(crs):
    """The coordinate system *crs* names (``EPSG:4326``, 4326, a pyproj CRS)
    as the GeoJSON ``crs`` of a table in it (``codec.geojson_crs``)."""
    require("crs")
    from pyproj import CRS

    from utk_curio.sandbox.util import codec

    return codec.geojson_crs(CRS.from_user_input(crs))


def authority_crs(name):
    """The coordinate system *name* names by its authority code
    (``EPSG:3857``, ``urn:ogc:def:crs:EPSG::3395``;
    ``input_layers.authority_code``), built from PROJ's own database: None
    when *name* is no authority code. Raises pyproj's ``CRSError`` for a code
    PROJ does not know."""
    from utk_curio.sandbox.util.input_layers import authority_code

    if not authority_code(name):
        return None
    from pyproj import CRS

    return CRS.from_user_input(name.strip())


#: How many places :func:`authority_crs_on_the_map` takes along each side of
#: a coordinate system's own area. PROJ moves many a datum by other numbers
#: in one region than in the next, as Italy's in Sardinia and in Sicily, so a
#: few places in the middle would not do.
_PLACES_A_SIDE = 7


def authority_crs_on_the_map(name):
    """What the page needs to place a layer in the coordinate system *name*
    names by its authority code (:func:`authority_crs`) on the map, for the
    Map Editor's tools: ``definition``, the system in PROJJSON, which names
    its datum where its PROJ text can leave it out, and ``places`` all over
    the area it is for (:data:`_PLACES_A_SIDE`), each ``[x, y, map_x,
    map_y]``: a place's coordinates in the system, and where PROJ puts it on
    the map (:data:`AUTARK_WORKSPACE_CRS`), which the page checks its own by.

    None for a *name* that is no authority code or that PROJ does not know,
    and for a system no layer of the map is in: one that is neither
    longitude and latitude nor projected, that counts heights as well, that
    PROJ names no area for or that it has no way onto the map from."""
    from pyproj import Transformer
    from pyproj.exceptions import ProjError

    try:
        crs = authority_crs(name)
        if crs is None or not (crs.is_projected or crs.is_geographic) or len(crs.axis_info) != 2:
            return None
        into_it = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        onto_the_map = Transformer.from_crs(crs, AUTARK_WORKSPACE_CRS, always_xy=True)
    except ProjError:  # pyproj's CRSError, for a code PROJ does not know, is one
        return None
    area = crs.area_of_use
    if area is None:
        return None
    # The map's World Mercator ends before the poles, and an area across the
    # 180th meridian has its east side at a smaller longitude than its west.
    south, north = max(area.south, -80), min(area.north, 84)
    width = area.east - area.west + (360 if area.east < area.west else 0)
    along = [(i + 0.5) / _PLACES_A_SIDE for i in range(_PLACES_A_SIDE)]
    lon = [area.west + width * east for _ in along for east in along]
    lon = [degrees - 360 if degrees > 180 else degrees for degrees in lon]
    lat = [south + (north - south) * up for up in along for _ in along]
    x, y = into_it.transform(lon, lat)
    map_x, map_y = onto_the_map.transform(x, y)
    places = [list(place) for place in zip(x, y, map_x, map_y) if all(map(math.isfinite, place))]
    return {"definition": crs.to_json_dict(), "places": places} if places else None


def in_authority_crs(frame, name, *, inplace=False):
    """*frame* declared in the coordinate system *name* names by its
    authority code (:func:`authority_crs`), its coordinates left as they
    are; set in place with *inplace*. A frame whose *name* is no authority
    code or one PROJ does not know, or that takes no coordinate system, is
    left as it was: its rows are read with none."""
    try:
        crs = authority_crs(name)
        if crs is None:
            return frame
        declared = frame.set_crs(crs, inplace=inplace)
    except Exception:  # noqa: BLE001 - a code PROJ does not know
        # The rows are read with no coordinate system.
        return frame
    return frame if inplace else declared


def autark_workspace_to_wgs84():
    """The transform of a position from the coordinate system autk-db keeps
    every layer in (:data:`AUTARK_WORKSPACE_CRS`) into longitude and
    latitude (EPSG:4326), x before y: built from these two alone."""
    from pyproj import Transformer

    return Transformer.from_crs(AUTARK_WORKSPACE_CRS, "EPSG:4326", always_xy=True).transform


def image(source, formats):
    """The image *source*, a path or a file open to read, opened by Pillow
    as one of *formats* alone. An open file stays open when the image is
    closed."""
    require("media")
    from PIL import Image

    return Image.open(source, formats=formats)


def container(source, fmt, **options):
    """The video or recording *source*, a path or a file open to read,
    opened by PyAV as the format *fmt* alone."""
    require("media")
    import av

    return av.open(source, format=fmt, **options)


def raster_box_in_wgs84(dataset):
    """The bounds of the open raster *dataset*, ``(west, south, east,
    north)``, in longitude and latitude (EPSG:4326), from the coordinate
    system its file names."""
    require("crs")
    from rasterio.warp import transform_bounds

    return transform_bounds(dataset.crs, "EPSG:4326", *dataset.bounds)


def on_the_web_map(dataset, box, width, height, **options):
    """The open raster *dataset* as *width* by *height* pixels of *box*,
    ``(west, south, east, north)`` in EPSG:3857, warped as it is read, each
    pixel a bilinear mean of the cells it covers (rasterio's
    ``WarpedVRT``, *options* its own)."""
    require("raster")
    from affine import Affine
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    west, south, east, north = box
    across = Affine((east - west) / width, 0.0, west, 0.0, (south - north) / height, north)
    return WarpedVRT(
        dataset, crs="EPSG:3857", transform=across, width=width, height=height,
        resampling=Resampling.bilinear, **options,
    )


def from_the_web_map(crs, xs, ys):
    """The points *xs* and *ys*, in EPSG:3857, in the coordinate system
    *crs* names, a raster's own (``EPSG:<code>``, or its WKT): two lists,
    with an infinity for a point it has no place for."""
    require("crs")
    from rasterio.warp import transform

    return transform("EPSG:3857", crs, xs, ys)


def box_from_the_web_map(crs, box):
    """*box*, ``(west, south, east, north)`` in EPSG:3857, in the coordinate
    system *crs* names, a raster's own: the box of its edges there."""
    require("crs")
    from rasterio.warp import transform_bounds

    return transform_bounds("EPSG:3857", crs, *box)


#: The most files GDAL keeps for the VRTs of a process: the largest value it
#: takes for ``GDAL_MAX_DATASET_POOL_SIZE``, which is 100 when it is not set.
_MOST_KEPT = 1000


def forget_kept_files() -> None:
    """Have GDAL close the files it keeps for the VRTs of this process, and
    forget those it could not open.

    It keeps both in one pool, from one VRT to another, and may give a later
    read cells that are not the file's, with no error:

    - none, of a file it could not open, though the file would open by then
      (``test_a_file_a_nodes_code_could_not_open_is_drawn_once_it_opens``);
    - whatever was in memory, in place of a tile of a JPEG 2000 file that did
      not decode, from the second time the open file is asked for it
      (``test_a_tile_that_does_not_decode_is_refused_each_time_it_is_asked_for``).

    A full pool drops the file used longest ago for each new one, so this reads
    a VRT of as many others as a pool may hold, each a raster of one cell given
    as text in place of a file's name. A file another thread is reading stays,
    and any other is opened again when it is read.

    It raises no error: that of the read that failed before it tells more."""
    from xml.sax.saxutils import escape

    other = '<VRTDataset rasterXSize="1" rasterYSize="{}"><VRTRasterBand dataType="Byte" band="1"/></VRTDataset>'
    rect = 'Rect xOff="{}" yOff="0" xSize="1" ySize="1"/>'
    with contextlib.suppress(Exception):
        others = "".join(
            f"<SimpleSource><SourceFilename>{escape(other.format(place + 1))}</SourceFilename>"
            f"<SourceBand>1</SourceBand><Src{rect.format(0)}<Dst{rect.format(place)}</SimpleSource>"
            for place in range(_MOST_KEPT)
        )
        band = f'<VRTRasterBand dataType="Byte" band="1">{others}</VRTRasterBand>'
        with raster(f'<VRTDataset rasterXSize="{_MOST_KEPT}" rasterYSize="1">{band}</VRTDataset>') as dataset:
            dataset.read()


def copy_with_levels(dataset, path, levels, **options) -> None:
    """Write the open raster *dataset* to *path* as a GeoTIFF with *levels*
    smaller copies of it (GDAL's overviews), each half the one before, each
    cell the mean of those with data under it, checked whole as the write ends
    (:func:`_written_whole`). GDAL's creation options are as *options* name
    them. Other threads run on while GDAL writes, as they do not while it adds
    overviews to a file (rasterio's ``build_overviews``)."""
    require("raster")
    import rasterio.shutil

    _written_whole(path, lambda: rasterio.shutil.copy(
        dataset, path, driver="COG", OVERVIEWS="IGNORE_EXISTING", OVERVIEW_COUNT=levels, OVERVIEW_RESAMPLING="AVERAGE",
        **options,
    ), made=None, numbers=None)


def crs_label(text):
    """The coordinate system *text* names (``EPSG:<code>``, or the WKT a
    raster's header gave) as a person reads it: the code itself, or the
    name pyproj reads in the WKT, else "a custom CRS"."""
    if text.startswith("EPSG:"):
        return text
    require("crs")
    try:
        from pyproj import CRS

        return CRS.from_user_input(text).name[:80]
    except Exception:  # noqa: BLE001 - a label, never a reason to fail
        return "a custom CRS"
