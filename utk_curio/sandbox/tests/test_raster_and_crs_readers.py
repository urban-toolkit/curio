"""Where the sandbox and the backend open a raster, a dataset, an image, a
video or a recording, or build a coordinate system: in the functions of
``sandbox/reads/geo_open.py`` alone, which :data:`ALLOWED` lists, each with
the number of references it holds and what it does.

The scan walks every module of ``utk_curio/sandbox`` and
``utk_curio/backend/app`` but their tests, and finds each reference, called
or not, to:

- a reader of a raster, a dataset or a picture: ``rasterio.open``,
  ``rasterio.shutil.copy``, ``fiona.open``, pyogrio's readers, geopandas'
  ``read_file``, ``read_parquet``, ``read_feather`` and
  ``GeoDataFrame.from_arrow``, ``xarray.open_dataset``, ``PIL.Image.open``,
  ``PIL.Image.frombytes``, ``PIL.ImageFile.Parser``, ``cv2.imdecode``,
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
function that holds none.
:func:`test_the_guard_finds_every_alias_form` checks each form, and
:func:`test_the_guard_counts_each_reference` the count.

No module's text loads DuckDB's spatial extension (:data:`SPATIAL`), which
reads files with GDAL too.

The modules of the Data Catalog's Export, preview and extent, and of the
first rows the agents read of a dataset (:data:`DATASET_ROUTES`), refer to
none of the readers of a Parquet file :data:`PARQUET_READERS` lists, in the
same forms: the sandbox's reads ``geo.geojson``, ``geo.preview`` and
``parquet.first_rows`` read a Parquet dataset's file for them
(``backend/app/reads.py``). :func:`test_the_parquet_scan_finds_every_form`
checks each form.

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

#: The readers of a raster, a dataset or a picture, by the name each is
#: imported from.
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
    "PIL.Image.frombytes",
    "PIL.ImageFile.Parser",
    "cv2.imdecode",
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
MODULES = frozenset({"rasterio", "fiona", "pyogrio", "geopandas", "osgeo", "pyproj", "xarray", "PIL", "av", "cv2"})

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
    "sandbox/reads/media.py",
    "sandbox/util/parsers.py",
    "sandbox/util/staging.py",
    "sandbox/util/stored_inputs.py",
    "backend/app/agents/application/cell_files.py",
    "backend/app/api/routes.py",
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
    ("sandbox/reads/geo_open.py", "raster"): (
        2, "opens a raster file with rasterio, once more with no smaller copies when its tags name a file for them",
    ),
    ("sandbox/reads/geo_open.py", "files_of"): (
        1, "opens a raster once more as it is, for the list of the files GDAL reads it from",
    ),
    ("sandbox/reads/geo_open.py", "copy_raster"): (
        1, "writes an open raster to a GeoTIFF with GDAL, checked whole as its write ends",
    ),
    ("sandbox/reads/geo_open.py", "new_geotiff"): (
        1, "writes cells to a new GeoTIFF with rasterio, checked whole as its write ends",
    ),
    ("sandbox/reads/geo_open.py", "netcdf"): (1, "opens a NetCDF file with xarray"),
    ("sandbox/reads/geo_open.py", "geoframe"): (1, "reads a GeoParquet file as a GeoDataFrame"),
    ("sandbox/reads/geo_open.py", "vector"): (
        1, "reads a GeoJSON file or a shapefile, a dataset's, an import's or a combine's, or an imported "
        "GeoPackage's or OpenStreetMap extract's layer, with GDAL",
    ),
    ("sandbox/reads/geo_open.py", "vector_info"): (
        1, "asks GDAL what a vector file holds, its extent and coordinate system among it",
    ),
    ("sandbox/reads/geo_open.py", "layers"): (1, "lists a vector file's layers with GDAL"),
    ("sandbox/reads/geo_open.py", "with_crs"): (1, "declares the coordinate system of a frame whose file named none"),
    ("sandbox/reads/geo_open.py", "in_crs"): (1, "turns a frame's coordinates into another coordinate system"),
    ("sandbox/reads/geo_open.py", "geometry_in_crs"): (1, "turns a drawn shape's corners into its layer's coordinate system"),
    ("sandbox/reads/geo_open.py", "crs_to_wgs84_box"): (
        4, "builds the coordinate system a file names and turns a box in it into longitude and latitude",
    ),
    ("sandbox/reads/geo_open.py", "area_box"): (
        4, "builds the coordinate system a remote GeoParquet names and turns an area into it",
    ),
    ("sandbox/reads/geo_open.py", "geojson_crs"): (1, "names a frame's coordinate system as its GeoJSON does"),
    ("sandbox/reads/geo_open.py", "authority_crs"): (
        1, "builds a coordinate system from its authority code alone, as a layer's FeatureCollection names it",
    ),
    ("sandbox/reads/geo_open.py", "authority_crs_on_the_map"): (
        2, "builds the transforms into a coordinate system its authority code alone names, and from it onto the map, "
        "for places the page checks its own by",
    ),
    ("sandbox/reads/geo_open.py", "in_authority_crs"): (
        1, "declares a frame's coordinate system from its authority code alone",
    ),
    ("sandbox/reads/geo_open.py", "autark_workspace_to_wgs84"): (
        1, "builds the transform from the Autark workspace's coordinate system to longitude and latitude",
    ),
    ("sandbox/reads/geo_open.py", "image"): (1, "opens an image with Pillow, as one format alone"),
    ("sandbox/reads/geo_open.py", "container"): (
        1, "opens a video or a recording with PyAV, as one format alone",
    ),
    ("sandbox/reads/geo_open.py", "raster_box_in_wgs84"): (
        1, "turns an open raster's bounds into longitude and latitude",
    ),
    ("sandbox/reads/geo_open.py", "crs_label"): (
        1, "names the coordinate system a raster's header gave, as a person reads it",
    ),
    ("sandbox/reads/geo_open.py", "box_from_the_web_map"): (
        1, "turns a box of map tiles into a raster's coordinate system",
    ),
    ("sandbox/reads/geo_open.py", "copy_with_levels"): (
        1, "writes an open raster to a GeoTIFF with smaller copies of it with GDAL, checked whole as its write ends",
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
    "pillow-from-bytes": "from PIL import Image\n\ndef f(data):\n    return Image.frombytes('RGB', (1, 1), data)\n",
    "pillow-parser": "from PIL import ImageFile\n\ndef f(data):\n    parser = ImageFile.Parser()\n    parser.feed(data)\n"
                     "    return parser.close()\n",
    "opencv": "import cv2\n\ndef f(data):\n    return cv2.imdecode(data, 1)\n",
    "opencv-variable-named-after-the-module": "def f(load, data):\n    cv2 = load()\n    return cv2.imdecode(data, 1)\n",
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

#: The readers of a Parquet file's rows or of its key, by the name each is
#: imported from: pandas', pyarrow's and geopandas', and the sandbox's own
#: functions that read one.
PARQUET_READERS = frozenset({
    "pandas.read_parquet",
    "pyarrow.parquet.ParquetFile",
    "pyarrow.parquet.ParquetDataset",
    "pyarrow.parquet.read_table",
    "pyarrow.parquet.read_pandas",
    "pyarrow.parquet.read_metadata",
    "pyarrow.parquet.read_schema",
    "pyarrow.dataset.dataset",
    "geopandas.read_parquet",
    "utk_curio.sandbox.util.parsers.parquet_is_geo",
    "utk_curio.sandbox.util.parsers.geoparquet_frame",
    "utk_curio.sandbox.util.parsers.load_dataset_parquet",
    "utk_curio.sandbox.util.parsers.restore_parquet_sidecar",
    "utk_curio.sandbox.util.parsers._read_parquet_sidecar_meta",
    "utk_curio.sandbox.util.tabular_preview.load_parquet_frame",
    "utk_curio.sandbox.util.tabular_preview.preview_parquet_file",
    "utk_curio.sandbox.util.tabular_preview.first_parquet_rows",
    "utk_curio.sandbox.util.tabular_preview.parquet_null_counts",
})

#: The backend's modules of the Data Catalog's Export (a zip, GeoJSON or
#: CSV), its preview and its extent, and of the first rows the agents read
#: of a dataset (``DatasetPreviewService.first_rows``).
DATASET_ROUTES = (
    "backend/app/datasets/application/bundle_export.py",
    "backend/app/datasets/application/export.py",
    "backend/app/datasets/application/extent.py",
    "backend/app/datasets/application/listing.py",
    "backend/app/datasets/application/preview.py",
)

#: Each form of a reference to a reader of a Parquet file the scan finds, in
#: a function ``f``.
PARQUET_FORMS = {
    "pandas": "import pandas as pd\n\ndef f(path):\n    return pd.read_parquet(path)\n",
    "pyarrow": "import pyarrow.parquet as pq\n\ndef f(path):\n    return pq.ParquetFile(path)\n",
    "pyarrow-module-name": "import pyarrow.parquet\n\ndef f(path):\n    return pyarrow.parquet.read_table(path)\n",
    "a-sandbox-function": (
        "from utk_curio.sandbox.util.parsers import parquet_is_geo\n\ndef f(path):\n    return parquet_is_geo(path)\n"
    ),
    "a-sandbox-module": (
        "from utk_curio.sandbox.util import tabular_preview\n\n"
        "def f(path):\n    return tabular_preview.preview_parquet_file(path)\n"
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


def _refers_to_a_parquet_reader(node, bound):
    return any(name in PARQUET_READERS for name in _qualified(node, bound))


def _references(source, module, refers=_refers_to_a_reader):
    """How many references to a reader each function of *source* holds, by
    ``(module, function)``: the function named with those it is nested in,
    and ``<module>`` for references outside any function. *refers* tells a
    reference to a reader: by default to a raster's, a dataset's or a
    coordinate system's (:func:`_refers_to_a_reader`)."""
    tree = ast.parse(source)
    bound = _bindings(tree)
    found = Counter()

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, [*scope, child.name])
                continue
            if isinstance(child, (ast.Name, ast.Attribute)) and refers(child, bound):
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
    assert all(module == "sandbox/reads/geo_open.py" for module, _function in ALLOWED)

    found = Counter()
    for path in modules:
        found.update(_references(path.read_text(encoding="utf-8"), path.relative_to(PACKAGE).as_posix()))

    listed = {function: count for function, (count, _does) in ALLOWED.items()}
    differ = sorted(
        (function, found.get(function, 0), listed.get(function, 0))
        for function in set(found) | set(listed)
        if found.get(function, 0) != listed.get(function, 0)
    )
    assert dict(found) == listed, f"(function, references found, references listed): {differ}"


