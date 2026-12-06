"""Where the sandbox opens a raster or a dataset, or builds a coordinate
system: in the functions :data:`ALLOWED` lists, each with the number of
references it holds and what it does.

The scan walks every module of ``utk_curio/sandbox`` but its tests, and finds
each reference, called or not, to:

- a reader of a raster or a dataset: ``rasterio.open``, ``fiona.open``,
  pyogrio's readers, ``geopandas.read_file``, and ``osgeo.gdal``'s ``Open``
  and ``OpenEx``;
- a coordinate system's class, pyproj's ``CRS`` or rasterio's, which covers
  building one and its ``from_`` methods (``CRS.from_user_input``);
- ``set_crs``, on any value.

A reference counts through the module's own name, through an alias of the
module or of the reader (``import rasterio as rio``, ``from rasterio import
open as opened``), through a variable named after the module
(``rasterio = _rasterio()``), and through a call of a function named after
the module (``_rasterio().open``). A listed function holds as many references
as it is listed with: one more in it fails the scan.
:func:`test_the_guard_finds_every_alias_form` checks each form, and
:func:`test_the_guard_counts_each_reference` the count.

It does not follow a module reached through ``importlib``, ``__import__``,
``sys.modules`` or ``getattr``, nor code that ``eval`` or ``exec`` runs.
"""
from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

SANDBOX = Path(__file__).resolve().parents[1]

#: The readers of a raster or a dataset, by the name each is imported from.
READERS = frozenset({
    "rasterio.open",
    "fiona.open",
    "geopandas.read_file",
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

#: A coordinate system's classes: built, or through their ``from_`` methods.
CRS_CLASSES = frozenset({"pyproj.CRS", "pyproj.crs.CRS", "rasterio.CRS", "rasterio.crs.CRS"})

#: The modules a variable of the same name is taken to be, and a call of a
#: function of that name, its leading underscores left out (``_rasterio()``).
MODULES = frozenset({"rasterio", "fiona", "pyogrio", "geopandas", "osgeo", "pyproj"})

#: The modules that read a node's input, which the scan must reach.
CORE = (
    "app/api.py",
    "app/worker.py",
    "isolation/child.py",
    "util/parsers.py",
    "util/staging.py",
    "util/stored_inputs.py",
)

#: Each function that refers to a reader, by its module and its name in it,
#: with the number of references it holds and what it does.
ALLOWED = {
    ("app/api.py", "stored_frame"): (
        1, "sets the rows' coordinate system to the authority code their FeatureCollection names",
    ),
    ("isolation/child.py", "rebuild_input"): (
        1, "opens a raster staged for the run in its scratch directory",
    ),
    ("isolation/child.py", "_staged_raster"): (
        1, "opens a raster an input holds inline, from the file staged for it in the run's scratch directory",
    ),
    ("util/catalog_helpers.py", "read_dataset"): (
        2, "reads a catalog dataset for node code (curio_load_data): a layer's file, or a raster's",
    ),
    ("util/catalog_helpers.py", "install_catalog_helpers.read_one"): (
        1, "reads a window of a catalog raster for node code (curio_load_data)",
    ),
    ("util/feature_edits.py", "_geojson_crs"): (
        1, "names the EPSG code of a layer's coordinate system for node code (curio_edit_features)",
    ),
    ("util/input_layers.py", "_frame_of_record"): (
        1, "sets a layer's coordinate system to the authority code its FeatureCollection names",
    ),
    ("util/parsers.py", "load_from_duckdb"): (
        1, "opens the raster file a store row names",
    ),
    ("util/parsers.py", "_decode_output_file"): (
        1, "opens a saved output's own raster file",
    ),
    ("util/rasters.py", "raster_from_envelope"): (
        3, "builds the coordinate system of an Autark raster's grid from its EPSG code, writes the raster "
        "to a file of its own in it, and opens that file",
    ),
    ("util/rasters.py", "read_window"): (
        2, "writes a window of an open raster to a file of its own and opens that file",
    ),
    ("util/scenario_stack.py", "_unwrap"): (
        1, "sets a layer's coordinate system to the authority code its FeatureCollection names",
    ),
    ("util/stored_inputs.py", "_in_declared_crs"): (
        1, "sets a frame's coordinate system to the authority code its FeatureCollection names",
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
    "fiona": "import fiona\n\ndef f(path):\n    return fiona.open(path)\n",
    "pyogrio": "from pyogrio import read_dataframe as read\n\ndef f(path):\n    return read(path)\n",
    "pyproj-class": "import pyproj\n\ndef f(name):\n    return pyproj.CRS(name)\n",
    "pyproj-from": "from pyproj import CRS\n\ndef f(name):\n    return CRS.from_user_input(name)\n",
    "rasterio-from": "from rasterio.crs import CRS as GridCRS\n\ndef f(name):\n    return GridCRS.from_string(name)\n",
    "set-crs": "def f(frame, name):\n    return frame.set_crs(name)\n",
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
    if isinstance(node, ast.Attribute) and node.attr == "set_crs":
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
    modules = sorted(path for path in SANDBOX.rglob("*.py") if "tests" not in path.relative_to(SANDBOX).parts)
    scanned = {path.relative_to(SANDBOX).as_posix() for path in modules}
    for module in CORE:
        assert module in scanned, f"the scan must reach {module}"
    assert len(modules) > 40, "the scan found too few modules to cover the sandbox"

    found = Counter()
    for path in modules:
        found.update(_references(path.read_text(encoding="utf-8"), path.relative_to(SANDBOX).as_posix()))

    listed = {function: count for function, (count, _does) in ALLOWED.items()}
    differ = sorted(
        (function, found.get(function, 0), listed.get(function, 0))
        for function in set(found) | set(listed)
        if found.get(function, 0) != listed.get(function, 0)
    )
    assert dict(found) == listed, f"(function, references found, references listed): {differ}"
