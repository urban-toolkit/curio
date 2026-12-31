"""SCOUT's raster nodes in Curio, the Raster Calculator and SCOUT's building
rasterizer (#662, step 17; the plan for #914, step 28.1), the nodes of
Rasterization (``curio.rasterization@1``).

The raster nodes: the Raster Calculator, which left the built-in nodes, and
Rasterize Buildings, which came from ``scout.raster-conversion@1``, now gone.
Each is a Python node that opens with the starter the package ships in
``sources/`` (the calculator's is run by the sandbox's
``test_raster_nodes.py``), and every shipped dataflow with a node of the
package names the package in its lockfile.

The proof: the package's port of SCOUT's ``convert_raster``, called as SCOUT's
high-rise shadow example calls it, turns the buildings SCOUT committed for that
example into the four zoom-16 height tiles SCOUT committed for them, each
within one gray level. Both are SCOUT's own files, copied unchanged into
``fixtures/scout/`` (see its ``ATTRIBUTION.md``).

The node: its template, with the widgets its manifest declares, resolved the
way a run resolves a node's widgets, runs in the sandbox with its package's
modules (#719). It returns one raster of heights: SCOUT's tiles side by side,
no data where ``convert_raster`` wrote no tile, a raster the Autark node's
raster path (#718) loads; and each widget reaches the call.

Package code is imported inside each test, through a run's staged copy of the
package's modules, so a checkout without the package or its libraries fails
each test on its own and no bytecode lands in ``packages/``.
"""
from __future__ import annotations

import ast
import contextlib
import importlib
import json
import re
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE_ID = "curio.rasterization"
PACKAGE = REPO / "packages" / f"{PACKAGE_ID}@1"
SOURCES = PACKAGE / "sources"
MODULE = "scout_rasters"
NODE_TYPE = f"{PACKAGE_ID}/rasterize-buildings"
CALCULATOR_TYPE = f"{PACKAGE_ID}/raster-calculator"
#: The package Rasterize Buildings came from, retired with no alias.
RETIRED = "scout.raster-conversion"
EXAMPLE = REPO / "docs" / "examples" / "24-scout-shadow-model-chicago-loop.json"
#: The dataflows Curio ships: the numbered examples, the test dataflows and
#: their prompt fixtures.
SHIPPED_JSON = ("docs/examples/*.json", "docs/examples/dataflows/*.json",
                "docs/examples/prompts/*.json", "docs/examples/prompts/dataflows/*.json")

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "scout"
BUILDINGS = FIXTURES / "A_buildings.geojson"
SCOUT_TILES = FIXTURES / "A_rasters"
TILE_NAMES = [
    "16_16814_24355.png",
    "16_16814_24356.png",
    "16_16815_24355.png",
    "16_16815_24356.png",
]
#: What #718's Autark raster path loads at its own size (utils/raster/rasterLoad.ts).
AUTARK_MAX_CELLS = 4096 * 4096
AUTARK_MAX_SIDE = 8192


def _manifest() -> dict:
    return json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))


def _template(template_id: str = "rasterize-buildings") -> dict:
    (template,) = [t for t in _manifest()["templates"] if t["id"] == template_id]
    return template


def _gray(path_or_png):
    """A tile's gray levels as ints, from its file or its ``png`` value; the
    format Deep Umbra decodes: one 8-bit channel, 256 by 256."""
    import base64
    import io

    import numpy as np
    from PIL import Image

    source = path_or_png if isinstance(path_or_png, Path) else io.BytesIO(base64.b64decode(path_or_png))
    with Image.open(source) as image:
        assert image.format == "PNG" and image.mode == "L" and image.size == (256, 256), (
            image.format, image.mode, image.size,
        )
        return np.asarray(image).astype(int)


def _worst(ours, theirs) -> int:
    import numpy as np

    return int(np.abs(ours - theirs).max())


@contextlib.contextmanager
def scout_modules(tmp_path):
    """``(convert_to_raster, node_outputs)``, importable the way a run of the
    package's node imports them: staged into a folder of the run's own."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path / "run"
    run.mkdir()
    staged = stage_package_modules({"root": str(SOURCES), "names": [MODULE]}, str(run))
    assert staged == {"root": "package_modules", "names": [MODULE]}, staged
    with importable(str(run / staged["root"]), staged["names"]):
        yield (
            importlib.import_module(f"{MODULE}.convert_to_raster"),
            importlib.import_module(f"{MODULE}.node_outputs"),
        )


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A sandbox store of the test's own, as the sandbox suites make one."""
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    release_connection()
    init_db()
    yield tmp_path
    release_connection()


