"""The ``curio.weather@1`` nodes, run the way the canvas runs them.

UTCI from raster + weather and UTCI Zonal Mean hold their settings and a call
of a function of the package's modules: ``weather_utci``'s ``utci_grid``, and
``weather_zones``'s ``utci_zonal_mean``. Each template's source, its references
resolved as a run resolves them, is run as the sandbox runs it
(``input_names.call_as_node``), with the package's modules staged as the
sandbox stages a node's modules (the ``package_modules`` fixture), on inputs
built here: a mean radiant temperature raster of three rows of four cells,
three hours of Milan's ERA5 table, and census polygons over the raster.

The values pinned below are what the nodes' code gave before it moved into
the modules: the old starters, run on these inputs with pythermalcomfort
3.9.8, rasterstats 0.21.0 and geopandas 1.1.3, gave them, and the new code
gave the same results, warnings and errors, to the last bit.

The nodes take any city's data, so the same inputs are also made south of the
equator. Example 09, Heterogeneous data + linked views, is Milan's: its three
Data Loading nodes load the city's data, its two Weather nodes give, at its
settings, the values its Python nodes gave, and its views read them as they
come.

The libraries are imported inside the tests, so a checkout without one fails
its tests alone.
"""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.weather@1"
PACKAGE_ID = "curio.weather"
#: The package's modules: the index, and its mean over polygons.
MODULES = ["weather_utci", "weather_zones"]
#: Each starter: its import, its settings, its widgets with their defaults,
#: and the call it returns, its references written as a run writes them, each
#: widget at its default.
STARTERS = {
    "utci-compute": (
        "from weather_utci import utci_grid",
        {"timestamp": 12, "upscale_factor": 1.0},
        "utci_grid(input_0, input_1, timestamp=int(12), upscale_factor=float(1))",
    ),
    "utci-zonal": (
        "from weather_zones import utci_zonal_mean",
        {},
        "utci_zonal_mean(input_0, input_1, input_2)",
    ),
}
#: The chips each starter reads its inputs (#706, #707) and its widgets through.
CHIPS = {
    "utci-compute": ["[!! input_0 !!]", "[!! input_1 !!]", "[!! timestamp !!]", "[!! upscale_factor !!]"],
    "utci-zonal": ["[!! input_0 !!]", "[!! input_1 !!]", "[!! input_2 !!]"],
}
#: What each module offers node code: its ``__all__``.
OFFERED = {"weather_utci": ["utci_grid"], "weather_zones": ["utci_zonal_mean"]}
#: The columns of a UMEP weather file, as UMEP's MetPreprocessor writes its
#: header (``metdata_processor.py``), where ``Td`` is the air temperature.
UMEP_COLUMNS = (
    "%iy id it imin Q* QH QE Qs Qf Wind RH Td press rain Kdn snow ldown fcld wuh xsmd lai_hr Kdiff Kdir Wd"
).split()

NODATA = -9999.0
#: Mean radiant temperature in degrees C: the last cell of the second row is
#: nodata, and 65, 68 and 70 are over 30 degrees above the air at noon.
MRT = [
    [40.0, 50.0, 60.0, 70.0],
    [45.0, 55.0, 65.0, NODATA],
    [35.0, 52.0, 68.0, 62.0],
]
NAN = float("nan")
#: UTCI of each cell at noon (it 12: Td 34.9, Wind 1.8, RH 34) and at 13 (Td
#: 35.9, Wind 1.2, RH 32), as the old code gave it.
UTCI_AT_NOON = [[35.9, 38.3, 40.7, 43.2], [37.1, 39.5, 41.9, NAN], [34.7, 38.7, 42.7, 41.2]]
UTCI_AT_13 = [[36.9, 39.3, 41.8, 44.3], [38.1, 40.6, 43.1, NAN], [35.7, 39.8, 43.8, 42.3]]
#: Read at half its width and height, the raster is one row of two cells: the
#: nearest cells are 55 and the nodata cell.
UTCI_AT_HALF_SIZE = [[39.5, NAN]]
#: The census polygons' mean UTCI at noon: the top-left four cells, the
#: top-right four but the nodata cell, the nodata cell alone, and none.
MEANS_AT_NOON = [(35.9 + 38.3 + 37.1 + 39.5) / 4, (40.7 + 43.2 + 41.9) / 3, NAN, NAN]


