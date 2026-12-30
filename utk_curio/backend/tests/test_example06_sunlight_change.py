"""Example 06's Sunlight change node writes what Compare Scenarios wrote (the
plan answering komar41's review, step 6.3).

Until the plan's step 6.3, example 06 took each road's sunlight change with a
Compare Scenarios node in Difference over Baseline's map and Twice as tall's,
on their roads layer, the roads matched by their shapes, since they carried no
id. A Python node takes it now, over the roads that Baseline's and Twice as
tall's Measure Shade nodes hand on, and what it writes must be what Compare
wrote, column for column and value for value, so the Autark map after it draws
each road by what it lost. The minutes come in ``sun_minutes``, Measure Shade's
column, where the shader they had before wrote ``sunlight``, and beside them
stands what the sun's steps say of every road alike, such as the day, which
the node hands on as it came. Each road now also carries its
OpenStreetMap id, ``osm_id``, which Compare's inputs did not: the node hands
on Baseline's, each road's own. Its numeric tags (``lanes``, ``maxspeed`` and
the others both Autark loaders hand on as numbers) the node hands on as they
came too, each road's own, where Compare, which read them as text, would take
their differences, none on these roads, whose tags both scenarios share. The
rest of what it writes is what Compare wrote.

Each test runs the node's shipped code as the sandbox runs a node with two
input circles, on what each scenario's Measure Shade hands on: the roads the
example's own data node loads from Back Bay's extract (made as a run on the
server makes them: its document through the browser's compiler and the
sandbox's autk-db, the extract served from disk, no socket), handed on as
Measure Shade hands them on, one table named ``shade``, each road with its
minutes of sunlight in a column and in the ``compute`` values the node writes
its outputs under. Measure Shade runs only on a browser's GPU, so the minutes
are made here: whole hours from none to thirteen in Baseline, and up to three
hours fewer on three roads of every four in Twice as tall. (What it measures
there is held to exact rays by ``test_road_sun.py``.) The reference is what Compare's own function wrote on these
inputs, from main before step 6.4 of that plan removed the node
(``example06_roads_change.json``, made by ``make_compare_fixtures.py`` beside
it on 72f5d3df5), and the rule it wrote by (:func:`_compares_difference`),
which is held to that fixture too.

Imports are inside each test or helper, so a checkout without the sandbox's
pieces fails test by test.
"""
from __future__ import annotations

import copy
import json
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
EXAMPLE = REPO / "docs" / "examples" / "06-back-bay-road-sunlight.json"
LOADER = "whatif-data"
#: The Sunlight change node, which keeps the id of the Compare node it replaced.
CHANGE = "whatif-compare-difference"
PYTHON_TYPE = "curio.builtin/python-computation"
ROADS = "table_osm_roads"
#: The column each road's OpenStreetMap id comes in, as an Autark node hands it on.
OSM_ID = "osm_id"
#: The layers the data node loads, in its order, the point with the place's
#: clock the last (``test_autk_server_data_load.py`` pins them).
LAYERS = ["table_osm_surface", "table_osm_parks", "table_osm_water", ROADS, "table_osm_buildings", "place"]
ROAD_COUNT = 736
#: The roads' numeric OpenStreetMap tags, in the layer's order: numbers, as
#: both Autark loaders hand them on, which the node keeps as they came.
ROAD_TAGS = ["lanes", "maxspeed", "width", "maxheight", "layer", "lanes:backward", "lanes:forward", "maxlength"]
#: The table Measure Shade hands on, its column of the minutes, and what the
#: sun's steps say of every road alike, which it gives each: the numbers among
#: those are no road's to subtract.
SHADE, MINUTES = "shade", "sun_minutes"
TOLD = {"day": "2027-06-21", "month": 6, "period": "June solstice", "minutes": 15,
        "counted_from": "7:00 AM EDT", "counted_to": "8:00 PM EDT"}
TOLERANCE = {"sun_tolerance": 2}
TOLD_NUMBERS = ["month", "minutes", "sun_tolerance"]
#: The two inputs, by the scenario each comes from, as Compare's code named them.
SCENARIOS = [("s-baseline", "Baseline"), ("s-twice", "Twice as tall")]
#: The scale the map after the node draws the change on, in minutes.
CHANGE_RANGE = (-360, 360)
#: What Compare Scenarios' Difference wrote on these tests' inputs.
COMPARE_FIXTURE = (REPO / "utk_curio" / "backend" / "tests" / "test_packages" / "fixtures" / "compare_scenarios"
                   / "example06_roads_change.json")


def _dataflow() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]


