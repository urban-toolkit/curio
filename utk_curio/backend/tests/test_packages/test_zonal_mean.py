"""Rasterization's Zonal Mean, run the way the canvas runs it.

Zonal Mean holds the call of ``zonal_mean``, a function of the package's module
``scout_rasters.zones``. Its template's source is run as the sandbox runs it
(``input_names.call_as_node``), with the module staged as the sandbox stages a
node's modules (the ``package_modules`` fixture), on a raster of four by four
cells, one of them nodata, and four zones over it.

The means pinned below are what the node it replaces, UHVI Zonal Stats, gave on
these inputs, which masked the raster by hand: ``rasterstats`` gives the same.
A raster and zones a Data Loading node loads are wired into it as they come.

The libraries are imported inside the tests, so a checkout without one fails
its tests alone.
"""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.rasterization@1"
PACKAGE_ID = "curio.rasterization"
TEMPLATE_ID = "zonal-mean"
SOURCE = PACKAGE / "sources" / "zonal-mean.py"
#: The package's module, and the part of it that holds Zonal Mean's logic.
MODULE = "scout_rasters"
ZONES_MODULE = "scout_rasters.zones"

NODATA = -9999.0
#: The raster's cells: the one in row 1, column 1 is nodata.
CELLS = [
    [0.0, 1.0, 2.0, 3.0],
    [4.0, NODATA, 6.0, 7.0],
    [8.0, 9.0, 10.0, 11.0],
    [12.0, 13.0, 14.0, 15.0],
]
ZONES = ["top-left", "bottom-right", "nodata-cell", "off-raster"]
NAN = float("nan")
#: Each zone's mean: the top-left four cells but the nodata one, the
#: bottom-right four, the nodata cell alone (no value) and none.
MEANS = [(0.0 + 1.0 + 4.0) / 3, (10.0 + 11.0 + 14.0 + 15.0) / 4, NAN, NAN]


def _same(values, expected) -> bool:
    """Whether two lists of floats are equal, NaN where the other is NaN."""
    return len(values) == len(expected) and all(
        math.isnan(value) if math.isnan(wanted) else value == pytest.approx(wanted, abs=1e-9)
        for value, wanted in zip(values, expected)
    )


def run_node(value, slots):
    """Zonal Mean's output for *value* on the circles *slots*, its code run as
    the sandbox runs it. The module must be staged (``package_modules``)."""
    from utk_curio.sandbox.util.input_names import call_as_node

    body = "\n".join("    " + line for line in SOURCE.read_text(encoding="utf-8").splitlines())
    return call_as_node(body, {}, value, slots)


@pytest.fixture()
def package_modules(tmp_path):
    """While the test runs, the package's module imports by name, staged into
    a folder of the run's own as the sandbox stages it
    (``staging.stage_package_modules``). Yields what was staged."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path / "run-zonal-mean"
    run.mkdir()
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield staged


def _write_raster(path, crs="EPSG:32632", corner=(500000, 5000040), nodata=NODATA):
    """``CELLS`` as a GeoTIFF of 10 m cells in *crs*, its corner at *corner*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    cells = np.asarray(CELLS, dtype="float32")
    if nodata != NODATA:
        cells = np.where(cells == NODATA, nodata, cells)
    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32",
        crs=crs, transform=from_origin(*corner, 10, 10), nodata=nodata,
    ) as handle:
        handle.write(cells, 1)
    return path


@pytest.fixture()
def raster(tmp_path):
    """``CELLS`` as a GeoTIFF in EPSG:32632, opened as Data Loading opens one."""
    import rasterio

    with rasterio.open(_write_raster(tmp_path / "cells.tif")) as dataset:
        yield dataset


def _zones(crs="EPSG:32632", corner=(500000, 5000040), made_in="EPSG:32632"):
    """``ZONES`` over the raster's cells, made in *made_in* and given in *crs*:
    the top-left two by two, the bottom-right two by two, a square inside the
    nodata cell, and one off the raster."""
    import geopandas as gpd
    from shapely.geometry import box

    x, y = corner
    zones = gpd.GeoDataFrame(
        {"zone": ZONES},
        geometry=[
            box(x, y - 20, x + 20, y),
            box(x + 20, y - 40, x + 40, y - 20),
            box(x + 12, y - 18, x + 18, y - 12),
            box(x + 100000, y - 40, x + 100010, y - 30),
        ],
        crs=None if crs is None else made_in,
    )
    return zones if crs in (None, made_in) else zones.to_crs(crs)


# ---------------------------------------------------------------------------
# The node's code
# ---------------------------------------------------------------------------