def _same(values, expected) -> bool:
    """Whether two lists of rows of floats are equal, NaN where the other is
    NaN, within a millionth."""
    if len(values) != len(expected):
        return False
    for row, wanted in zip(values, expected):
        if len(row) != len(wanted):
            return False
        for value, other in zip(row, wanted):
            if math.isnan(other):
                if not math.isnan(value):
                    return False
            elif value != pytest.approx(other, abs=1e-6):
                return False
    return True


def _manifest() -> dict:
    return json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))


def _template_source(template: str) -> str:
    (entry,) = [t for t in _manifest()["templates"] if t["id"] == template]
    return (PACKAGE / entry["source"]).read_text(encoding="utf-8")


def _widgets(template: str) -> list[dict]:
    """The widgets a new node of *template* starts with, as the manifest declares them."""
    (entry,) = [t for t in _manifest()["templates"] if t["id"] == template]
    return entry.get("widgets") or []


def node_code(template: str, **values) -> str:
    """The template's code with its widgets at *values*, as a person sets
    them in its Widgets tab, else at their defaults, and its references
    written as a run writes them. Each name in *values* is one of its widgets."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    widgets = _widgets(template)
    unknown = sorted(set(values) - {widget["name"] for widget in widgets})
    assert not unknown, f"{template} has no widget {', '.join(unknown)}"
    set_to = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]
    resolved, problems = resolve_references(
        _template_source(template), set_to, "python", inputs=[{"slot": k} for k in range(3)],
    )
    assert problems == [], problems
    return resolved


def run_node(template: str, value, slots, **values):
    """The node's output for *value* on the circles *slots*, its code run as
    the sandbox runs it, its widgets at *values*. The package's modules must
    be staged (``package_modules``)."""
    from utk_curio.sandbox.util.input_names import call_as_node

    body = "\n".join("    " + line for line in node_code(template, **values).splitlines())
    return call_as_node(body, {}, value, slots)


@pytest.fixture()
def package_modules(tmp_path):
    """While the test runs, the package's modules import by name, staged into
    a folder of the run's own as the sandbox stages them
    (``staging.stage_package_modules``). Yields what was staged."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path / "run-weather"
    run.mkdir()
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": MODULES}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield staged


