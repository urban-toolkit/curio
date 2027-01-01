"""``curio.building-proposals@1``: Stack Blocks, run the way the canvas runs it.

Stack Blocks stands one to six blocks on each outline a column marks and gives
the layer of buildings back with them. Its node holds its settings and one call
of ``stack_blocks``, from the package's module ``building_proposals``.

Four things hold its blocks to what they should be:

- **the original.** ``fixtures/building_massing/`` holds made-up buildings and
  designs, what Autark's ``building-massing.ts`` gave for them at commit
  12fb678011d, and the script that recorded it (``record.mjs``). In percent,
  every block has the original's base and top, and its shape within a
  millionth of a square meter. Each design the original refuses is refused.
- **cases worked out by hand.** A house of 40 by 30 m, in round numbers: its
  blocks' places, heights and floor areas.
- **another place.** The same made-up block in another UTM zone, and south of
  the equator, under the same settings, and a turned outline in degrees and in
  a web map's stretched units, give the same meters.
- **what comes before and after it.** It takes what the Map Editor's own code
  gives, its output is stored and read back as a run stores it, and each block
  is a shape a map draws (``area_check``).

The libraries are imported inside the tests, so a checkout without one fails
its tests alone.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import math
import re
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE_ID = "curio.building-proposals"
PACKAGE = REPO / "packages" / f"{PACKAGE_ID}@1"
MODULE = "building_proposals"
SKILL = PACKAGE / "skills" / "building-proposals"
RECORDED = Path(__file__).parent / "fixtures" / "building_massing"
COMMIT = "12fb678011d"

#: UTM zone 33 north, and a corner of a block in it, on its central meridian
#: at about 45 degrees north.
UTM = "EPSG:32633"
CORNER = (500000, 5000000)
#: The same block's corner in another zone, and south of the equator, where
#: the numbers count down from 10,000,000.
ELSEWHERE = {"EPSG:32618": (500000, 4500000), "EPSG:32756": (500000, 6250000)}
#: The systems a layer may come in: meters, degrees, and two whose units
#: stretch the ground.
SYSTEMS = (UTM, "EPSG:4326", "EPSG:3857", "EPSG:3395")

#: What every other row holds in the columns a design's blocks gain.
DESIGN = ["design_block", "design_height", "design_floor_area"]


def _manifest() -> dict:
    return json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))


def _template() -> dict:
    (template,) = _manifest()["templates"]
    return template


def _source() -> str:
    return (PACKAGE / _template()["source"]).read_text(encoding="utf-8")


def _recorded(name: str) -> dict:
    return json.loads((RECORDED / name).read_text(encoding="utf-8"))


@pytest.fixture()
def package_modules(tmp_path):
    """While the test runs, the package's module imports by name, staged into
    a folder of the run's own as the sandbox stages it
    (``staging.stage_package_modules``). Yields what was staged."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path / "run-building-proposals"
    run.mkdir()
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield staged


@pytest.fixture()
def stack(package_modules):
    """The package's ``stack_blocks``."""
    import importlib

    return importlib.import_module(MODULE).stack_blocks


def _run(code: str, value=None, **functions):
    """What a Python node whose code is *code* returns for *value* on its
    first circle, run as the sandbox runs it."""
    from utk_curio.sandbox.util.input_names import call_as_node

    slots = None if value is None else [0]
    return call_as_node(textwrap.indent(code, "    "), dict(functions), value, slots)


def _resolved(code: str, widgets: list[dict]) -> str:
    """*code* with its references written as a run writes them."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    resolved, problems = resolve_references(code, widgets, "python", inputs=[{"slot": 0}])
    assert problems == [], problems
    return resolved


def run_node(layer, **values):
    """Stack Blocks' output for *layer*, its widgets at *values*, as a person
    sets them, else at their defaults. The module must be staged."""
    widgets = _template()["widgets"]
    unknown = sorted(set(values) - {widget["name"] for widget in widgets})
    assert not unknown, f"Stack Blocks has no widget {', '.join(unknown)}"
    at = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]
    return _run(_resolved(_source(), at), layer)


def _house(west, south, width, depth, corner=CORNER):
    """An outline of *width* by *depth* meters, from the block's *corner*."""
    from shapely.geometry import box

    x, y = corner
    return box(x + west, y + south, x + west + width, y + south + depth)


def _ring(outer, inner):
    """The outline *outer* with the courtyard *inner*."""
    from shapely.geometry import Polygon

    return Polygon(outer.exterior, [inner.exterior])


def _turned(degrees, width=40, depth=30):
    """An outline of *width* by *depth* meters around the corner, turned by *degrees*."""
    from shapely import affinity

    return affinity.rotate(_house(-width / 2, -depth / 2, width, depth), degrees, origin=CORNER)


def _layer(shapes, crs=UTM, **columns):
    """A layer of *shapes*, each marked and with an id of its own from 1, but
    where *columns* say otherwise."""
    import geopandas as gpd

    held = {"building_id": list(range(1, len(shapes) + 1)), "design": 1, "height": 20.0, **columns}
    return gpd.GeoDataFrame(held, geometry=list(shapes), crs=crs)


def _apart(shape, other) -> float:
    """How many square units *shape* and *other* do not share."""
    return shape.symmetric_difference(other).area


def _map_problem(shape, crs):
    """Why a map would draw nothing of a layer that holds *shape*, or None."""
    from shapely.geometry import mapping

    from utk_curio.sandbox.util.area_check import area_problem

    return area_problem(mapping(shape), crs)


# ---------------------------------------------------------------------------
# The package
# ---------------------------------------------------------------------------

def test_the_package_is_one_node_and_the_module_its_code_calls():
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    manifest = load_package_manifest(PACKAGE)
    assert (manifest.package_id, manifest.major, manifest.name, manifest.publisher, manifest.license) == (
        PACKAGE_ID, 1, "Building Proposals", "Curio", "MIT",
    )
    assert manifest.read_only is True and manifest.kind == "node"
    assert [(t.template_id, t.label) for t in manifest.templates] == [("stack-blocks", "Stack Blocks")]
    assert module_names(PACKAGE, manifest) == frozenset({MODULE})
    assert "tools" not in _manifest()
    # Its settings are its whole content, so it opens on them and a plan starts it whole.
    assert _template()["starterIsContent"] is True and _template()["opensOnControls"] is True