def _buildings():
    import geopandas as gpd

    return gpd.read_file(BUILDINGS)


def _with_values(**values) -> list:
    """The manifest's widgets, with *values* set as a user sets them."""
    widgets = [dict(widget) for widget in _template()["widgets"]]
    for widget in widgets:
        if widget["name"] in values:
            widget["value"] = values[widget["name"]]
    return widgets


def run_node(buildings, workspace, *, fails=False, **values):
    """Run the node's template, its widgets at *values*, on *buildings* in the
    sandbox, in process: ``(artifact id, output)``, or with *fails* the
    node's error text."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.app.worker import _worker_init, execute_code
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    template = _template()
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")
    code, problems = resolve_references(source, _with_values(**values), "python", inputs=[{"slot": 0}])
    assert problems == [], problems
    _worker_init()
    art_id = save_to_duckdb(buildings, node_id="buildings")
    result = execute_code(
        textwrap.indent(code, "    "), art_id, NODE_TYPE, "geodataframe",
        save_dataset=False, media_dir=str(workspace / "media"),
        package_modules={"root": str(SOURCES), "names": [MODULE]},
    )
    if fails:
        assert result["stderr"], f"the node ran: {result['output']}"
        return result["stderr"]
    assert result["stderr"] == "", result["stderr"]
    assert result["output"]["dataType"] == "raster", result["output"]
    return result["output"]["path"], load_from_duckdb(result["output"]["path"])


# ---------------------------------------------------------------------------
# The package
# ---------------------------------------------------------------------------

def test_the_package_holds_the_raster_calculator_rasterize_buildings_and_zonal_mean():
    """Rasterization: one read-only package of the three raster nodes, each a
    computation node with its own icon and place in the package's palette
    group, and the
    module Rasterize Buildings' code imports."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    manifest = load_package_manifest(PACKAGE)
    assert (manifest.package_id, manifest.major, manifest.name, manifest.publisher, manifest.license) == (
        PACKAGE_ID, 1, "Rasterization", "Curio", "MIT",
    )
    assert manifest.read_only is True and manifest.kind == "node"
    assert [(t.template_id, t.label, t.category, t.icon_ref) for t in manifest.templates] == [
        ("raster-calculator", "Raster Calculator", "computation", "fa-solid:calculator"),
        ("rasterize-buildings", "Rasterize Buildings", "computation", "fa-solid:city"),
        ("zonal-mean", "Zonal Mean", "computation", "fa-solid:draw-polygon"),
    ]
    orders = [t.palette_order for t in manifest.templates]
    assert all(isinstance(order, int) for order in orders) and orders == sorted(set(orders)), orders
    assert sorted(p.name for p in SOURCES.iterdir() if p.is_dir()) == [MODULE]


def test_the_raster_calculator_gives_a_raster_or_a_table_of_statistics():
    """One Raster Calculator: its operations work cell by cell and give a
    raster, or take a raster's statistics and give a table of one row. Its
    input circles take rasters, layers its code reads as zones or a mask, or
    a JSON value its code reads as it is, such as a region's corners. It is
    the node the built-in one was: Python code that a drop opens with
    its operations listed, the starter the package ships, as Rasterize
    Buildings opens with its own. The starter is a starting point, not the
    node's whole content, so an agent's plan creates the node empty for Solve
    to write."""
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    manifest = load_package_manifest(PACKAGE)
    (calculator,) = [t for t in manifest.templates if t.template_id == "raster-calculator"]
    assert calculator.label == "Raster Calculator"
    assert [sorted(port.types) for port in calculator.output_ports] == [["DATAFRAME", "RASTER"]]
    assert [(port.types, port.cardinality) for port in calculator.input_ports] == [
        (["RASTER", "GEODATAFRAME", "JSON"], "[1,3]"),
    ]
    for words in ("add, subtract, multiply or divide", "choose", "Statistics: the mean, median, minimum, maximum and count",
                  "a table of one row"):
        assert words in calculator.description, calculator.description
    assert (calculator.behavior, calculator.editor, calculator.engine) == ("code", "code", "python")
    assert calculator.has_code and calculator.has_widgets and not calculator.has_grammar
    assert calculator.source == "sources/raster-calculator.py" and (PACKAGE / calculator.source).is_file()
    assert calculator.starter_is_content is False and not calculator.widgets