def test_a_run_of_the_node_is_handed_the_module(tmp_curio):
    """A run of the node is handed the package's module
    (``python_modules.modules_for_node``), so its code imports it by name."""
    from utk_curio.backend.app.packages.application.python_modules import modules_for_node
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_directory("guest", PACKAGE)
    handed = {"root": str(package_dir("guest", PACKAGE.name) / "sources"), "names": [MODULE]}
    assert modules_for_node("guest", f"{PACKAGE_ID}/{TEMPLATE_ID}") == handed


def test_the_starter_is_a_call_into_the_module():
    """A node's logic is in functions of its package's modules, and its code
    holds its settings and a short call: Zonal Mean has no settings, so its
    code is its docstring, the import of ``zonal_mean`` and the return of its
    call on both input circles, so a circle with no edge is None."""
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [t for t in manifest["templates"] if t["id"] == TEMPLATE_ID]
    assert (PACKAGE / template["source"]) == SOURCE
    assert not template.get("widgets")
    code = SOURCE.read_text(encoding="utf-8")
    assert "utk_curio" not in code
    body = ast.parse("def node():\n" + "\n".join("    " + line for line in code.splitlines())).body[0].body
    assert [type(statement).__name__ for statement in body] == ["Expr", "ImportFrom", "Return"]
    assert isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str), ast.dump(body[0])
    assert ast.unparse(body[1]) == f"from {ZONES_MODULE} import zonal_mean"
    assert ast.unparse(body[2].value) == "zonal_mean(input_0, input_1)"


