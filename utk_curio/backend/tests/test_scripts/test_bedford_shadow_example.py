"""The Crown Heights shadow example on the CPU.

``docs/examples/dataflows/crown-heights-1550-bedford-shadow.json`` is written
by ``scripts/build_example_bedford_shadow.py``. It has two scenarios, without
and with the building proposed at 1550 Bedford Avenue. Its maps show one of
2027's equinoxes and solstices, and its year's plot and table every day of
2027. A day counts from 1.5 hours after its sunrise to 1.5 hours before its
sunset (suntime), in New York time, in 10-minute steps with astral's sun at
the middle of each, and only open ground counts.

Here the example's own Python nodes run on the shipped data as the sandbox
runs them (``call_as_node``, Curio's reference resolution, the modules of
their packages staged, the Map Editor's ``curio_edit_features``). Its six
Measure Shade nodes run on a browser's graphics card alone, so what they
measure is worked out here by exact rays, with shapely: a place on the ground
is in shade while the way from it to the sun, drawn on the ground, crosses a
footprint before it has risen over that building's roof. The minutes this
gives on Block 1259 for each of the four days, and its table of the months,
are the ones ``_support/crown_heights.py`` holds, which the dashboard e2e
holds the graphics card to.

The example's node code imports suntime and astral when it runs, so this
module imports neither.
"""
from __future__ import annotations

import contextlib
import datetime
import importlib.util
import json
import re
import tempfile
import textwrap
import uuid
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from utk_curio.backend.tests._support.crown_heights import (
    DURATIONS,
    FOUR_DAYS,
    MONTH_HEADER,
    MONTHS,
    OPEN_GROUND_M2,
    minutes,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT = REPO_ROOT / "scripts" / "build_example_bedford_shadow.py"
EXAMPLE = REPO_ROOT / "docs" / "examples" / "dataflows" / "crown-heights-1550-bedford-shadow.json"
DATA = REPO_ROOT / "datasets"
PACKAGES = REPO_ROOT / "packages"
#: The module each package of the example gives its nodes' code to import.
MODULES = {"curio.shade": "sun_steps", "curio.rasterization": "scout_rasters"}
#: Each scenario's prefix of its nodes' keys, and the node its buildings come from.
PREFIX = {"without": "base-", "with": ""}
BUILDINGS = {"without": "buildings", "with": "add-building"}
#: Sunrise and sunset at the site (40.6696 N, 73.9558 W) by NOAA's solar
#: equations, to the second, independent of suntime and astral.
NOAA = {
    "Spring equinox": ("2027-03-20T07:01:10-04:00", "2027-03-20T19:06:47-04:00"),
    "Summer solstice": ("2027-06-21T05:24:25-04:00", "2027-06-21T20:29:52-04:00"),
    "Fall equinox": ("2027-09-23T06:42:55-04:00", "2027-09-23T18:53:25-04:00"),
    "Winter solstice": ("2027-12-21T07:15:54-05:00", "2027-12-21T16:31:23-05:00"),
}
NUMBER = re.compile(r"-?\d+\.\d+")


@lru_cache(maxsize=None)
def _spec() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]


def _id(key: str) -> str:
    """The node id the builder gives *key*."""
    namespace = uuid.uuid5(uuid.NAMESPACE_URL, f"https://curio.dev/examples/{_spec()['name']}")
    return str(uuid.uuid5(namespace, key))


def _node(key: str) -> dict:
    matches = [n for n in _spec()["nodes"] if n["id"] == _id(key)]
    assert matches, f"the example has no node {key!r}"
    return matches[0]


def _feeds(key: str) -> list[str]:
    """The nodes whose outputs node *key*'s circles take, from the top one."""
    circles = {e["targetHandle"]: e["source"] for e in _spec()["edges"]
               if e["target"] == _id(key) and e.get("type") != "Interaction"}
    return [circles[handle] for handle in sorted(circles, key=lambda handle: int(handle.partition("_")[2] or 0))]


def _load_data(dataset_id, bounds=None, part=None):
    import geopandas as gpd

    path = DATA / f"{dataset_id}@1" / "data" / part
    return gpd.read_parquet(path) if path.suffix == ".parquet" else gpd.read_file(path)


