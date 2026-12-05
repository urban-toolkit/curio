"""SCOUT's flood example in Curio, made of Curio's own nodes and Rasterization's
Raster Calculator, on SCOUT's whole grid (#662, step 18; #819).

The shipped test dataflow ``quad-cities-flood-vulnerability.json`` does what SCOUT's
``simulate_flood_projection`` does with no SCOUT code: three Data Loading nodes
read the region's window of SCOUT's rasters, which the Data Catalog holds whole
(``curio_load_data(..., bounds=...)``), a Raster Calculator (``curio.rasterization@1``)
per scenario takes
the depth with nature-based solutions (NbS) where the class is a chosen one and
the depth without elsewhere (``choose``), a second takes the depth's
statistics, the median and the mean among them, and an Autark map draws the
depth. Its Region node holds SCOUT's flood example's corners, which take every
cell of SCOUT's 2592 by 2064 cell grid, and its Projection period node its
period, 2020 - 2050: each a Python node that returns its widgets' values,
wired into the nodes that read them. SCOUT labels that period
2020 - 2040, though its next starts in 2050: komar41, one of SCOUT's authors,
says it is 2020 - 2050. The widgets offer four kinds of NbS where SCOUT lists
six names, since SCOUT lists bioswales twice (komar41): Bioswales/Infiltration
trenches are SCOUT's classes 21, 52, 71 and 81.

The proof: the catalog's rasters are SCOUT's files, since what SCOUT's own
function (``fixtures/scout_flood/``, copied unchanged) computes from them is
what it computed from SCOUT's own files (``PINS``, printed by
``scripts/build_scout_flood_datasets.py --pins``); and the dataflow's nodes,
run in the sandbox, give the same cells, transform, median and mean as SCOUT's
function, given the dataflow's period and kinds as SCOUT names them, for each
period and for no, some and all NbS, on SCOUT's corners and on two regions
inside them. At the dataflow's own settings that is a median flood depth of
7.164 m without NbS and 4.900 m with every NbS in 2020 - 2050.

The dataflow also weighs the flood against CDC/ATSDR's Social Vulnerability
Index (SVI), as komar41's FloodRisk example in #914 does: two more Data
Loading nodes read CDC's census tracts and USGS's waterways, a Data
Transformation keeps the 28 tracts that NHD's stream and river areas touch, an
Autark map draws their SVI percentile, and in each scenario one Data
Transformation averages the depth over each tract's land, which an Autark map
in the scenario draws, and a third Raster Calculator over the riverside land
in each of SCOUT's three periods, the water left out and dry land counted as
0 m. A Raster Calculator takes the size of the change in depth and a Python
node, joining the tracts on their FIPS code, the size of the change in each
tract's mean depth, each drawn by an Autark map; the Vega-Lite package's Bars charts the
median depth, its Points vulnerability against depth and its Grouped bars the
mean depth by period. The nodes, run in the sandbox, give what this file
computes from the datasets on its own. Until the plan answering komar41's
review (step 6.3), Compare Scenarios nodes took the changes and drew the
charts; the new nodes are held to the rules those wrote by
(``_support/scenario_changes.py``).

Sandbox modules are imported inside each test, so a checkout without them
fails each test on its own.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import re
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
DATAFLOW = REPO / "docs" / "examples" / "dataflows" / "quad-cities-flood-vulnerability.json"
SCOUT_FUNCTION = Path(__file__).resolve().parent / "fixtures" / "scout_flood" / "flood_simulation.py"
#: The starter a Raster Calculator opens with, which its package ships.
CALCULATOR_STARTER = REPO / "packages" / "curio.rasterization@1" / "sources" / "raster-calculator.py"
#: The package of its charts.
CHART_PACKAGE = REPO / "packages" / "curio.vega-lite@1"
LOADING = "curio.builtin/data-loading"
CALCULATOR = "curio.rasterization/raster-calculator"
#: The Raster Calculator's package and the charts', which the dataflow's
#: lockfile names.
PACKAGES = ["curio.rasterization@1", "curio.vega-lite@1"]
#: What a Raster Calculator's code returns: an operation cell by cell, which
#: gives a raster, statistics, which give a table of one row, or, in Average
#: depth by period, its own table of each period's mean depth.
CALCULATE = "raster_calculate"
STATISTICS = "raster_statistics"
BY_PERIOD = "pd.DataFrame"
#: The modules a run of a package's node is handed: a Raster Calculator's
#: code imports its operations from Rasterization's ``scout_rasters``.
PACKAGE_MODULES = {CALCULATOR: {"root": str(CALCULATOR_STARTER.parent), "names": ["scout_rasters"]}}
#: The node a value several nodes read was once held by, read as ``[!! @name !!]``.
PARAMETER = "curio.builtin/parameter"
COMPARE = "curio.builtin/compare-scenarios"
MAP = "curio.builtin/autk-grammar"
PYTHON = "curio.builtin/python-computation"
#: The Python steps over the tracts, the riverside tracts and each scenario's
#: Tract depth, which :func:`_kind` tells from the other Python nodes by title.
TRANSFORMATION = "tract step"
TRACT_STEP_TITLES = ("Riverside tracts", "Tract depth")
BARS = "curio.vega-lite/bars"
POINTS = "curio.vega-lite/points"
GROUPED_BARS = "curio.vega-lite/grouped-bars"
CHARTS = (BARS, POINTS, GROUPED_BARS)
#: The Raster Calculator taking the size of the change in depth.
DEPTH_CHANGE_CODE = (
    "# The size of NbS's flood depth, on input_1, minus No NbS's, on input_0,\n"
    "# cell by cell, in metres: how much the nature-based solutions change the\n"
    "# depth, 0 where they do not.\n"
    "from scout_rasters.raster_algebra import raster_calculate\n"
    "\n"
    'return raster_calculate("subtract", [input_1, input_0], absolute=True, output_file=curio_output_file)\n'
)

CLASSES = "data.scout.flood-nbs-classes"
#: CDC/ATSDR's SVI census tracts and USGS's NHD waterways on SCOUT's grid.
TRACTS = "data.cdc.quad-cities-svi-tracts"
WATERWAYS = "data.usgs.quad-cities-waterways"
PERIODS = ("2020 - 2050", "2050 - 2080", "2080 - 2100")
#: SCOUT's label of each period, as SCOUT's function takes it (``year``) and
#: names its files by. SCOUT labels its first period 2020 - 2040, though its
#: next starts in 2050: komar41, one of SCOUT's authors, says it is 2020 - 2050.
SCOUT_PERIODS = {"2020 - 2050": "2020 - 2040", "2050 - 2080": "2050 - 2080", "2080 - 2100": "2080 - 2100"}
#: The four kinds of nature-based solution (NbS) the dataflow's widgets offer,
#: and SCOUT's class codes of each: SCOUT lists bioswales twice (komar41).
NBS_KINDS = {
    "Bioswales/Infiltration trenches": (21, 52, 71, 81),
    "Permeable pavements": (31,),
    "Retention ponds": (43,),
    "Constructed wetlands": (90, 95),
}
ALL_NBS = list(NBS_KINDS)
#: SCOUT's names of each kind, as SCOUT's function takes them (``use_NBS_classes``).
SCOUT_NBS = {
    "Bioswales/Infiltration trenches": ("Bioswales/Infiltration trenches", "Infiltration trench", "Bioswales"),
    "Permeable pavements": ("Permeable pavements",),
    "Retention ponds": ("Retention ponds",),
    "Constructed wetlands": ("Constructed wetlands",),
}
#: Every NbS as SCOUT's function names them by default: its six names.
SCOUT_ALL_NBS = [
    "Bioswales/Infiltration trenches", "Permeable pavements", "Retention ponds",
    "Infiltration trench", "Bioswales", "Constructed wetlands",
]


def _depth_id(period: str, nbs: bool) -> str:
    start, end = period.split(" - ")
    return f"data.scout.flood-depth-{start}-{end}-{'nbs' if nbs else 'no-nbs'}"


#: SCOUT's seven rasters, and every dataset the dataflow reads.
RASTER_IDS = [CLASSES] + [_depth_id(p, nbs) for p in PERIODS for nbs in (True, False)]
DATASET_IDS = RASTER_IDS + [TRACTS, WATERWAYS]

#: The name SCOUT's function reads each dataset's file under, by SCOUT's
#: label of its period.
SCOUT_NAMES = {CLASSES: "NBS_others_5m_4326_cropped_cleaned_resampled.tif"}
for _period in PERIODS:
    _stem = SCOUT_PERIODS[_period].replace(" - ", "_")
    SCOUT_NAMES[_depth_id(_period, True)] = f"{_stem}_NbS_4326_cropped.tif"
    SCOUT_NAMES[_depth_id(_period, False)] = f"{_stem}_noNbS_4326_cropped.tif"

#: SCOUT's grid: the transform every one of its seven rasters holds, and its
#: size in rows and columns.
SCOUT_GRID = (0.00010133941049058334, 0.0, -90.6879323, 0.0, -0.00010133941049058334, 41.62421049999999)
SCOUT_SHAPE = (2064, 2592)
#: SCOUT's flood example's corners, (top, left, bottom, right): the dataflow's
#: defaults. Every cell of SCOUT's grid has its centre inside them.
SCOUT_REGION = (41.6242105, -90.6879323, 41.4150156, -90.4252158)
#: A region on the edges of SCOUT's columns 2016 to 2271 and rows 1552 to
#: 1807, 256 by 256 cells that hold every NbS class code.
EXAMPLE = (41.4669317349186, -90.48363204845099, 41.44098884583301, -90.4576891593654)
#: An inner region: the edges of SCOUT's columns 2061 to 2215 and rows 1599 to 1758.
INNER = (41.46216878262555, -90.4790717749789, 41.44595447694705, -90.46336416635286)
#: What the Autark node's raster path loads at its own size (utils/raster/rasterLoad.ts).
AUTARK_MAX_CELLS = 4096 * 4096
AUTARK_MAX_SIDE = 8192

#: The color range both scenarios' depth maps share, in metres: from 0 to the
#: deepest flood of any period, with or without NbS, 10.67 m, rounded up to a
#: whole metre.
DEPTH_RANGE = [0, 11]

#: Each scenario's Autark map of its depth, over the range both maps share.
MAP_DOCUMENT = {"map": {"layerRefs": [{
    "dataRef": "[!! input_0 !!]",
    "getFnv": "band_1",
    "colorMapInterpolator": "interpolateBlues",
    "colorMapRange": DEPTH_RANGE,
    "title": "Flood depth (m)",
}], "showUi": {"legend": False}}}

#: The Autark map after the Depth change: the size of the change in depth, a
#: difference with no sign, on a sequential scale.
DIFFERENCE_MAP_DOCUMENT = {"map": {"layerRefs": [{
    "dataRef": "[!! input_0 !!]",
    "getFnv": "band_1",
    "colorMapInterpolator": "interpolateOranges",
    "title": "Absolute flood depth change (m)",
}], "showUi": {"legend": False}}}

#: The Autark map of the riverside tracts' SVI percentile, over the whole
#: range a percentile takes, so a color is one ranking among every US tract.
VULNERABILITY_MAP_DOCUMENT = {"map": {"layerRefs": [{
    "dataRef": "[!! input_0 !!]",
    "getFnv": "RPL_THEMES",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateReds",
    "colorMapRange": [0, 1],
    "title": "Social vulnerability (SVI percentile)",
}], "showUi": {"legend": False}}}

#: The Autark map after the Depth change per tract, which subtracts the
#: tracts' mean depths: the size of each tract's change, on the depth change's
#: scale.
TRACT_CHANGE_MAP_DOCUMENT = {"map": {"layerRefs": [{
    "dataRef": "[!! input_0 !!]",
    "getFnv": "mean_depth_m",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateOranges",
    "title": "Absolute change in mean flood depth (m)",
}], "showUi": {"legend": False}}}

#: Each scenario's map of its tracts' mean depth (issue 9 of the plan answering
#: komar41's review): drawn as the change per tract is, over the depth maps'
#: range, which a tract's mean depth stays inside, so a color is the same mean
#: depth in both scenarios.
TRACT_DEPTH_MAP_DOCUMENT = {"map": {"layerRefs": [{
    "dataRef": "[!! input_0 !!]",
    "getFnv": "mean_depth_m",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateOranges",
    "colorMapRange": DEPTH_RANGE,
    "title": "Mean flood depth (m)",
}], "showUi": {"legend": False}}}

#: CDC's columns, which the riverside tracts keep.
TRACT_COLUMNS = ["FIPS", "LOCATION", "E_TOTPOP", "RPL_THEMES"]
#: NHD's stream and river areas, whose tracts are the riverside ones.
RIVER = 460
#: The riverside tracts at the dataflow's corners: how many, and their people.
RIVERSIDE_TRACTS = 28
RIVERSIDE_PEOPLE = 81021
#: Their land on SCOUT's grid, in km2: their cells, less NHD's water.
RIVERSIDE_LAND_KM2 = 202.568
#: The mean flood depth over the riverside tracts' land in each period, in
#: metres, without NbS and with every NbS: dry land counts as 0 m.
PERIOD_DEPTHS = {
    "No NbS": {"2020 - 2050": 1.988, "2050 - 2080": 1.923, "2080 - 2100": 2.237},
    "NbS": {"2020 - 2050": 1.337, "2050 - 2080": 1.691, "2080 - 2100": 1.872},
}
#: The mean Earth's radius, in km: a cell's area on SCOUT's grid in degrees.
EARTH_RADIUS_KM = 6371.0088
#: What Compare Scenarios' own functions wrote on these tests' inputs, from
#: main before step 6.4 of the plan answering komar41's review removed them
#: (``make_compare_fixtures.py`` beside it, on 72f5d3df5).
COMPARE_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "compare_scenarios" / "flood_tracts.json"
#: The fixture's numbers at the dataflow's settings come from sums over
#: SCOUT's rasters, which another machine may add in another order.
FIXTURE_REL = 1e-12


def _compare_fixture() -> dict:
    return json.loads(COMPARE_FIXTURE.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Pin:
    """What SCOUT's function computed from SCOUT's own files: the shape, the
    sha256 of the cells and the transform of the raster it wrote, and the median
    and mean of those cells."""

    shape: tuple
    median: float
    mean: float
    cells: str
    transform: tuple


#: SCOUT's function's calls: region (top, left, bottom, right), SCOUT's label
#: of the period and SCOUT's names of the chosen NbS, as ``PROOF_CASES`` in
#: ``scripts/build_scout_flood_datasets.py``.
CASES = {
    "scout-2020-none": (SCOUT_REGION, "2020 - 2040", []),
    "scout-2020-all": (SCOUT_REGION, "2020 - 2040", SCOUT_ALL_NBS),
    "scout-2050-none": (SCOUT_REGION, "2050 - 2080", []),
    "scout-2050-all": (SCOUT_REGION, "2050 - 2080", SCOUT_ALL_NBS),
    "scout-2080-none": (SCOUT_REGION, "2080 - 2100", []),
    "scout-2080-all": (SCOUT_REGION, "2080 - 2100", SCOUT_ALL_NBS),
    "example-2020-all": (EXAMPLE, "2020 - 2040", SCOUT_ALL_NBS),
    "example-2020-none": (EXAMPLE, "2020 - 2040", []),
    "example-2050-none": (EXAMPLE, "2050 - 2080", []),
    "example-2050-all": (EXAMPLE, "2050 - 2080", SCOUT_ALL_NBS),
    "example-2080-some": (EXAMPLE, "2080 - 2100", ["Bioswales", "Constructed wetlands"]),
    "example-2080-kinds": (EXAMPLE, "2080 - 2100", [
        "Bioswales/Infiltration trenches", "Infiltration trench", "Bioswales", "Constructed wetlands",
    ]),
    "inner-2020-some": (INNER, "2020 - 2040", ["Retention ponds", "Permeable pavements"]),
}
#: The cases as the dataflow's widgets hold them, Curio's label of the period
#: and the chosen kinds, by the call of SCOUT's function each one is
#: (``CASES``). SCOUT's Bioswales alone (``example-2080-some``) is no choice
#: of the widgets, which take them with SCOUT's other bioswales and
#: infiltration trenches (``example-2080-kinds``).
DATAFLOW_CASES = {
    "scout-2020-none": (SCOUT_REGION, "2020 - 2050", []),
    "scout-2020-all": (SCOUT_REGION, "2020 - 2050", ALL_NBS),
    "scout-2050-none": (SCOUT_REGION, "2050 - 2080", []),
    "scout-2050-all": (SCOUT_REGION, "2050 - 2080", ALL_NBS),
    "scout-2080-none": (SCOUT_REGION, "2080 - 2100", []),
    "scout-2080-all": (SCOUT_REGION, "2080 - 2100", ALL_NBS),
    "example-2020-all": (EXAMPLE, "2020 - 2050", ALL_NBS),
    "example-2020-none": (EXAMPLE, "2020 - 2050", []),
    "example-2050-none": (EXAMPLE, "2050 - 2080", []),
    "example-2050-all": (EXAMPLE, "2050 - 2080", ALL_NBS),
    "example-2080-kinds": (EXAMPLE, "2080 - 2100", ["Bioswales/Infiltration trenches", "Constructed wetlands"]),
    "inner-2020-some": (INNER, "2020 - 2050", ["Retention ponds", "Permeable pavements"]),
}
#: The transform SCOUT's function writes for SCOUT's corners: SCOUT's grid,
#: its top edge at the corner it was given.
_SCOUT_TRANSFORM = (0.00010133941049058334, 0.0, -90.6879323, 0.0, -0.00010133941049058334, 41.6242105)
_EXAMPLE_TRANSFORM = (0.00010133941049058334, 0.0, -90.48363204845099, 0.0, -0.00010133941049058334, 41.4669317349186)
PINS = {
    "scout-2020-none": Pin(shape=SCOUT_SHAPE, median=7.163970947265625, mean=6.346452299531106,
        cells="1501511ebdf08d2fcd0d33a055e14c41f880d140a11fa51ddd977ae9b1458354",
        transform=_SCOUT_TRANSFORM),
    "scout-2020-all": Pin(shape=SCOUT_SHAPE, median=4.900075276692708, mean=5.312285760833436,
        cells="d42a7b1ab4be06e297aad402aafc5df60317b1ad71749b8ef92d726995a4c128",
        transform=_SCOUT_TRANSFORM),
    "scout-2050-none": Pin(shape=SCOUT_SHAPE, median=7.083333333333334, mean=4.972232118870031,
        cells="af290b28fcde4cd128979652045922f3ef188b0d954f1a1f85877c64beffb3d6",
        transform=_SCOUT_TRANSFORM),
    "scout-2050-all": Pin(shape=SCOUT_SHAPE, median=5.666666666666667, mean=4.703412297068202,
        cells="6eb732fe69d2eaf966846f984306b4531619dcaaa2c1684fdf53bb1f0df2d77a",
        transform=_SCOUT_TRANSFORM),
    "scout-2080-none": Pin(shape=SCOUT_SHAPE, median=6.723846435546875, mean=5.678816496936588,
        cells="be1f7ca75e57268046af6337867bec98ac2cc3e424c281f14c10973df0e9feee",
        transform=_SCOUT_TRANSFORM),
    "scout-2080-all": Pin(shape=SCOUT_SHAPE, median=6.10040283203125, mean=5.290108160655499,
        cells="fdedc685824ae64c36a135c9a6839bc9c2fbfa5f03bd2aecb4d7a79238dd546c",
        transform=_SCOUT_TRANSFORM),
    "example-2020-all": Pin(shape=(256, 256), median=3.7056172688802085, mean=4.743663890809282,
        cells="b6ffa6fca5f0824c76122c3127f1e98075ddc008bb51de586622c57b11b8f5e9",
        transform=_EXAMPLE_TRANSFORM),
    "example-2020-none": Pin(shape=(256, 256), median=5.788970947265625, mean=5.822848300261312,
        cells="33af69bd2a6ae9d049a8b216c017db200f5b629cecfa5affe9cb54a682f1d6df",
        transform=_EXAMPLE_TRANSFORM),
    "example-2050-none": Pin(shape=(256, 256), median=7.083333333333334, mean=5.64559364726481,
        cells="6349a837a654c0c76ecdde8a8884277a7ecd18e391abddadca639d36673d1999",
        transform=_EXAMPLE_TRANSFORM),
    "example-2050-all": Pin(shape=(256, 256), median=5.666666666666667, mean=5.202220484662029,
        cells="0dd696715f4d25b44544c4cc8b62c5601285c58c7793cea4f25a67051df089c0",
        transform=_EXAMPLE_TRANSFORM),
    "example-2080-some": Pin(shape=(256, 256), median=5.801829020182292, mean=5.399905484745865,
        cells="984f29f3547ddb9652c4cadf930dddb4c264c794f6cea3dd0af6160d53c97018",
        transform=_EXAMPLE_TRANSFORM),
    "example-2080-kinds": Pin(shape=(256, 256), median=5.87127685546875, mean=5.496233905685939,
        cells="b8b3d6c9c3092c6ef0d8c12a58d3b5d3559e5d02f3d25291516d3f747f7ecb35",
        transform=_EXAMPLE_TRANSFORM),
    "inner-2020-some": Pin(shape=(160, 155), median=6.025075276692708, mean=6.1729098187306795,
        cells="87577a29b0ac9f642e0d208087094c909a47f69a7433e45f9fcf175001f5cfce",
        transform=(0.00010133941049058334, 0.0, -90.4790717749789, 0.0, -0.00010133941049058334, 41.46216878262555)),
}


def _data_file(dataset_id: str) -> Path:
    root = REPO / "datasets" / f"{dataset_id}@1"
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    return root / manifest["dataFile"]


def _scout_function():
    spec = importlib.util.spec_from_file_location("scout_original_flood_simulation", SCOUT_FUNCTION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.simulate_flood_projection


def run_scout(tmp_path, monkeypatch, region, period, chosen):
    """SCOUT's function as SCOUT's flood example calls it, *period* and
    *chosen* as SCOUT names them, in a folder laid out as it reads one, on the
    catalog's rasters: ``(profile, cells, tags, metrics)`` of the raster and
    the metrics file it writes."""
    import rasterio

    folder = tmp_path / "scout"
    rasters = folder / "models" / "flooding" / "data_substitutes"
    rasters.mkdir(parents=True)
    for dataset_id, name in SCOUT_NAMES.items():
        (rasters / name).symlink_to(_data_file(dataset_id))
    monkeypatch.chdir(folder)
    top, left, bottom, right = region
    _scout_function()(f"{left!r}, {top!r}", f"{right!r}, {bottom!r}", "A", year=period, use_NBS_classes=list(chosen))
    with rasterio.open(folder / "data" / "served" / "raster" / "A.tif") as raster:
        profile, cells, tags = dict(raster.profile), raster.read(1), raster.tags()
    metrics = (folder / "data" / "served" / "metric" / "A.csv").read_text(encoding="utf-8")
    return profile, cells, tags, metrics


def _scout_numbers(metrics: str) -> tuple[float, float]:
    """The median and the mean SCOUT's metrics file holds."""
    header, row = metrics.splitlines()[:2]
    assert header == "median flood depth,mean flood depth", header
    median, mean = (float(value) for value in row.split(","))
    return median, mean


