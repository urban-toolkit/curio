"""Where the sandbox and the backend open a raster or a dataset, or build a
coordinate system: in the functions of ``sandbox/reads/geo_open.py``, which
:data:`ALLOWED` lists, and in the functions :data:`NOT_YET_MOVED` lists until
the pull request named beside each moves it there. Each is listed with the
number of references it holds and what it does.

The scan walks every module of ``utk_curio/sandbox`` and
``utk_curio/backend/app`` but their tests, and finds each reference, called
or not, to:

- a reader of a raster or a dataset: ``rasterio.open``,
  ``rasterio.shutil.copy``, ``fiona.open``, pyogrio's readers, geopandas'
  ``read_file``, ``read_parquet``, ``read_feather`` and
  ``GeoDataFrame.from_arrow``, ``xarray.open_dataset``, ``PIL.Image.open``,
  ``av.open``, and ``osgeo.gdal``'s ``Open`` and ``OpenEx``;
- a coordinate system's class, pyproj's ``CRS`` or rasterio's, which covers
  building one and its ``from_`` methods (``CRS.from_user_input``), pyproj's
  ``Transformer`` and rasterio's ``transform_bounds``;
- ``set_crs`` and ``to_crs``, on any value.

A reference counts through the module's own name, through an alias of the
module or of the reader (``import rasterio as rio``, ``from rasterio import
open as opened``), through a variable named after the module
(``rasterio = _rasterio()``), and through a call of a function named after
the module (``_rasterio().open``). A listed function holds as many references
as it is listed with: one more in it fails the scan, and so does a listed
function that holds none, so :data:`NOT_YET_MOVED` only shrinks.
:func:`test_the_guard_finds_every_alias_form` checks each form, and
:func:`test_the_guard_counts_each_reference` the count.

No module's text loads DuckDB's spatial extension (:data:`SPATIAL`), which
reads files with GDAL too.

It does not follow a module reached through ``importlib``, ``__import__``,
``sys.modules`` or ``getattr``, nor code that ``eval`` or ``exec`` runs.
"""
from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

#: The ``utk_curio`` package: each module is named by its path in it.
PACKAGE = Path(__file__).resolve().parents[2]

#: The folders of the servers' modules the scan walks, their tests left out.
SCOPE = ("sandbox", "backend/app")

#: The readers of a raster or a dataset, by the name each is imported from.
READERS = frozenset({
    "rasterio.open",
    "rasterio.shutil.copy",
    "fiona.open",
    "geopandas.read_file",
    "geopandas.read_parquet",
    "geopandas.read_feather",
    "geopandas.GeoDataFrame.from_arrow",
    "xarray.open_dataset",
    "PIL.Image.open",
    "av.open",
    "osgeo.gdal.Open",
    "osgeo.gdal.OpenEx",
    "pyogrio.read_dataframe",
    "pyogrio.read_arrow",
    "pyogrio.open_arrow",
    "pyogrio.read_info",
    "pyogrio.read_bounds",
    "pyogrio.list_layers",
    "pyogrio.raw.read",
    "pyogrio.raw.read_arrow",
    "pyogrio.raw.open_arrow",
})

#: A coordinate system's classes, built or through their ``from_`` methods,
#: and what turns coordinates from one into another.
CRS_CLASSES = frozenset({
    "pyproj.CRS",
    "pyproj.crs.CRS",
    "rasterio.CRS",
    "rasterio.crs.CRS",
    "pyproj.Transformer",
    "pyproj.transformer.Transformer",
    "rasterio.warp.transform_bounds",
})

#: The methods counted on any value.
CRS_METHODS = frozenset({"set_crs", "to_crs"})

#: The modules a variable of the same name is taken to be, and a call of a
#: function of that name, its leading underscores left out (``_rasterio()``).
MODULES = frozenset({"rasterio", "fiona", "pyogrio", "geopandas", "osgeo", "pyproj", "xarray", "PIL", "av"})

#: The words that load DuckDB's spatial extension, in any case.
SPATIAL = ("INSTALL SPATIAL", "LOAD SPATIAL", "ST_READ")