@contextlib.contextmanager
def _modules_of(node_type: str):
    """While open, the module the package of *node_type* gives its nodes'
    code imports by name, staged as the sandbox stages it for a run."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    package = node_type.partition("/")[0]
    if package not in MODULES:
        yield
        return
    with tempfile.TemporaryDirectory() as run:
        sources = {"root": str(PACKAGES / f"{package}@1" / "sources"), "names": [MODULES[package]]}
        staged = stage_package_modules(sources, run)
        with importable(str(Path(run) / staged["root"]), staged["names"]):
            yield


def _run(key: str, *inputs, day: str | None = None, folder: Path | None = None):
    """Node *key*'s code, run on *inputs* as the sandbox runs it, writing
    what it writes in *folder*."""
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    node = _node(key)
    widgets = [dict(w) for w in node["metadata"].get("widgets", [])]
    for widget in widgets:
        if day is not None and widget["name"] == "day":
            widget["value"] = day
    slots = list(range(len(inputs)))
    code = resolve_code_references(node["content"], widgets, "python", slots)
    namespace = {"curio_load_data": _load_data, "curio_edit_features": edit_features, "curio_layer": curio_layer}
    if folder is not None:
        namespace["curio_output_file"] = lambda name: str(folder / name)
    value = None if not inputs else inputs[0] if len(inputs) == 1 else list(inputs)
    with _modules_of(node["type"]):
        return call_as_node(textwrap.indent(code, "    "), namespace, value, slots)


@lru_cache(maxsize=None)
def _inputs():
    """The fixed context: the buildings, the block and the edited buildings."""
    buildings = _run("buildings")
    return buildings, _run("block"), _run("add-building", buildings)


@lru_cache(maxsize=None)
def _year():
    return _run("year-steps", _inputs()[1])


@lru_cache(maxsize=None)
def _steps(day: str):
    return _run("steps", _inputs()[1], day=day)


# ---------------------------------------------------------------------------
# The shade on the block's open ground, by exact rays
# ---------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _zone():
    """The block's UTM zone, whose unit is the meter, and how many degrees
    its north is turned from true north there."""
    from pyproj import Proj

    _buildings, block, _edited = _inputs()
    utm, middle = block.estimate_utm_crs(), block.union_all().centroid
    return utm, Proj(utm).get_factors(middle.x, middle.y).meridian_convergence


@lru_cache(maxsize=None)
def _open_ground(cell: int):
    """The middles of the square cells of *cell* meters, from the south-west
    corner of the block's box, that lie in its outline and under no roof."""
    import shapely

    buildings, block, _edited = _inputs()
    utm, _turned = _zone()
    outline = block.to_crs(utm).union_all()
    west, south, east, north = outline.bounds
    x, y = (axis.ravel() for axis in np.meshgrid(np.arange(west + cell / 2, east, cell), np.arange(south + cell / 2, north, cell)))
    inside = shapely.contains_xy(outline, x, y)
    places = np.stack([x[inside], y[inside]], axis=1)
    roofs = shapely.STRtree(buildings.to_crs(utm).geometry.values)
    return np.delete(places, np.unique(roofs.query(shapely.points(places), predicate="within")[0]), axis=0)


@lru_cache(maxsize=None)
def _standing():
    """What stands in the way of the sun: the existing buildings and the
    proposed one, each as :func:`_in_shade` reads them. The lowest roofs come
    first, in classes, so the way to the sun is followed no farther than the
    shadows of a class are long."""
    import shapely

    _buildings, _block, edited = _inputs()
    roofs, proposed = edited.to_crs(_zone()[0]), (edited["status"] != "Existing").to_numpy()
    out = []
    for some, classes in ((roofs[~proposed].sort_values("height"), 6), (roofs[proposed], 1)):
        parts = [some.iloc[at] for at in np.array_split(np.arange(len(some)), classes)]
        out.append([(shapely.STRtree(part.geometry.values), part.geometry.values, part["height"].to_numpy(float)) for part in parts])
    return out


def _in_shade(places, roofs, sun):
    """Which *places* on the ground *roofs* keep from *sun*, a row of Sun
    Steps: the way to it crosses a footprint before it has risen over the
    roof. A way rises by the tangent of the sun's elevation."""
    import shapely

    way = np.radians(sun["azimuth"] - _zone()[1])
    toward, run = np.array([np.sin(way), np.cos(way)]), 1 / np.tan(np.radians(sun["elevation"]))
    shaded = np.zeros(len(places), bool)
    for footprints, shapes, heights in roofs:
        lit = np.flatnonzero(~shaded)
        here = places[lit]
        ways = shapely.linestrings(np.stack([here, here + heights.max() * run * toward], axis=1))
        place, roof = footprints.query(ways, predicate="intersects")
        ways = shapely.linestrings(np.stack([here[place], here[place] + (heights[roof] * run)[:, None] * toward], axis=1))
        shaded[lit[place[shapely.intersects(ways, shapes[roof])]]] = True
    return shaded