def _write_mrt(path, crs="EPSG:32632", corner=(500000, 5000030)):
    """``MRT`` as a GeoTIFF of 10 m cells in *crs*, its corner at *corner*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=3, count=1, dtype="float32",
        crs=crs, transform=from_origin(*corner, 10, 10), nodata=NODATA,
    ) as handle:
        handle.write(np.asarray(MRT, dtype="float32"), 1)
    return path


@pytest.fixture()
def mrt(tmp_path):
    """``MRT`` in EPSG:32632, opened as Data Loading opens one."""
    import rasterio

    with rasterio.open(_write_mrt(tmp_path / "mrt.tif")) as dataset:
        yield dataset


def _weather():
    """Three hours of Milan's ERA5 table, it 11 to 13, with two of its other
    columns."""
    import pandas as pd

    return pd.DataFrame({
        "%iy": [2022, 2022, 2022],
        "it": [11, 12, 13],
        "Wind": [2.2, 1.8, 1.2],
        "RH": [37, 34, 32],
        "Td": [33.8, 34.9, 35.9],
        "press": [100.0, 99.96, 99.92],
    })


def _census(crs="EPSG:32632", corner=(500000, 5000030)):
    """Four census polygons over ``MRT``'s cells: the top-left four, the
    top-right four (the nodata cell among them), the nodata cell alone, and
    one off the raster, with their ``gt_65`` and a ``name``."""
    import geopandas as gpd
    from shapely.geometry import box

    x, y = corner
    return gpd.GeoDataFrame(
        {"name": ["a", "b", "c", "d"], "gt_65": [120, 85, 40, 7]},
        geometry=[
            box(x, y - 20, x + 20, y),
            box(x + 20, y - 20, x + 40, y),
            box(x + 32, y - 18, x + 38, y - 12),
            box(x + 100000, y - 30, x + 100010, y - 20),
        ],
        crs=crs,
    )


# ---------------------------------------------------------------------------
# The package
# ---------------------------------------------------------------------------

def test_the_package_ships_two_modules_beside_its_two_templates():
    """The index's module and the polygons' module: only ``weather_utci``
    loads ``pythermalcomfort``, whose code numba compiles as it loads, so UTCI
    Zonal Mean never loads it."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    manifest = load_package_manifest(PACKAGE)
    assert [t.template_id for t in manifest.templates] == ["utci-compute", "utci-zonal"]
    assert module_names(PACKAGE, manifest) == frozenset(MODULES)
    imported = {}
    for module in MODULES:
        tree = ast.parse((PACKAGE / "sources" / f"{module}.py").read_text(encoding="utf-8"))
        imported[module] = sorted(
            {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
            | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        )
    assert imported == {
        "weather_utci": ["numpy", "pythermalcomfort", "rasterio"],
        "weather_zones": ["numpy", "rasterstats"],
    }, imported


def test_a_run_of_each_node_is_handed_the_packages_modules(tmp_curio):
    """A run of any node of the package is handed both modules
    (``python_modules.modules_for_node``), so its code imports them by name."""
    from utk_curio.backend.app.packages.application.python_modules import modules_for_node
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_directory("guest", PACKAGE)
    handed = {"root": str(package_dir("guest", PACKAGE.name) / "sources"), "names": MODULES}
    for template in _manifest()["templates"]:
        assert modules_for_node("guest", f"{PACKAGE_ID}/{template['id']}") == handed, template["id"]


@pytest.mark.parametrize("template", sorted(STARTERS))
def test_each_starter_is_its_settings_and_a_call_into_a_module(template):
    """A node's logic is in functions of its package's modules, and its code
    holds its settings and a short call: its docstring, the import of one
    function of a module, and the return of that function's call, which reads
    every setting by its widget's chip. Its settings are its template's
    widgets, each with its default. UTCI from raster + weather and UTCI Zonal
    Mean read their inputs through chips (#706)."""
    imported, settings, call = STARTERS[template]
    code = _template_source(template)
    assert "utk_curio" not in code
    assert [chip for chip in CHIPS[template] if chip not in code] == [], code
    tree = ast.parse("def node():\n" + "\n".join("    " + line for line in node_code(template).splitlines()))
    body = tree.body[0].body
    kinds = [type(statement).__name__ for statement in body]
    assert kinds == ["Expr", "ImportFrom", "Return"], kinds
    assert isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str), ast.dump(body[0])
    assert ast.unparse(body[1]) == imported
    assert {widget["name"]: widget["default"] for widget in _widgets(template)} == settings
    assert ast.unparse(body[-1].value) == call