#: The modules that read a node's input, a page's raster or a dataset's
#: file, which the scan must reach.
CORE = (
    "sandbox/app/api.py",
    "sandbox/app/worker.py",
    "sandbox/isolation/child.py",
    "sandbox/reads/geo_open.py",
    "sandbox/reads/kinds.py",
    "sandbox/util/parsers.py",
    "sandbox/util/staging.py",
    "sandbox/util/stored_inputs.py",
    "backend/app/datasets/application/extent.py",
    "backend/app/datasets/application/bundle_export.py",
    "backend/app/datasets/application/export.py",
    "backend/app/datasets/application/preview.py",
    "backend/app/datasets/install/gpkg.py",
    "backend/app/datasets/install/osm_pbf.py",
    "backend/app/datasets/install/shapefile.py",
    "backend/app/discovery/application/combine_tables.py",
    "backend/app/discovery/application/index_collection.py",
    "backend/app/discovery/application/media.py",
    "backend/app/discovery/application/probe.py",
    "backend/app/discovery/application/cache_collection.py",
    "backend/app/discovery/infrastructure/parquet_area.py",
)

#: Each function that refers to a reader, by its module and its name in it,
#: with the number of references it holds and what it does.
ALLOWED = {
    ("sandbox/reads/geo_open.py", "raster"): (1, "opens a raster file with rasterio"),
    ("sandbox/reads/geo_open.py", "copy_raster"): (1, "writes an open raster to a file with GDAL"),
    ("sandbox/reads/geo_open.py", "netcdf"): (1, "opens a NetCDF file with xarray"),
    ("sandbox/reads/geo_open.py", "geoframe"): (1, "reads a GeoParquet file as a GeoDataFrame"),
    ("sandbox/reads/geo_open.py", "vector"): (1, "reads a GeoJSON, shapefile or GeoPackage layer with GDAL"),
    ("sandbox/reads/geo_open.py", "vector_info"): (
        1, "asks GDAL what a vector file holds, its extent and coordinate system among it",
    ),
    ("sandbox/reads/geo_open.py", "crs_to_wgs84_box"): (
        4, "builds the coordinate system a file names and turns a box in it into longitude and latitude",
    ),
}

#: Each function that refers to a reader until a later pull request moves it
#: into ``geo_open``: ``(references, which pull request of the series moves
#: it, what it does)``. This one is the first; the second moves geo tables,
#: the third imported and combined files and coordinate systems, the fourth
#: thumbnails and collection details.
NOT_YET_MOVED = {
    ("backend/app/datasets/application/export.py", "_serialize_parquet_for_export"): (
        1, 2, "reads a GeoParquet dataset to export it as GeoJSON",
    ),
    ("backend/app/datasets/install/gpkg.py", "_to_wgs84"): (
        2, 3, "turns an imported GeoPackage layer into longitude and latitude",
    ),
    ("backend/app/datasets/install/gpkg.py", "convert_gpkg_layers"): (
        2, 3, "lists and reads an imported GeoPackage's layers",
    ),
    ("backend/app/datasets/install/osm_pbf.py", "convert_osm_pbf_layers"): (
        3, 3, "lists and reads an imported OpenStreetMap extract's layers and sets their coordinate system",
    ),
    ("backend/app/datasets/install/shapefile.py", "shapefile_to_parquet"): (
        2, 3, "reads an imported shapefile and turns it into longitude and latitude",
    ),
    ("backend/app/discovery/application/cache_collection.py", "record_details"): (
        1, 2, "reads a collection's index to write into it what probing its files found",
    ),
    ("backend/app/discovery/application/combine_tables.py", "_combine_geo"): (
        2, 3, "reads the geo files a source holds and turns them into longitude and latitude",
    ),
    ("backend/app/discovery/application/index_collection.py", "_crs_label"): (
        1, 4, "names the coordinate system a collection raster's header gave, as a person reads it",
    ),
    ("backend/app/discovery/application/probe.py", "open_container"): (
        1, 4, "opens a collection's audio or video file",
    ),
    ("backend/app/discovery/application/probe.py", "open_image"): (1, 4, "opens a collection's image"),
    ("backend/app/discovery/application/probe.py", "open_raster"): (
        2, 4, "opens a collection's raster, by its path or from a file open to read",
    ),
    ("backend/app/discovery/application/probe.py", "probe_raster"): (
        1, 4, "turns a collection raster's bounds into longitude and latitude",
    ),
    ("backend/app/discovery/application/service_acquire.py", "to_wgs84"): (
        1, 3, "builds the transform from the Autark workspace's coordinate system to longitude and latitude",
    ),
    ("backend/app/discovery/infrastructure/parquet_area.py", "area_in"): (
        4, 3, "builds the coordinate system a remote GeoParquet names and turns an area into it",
    ),
    ("sandbox/app/api.py", "stored_frame"): (
        1, 3, "sets the rows' coordinate system to the authority code their FeatureCollection names",
    ),
    ("sandbox/util/catalog_helpers.py", "_read_parquet"): (
        1, 2, "reads a catalog dataset's GeoParquet file for node code (curio_load_data)",
    ),
    ("sandbox/util/catalog_helpers.py", "read_dataset"): (
        1, 3, "reads a catalog dataset's GeoJSON or shapefile for node code (curio_load_data)",
    ),
    ("sandbox/util/collections.py", "make_collection_helpers.curio_load_collection"): (
        1, 2, "reads a collection's index for node code (curio_load_collection)",
    ),
    ("sandbox/util/feature_edits.py", "_geojson_crs"): (
        1, 3, "names the EPSG code of a layer's coordinate system for node code (curio_edit_features)",
    ),
    ("sandbox/util/feature_edits.py", "_shape"): (
        1, 3, "turns a drawn shape into its layer's coordinate system for node code (curio_edit_features)",
    ),
    ("sandbox/util/input_layers.py", "_frame_of_record"): (
        1, 3, "sets a layer's coordinate system to the authority code its FeatureCollection names",
    ),
    ("sandbox/util/parsers.py", "load_dataset_parquet"): (1, 2, "reads a GeoParquet file save_dataset_parquet wrote"),
    ("sandbox/util/parsers.py", "load_from_duckdb"): (
        1, 2, "reads a stored geo table's GeoParquet, from its file or its row's bytes",
    ),
    ("sandbox/util/rasters.py", "raster_from_envelope"): (
        1, 3, "builds the coordinate system of an Autark raster's grid from its EPSG code",
    ),
    ("sandbox/util/scenario_stack.py", "_unwrap"): (
        1, 3, "sets a layer's coordinate system to the authority code its FeatureCollection names",
    ),
    ("sandbox/util/stored_inputs.py", "_in_declared_crs"): (
        1, 3, "sets a frame's coordinate system to the authority code its FeatureCollection names",
    ),
    ("sandbox/util/tabular_preview.py", "load_parquet_frame"): (
        1, 2, "reads a GeoParquet file for a table's preview",
    ),
}