def test_a_dropped_node_of_each_template_opens_with_its_starter(tmp_curio):
    """The starters the canvas fills a freshly dropped node from, once the
    package is added: each template's source file, named for the file, the
    Raster Calculator's as the others'."""
    from utk_curio.backend.app.packages.application.starters import generate_package_starters
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    install_package_from_directory("guest", PACKAGE)
    starters = {starter["type"]: starter for starter in generate_package_starters("guest")}
    for template_id in ("raster-calculator", "rasterize-buildings", "zonal-mean"):
        starter = starters.get(f"{PACKAGE_ID}/{template_id}@1")
        assert starter is not None, (template_id, sorted(starters))
        source = (SOURCES / f"{template_id}.py").read_text(encoding="utf-8")
        assert (starter["name"], starter["code"]) == (template_id, source)


def test_the_nodes_run_and_are_checked_as_python_code_nodes():
    """A template with the ``code`` behavior, Python and a code editor is a
    Python Computation node to the runner's offline tables and to the e2e
    suite (``workflow_spec``), which plays it, reads its editor and compares
    its output with a run of its own: each of the package's nodes."""
    from utk_curio.backend.app.execution.workflow_spec import classify_node, normalize_type

    for node_type in (CALCULATOR_TYPE, NODE_TYPE, f"{PACKAGE_ID}/zonal-mean"):
        assert normalize_type(f"{node_type}@1") == "PYTHON_COMPUTATION", node_type
        assert classify_node(normalize_type(node_type)) == "code", node_type


def test_raster_conversion_is_retired_and_no_shipped_dataflow_names_the_old_types():
    """``scout.raster-conversion@1`` is gone, with no alias: no package folder,
    and no shipped dataflow or prompt fixture names it or the built-in
    Raster Calculator's type."""
    assert not (REPO / "packages" / f"{RETIRED}@1").exists()
    named = []
    for pattern in SHIPPED_JSON:
        for path in sorted(REPO.glob(pattern)):
            text = path.read_text(encoding="utf-8")
            for old in (f"{RETIRED}/", f"{RETIRED}@1", "curio.builtin/raster-calculator"):
                if old in text:
                    named.append((path.relative_to(REPO).as_posix(), old))
    assert not named, named