@pytest.mark.parametrize("form", list(PARQUET_FORMS))
def test_the_parquet_scan_finds_every_form(form):
    assert _references(PARQUET_FORMS[form], "form.py", _refers_to_a_parquet_reader) == {("form.py", "f"): 1}


def test_the_dataset_routes_read_no_parquet_file_in_the_backend():
    """The Data Catalog's Export, preview and extent, and the first rows the
    agents read of a dataset, read a Parquet dataset's file by the sandbox's
    reads: no function of their modules refers to a reader of a Parquet
    file :data:`PARQUET_READERS` lists. The scan sees the references the
    modules of :data:`DATASET_ROUTES` hold themselves (:func:`_references`);
    a reader they reach through a function :data:`PARQUET_READERS` does
    not list, or that a DuckDB query names in its text, is not one it
    sees."""
    modules = {path.relative_to(PACKAGE).as_posix(): path for path in _server_modules()}
    found = Counter()
    for module in DATASET_ROUTES:
        assert module in modules, f"the scan must reach {module}"
        found.update(_references(modules[module].read_text(encoding="utf-8"), module, _refers_to_a_parquet_reader))

    assert dict(found) == {}, f"(module, function): references to a reader of a Parquet file: {dict(found)}"


def test_no_server_module_loads_duckdbs_spatial_extension():
    loads = sorted(
        (path.relative_to(PACKAGE).as_posix(), node.lineno)
        for path in _server_modules()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and any(word in node.value.upper() for word in SPATIAL)
    )

    assert loads == [], f"(module, line) of each text that loads DuckDB's spatial extension: {loads}"