def _compare_fixture() -> dict:
    return json.loads(COMPARE_FIXTURE.read_text(encoding="utf-8"))["change"]


@pytest.fixture(scope="module")
def back_bay_layers(tmp_path_factory):
    """The layers example 06's data node hands on, made as a run on the server
    makes them (``layers_on_the_server``). Made once for the module."""
    from utk_curio.backend.tests._support.road_sun import layers_on_the_server

    layers = layers_on_the_server(EXAMPLE.name, LOADER, tmp_path_factory.mktemp("back-bay"))
    assert [layer["name"] for layer in layers] == LAYERS
    (roads,) = [layer for layer in layers if layer["name"] == ROADS]
    assert len(roads["geojson"]["features"]) == ROAD_COUNT
    return layers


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


def _road_ids(layers: list) -> list:
    """Each road's OpenStreetMap id, in the roads layer's order, as the data
    node hands it on: the ``osm_id`` of every road, which is the id autk-db
    gives the road's feature."""
    (roads,) = [layer for layer in layers if layer["name"] == ROADS]
    features = roads["geojson"]["features"]
    assert all(feature["properties"].get(OSM_ID) == feature["id"] for feature in features), (
        "a road does not carry its OpenStreetMap id as osm_id"
    )
    return [feature["id"] for feature in features]


def _minutes(scenario: str, road: int) -> int:
    """The minutes of sunlight road *road* gets in *scenario*, in whole hours: none to thirteen hours in Baseline,
    and in Twice as tall up to three hours fewer on three roads of every
    four, never below none."""
    baseline = 60 * (road % 14)
    return baseline if scenario == "s-baseline" else max(0, baseline - 60 * (road % 4))


def _handed_on(layers: list, scenario: str, order: list | None = None, unmeasured: tuple = ()) -> dict:
    """What *scenario*'s Measure Shade hands on: one table named ``shade``, of
    the roads' layer type, with what the sun's steps say of every road, then
    the road's own columns, then its minutes in the sun, in its ``compute``
    values and in a column. With *order*, the roads come in that order, each
    keeping its own minutes. The roads *unmeasured* names have none, as a road
    that is a single point has no length to measure."""
    (layer,) = [layer for layer in copy.deepcopy(layers) if layer["name"] == ROADS]
    collection = layer["geojson"]
    for road, feature in enumerate(collection["features"]):
        measured = {MINUTES: None if road in unmeasured else _minutes(scenario, road), **TOLERANCE}
        feature["properties"] = {**TOLD, **feature["properties"], "compute": measured, **measured}
    if order is not None:
        collection["features"] = [collection["features"][road] for road in order]
    return {"dataType": "geodataframe", "data": collection, "layerName": SHADE, "layerType": layer["type"]}