def test_every_shipped_dataflow_with_a_raster_node_declares_the_package():
    """A dataflow's lockfile is how opening it, a scenario dropped from it and
    ``--with-examples`` add the package: each shipped dataflow with one of the
    package's nodes names ``curio.rasterization@1``, and so does each with a
    node of a package that needs it, and no other does. A package needs it when
    it names it in ``dependencies.packages`` (Media, whose Mosaic Rasters calls
    its mosaic) or names a package that needs it (SAM 3, which names Media):
    adding such a package writes every package it needs, and theirs in turn,
    in the dataflow's lockfile (``project_packages.install_to_project``)."""
    names = {}
    for manifest_path in sorted((REPO / "packages").glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        packages = (manifest.get("dependencies") or {}).get("packages") or {}
        names[manifest["id"]] = {str(key).split("@")[0] for key in packages}
    needing = {PACKAGE_ID}
    while more := {package for package, named in names.items() if named & needing} - needing:
        needing |= more
    dependents = needing - {PACKAGE_ID}
    with_a_raster_node, with_a_node, with_a_dependents_node, declaring = set(), set(), set(), set()
    for pattern in SHIPPED_JSON[:2]:
        for path in sorted(REPO.glob(pattern)):
            dataflow = json.loads(path.read_text(encoding="utf-8")).get("dataflow") or {}
            key = path.relative_to(REPO).as_posix()
            types = {str(n.get("type", "")).split("@")[0] for n in dataflow.get("nodes") or []}
            if types & {NODE_TYPE, CALCULATOR_TYPE}:
                with_a_raster_node.add(key)
            if any(node_type.startswith(f"{PACKAGE_ID}/") for node_type in types):
                with_a_node.add(key)
            if any(node_type.split("/")[0] in dependents for node_type in types):
                with_a_dependents_node.add(key)
            if f"{PACKAGE_ID}@1" in (dataflow.get("packages") or []):
                declaring.add(key)
    assert with_a_raster_node == {
        "docs/examples/24-scout-shadow-model-chicago-loop.json",
        "docs/examples/49-x-weather-heavy-rain.json",
        "docs/examples/dataflows/chicago-loop-shadow-towers.json",
        "docs/examples/dataflows/crown-heights-1550-bedford-shadow.json",
        "docs/examples/dataflows/lower-manhattan-park-shade.json",
        "docs/examples/dataflows/quad-cities-flood-vulnerability.json",
    }, with_a_raster_node
    # The Vega-Lite package holds the charts: only a raster node is this one's.
    assert with_a_node == with_a_raster_node, with_a_node
    assert declaring == with_a_node | with_a_dependents_node, (declaring, with_a_node, with_a_dependents_node)
    assert {
        "docs/examples/18-storage-orthorectified-imagery.json",
        "docs/examples/21-storage-photos-and-videos.json",
        "docs/examples/22-storage-audio-recordings.json",
        "docs/examples/31-sideseeing-objects-along-a-walk.json",
    } <= with_a_dependents_node, sorted(with_a_dependents_node)


# ---------------------------------------------------------------------------
# The proof
# ---------------------------------------------------------------------------

def test_scouts_buildings_become_scouts_committed_tiles(tmp_path):
    """SCOUT's call, on SCOUT's committed buildings, writes SCOUT's committed
    tiles: the same four files, each within one gray level."""
    with scout_modules(tmp_path) as (convert, _outputs):
        out = tmp_path / "A_rasters"
        convert.convert_raster(vector_in=str(BUILDINGS), attribute="height", zoom=16, raster_out=str(out))
    assert sorted(p.name for p in out.iterdir()) == TILE_NAMES
    worst = {name: _worst(_gray(out / name), _gray(SCOUT_TILES / name)) for name in TILE_NAMES}
    assert all(levels <= 1 for levels in worst.values()), worst
    # Not two blank images agreeing: each of SCOUT's tiles holds buildings.
    assert all(_gray(SCOUT_TILES / name).max() > 0 for name in TILE_NAMES)


def test_the_eight_bit_conversion_is_opencvs(tmp_path):
    """``create_image`` writes with Pillow what ``cv2.imwrite`` wrote: a float
    image rounded half to even, saturated to 0..255, NaN and infinities 0."""
    import numpy as np

    with scout_modules(tmp_path) as (convert, _outputs):
        values = np.array([[0.4, 0.5, 1.5, 2.5, 254.5, 255.5, 300.0, -3.0, np.nan, np.inf, -np.inf]])
        assert convert.to_uint8(values).tolist() == [[0, 0, 2, 2, 254, 255, 255, 0, 0, 0, 0]]


# ---------------------------------------------------------------------------
# The template
# ---------------------------------------------------------------------------

def test_the_template_declares_the_widgets_its_source_reads():
    template = _template()
    assert template["hasWidgets"] is True
    assert {w["name"]: w["default"] for w in template["widgets"]} == {
        "attribute": "height", "zoom": 16, "max_height": 550,
    }
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")
    assert re.findall(r"\[!!\s*(\w+)\s*!!\]", source) == ["attribute", "zoom", "max_height"]


def test_its_one_output_is_a_raster():
    """One buildings layer in, one raster of heights out: no table of tiles."""
    template = _template()
    assert template["inputPorts"] == [{"cardinality": "1", "types": ["GEODATAFRAME"]}]
    assert template["outputPorts"] == [{"cardinality": "1", "types": ["RASTER"]}]


def test_the_shipped_dataflow_runs_the_template_as_the_palette_drops_it():
    """Example 24 is how its CI run reaches this package: its node holds the
    template's own source and widgets, so the example cannot drift from what
    the package ships. Its lockfile names the package beside the model package
    of Deep Umbra, which reads the node's raster."""
    spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
    assert spec["packages"] == [f"{PACKAGE_ID}@1", "model.scout.deep-umbra@1"]
    (node,) = [n for n in spec["nodes"] if n["type"] == NODE_TYPE]
    template = _template()
    assert node["content"] == (PACKAGE / template["source"]).read_text(encoding="utf-8")
    assert node["metadata"]["widgets"] == template["widgets"]


# ---------------------------------------------------------------------------
# The node, in the sandbox
# ---------------------------------------------------------------------------

def _levels(cells):
    """A raster's heights back as the gray levels they were drawn from (level
    times 550 over 255), checked to be whole levels."""
    import numpy as np

    levels = np.asarray(cells, dtype="float64") * (255.0 / 550.0)
    assert np.abs(levels - np.rint(levels)).max() < 1e-3
    return np.rint(levels).astype(int)


def _blocks(cells, columns: int = 2, rows: int = 2) -> dict:
    """``{(column, row): the tile's 256 by 256 cells}``; columns of tiles run
    west to east with x, rows north to south with y."""
    return {
        (column, row): cells[256 * row:256 * (row + 1), 256 * column:256 * (column + 1)]
        for row in range(rows) for column in range(columns)
    }


def test_the_node_returns_one_raster_of_scouts_tiles(workspace):
    """One raster out: SCOUT's four tiles side by side in EPSG:3395, each cell
    a height in metres whose gray level is within one of SCOUT's committed
    tile's. NaN names its no data, and no cell is no data, since a building
    lies near every one of the four tiles."""
    import numpy as np
    import rasterio

    from utk_curio.sandbox.util.rasters import epsg_name

    _art_id, raster = run_node(_buildings(), workspace)
    try:
        assert isinstance(raster, rasterio.io.DatasetReader)
        assert epsg_name(raster.crs) == "EPSG:3395"
        assert (raster.width, raster.height, raster.count) == (512, 512, 1)
        assert raster.dtypes[0] == "float32"
        assert raster.nodata is not None and np.isnan(raster.nodata), raster.nodata
        assert raster.descriptions == ("height (m)",)
        cells = raster.read(1)
        assert not np.isnan(cells).any()
        tags = raster.tags()
        assert (tags["zoom"], tags["tile_x"], tags["tile_y"], tags["max_height"]) == ("16", "16814", "24355", "550.0")
        worst = {
            f"16_{16814 + column}_{24355 + row}.png": _worst(_levels(block), _gray(SCOUT_TILES / f"16_{16814 + column}_{24355 + row}.png"))
            for (column, row), block in _blocks(cells).items()
        }
        assert sorted(worst) == TILE_NAMES
        assert all(levels <= 1 for levels in worst.values()), worst
    finally:
        raster.close()


def test_tiles_convert_raster_never_writes_are_no_data(workspace, tmp_path):
    """Two buildings in diagonal tiles: SCOUT's ``convert_raster`` writes those
    two tiles and not the two beside them, as it writes a tile only where a
    building is near. The raster spans the four, and the two it never wrote
    are no data, which a masked read leaves out, while each written tile is
    ``convert_raster``'s, its ground a height of 0."""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import box

    zoom, x, y = 16, 16814, 24355
    centres = [_tile_corner(x + 0.5, y + 0.5, zoom), _tile_corner(x + 1.5, y + 1.5, zoom)]
    buildings = gpd.GeoDataFrame(
        {"height": [120.0, 300.0]},
        geometry=[box(lon - 0.0005, lat - 0.0003, lon + 0.0005, lat + 0.0003) for lon, lat in centres],
        crs="EPSG:4326",
    )
    with scout_modules(tmp_path) as (convert, _outputs):
        written_folder = tmp_path / "written"
        convert.convert_raster(vector_in=buildings, attribute="height", zoom=zoom, raster_out=str(written_folder))
    written = sorted(p.name for p in written_folder.iterdir())
    assert written == [f"{zoom}_{x}_{y}.png", f"{zoom}_{x + 1}_{y + 1}.png"], written

    _art_id, raster = run_node(buildings, workspace)
    try:
        assert (raster.width, raster.height) == (512, 512)
        assert (raster.tags()["tile_x"], raster.tags()["tile_y"]) == (str(x), str(y))
        assert raster.nodata is not None and np.isnan(raster.nodata), raster.nodata
        holding = []
        for (column, row), block in _blocks(raster.read(1)).items():
            name = f"{zoom}_{x + column}_{y + row}.png"
            if np.isnan(block).all():
                continue
            holding.append(name)
            assert not np.isnan(block).any(), f"{name} is written and partly no data"
            assert np.array_equal(_levels(block), _gray(written_folder / name)), name
        assert sorted(holding) == written, f"tiles holding heights {holding}, tiles written {written}"
        # Only the written tiles' cells are values: 2 tiles of 256 by 256.
        assert int(raster.read(1, masked=True).count()) == 2 * 256 * 256
    finally:
        raster.close()


def test_the_mosaic_lies_on_the_tiles_corners(workspace):
    """The raster's grid is the tiles' own: its corners are the outer corners
    of its corner tiles in EPSG:3395, where ``compute_tile`` draws them."""
    from pyproj import Transformer

    _art_id, mosaic = run_node(_buildings(), workspace)
    try:
        to_3395 = Transformer.from_crs(4326, 3395, always_xy=True)
        west, north = to_3395.transform(*_tile_corner(16814, 24355, 16))
        east, south = to_3395.transform(*_tile_corner(16816, 24357, 16))
        a, b, c, d, e, f = tuple(mosaic.transform)[:6]
        assert b == 0 and d == 0
        assert c == pytest.approx(west, abs=1e-6) and f == pytest.approx(north, abs=1e-6)
        assert c + 512 * a == pytest.approx(east, abs=1e-6)
        # Rows of tiles differ in height by millionths of a cell.
        assert f + 512 * e == pytest.approx(south, abs=0.01 * abs(e))
    finally:
        mosaic.close()


def _tile_corner(x, y, zoom):
    """``(lon, lat)`` of a tile's north-west corner, as SCOUT's ``num2deg``."""
    import math

    n = 2.0 ** zoom
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return x / n * 360.0 - 180.0, lat


def test_the_mosaic_is_a_raster_the_autark_node_loads(workspace, raster_route):
    """What #718's raster route serves for the node's raster, and what the
    Autark node then requires of it: an EPSG CRS, a north-up grid, at most
    4096 by 4096 cells and 8192 on a side."""
    from rasterio.io import MemoryFile

    art_id, mosaic = run_node(_buildings(), workspace)
    try:
        payload, meta = raster_route(art_id, max_cells=AUTARK_MAX_CELLS, max_side=AUTARK_MAX_SIDE)
        assert meta["crs"] == "EPSG:3395"
        a, b, c, d, e, f = meta["transform"]
        assert b == 0 and d == 0 and a > 0 and e < 0
        assert (meta["width"], meta["height"], meta["count"]) == (512, 512, 1)
        with MemoryFile(payload) as memory, memory.open() as served:
            assert served.crs == mosaic.crs and served.transform == mosaic.transform
            assert (served.read(1) == mosaic.read(1)).all()
    finally:
        mosaic.close()


def test_each_widget_reaches_the_call(workspace):
    """A value set in each widget changes the raster the node returns."""
    import numpy as np

    default = run_node(_buildings(), workspace)[1]
    try:
        heights = default.read(1)
        levels = _levels(heights)

        # Zoom 15: one column of two tiles, x 8407 and y 12177 to 12178.
        with run_node(_buildings(), workspace, zoom=15)[1] as zoomed:
            tags = zoomed.tags()
            assert (tags["zoom"], tags["tile_x"], tags["tile_y"]) == ("15", "8407", "12177"), tags
            assert (zoomed.width, zoomed.height) == (256, 512)

        # Half the maximum height: every gray level doubles.
        with run_node(_buildings(), workspace, max_height=275)[1] as lower:
            assert lower.tags()["max_height"] == "275.0"
            assert (lower.width, lower.height) == (default.width, default.height)
            doubled = np.rint(lower.read(1).astype("float64") * (255.0 / 275.0)).astype(int)
            assert _worst(doubled, np.clip(2 * levels, 0, 255)) <= 1
            assert doubled.max() > levels.max()

        renamed = _buildings().rename(columns={"height": "roof_m"})
        with run_node(renamed, workspace, attribute="roof_m")[1] as by_column:
            assert np.array_equal(by_column.read(1), heights)
    finally:
        default.close()


def test_a_building_with_no_number_in_its_height_column_has_the_height_an_autark_map_draws(tmp_path):
    """A building with no number in the height column is as tall as an Autark
    map draws it: its ``height`` or ``building:height``, else 3.4 m a level,
    when above its base, else 6 m above that base (``min_height``, or 3.4 m a
    level of ``min_level`` or ``building:min_level``), the height Curio gives a
    building with none. A number is kept as it is, 0 among them."""
    import numpy as np
    import pandas as pd

    rows = [
        ({"height": 12.0}, 12.0),
        ({"building:levels": "3"}, 3 * 3.4),
        ({"building:height": "30", "building:levels": 2}, 30.0),
        ({}, 6.0),
        ({"min_height": "10"}, 16.0),
        ({"building:min_level": 2}, 2 * 3.4 + 6.0),
        ({"building:levels": 1, "min_height": 8}, 14.0),
        ({"height": 0.0}, 0.0),
    ]
    frame = pd.DataFrame([values for values, _ in rows])
    with scout_modules(tmp_path) as (_convert, outputs):
        assert np.allclose(outputs.drawn_heights(frame, "height").to_numpy(), [height for _, height in rows])
        # A column of another name reads the building's height key after it.
        roofs = pd.DataFrame({"roof_m": [np.nan, 22.0], "height": ["25", None]})
        assert np.allclose(outputs.drawn_heights(roofs, "roof_m").to_numpy(), [25.0, 22.0])


#: The canvas's heights at use, which an Autark map draws.
CANVAS_HEIGHTS = REPO / "utk_curio" / "frontend" / "urban-workflows" / "src" / "utils" / "buildingHeight.ts"
#: The module Rasterize Buildings' heights come from.
HEIGHTS_MODULE = SOURCES / "scout_rasters" / "node_outputs.py"
#: Each constant the canvas exports, by the name the module gives its own.
SHARED_HEIGHTS = {"DEFAULT_BUILDING_HEIGHT": "DEFAULT_HEIGHT", "METRES_PER_LEVEL": "METRES_PER_LEVEL"}


def _canvas_number(text: str, name: str) -> float:
    """What ``export const <name> = <number>;``, written once in *text*, gives."""
    found = re.findall(rf"^export const {name} = (-?\d+(?:\.\d+)?);$", text, flags=re.M)
    assert len(found) == 1, f"buildingHeight.ts exports {name} as a number {len(found)} times"
    return float(found[0])


def _module_number(text: str, name: str) -> float:
    """What the module's own ``<name> = <number>``, assigned once in *text*, gives."""
    found = [
        statement.value for statement in ast.parse(text).body
        if isinstance(statement, ast.Assign) and [ast.unparse(t) for t in statement.targets] == [name]
    ]
    assert len(found) == 1, f"node_outputs.py assigns {name} {len(found)} times"
    value = ast.literal_eval(found[0])
    assert isinstance(value, (int, float)) and not isinstance(value, bool), (name, value)
    return float(value)


def _height_differences(canvas: str, module: str) -> list[str]:
    """Each height the canvas and the module give apart, compared as numbers."""
    differences = []
    for canvas_name, module_name in SHARED_HEIGHTS.items():
        drawn, rasterized = _canvas_number(canvas, canvas_name), _module_number(module, module_name)
        if drawn != rasterized:
            differences.append(f"the canvas's {canvas_name} is {drawn}, Rasterization's {module_name} {rasterized}")
    return differences


def test_rasterize_buildings_gives_a_building_with_no_height_the_height_the_canvas_draws():
    """The canvas (``utils/buildingHeight.ts``) and Rasterization's module each
    keep a building's default height (6 m) and its metres a level (3.4), since a
    package imports nothing of Curio's. They give the same numbers, so a
    building with no height is as tall on an Autark map as in the raster."""
    canvas = CANVAS_HEIGHTS.read_text(encoding="utf-8")
    module = HEIGHTS_MODULE.read_text(encoding="utf-8")
    assert _height_differences(canvas, module) == []
    assert (_canvas_number(canvas, "DEFAULT_BUILDING_HEIGHT"), _module_number(module, "METRES_PER_LEVEL")) == (6, 3.4)


@pytest.mark.parametrize("side, written, planted", [
    ("canvas", "export const DEFAULT_BUILDING_HEIGHT = 6;", "export const DEFAULT_BUILDING_HEIGHT = 7;"),
    ("canvas", "export const METRES_PER_LEVEL = 3.4;", "export const METRES_PER_LEVEL = 3;"),
    ("module", "DEFAULT_HEIGHT = 6.0", "DEFAULT_HEIGHT = 6.5"),
    ("module", "METRES_PER_LEVEL = 3.4", "METRES_PER_LEVEL = 3.5"),
], ids=["canvas-default", "canvas-level", "module-default", "module-level"])
def test_a_height_one_side_changes_alone_is_a_difference(side, written, planted):
    """A height planted on one side alone is named as a difference, where the
    shipped files have none: the canvas's whole 6 and the module's 6.0 are one
    number."""
    canvas = CANVAS_HEIGHTS.read_text(encoding="utf-8")
    module = HEIGHTS_MODULE.read_text(encoding="utf-8")
    assert _height_differences(canvas, module) == []
    text = canvas if side == "canvas" else module
    assert text.count(written) == 1, written
    if side == "canvas":
        canvas = canvas.replace(written, planted)
    else:
        module = module.replace(written, planted)
    (difference,) = _height_differences(canvas, module)
    name = planted.removeprefix("export const ").split(" = ")[0]
    assert name in difference, difference


@pytest.mark.parametrize("planted, words", [
    ("export const DEFAULT_BUILDING_HEIGHT = 2 * 3;", "exports DEFAULT_BUILDING_HEIGHT as a number 0 times"),
    ("export const DEFAULT_HEIGHT_M = 6;", "exports DEFAULT_BUILDING_HEIGHT as a number 0 times"),
], ids=["not-a-number", "renamed"])
def test_a_canvas_height_the_check_cannot_read_fails_it(planted, words):
    """A canvas height written as anything but one number, or under another
    name, fails the check: it never passes by reading nothing."""
    canvas = CANVAS_HEIGHTS.read_text(encoding="utf-8")
    module = HEIGHTS_MODULE.read_text(encoding="utf-8")
    written = "export const DEFAULT_BUILDING_HEIGHT = 6;"
    assert canvas.count(written) == 1, written
    with pytest.raises(AssertionError, match=re.escape(words)):
        _height_differences(canvas.replace(written, planted), module)


def test_the_node_rasterizes_a_building_with_no_height_at_the_height_an_autark_map_draws(workspace):
    """Three buildings lose their heights: one keeps its levels, one its
    ``building:height`` and one keeps none above a base. The raster is the one
    of the same buildings with those heights written: 3.4 m a level, the
    ``building:height``, and 6 m above the base. Without them it would differ:
    a building with no height would add nothing."""
    import numpy as np

    buildings = _buildings()
    largest = buildings.to_crs(3395).area.sort_values(ascending=False).index[:3]
    levels, tagged, none = largest
    gaps = buildings.copy()
    gaps["building:levels"] = np.nan
    gaps["building:height"] = None
    gaps["min_height"] = np.nan
    gaps.loc[[levels, tagged, none], "height"] = np.nan
    gaps.loc[levels, "building:levels"] = 20
    gaps.loc[tagged, "building:height"] = "45"
    gaps.loc[none, "min_height"] = 4.0
    written = buildings.copy()
    written.loc[levels, "height"] = 20 * 3.4
    written.loc[tagged, "height"] = 45.0
    written.loc[none, "height"] = 10.0
    dropped = gaps.drop(index=[levels, tagged, none])

    with run_node(gaps, workspace)[1] as raster, run_node(written, workspace)[1] as expected:
        cells = raster.read(1)
        assert np.array_equal(cells, expected.read(1), equal_nan=True)
        assert np.nanmax(cells) > 0
    with run_node(dropped, workspace)[1] as without:
        other = without.read(1)
        assert other.shape != cells.shape or not np.array_equal(cells, other, equal_nan=True)


@pytest.mark.parametrize(
    "change, sentence",
    [
        ("no crs", "The buildings layer has no CRS"),
        ("no such column", "The buildings layer has no column 'floors'"),
        ("no rows", "The buildings layer has no geometries to rasterize"),
    ],
)
def test_a_layer_the_node_cannot_read_says_why(workspace, change, sentence):
    buildings = _buildings()
    values = {}
    if change == "no crs":
        buildings = buildings.set_crs(None, allow_override=True)
    elif change == "no such column":
        values = {"attribute": "floors"}
    else:
        buildings = buildings.iloc[0:0]
    error = run_node(buildings, workspace, fails=True, **values)
    assert sentence in error, error