def _scout_call(period: str, chosen) -> tuple[str, list]:
    """SCOUT's function's ``year`` and ``use_NBS_classes`` for a period and
    kinds of NbS as the dataflow's widgets hold them: SCOUT's label of the
    period, and SCOUT's names of each kind."""
    return SCOUT_PERIODS[period], [name for kind in chosen for name in SCOUT_NBS[kind]]


# ---------------------------------------------------------------------------
# The catalog's rasters are SCOUT's files
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", sorted(CASES))
def test_scouts_function_on_the_catalogs_rasters_gives_what_it_gave_on_scouts_files(tmp_path, monkeypatch, case):
    """On the catalog's rasters SCOUT's function writes the cells, transform,
    median and mean it wrote from SCOUT's own files."""
    import numpy as np

    region, period, chosen = CASES[case]
    profile, cells, _tags, metrics = run_scout(tmp_path, monkeypatch, region, period, chosen)
    pin = PINS[case]
    assert cells.shape == pin.shape
    assert hashlib.sha256(cells.tobytes()).hexdigest() == pin.cells
    assert tuple(profile["transform"])[:6] == pytest.approx(pin.transform, abs=1e-12)
    assert (float(np.nanmedian(cells)), float(np.nanmean(cells))) == (pin.median, pin.mean)
    median, mean = _scout_numbers(metrics)
    assert median == pin.median
    assert mean == pytest.approx(pin.mean, rel=1e-12)
    # Not two empty windows agreeing: the region holds depths.
    assert int(np.isfinite(cells).sum()) > 1000


@pytest.mark.parametrize("dataset_id", RASTER_IDS)
def test_each_raster_is_scouts_whole_file(dataset_id):
    """Each dataset holds SCOUT's raster whole: its grid, every cell of it,
    compressed losslessly, and the two inner regions lie on its cell edges."""
    import rasterio
    from rasterio.windows import from_bounds

    manifest = json.loads((REPO / "datasets" / f"{dataset_id}@1" / "manifest.json").read_text(encoding="utf-8"))
    # SCOUT's data is used with its authors' permission and names no license.
    assert manifest["format"] == "geotiff" and manifest["publisher"] == "SCOUT (urban-toolkit/scout)", manifest
    assert manifest["license"] == "", manifest["license"]
    assert "used with the permission of SCOUT's authors" in manifest["description"]
    assert f"SCOUT's {SCOUT_NAMES[dataset_id]} whole: 2592 by 2064 cells" in manifest["description"]
    assert "The quad-cities-flood-vulnerability test dataflow reads it." in manifest["description"]
    with rasterio.open(_data_file(dataset_id)) as raster:
        assert raster.crs.to_epsg() == 4326 and raster.count == 1
        assert (raster.height, raster.width) == SCOUT_SHAPE
        assert tuple(raster.transform)[:6] == SCOUT_GRID
        assert raster.profile["compress"] == "deflate"
        if dataset_id == CLASSES:
            assert raster.dtypes == ("uint8",) and raster.nodata == 0
        else:
            assert raster.dtypes == ("float64",) and raster.nodata == -1.7976931348623157e308
        for (top, left, bottom, right), corner, size in (
            (EXAMPLE, (2016, 1552), (256, 256)), (INNER, (2061, 1599), (155, 160)),
        ):
            window = from_bounds(left, bottom, right, top, transform=raster.transform)
            # On cell edges: a window of whole cells.
            for value in (window.col_off, window.row_off, window.width, window.height):
                assert value == pytest.approx(round(value), abs=1e-6)
            assert (round(window.col_off), round(window.row_off)) == corner
            assert (round(window.width), round(window.height)) == size