def _shade_of_a_day(day: str, places):
    """Each scenario's minutes in shade at each of *places* on *day*."""
    existing, proposed = _standing()
    without, with_building = np.zeros(len(places)), np.zeros(len(places))
    for sun in _steps(day).to_dict("records"):
        shaded = _in_shade(places, existing, sun)
        without += sun["minutes"] * shaded
        with_building += sun["minutes"] * (shaded | _in_shade(places, proposed, sun))
    return {"without": without, "with": with_building}


@lru_cache(maxsize=None)
def _added():
    """The shade the proposed building adds to the block's open ground on
    each day of the year, a row per day. At a step at which the box of its
    longest shadow does not meet the block's, it adds none."""
    _buildings, _block, edited = _inputs()
    (existing, proposed), places, year = _standing(), _open_ground(1), _year()
    utm, turned = _zone()
    tower = edited[edited["status"] != "Existing"].to_crs(utm)
    long, away = tower["height"].max() / np.tan(np.radians(year["elevation"])), np.radians(year["azimuth"] - turned + 180)
    meets = np.ones(len(year), bool)
    for axis, shift in enumerate((long * np.sin(away), long * np.cos(away))):
        low, high = tower.total_bounds[[axis, axis + 2]]
        meets &= (low + np.minimum(shift, 0) <= places[:, axis].max()) & (high + np.maximum(shift, 0) >= places[:, axis].min())
    added = np.zeros(len(year))
    for at in np.flatnonzero(meets):
        sun = year.iloc[at]
        reached = places[_in_shade(places, proposed, sun)]
        if len(reached):
            added[at] = sun["minutes"] * np.count_nonzero(~_in_shade(reached, existing, sun)) / len(places)
    assert np.count_nonzero(added) > 1000, "the proposed building shades the block at none of the year's steps"
    rows = pd.DataFrame({"day": year["day"], "month": year["month"], "shade_minutes": added})
    return rows.groupby(["day", "month"], as_index=False).sum()


def _same(built, shipped, where="dataflow"):
    """*built* is *shipped*, but for the last digits of coordinates."""
    assert type(built) is type(shipped), f"{where}: {type(built).__name__} vs {type(shipped).__name__}"
    if isinstance(built, dict):
        assert built.keys() == shipped.keys(), f"{where}: keys {sorted(built.keys() ^ shipped.keys())}"
        for key in built:
            _same(built[key], shipped[key], f"{where}.{key}")
    elif isinstance(built, list):
        assert len(built) == len(shipped), f"{where}: {len(built)} items vs {len(shipped)}"
        for i, (a, b) in enumerate(zip(built, shipped)):
            _same(a, b, f"{where}[{i}]")
    elif isinstance(built, float):
        assert built == pytest.approx(shipped, abs=1e-6), where
    elif isinstance(built, str):
        # Node code writes the proposed building's corners as numbers in text.
        assert NUMBER.split(built) == NUMBER.split(shipped), where
        for a, b in zip(NUMBER.findall(built), NUMBER.findall(shipped)):
            assert float(a) == pytest.approx(float(b), abs=1e-6), f"{where}: {a} vs {b}"
    else:
        assert built == shipped, where


def _clock(text: str, day: str) -> datetime.datetime:
    """A clock time as the example writes it ("8:46 AM EST") on *day*'s date."""
    time, noon, zone = text.split()
    hour, minute = (int(part) for part in time.split(":"))
    hour = hour % 12 + (12 if noon == "PM" else 0)
    sunrise = datetime.datetime.fromisoformat(NOAA[day][0])
    assert zone == ("EDT" if sunrise.utcoffset() == datetime.timedelta(hours=-4) else "EST"), text
    return sunrise.replace(hour=hour, minute=minute, second=0)


def _builder():
    spec = importlib.util.spec_from_file_location("_scripts_build_example_bedford_shadow", SCRIPT)
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder


