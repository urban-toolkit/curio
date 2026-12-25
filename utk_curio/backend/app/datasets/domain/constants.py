"""Shared constants for dataset catalog format detection and mapping."""

from __future__ import annotations

from utk_curio.backend.app.datasets.infrastructure.file_meta import META_SIDECAR_SUFFIX

SUPPORTED_SUFFIXES = {
    ".csv": "csv",
    ".geojson": "geojson",
    ".json": "json",
    ".parquet": "parquet",
    ".tif": "geotiff",
    ".tiff": "geotiff",
    ".shp": "shp",
    ".onnx": "onnx",
    ".nc": "netcdf",
}

# The first four bytes of a TIFF, little- and big-endian, then of a BigTIFF.
# A ``geotiff`` dataset is one of these whatever its name says.
TIFF_SIGNATURES = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")

# The first bytes of a NetCDF file: "CDF" and the version byte of a classic,
# 64-bit offset or 64-bit data file, or the eight bytes every HDF5 file starts
# with, which a NetCDF-4 file is. A ``netcdf`` dataset is one of these whatever
# its name says. An ``onnx`` model has no such bytes; ``domain/onnx_model.py``
# reads its protobuf fields instead.
NETCDF_SIGNATURES = (b"CDF\x01", b"CDF\x02", b"CDF\x05", b"\x89HDF\r\n\x1a\n")

# Formats whose bytes are text, and which every reader downstream therefore
# assumes are UTF-8: the row counter, the preview, and the generated loader
# snippet. Uploads in these formats are transcoded to UTF-8 on the way in
# (#280), because none of those readers can be handed an encoding.
TEXT_FORMATS = frozenset({"csv", "json", "geojson"})

# OSM PBF suffixes. Not in SUPPORTED_SUFFIXES because a ``.pbf`` isn't stored
# verbatim: the importer converts it to one GeoParquet dataset per OSM layer
# before installing. The import route special-cases these suffixes to run that
# conversion (see ``install/osm_pbf.py``).
OSM_PBF_SUFFIXES = (".pbf",)

# GeoPackage suffixes. Not in SUPPORTED_SUFFIXES for the same reason as .pbf: a
# .gpkg holds any number of layers and is converted to one parquet dataset per
# layer on the way in rather than stored verbatim (see ``install/gpkg.py``).
GPKG_SUFFIXES = (".gpkg",)

# A zip holding one shapefile. Not in SUPPORTED_SUFFIXES either: the importer
# unpacks it with the Discovery Catalog's reader (``discovery/application/
# archives.py``) and converts the shapefile to one GeoParquet dataset.
ZIPPED_SHAPEFILE_SUFFIXES = (".zip",)

# Stored formats the importer refuses as a file on their own. A ``.shp`` cannot
# be read without its ``.dbf`` and ``.shx``, so a shapefile is imported zipped.
IMPORT_REFUSED_SUFFIXES = (".shp",)

# The per-layer datasets from one multi-layer import share a ``group_id`` with
# one of these prefixes (e.g. ``osm.x1a2b3c4d``, ``gpkg.x9f8e7d6c``, and
# ``gtfs.x5e6f7a8b`` for the tables of a GTFS feed the Discovery Catalog
# downloaded, see ``discovery/application/gtfs.py``). The catalog
# presents the group as a single bundle-shaped entry whose id IS the group id;
# helpers below recognize it so list/get/preview/install can expand the group
# into its member layers.
#
# The prefix also says which *kind* of import produced the group, which is what
# lets the group card name itself honestly. A GeoPackage shown as an OSM PBF
# import is a visible bug, so the kind is carried in the id rather than guessed.
#
# ``netcdf.`` groups NetCDF variables stored a file each, the way a WRF run
# writes them (``RAIN.nc``, ``T2.nc``, ...). Their manifests carry the group id
# and each variable's name as its ``layerName``, so a shipped set is grouped by
# its manifests alone.
OSM_GROUP_ID_PREFIX = "osm."
GPKG_GROUP_ID_PREFIX = "gpkg."
GTFS_GROUP_ID_PREFIX = "gtfs."
NETCDF_GROUP_ID_PREFIX = "netcdf."
LAYER_GROUP_ID_PREFIXES = {
    OSM_GROUP_ID_PREFIX: "osm",
    GPKG_GROUP_ID_PREFIX: "gpkg",
    GTFS_GROUP_ID_PREFIX: "gtfs",
    NETCDF_GROUP_ID_PREFIX: "netcdf",
}

# Canonical tab order for OSM layers in the grouped detail view. GeoPackage
# layer names are arbitrary, so they have no such order; ``sort_group_members``
# already falls back to a name sort for anything not listed here.
OSM_LAYER_ORDER = {
    "points": 0,
    "lines": 1,
    "polylines": 1,
    "multilinestrings": 2,
    "multipolygons": 3,
    "polygons": 3,
    "other_relations": 4,
}