def test_it_takes_one_layer_or_several_of_which_its_code_names_one():
    """An agent's Solve refuses to feed a node a kind of output that its template does not list, and a Map Editor that hands on
    a ground, the buildings and a landmark gives a dict."""
    from utk_curio.backend.app.agents.domain.validation import _RUNTIME_TO_PORT_TYPE

    (template,) = _manifest()["templates"]
    (port,) = template["inputPorts"]
    assert {_RUNTIME_TO_PORT_TYPE[kind] for kind in ("geodataframe", "dict", "list")} == set(port["types"])


def test_its_integrity_map_holds_each_file_as_it_is():
    recorded = json.loads((PACKAGE / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    files = {
        path.relative_to(PACKAGE).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in PACKAGE.rglob("*") if path.is_file() and path.name != "integrity.json"
    }
    assert recorded == files


def test_a_run_of_the_node_is_handed_the_module(tmp_curio):
    from utk_curio.backend.app.packages.application.python_modules import modules_for_node
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_directory("guest", PACKAGE)
    assert modules_for_node("guest", f"{PACKAGE_ID}/stack-blocks") == {
        "root": str(package_dir("guest", PACKAGE.name) / "sources"), "names": [MODULE],
    }


def test_the_nodes_code_reads_each_widget_once_in_its_one_call(stack):
    """Each setting of the function is a widget of its own name with the
    function's own default, but the blocks: a new node opens with one block of
    40 m on the whole outline, as the original's ``defaultMassingBlocks``."""
    widgets = {widget["name"]: widget for widget in _template()["widgets"]}
    assert re.findall(r"\[!! (\w+) !!\]", _source()) == list(widgets)
    call = ast.parse(textwrap.dedent(_resolved(_source(), list(widgets.values())).split("return ")[1])).body[0].value
    assert [keyword.arg for keyword in call.keywords] == list(widgets)

    parameters = inspect.signature(stack).parameters
    assert list(parameters) == ["layer", *widgets]
    defaults = {name: widgets[name]["default"] for name in widgets}
    blocks = {name: defaults.pop(name) for name in ("heights", "widths", "depths")}
    assert blocks == {"heights": [40], "widths": [100], "depths": [100]}
    assert defaults == {name: parameters[name].default for name in defaults}
    assert widgets["sizes"]["options"]["choices"] == list(inspect.getmodule(stack).SIZES)
    # A dashboard's visitor can change what designs a building, and not the names of columns.
    assert {name for name, widget in widgets.items() if widget["type"] == "text"} == {
        "mark_column", "id_column", "height_column", "base_column",
    }
    # A label is one line of small type over its control, cut where the panel ends.
    assert max(len(widget["label"]) for widget in widgets.values()) <= 30


# ---------------------------------------------------------------------------
# Against the original
# ---------------------------------------------------------------------------

def _as_an_autark_node_hands_it_on(building: dict) -> list[dict]:
    """The rows of *building*, a feature as Autark's pages hold one: a row for
    each part, with its own height, its base as it says it, and the building's id."""
    from shapely.geometry import shape

    said = {key: value for key, value in building["properties"].items() if key != "parts"}
    geometry = building["geometry"]
    if geometry["type"] != "GeometryCollection":
        return [{**said, "design": 1, "geometry": shape(geometry)}]
    parts = {
        part["geometryIndex"]: {key: value for key, value in part.items() if key != "geometryIndex"}
        for part in building["properties"]["parts"]
    }
    return [
        {**said, **parts[place], "design": 1, "geometry": shape(part)} for place, part in enumerate(geometry["geometries"])
    ]


def _building_layer(building: dict):
    import geopandas as gpd

    return gpd.GeoDataFrame(_as_an_autark_node_hands_it_on(building), crs="EPSG:3395")


def _blocks_of(case: dict) -> dict:
    heights, widths, depths = zip(*case["blocks"]) if case["blocks"] else ((), (), ())
    return {"heights": list(heights), "widths": list(widths), "depths": list(depths)}


def test_the_recording_is_of_the_original_at_its_commit():
    output = _recorded("output.json")
    assert (output["source"], output["commit"]) == ("usecases/src/shared/building-massing.ts", COMMIT)
    script = (RECORDED / "record.mjs").read_text(encoding="utf-8")
    assert f"const COMMIT = '{COMMIT}';" in script and "/Users/" not in script
    given = _recorded("input.json")
    assert list(output["cases"]) == [case["name"] for case in given["cases"]]
    assert list(output["refusals"]) == [case["name"] for case in given["refusals"]]


@pytest.mark.parametrize("case", _recorded("input.json")["cases"], ids=lambda case: case["name"])
def test_each_block_has_the_originals_shape_base_and_top(stack, case):
    """The original gives a building as one feature whose parts lie at their
    levels. A first block as wide and as deep as the outline is there one part
    for each part on the ground, which Stack Blocks joins."""
    import shapely
    from shapely.geometry import shape

    out = stack(_building_layer(case["building"]), **_blocks_of(case))

    original = _recorded("output.json")["cases"][case["name"]]
    levels: dict = {}
    for part in original["properties"]["parts"]:
        areas = levels.setdefault((part["min_height"], part["height"]), [])
        areas.append(shape(original["geometry"]["geometries"][part["geometryIndex"]]))
    assert list(zip(out["min_height"], out["height"])) == sorted(levels)
    for block, level in zip(out.geometry, sorted(levels)):
        assert _apart(block, shapely.union_all(levels[level])) < 1e-6, level
    assert set(out["building_id"]) == {original["properties"]["building_id"]}
    assert set(out["design_height"]) == {original["properties"]["height"]}


#: What Stack Blocks says of each design the original refuses, and what to do.
REFUSED_AS_THE_ORIGINAL = {
    "no block": ("There is no block to stack", "Give a height for each, from the ground up"),
    "seven blocks": ("at most 6 blocks, and there are 7 heights", "Take 1 out"),
    "a block of half a meter": ("Block 1 is 0.5 m high", "Give it a height from 1 to 500 m"),
    "a block of 501 meters": ("Block 2 is 501 m high", "Give it a height from 1 to 500 m"),
    "a width of 9 percent": ("Block 1 is 9 percent wide", "Give it a width from 10 to 100 percent"),
    "a depth of 101 percent": ("Block 1 is 101 percent deep", "Give it a depth from 10 to 100 percent"),
    "a block wider than the one below it": (
        "Block 2 is wider than the block below it, 70 against 60 percent", "Make it 60 or less, or block 1 wider"),
    "a block deeper than the one below it": (
        "Block 2 is deeper than the block below it, 70 against 60 percent", "Make it 60 or less, or block 1 deeper"),
    "a block inside the courtyard": ("Block 2 has nothing to stand on", "Make it wider or deeper"),
    "a building that starts above the ground": (
        "building_id 7 is marked, and no area of it stands on the ground", "Mark its parts whose min_height is 0 too"),
}


@pytest.mark.parametrize("case", _recorded("input.json")["refusals"], ids=lambda case: case["name"])
def test_what_the_original_refuses_is_refused_with_what_to_do(stack, case):
    assert _recorded("output.json")["refusals"][case["name"]]
    with pytest.raises(ValueError) as refused:
        stack(_building_layer(case["building"]), **_blocks_of(case))
    for words in REFUSED_AS_THE_ORIGINAL[case["name"]]:
        assert words in str(refused.value), str(refused.value)


# ---------------------------------------------------------------------------
# Worked out by hand
# ---------------------------------------------------------------------------

def test_a_house_of_40_by_30_meters(package_modules, capsys):
    """Ten floors of 40 by 30 m, then five of 20 by 15 m in the middle of
    them: 35 and 17.5 m high, and 12,000 and 1,500 square meters of floor."""
    out = run_node(_layer([_house(0, 0, 40, 30)]), heights=[35, 17.5], widths=[100, 50], depths=[100, 50], floor_height=3.5)

    assert list(zip(out["min_height"], out["height"])) == [(0, 35), (35, 52.5)]
    assert out.geometry.iloc[0].equals(_house(0, 0, 40, 30))
    assert _apart(out.geometry.iloc[1], _house(10, 7.5, 20, 15)) < 1e-6
    assert out["design_block"].tolist() == [1, 2]
    assert out["design_height"].tolist() == [52.5, 52.5]
    assert out["design_floor_area"].tolist() == pytest.approx([13_500, 13_500])
    assert capsys.readouterr().out == "building_id 1: 2 blocks, 52.5 m tall, 13,500 square meters of floor.\n"


def test_a_new_node_stands_one_block_of_40_meters_on_the_whole_outline(package_modules):
    out = run_node(_layer([_house(0, 0, 40, 30)]))
    assert list(zip(out["min_height"], out["height"])) == [(0, 40)]
    assert out.geometry.iloc[0].equals(_house(0, 0, 40, 30))
    assert out["design_floor_area"].tolist() == pytest.approx([40 * 30 * 40 / 3.4])


def test_a_courtyard_stays_open_in_every_block(stack):
    """A court of 20 by 20 m in a house of 40 by 40: rings of 1,200, then, 36
    m wide, of 896, then, 32 m wide, of 624 square meters."""
    court = _house(10, 10, 20, 20)
    out = stack(_layer([_ring(_house(0, 0, 40, 40), court)]), [10, 10, 10], [100, 90, 80], [100, 90, 80], floor_height=5)
    assert out.area.tolist() == pytest.approx([1200, 896, 624])
    for block in out.geometry:
        assert len(block.interiors) == 1 and _apart(block, block.union(court)) == pytest.approx(400)
    assert out["design_floor_area"].tolist() == pytest.approx([(1200 + 896 + 624) * 2] * 3)


def test_a_shorter_list_of_sizes_goes_on_with_its_last_and_an_empty_one_keeps_the_outlines(stack):
    out = stack(_layer([_house(0, 0, 40, 30)]), [10, 10, 10], [100, 50])
    across, deep = out.bounds["maxx"] - out.bounds["minx"], out.bounds["maxy"] - out.bounds["miny"]
    assert (across.tolist(), deep.tolist()) == ([40, 20, 20], [30, 30, 30])


def test_a_first_height_of_0_keeps_the_outlines_own(stack):
    """Two floors of 3 m more on a house of 12 m."""
    out = stack(_layer([_house(0, 0, 40, 30)], height=[12]), [0, 6], [100, 80], [100, 80], floor_height=3)
    assert list(zip(out["min_height"], out["height"])) == [(0, 12), (12, 18)]
    assert out["design_floor_area"].tolist() == pytest.approx([4 * 1200 + 2 * 768] * 2)
    # An outline's own height may be any: the limits are for the heights one gives.
    (tall,) = stack(_layer([_house(0, 0, 40, 30)], height=[541.3]), [0])["height"]
    assert tall == 541.3


def test_a_floor_area_gives_the_heights_a_wide_and_a_slender_tower_need(stack, capsys):
    """20,000 square meters in floors of 3.4 m: 25 floors of 800 are 85 m, and
    50 of 400 are 170 m. Each marked outline gets heights of its own."""
    lots = _layer([_house(0, 0, 40, 20), _house(100, 0, 20, 20)])
    out = stack(lots, [30], floor_area=20_000)
    assert out["height"].tolist() == pytest.approx([85, 170])
    assert out["design_floor_area"].tolist() == pytest.approx([20_000, 20_000])
    assert capsys.readouterr().out.splitlines() == [
        "building_id 1: 1 block, 85 m tall, 20,000 square meters of floor.",
        "building_id 2: 1 block, 170 m tall, 20,000 square meters of floor.",
    ]


def test_a_floor_area_stretches_the_heights_given_alone(stack):
    """Blocks of 20 and 10 m on 1,200 and 300 square meters hold 27,000 cubic
    meters, which are 9,000 square meters in floors of 3 m: for 7,500, a sixth
    is taken off each. A podium that keeps its own 6 m holds 2,400 of the
    7,500, and the tower on it the other 5,100: 51 m of 300 square meters."""
    house = _layer([_house(0, 0, 40, 30)], height=[6])
    half = {"widths": [100, 50], "depths": [100, 50], "floor_height": 3, "floor_area": 7500}
    out = stack(house, [20, 10], **half)
    assert out["height"].tolist() == pytest.approx([20 * 22.5 / 27, 30 * 22.5 / 27])
    out = stack(house, [0, 10], **half)
    assert list(zip(out["min_height"], out["height"])) == [(0, 6), (6, pytest.approx(57))]
    assert out["design_floor_area"].tolist() == pytest.approx([7500, 7500])


# ---------------------------------------------------------------------------
# Meters, wherever the layer lies
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("crs", SYSTEMS)
def test_sizes_in_meters_run_along_a_turned_outlines_own_sides(stack, crs):
    """An outline of 40 by 30 m turned by 29 degrees, and a block of 20 by 10
    m along its sides: the same meters whether the layer comes in meters, in
    degrees, or in a web map's units, which stretch the ground at 45 degrees
    north by 1.4, and areas by 2."""
    given = _layer([_turned(29)]).to_crs(crs)
    out = stack(given, [30, 40], [40, 20], [30, 10], sizes="meters")

    assert out.crs == given.crs
    # A block as wide and as deep as the outline is the outline, corner for corner.
    assert out.geometry.iloc[0].equals_exact(given.geometry.iloc[0])
    assert _apart(out.to_crs(UTM).geometry.iloc[1], _turned(29, 20, 10)) < 1e-5
    assert out["design_floor_area"].tolist() == pytest.approx([(1200 * 30 + 200 * 40) / 3.4] * 2, rel=1e-6)
    if crs == "EPSG:3857":
        assert out.area.iloc[1] == pytest.approx(200 * 2, rel=0.01)
    # And so is one given any size above the outline's own.
    wide = stack(given, [30, 40], [500, 20], [500, 10], sizes="meters")
    assert wide.geometry.iloc[0].equals_exact(given.geometry.iloc[0])
    assert wide.geometry.iloc[1].equals(out.geometry.iloc[1])


@pytest.mark.parametrize(("turned", "width_runs"), [
    (0, 0), (29, 29), (44, 44), (45, 45), (46, 136), (60, 150), (90, 0), (119, 29), (135, 45),
])
def test_the_width_runs_along_the_side_nearest_to_west_to_east(stack, turned, width_runs):
    """In a box turned by 45 degrees it runs along the side that rises to the
    right, however the box came to lie so."""
    from shapely import affinity

    out = stack(_layer([_turned(turned)]), [10], [16], [4], sizes="meters")
    expected = affinity.rotate(_house(-8, -2, 16, 4), width_runs, origin=CORNER)
    assert _apart(out.geometry.iloc[0], expected) < 1e-5


@pytest.mark.parametrize("sizes", ["percent", "meters"])
@pytest.mark.parametrize("crs", sorted(ELSEWHERE))
def test_the_same_block_in_another_zone_and_in_the_south_gives_the_same_blocks(package_modules, crs, sizes):
    """A courtyard house and a neighbor, moved to another UTM zone and south of
    the equator with the node's settings as they were: the same blocks from
    the block's corner, the same heights and the same floor area, in the
    zone's meters and in degrees."""
    from shapely import affinity

    settings = {"heights": [24, 40], "widths": [100, 85] if sizes == "percent" else [40, 34],
                "depths": [90, 80] if sizes == "percent" else [27, 24], "sizes": sizes}

    def designed(system, corner, given_in):
        layer = _layer(
            [_ring(_house(0, 0, 40, 30, corner), _house(12, 9, 14, 11, corner)), _house(50, 0, 20, 30, corner)],
            crs=system, design=[1, 0],
        )
        assert layer.estimate_utm_crs() == system
        return run_node(layer.to_crs(given_in), **settings)

    here, there = designed(UTM, CORNER, UTM), designed(crs, ELSEWHERE[crs], crs)
    in_degrees = designed(crs, ELSEWHERE[crs], "EPSG:4326")
    assert len(here) == 3 and here["design_floor_area"].notna().sum() == 2
    x, y = (theirs - ours for theirs, ours in zip(ELSEWHERE[crs], CORNER))
    for ours, theirs in zip(here.geometry, there.geometry):
        assert _apart(affinity.translate(ours, x, y), theirs) < 1e-5
    if sizes == "meters":  # percent runs along the layer's own axes, and degrees have others
        # An edge of 40 m that is straight in degrees lies 0.03 mm off the one
        # straight in meters, so where a cut meets a wall its corner moves by
        # a thousandth of a millimeter: 0.0001 square meters along the block.
        for ours, theirs in zip(here.geometry, in_degrees.to_crs(crs).geometry):
            assert _apart(affinity.translate(ours, x, y), theirs) < 5e-4
    for column in ("min_height", "height", *DESIGN):
        assert there[column].tolist() == pytest.approx(here[column].tolist(), rel=1e-8, nan_ok=True), column
        assert in_degrees[column].tolist() == pytest.approx(here[column].tolist(), rel=1e-3, nan_ok=True), column


def test_a_layer_in_feet_gets_blocks_of_the_same_meters(package_modules):
    """A layer in US survey feet, as a state's own system has them: sizes in
    meters give the same shapes, heights and floor area as in the zone's
    meters. In percent they follow the axes of the layer, which lie turned
    against the zone's, each block still on the one below it."""
    zone, feet, corner = "EPSG:32618", "EPSG:2263", ELSEWHERE["EPSG:32618"]
    house = _layer([_ring(_house(0, 0, 40, 30, corner), _house(12, 9, 14, 11, corner))], crs=zone)
    settings = {"heights": [24, 40], "widths": [40, 34], "depths": [27, 24], "sizes": "meters"}
    ours, theirs = run_node(house, **settings), run_node(house.to_crs(feet), **settings)
    assert theirs.crs == feet and theirs.crs.axis_info[0].unit_name == "US survey foot"
    for block, in_feet in zip(ours.geometry, theirs.to_crs(zone).geometry):
        assert _apart(block, in_feet) < 5e-4
    assert theirs["height"].tolist() == [24, 64]
    assert theirs["design_floor_area"].tolist() == pytest.approx(ours["design_floor_area"].tolist(), rel=1e-6)

    low, high = run_node(house.to_crs(feet), heights=[24, 40], widths=[90, 50], depths=[90, 50]).geometry
    assert low.area > high.area > 0 and high.difference(low).area < 1e-6
    assert [_map_problem(block, feet) for block in (*theirs.geometry, low, high)] == [None] * 4


# ---------------------------------------------------------------------------
# The layer it gives back
# ---------------------------------------------------------------------------

def _city():
    """A house, a building of two parts on the ground and one above them, a
    second house and a hall, the building and the hall marked."""
    city = _layer(
        [_house(0, 0, 10, 10), _house(20, 0, 20, 10), _house(20, 10, 10, 20), _house(22, 2, 10, 10),
         _house(60, 0, 10, 10), _house(80, 0, 30, 20)],
        building_id=[10, 11, 11, 11, 12, 13],
        part=["a", "b", "c", "d", "e", "f"],
        height=[12, 8, 8, 40, 25, 30],
        min_height=[math.nan, math.nan, 0, 8, math.nan, math.nan],
        design=[None, 1, 1, 1, None, True],
    )
    city.__dict__["metadata"] = {"name": "buildings", "layerType": "buildings"}
    return city


def test_two_marked_outlines_each_get_the_blocks_and_every_other_row_stays(stack):
    """Each marked building's rows go, those above the ground too, and its
    blocks stand in the place of its first row on the ground, with that row's
    other columns. The other rows, their order, the coordinate system and what
    the layer is drawn as stay."""
    import shapely
    from pandas.testing import assert_frame_equal

    city = _city()
    before = city.copy()
    out = stack(city, [15, 30], [100, 50], [100, 50])

    assert out["building_id"].tolist() == [10, 11, 11, 12, 13, 13]
    assert out["part"].tolist() == ["a", "b", "b", "e", "f", "f"]
    assert out["design_block"].fillna(0).tolist() == [0, 1, 2, 0, 1, 2]
    assert out["height"].tolist() == [12, 15, 45, 25, 15, 45]
    assert out["min_height"].fillna(-1).tolist() == [-1, 0, 15, -1, 0, 15]
    ground = shapely.union_all(city.geometry.iloc[[1, 2]])
    assert _apart(out.geometry.iloc[1], ground) < 1e-9
    # Its box is 20 by 30 m, and the second block the middle 10 by 15 of it.
    assert _apart(out.geometry.iloc[2], ground.intersection(_house(25, 7.5, 10, 15))) < 1e-6

    others = out[out["design_block"].isna()]
    assert others[DESIGN].isna().all(axis=None)
    assert_frame_equal(
        others.drop(columns=DESIGN).reset_index(drop=True), city.iloc[[0, 4]].reset_index(drop=True), check_dtype=False,
    )
    assert (type(out), out.crs, list(out.index)) == (type(city), city.crs, list(range(6)))
    assert list(out.columns) == [*city.columns, *DESIGN]
    assert out.__dict__["metadata"] == {"name": "buildings", "layerType": "buildings"}
    # What it was given stays as it was.
    assert_frame_equal(city, before)


def test_a_block_has_no_roof_of_the_building_it_replaces(stack):
    """A map builds the roof its ``roof:`` columns say on top of a part's
    height, as in an OpenStreetMap layer: a gable on every block. The original's
    blocks are flat. Every other roof stays, and so do the building's other
    columns."""
    city = _city()
    city["roof:shape"] = ["hipped", "gabled", "flat", None, "gabled", "dome"]
    city["roof:height"] = [3, 4, math.nan, math.nan, 2.5, 6]
    city["building:levels"] = [3, 2, 2, 10, 6, 8]
    out = stack(city, [15, 30], [100, 50], [100, 50])
    blocks = out["design_block"].notna()
    assert out.loc[blocks, ["roof:shape", "roof:height"]].isna().all(axis=None)
    assert out.loc[~blocks, "roof:shape"].tolist() == ["hipped", "gabled"]
    assert out.loc[~blocks, "roof:height"].tolist() == [3, 2.5]
    assert out["building:levels"].tolist() == [3, 2, 2, 6, 8, 8]


def test_a_part_that_starts_some_levels_up_is_not_built_on_and_lifts_no_block(stack):
    """A base said in levels alone, as many parts in OpenStreetMap say it. As
    in the original, the part does not stand on the ground. Its row is no
    block's either: a map reads levels where the base in meters is 0, and would
    raise the first block by them."""
    import shapely

    city = _city().drop(columns="min_height")
    raised, ground = 3, [1, 2]  # the part above, now the first of its building
    city = city.iloc[[0, raised, *ground, 4, 5]].reset_index(drop=True)
    city["building:min_level"] = [None, "2", None, None, None, None]
    out = stack(city, [15, 30], [100, 50], [100, 50])
    blocks = out["design_block"].notna()
    assert _apart(out.geometry.iloc[1], shapely.union_all(_city().geometry.iloc[ground])) < 1e-9
    assert out["building_id"].tolist() == [10, 11, 11, 12, 13, 13] and out["part"].tolist() == ["a", "b", "b", "e", "f", "f"]
    assert out.loc[blocks, "min_height"].tolist() == [0, 15, 0, 15]
    assert out.loc[blocks, "building:min_level"].isna().all()

    city["building:min_level"] = [None, "2", None, None, None, "1"]
    with pytest.raises(ValueError, match="building_id 13 is marked, and no area of it stands on the ground"):
        stack(city, [15])


def test_a_part_left_without_the_mark_stays(stack):
    city = _city()
    city["design"] = [0, 1, 1, 0, 0, 0]
    out = stack(city, [8])
    assert out["part"].tolist() == ["a", "b", "d", "e", "f"]


def test_a_second_design_elsewhere_is_a_second_node_with_a_mark_of_its_own(stack):
    city = _city().assign(design=[0, 0, 0, 0, 0, 1], corner=[1, 0, 0, 0, 0, 0]).rename_geometry("shape")
    first = stack(city, [60, 40])
    out = stack(first, [12, 6, 3], [100, 80, 60], mark_column="corner")
    assert out.geometry.name == "shape"
    assert out["building_id"].tolist() == [10, 10, 10, 11, 11, 11, 12, 13, 13]
    designs = out.dropna(subset=["design_block"]).drop_duplicates("building_id").set_index("building_id")
    assert designs["design_height"].to_dict() == {10: 21, 13: 100}


def test_the_columns_may_have_other_names_and_the_heights_none(stack):
    lots = _layer([_house(0, 0, 40, 30), _house(50, 0, 10, 10)]).drop(columns=["building_id", "design", "height"])
    lots = lots.assign(lot=["b7", "b8"], site=["yes", ""]).set_index("lot", drop=False).rename_axis("key")
    out = stack(lots, [30, 10], mark_column="site", id_column="lot", height_column="top", base_column="bottom")
    assert out["lot"].tolist() == list(out.index) == ["b7", "b7", "b8"] and out.index.name == "key"
    assert out["top"].tolist()[:2] == [30, 40] and out["bottom"].tolist()[:2] == [0, 30]
    assert out[["top", "bottom"]].iloc[2].isna().all()


@pytest.mark.parametrize(("value", "marks"), [
    (1, True), (True, True), (2.5, True), ("1", True), ("Yes", True), ("site", True),
    (0, False), (0.0, False), (False, False), (None, False), (math.nan, False),
    ("", False), (" ", False), ("0", False), ("No", False), ("FALSE", False), ("off", False),
])
def test_a_cell_marks_its_row_when_it_says_so(stack, value, marks):
    import pandas as pd

    lots = _layer([_house(0, 0, 10, 10), _house(20, 0, 10, 10)])
    lots["design"] = pd.Series([value, 1], dtype=object)
    out = stack(lots, [30])
    assert out["height"].tolist() == [30 if marks else 20, 30]


def test_a_run_tells_of_ten_designs_and_counts_the_others(stack, capsys):
    stack(_layer([_house(20 * k, 0, 10, 10) for k in range(12)]), [10])
    told = capsys.readouterr().out.splitlines()
    assert len(told) == 11 and told[-1] == "And 2 more designs."


# ---------------------------------------------------------------------------
# Shapes a map draws
# ---------------------------------------------------------------------------

def _arm_that_starts_a_little_past(gap):
    """An L whose arm is wider than the edge of a block half as wide as it by *gap* meters."""
    from shapely.geometry import Polygon

    x, y = CORNER
    corners = [(0, 0), (40, 0), (40, 10), (10 + gap, 10), (10 + gap, 30), (0, 30)]
    return Polygon([(x + across, y + along) for across, along in corners])


def test_a_strip_a_map_would_fold_is_left_out_of_a_block(stack):
    """A map rounds each corner to a centimeter, and draws nothing of a layer
    that then holds a shape that crosses itself. A block whose edge runs 3 mm
    beside a wall leaves such a strip, 20 m long: cut there, the shape would
    empty the map, and the block comes without the strip."""
    outline = _arm_that_starts_a_little_past(0.003)
    cut = outline.intersection(_house(10, 0, 20, 30))
    assert cut.is_valid and _map_problem(cut, UTM) is not None

    out = stack(_layer([outline]), [10, 20], [100, 50])
    assert [_map_problem(block, UTM) for block in out.geometry] == [None, None]
    assert _apart(out.geometry.iloc[1], _house(10, 0, 20, 10)) < 1e-6
    assert out.geometry.iloc[0].equals_exact(outline)


@pytest.mark.parametrize("crs", SYSTEMS)
@pytest.mark.parametrize("sizes", ["percent", "meters"])
def test_every_block_is_a_shape_a_map_draws(stack, crs, sizes):
    """Turned outlines, a courtyard, an arm that starts just where a block
    ends, in each system a layer may come in."""
    given = _layer([
        _turned(29), _turned(45), _ring(_house(100, 0, 40, 40), _house(110, 10, 20, 20)),
        _arm_that_starts_a_little_past(0), _arm_that_starts_a_little_past(1e-9), _arm_that_starts_a_little_past(0.004),
    ]).to_crs(crs)
    widths, depths = ([100, 75, 50], [100, 90, 65]) if sizes == "percent" else ([40, 30, 20], [30, 27, 26])
    out = stack(given, [10, 10, 10], widths, depths, sizes=sizes)
    assert len(out) == 18
    assert {_map_problem(block, crs) for block in out.geometry} == {None}
    assert out.is_valid.all() and set(out.geom_type) <= {"Polygon", "MultiPolygon"}
    # Each block lies on the one below it, and on the outline.
    for outline, first in zip(given.geometry, range(0, 18, 3)):
        below = outline
        for block in out.geometry.iloc[first:first + 3]:
            assert block.difference(below).area < 1e-3 * outline.area
            below = block


def test_a_block_just_over_the_courtyard_has_nothing_to_stand_on(stack):
    """The court is 20 by 20 m, and so is the block: only their edges meet."""
    with pytest.raises(ValueError, match="Block 2 has nothing to stand on"):
        stack(_layer([_ring(_house(0, 0, 40, 40), _house(10, 10, 20, 20))]), [10, 10], [100, 50], [100, 50])


def test_an_outline_that_crosses_itself_is_put_right_first(stack):
    from shapely.geometry import Polygon

    x, y = CORNER
    bow = Polygon([(x, y), (x + 20, y + 20), (x + 20, y), (x, y + 20)])
    assert not bow.is_valid
    out = stack(_layer([bow]), [10, 10], [100, 80], [100, 80])
    # Two triangles of 100 square meters, whose tips meet in the middle: 64 of each lie within 80 percent.
    assert out.is_valid.all() and out.area.tolist() == pytest.approx([200, 128])


# ---------------------------------------------------------------------------
# What it refuses beside what the original does
# ---------------------------------------------------------------------------

def _one_house(**columns):
    return _layer([_house(0, 0, 40, 30)], **columns)


def _a_marked_line():
    from shapely.geometry import LineString

    x, y = CORNER
    return _layer([LineString([(x, y), (x + 9, y)])])


def _a_table():
    import pandas as pd

    return pd.DataFrame({"design": [1]})


#: What Stack Blocks stops at beside the original's refusals: the layer, the
#: blocks and the settings it is given, then the words that say what is wrong
#: and those that say what to do.
REFUSALS = {
    "nothing marked": (
        lambda: _city().assign(design=0), ([10],), {},
        "No outline is marked in the column design",
        "In a Map Editor above this node, set design to 1 on each outline to build on"),
    "no column of marks": (
        lambda: _city().drop(columns="design"), ([10],), {},
        "The layer has no column design, which marks the outlines to build on",
        "In a Map Editor above this node, add the property design and set it to 1 on each outline to build on, or name "
        "another column in this node's settings"),
    "no column of ids": (
        lambda: _one_house().drop(columns="building_id"), ([10],), {},
        "The layer has no column building_id, the id of each building",
        "Add it in the node above, or name another column in this node's settings. The layer's columns: design, height."),
    "a marked outline with no id": (
        lambda: _city().assign(building_id=[10, None, None, 11, 12, 13]), ([10],), {},
        "A marked outline has no building_id",
        "Give it one in the node above, or name another column in this node's settings"),
    "a marked line": (
        _a_marked_line, ([10],), {},
        "building_id 1 is marked, and no area of it stands on the ground", "draw its outline as an area"),
    "no height of its own": (
        lambda: _one_house(height=[None]), ([0, 10],), {},
        "Block 1 is to keep the outline's own height, and on the ground building_id 1 has none in the column height",
        "Give block 1 a height from 1 to 500 m"),
    "two heights of its own": (
        lambda: _city().assign(height=[12, 8, 9, 40, 25, 30]), ([0, 10],), {},
        "on the ground building_id 11 has 8 and 9 in the column height", "Give block 1 a height from 1 to 500 m"),
    "an upper block of 0 m": (
        _one_house, ([10, 0],), {},
        "Block 2 is 0 m high", "Only block 1 can take 0, which keeps the outline's own height"),
    "more widths than heights": (
        _one_house, ([10], [100, 80]), {},
        "There are 2 widths for 1 height.", "Take 1 out, or give each block a height"),
    "a depth of half a meter": (
        _one_house, ([10], [30], [0.5]), {"sizes": "meters"},
        "Block 1 is 0.5 meters deep", "Give it a depth of 1 m or more"),
    "feet": (
        _one_house, ([10],), {"sizes": "feet"},
        "Widths and depths are in percent or in meters", "and not in feet"),
    "floors of no height": (
        _one_house, ([10],), {"floor_height": 0},
        "A floor is 0 m high", "Give it a height above 0 m"),
    "a floor area and no height to change": (
        _one_house, ([0],), {"floor_area": 5000},
        "none can follow from a floor area", "Give block 1 a height, or a second block above it"),
    "a floor area too large": (
        _one_house, ([10],), {"floor_area": 500_000},
        "To hold 500,000 square meters of floor on building_id 1, block 1 would be 1,417 m high",
        "Ask for less floor area, or make the blocks wider or deeper"),
    "a floor area the podium alone passes": (
        _one_house, ([0, 10],), {"floor_area": 1000},
        "block 2 would be less than 1 m high", "Ask for more floor area, or make the blocks narrower or shallower"),
    "no layer": (
        _a_table, ([10],), {},
        "The input is no layer", "Connect a node that gives the buildings as a GeoDataFrame"),
    "no coordinate system": (
        lambda: _one_house().set_crs(None, allow_override=True), ([10],), {},
        "The layer names no coordinate system", "Set it in the node that makes the layer"),
    "several layers": (
        lambda: {"buildings": _city(), "parks": _one_house()}, ([10],), {},
        "The input holds several layers: buildings, parks",
        "in the node's code, write its chip, such as [!! input_0:buildings !!], in place of input_0"),
    "the layers of an Autark node": (
        lambda: [{"name": "table_osm_buildings", "type": "buildings", "geojson": {}}], ([10],), {},
        "The input holds several layers: table_osm_buildings", "such as [!! input_0:table_osm_buildings !!]"),
}


@pytest.mark.parametrize("what", list(REFUSALS))
def test_it_stops_with_what_is_wrong_and_what_to_do(stack, what):
    layer, blocks, settings, wrong, to_do = REFUSALS[what]
    with pytest.raises(ValueError) as refused:
        stack(layer(), *blocks, **settings)
    assert wrong in str(refused.value) and to_do in str(refused.value), str(refused.value)


# ---------------------------------------------------------------------------
# After a Map Editor, before a map
# ---------------------------------------------------------------------------

def _stored(value):
    """*value* as the next node reads it: stored as a run stores an output, and read back."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    return load_from_duckdb(save_to_duckdb(value, node_id="stack-blocks-test"))


def _evaluation() -> dict:
    return json.loads((SKILL / "evals" / "files" / "new-tower.json").read_text(encoding="utf-8"))["dataflow"]


def _evaluation_nodes() -> dict:
    return {node["id"]: node for node in _evaluation()["nodes"]}


def _is_a_map_document(document: str) -> bool:
    """Whether Curio's own check of an Autark document takes *document*, its chips written in."""
    from utk_curio.backend.app.agents.domain import document_validation
    from utk_curio.backend.app.execution.code_references import resolve_references

    resolved, _problems = resolve_references(document, [], "json", grammar="autk-grammar")
    found = document_validation.validate("curio.builtin/autk-grammar", resolved, grammar_id="autk-grammar")
    return found == {"status": document_validation.STATUS_VALID}


def _colors_the_blocks_alone(document: str, out) -> bool:
    """Whether the map of *document* colors by block and names each block of
    *out* as a category. The other buildings' cells are empty, which a map
    leaves white among categories, and reads as 0 among numbers."""
    (layer,) = json.loads(document)["map"]["layerRefs"]
    blocks = sorted(out["design_block"].dropna().unique())
    return layer["getFnv"] == "design_block" and layer["colorMapDomain"] == [f"{block:g}" for block in blocks]


def test_the_evaluations_dataflow_runs_from_its_street_to_its_tower(package_modules):
    """The dataflow the skill is evaluated on is a design as people make one:
    a layer, a Map Editor that clears a site and marks an outline there, Stack
    Blocks as its package ships it, and a map. Each node's output is stored and
    read back as in a run."""
    from utk_curio.sandbox.util.feature_edits import edit_features

    nodes = _evaluation_nodes()
    tower = nodes["tower"]
    assert tower["type"] == f"{PACKAGE_ID}/stack-blocks" and tower["content"] == _source()
    widgets = tower["metadata"]["widgets"]
    assert [{key: held for key, held in widget.items() if key != "value"} for widget in widgets] == _template()["widgets"]

    street = _stored(_run(nodes["street"]["content"]))
    site = _stored(_run(nodes["site"]["content"], street, curio_edit_features=edit_features))
    assert site["building_id"].tolist() == [1, 2, 4, 5] and site["design"].tolist() == [0, 0, 0, 1]
    out = _stored(_run(_resolved(tower["content"], widgets), site))

    assert out["building_id"].tolist() == [1, 2, 4, 5, 5]
    assert out["name"].tolist() == ["Corner house", "Bakery", "Row house", "New tower", "New tower"]
    assert out["min_height"].tolist()[3:] == [0, 60] and out["height"].tolist() == [12, 9, 12, 60, 100]
    # 36 by 30 m, then 21.6 by 18 m in its middle.
    assert _apart(out.geometry.iloc[3], _house(4, 27, 36, 30)) < 1e-6
    assert _apart(out.geometry.iloc[4], _house(11.2, 33, 21.6, 18)) < 1e-6
    assert out["design_floor_area"].iloc[3] == pytest.approx((1080 * 60 + 388.8 * 40) / 3.4)
    assert out.crs == street.crs and out.__dict__["metadata"]["layerType"] == "buildings"
    # A Map Editor draws on a map it feeds and is linked to, and on no other.
    of_the_editor = [(edge["target"], edge.get("type")) for edge in _evaluation()["edges"] if edge["source"] == "site"]
    assert {("site-map", None), ("site-map", "Interaction")} <= set(of_the_editor)
    assert _is_a_map_document(nodes["site-map"]["content"])
    street_map = nodes["street-map"]["content"]
    assert _is_a_map_document(street_map) and _colors_the_blocks_alone(street_map, out)


def test_the_skills_examples_hold(package_modules):
    """What the skill has an agent write: a Map Editor's call its reader takes,
    which marks what the skill says it does, a map's document Curio's check
    takes, and a table of one row for each design."""
    from utk_curio.backend.app.agents.domain import map_edits
    from utk_curio.sandbox.util.feature_edits import edit_features

    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    edits, table = re.findall(r"^```python\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    (document,) = re.findall(r"^```json\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    assert _is_a_map_document(document)

    assert "problem" not in map_edits.read(edits), map_edits.read(edits)
    street = _run(_evaluation_nodes()["street"]["content"])
    site = _run(edits, street, curio_edit_features=edit_features)
    assert site.set_index("building_id")["design"].to_dict() == {1: 0, 2: 1, 4: 0, 5: 1}
    out = run_node(site, heights=[15, 60], widths=[100, 50], depths=[100, 50])
    assert _colors_the_blocks_alone(document, out)
    designs = _run(table, out)
    assert list(designs.columns) == ["building_id", "design_height", "design_floor_area"]
    assert designs["building_id"].tolist() == [2, 5] and designs["design_height"].tolist() == [75, 75]


def test_one_house_of_a_row_that_shares_an_id_is_built_on_alone(stack):
    """Buildings that touch share one ``building_id`` in an OpenStreetMap layer
    from an Autark node. The skill's edit marks one of them by its ``osm_id``
    too, in a layer with no column of marks yet, and its neighbor stays."""
    from utk_curio.sandbox.util.feature_edits import edit_features

    (edit,) = re.findall(r'`(\{"op": "set", "where": .*?\})`', (SKILL / "SKILL.md").read_text(encoding="utf-8"))
    row = _layer([_house(0, 0, 10, 12), _house(10, 0, 10, 12)], building_id=7, osm_id=[71, 72]).drop(columns="design")
    out = stack(edit_features(row, [json.loads(edit)], key="building_id"), [15, 30], [100, 50], [100, 50])
    assert out["building_id"].tolist() == [7, 7, 7] and out["osm_id"].tolist() == [71, 72, 72]
    assert out["height"].tolist() == [20, 15, 45]
    assert out.geometry.iloc[0].equals(row.geometry.iloc[0]) and out.geometry.iloc[1].equals(row.geometry.iloc[1])


def test_the_skill_names_each_widget_and_column_as_they_are():
    """Each widget's name, type and default, and each column a block gains."""
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    for widget in _template()["widgets"]:
        (row,) = [line for line in text.splitlines() if line.startswith("| `") and f"`{widget['name']}`" in line.split("|")[1]]
        _, _names, kind, defaults, _ = row.split("|", 4)
        assert kind.strip() == widget["type"], row
        assert str(widget["default"]) in defaults, row
    assert all(f"`{column}`" in text for column in ("min_height", "height", *DESIGN))