def test_the_modules_offer_the_functions_their_all_names(package_modules):
    """What node code calls is what each module's ``__all__`` names: each name
    is a function the module defines, whose docstring's first paragraph says
    what it does, and the module defines no other public function. Each
    starter calls one of them, and no module imports Curio's code or calls a
    ``curio_`` function."""
    import importlib
    import inspect

    for name, offered in OFFERED.items():
        module = importlib.import_module(name)
        assert list(module.__all__) == offered, (name, module.__all__)
        public = sorted(
            attr for attr, value in vars(module).items()
            if inspect.isfunction(value) and value.__module__ == name and not attr.startswith("_")
        )
        assert public == sorted(offered), (name, public)
        for function in offered:
            assert (inspect.getdoc(getattr(module, function)) or "").split("\n\n")[0].strip(), (name, function)
        tree = ast.parse(inspect.getsource(module))
        names = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
        names += [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        assert not [m for m in names if m.split(".")[0] == "utk_curio"], (name, names)
        assert not [n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id.startswith("curio_")], name
    for starter in STARTERS.values():
        module, function = starter[0].removeprefix("from ").split(" import ")
        assert function in OFFERED[module] and starter[2].startswith(f"{function}("), starter[0]


# ---------------------------------------------------------------------------
# UTCI from raster + weather
# ---------------------------------------------------------------------------

def test_utci_from_raster_and_weather_at_noon(package_modules, mrt):
    """The index of each cell under the weather of hour 12: NaN where the
    raster has no value, and a value for the cells over 30 degrees above the
    air, which pythermalcomfort's default would make NaN. The grid is lists,
    and its shape ``[width, height]``."""
    grid, shape = run_node("utci-compute", [mrt, _weather()], [0, 1])
    assert isinstance(grid, list) and all(isinstance(row, list) for row in grid)
    assert shape == [4, 3]
    assert _same(grid, UTCI_AT_NOON), grid


def test_utci_from_raster_and_weather_reads_the_hour_its_timestamp_names(package_modules, mrt):
    grid, shape = run_node("utci-compute", [mrt, _weather()], [0, 1], timestamp=13)
    assert shape == [4, 3]
    assert _same(grid, UTCI_AT_13), grid


def test_utci_from_raster_and_weather_reads_the_raster_at_its_upscale_factor(package_modules, mrt):
    grid, shape = run_node("utci-compute", [mrt, _weather()], [0, 1], upscale_factor=0.5)
    assert shape == [2, 1]
    assert _same(grid, UTCI_AT_HALF_SIZE), grid


def test_utci_from_raster_and_weather_fails_on_an_hour_the_table_lacks(package_modules, mrt):
    with pytest.raises(IndexError, match="index 0 is out of bounds for axis 0 with size 0"):
        run_node("utci-compute", [mrt, _weather()], [0, 1], timestamp=99)


def test_the_milan_weather_dataset_says_its_temperature_is_the_air_temperature_utci_reads():
    """``utci_grid`` hands the ``Td`` column to pythermalcomfort as ``tdb``, its
    dry-bulb air temperature, so the dataset's description, which agents read,
    names the air temperature and no dew point."""
    module = (PACKAGE / "sources" / "weather_utci.py").read_text(encoding="utf-8")
    assert re.search(r'tdb = float\(hour\["Td"\]', module), "utci_grid no longer reads Td as tdb"
    manifest = json.loads((REPO / "datasets" / "data.utk.milan-era5-weather@1" / "manifest.json").read_text())
    assert "air temperature" in manifest["description"], manifest["description"]
    assert "dew point" not in manifest["description"], manifest["description"]


# ---------------------------------------------------------------------------
# UTCI Zonal Mean
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("pair", [tuple, list], ids=["a-tuple", "a-list"])
def test_utci_zonal_mean_of_each_census_polygon(package_modules, mrt, pair):
    """Each polygon's mean over the cells whose center it holds, NaN cells
    left out, and NaN for a polygon over no cell with a value. The polygons
    keep their geometry and every column they came with, and gain ``mean``;
    the table handed in is left as it is."""
    census = _census()
    out = run_node("utci-zonal", [mrt, pair([UTCI_AT_NOON, [4, 3]]), census], [0, 1, 2])
    assert list(out.columns) == ["name", "gt_65", "geometry", "mean"]
    assert out.crs.to_epsg() == 32632
    assert out["name"].tolist() == ["a", "b", "c", "d"] and out["gt_65"].tolist() == [120, 85, 40, 7]
    assert str(out["mean"].dtype) == "float64"
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()
    assert out.geometry.geom_equals(_census().geometry).all()
    assert list(census.columns) == ["name", "gt_65", "geometry"], list(census.columns)


def test_utci_zonal_mean_needs_no_column_of_the_polygons(package_modules, mrt):
    """Polygons with no column but their shapes, such as another city's."""
    bare = _census()[["geometry"]]
    out = run_node("utci-zonal", [mrt, (UTCI_AT_NOON, [4, 3]), bare], [0, 1, 2])
    assert list(out.columns) == ["geometry", "mean"]
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()


def test_utci_zonal_mean_measures_polygons_in_another_crs_where_they_lie(package_modules, mrt):
    """Polygons in longitude and latitude have the same means, and come back
    in longitude and latitude, each shape as it was."""
    given = _census().to_crs(4326)
    out = run_node("utci-zonal", [mrt, (UTCI_AT_NOON, [4, 3]), given], [0, 1, 2])
    assert out.crs.to_epsg() == 4326
    assert out.geometry.geom_equals(given.geometry).all()
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()


def test_utci_zonal_mean_places_a_smaller_grid_by_its_shape(package_modules, mrt):
    """A grid read at half the raster's size covers it with cells twice as
    wide and three times as tall: one is the first polygon's, and the other
    is nodata."""
    out = run_node("utci-zonal", [mrt, (UTCI_AT_HALF_SIZE, [2, 1]), _census()], [0, 1, 2])
    assert _same([out["mean"].tolist()], [[39.5, NAN, NAN, NAN]]), out["mean"].tolist()


def test_utci_zonal_mean_keeps_a_census_without_a_crs_as_it_is(package_modules, mrt):
    out = run_node("utci-zonal", [mrt, (UTCI_AT_NOON, [4, 3]), _census(None)], [0, 1, 2])
    assert out.crs is None
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()


def test_utci_zonal_mean_refuses_a_grid_that_is_not_two_dimensional(package_modules, mrt):
    with pytest.raises(ValueError, match=re.escape("Expected 2D UTCI array, got shape=(1, 3, 4), ndim=3")):
        run_node("utci-zonal", [mrt, ([UTCI_AT_NOON], [4, 3]), _census()], [0, 1, 2])


# ---------------------------------------------------------------------------
# The two, wired as the README wires them
# ---------------------------------------------------------------------------

def test_the_two_nodes_wired_together(package_modules, mrt):
    """The index, then its mean over the census polygons."""
    utci = run_node("utci-compute", [mrt, _weather()], [0, 1])
    out = run_node("utci-zonal", [mrt, utci, _census()], [0, 1, 2])
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()
    assert out["gt_65"].tolist() == [120, 85, 40, 7]


def test_another_citys_data_gives_the_same_index_and_means(tmp_path, package_modules):
    """The nodes name no city: the same radiant temperatures and weather south
    of the equator, in São Paulo's UTM zone, over polygons in longitude and
    latitude whose columns are their own, whole numbers for names among
    them."""
    import rasterio

    corner = (333000, 7395030)
    blocks = _census("EPSG:32723", corner).to_crs(4326).rename(columns={"name": "setor", "gt_65": "2010"})
    blocks["setor"] = [355030801000001, 355030801000002, 355030801000003, 355030801000004]
    with rasterio.open(_write_mrt(tmp_path / "south.tif", "EPSG:32723", corner)) as south:
        utci = run_node("utci-compute", [south, _weather()], [0, 1])
        out = run_node("utci-zonal", [south, utci, blocks], [0, 1, 2])
    assert _same(utci[0], UTCI_AT_NOON), utci[0]
    assert out.geometry.bounds["maxy"].max() < 0, out.geometry.bounds
    assert list(out.columns) == ["setor", "2010", "geometry", "mean"]
    assert out["setor"].tolist() == blocks["setor"].tolist()
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()


# ---------------------------------------------------------------------------
# Example 09, Milan's data in the package's nodes
# ---------------------------------------------------------------------------

EXAMPLE_09 = REPO / "docs" / "examples" / "09-heterogeneous-data-linked-views.json"
#: Example 09's nodes that do the package's steps, by id, and the template of
#: each: the index, and its mean over the census polygons.
EXAMPLE_09_STEPS = {
    "ea821796-827b-47ac-8104-4bfb4dc5eb63": "utci-compute",
    "cdb373b6-1b35-47db-bfd7-fe4ae1e9efdc": "utci-zonal",
}
#: Its Data Loading nodes, and the Data Catalog dataset each reads.
EXAMPLE_09_LOADERS = {
    "c80722e7-8960-4308-8f1d-90b121acf126": "data.utk.milan-mrt",
    "48a522cd-b1d7-4947-98c2-fb50e07f1d82": "data.utk.milan-era5-weather",
    "4b7c2234-d107-4531-b890-5c582efbe444": "data.utk.milan-census-gt65",
}
MRT_LOADER, WEATHER_LOADER, CENSUS_LOADER = EXAMPLE_09_LOADERS
#: Its views: the map, the scatter and the box plot.
EXAMPLE_09_VIEWS = {
    "6c4aa6a8-45eb-480e-bb3d-3fd54d13325b", "3334485c-50ad-4adf-9574-45f8a9704860",
    "bcded943-0536-4d5b-adeb-e51dfc28afba",
}


def _example_09_nodes() -> dict:
    """Example 09's nodes, by id, as the shipped file holds them."""
    spec = json.loads(EXAMPLE_09.read_text(encoding="utf-8"))
    return {node["id"]: node for node in spec["dataflow"]["nodes"]}


def _example_09_step(node_id: str, value, slots):
    """The output of example 09's node *node_id* for *value* on the circles
    *slots*: its code as the shipped file holds it, its widgets at the values
    the file gives them, run as the sandbox runs it. The package's modules
    must be staged (``package_modules``)."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    node = _example_09_nodes()[node_id]
    code, problems = resolve_references(
        node["content"], (node.get("metadata") or {}).get("widgets") or [], "python",
        inputs=[{"slot": slot} for slot in slots],
    )
    assert problems == [], (node_id, problems)
    body = "\n".join("    " + line for line in code.splitlines())
    return call_as_node(body, {}, value, slots)


def _dataset_file(dataset_id: str) -> tuple[Path, str]:
    """A shipped dataset's file, and its format."""
    folder = REPO / "datasets" / f"{dataset_id}@1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return folder / manifest["dataFile"], manifest["format"]


def _run_loader(node_id: str):
    """``(output, file)``: the output of example 09's loader *node_id*, its
    code run as the sandbox runs it, with ``curio_load_data`` reading the
    dataset's shipped file as the sandbox reads it, and that file."""
    from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
    from utk_curio.sandbox.util.input_names import call_as_node

    dataset_id = EXAMPLE_09_LOADERS[node_id]
    path, fmt = _dataset_file(dataset_id)
    namespace: dict = {}
    install_catalog_helpers(
        namespace, data_path={dataset_id: str(path)}.__getitem__,
        formats={dataset_id: {"format": fmt}}, collections=None, media_dir=None, models=None,
    )
    body = "\n".join("    " + line for line in _example_09_nodes()[node_id]["content"].splitlines())
    return call_as_node(body, namespace), path


@pytest.mark.parametrize("node_id", sorted(EXAMPLE_09_LOADERS), ids=lambda node_id: EXAMPLE_09_LOADERS[node_id])
def test_example_09_loads_each_dataset_with_data_loading(node_id):
    """The dataflow loads Milan's data, not the package: a Data Loading node
    whose whole code is the read of its dataset."""
    node = _example_09_nodes()[node_id]
    assert node["type"] == "curio.builtin/data-loading"
    assert node["content"] == f'return curio_load_data("{EXAMPLE_09_LOADERS[node_id]}")\n'


def test_example_09_loads_the_raster_open_as_rasterio_opens_it():
    """An open rasterio dataset, which the next nodes read as a raster, with
    the grid and the cells ``rasterio.open`` gives of the file."""
    import numpy as np
    import rasterio

    out, path = _run_loader(MRT_LOADER)
    try:
        assert isinstance(out, rasterio.io.DatasetReader) and not out.closed, type(out)
        with rasterio.open(path) as read:
            assert (out.crs, out.transform, out.shape, out.count, out.nodata) == (
                read.crs, read.transform, read.shape, read.count, read.nodata,
            )
            np.testing.assert_array_equal(out.read(), read.read())
    finally:
        out.close()


def test_example_09_loads_the_weather_table_as_pandas_reads_it():
    """A DataFrame, not a GeoDataFrame, equal to ``pandas.read_csv`` of the
    file, so UTCI from raster + weather finds its ``it``, ``Td``, ``Wind`` and
    ``RH`` columns."""
    import pandas as pd

    out, path = _run_loader(WEATHER_LOADER)
    assert type(out) is pd.DataFrame, type(out)
    pd.testing.assert_frame_equal(out, pd.read_csv(path))
    assert {"it", "Td", "Wind", "RH"} <= set(out.columns), list(out.columns)


def test_example_09_loads_the_census_polygons_as_geopandas_reads_them():
    """A GeoDataFrame equal to ``geopandas.read_file`` of the file, its CRS
    and ``gt_65`` among them."""
    import geopandas as gpd
    from geopandas.testing import assert_geodataframe_equal

    out, path = _run_loader(CENSUS_LOADER)
    assert isinstance(out, gpd.GeoDataFrame), type(out)
    assert_geodataframe_equal(out, gpd.read_file(path))
    assert out.crs is not None and "gt_65" in out.columns, (out.crs, list(out.columns))


#: What computes the index and its zonal mean: the libraries, and their calls.
BY_HAND = {"pythermalcomfort", "rasterstats", "utci", "zonal_stats"}


def test_example_09_does_the_packages_steps_with_the_packages_nodes():
    """Each of example 09's steps that a template of the package does is that
    template's node, so the dataflow shows the package's nodes: each holds its
    template's code, the call of a function of the package's modules, and its
    template's widgets, which hold its settings."""
    nodes = _example_09_nodes()
    assert {node_id: nodes[node_id]["type"] for node_id in EXAMPLE_09_STEPS} == {
        node_id: f"{PACKAGE_ID}/{template}" for node_id, template in EXAMPLE_09_STEPS.items()
    }
    for node_id, template in EXAMPLE_09_STEPS.items():
        node = nodes[node_id]
        assert node["content"] == _template_source(template), (node_id, node["content"][:200])
        widgets = (node.get("metadata") or {}).get("widgets") or []
        assert [{key: value for key, value in widget.items() if key != "value"} for widget in widgets] == (
            _widgets(template)
        ), (node_id, widgets)


def test_no_node_of_example_09_computes_the_index_or_its_zonal_mean_in_its_own_code():
    """The Universal Thermal Climate Index and its mean over the census
    polygons are computed in the package's modules, once: no Python node of
    example 09 imports ``pythermalcomfort`` or ``rasterstats`` in its own
    code, or calls their ``utci`` or ``zonal_stats``."""
    from utk_curio.backend.app.execution.code_references import REFERENCE_RE
    from utk_curio.backend.app.execution.workflow_spec import PY_CODE_TYPES, normalize_type

    by_hand = {}
    for node_id, node in _example_09_nodes().items():
        if normalize_type(node["type"]) not in PY_CODE_TYPES:
            continue
        code = REFERENCE_RE.sub("None", node["content"])
        tree = ast.parse("def node():\n" + "\n".join("    " + line for line in code.splitlines()))
        names = {alias.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for alias in n.names}
        names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        names |= {
            n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            for n in ast.walk(tree) if isinstance(n, ast.Call)
        }
        if names & BY_HAND:
            by_hand[node_id] = sorted(names & BY_HAND)
    assert by_hand == {}, by_hand


def test_example_09s_steps_give_what_its_python_nodes_gave(package_modules, mrt):
    """Example 09's own nodes, wired as the example wires them, at the
    settings the example gives them, on the inputs built here: the index at
    noon, and its mean over each census polygon. These are the values its
    Python nodes gave before they became the package's nodes, at hour 12, the
    raster read at its own size."""
    steps = {template: node_id for node_id, template in EXAMPLE_09_STEPS.items()}
    grid, shape = _example_09_step(steps["utci-compute"], [mrt, _weather()], [0, 1])
    assert shape == [4, 3]
    assert _same(grid, UTCI_AT_NOON), grid
    out = _example_09_step(steps["utci-zonal"], [mrt, (grid, shape), _census()], [0, 1, 2])
    assert _same([out["mean"].tolist()], [MEANS_AT_NOON]), out["mean"].tolist()
    assert out["gt_65"].tolist() == [120, 85, 40, 7]


def test_example_09s_views_read_the_zonal_mean_as_it_comes():
    """The map, the scatter and the box plot each read the zonal mean's
    table, with no step between: the map places it by the coordinate system
    the census file declares, and the box plot plots its ``gt_65``."""
    import geopandas as gpd

    (zonal,) = [node_id for node_id, template in EXAMPLE_09_STEPS.items() if template == "utci-zonal"]
    edges = json.loads(EXAMPLE_09.read_text(encoding="utf-8"))["dataflow"]["edges"]
    feeds = {(e["source"], e["target"]) for e in edges if e.get("type") != "Interaction"}
    assert {pair for pair in feeds if pair[1] in EXAMPLE_09_VIEWS} == {(zonal, view) for view in EXAMPLE_09_VIEWS}
    assert set(_example_09_nodes()) == {*EXAMPLE_09_STEPS, *EXAMPLE_09_LOADERS, *EXAMPLE_09_VIEWS}
    census, _fmt = _dataset_file(EXAMPLE_09_LOADERS[CENSUS_LOADER])
    assert gpd.read_file(census, rows=1).crs.to_epsg() == 32632


def test_every_census_tract_of_milan_has_a_cell_with_a_value():
    """Why no step of example 09 leaves tracts out before the map: each of the
    6,085 holds the center of a raster cell with a value, so each has a mean,
    and none would stretch the map's colors from 0."""
    import numpy as np
    import rasterio
    from rasterio.features import rasterize

    census, _fmt = _dataset_file(EXAMPLE_09_LOADERS[CENSUS_LOADER])
    raster, _fmt = _dataset_file(EXAMPLE_09_LOADERS[MRT_LOADER])
    tracts = json.loads(census.read_text(encoding="utf-8"))["features"]
    with rasterio.open(raster) as src:
        valued = ~np.ma.getmaskarray(src.read(1, masked=True))
        tract_of = rasterize(
            ((tract["geometry"], n) for n, tract in enumerate(tracts, start=1)),
            out_shape=src.shape, transform=src.transform, fill=0, dtype="int32",
        )
    cells = np.bincount(tract_of[valued], minlength=len(tracts) + 1)[1:]
    assert len(tracts) == 6085
    assert int((cells == 0).sum()) == 0


def test_the_milan_weather_dataset_is_a_umep_weather_file():
    """The table the index reads is in a standard form, the columns UMEP
    writes, so another city's file has the same names."""
    path, _fmt = _dataset_file(EXAMPLE_09_LOADERS[WEATHER_LOADER])
    header = path.read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",") == UMEP_COLUMNS
    assert {"it", "Td", "Wind", "RH"} <= set(UMEP_COLUMNS)