#: Each form of a reference the scan finds, in a function ``f``.
FORMS = {
    "module-name": "import rasterio\n\ndef f(path):\n    return rasterio.open(path)\n",
    "import-as": "import rasterio as rio\n\ndef f(path):\n    return rio.open(path)\n",
    "from-import-as": "from rasterio import open as opened\n\ndef f(path):\n    return opened(path)\n",
    "not-called": "import rasterio\n\ndef f():\n    return rasterio.open\n",
    "variable-named-after-the-module": "def f(load):\n    rasterio = load()\n    return rasterio.open\n",
    "submodule": "from osgeo import gdal\n\ndef f(path):\n    return gdal.OpenEx(path)\n",
    "geopandas": "import geopandas as gpd\n\ndef f(path):\n    return gpd.read_file(path)\n",
    "geopandas-parquet": "import geopandas as gpd\n\ndef f(path):\n    return gpd.read_parquet(path)\n",
    "geopandas-arrow": (
        "from geopandas import GeoDataFrame\n\ndef f(table):\n    return GeoDataFrame.from_arrow(table)\n"
    ),
    "raster-copy": "from rasterio.shutil import copy\n\ndef f(dataset, path):\n    return copy(dataset, path)\n",
    "xarray": "import xarray as xr\n\ndef f(path):\n    return xr.open_dataset(path)\n",
    "pillow": "from PIL import Image\n\ndef f(path):\n    return Image.open(path)\n",
    "av": "import av\n\ndef f(path):\n    return av.open(path)\n",
    "fiona": "import fiona\n\ndef f(path):\n    return fiona.open(path)\n",
    "pyogrio": "from pyogrio import read_dataframe as read\n\ndef f(path):\n    return read(path)\n",
    "pyproj-class": "import pyproj\n\ndef f(name):\n    return pyproj.CRS(name)\n",
    "pyproj-from": "from pyproj import CRS\n\ndef f(name):\n    return CRS.from_user_input(name)\n",
    "pyproj-transformer": (
        "from pyproj import Transformer\n\ndef f(source, target):\n    return Transformer.from_crs(source, target)\n"
    ),
    "rasterio-from": "from rasterio.crs import CRS as GridCRS\n\ndef f(name):\n    return GridCRS.from_string(name)\n",
    "rasterio-transform-bounds": (
        "from rasterio.warp import transform_bounds\n\n"
        "def f(source, box):\n    return transform_bounds(source, 'EPSG:4326', *box)\n"
    ),
    "set-crs": "def f(frame, name):\n    return frame.set_crs(name)\n",
    "to-crs": "def f(frame, name):\n    return frame.to_crs(name)\n",
    "lazy-import": (
        "def _rasterio():\n    import rasterio\n\n    return rasterio\n\n\n"
        "def f(path):\n    return _rasterio().open(path)\n"
    ),
    "lazy-import-from-a-module": (
        "from utk_curio.sandbox.util import rasters\n\ndef f(path):\n    return rasters._rasterio().open(path)\n"
    ),
}