def _stored(values: tuple) -> list:
    """Each of *values* saved as the store holds a Measure Shade's output, and its id."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return [save_to_duckdb(value, node_id=f"whatif-compute-{k}") for k, value in enumerate(values)]


def _the_nodes_change(workspace, baseline: dict, twice: dict):
    """The shipped Sunlight change node's output on what Baseline's Measure
    Shade and Twice as tall's hand on, the node run as the sandbox runs one with two
    circles, its code resolved as a run resolves it, the output as the store
    gives it back. The node is a Python node: Compare Scenarios is gone from
    the example."""
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.sandbox.app.worker import _worker_init, execute_code
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    (shipped,) = [n for n in _dataflow()["nodes"] if n["id"] == CHANGE]
    assert shipped["type"] == PYTHON_TYPE, f"the Sunlight change is a {shipped['type']} node, not a Python node"
    spec = parse_workflow_dict({"dataflow": _dataflow()})
    (node,) = [n for n in spec.nodes if n.id == CHANGE]
    code = spec.node_code(node, "python")
    assert "[!!" not in code, f"a chip was left in the code:\n{code}"
    inputs = [{"path": art_id, "dataType": "outputs"} for art_id in _stored((baseline, twice))]
    _worker_init()
    result = execute_code(
        textwrap.indent(code, "    "), str(inputs), PYTHON_TYPE, "outputs",
        save_dataset=False, media_dir=str(workspace / "media"), input_slots=[0, 1],
    )
    assert result["stderr"] == "", result["stderr"]
    assert result["output"]["dataType"] == "geodataframe", result["output"]
    return load_from_duckdb(result["output"]["path"])


def _compares_difference(baseline: dict, twice: dict, kept: list | tuple = ()):
    """What Compare Scenarios' Difference wrote for Baseline's roads and Twice
    as tall's, each road matched by its shape, as the store gives it back: the
    roads in Baseline's order, geometry first and ``change`` second, then the
    roads layer's other columns in their order. Each number column but
    ``osm_id``, and each number in a column of dicts (the ``compute`` values
    Measure Shade writes), is Twice as tall's value minus Baseline's; ``change``
    says ``changed`` where any value differs; every other value, each road's
    ``osm_id`` among them, and the shape, is Twice as tall's (``roads_change``,
    which the fixture of Compare's own output holds to it). With *kept*, those
    columns are taken as they are too, as the node takes each road's numeric
    tags and what the sun's steps say. The two tables here hold their roads in
    one order and with the same shapes, so each road's match is the road in its
    place."""
    from utk_curio.backend.tests._support.scenario_changes import roads_change
    from utk_curio.sandbox.util.stored_inputs import read_stored
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    before, after = (read_stored(load_from_duckdb(art_id)) for art_id in _stored((baseline, twice)))
    return load_from_duckdb(save_to_duckdb(roads_change(before, after, kept=kept), node_id="expected-change"))


def _as_compare_knew_it(change):
    """*change* with its minutes under the shader's name for them, and without
    what the sun's steps say of every road: what Compare's inputs held."""
    named = change.drop(columns=[*TOLD, *TOLERANCE]).rename(columns={MINUTES: "sunlight"})
    named["compute"] = [{"sunlight": cell[MINUTES]} for cell in named["compute"]]
    return named


def _road_tags(layers: list, tags: list) -> list:
    """Each road's *tags*, in the roads layer's order, as the data node hands
    them on: a number, or None for a road without the tag."""
    (roads,) = [layer for layer in layers if layer["name"] == ROADS]
    return [[feature["properties"].get(tag) for tag in tags] for feature in roads["geojson"]["features"]]


def _tags_of(change, tags: list) -> list:
    """Each row's *tags* in *change*, None where it holds none."""
    import pandas as pd

    return [[None if pd.isna(value) else value for value in row]
            for row in change[tags].itertuples(index=False, name=None)]


def test_the_change_is_what_compares_difference_wrote_on_back_bays_roads(workspace, back_bay_layers):
    """On Back Bay's roads the node writes what Compare's Difference wrote, but
    for the roads' numeric tags: the same columns in the same order, geometry
    first and ``change`` second, each of their types, every other value and
    shape, and the coordinate system the layer names. Neither carries a layer
    name or type, so the map after the node
    draws its roads as it drew Compare's. Each number is Twice as tall's
    minutes minus Baseline's, not rounded, in ``sun_minutes`` and its ``compute``
    twin alike: below zero where a road lost sunlight, zero elsewhere, and
    within the map's scale. Each road keeps its own OpenStreetMap id,
    Baseline's, in ``osm_id``, which Compare's inputs did not carry, and its
    own numeric tags, as numbers, where Compare took their differences, and so
    are the month, the minutes of a step and the tolerance, one for every road."""
    from geopandas.testing import assert_geodataframe_equal

    from utk_curio.backend.tests._support.scenario_changes import assert_frame_matches, numeric_tags

    baseline, twice = (_handed_on(back_bay_layers, scenario) for scenario, _name in SCENARIOS)
    ours = _the_nodes_change(workspace, baseline, twice)
    compares = _compares_difference(baseline, twice, kept=TOLD_NUMBERS)
    held = _compare_fixture()
    # Compare wrote no osm_id, as its inputs had none.
    assert_frame_matches(_as_compare_knew_it(compares).drop(columns=[OSM_ID]), held, what="roads_change")
    # It took each numeric tag's difference, none on these roads, whose tags
    # both scenarios share; the node keeps each road's own tag, as the data
    # node handed it on. Every other column is what Compare wrote, in its order.
    tags = numeric_tags(ours)
    assert tags == ROAD_TAGS
    assert all(((compares[tag] == 0) | compares[tag].isna()).all() for tag in tags)
    assert _tags_of(ours, tags) == _road_tags(back_bay_layers, tags)
    assert_geodataframe_equal(ours.drop(columns=tags), compares.drop(columns=tags))
    assert list(ours.columns) == list(compares.columns)
    assert list(ours.columns)[:2] == ["geometry", "change"]
    assert ours.dtypes.astype(str).tolist() == compares.dtypes.astype(str).tolist()
    assert_geodataframe_equal(ours, _compares_difference(baseline, twice, kept=[*tags, *TOLD_NUMBERS]))
    for name, value in {**TOLD, **TOLERANCE}.items():
        assert ours[name].tolist() == [value] * ROAD_COUNT, name
    assert ours.crs.to_epsg() == 3395
    assert "metadata" not in ours.__dict__ and "metadata" not in compares.__dict__
    # Each road keeps its own OpenStreetMap id, Baseline's road's, and no two
    # roads share one: the roads are still matched by their shapes, as Compare
    # matched them, so each road is on both sides.
    assert ours[OSM_ID].tolist() == _road_ids(back_bay_layers)
    assert ours[OSM_ID].is_unique
    assert "building_id" not in ours.columns
    assert len(ours) == ROAD_COUNT
    change = [_minutes("s-twice", road) - _minutes("s-baseline", road) for road in range(ROAD_COUNT)]
    assert ours[MINUTES].tolist() == change
    assert ours["compute"].tolist() == [{MINUTES: minutes, **TOLERANCE} for minutes in change]
    assert ours["change"].tolist() == ["changed" if minutes else "unchanged" for minutes in change]
    low, high = CHANGE_RANGE
    assert low <= min(change) < max(change) == 0 < high