def test_scouts_corners_take_every_cell_of_scouts_grid():
    """The window the dataflow's loaders read for SCOUT's corners: the cells
    whose centres lie inside them, every cell of SCOUT's grid."""
    import rasterio

    from utk_curio.sandbox.util.rasters import window_of

    top, left, bottom, right = SCOUT_REGION
    with rasterio.open(_data_file(CLASSES)) as raster:
        window = window_of(raster, (left, bottom, right, top), CLASSES)
    assert (window.col_off, window.row_off, window.width, window.height) == (0, 0, 2592, 2064)


def test_the_class_raster_holds_every_nbs_code():
    """Each of SCOUT's NbS codes, and no other, lies in SCOUT's grid and in
    the example region inside it."""
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds

    with rasterio.open(_data_file(CLASSES)) as raster:
        whole = raster.read(1)
        top, left, bottom, right = EXAMPLE
        region = raster.read(1, window=from_bounds(left, bottom, right, top, transform=raster.transform))
    for cells in (whole, region):
        present = {int(code) for code in np.unique(cells)}
        assert present == {0, *_scout_classes()}, present


# ---------------------------------------------------------------------------
# The shipped dataflow
# ---------------------------------------------------------------------------

def _dataflow() -> dict:
    return json.loads(DATAFLOW.read_text(encoding="utf-8"))["dataflow"]


def _nodes(kind: str) -> list:
    return [n for n in _dataflow()["nodes"] if n["type"] == kind]


def _setting_nodes(spec: dict) -> dict:
    """The Python nodes that hold the dataflow's settings, by their label: the
    ones in no scenario that no edge reaches, Region and Projection period."""
    members = _members(spec)
    return {
        node["title"]: node for node in spec["nodes"]
        if _kind(node) == PYTHON and node["id"] not in members and not _feeds(spec, node["id"])
    }


def _settings() -> dict:
    """The settings' widgets, by name: the period and the region's corners."""
    return {w["name"]: w for node in _setting_nodes(_dataflow()).values() for w in node["metadata"]["widgets"]}


def _returned(node: dict):
    """What a node that holds a setting returns, its widgets resolved: it
    reads no input."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    code, problems = resolve_references(node["content"], node["metadata"]["widgets"], "python")
    assert problems == [], problems
    return call_as_node(textwrap.indent(code, "    "), {})


def _starters_statistics() -> str:
    """The statistics a Raster Calculator's code starts by showing, as a node
    that takes them holds them: its lines from ``# Statistics:`` to the
    statistics call, then the starter's import of its operations, and that
    call uncommented in place of the starter's own return."""
    lines = CALCULATOR_STARTER.read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("# Statistics:")]
    calls = [i for i, line in enumerate(lines) if line.startswith("#   return raster_statistics(")]
    returns = [i for i, line in enumerate(lines) if line.startswith("return ")]
    assert len(starts) == len(calls) == len(returns) == 1 and starts[0] < calls[0] < returns[0], lines
    return "\n".join([*lines[starts[0]:calls[0]], *lines[calls[0] + 1:returns[0]], lines[calls[0]][len("#   "):], ""])


def _returns(node: dict) -> str:
    """What a Raster Calculator's code returns, on its one uncommented
    ``return`` line: ``CALCULATE``, ``STATISTICS`` or ``BY_PERIOD``."""
    calls = re.findall(r"^return ([\w.]+)\(", node["content"], re.M)
    assert len(calls) == 1 and calls[0] in (CALCULATE, STATISTICS, BY_PERIOD), node["content"]
    return calls[0]


def _calculators(call: str) -> list:
    """The scenarios' Raster Calculators whose code returns *call*, in the
    dataflow's order; the Depth change, in no scenario, is none of them."""
    members = _members(_dataflow())
    return [n for n in _nodes(CALCULATOR) if _returns(n) == call and n["id"] in members]


def _literal_dict(source: str, name: str) -> dict:
    """The dict literal *source* assigns to *name*, wherever it is."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not assigned in the source")


def _period_keys(source: str) -> list:
    """The keys of the ``depths`` dict *source* assigns: the periods it reads."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "depths" for t in node.targets):
            return [ast.literal_eval(key) for key in node.value.keys]
    raise AssertionError("depths is not assigned in the source")


def _scout_classes() -> dict:
    return _literal_dict(SCOUT_FUNCTION.read_text(encoding="utf-8"), "dict_use_NBS_classes")


def _scout_periods() -> list:
    """SCOUT's labels of its periods, as its function takes them."""
    return list(_literal_dict(SCOUT_FUNCTION.read_text(encoding="utf-8"), "year_dict"))


def _curio_classes() -> dict:
    """SCOUT's class table, each of its names read as the kind it is
    (``SCOUT_NBS``): the table the dataflow's nodes choose by."""
    kind_of = {name: kind for kind, names in SCOUT_NBS.items() for name in names}
    return {code: kind_of[name] for code, name in _scout_classes().items()}


def _function_body(code: str) -> str:
    """A node's code as the sandbox runs it, the body of ``userCode`` under its
    header, made a module body for ast."""
    from utk_curio.sandbox.util.input_names import user_code_header

    body = textwrap.indent(code, "    ")
    return f"{user_code_header(body)}\n{body}"


def _feeds(spec: dict, node_id: str) -> dict:
    """``{circle: source id}`` of the edges into *node_id*."""
    return {e["targetHandle"]: e["source"] for e in spec["edges"] if e["target"] == node_id}


def _loader_of(dataset_id: str) -> dict:
    """The one Data Loading node that reads *dataset_id*: by a literal call in
    its code, or by its Data widget, which an input may pick it among its
    choices (``code_refs.dataset_widget_ids``)."""
    (loader,) = [n for n in _nodes(LOADING) if dataset_id in _read_by(n)]
    return loader