def _bindings(tree):
    """What each name in *tree* may stand for, by every import that binds it
    in the module: ``{name: {qualified name}}``."""
    bound = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bound.setdefault(alias.asname, set()).add(alias.name)
                else:
                    root = alias.name.split(".")[0]
                    bound.setdefault(root, set()).add(root)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                bound.setdefault(alias.asname or alias.name, set()).add(f"{node.module}.{alias.name}")
    return bound


def _qualified(node, bound):
    """The qualified names *node*, a name, an attribute or a call, may stand
    for; a call stands for the module its function is named after
    (:data:`MODULES`)."""
    if isinstance(node, ast.Name):
        return bound.get(node.id, set()) | ({node.id} if node.id in MODULES else set())
    if isinstance(node, ast.Attribute):
        return {f"{name}.{node.attr}" for name in _qualified(node.value, bound)}
    if isinstance(node, ast.Call):
        called = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        return {called.lstrip("_")} & MODULES
    return set()


def _refers_to_a_reader(node, bound):
    if isinstance(node, ast.Attribute) and node.attr in CRS_METHODS:
        return True
    return any(name in READERS or name in CRS_CLASSES for name in _qualified(node, bound))


def _references(source, module):
    """How many references to a reader each function of *source* holds, by
    ``(module, function)``: the function named with those it is nested in,
    and ``<module>`` for references outside any function."""
    tree = ast.parse(source)
    bound = _bindings(tree)
    found = Counter()

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, [*scope, child.name])
                continue
            if isinstance(child, (ast.Name, ast.Attribute)) and _refers_to_a_reader(child, bound):
                found[module, ".".join(scope) or "<module>"] += 1
            visit(child, scope)

    visit(tree, [])
    return found


def _server_modules():
    """Each module of :data:`SCOPE`, its tests left out, by its path in the
    ``utk_curio`` package."""
    return sorted(
        path
        for folder in SCOPE
        for path in (PACKAGE / folder).rglob("*.py")
        if "tests" not in path.relative_to(PACKAGE / folder).parts
    )


@pytest.mark.parametrize("form", list(FORMS))
def test_the_guard_finds_every_alias_form(form):
    assert _references(FORMS[form], "form.py") == {("form.py", "f"): 1}


def test_the_guard_counts_each_reference():
    source = (
        "import rasterio\n\n"
        "def f(paths):\n"
        "    first = rasterio.open(paths[0])\n"
        "    return first, rasterio.open(paths[1])\n"
    )

    assert _references(source, "form.py") == {("form.py", "f"): 2}


def test_rasters_and_coordinate_systems_are_opened_only_in_listed_functions():
    modules = _server_modules()
    scanned = {path.relative_to(PACKAGE).as_posix() for path in modules}
    for module in CORE:
        assert module in scanned, f"the scan must reach {module}"
    assert len(modules) > 300, "the scan found too few modules to cover the sandbox and the backend"
    assert not set(ALLOWED) & set(NOT_YET_MOVED), "a function is listed as allowed and as not yet moved"
    assert all(pr in (2, 3, 4) for _count, pr, _does in NOT_YET_MOVED.values())

    found = Counter()
    for path in modules:
        found.update(_references(path.read_text(encoding="utf-8"), path.relative_to(PACKAGE).as_posix()))

    listed = {function: count for function, (count, _does) in ALLOWED.items()}
    listed.update({function: count for function, (count, _pr, _does) in NOT_YET_MOVED.items()})
    differ = sorted(
        (function, found.get(function, 0), listed.get(function, 0))
        for function in set(found) | set(listed)
        if found.get(function, 0) != listed.get(function, 0)
    )
    assert dict(found) == listed, f"(function, references found, references listed): {differ}"


def test_no_server_module_loads_duckdbs_spatial_extension():
    loads = sorted(
        (path.relative_to(PACKAGE).as_posix(), node.lineno)
        for path in _server_modules()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and any(word in node.value.upper() for word in SPATIAL)
    )

    assert loads == [], f"(module, line) of each text that loads DuckDB's spatial extension: {loads}"