def _shipped_edits() -> list:
    """The edits the shipped Map Editor node makes, read back from its code."""
    import ast

    code = _node("add-building")["content"]
    tree = ast.parse("def node():\n" + textwrap.indent(code, "    "))
    call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "curio_edit_features")
    return ast.literal_eval(call.args[1])


def test_the_builder_writes_the_shipped_example(monkeypatch):
    # The proposed building's outlines come from GEOS, whose versions keep
    # different vertices along the same edges; the next test compares their
    # shapes. Here the builder writes everything else from the shipped ones.
    builder = _builder()
    monkeypatch.setattr(builder, "massing", _shipped_edits)
    _same(builder.build(), json.loads(EXAMPLE.read_text(encoding="utf-8")))


def test_the_builder_draws_the_proposed_building_the_example_ships():
    import geopandas as gpd
    import shapely
    from shapely.geometry import shape

    built, shipped = _builder().massing(), _shipped_edits()
    assert len(built) == len(shipped) == 2
    for mine, theirs in zip(built, shipped):
        assert {k: v for k, v in mine.items() if k != "geometry"} == {k: v for k, v in theirs.items() if k != "geometry"}
        # In New York's state plane, in feet. GEOS builds differ in the last
        # digits and in where an outline starts, and an overlay of two
        # outlines that close may refuse to run, so they are compared by
        # distance: no point of either lies 0.1 ft from the other (the
        # builder rounds to 1e-7 degrees, under 0.05 ft here).
        a, b = gpd.GeoSeries([shape(mine["geometry"]), shape(theirs["geometry"])], crs=4326).to_crs(2263)
        assert a.is_valid and b.is_valid, (mine["label"], shapely.is_valid_reason(a), shapely.is_valid_reason(b))
        apart = shapely.hausdorff_distance(a, b, densify=0.01)
        assert apart < 0.1, (mine["label"], apart)


@pytest.mark.parametrize("day", list(NOAA))
def test_a_day_counts_from_an_hour_and_a_half_after_sunrise_to_an_hour_and_a_half_before_sunset(day):
    steps = _steps(day)
    sunrise, sunset = (datetime.datetime.fromisoformat(moment) for moment in NOAA[day])
    start, end = _clock(steps["counted_from"].iloc[0], day), _clock(steps["counted_to"].iloc[0], day)
    margin = datetime.timedelta(hours=1.5)
    assert abs(start - (sunrise + margin)) <= datetime.timedelta(minutes=2), (day, start)
    assert abs(end - (sunset - margin)) <= datetime.timedelta(minutes=2), (day, end)
    # Ten-minute steps, the last one shorter, cover the window and no more.
    lengths = steps["minutes"].to_numpy()
    assert (lengths > 0).all() and (lengths <= 10).all() and (lengths[:-1] == 10).all()
    assert lengths.sum() == pytest.approx((end - start).total_seconds() / 60, abs=1)
    assert (steps["elevation"] > 0).all(), "the sun is up at every step"
    assert set(steps["day"]) == {NOAA[day][0][:10]}
    # The year's node cuts the day as the day's node does, so the day's plot
    # and the year's plot and table read the same day.
    year = _year()
    of_year = year[year["day"] == NOAA[day][0][:10]].reset_index(drop=True)
    columns = [column for column in steps.columns if column not in ("period", "geometry")]
    assert {"time", "clock", "minutes", "azimuth", "elevation", "counted_from", "counted_to"} <= set(columns)
    pd.testing.assert_frame_equal(pd.DataFrame(of_year[columns]), pd.DataFrame(steps[columns]))


def test_the_year_counts_every_day_of_2027_alike():
    year = _year()
    assert len(year) == 20332
    # Every step of the year in the order of time, each day's after the one
    # before's.
    assert year["time"].is_monotonic_increasing and (year["elevation"] > 0).all(), "the sun is up at every step"
    days = year.groupby("day", sort=False)
    assert list(days.groups) == [(datetime.date(2027, 1, 1) + datetime.timedelta(days=n)).isoformat() for n in range(365)]
    # About 6 hours of 10-minute steps on the shortest days, 12 on the longest.
    assert days.size().min() == 38 and days.size().max() == 73
    for date, steps in days:
        lengths = steps["minutes"].to_numpy()
        assert (lengths > 0).all() and (lengths <= 10).all() and (lengths[:-1] == 10).all(), date
        assert steps[["counted_from", "counted_to"]].nunique().tolist() == [1, 1], date
        assert steps["month"].unique().tolist() == [int(date[5:7])], date