def test_the_module_offers_zonal_mean_and_says_what_it_does(package_modules):
    """What node code calls is what the module's ``__all__`` names: a function
    the module defines, whose docstring's first paragraph says what it does,
    and the module defines no other public function. It imports nothing of
    Curio's and calls no ``curio_`` function."""
    import importlib
    import inspect

    module = importlib.import_module(ZONES_MODULE)
    assert list(module.__all__) == ["zonal_mean"]
    public = sorted(
        attr for attr, value in vars(module).items()
        if inspect.isfunction(value) and value.__module__ == ZONES_MODULE and not attr.startswith("_")
    )
    assert public == ["zonal_mean"]
    first = " ".join((inspect.getdoc(module.zonal_mean) or "").split("\n\n")[0].split())
    assert "``mean``" in first, first
    tree = ast.parse(inspect.getsource(module))
    imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    imported += [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not [name for name in imported if name.split(".")[0] == "utk_curio"], imported
    assert not [node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id.startswith("curio_")]


# ---------------------------------------------------------------------------
# Fed by Data Loading
# ---------------------------------------------------------------------------

def _load(dataset_id: str, path, fmt: str):
    """A Data Loading node's output with *dataset_id* in its widget: its code
    written as a run writes it, then run as the sandbox runs it, with
    ``curio_load_data`` reading *path* as a dataset of format *fmt*."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
    from utk_curio.sandbox.util.input_names import call_as_node

    builtin = REPO / "packages" / "curio.builtin@1"
    manifest = json.loads((builtin / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [t for t in manifest["templates"] if t["id"] == "data-loading"]
    (widget,) = template["widgets"]
    code = (builtin / template["source"]).read_text(encoding="utf-8")
    resolved, problems = resolve_references(code, [{**widget, "value": dataset_id}], "python")
    assert problems == [], problems
    namespace: dict = {}
    install_catalog_helpers(
        namespace, data_path={dataset_id: str(path)}.__getitem__,
        formats={dataset_id: {"format": fmt}}, collections=None, media_dir=None, models=None,
    )
    return call_as_node("\n".join("    " + line for line in resolved.splitlines()), namespace)


def test_two_loaded_datasets_wired_into_it_give_each_zones_mean(tmp_path, package_modules, raster):
    """Data Loading gives the raster its dataset holds, open as rasterio opens
    it, and the polygons as geopandas reads them. Wired into Zonal Mean, they
    give each zone's mean."""
    import geopandas as gpd
    import numpy as np
    import rasterio

    zones_file = tmp_path / "zones.geojson"
    _zones().to_file(zones_file, driver="GeoJSON")
    loaded = _load("data.example.heat", raster.name, "geotiff")
    try:
        zones = _load("data.example.zones", zones_file, "geojson")
        assert isinstance(loaded, rasterio.io.DatasetReader) and not loaded.closed, type(loaded)
        np.testing.assert_array_equal(loaded.read(), raster.read())
        assert isinstance(zones, gpd.GeoDataFrame), type(zones)
        assert zones["zone"].tolist() == ZONES
        assert zones.geom_equals(gpd.read_file(zones_file)).all()
        out = run_node([loaded, zones], [0, 1])
        assert _same(out["mean"].tolist(), MEANS), out["mean"].tolist()
    finally:
        loaded.close()


# ---------------------------------------------------------------------------
# The node, run
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raster_first", [True, False], ids=["raster-on-circle-0", "zones-on-circle-0"])
def test_the_mean_of_each_zone_with_the_inputs_either_way_round(package_modules, raster, raster_first):
    """Each zone's mean over the cells whose center it holds, nodata left
    out, NaN for a zone over no cell with a value: a copy of the zones with
    ``mean``. The zones handed in are left as they are, and no library
    warns."""
    import warnings

    zones = _zones()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = run_node([raster, zones] if raster_first else [zones, raster], [0, 1])
    assert [str(w.message) for w in caught] == []
    assert list(out.columns) == ["zone", "geometry", "mean"]
    assert out["zone"].tolist() == ZONES
    assert out.crs.to_epsg() == 32632
    assert str(out["mean"].dtype) == "float64"
    assert _same(out["mean"].tolist(), MEANS), out["mean"].tolist()
    assert out.geometry.geom_equals(_zones().geometry).all()
    assert list(zones.columns) == ["zone", "geometry"]


def test_zones_in_another_crs_are_measured_where_they_lie_and_kept_in_their_own(package_modules, raster):
    """Zones in longitude and latitude have the same means, and come back in
    longitude and latitude, each shape as it was."""
    given = _zones("EPSG:4326")
    out = run_node([raster, given], [0, 1])
    assert out.crs.to_epsg() == 4326
    assert out.geometry.geom_equals(given.geometry).all()
    assert _same(out["mean"].tolist(), MEANS), out["mean"].tolist()


def test_zones_with_no_crs_take_the_rasters(package_modules, raster):
    out = run_node([raster, _zones(None)], [0, 1])
    assert out.crs.to_epsg() == 32632
    assert _same(out["mean"].tolist(), MEANS), out["mean"].tolist()


def test_another_part_of_the_world_gives_the_same_means(tmp_path, package_modules):
    """The node names no place: the same cells and zones south of the equator,
    in São Paulo's UTM zone, the zones in longitude and latitude."""
    import rasterio

    corner = (333000, 7395040)
    with rasterio.open(_write_raster(tmp_path / "south.tif", "EPSG:32723", corner)) as south:
        out = run_node([_zones("EPSG:4326", corner, "EPSG:32723"), south], [0, 1])
    assert out.geometry.bounds["maxy"].max() < 0, out.geometry.bounds
    assert _same(out["mean"].tolist(), MEANS), out["mean"].tolist()


def test_a_raster_whose_nodata_is_nan_leaves_those_cells_out(tmp_path, package_modules):
    import rasterio

    with rasterio.open(_write_raster(tmp_path / "nan.tif", nodata=NAN)) as dataset:
        out = run_node([dataset, _zones()], [0, 1])
    assert _same(out["mean"].tolist(), MEANS), out["mean"].tolist()


def test_a_row_with_no_shape_has_no_mean_and_keeps_its_place(package_modules, raster):
    """A layer as rough as a city's: a row with no shape, and one whose shape
    is empty, stay in their places with no mean, and the others are measured.
    A layer with no shape at all has no mean, still as numbers."""
    import geopandas as gpd
    from shapely.geometry import Polygon

    zones = _zones()
    rough = gpd.GeoDataFrame(
        {"zone": ["none", *ZONES[:2], "empty"]},
        geometry=[None, *zones.geometry.iloc[:2], Polygon()], crs=zones.crs,
    )
    out = run_node([raster, rough], [0, 1])
    assert out["zone"].tolist() == ["none", *ZONES[:2], "empty"]
    assert _same(out["mean"].tolist(), [NAN, *MEANS[:2], NAN]), out["mean"].tolist()
    bare = run_node([raster, rough.iloc[[0, 3]]], [0, 1])
    assert str(bare["mean"].dtype) == "float64" and _same(bare["mean"].tolist(), [NAN, NAN])


@pytest.mark.parametrize("inputs, slots, got", [
    ("raster", [0], "['DatasetReader']"),
    ("zones", [1], "['GeoDataFrame']"),
    ("raster and a table", [0, 1], "['DatasetReader', 'DataFrame']"),
], ids=["raster-alone", "zones-alone-on-circle-1", "raster-and-a-table"])
def test_anything_but_a_raster_and_zones_is_refused_with_what_came(package_modules, raster, inputs, slots, got):
    import pandas as pd

    value = {
        "raster": raster,
        "zones": _zones(),
        "raster and a table": [raster, pd.DataFrame({"a": [1]})],
    }[inputs]
    with pytest.raises(RuntimeError) as raised:
        run_node(value, slots)
    assert str(raised.value) == f"Zonal Mean expects a Raster + GeoDataFrame pair. Got: {got}"