# autk-core's ``LayerType`` values a GeoJSON source can be loaded as. A dataset
# downloaded from the Discovery Catalog whose layer is one of these (an
# OpenStreetMap download's ``buildings``, ``roads``, ...) loads into an Autark
# node as that layer. KEEP IN SYNC with ``AUTARK_LAYER_TYPES`` in
# ``frontend/urban-workflows/src/utils/autarkLayerTypes.ts``.
AUTARK_LAYER_TYPES = frozenset({
    "background", "surface", "parks", "water", "roads", "buildings", "points", "polygons", "polylines",
})


def layer_group_kind(dataset_id: object) -> str | None:
    """``"osm"`` / ``"gpkg"`` / ``"gtfs"`` / ``"netcdf"`` when *dataset_id* addresses a layer group, else None."""
    if not isinstance(dataset_id, str):
        return None
    for prefix, kind in LAYER_GROUP_ID_PREFIXES.items():
        if dataset_id.startswith(prefix):
            return kind
    return None


def is_layer_group_id(dataset_id: object) -> bool:
    """True when *dataset_id* addresses a synthetic multi-layer group."""
    return layer_group_kind(dataset_id) is not None


# The store folders of an account's own datasets, by the origin each gives: an
# upload or a Discovery Catalog download is ``imported``, a node's output
# ``computed``. Any other folder in a store holds the copy of a dataset the
# shared catalog holds, which a dataflow installed under the dataset's own id.
# KEEP IN SYNC with ``ACCOUNT_FOLDER_ORIGINS`` in
# ``frontend/urban-workflows/src/services/datasetCatalog/datasetCatalogTypes.ts``.
ACCOUNT_FOLDER_ORIGINS = {"imported.": "imported", "computed.": "computed"}

# The publisher the record of a dataset an account made itself names: a file it
# imported, an output a node of its dataflows saved. One an account published
# names that account, in every store that holds a copy of it.
OWN_PUBLISHER = "User"


def account_folder_origin(dir_name: object) -> str | None:
    """The origin an account's own store folder *dir_name* gives, or None for
    any other folder."""
    if not isinstance(dir_name, str):
        return None
    for prefix, origin in ACCOUNT_FOLDER_ORIGINS.items():
        if dir_name.startswith(prefix):
            return origin
    return None

# Sidecar files written next to dataset files: the row/feature counts cache from
# ``file_meta`` (``<file>.meta.json``), the parquet object-column decode map
# from ``parsers`` (``<file>.decode.json``) and a saved output's record of the
# runs' folders its rows name (``<file>.media.json``). All end in ``.json``, so a naive
# suffix scan would catalog them as standalone JSON datasets — directory scans
# must skip any filename ending in one of these.
#
# The meta suffix is sourced from ``file_meta.META_SIDECAR_SUFFIX`` so this scan
# can't drift from what ``meta_path()`` actually writes (which would silently
# reopen the unbounded ``.meta.json.meta.json…`` regrowth #145 fixed). The decode
# suffix mirrors ``sandbox.util.parsers.PARQUET_DECODE_SIDECAR_SUFFIX`` — kept as
# a literal here to avoid importing the heavy sandbox ``parsers`` module into
# this lightweight constants leaf; a test asserts the two stay in lockstep. The
# media suffix mirrors ``install.media_records.MEDIA_SIDECAR_SUFFIX`` the same
# way, held by the same test.
_DECODE_SIDECAR_SUFFIX = ".decode.json"
_MEDIA_SIDECAR_SUFFIX = ".media.json"
SIDECAR_SUFFIXES = (META_SIDECAR_SUFFIX, _DECODE_SIDECAR_SUFFIX, _MEDIA_SIDECAR_SUFFIX)

# Curio sandbox ``detect_kind`` strings → catalog ``DatasetFormat`` values.
# Single source of truth for the kind→format mapping (do not duplicate per
# module — bundle part installation and computed-output formatting both read
# this).
SANDBOX_DATATYPE_TO_FORMAT: dict[str, str] = {
    "raster": "geotiff",
    "geodataframe": "parquet",
    "dataframe": "parquet",
    "dict": "json",
    "list": "json",
    "json": "json",
    "str": "json",
    "int": "json",
    "float": "json",
    "bool": "json",
    "null": "json",
    "unknown": "json",
    "outputs": "bundle",
}

# Catalog ``DatasetFormat`` → canonical single-file extension. The inverse of
# ``SUPPORTED_SUFFIXES`` is ambiguous for geotiff (.tif/.tiff), so the forward
# map is declared explicitly. ``bundle`` is intentionally absent (multi-file).
FORMAT_TO_EXTENSION: dict[str, str] = {
    "csv": ".csv",
    "geojson": ".geojson",
    "json": ".json",
    "parquet": ".parquet",
    "geotiff": ".tif",
    "shp": ".shp",
    "onnx": ".onnx",
    "netcdf": ".nc",
}

# Generic/auto-generated source labels that must never be persisted as a
# computed dataset's ``sourceLabel`` (they'd read as the global catalog subtitle
# instead of the producing context). Compared case-insensitively. Shared by the
# publish path and catalog dedup so the denylist lives in one place.
JUNK_SOURCE_LABELS: frozenset[str] = frozenset({
    "data catalog",
    "data hub",
    "current dataflow",
    "current workflow",
})