def test_the_ground_measured_reaches_under_every_building_and_the_blocks_is_open():
    import shapely

    buildings, block, edited = _inputs()
    # The day's ground and the maps, over one box around everything drawn.
    area = _run("map-area", buildings)
    assert len(area) == 1
    assert shapely.covers(area.geometry.iloc[0], shapely.box(*edited.total_bounds))
    assert shapely.covers(area.geometry.iloc[0], block.union_all())
    # The block's open ground, as the shade on it is counted.
    assert len(_open_ground(1)) == OPEN_GROUND_M2
    # Degrees, which a page places on the map by itself: a visitor with no
    # account changes the day too.
    assert {frame.crs.to_epsg() for frame in (buildings, block, edited, area, _steps("Winter solstice"))} == {4326}


def test_without_the_proposed_building_no_part_of_it_stands_and_with_it_both_parts_do():
    import geopandas as gpd

    buildings, _block, edited = _inputs()
    assert set(buildings["status"]) == {"Existing"}
    # With it, everything that stood stands as it did.
    existing = edited[edited["status"] == "Existing"]
    assert existing[["building_id", "height"]].to_numpy().tolist() == buildings[["building_id", "height"]].to_numpy().tolist()
    assert existing.geometry.geom_equals(buildings.geometry, align=False).all()
    # And the two parts, on ground no building covered.
    tower = edited[edited["status"] != "Existing"]
    assert sorted(tower["height"]) == [41.1, 56.4]
    utm = _zone()[0]
    covered = gpd.overlay(tower[["geometry"]].to_crs(utm), buildings[["geometry"]].to_crs(utm)).area.sum()
    assert covered < 1 and tower.to_crs(utm).area.sum() > 1000


def test_each_scenario_measures_its_own_buildings_and_both_ask_alike():
    """Two scenarios compare only over the same places and with the sun's
    directions taken as finely, so each of the three Measure Shade nodes is
    the other scenario's but for its buildings, and takes every step's own
    sun. Each holds the package's document as it comes."""
    template = next(
        t for t in json.loads((PACKAGES / "curio.shade@1" / "manifest.json").read_text(encoding="utf-8"))["templates"]
        if t["id"] == "measure-shade"
    )
    document = (PACKAGES / "curio.shade@1" / template["source"]).read_text(encoding="utf-8")
    asked = {}
    for key in ("ground-shade", "block-shade", "year-shade"):
        pair = []
        for scenario, prefix in PREFIX.items():
            node = _node(prefix + key)
            assert (node["type"], node["content"]) == ("curio.shade/measure-shade", document)
            buildings, sun, where = _feeds(prefix + key)
            assert buildings == _id(BUILDINGS[scenario]), (key, scenario)
            pair.append(({w["name"]: w.get("value", w["default"]) for w in node["metadata"]["widgets"]}, sun, where))
        assert pair[0] == pair[1], key
        asked[key] = pair[0]
    alike = {"measures": ["shade_minutes", "shade_share"], "as_one": 0, "height_factor": 1, "id_column": "building_id"}
    assert asked == {
        "ground-shade": ({"measure_on": "cells", "spacing": 3, "by": "period", **alike}, _id("steps"), _id("map-area")),
        "block-shade": ({"measure_on": "inside", "spacing": 1, "by": "time", **alike}, _id("steps"), _id("block")),
        "year-shade": ({"measure_on": "inside", "spacing": 1, "by": "day", **alike}, _id("year-steps"), _id("block")),
    }


def test_the_place_and_its_clock_stand_in_the_loading_nodes_alone():
    """Another city changes the loaders, and the Map Editor's own building."""
    names = ("New_York", "1259", "Bedford", "data.nyc.", "40.6", "73.9", "4326", "32618", "2263")
    computing = ("sun-steps", "measure-shade", "python-computation", "raster-calculator")
    said = {
        node["title"]: [name for name in names if name in node["content"]]
        for node in _spec()["nodes"] if node["type"].partition("/")[2] in computing
    }
    assert len(said) == 9
    # The months' own comment says which block they are of, and no line of code does.
    assert {title: found for title, found in said.items() if found} == {"Compare the scenarios by month": ["1259"]}
    assert not [line for line in _node("compare")["content"].splitlines() if "1259" in line and not line.startswith("#")]