def test_a_road_is_matched_by_its_shape_not_by_its_place(workspace, back_bay_layers):
    """Twice as tall's roads in another order, its shapes reversed and a shape
    that repeats keeping its roads' order, as two layers read from one source
    repeat it: each road is still matched to itself by its shape, as Compare
    matched it, so the change is what Compare wrote, which the order of the
    roads never moved, and what the roads in their own order give, road for
    road in Baseline's order, each with its own OpenStreetMap id and its own
    numeric tags."""
    from geopandas.testing import assert_geodataframe_equal

    from utk_curio.backend.tests._support.scenario_changes import assert_frame_matches, numeric_tags

    baseline = _handed_on(back_bay_layers, "s-baseline")
    (roads,) = [layer for layer in back_bay_layers if layer["name"] == ROADS]
    shapes = [json.dumps(feature["geometry"], sort_keys=True) for feature in roads["geojson"]["features"]]
    first: dict = {}
    for road, shape in enumerate(shapes):
        first.setdefault(shape, road)
    order = sorted(range(len(shapes)), key=lambda road: (-first[shapes[road]], road))
    assert order != list(range(len(shapes)))
    reordered = _handed_on(back_bay_layers, "s-twice", order=order)
    ours = _the_nodes_change(workspace, baseline, reordered)
    twice = _handed_on(back_bay_layers, "s-twice")
    compares = _compares_difference(baseline, twice, kept=TOLD_NUMBERS)
    # Compare wrote no osm_id, as its inputs had none, and each numeric tag's
    # difference, where the node keeps each road's own tag.
    assert_frame_matches(_as_compare_knew_it(compares).drop(columns=[OSM_ID]), _compare_fixture(), what="roads_change")
    tags = numeric_tags(ours)
    assert tags == ROAD_TAGS
    assert_geodataframe_equal(ours.drop(columns=tags), compares.drop(columns=tags))
    assert ours[OSM_ID].tolist() == _road_ids(back_bay_layers)
    assert _tags_of(ours, tags) == _road_tags(back_bay_layers, tags)
    assert_geodataframe_equal(ours, _compares_difference(baseline, twice, kept=[*tags, *TOLD_NUMBERS]))
    in_place = _the_nodes_change(workspace, baseline, twice)
    assert_geodataframe_equal(ours, in_place)


def test_a_road_that_is_one_point_has_no_minutes_and_no_change(workspace, back_bay_layers):
    """One of Back Bay's roads is a single point, with no length to measure, so
    Measure Shade gives it no minutes in either scenario. The change node hands
    it on with none, unchanged, and every other road as before."""
    (roads,) = [layer for layer in back_bay_layers if layer["name"] == ROADS]
    points = tuple(road for road, feature in enumerate(roads["geojson"]["features"]) if feature["geometry"]["type"] == "Point")
    assert len(points) == 1, points
    baseline, twice = (_handed_on(back_bay_layers, scenario, unmeasured=points) for scenario, _name in SCENARIOS)
    ours = _the_nodes_change(workspace, baseline, twice)
    assert ours[OSM_ID].tolist() == _road_ids(back_bay_layers)
    lost = [None if road in points else _minutes("s-twice", road) - _minutes("s-baseline", road) for road in range(ROAD_COUNT)]
    assert [None if minutes != minutes else minutes for minutes in ours[MINUTES]] == lost
    assert [cell[MINUTES] for cell in ours["compute"]] == lost
    assert ours["change"].tolist() == ["changed" if minutes else "unchanged" for minutes in lost]
