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
layer's value names its own, and the transform between two of Curio's own
(:func:`autark_workspace_to_wgs84`) read no file, and are built in any
process.

The JSON of a node's list or dict output is parsed by ``util/parsers.py``
and by the JSON reads of ``reads/kinds.py``, a saved output's rows the read
``media.refs`` reads among them (``reads/saved_rows.py``), each after
:func:`require` of the kind ``json``, and, up to 1 MiB, by
``util/staging.py`` to tell an
outputs wrapper (``staging.WRAPPER_PARSED_HERE``). A GeoJSON dataset the
read ``dataset.count`` counts is parsed after it too (``reads/counts.py``).
Only the sandbox's own isolation holds the parse :func:`require` marks to a
read's process (:data:`SANDBOX_ONLY`).
"""
from __future__ import annotations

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
    """The raster at *path*, opened with rasterio."""
    require("raster")
    import rasterio

    return rasterio.open(path, **options)


def copy_raster(dataset, path, **options) -> None:
    """Write the open raster *dataset* to *path* with GDAL, its driver and
    creation options as *options* name them."""
    require("raster")
    import rasterio.shutil

    rasterio.shutil.copy(dataset, path, **options)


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


def epsg_code(crs):
    """The EPSG code of the coordinate system *crs* names (``EPSG:4326``,
    4326, a pyproj CRS), None when it has none."""
    require("crs")
    from pyproj import CRS

    return CRS.from_user_input(crs).to_epsg()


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