def test_two_scenarios_share_no_node_and_the_map_editor_edits_a_map_of_its_own():
    spec = _spec()
    scenarios = {s["id"]: set(s["nodes"]) for s in spec["scenarios"]}
    assert list(scenarios) == ["without", "with"]
    assert not scenarios["without"] & scenarios["with"]
    editor = _id("add-building")
    assert editor in scenarios["with"]
    linked = [e["target"] for e in spec["edges"] if e.get("type") == "Interaction" and e["source"] == editor]
    assert linked == [_id("shadow-map")] and linked[0] in scenarios["with"]


def _of_measure_shade(steps, block, column: str):
    """Rows as Measure Shade gives for one area by *column* of the sun's
    steps: the area's own columns, the steps' that have one value there, and
    what it measured."""
    rows = []
    for _value, of_it in pd.DataFrame(steps.drop(columns="geometry")).groupby(column, sort=False):
        same = {name: of_it[name].iloc[0] for name in of_it if of_it[name].nunique() == 1}
        measured = {"shade_minutes": 1 / 3, "shade_share": 1 / 3, "open_ground": OPEN_GROUND_M2, "sun_tolerance": 0}
        rows.append({**same, **block.drop(columns="geometry").iloc[0].to_dict(), "compute": measured, **measured})
    return rows


def test_what_the_pinned_tiles_read_fits_the_page_a_shared_dashboard_carries():
    """A shared dashboard carries the saved outputs its tiles read in its
    page, up to ``DEFAULT_PAYLOAD_LIMIT_BYTES``; past it the page is refused
    and a visitor sees no tile. On the summer solstice, the day of the most
    steps, what the pinned tiles read stays under half of it: the maps' three
    rasters among it, each a number for every cell and measure whatever the
    day, and the page's copy of a Python node's no larger than its cells."""
    from utk_curio.backend.app.projects.dashboard_payload import DEFAULT_PAYLOAD_LIMIT_BYTES

    buildings, block, edited = _inputs()
    steps, area = _steps("Summer solstice"), _run("map-area", buildings)
    days = _of_measure_shade(_year(), block, "day")
    assert len(days) == 365
    west, south, east, north = area.to_crs(_zone()[0]).total_bounds
    # 32-bit numbers in base64, as an envelope and the page hold them.
    band = np.ceil((east - west) / 3) * np.ceil((north - south) / 3) * 4 * 4 / 3
    sizes = {
        key: len(frame.to_json().encode("utf-8")) for key, frame in {
            "buildings": buildings, "add-building": edited, "block": block, "streets": _run("streets"),
            "map-area": area, "steps": steps, "compare": _run("compare", pd.DataFrame(days), pd.DataFrame(days)),
        }.items()
    }
    for prefix in PREFIX.values():
        sizes[prefix + "ground-shade"] = 2 * band
        sizes[prefix + "block-shade"] = len(json.dumps(_of_measure_shade(steps, block, "time"), default=float))
        sizes[prefix + "year-shade"] = len(json.dumps(days, default=float))
    sizes["added-shown"] = band
    pinned = {node["id"] for node in _spec()["nodes"] if node.get("dashboardPinned")}
    read = {e["source"] for e in _spec()["edges"] if e["target"] in pinned and e.get("type") != "Interaction"}
    assert read <= {_id(key) for key in sizes}, "a pinned tile reads an output this test does not weigh"
    assert sum(sizes.values()) < DEFAULT_PAYLOAD_LIMIT_BYTES / 2, sizes


# ---------------------------------------------------------------------------
# The numbers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("row", FOUR_DAYS, ids=["spring", "summer", "fall", "winter"])
def test_exact_rays_give_the_four_days_their_rows(row):
    day = row["Day"]
    assert row["Date"] == NOAA[day][0][:10]
    # The day's window, as its plot shows it, and the time it counts.
    steps = _steps(day)
    assert (steps["counted_from"].iloc[0], steps["counted_to"].iloc[0]) == (row["From"], row["To"])
    assert round(steps["minutes"].sum()) == minutes(row["Time counted"])
    shade = _shade_of_a_day(day, _open_ground(1))
    assert (shade["with"] >= shade["without"]).all(), "the proposed building only adds shade"
    got = {"Without the proposed building": shade["without"].mean(),
           "With the proposed building": shade["with"].mean(),
           "Added": (shade["with"] - shade["without"]).mean()}
    for header in DURATIONS:
        assert got[header] == pytest.approx(row[header], abs=0.05), header