def _read_by(node: dict) -> list:
    """The datasets *node* reads: those its code names, then what its Data
    widget holds, every choice of one an input picks."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code, dataset_widget_ids

    return [*dataset_ids_in_code(node["content"]), *dataset_widget_ids(node)]


def _members(spec: dict) -> set:
    return {node_id for scenario in spec["scenarios"] for node_id in scenario["nodes"]}


def _kind(node: dict) -> str:
    """A node's type, with the tract steps (``TRANSFORMATION``) apart from the
    other Python nodes."""
    if node["type"] == PYTHON and node.get("title") in TRACT_STEP_TITLES:
        return TRANSFORMATION
    return node["type"]


def _riverside(spec: dict) -> dict:
    """The tract step in no scenario: the riverside tracts."""
    members = _members(spec)
    (riverside,) = [n for n in spec["nodes"] if _kind(n) == TRANSFORMATION and n["id"] not in members]
    return riverside


def _scenario_parts(spec: dict) -> dict:
    """Each scenario's nodes by their part, one node per part: its Raster
    Calculators, the one that chooses the depth (``choose``), the one of
    statistics and the one with the NbS widget averaging by period (``by
    period``), its Python Computation per tract (``tract depth``), and its
    two Autark maps, of the depth (``depth map``) and of the tracts' mean
    depth (``tract map``), by the node they draw."""
    nodes = {n["id"]: n for n in spec["nodes"]}
    parts = {}
    for scenario in spec["scenarios"]:
        found = {}
        for node in (nodes[i] for i in scenario["nodes"]):
            if node["type"] == CALCULATOR:
                part = {CALCULATE: "choose", STATISTICS: "statistics", BY_PERIOD: "by period"}[_returns(node)]
            elif node["type"] == MAP:
                (drawn,) = _feeds(spec, node["id"]).values()
                part = {CALCULATOR: "depth map", TRANSFORMATION: "tract map"}[_kind(nodes[drawn])]
            elif _kind(node) == TRANSFORMATION:
                assert not node["metadata"].get("widgets"), node["id"]
                part = "tract depth"
            else:
                raise AssertionError(f"{scenario['id']} holds a {node['type']} node")
            assert part not in found, (scenario["id"], part)
            found[part] = node
        parts[scenario["id"]] = found
    return parts


def _comparisons(spec: dict) -> dict:
    """The nodes in no scenario that compare the scenarios, by the part of the
    scenarios both their inputs are and what they do, as the Compare Scenarios
    nodes they replaced were keyed by their mode: a chart (``"chart"``), or a
    Raster Calculator or a Python node taking a change (``"difference"``).
    ``("choose", "difference")`` takes the size of the change in depth. The
    Python nodes that hold the settings (:func:`_setting_nodes`) compare
    nothing."""
    part_of = {node["id"]: part for parts in _scenario_parts(spec).values() for part, node in parts.items()}
    members = _members(spec)
    settings = {node["id"] for node in _setting_nodes(spec).values()}
    found = {}
    for node in spec["nodes"]:
        if node["id"] in members or node["id"] in settings or _kind(node) not in (CALCULATOR, PYTHON, *CHARTS):
            continue
        (part,) = {part_of[source] for source in _feeds(spec, node["id"]).values()}
        key = (part, "chart" if node["type"] in CHARTS else "difference")
        assert key not in found, key
        found[key] = node
    return found


#: The comparisons, by the key :func:`_comparisons` gives each: the five
#: Compare Scenarios nodes the dataflow held until step 6.3 became them. In
#: Difference, the size of NbS minus No NbS of the depths, and of the tracts'
#: mean depths joined on their FIPS code; as charts, the median depth in bars,
#: each tract's SVI percentile against its mean depth in points, and the mean
#: depth of each period in grouped bars, one bar per period and scenario.
COMPARISONS = {
    ("choose", "difference"), ("statistics", "chart"), ("tract depth", "difference"),
    ("tract depth", "chart"), ("by period", "chart"),
}


def _map_after(spec: dict, node_id: str) -> dict:
    """The one Autark map *node_id* feeds, which reads nothing else."""
    kinds = {n["id"]: n["type"] for n in spec["nodes"]}
    (map_id,) = [e["target"] for e in spec["edges"] if e["source"] == node_id and kinds[e["target"]] == MAP]
    assert [(e["source"], e["sourceHandle"], e["targetHandle"]) for e in spec["edges"] if e["target"] == map_id] == [
        (node_id, "out", "in"),
    ]
    (found,) = [n for n in spec["nodes"] if n["id"] == map_id]
    return found


def test_the_dataflow_is_made_of_curios_own_nodes_and_scouts_raster_calculator():
    """Two packages, Rasterization for the Raster Calculators and the
    Vega-Lite package for the charts, and Curio's own nodes otherwise: two Python nodes holding the settings, the
    Region and the Projection period, and no Parameter node; five Data Loading
    nodes, three for the seven rasters and one each for the tracts and the
    waterways; a Python Computation keeping the riverside tracts; three
    Raster Calculators per scenario, one choosing the depth, one taking its
    statistics and one averaging the depth by period, an Autark map of the
    depth, a Python Computation, the depth per tract, and an Autark map of
    it; a Raster Calculator taking the change in depth and a Python node the
    change per tract; the Vega-Lite package's Bars, Points and Grouped bars; Autark maps of
    the vulnerability, of the change in depth and of the change per tract;
    and the nine datasets. No Compare Scenarios node is left (the plan
    answering komar41's review, step 6.3). Nothing is pinned to the
    dashboard: a difference of SCOUT's whole grid is over a dashboard page's
    25 MB."""
    spec = _dataflow()
    assert spec["packages"] == PACKAGES
    assert {n["type"] for n in spec["nodes"] if not n["type"].startswith("curio.builtin/")} == {CALCULATOR, *CHARTS}
    assert [ref["datasetId"] for ref in spec["datasets"]] == DATASET_IDS
    counts = {}
    for n in spec["nodes"]:
        counts[_kind(n)] = counts.get(_kind(n), 0) + 1
    assert counts == {
        LOADING: 5, CALCULATOR: 7, TRANSFORMATION: 3, MAP: 7, PYTHON: 3, BARS: 1, POINTS: 1, GROUPED_BARS: 1,
    }
    assert PARAMETER not in counts
    assert sorted(_setting_nodes(spec)) == ["Projection period", "Region"]
    assert sorted(_returns(n) for n in _nodes(CALCULATOR)) == sorted(
        [CALCULATE, CALCULATE, CALCULATE, STATISTICS, STATISTICS, BY_PERIOD, BY_PERIOD])
    assert [n["id"] for n in spec["nodes"] if n.get("dashboardPinned")] == []


def test_the_settings_hold_scouts_period_and_corners_and_feed_their_readers():
    """SCOUT's flood example's period and corners, as its own dataflow sets
    them, each a widget of the Python node that returns it: the Projection
    period node returns the period, and the Region node both corners, as a
    dict. The periods are SCOUT's three, the first labelled 2020 - 2050 where
    SCOUT labels it 2020 - 2040. The Region node feeds the three raster
    loaders' first circle and each Average depth by period node's third, and
    the Projection period node the two depth loaders' second; neither reads
    anything or is in a scenario."""
    spec = _dataflow()
    nodes = _setting_nodes(spec)
    region, period = nodes["Region"], nodes["Projection period"]
    settings = _settings()
    assert list(settings) == ["timeline", "topleft", "bottomright"]
    assert [w["name"] for w in period["metadata"]["widgets"]] == ["timeline"]
    assert [w["name"] for w in region["metadata"]["widgets"]] == ["topleft", "bottomright"]
    timeline = settings["timeline"]
    assert timeline["type"] == "choice" and timeline["options"] == {"choices": list(PERIODS), "display": "radio"}
    assert timeline["options"]["choices"] == ["2020 - 2050", "2050 - 2080", "2080 - 2100"]
    assert timeline["default"] == "2020 - 2050"
    assert [SCOUT_PERIODS[choice] for choice in timeline["options"]["choices"]] == _scout_periods()
    top, left, bottom, right = SCOUT_REGION
    assert settings["topleft"]["type"] == settings["bottomright"]["type"] == "location"
    assert settings["topleft"]["default"] == {"lat": top, "lon": left}
    assert settings["bottomright"]["default"] == {"lat": bottom, "lon": right}
    assert [w["label"] for w in (timeline, settings["topleft"], settings["bottomright"])] == [
        "Projection period", "Top-left corner", "Bottom-right corner",
    ]
    assert _returned(period) == "2020 - 2050"
    assert _returned(region) == {"topleft": {"lat": top, "lon": left}, "bottomright": {"lat": bottom, "lon": right}}

    by_period = [parts["by period"]["id"] for parts in _scenario_parts(spec).values()]
    depth_loaders = [_loader_of(_depth_id(PERIODS[0], nbs))["id"] for nbs in (True, False)]

    def fed(source: str) -> list:
        return sorted((e["target"], e["targetHandle"]) for e in spec["edges"] if e["source"] == source)

    assert fed(region["id"]) == sorted(
        [(_loader_of(CLASSES)["id"], "in"), *((loader, "in") for loader in depth_loaders),
         *((node_id, "in_2") for node_id in by_period)]
    )
    assert fed(period["id"]) == sorted((loader, "in_1") for loader in depth_loaders)


def test_the_four_kinds_of_nbs_are_scouts_classes():
    """The widgets' four kinds of NbS are SCOUT's six names: each of SCOUT's
    names is in one kind, each kind is SCOUT's codes of its names, and the four
    hold every code of SCOUT's class table once."""
    classes = _scout_classes()
    assert sorted(name for names in SCOUT_NBS.values() for name in names) == sorted(set(classes.values()))
    assert sorted(SCOUT_ALL_NBS) == sorted(set(classes.values()))
    assert list(SCOUT_NBS) == ALL_NBS == [
        "Bioswales/Infiltration trenches", "Permeable pavements", "Retention ponds", "Constructed wetlands",
    ]
    kinds = {kind: tuple(code for code, name in classes.items() if name in SCOUT_NBS[kind]) for kind in SCOUT_NBS}
    assert kinds == NBS_KINDS == {
        "Bioswales/Infiltration trenches": (21, 52, 71, 81),
        "Permeable pavements": (31,),
        "Retention ponds": (43,),
        "Constructed wetlands": (90, 95),
    }
    assert sorted(code for codes in NBS_KINDS.values() for code in codes) == sorted(classes)
    assert {code: kind for kind, codes in NBS_KINDS.items() for code in codes} == _curio_classes()


def test_the_depth_datasets_are_named_by_the_periods_curio_shows():
    """Each period's two depth datasets are named by the period Curio shows,
    their folders, ids, titles and data files, and none keeps SCOUT's label of
    the first period, 2020 - 2040; each still names the file of SCOUT's it
    holds."""
    folders = sorted(path.name for path in (REPO / "datasets").glob("data.scout.flood-depth-*"))
    assert folders == sorted(f"{_depth_id(period, nbs)}@1" for period in PERIODS for nbs in (True, False))
    assert [name for name in folders if "2020-2040" in name] == []
    for period in PERIODS:
        start, end = period.split(" - ")
        for nbs in (True, False):
            dataset_id = _depth_id(period, nbs)
            manifest = json.loads((REPO / "datasets" / f"{dataset_id}@1" / "manifest.json").read_text(encoding="utf-8"))
            assert manifest["id"] == dataset_id
            assert manifest["name"] == f"SCOUT Flood Depth {start}-{end} {'with' if nbs else 'without'} NbS"
            assert manifest["dataFile"] == f"data/flood-depth-{start}-{end}-{'nbs' if nbs else 'no-nbs'}.tif"
            assert manifest["downloadOnFirstUse"] == [manifest["dataFile"]]
            assert manifest["description"].startswith(f"Projected flood depth in metres for {start} to {end} ")
            assert f"SCOUT's {SCOUT_NAMES[dataset_id]} whole" in manifest["description"]
    assert SCOUT_NAMES[_depth_id("2020 - 2050", True)] == "2020_2040_NbS_4326_cropped.tif"
    assert SCOUT_NAMES[_depth_id("2020 - 2050", False)] == "2020_2040_noNbS_4326_cropped.tif"


def test_the_loaders_read_their_datasets_by_id_and_the_rasters_with_the_regions_bounds():
    """Each Data Loading node reads its datasets by id, the only kind a run
    resolves: the classes, the tracts and the waterways by a literal id in its
    code, and each depth loader the period's depth through its Data widget,
    which holds a choice for each of SCOUT's periods. SCOUT's rasters are read
    with the bounds the region's corners give, the region on the loader's
    first circle, and the tracts and the waterways whole, since they are cut
    to SCOUT's grid."""
    read = sorted(tuple(_read_by(n)) for n in _nodes(LOADING))
    assert read == sorted([
        (CLASSES,),
        tuple(_depth_id(p, True) for p in PERIODS),
        tuple(_depth_id(p, False) for p in PERIODS),
        (TRACTS,),
        (WATERWAYS,),
    ])
    for loader in _nodes(LOADING):
        ids = _read_by(loader)
        windowed = re.findall(r"curio_load_data\((?:\"[^\"]+\"|\[!! data !!\]), bounds=bounds\)", loader["content"])
        whole = re.findall(r"curio_load_data\(\"[^\"]+\"\)", loader["content"])
        if set(ids) <= set(RASTER_IDS):
            assert (len(windowed), len(whole)) == (1, 0), loader["content"]
            assert "\nregion = input_0\n" in loader["content"], loader["content"]
        else:
            assert (len(windowed), len(whole)) == (0, len(ids)) == (0, 1), loader["content"]
    # The period on a depth loader's second circle picks its depth, by the
    # label the Projection period node returns it with: no code of the
    # loader's own reads it.
    for nbs in (True, False):
        loader = _loader_of(_depth_id(PERIODS[0], nbs))
        (widget,) = loader["metadata"]["widgets"]
        assert widget["type"] == "dataset" and widget["options"]["pickedBy"] == "input_1", widget
        assert widget["options"]["choices"] == {p: _depth_id(p, nbs) for p in PERIODS}, widget
        assert "input_1" not in loader["content"], loader["content"]


def test_each_scenario_chooses_by_scouts_classes_takes_the_statistics_and_maps_the_depth():
    """The two Raster Calculators that choose hold one code, SCOUT's class
    table read as the four kinds of NbS, and differ in the solutions their
    widget chooses, none or every class; the NbS scenario is a copy of the
    other. Each feeds a Raster Calculator holding the statistics its code
    starts by showing, and an Autark map of its depth."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    spec = _dataflow()
    nodes = {n["id"]: n for n in spec["nodes"]}
    calculators = _calculators(CALCULATE)
    (code,) = {n["content"] for n in calculators}
    tables = {}
    for calculator in calculators:
        # The code reads its widget through a chip, so it parses once resolved,
        # as a run sends it.
        resolved, problems = resolve_references(code, calculator["metadata"]["widgets"], "python")
        assert problems == [], (calculator["id"], problems)
        tables[calculator["id"]] = _literal_dict(_function_body(resolved), "NBS_CLASSES")
        assert tables[calculator["id"]] == _curio_classes()
    assert 'return raster_calculate("choose", [input_0, input_1, input_2], codes=codes, output_file=curio_output_file)' in code
    assert {n["content"] for n in _calculators(STATISTICS)} == {_starters_statistics()}

    loaders = {
        "classes": _loader_of(CLASSES)["id"],
        "nbs": _loader_of(_depth_id(PERIODS[0], True))["id"],
        "no-nbs": _loader_of(_depth_id(PERIODS[0], False))["id"],
    }
    assert len(set(loaders.values())) == 3, loaders
    scenarios = {s["id"]: s for s in spec["scenarios"]}
    assert set(scenarios) == {"no-nbs", "nbs"}
    chosen, codes = {}, {}
    for scenario in scenarios.values():
        members = [nodes[i] for i in scenario["nodes"]]
        assert sorted(_kind(n) for n in members) == sorted(
            [MAP, MAP, CALCULATOR, CALCULATOR, CALCULATOR, TRANSFORMATION])
        (calculator,) = [n for n in members if n["type"] == CALCULATOR and _returns(n) == CALCULATE]
        (statistics,) = [n for n in members if n["type"] == CALCULATOR and _returns(n) == STATISTICS]
        (depth_map,) = [n for n in members if n["type"] == MAP and _feeds(spec, n["id"]) == {"in": calculator["id"]}]
        feeds = {e["targetHandle"]: e["source"] for e in spec["edges"] if e["target"] == calculator["id"]}
        assert feeds == {"in": loaders["classes"], "in_1": loaders["nbs"], "in_2": loaders["no-nbs"]}
        assert [e["source"] for e in spec["edges"] if e["target"] == statistics["id"]] == [calculator["id"]]
        assert [e["source"] for e in spec["edges"] if e["target"] == depth_map["id"]] == [calculator["id"]]
        (widget,) = calculator["metadata"]["widgets"]
        assert {k: widget[k] for k in ("name", "type", "default", "options")} == {
            "name": "use_NBS_classes", "type": "checkbox-group", "default": ALL_NBS, "options": {"choices": ALL_NBS},
        }
        chosen[scenario["name"]] = widget["value"]
        codes[scenario["name"]] = [c for c, kind in tables[calculator["id"]].items() if kind in widget["value"]]
    assert chosen == {"No NbS": [], "NbS": ALL_NBS}
    # Every NbS is every one of SCOUT's classes, as with SCOUT's six names.
    assert codes == {"No NbS": [], "NbS": [21, 31, 43, 52, 71, 81, 90, 95]} == {"No NbS": [], "NbS": sorted(_scout_classes())}
    copies = {nodes[i]["metadata"]["copiedFrom"][-1] for i in scenarios["nbs"]["nodes"]}
    assert copies == set(scenarios["no-nbs"]["nodes"])


def test_each_scenarios_map_draws_its_depth_in_blues_titled_with_its_legend_hidden():
    """Each Autark map holds one document: the depth's band in autk-grammar's
    blues, over the range both maps share, the layer titled by the grammar's
    ``title``, the map's legend hidden by ``showUi``, valid for the grammar."""
    from utk_curio.backend.app.agents.domain import document_validation

    maps = [parts["depth map"] for parts in _scenario_parts(_dataflow()).values()]
    assert len(maps) == 2
    for depth_map in maps:
        assert json.loads(depth_map["content"]) == MAP_DOCUMENT, depth_map["content"]
        named = depth_map["content"].replace("[!! input_0 !!]", "input_0")
        assert document_validation.validate(MAP, named) == {"status": document_validation.STATUS_VALID}


def test_both_scenarios_maps_share_one_color_range_that_holds_every_depth():
    """The two scenarios' depth maps color over one range, so a color is the
    same depth on both: each holds the same ``colorMapRange``. It runs from 0
    to the deepest flood of any period, with or without NbS, rounded up to a
    whole metre, at the dataflow's corners, which take every cell of SCOUT's
    grid; another region only narrows it."""
    import numpy as np
    import rasterio

    spec = _dataflow()
    ranges = {}
    for scenario, parts in _scenario_parts(spec).items():
        (layer,) = json.loads(parts["depth map"]["content"])["map"]["layerRefs"]
        ranges[scenario] = layer.get("colorMapRange")
    assert ranges == {"no-nbs": DEPTH_RANGE, "nbs": DEPTH_RANGE}, ranges

    deepest = 0.0
    for period in PERIODS:
        for nbs in (True, False):
            with rasterio.open(_data_file(_depth_id(period, nbs))) as raster:
                cells = np.ma.masked_invalid(raster.read(1, masked=True).astype("float64")).compressed()
            assert cells.size > 0 and float(cells.min()) >= DEPTH_RANGE[0], (period, nbs)
            deepest = max(deepest, float(cells.max()))
    assert deepest <= DEPTH_RANGE[1] < deepest + 1, (deepest, DEPTH_RANGE)


def test_an_autark_map_after_the_difference_draws_the_change_in_depth_on_a_sequential_scale():
    """An Autark map after the Depth change, both in no scenario, draws the
    size of NbS minus No NbS, a difference with no sign, on a sequential
    scale, the layer titled by the grammar's ``title``, the map's legend
    hidden by ``showUi``, valid for the grammar."""
    from utk_curio.backend.app.agents.domain import document_validation

    spec = _dataflow()
    difference = _comparisons(spec)[("choose", "difference")]
    assert difference["id"] not in _members(spec)
    difference_map = _map_after(spec, difference["id"])
    assert difference_map["id"] not in _members(spec)
    assert json.loads(difference_map["content"]) == DIFFERENCE_MAP_DOCUMENT, difference_map["content"]
    named = difference_map["content"].replace("[!! input_0 !!]", "input_0")
    assert document_validation.validate(MAP, named) == {"status": document_validation.STATUS_VALID}


def test_the_riverside_tracts_read_cdcs_tracts_and_nhds_waterways_and_a_map_draws_their_vulnerability():
    """A Python Computation in no scenario reads the SVI tracts on circle 0
    and the waterways on circle 1. An Autark map after it, in no scenario,
    draws each tract's SVI percentile in reds over the whole range a percentile
    takes, the layer titled by the grammar's ``title``, the map's legend hidden
    by ``showUi``, valid for the grammar."""
    from utk_curio.backend.app.agents.domain import document_validation

    spec = _dataflow()
    riverside = _riverside(spec)
    assert _feeds(spec, riverside["id"]) == {"in": _loader_of(TRACTS)["id"], "in_1": _loader_of(WATERWAYS)["id"]}
    vulnerability_map = _map_after(spec, riverside["id"])
    assert vulnerability_map["id"] not in _members(spec)
    assert json.loads(vulnerability_map["content"]) == VULNERABILITY_MAP_DOCUMENT, vulnerability_map["content"]
    named = vulnerability_map["content"].replace("[!! input_0 !!]", "input_0")
    assert document_validation.validate(MAP, named) == {"status": document_validation.STATUS_VALID}


def test_each_scenario_averages_its_depth_over_each_tracts_land_and_in_each_period():
    """In each scenario, Tract depth reads its Flood depth on circle 0, the
    riverside tracts on circle 1 and the waterways on circle 2; Average depth
    by period reads the riverside tracts, the waterways and the Region node's
    region on circles 0, 1 and 2, and SCOUT's seven rasters itself, by literal
    id with the region's bounds, for each period the Projection period node
    offers, choosing the depth with SCOUT's class table read as the four kinds
    and the same solutions as its scenario's Flood depth. Each holds one code
    in both scenarios, and the NbS ones are copies of the No NbS ones."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.execution.code_references import resolve_references

    spec = _dataflow()
    parts = _scenario_parts(spec)
    riverside, waterways = _riverside(spec)["id"], _loader_of(WATERWAYS)["id"]
    region = _setting_nodes(spec)["Region"]["id"]
    for scenario, part in parts.items():
        assert _feeds(spec, part["tract depth"]["id"]) == {
            "in": part["choose"]["id"], "in_1": riverside, "in_2": waterways,
        }, scenario
        assert _feeds(spec, part["by period"]["id"]) == {"in": riverside, "in_1": waterways, "in_2": region}, scenario
        assert "\nregion = input_2\n" in part["by period"]["content"], scenario
        assert part["by period"]["metadata"]["widgets"] == part["choose"]["metadata"]["widgets"], scenario
    for name in ("tract depth", "by period"):
        (_,) = {part[name]["content"] for part in parts.values()}
        assert parts["nbs"][name]["metadata"]["copiedFrom"] == [parts["no-nbs"][name]["id"]], name
        assert "copiedFrom" not in parts["no-nbs"][name]["metadata"], name
    by_period = parts["no-nbs"]["by period"]
    assert sorted(dataset_ids_in_code(by_period["content"])) == sorted(RASTER_IDS)
    calls = re.findall(r"curio_load_data\(\"[^\"]+\", bounds=bounds\)", by_period["content"])
    assert len(calls) == len(RASTER_IDS), by_period["content"]
    resolved, problems = resolve_references(by_period["content"], by_period["metadata"]["widgets"], "python")
    assert problems == [], problems
    assert _literal_dict(_function_body(resolved), "NBS_CLASSES") == _curio_classes()
    assert _period_keys(_function_body(resolved)) == list(PERIODS) == _settings()["timeline"]["options"]["choices"]


def test_an_autark_map_after_the_tract_difference_draws_the_size_of_each_tracts_change():
    """An Autark map after the Depth change per tract, which subtracts the
    scenarios' tract depths, both in no scenario, draws the size of each
    tract's change in mean depth on the depth change's scale, the layer
    titled by the grammar's ``title``, the map's legend hidden by ``showUi``,
    valid for the grammar."""
    from utk_curio.backend.app.agents.domain import document_validation

    spec = _dataflow()
    change = _comparisons(spec)[("tract depth", "difference")]
    assert change["id"] not in _members(spec)
    change_map = _map_after(spec, change["id"])
    assert change_map["id"] not in _members(spec)
    assert json.loads(change_map["content"]) == TRACT_CHANGE_MAP_DOCUMENT, change_map["content"]
    named = change_map["content"].replace("[!! input_0 !!]", "input_0")
    assert document_validation.validate(MAP, named) == {"status": document_validation.STATUS_VALID}


def test_each_scenario_maps_its_tracts_mean_depth_over_the_depth_maps_range():
    """Issue 9 of the plan answering komar41's review: inside each scenario,
    an Autark map after its Tract depth draws each riverside tract's mean
    depth, as the map of the change per tract draws its change, over the
    range the depth maps share, which every tract's mean depth stays inside:
    one document in both scenarios, the NbS map a copy of the No NbS one,
    valid for the grammar."""
    from utk_curio.backend.app.agents.domain import document_validation

    spec = _dataflow()
    parts = _scenario_parts(spec)
    for scenario, part in parts.items():
        tract_map = part["tract map"]
        assert _map_after(spec, part["tract depth"]["id"]) == tract_map, scenario
        assert json.loads(tract_map["content"]) == TRACT_DEPTH_MAP_DOCUMENT, tract_map["content"]
        named = tract_map["content"].replace("[!! input_0 !!]", "input_0")
        assert document_validation.validate(MAP, named) == {"status": document_validation.STATUS_VALID}
    assert parts["nbs"]["tract map"]["content"] == parts["no-nbs"]["tract map"]["content"]
    assert parts["nbs"]["tract map"]["metadata"]["copiedFrom"] == [parts["no-nbs"]["tract map"]["id"]]
    (layer,) = TRACT_DEPTH_MAP_DOCUMENT["map"]["layerRefs"]
    (change,) = TRACT_CHANGE_MAP_DOCUMENT["map"]["layerRefs"]
    assert {k: v for k, v in layer.items() if k not in ("colorMapRange", "title")} == {
        k: v for k, v in change.items() if k != "title"
    }
    assert layer["colorMapRange"] == DEPTH_RANGE


def test_every_nodes_code_resolves_with_nothing_left_over():
    """Every node's code resolves to code that compiles, a depth loader's once
    the period its Data widget is picked by is read: each of SCOUT's periods
    in turn, on its second circle."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    spec = _dataflow()
    for n in spec["nodes"]:
        if n["type"] in (LOADING, CALCULATOR, PYTHON):
            widgets = n["metadata"].get("widgets") or []
            picked = [w for w in widgets if "pickedBy" in (w.get("options") or {})]
            circles = sorted(_circle(handle) for handle in _feeds(spec, n["id"]))
            periods = list(picked[0]["options"]["choices"]) if picked else [None]
            assert not picked or periods == list(PERIODS), n["id"]
            for period in periods:
                inputs = [{"slot": slot, **({"value": period} if picked and slot == 1 else {})} for slot in circles]
                code, problems = resolve_references(n["content"], widgets, "python", inputs if picked else ())
                assert problems == [], (n["id"], problems)
                assert "[!!" not in code
                compile(_function_body(code), n["id"], "exec")


def test_the_changes_and_the_charts_hold_what_they_compare():
    """Each node comparing the scenarios reads No NbS in circle 0 and NbS in
    circle 1, as the Compare Scenarios node it replaced did, and keeps its
    label: the Depth change, a Raster Calculator of the size of NbS's depth
    minus No NbS's; the Depth change per tract, a Python node of the size of
    the change in the tracts' numbers, joined on their FIPS code; the
    Vega-Lite package's Bars of the median depth, its Points of each tract's SVI percentile
    against its mean depth and its Grouped bars of the mean depth of each
    period, each its template's spec, its widgets set as the Compare node's
    chart drew it: its columns, the rows combined by the mean, Compare's
    default for a bar, and the axes titled as Compare titled them. The grouped
    bars combine one row per period and scenario, so each bar is its row, as
    Compare drew it."""
    spec = _dataflow()
    found = _comparisons(spec)
    assert set(found) == COMPARISONS
    assert COMPARE not in {n["type"] for n in spec["nodes"]}
    parts = _scenario_parts(spec)
    for (part, mode), node in found.items():
        assert _feeds(spec, node["id"]) == {"in": parts["no-nbs"][part]["id"], "in_1": parts["nbs"][part]["id"]}
        assert node["id"] not in _members(spec)
    labels = {key: node["title"] for key, node in found.items()}
    assert labels == {
        ("choose", "difference"): "Depth change", ("statistics", "chart"): "Median flood depth",
        ("tract depth", "difference"): "Depth change per tract", ("tract depth", "chart"): "Vulnerability against depth",
        ("by period", "chart"): "Depth by period",
    }
    depth_change = found[("choose", "difference")]
    assert (depth_change["type"], depth_change["content"]) == (CALCULATOR, DEPTH_CHANGE_CODE)
    tract_change = found[("tract depth", "difference")]
    assert tract_change["type"] == PYTHON
    assert 'before, after = input_0.set_index("FIPS"), input_1.set_index("FIPS")\n' in tract_change["content"]
    assert "\nout[numbers] = (now - was).abs()\n" in tract_change["content"]
    for node in (depth_change, tract_change):
        assert set(node["metadata"]) == {"keywords"}, node["metadata"]
    manifest = json.loads((CHART_PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    templates = {f"{manifest['id']}/{t['id']}": t for t in manifest["templates"]}
    widgets = {
        ("statistics", "chart"): (BARS, {"y": "median", "combine": "mean", "y_title": "mean of median"}),
        ("tract depth", "chart"): (POINTS, {
            "x": "RPL_THEMES", "y": "mean_depth_m", "x_title": "RPL_THEMES", "y_title": "mean_depth_m",
        }),
        ("by period", "chart"): (GROUPED_BARS, {
            "x": "period", "y": "mean_depth_m", "combine": "mean", "x_title": "period", "y_title": "mean_depth_m",
        }),
    }
    for key, (node_type, values) in widgets.items():
        chart = found[key]
        template = templates[node_type]
        assert chart["type"] == node_type, key
        assert chart["content"] == (CHART_PACKAGE / template["source"]).read_text(encoding="utf-8")
        assert set(chart["metadata"]) == {"keywords", "widgets"}, chart["metadata"]
        assert [{k: v for k, v in w.items() if k != "value"} for w in chart["metadata"]["widgets"]] == template["widgets"]
        assert {w["name"]: w["value"] for w in chart["metadata"]["widgets"]} == values, key


# ---------------------------------------------------------------------------
# The proof: the dataflow's nodes, in the sandbox, give what SCOUT's gives
# ---------------------------------------------------------------------------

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


def _execute(code, file_path, node_type, data_type, workspace, **kwargs):
    from utk_curio.sandbox.app.worker import _worker_init, execute_code

    _worker_init()
    return execute_code(
        textwrap.indent(code, "    "), file_path, node_type, data_type,
        save_dataset=False, media_dir=str(workspace / "media"), **kwargs,
    )


def _settings_at(region=None, period=None) -> dict:
    """The widgets of the nodes that hold the settings, the Region and the
    Projection period nodes, by node id: at *region* and *period* when given,
    else at the values the dataflow holds."""
    values = {}
    if region is not None:
        top, left, bottom, right = region
        values.update({"topleft": {"lat": top, "lon": left}, "bottomright": {"lat": bottom, "lon": right}})
    if period is not None:
        values["timeline"] = period
    settings = {}
    for node in _setting_nodes(_dataflow()).values():
        widgets = []
        for widget in node["metadata"]["widgets"]:
            widget = copy.deepcopy(widget)
            if widget["name"] in values:
                widget["value"] = values[widget["name"]]
            widgets.append(widget)
        settings[node["id"]] = widgets
    return settings


def _circle(handle: str) -> int:
    """The input circle an edge's ``targetHandle`` names."""
    return 0 if handle == "in" else int(handle.split("_")[1])


def _fed_in_circle_order(spec: dict, node_id: str) -> list:
    """The nodes on *node_id*'s circles, in circle order."""
    return [source for handle, source in sorted(_feeds(spec, node_id).items(), key=lambda item: _circle(item[0]))]


def _runner(workspace, *, fails=False):
    """Runs one node of the dataflow as Run All runs it in the sandbox, its
    references resolved and its package's modules handed to it:
    ``(output, error)``."""
    from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
    from utk_curio.backend.app.execution.code_references import resolve_references

    def run(node, file_path, data_type, widgets=(), circles=0, values=None):
        # *values*, by circle, are what a run reads of the circles before it
        # writes the code, for a dataset widget one of them picks.
        inputs = [{"slot": slot, **({"value": values[slot]} if values else {})} for slot in range(circles)]
        code, problems = resolve_references(node["content"], list(widgets), "python", inputs=inputs)
        if problems and fails:
            return None, "\n".join(problem["message"] for problem in problems)
        assert problems == [], problems
        paths = {i: str(_data_file(i)) for i in dataset_ids_in_code(code)}
        result = _execute(code, file_path, node["type"], data_type, workspace, dataset_paths=paths,
                          package_modules=PACKAGE_MODULES.get(node["type"]))
        if result["stderr"]:
            if fails:
                return None, result["stderr"]
            raise AssertionError(result["stderr"])
        return result["output"], None

    return run


def _run_loaders(run, settings: dict) -> tuple[dict, str | None]:
    """The nodes that hold the settings, their widgets at *settings*
    (:func:`_settings_at`), then every Data Loading node, on the outputs of
    the nodes wired into it in circle order, as Run All runs them: the region
    comes out a dict and the period a str, SCOUT's rasters rasters, and the
    tracts and the waterways layers. Each node's output, by its id."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    spec = _dataflow()
    nodes = {node["id"]: node for node in spec["nodes"]}
    kinds = {"Region": "dict", "Projection period": "str"}
    loaded = {}
    for node_id, widgets in settings.items():
        output, error = run(nodes[node_id], "", "", widgets)
        if error:
            return loaded, error
        assert output["dataType"] == kinds[nodes[node_id]["title"]], output
        loaded[node_id] = output["path"]
    for loader in _nodes(LOADING):
        fed = [loaded[source] for source in _fed_in_circle_order(spec, loader["id"])]
        widgets = (loader.get("metadata") or {}).get("widgets") or []
        # A depth loader's Data widget is picked by the period on its second
        # circle, which a run reads before it writes the loader's code.
        values = [load_from_duckdb(path) for path in fed] if widgets else None
        if len(fed) > 1:
            output, error = run(loader, repr(fed), "outputs", widgets, circles=len(fed), values=values)
        else:
            output, error = run(loader, fed[0] if fed else "", "", widgets, circles=len(fed), values=values)
        if error:
            return loaded, error
        rasters = set(_read_by(loader)) <= set(RASTER_IDS)
        assert output["dataType"] == ("raster" if rasters else "geodataframe"), output
        loaded[loader["id"]] = output["path"]
    return loaded, None


def _run_riverside_part(run, loaded: dict, depths: dict) -> dict:
    """The riverside tracts, then each scenario's Tract depth on its Flood
    depth (*depths*, the output of its Raster Calculator that chooses, by
    scenario) and its Average depth by period, on the region its third circle
    reads, as Run All runs them: the output of each, ``"riverside"`` and
    ``(scenario, part)``."""
    spec = _dataflow()
    riverside = _riverside(spec)
    waterways = loaded[_loader_of(WATERWAYS)["id"]]
    found = {}
    output, _ = run(riverside, repr([loaded[_loader_of(TRACTS)["id"]], waterways]), "outputs")
    assert output["dataType"] == "geodataframe", output
    found["riverside"] = output["path"]
    for scenario, parts in _scenario_parts(spec).items():
        output, _ = run(parts["tract depth"], repr([depths[scenario], found["riverside"], waterways]), "outputs")
        assert output["dataType"] == "geodataframe", output
        found[(scenario, "tract depth")] = output["path"]
        by_period = parts["by period"]
        region = loaded[_feeds(spec, by_period["id"])["in_2"]]
        output, _ = run(by_period, repr([found["riverside"], waterways, region]), "outputs",
                        by_period["metadata"]["widgets"])
        assert output["dataType"] == "dataframe", output
        found[(scenario, "by period")] = output["path"]
    return found


def _run_both_scenarios_riverside_part(workspace) -> dict:
    """Run All's path to the riverside part at the dataflow's own settings:
    the loaders, each scenario's Raster Calculator that chooses, then the
    riverside part (:func:`_run_riverside_part`), with each output loaded."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    run = _runner(workspace)
    loaded, error = _run_loaders(run, _settings_at())
    assert error is None, error
    depths = {}
    for scenario, parts in _scenario_parts(_dataflow()).items():
        depth, _statistics, error = _run_scenario(run, loaded, parts["choose"], parts["statistics"])
        assert error is None, error
        depths[scenario] = depth["path"]
    paths = _run_riverside_part(run, loaded, depths)
    return {"run": run, "paths": paths, **{key: load_from_duckdb(path) for key, path in paths.items()}}


def _run_scenario(run, loaded: dict, calculator: dict, statistics: dict, chosen=None):
    """One scenario's Raster Calculator that chooses, its widget at *chosen*
    when given, else at the value the dataflow holds, then its Raster
    Calculator of statistics: ``(depth output, statistics output, error)``."""
    spec = _dataflow()
    feeds = {e["targetHandle"]: e["source"] for e in spec["edges"] if e["target"] == calculator["id"]}
    inputs = repr([loaded[feeds[handle]] for handle in ("in", "in_1", "in_2")])
    widgets = calculator["metadata"]["widgets"]
    if chosen is not None:
        widgets = [{**w, "value": list(chosen)} for w in widgets]
    depth, error = run(calculator, inputs, "outputs", widgets)
    if error:
        return None, None, error
    assert depth["dataType"] == "raster", depth
    statistics_output, error = run(statistics, depth["path"], "raster")
    if error:
        return depth, None, error
    assert statistics_output["dataType"] == "dataframe", statistics_output
    return depth, statistics_output, None


def run_dataflow(workspace, region=None, period=None, chosen=ALL_NBS, *, fails=False):
    """Run the dataflow's Region and Projection period nodes, its loaders and
    one scenario's two Raster Calculators, the one that chooses, then the one
    of statistics, as Run All runs them in the sandbox, with the Region and
    Projection period nodes' widgets at *region* and *period* (the dataflow's
    own when not given) and the calculator's widget at *chosen*:
    ``(depth artifact id, depth, statistics)``, or with *fails* the first
    error."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    run = _runner(workspace, fails=fails)
    loaded, error = _run_loaders(run, _settings_at(region, period))
    if error:
        return error
    # No NbS's two calculators, the first of each in the dataflow's order; the
    # widget's value is *chosen* whichever scenario's they are.
    parts = _scenario_parts(_dataflow())["no-nbs"]
    assert [parts["choose"], parts["statistics"]] == [_calculators(CALCULATE)[0], _calculators(STATISTICS)[0]]
    depth, statistics, error = _run_scenario(run, loaded, parts["choose"], parts["statistics"], chosen)
    if error:
        return error
    return depth["path"], load_from_duckdb(depth["path"]), load_from_duckdb(statistics["path"])


@pytest.mark.parametrize("case", sorted(DATAFLOW_CASES))
def test_the_dataflow_gives_what_scouts_function_gives(workspace, monkeypatch, case):
    """The same cells, transform, median and mean, exactly, as SCOUT's function
    on the same rasters, region, period and solutions: the dataflow's period
    and kinds of NbS, given to SCOUT's function as SCOUT names them."""
    import numpy as np

    region, period, chosen = DATAFLOW_CASES[case]
    year, names = _scout_call(period, chosen)
    # The call of SCOUT's function this case is, whose pin it is held to.
    scout_region, scout_year, scout_names = CASES[case]
    assert (region, year, sorted(names)) == (scout_region, scout_year, sorted(scout_names)), case
    profile, cells, _tags, _metrics = run_scout(workspace / "s", monkeypatch, region, year, names)
    monkeypatch.chdir(workspace)
    _art, depth, table = run_dataflow(workspace, region, period, chosen)
    try:
        assert depth.dtypes == ("float64",)
        ours = depth.read(1)
        # Every value and every nodata cell. A nodata cell is NaN in both; SCOUT
        # keeps the NaN bits its source file had, Curio writes one NaN.
        assert ours.shape == cells.shape == PINS[case].shape
        assert np.array_equal(ours, cells, equal_nan=True)
        assert np.array_equal(np.isnan(ours), np.isnan(cells))
        assert tuple(depth.transform)[:6] == pytest.approx(tuple(profile["transform"])[:6], abs=1e-12)
        assert depth.crs == profile["crs"]
    finally:
        depth.close()
    assert list(table.columns) == ["mean", "median", "min", "max", "count"]
    row = table.iloc[0]
    assert (float(row["median"]), float(row["mean"])) == (float(np.nanmedian(cells)), float(np.nanmean(cells)))
    assert (float(row["median"]), float(row["mean"])) == (PINS[case].median, PINS[case].mean)
    assert int(row["count"]) == int(np.count_nonzero(~np.isnan(cells)))


#: SCOUT's median and mean flood depth on its whole grid, without NbS and with
#: every NbS, for two periods (``PINS``), by the label the dataflow gives them.
SCOUT_DEPTHS = {
    "2020 - 2050": {"No NbS": (7.163970947265625, 6.346452299531106), "NbS": (4.900075276692708, 5.312285760833436)},
    "2050 - 2080": {"No NbS": (7.083333333333334, 4.972232118870031), "NbS": (5.666666666666667, 4.703412297068202)},
}


@pytest.mark.parametrize("period", sorted(SCOUT_DEPTHS))
def test_both_scenarios_at_the_dataflows_corners_give_scouts_median_and_mean(workspace, monkeypatch, period):
    """Run All's path at the dataflow's own corners, the period set on the
    Projection period node: the loaders once, then
    each scenario's Raster Calculator that chooses, with the solutions its
    widget holds, and its Raster Calculator of statistics. Without NbS the
    median flood depth is 7.164 m
    and with every NbS 4.900 m in 2020 - 2050; 7.083 m and 5.667 m in
    2050 - 2080, SCOUT's numbers on its whole grid."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    monkeypatch.chdir(workspace)
    spec = _dataflow()
    nodes = {n["id"]: n for n in spec["nodes"]}
    run = _runner(workspace)
    loaded, error = _run_loaders(run, _settings_at(period=period))
    assert error is None, error
    found = {}
    for scenario in spec["scenarios"]:
        members = [nodes[i] for i in scenario["nodes"]]
        (calculator,) = [n for n in members if n["type"] == CALCULATOR and _returns(n) == CALCULATE]
        (statistics,) = [n for n in members if n["type"] == CALCULATOR and _returns(n) == STATISTICS]
        depth, table, error = _run_scenario(run, loaded, calculator, statistics)
        assert error is None, error
        raster = load_from_duckdb(depth["path"])
        try:
            assert (raster.height, raster.width) == SCOUT_SHAPE
        finally:
            raster.close()
        row = load_from_duckdb(table["path"]).iloc[0]
        found[scenario["name"]] = (float(row["median"]), float(row["mean"]))
    assert found == SCOUT_DEPTHS[period]


def test_the_depth_is_a_raster_autark_loads(workspace, monkeypatch):
    """The calculator's depth is what #718's raster route serves the Autark
    node, at its own size, inside its caps: SCOUT's whole grid, SCOUT's cells
    for the NbS scenario."""
    import numpy as np
    from rasterio.io import MemoryFile

    from utk_curio.sandbox.util.rasters import serve_raster

    _profile, cells, _tags, _metrics = run_scout(workspace / "s", monkeypatch, *CASES["scout-2020-all"])
    monkeypatch.chdir(workspace)
    art_id, depth, _table = run_dataflow(workspace)
    try:
        stored = depth.read(1)
    finally:
        depth.close()
    payload, meta = serve_raster(art_id, max_cells=AUTARK_MAX_CELLS, max_side=AUTARK_MAX_SIDE)
    assert meta["crs"] == "EPSG:4326" and (meta["width"], meta["height"], meta["count"]) == (2592, 2064, 1)
    a, b, c, d, e, f = meta["transform"]
    assert b == 0 and d == 0 and a > 0 and e < 0
    assert (c, f) == pytest.approx((SCOUT_REGION[1], SCOUT_REGION[0]), abs=1e-12)
    with MemoryFile(payload) as memory, memory.open() as served:
        assert served.read(1).tobytes() == stored.tobytes()
        assert np.array_equal(served.read(1), cells, equal_nan=True)


@pytest.mark.parametrize(
    "settings, sentence",
    [
        ({"region": (41.7, SCOUT_REGION[1], SCOUT_REGION[2], SCOUT_REGION[3])},
         "reach past data.scout.flood-nbs-classes, which covers west -90.6879323"),
        ({"region": (SCOUT_REGION[2], SCOUT_REGION[3], SCOUT_REGION[0], SCOUT_REGION[1])},
         "are not (west, south, east, north) with west less than east and south less than north"),
        # The depth loaders' Data widget, which the period picks, says it.
        ({"period": "2030"}, 'Data has no choice for "2030", the value of input_1. '
                             'Its choices are "2020 - 2050", "2050 - 2080" and "2080 - 2100".'),
    ],
)
def test_a_setting_the_dataflow_cannot_use_says_why(workspace, settings, sentence):
    error = run_dataflow(workspace, fails=True, **settings)
    assert isinstance(error, str) and sentence in error, error


# ---------------------------------------------------------------------------
# The riverside tracts: the nodes, in the sandbox, give what this file computes
# from the datasets on its own
# ---------------------------------------------------------------------------

def _riverside_by_hand():
    """The tracts that NHD's stream and river areas touch, and NHD's water,
    read from the datasets' files with geopandas."""
    import geopandas as gpd

    tracts = gpd.read_file(_data_file(TRACTS))
    water = gpd.read_file(_data_file(WATERWAYS))
    rivers = water[water["FTYPE"] == RIVER].union_all()
    return tracts[tracts.intersects(rivers)].reset_index(drop=True), water


def _grid_by_hand():
    """SCOUT's grid, every cell of which the dataflow's corners take: its
    transform, its shape, and each cell's area in km2 on the mean Earth's
    sphere, between its row's two edges."""
    import numpy as np
    import rasterio

    with rasterio.open(_data_file(CLASSES)) as raster:
        transform, shape = raster.transform, raster.shape
    edges = np.radians(transform.f + transform.e * np.arange(shape[0] + 1))
    rows = EARTH_RADIUS_KM ** 2 * np.radians(abs(transform.a)) * np.abs(np.sin(edges[:-1]) - np.sin(edges[1:]))
    return transform, shape, np.broadcast_to(rows[:, None], shape)


def _depth_by_hand(period: str, chosen):
    """The depth a scenario's Flood depth holds, from SCOUT's three rasters:
    with NbS where the cell's class is one of the chosen kinds, by SCOUT's
    names of them, without elsewhere, and 0 m where the raster it reads has
    no depth."""
    import numpy as np
    import rasterio

    names = _scout_call(period, chosen)[1]
    codes = [code for code, name in _scout_classes().items() if name in names]
    with rasterio.open(_data_file(CLASSES)) as raster:
        classes = raster.read(1)
    depths = []
    for nbs in (True, False):
        with rasterio.open(_data_file(_depth_id(period, nbs))) as raster:
            depths.append(np.ma.filled(raster.read(1, masked=True).astype("float64"), np.nan))
    picked = np.where(np.isin(classes, codes), depths[0], depths[1])
    return np.where(np.isfinite(picked), picked, 0.0)


def _inside(shapes, transform, shape):
    """The cells whose centres lie in *shapes*."""
    from rasterio.features import geometry_mask

    return geometry_mask(list(shapes), out_shape=shape, transform=transform, invert=True)


CHOSEN = {"no-nbs": [], "nbs": ALL_NBS}


def test_the_riverside_tracts_are_the_28_tracts_nhds_rivers_touch(workspace, monkeypatch):
    """The Python Computation keeps the tracts NHD's stream and river areas
    touch, with CDC's columns and outlines: 28 tracts in the three counties,
    where 81,021 people live, each with an SVI percentile."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    monkeypatch.chdir(workspace)
    run = _runner(workspace)
    loaded, error = _run_loaders(run, _settings_at())
    assert error is None, error
    riverside = _riverside(_dataflow())
    output, _ = run(riverside, repr([loaded[_loader_of(TRACTS)["id"]], loaded[_loader_of(WATERWAYS)["id"]]]), "outputs")
    ours = load_from_duckdb(output["path"])
    expected, _water = _riverside_by_hand()
    assert list(ours.columns) == [*TRACT_COLUMNS, "geometry"]
    assert ours.crs.to_epsg() == 4326
    assert list(ours["FIPS"]) == list(expected["FIPS"])
    assert ours.geometry.geom_equals_exact(expected.geometry, tolerance=1e-9).all()
    assert len(ours) == RIVERSIDE_TRACTS and int(ours["E_TOTPOP"].sum()) == RIVERSIDE_PEOPLE
    assert {code[:5] for code in ours["FIPS"]} == {"19163", "17161", "17073"}
    assert ours["RPL_THEMES"].between(0, 1).all()


def test_each_tracts_depth_is_its_lands_mean_weighted_by_area(workspace, monkeypatch):
    """Each scenario's Tract depth gives every riverside tract the mean depth
    of its cells that are not water, each cell weighted by its area, for the
    period the scenario maps (2020 - 2050), and that land's area: what this
    file computes cell by cell from SCOUT's rasters, tract by tract."""
    import numpy as np

    monkeypatch.chdir(workspace)
    ran = _run_both_scenarios_riverside_part(workspace)
    tracts, water = _riverside_by_hand()
    transform, shape, area = _grid_by_hand()
    wet = _inside(water.geometry, transform, shape)
    lands = [_inside([outline], transform, shape) & ~wet for outline in tracts.geometry]
    land_km2 = np.array([float(area[land].sum()) for land in lands])
    for scenario, chosen in CHOSEN.items():
        ours = ran[(scenario, "tract depth")]
        assert list(ours.columns) == [*TRACT_COLUMNS, "geometry", "mean_depth_m", "land_km2"], scenario
        assert ours.crs.to_epsg() == 4326
        assert list(ours["FIPS"]) == list(tracts["FIPS"]), scenario
        weighted = _depth_by_hand(PERIODS[0], chosen) * area
        means = np.array([float(weighted[land].sum()) for land in lands]) / land_km2
        assert ours["land_km2"].to_numpy() == pytest.approx(land_km2, abs=6e-4), scenario
        assert ours["mean_depth_m"].to_numpy() == pytest.approx(means, abs=6e-4), scenario
        assert (ours["mean_depth_m"] >= 0).all() and (ours["mean_depth_m"] <= DEPTH_RANGE[1]).all()
    assert float(land_km2.sum()) == pytest.approx(RIVERSIDE_LAND_KM2, abs=5e-3)


def test_each_period_average_is_the_riverside_lands_mean_and_agrees_with_the_tracts(workspace, monkeypatch):
    """Each scenario's Average depth by period gives, for each of SCOUT's
    three periods, the mean depth over all the riverside tracts' land with its
    scenario's solutions: what this file computes from SCOUT's rasters, and
    lower with every NbS in each period. For the period both scenarios map,
    it is their Tract depth averaged with each tract's land as its weight."""
    import numpy as np

    monkeypatch.chdir(workspace)
    ran = _run_both_scenarios_riverside_part(workspace)
    tracts, water = _riverside_by_hand()
    transform, shape, area = _grid_by_hand()
    land = _inside(tracts.geometry, transform, shape) & ~_inside(water.geometry, transform, shape)
    for scenario, chosen in CHOSEN.items():
        name = "NbS" if chosen else "No NbS"
        table = ran[(scenario, "by period")]
        assert list(table.columns) == ["period", "mean_depth_m", "land_km2"]
        assert table.to_dict("records") == [
            {"period": period, "mean_depth_m": PERIOD_DEPTHS[name][period], "land_km2": RIVERSIDE_LAND_KM2}
            for period in PERIODS
        ], scenario
        for period in PERIODS:
            depth = _depth_by_hand(period, chosen)
            assert round(float((depth * area)[land].sum()) / float(area[land].sum()), 3) == PERIOD_DEPTHS[name][period]
        per_tract = ran[(scenario, "tract depth")]
        weighted = float(np.average(per_tract["mean_depth_m"], weights=per_tract["land_km2"]))
        assert weighted == pytest.approx(PERIOD_DEPTHS[name][PERIODS[0]], abs=1e-3), scenario
    for period in PERIODS:
        assert PERIOD_DEPTHS["NbS"][period] < PERIOD_DEPTHS["No NbS"][period], period


def test_the_changes_and_the_charts_give_the_columns_their_maps_and_charts_read(workspace, monkeypatch):
    """Run in the sandbox on the riverside part's outputs: the Depth change
    per tract joins the two scenarios' tracts on their FIPS code and gives
    each tract the size of its change in mean depth, which its map reads (in
    2020 - 2050, 23 tracts change, by up to 1.603 m, and 5 do not), what
    Compare Scenarios' Difference in Absolute keyed on FIPS wrote for them
    (``keyed_change``), column for column, also with NbS's tracts in the
    opposite order; the scatter's rows, its ``inputs`` as a chart stacks them
    (``stack_inputs``, the twin of the browser's), hold every tract in both
    scenarios with the SVI percentile and the mean depth it reads, and the
    grouped bars' one row per period and scenario, so each bar is its row:
    what Compare's stacked tables held (``stacked_rows``), the outlines left
    out. Each is what Compare's own functions wrote on these inputs
    (``flood_tracts.json``), and so are ``keyed_change`` and
    ``stacked_rows``."""
    import numpy as np
    from geopandas.testing import assert_geodataframe_equal

    from utk_curio.backend.tests._support.scenario_changes import (
        assert_frame_matches,
        assert_rows_match,
        keyed_change,
        stacked_rows,
    )
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb
    from utk_curio.sandbox.util.scenario_stack import stack_inputs

    monkeypatch.chdir(workspace)
    ran = _run_both_scenarios_riverside_part(workspace)
    run, paths = ran["run"], ran["paths"]
    found = _comparisons(_dataflow())

    def run_on(node, part, nbs_path=None):
        both = repr([paths[("no-nbs", part)], nbs_path or paths[("nbs", part)]])
        output, _ = run(node, both, "outputs", circles=2)
        return load_from_duckdb(output["path"])

    none, nbs = ran[("no-nbs", "tract depth")], ran[("nbs", "tract depth")]
    change = run_on(found[("tract depth", "difference")], "tract depth")
    assert change.crs.to_epsg() == 4326
    assert list(change["FIPS"]) == list(none["FIPS"])
    assert change.geometry.geom_equals_exact(ran["riverside"].geometry, tolerance=1e-9).all()
    sizes = np.abs(nbs["mean_depth_m"].to_numpy() - none["mean_depth_m"].to_numpy())
    assert change["mean_depth_m"].to_numpy() == pytest.approx(sizes, abs=1e-12)
    assert list(change["change"]) == ["unchanged" if size == 0 else "changed" for size in sizes]
    assert (int((sizes > 0).sum()), int((sizes == 0).sum()), float(sizes.max())) == (23, 5, pytest.approx(1.603))
    for column in ("RPL_THEMES", "E_TOTPOP", "land_km2"):
        assert (change[column] == 0).all(), column
    compared = keyed_change(none, nbs, "FIPS", absolute=True)
    assert list(change.columns)[:2] == ["FIPS", "change"], list(change.columns)
    assert list(change.columns) == list(compared.columns)
    assert change.dtypes.astype(str).tolist() == compared.dtypes.astype(str).tolist()
    assert_geodataframe_equal(change, compared)
    held = _compare_fixture()
    assert_frame_matches(change, held["change"], rel=FIXTURE_REL, what="the Depth change per tract")
    assert_frame_matches(compared, held["change"], rel=FIXTURE_REL, what="keyed_change")
    reversed_tracts = save_to_duckdb(nbs.iloc[::-1].reset_index(drop=True), node_id="nbs-tracts-reversed")
    again = run_on(found[("tract depth", "difference")], "tract depth", reversed_tracts)
    assert_geodataframe_equal(again, keyed_change(none, load_from_duckdb(reversed_tracts), "FIPS", absolute=True))
    assert_geodataframe_equal(again, change)
    assert_frame_matches(again, held["change"], rel=FIXTURE_REL, what="NbS's tracts reversed")

    def rows_of(part, compares: dict):
        """The chart's rows, and the scenarios' rows as Compare stacked them,
        each without outlines: what Compare's stacked table held (*compares*)."""
        entries = [("no-nbs", "No NbS", ran[("no-nbs", part)]), ("nbs", "NbS", ran[("nbs", part)])]
        rows = stack_inputs(entries)
        stacked = stacked_rows(entries)
        assert [{k: v for k, v in row.items() if k != "__input__"} for row in rows] == stacked, part
        assert_rows_match([{k: v for k, v in row.items() if k != "__input__"} for row in rows], compares["rows"],
                          rel=FIXTURE_REL, what=f"the chart's rows of {part}")
        assert_rows_match(stacked, compares["rows"], rel=FIXTURE_REL, what=f"stacked_rows of {part}")
        return rows, stacked

    rows, points = rows_of("tract depth", held["scatter"])
    assert len(points) == len(rows) == 2 * RIVERSIDE_TRACTS
    assert [row["scenario_name"] for row in points] == ["No NbS"] * RIVERSIDE_TRACTS + ["NbS"] * RIVERSIDE_TRACTS
    assert [row["__input__"] for row in rows] == [0] * RIVERSIDE_TRACTS + [1] * RIVERSIDE_TRACTS
    for column in ("RPL_THEMES", "mean_depth_m"):
        for scenario in ("no-nbs", "nbs"):
            tracts = ran[(scenario, "tract depth")]
            assert str(tracts[column].dtype) == "float64" and tracts[column].notna().all(), (scenario, column)
        assert all(isinstance(row[column], float) for row in rows), column

    rows, bars = rows_of("by period", held["byPeriod"])
    assert [list(row) for row in bars] == [["scenario", "scenario_name", "period", "mean_depth_m", "land_km2"]] * len(bars)
    assert [(row["scenario_name"], row["period"], row["mean_depth_m"]) for row in bars] == [
        (name, period, PERIOD_DEPTHS[name][period]) for name in ("No NbS", "NbS") for period in PERIODS
    ]
    assert [(row["scenario_name"], row["period"], row["mean_depth_m"]) for row in rows] == [
        (name, period, PERIOD_DEPTHS[name][period]) for name in ("No NbS", "NbS") for period in PERIODS
    ]
    # The grouped bars' mean combines one row per bar.
    assert len({(row["scenario"], row["period"]) for row in rows}) == len(rows) == 2 * len(PERIODS)


#: The tract NbS's outputs leave out, and the one No NbS's leave out, in the
#: next test: the first and the last riverside tract.
LEFT_OUT, ONLY_WITH_NBS = 0, -1


def test_a_tract_one_side_lacks_is_removed_or_added_as_compare_wrote_it(workspace, monkeypatch):
    """A user's edit can leave a tract out of one scenario. The Depth change
    per tract then writes what Compare Scenarios' Difference in Absolute
    keyed on FIPS wrote (``keyed_change``): a tract only No NbS has is
    ``removed``, in No NbS's order, its numbers empty and its outline No
    NbS's; a tract only NbS has is ``added``, after every tract of No NbS's,
    its numbers empty and its outline NbS's. Every other tract holds the size
    of its change. The inputs are the riverside tracts as Tract depth hands
    them on, CDC's columns and outlines, each with a mean depth and its land.
    Each is what Compare's own function wrote on these inputs
    (``flood_tracts.json``), and so is ``keyed_change``."""
    import numpy as np
    from geopandas.testing import assert_geodataframe_equal

    from utk_curio.backend.tests._support.scenario_changes import assert_frame_matches, keyed_change
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    monkeypatch.chdir(workspace)
    tracts, _water = _riverside_by_hand()
    none = tracts[[*TRACT_COLUMNS, "geometry"]].reset_index(drop=True)
    rng = np.random.default_rng(RIVERSIDE_TRACTS)
    none["mean_depth_m"] = np.round(rng.uniform(0, 4, len(none)), 3)
    none["land_km2"] = np.round(rng.uniform(1, 12, len(none)), 3)
    nbs = none.copy()
    nbs["mean_depth_m"] = np.where(np.arange(len(nbs)) % 5 == 0, none["mean_depth_m"],
                                   np.round(none["mean_depth_m"] * 0.7, 3))
    fips = list(none["FIPS"])
    left_out, only_with_nbs = fips[LEFT_OUT], fips[ONLY_WITH_NBS]
    cases = {
        "removed": (none, nbs[nbs["FIPS"] != left_out].reset_index(drop=True), left_out),
        "added": (none[none["FIPS"] != only_with_nbs].reset_index(drop=True), nbs, only_with_nbs),
    }
    run = _runner(workspace)
    node = _comparisons(_dataflow())[("tract depth", "difference")]
    numbers = ["E_TOTPOP", "RPL_THEMES", "mean_depth_m", "land_km2"]
    for change, (before, after, tract) in cases.items():
        stored = [save_to_duckdb(before, node_id=f"no-nbs-{change}"), save_to_duckdb(after, node_id=f"nbs-{change}")]
        output, _ = run(node, repr(stored), "outputs", circles=2)
        ours = load_from_duckdb(output["path"])
        # The two inputs as the node reads them, back from the store.
        compared = keyed_change(*(load_from_duckdb(path) for path in stored), "FIPS", absolute=True)
        assert list(ours.columns) == list(compared.columns), change
        assert ours.dtypes.astype(str).tolist() == compared.dtypes.astype(str).tolist(), change
        assert_geodataframe_equal(ours, compared)
        held = _compare_fixture()["oneSide"][change]
        assert_frame_matches(ours, held, what=f"the Depth change per tract, {change}")
        assert_frame_matches(compared, held, what=f"keyed_change, {change}")
        expected_order = fips if change == "removed" else [f for f in fips if f != tract] + [tract]
        assert list(ours["FIPS"]) == expected_order, change
        (row,) = ours.index[ours["FIPS"] == tract]
        assert ours.loc[row, "change"] == change
        assert ours.loc[row, numbers].isna().all(), change
        outline = (before if change == "removed" else after).set_index("FIPS").geometry[tract]
        assert ours.geometry[row].equals_exact(outline, 1e-9), change
        others = ours[ours["FIPS"] != tract]
        sizes = np.abs(after.set_index("FIPS").loc[others["FIPS"], "mean_depth_m"].to_numpy()
                       - before.set_index("FIPS").loc[others["FIPS"], "mean_depth_m"].to_numpy())
        assert others["mean_depth_m"].to_numpy() == pytest.approx(sizes, abs=1e-12), change
        assert list(others["change"]) == ["unchanged" if size == 0 else "changed" for size in sizes], change
        assert 0 < list(others["change"]).count("unchanged") < len(others), change


def test_the_median_chart_reads_each_scenarios_statistics_as_compare_stacked_them(workspace, monkeypatch):
    """At the dataflow's own settings, the Bars chart's rows, its ``inputs``
    as a chart stacks them, are each scenario's statistics, one row each:
    SCOUT's median and mean flood depth for its whole grid, 7.164 m and
    4.900 m the medians, what Compare Scenarios' stacked table held
    (``stacked_rows``); the mean the chart combines each bar's one row by is
    the row's median. They are what Compare's own function wrote
    (``flood_tracts.json``), and so is ``stacked_rows``."""
    from utk_curio.backend.tests._support.scenario_changes import assert_rows_match, stacked_rows
    from utk_curio.sandbox.util.parsers import load_from_duckdb
    from utk_curio.sandbox.util.scenario_stack import stack_inputs

    spec = _dataflow()
    chart = _comparisons(spec)[("statistics", "chart")]
    parts_of = _scenario_parts(spec)
    assert chart["type"] == BARS, chart["type"]
    assert _feeds(spec, chart["id"]) == {"in": parts_of["no-nbs"]["statistics"]["id"],
                                         "in_1": parts_of["nbs"]["statistics"]["id"]}
    monkeypatch.chdir(workspace)
    run = _runner(workspace)
    loaded, error = _run_loaders(run, _settings_at())
    assert error is None, error
    statistics = {}
    for scenario, parts in parts_of.items():
        _depth, table, error = _run_scenario(run, loaded, parts["choose"], parts["statistics"])
        assert error is None, error
        statistics[scenario] = table["path"]
    entries = [("no-nbs", "No NbS", load_from_duckdb(statistics["no-nbs"])),
               ("nbs", "NbS", load_from_duckdb(statistics["nbs"]))]
    rows = stack_inputs(entries)
    assert [{k: v for k, v in row.items() if k != "__input__"} for row in rows] == stacked_rows(entries)
    held = _compare_fixture()["median"]["rows"]
    assert_rows_match([{k: v for k, v in row.items() if k != "__input__"} for row in rows], held, rel=FIXTURE_REL,
                      what="the median chart's rows")
    assert_rows_match(stacked_rows(entries), held, rel=FIXTURE_REL, what="stacked_rows")
    assert [(row["__input__"], row["scenario"], row["scenario_name"]) for row in rows] == [
        (0, "no-nbs", "No NbS"), (1, "nbs", "NbS"),
    ]
    assert [(row["median"], row["mean"]) for row in rows] == [
        SCOUT_DEPTHS["2020 - 2050"]["No NbS"], SCOUT_DEPTHS["2020 - 2050"]["NbS"],
    ]


def _depth_raster(path, depths):
    """A float64 raster of *depths* in metres on SCOUT's grid's corner, in
    EPSG:4326, NaN its nodata, as a Raster Calculator that chooses writes one."""
    import numpy as np
    import rasterio
    from affine import Affine

    values = np.asarray(depths, dtype="float64")
    a, _b, c, _d, e, f = SCOUT_GRID
    with rasterio.open(
        path, "w", driver="GTiff", width=values.shape[1], height=values.shape[0], count=1, dtype="float64",
        crs="EPSG:4326", transform=Affine(a, 0.0, c, 0.0, e, f), nodata=float("nan"),
    ) as target:
        target.write(values, 1)
    return rasterio.open(path)


def test_the_depth_change_is_the_size_of_nbs_minus_no_nbs_as_compare_took_it(workspace, tmp_path):
    """The Depth change is a Raster Calculator, run as the sandbox runs one,
    with Rasterization's modules: the size of NbS's depth, on input_1, minus No
    NbS's, on input_0, cell by cell, on the depths' grid: 0 where the
    solutions change nothing, no value where either depth has none. These are
    the cells Compare Scenarios' Difference in Absolute took from the same
    depths, pinned when Compare Scenarios went."""
    import numpy as np

    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    nan = float("nan")
    none = _depth_raster(tmp_path / "no-nbs.tif", [[0.0, 2.5, 7.25, nan], [10.5, 0.0, 1.0, 3.0]])
    nbs = _depth_raster(tmp_path / "nbs.tif", [[0.0, 1.0, 7.25, 2.0], [8.0, 0.5, nan, 4.75]])
    node = _comparisons(_dataflow())[("choose", "difference")]
    code, problems = _resolve(node["content"], circles=2)
    assert problems == [], problems
    inputs = repr([save_to_duckdb(none, node_id="no-nbs-depth"), save_to_duckdb(nbs, node_id="nbs-depth")])
    result = _execute(code, inputs, CALCULATOR, "outputs", workspace, package_modules=PACKAGE_MODULES[CALCULATOR])
    assert result["stderr"] == "", result["stderr"]
    assert result["output"]["dataType"] == "raster", result["output"]
    change = load_from_duckdb(result["output"]["path"])
    try:
        cells = change.read(1, masked=True).astype("float64").filled(np.nan)
        assert (change.crs.to_epsg(), change.width, change.height) == (4326, 4, 2)
        assert change.transform == none.transform
    finally:
        change.close()
    expected = np.array([[0.0, 1.5, 0.0, nan], [2.5, 0.5, nan, 1.75]])
    assert np.array_equal(cells, expected, equal_nan=True), cells


def _resolve(content: str, circles: int):
    """*content* with its references resolved as a run resolves a node's with
    *circles* input circles: ``(code, problems)``."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    return resolve_references(content, [], "python", inputs=[{"slot": slot} for slot in range(circles)])


def test_the_depth_change_at_the_dataflows_corners_is_scouts_change(workspace, monkeypatch):
    """At the dataflow's own settings, on SCOUT's whole grid: the Depth change
    of the two scenarios' depths is 0 m or more everywhere, larger than 0 m
    on 267,494 cells, 0 m on 842,515 and of no value on 4,239,879, where a
    depth has none, by up to 10.645 m (``test_scout_flood_e2e.py``), on the
    depths' grid."""
    import numpy as np

    from utk_curio.sandbox.util.parsers import load_from_duckdb

    monkeypatch.chdir(workspace)
    run = _runner(workspace)
    loaded, error = _run_loaders(run, _settings_at())
    assert error is None, error
    depths = {}
    for scenario, parts in _scenario_parts(_dataflow()).items():
        depth, _statistics, error = _run_scenario(run, loaded, parts["choose"], parts["statistics"])
        assert error is None, error
        depths[scenario] = depth["path"]
    node = _comparisons(_dataflow())[("choose", "difference")]
    output, _ = run(node, repr([depths["no-nbs"], depths["nbs"]]), "outputs", circles=2)
    assert output["dataType"] == "raster", output
    change, none = load_from_duckdb(output["path"]), load_from_duckdb(depths["no-nbs"])
    try:
        assert (change.height, change.width) == SCOUT_SHAPE
        assert tuple(change.transform)[:6] == tuple(none.transform)[:6] and change.crs == none.crs
        cells = change.read(1, masked=True).astype("float64").filled(np.nan)
    finally:
        change.close()
        none.close()
    finite = cells[~np.isnan(cells)]
    counts = (int((finite < 0).sum()), int((finite > 0).sum()), int((finite == 0).sum()), int(cells.size - finite.size))
    assert counts == (0, 267494, 842515, 4239879), counts
    assert float(finite.max()) == pytest.approx(10.645233154296875, abs=1e-5)