def test_exact_rays_give_the_months_the_dashboard_pins():
    added = _added()
    assert len(added) == 365 and (added["shade_minutes"] >= 0).all(), "the proposed building only adds shade"
    # The table reads the difference of its two inputs alone.
    table = _run("compare", added.assign(shade_minutes=0.0), added)
    assert list(table.columns) == ["Month", MONTH_HEADER]
    assert table.to_dict("records") == [{k: row[k] for k in ("Month", MONTH_HEADER)} for row in MONTHS]
    # The figures before the table rounds them, which the e2e holds the
    # graphics card's to.
    for row, (_month, month) in zip(MONTHS, added.groupby("month")["shade_minutes"], strict=True):
        assert month.mean() == pytest.approx(row["average"], abs=0.01), row["Month"]
        assert float(np.std(month)) == pytest.approx(row["sd"], abs=0.01), row["Month"]
    # And they are the days': the winter solstice's is the four days' row.
    [winter] = [row for row in FOUR_DAYS if row["Added"]]
    assert added.set_index("day")["shade_minutes"][winter["Date"]] == pytest.approx(winter["Added"], abs=0.05)


def _raster(path: Path, minutes_in_shade, of: float):
    """A raster as Measure Shade gives one: the minutes in shade of each
    cell and the share they are *of* the day, NaN where the ground is not
    open."""
    import rasterio
    from rasterio.transform import from_origin

    cells = np.asarray(minutes_in_shade, dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", count=2, dtype="float32", height=cells.shape[0], width=cells.shape[1],
                       crs=_zone()[0], transform=from_origin(586000, 4503000, 3, 3), nodata=float("nan")) as raster:
        raster.write(np.stack([cells, cells / of]))
        for band, name in enumerate(("shade_minutes", "shade_share"), 1):
            raster.set_band_description(band, name)
    return rasterio.open(path)


def test_the_map_of_the_shade_added_takes_one_scenario_from_the_other_and_tops_its_scale(tmp_path):
    # Ten cells the building shades for 10 to 100 minutes more, one it does
    # not, and one it stands on, which is no ground with it.
    without = [[0, 30, 50, 0, 20, 40], [60, 80, 10, 0, 0, 25]]
    more = [[10, 20, 30, 40, 50, 60], [70, 80, 90, 100, 0, np.nan]]
    rasters = _raster(tmp_path / "without.tif", without, 375), _raster(tmp_path / "with.tif", np.add(without, more), 375)
    added = _run("added", *rasters, folder=tmp_path)
    assert added.descriptions == ("shade_minutes", "shade_share")
    np.testing.assert_allclose(added.read(1), more)
    np.testing.assert_allclose(added.read(2), np.divide(more, 375), atol=1e-6)
    shown = _run("added-shown", added, folder=tmp_path)
    # Nine cells in ten of those it shades are at 91 minutes or less. A cell
    # it does not shade stays at 0, which holds the low end of the legend.
    assert shown.count == 1 and (shown.crs, shown.transform) == (added.crs, added.transform)
    np.testing.assert_array_equal(shown.read(1), np.minimum(more, 91).astype("float32"))
    # Two days leave two files, so a kept day's map is never another's.
    other = _run("added-shown", _run("added", rasters[1], rasters[0], folder=tmp_path), folder=tmp_path)
    assert other.name != shown.name and np.nanmax(other.read(1)) == 0


def test_the_maps_cells_on_the_block_gain_what_the_block_does(tmp_path):
    """The day's map and the day's plot tell one story: by exact rays, the
    3 m cells of the winter solstice's rasters gain on the block, through the
    node that subtracts them, what the block's 1 m cells do, but for how
    coarse they are."""
    [winter] = [row for row in FOUR_DAYS if row["Added"]]
    shade = _shade_of_a_day(winter["Day"], _open_ground(3))
    rasters = [_raster(tmp_path / f"{scenario}.tif", [shade[scenario]], 375) for scenario in PREFIX]
    added = _run("added", *rasters, folder=tmp_path).read(1)
    assert added.size > 500 and (added >= 0).all(), "the proposed building only adds shade"
    assert added.mean() == pytest.approx(winter["Added"], abs=0.5)
