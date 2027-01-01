"""Examples 43 and 44, and the dataflow of their views, without a browser.

``43-view-field-lower-manhattan.json`` asks what can be seen from where, and
``44-views-a-tower-takes.json`` what a new tower takes from the windows around
it. ``dataflows/views-of-a-city.json`` measures the views that 43 learns from.
Here:

- the builder writes the three files, which begin with the same nodes;
- only the nodes that load know the place: no other node names it, its
  coordinates or its coordinate system;
- Sample Views gives the places of the dataset that ships, from the extract that
  ships, but for those on walls, which are another draw from the same walls, and
  the recorded training gives the walkthrough's numbers;
- a made-up quarter in the south of Chile, whose answers one can work out, and the
  real blocks around Praça da República in São Paulo, with no water and no tree on
  their map, go in the nodes that load, and every other Python node runs as it is.

What the Autark nodes do in a browser is ``test_frontend``'s: ``test_view_field_e2e.py``,
``test_view_field_learns_e2e.py`` and ``test_tower_views_e2e.py``.
Here a few lines stand in for each pass: windows on every wall, and what is seen
by a rule. The libraries are imported inside the tests.
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import re
import shutil
import textwrap
from pathlib import Path

import pytest

from utk_curio.backend.tests._support import torch_threads, view_field_training

REPO = Path(__file__).resolve().parents[4]
EXAMPLES = REPO / "docs" / "examples"
KEYS = ("43-view-field-lower-manhattan", "44-views-a-tower-takes", "dataflows/views-of-a-city")
FIELD, TOWER, VIEWS = FLOWS = tuple(json.loads((EXAMPLES / f"{key}.json").read_text(encoding="utf-8"))["dataflow"] for key in KEYS)
WALKTHROUGH = (EXAMPLES / f"{KEYS[0]}.md")
KEPT = REPO / "datasets" / "data.curio.lower-manhattan-views@1" / "data" / "views.parquet"
CLASSES = ["building", "tree", "water", "road", "sidewalk", "surface", "beyond", "sky"]
#: The nodes that load: the city, its views, a place, an area and a tower there.
LOADING = {"city-extract", "extract-buildings", "kept-views", "one-place", "search-area", "tower-proposal"}
#: The packages whose nodes run here, and the module each ships.
MODULES = {"curio.view-field": "view_field", "curio.openstreetmap": "openstreetmap_buildings"}


def _nodes(flow: dict) -> dict:
    return {node["id"]: node for node in flow["nodes"]}


# ---------------------------------------------------------------------------
# The files
# ---------------------------------------------------------------------------

def test_the_builder_writes_the_shipped_files():
    spec = importlib.util.spec_from_file_location("_scripts_build_example_view_field", REPO / "scripts" / "build_example_view_field.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    assert [path.relative_to(EXAMPLES).with_suffix("").as_posix() for path in builder.DATAFLOWS] == list(KEYS)
    for path, build in builder.DATAFLOWS.items():
        assert json.dumps(builder.written(path, build), indent=2, ensure_ascii=False) + "\n" == path.read_text(encoding="utf-8"), path.name


def test_the_loading_nodes_alone_know_the_place():
    """A name, a coordinate or a coordinate system of it, or a file or a dataset. The notes say what is asked, and name none."""
    names = re.compile(r"Manhattan|New.York|Peck|East River|osm\.pbf|data\.curio|EPSG:(?!4326)|32618|\b58[2-5]\d{3}\b|\b450\d{4}\b|-7[34]\.\d|40\.[67]\d")
    for key, flow in zip(KEYS, FLOWS):
        knows = {node["id"] for node in flow["nodes"] if names.search(json.dumps([node["title"], node["content"], node["metadata"]]))}
        assert knows == LOADING & set(_nodes(flow)), key


def test_the_three_begin_with_the_same_city():
    shared = [{node_id: {name: _nodes(flow)[node_id][name] for name in ("type", "title", "goal", "content", "metadata")} for node_id in ("city-extract", "extract-buildings", "city-shapes")}
              for flow in FLOWS]
    assert shared[0] == shared[1] == shared[2]


def test_a_package_node_runs_its_templates_code():
    """But for one line of Find Views, which hands it the brush."""
    for flow in FLOWS:
        for node in flow["nodes"]:
            package, _, template = node["type"].partition("/")
            if package not in ("curio.view-field", "curio.openstreetmap"):
                continue
            folder = REPO / "packages" / f"{package}@1"
            held = next(each for each in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["templates"] if each["id"] == template)
            code = node["content"].replace("    brushed=[!! selection brushed !!],\n", "")
            assert code == (folder / held["source"]).read_text(encoding="utf-8"), node["id"]
            assert [{key: value for key, value in widget.items() if key != "value"} for widget in node["metadata"]["widgets"]] == held["widgets"], node["id"]


# ---------------------------------------------------------------------------
# A node's own code, run as the sandbox runs it
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module", autouse=True)
def _a_runners_share():
    with torch_threads.at_most(8):
        yield


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """``run(dataflow, node id, *inputs, **widgets)``: what a Python node returns, with its package's modules staged as a run
    stages them. Its widgets stand as they ship unless given, and what is selected in the views it follows is *picked*. With
    *recorded*, the browser tests' one training stands in for the loop that learns."""
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    folder, staged = tmp_path_factory.mktemp("view-field-examples"), {}

    def modules(package: str, recorded: bool):
        if package not in MODULES:
            return contextlib.nullcontext()
        if (package, recorded) not in staged:
            own, place = REPO / "packages" / f"{package}@1", folder / f"{MODULES[package]}-{recorded}"
            if recorded:  # in a copy, since staging may link a file where it can
                shutil.copytree(own / "sources", folder / "recorded" / "sources")
                own = folder / "recorded"
                for path, text in view_field_training.sources().items():
                    (own / path).write_text(text, encoding="utf-8")
            kept = stage_package_modules({"root": str(own / "sources"), "names": [MODULES[package]]}, str(place))
            staged[package, recorded] = str(place / kept["root"]), kept["names"]
        return importable(*staged[package, recorded])

    def node(flow: dict, node_id: str, *inputs, picked=(), recorded=False, **values):
        held, slots = _nodes(flow)[node_id], list(range(len(inputs)))
        widgets = [{**widget, "value": values.pop(widget["name"])} if widget["name"] in values else widget for widget in held["metadata"].get("widgets", [])]
        assert not values, f"{node_id} has no widget {sorted(values)}"
        selections = [{**tag, "ids": list(picked)} for tag in held["metadata"].get("selections", [])]
        code = resolve_code_references(held["content"], widgets, "python", slots, selections)
        value = None if not inputs else inputs[0] if len(inputs) == 1 else list(inputs)
        with modules(held["type"].partition("/")[0], recorded):
            return call_as_node(textwrap.indent(code, "    "), {"curio_layer": curio_layer}, value, slots)

    return node


# ---------------------------------------------------------------------------
# What ships
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def manhattan(run):
    """The buildings of the extract that ships, as city-shapes makes them. The rest of what it reads comes from Autark's loader."""
    import geopandas as gpd
    import shapely

    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(REPO)
        pieces = run(VIEWS, "extract-buildings").to_crs("EPSG:32618")
    foot = pieces["min_height"].fillna(0)
    buildings = gpd.GeoDataFrame({"height": pieces["height"].fillna(foot + 6).to_numpy(), "min_height": foot.to_numpy()},
                                 geometry=shapely.set_precision(list(pieces.geometry), 0.01), crs=pieces.crs)
    return buildings[buildings.area >= 0.1].reset_index(drop=True)


def test_sample_views_gives_the_places_of_the_dataset(run, manhattan):
    """From the extract that ships, by the settings the dataflow has: the same looks in the open and from the street, and as many
    out of the same walls. Which spots of the walls the draw falls on turns on every corner of every outline, and another
    machine's geometry library keeps a few that this one drops. So the dataset's are held to what a look out of a wall is, and
    to this machine's draw as a whole."""
    import geopandas as gpd
    import numpy as np
    import shapely
    from scipy.stats import ks_2samp

    kept, buildings = gpd.read_parquet(KEPT), manhattan
    looks = run(VIEWS, "places-to-look-from", buildings)
    assert looks.crs == kept.crs and (looks[["view_id", "place_id"]].to_numpy() == kept[["view_id", "place_id"]].to_numpy()).all()
    on_a_wall = kept["place_id"].str.startswith("w").to_numpy(bool)
    now, before = (np.c_[shapely.get_coordinates(table.geometry, include_z=True), table[["bearing", "pitch"]]] for table in (looks, kept))
    assert on_a_wall.sum() == 10_000 and np.abs(now[~on_a_wall] - before[~on_a_wall]).max() < 1e-6

    # Each of the dataset's stands on a wall of these buildings, from its foot to its roof, and looks away from it.
    now, before = now[on_a_wall], before[on_a_wall]
    x, y, z, bearing, _pitch = before.T
    look, wall = shapely.STRtree(buildings.boundary).query(shapely.points(x, y), predicate="dwithin", distance=0.03)
    way = np.radians(bearing[look])
    ahead = shapely.points(x[look] + 0.1 * np.sin(way), y[look] + 0.1 * np.cos(way))
    foot, roof = buildings["min_height"].to_numpy()[wall] - 0.01, buildings["height"].to_numpy()[wall] + 0.01
    fits = (foot <= z[look]) & (z[look] <= roof) & ~shapely.contains(buildings.geometry.to_numpy()[wall], ahead)
    astray = np.setdiff1d(np.arange(len(x)), look[fits])
    assert len(astray) < 10, before[astray][:20]
    # The larger the wall the more: over the city, by height and by direction, both draws are spread alike.
    alike = {name: ks_2samp(now[:, i], before[:, i]).pvalue for i, name in enumerate(("x", "y", "z", "bearing", "pitch"))}
    assert min(alike.values()) > 1e-3, alike
    shares = kept[[f"share_{name}" for name in CLASSES]]
    assert np.abs(shares.sum(axis=1) - 1).max() < 1e-3 and shares.min().min() >= 0


def test_the_walkthrough_says_what_the_recorded_training_does(run, manhattan):
    """How far off a share is, over all and out of walls, how many looks were learned, and what is seen at the places it speaks
    of."""
    import geopandas as gpd
    import numpy as np

    recorded = run(FIELD, "field-training", gpd.read_parquet(KEPT), recorded=True)
    words = " ".join(WALKTHROUGH.read_text(encoding="utf-8").split())
    errors = recorded["errors"].set_index("class")
    field, nearest = (100 * errors.loc["all", name] for name in ("field", "nearest"))
    assert f"Over all classes it is {field:.1f} points." in words and f"is off by {nearest:.1f}." in words
    assert f"at {100 * errors.loc['building', 'field']:.1f} points" in words
    assert f"{74_020 - len(recorded['views']):,} looks, 20 times over" in words
    assert (errors["field"] < errors["nearest"]).all()
    # Those out of walls stand on one, so no building is given that could hold them.
    shares, out = [f"share_{name}" for name in CLASSES], recorded["views"][recorded["views"]["place_id"].str.startswith("w")]
    off = run(FIELD, "window-estimates", recorded, out.drop(columns=shares), manhattan.iloc[:0])[shares].to_numpy() - out[shares].to_numpy()
    assert f"Out of a window it is {100 * np.sqrt((off**2).mean()):.1f}" in words

    slip = run(FIELD, "one-estimate", recorded, run(FIELD, "one-place", manhattan), manhattan).iloc[0]
    assert (slip["share_sky"], slip["share_water"]) == (pytest.approx(0.55, abs=0.01), pytest.approx(0.32, abs=0.01)), "half sky and a third water"
    street = run(FIELD, "one-place", manhattan, place={"lat": 40.7050, "lon": -74.0070}, height=60, bearing=135)
    assert run(FIELD, "one-estimate", recorded, street, manhattan)["share_building"].iloc[0] == pytest.approx(0.88, abs=0.01), "about 90% of it building"


# ---------------------------------------------------------------------------
# Another city
# ---------------------------------------------------------------------------

#: Puerto Montt's zone of UTM, and the corner of a made-up quarter by the water, 900 m wide.
ZONE, WEST, SOUTH, SIDE = "EPSG:32718", 671_000.0, 5_405_000.0, 900.0


def _as_loaded(shapes, crs, name: str, kind: str, **columns) -> dict:
    """A table as an Autark node that loads hands it on."""
    import geopandas as gpd

    return {"name": f"city_{name}", "type": kind, "geojson": json.loads(gpd.GeoDataFrame(columns, geometry=list(shapes), crs=crs).to_json())}


def _quarter() -> tuple[list, object]:
    """What the two loading nodes hand on for it: OpenStreetMap's layers as an Autark node reads them, and its buildings.

    It is as rough as a real one: a name that nobody gave, a height nobody mapped, a piece on top of another, a sliver, trees
    with a height as text, a street in a tunnel, a kind of street no table knows, and a shore that crosses itself."""
    import geopandas as gpd
    import shapely

    def loaded(shapes, name, kind, **columns):
        return _as_loaded([shapely.affinity.translate(shape, WEST, SOUTH) for shape in shapes], ZONE, name, kind, **columns)

    line, box = shapely.LineString, shapely.box
    layers = [
        loaded([box(0, 0, SIDE, SIDE)], "surface", "surface"),
        loaded([shapely.Polygon([(0, 0), (260, 0), (200, 450), (260, SIDE), (0, SIDE), (120, 450)]), shapely.Polygon([(700, 700), (760, 760), (760, 700), (700, 760)])], "water", "water"),
        loaded([line([(300, 0), (300, SIDE)]), line([(300, 450), (SIDE, 450)]), line([(0, 800), (SIDE, 800)]), line([(600, 0), (600, 450)])], "roads", "roads",
               highway=["primary", "residential", "motorway", "busway"], tunnel=[None, None, "yes", "no"]),
        loaded([line([(310, 0), (310, SIDE)]), line([(300, 460), (SIDE, 460)])], "sidewalks_polylines", "polylines"),
        loaded([shapely.Point(330 + 40 * i, 480) for i in range(12)], "trees_points", "points", height=["12", None, "tall", "3"] * 3),
    ]
    corners = [(340 + 120 * (i % 5), 40 + 95 * (i // 5)) for i in range(20)]
    shapes = [box(x, y, x + 60, y + 50) for x, y in corners] + [box(345, 45, 385, 80), box(500, 600, 500.002, 640)]
    buildings = gpd.GeoDataFrame({
        "building_id": [f"way/{i}" for i in range(20)] + ["way/0", "way/21"], "osm_type": "way", "osm_id": range(22), "name": ["Mercado", *[None] * 21],
        "height": [30.0, None, *[12.0 + i for i in range(18)], 48.0, 9.0], "min_height": [None] * 20 + [30.0, 0.0], "height_from": "mapped",
    }, geometry=[shapely.affinity.translate(shape, WEST, SOUTH) for shape in shapes], crs=ZONE).to_crs(4326)
    return layers, buildings


def _by_the_rule(places):
    """What is seen from *places*, by a rule and not by any picture: water in the west, trees in the north, and more sky the
    higher the eye. The eight shares add up to 1."""
    import numpy as np
    import pandas as pd

    way, high = np.radians(places["bearing"].to_numpy(float)), places.geometry.z.to_numpy()
    water, tree = 0.2 * (1 - np.sin(way)), 0.15 * (1 + np.cos(way))
    rest = 1 - water - tree
    sky = rest * high / (high + 15)
    left = rest - sky
    return pd.DataFrame({"building": 0.6 * left, "tree": tree, "water": water, "road": 0.1 * left, "sidewalk": 0.05 * left, "surface": 0.15 * left, "beyond": 0.1 * left, "sky": sky},
                        index=places.index)[CLASSES]


def _windows(pieces):
    """A window in the middle of each wall of each piece, every 3.5 m up, as a windows pass hands them on."""
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import shapely

    rows = []
    for index, piece in enumerate(pieces.itertuples()):
        ring = shapely.get_coordinates(shapely.orient_polygons(piece.geometry).exterior)
        for edge, (one, other) in enumerate(zip(ring[:-1], ring[1:])):
            long = float(np.hypot(*(other - one)))
            for z in np.arange(piece.min_height + 1.75, piece.height, 3.5):
                x, y = (one + other) / 2
                rows.append({"windowId": f"{index}:{edge}:{z}", "sourceFeatureIndex": index, "geometryIndex": 0, "polygonIndex": 0, "ringIndex": 0, "edgeIndex": edge,
                             "center": [x, y, z], "normal": [(other - one)[1] / long, -(other - one)[0] / long, 0.0], "width": long, "height": 3.5,
                             "building_id": piece.building_id, "name": piece.name, "at": shapely.Point(x, y, z)})
    table = pd.DataFrame(rows)
    return gpd.GeoDataFrame(table.drop(columns="at"), geometry=list(table["at"]), crs=pieces.crs)


@pytest.fixture(scope="module")
def quarter(run):
    """The quarter shaped by the nodes themselves, what is seen from places in it, and the field that learned that."""
    city = run(FIELD, "city-shapes", *_quarter())
    looks = run(VIEWS, "places-to-look-from", city, walls=1500, street=1500, heights=6)
    measured = looks.assign(compute=[json.dumps({"render": {"classes": {name: share for name, share in row.items() if share}}}) for row in _by_the_rule(looks).to_dict("records")])
    views = run(VIEWS, "named-shares", {"seen": measured})
    return city, views, run(FIELD, "field-training", views, passes=15)


def test_the_ground_of_another_city_is_cut_so_that_nothing_overlaps(quarter):
    import numpy as np
    import shapely

    city, views, _field = quarter
    ground, beyond = city["ground"], city["beyond"]
    assert ground.crs == beyond.crs == city["buildings"].crs == city["trees"].crs == views.crs == ZONE
    assert set(ground["class"]) == {"water", "road", "sidewalk", "surface"} and set(beyond["class"]) == {"beyond"}
    assert ground.area.sum() == pytest.approx(SIDE**2, rel=1e-4) and ground.union_all().area == pytest.approx(SIDE**2, rel=1e-4)
    # What lies past the data goes all around it, and none of it on the ground. The line that a map loads first goes around the city alone.
    assert beyond.union_all().union(ground.union_all()).area == pytest.approx((SIDE + 5200) ** 2, rel=1e-4) and beyond.area.sum() == pytest.approx((SIDE + 5200) ** 2 - SIDE**2, rel=1e-4)
    assert np.allclose(city["edge"].total_bounds - ground.total_bounds, [-1, -1, 1, 1])
    # The motorway is in a tunnel, so the ground over it is as it was. The busway is as wide as a street of no known kind.
    at = lambda x, y: ground["class"][ground.contains(shapely.Point(WEST + x, SOUTH + y))].iloc[0]  # noqa: E731
    assert (at(500, 802), at(602, 200), at(300, 200), at(310, 200), at(60, 100)) == ("surface", "road", "road", "sidewalk", "water")
    buildings, trees = city["buildings"], city["trees"]
    assert len(buildings) == 21 and buildings["part_id"].is_unique, "the sliver is gone"
    assert buildings["name"].iloc[1] == "Building 1" and set(buildings.loc[buildings["building_id"] == "way/0", "name"]) == {"Mercado"}, "a name for each building, and for each of its pieces"
    assert buildings.loc[buildings["part_id"] == "way/1", "height"].item() == 6 and buildings["min_height"].max() == 30
    assert sorted(set(trees["height"])) == [4.0, 9.0, 12.0] and (trees["min_height"] == 3).all()
    shares = views[[f"share_{name}" for name in CLASSES]]
    assert np.abs(shares.sum(axis=1) - 1).max() < 1e-5 and shares.notna().all().all()


@pytest.mark.parametrize("seed", [1, 2])
def test_a_small_city_is_learned_from_any_start(run, quarter, seed):
    """Its views fill 14 steps a pass. Three of the first four seeds came to nothing on them, every share at 0 or stuck far
    off, until the network started at the mean of what is seen."""
    errors = run(FIELD, "field-training", quarter[1], passes=15, seed=seed)["errors"].set_index("class")
    assert errors.loc["all", "field"] < errors.loc["all", "nearest"] / 2


def test_every_question_of_43_is_answered_for_another_city(run, quarter):
    import geopandas as gpd
    import numpy as np
    import shapely

    city, _views, field = quarter
    errors = run(FIELD, "class-errors", field)
    assert list(errors.columns) == ["class", "who", "error"] and len(errors) == 18
    errors = errors.set_index(["class", "who"])["error"]
    assert errors["all", "the field"] < errors["all", "the nearest views"] / 2
    indices = run(FIELD, "index-formulas", field)
    assert [name for name in indices if name.startswith("index_")] == ["index_greenness", "index_openness", "index_imageability", "index_enclosure", "index_walkability", "index_serenity"]
    assert np.allclose(indices["index_serenity"], indices["share_water"] + indices["share_sky"], atol=1e-3)

    # The tallest building has two pieces, one on top of the other. A pick asks about another.
    for picked, building in (((), "way/0"), (["way/7"], "way/7")):
        chosen = run(FIELD, "chosen-buildings", city, picked=picked)
        assert set(chosen["picked"]["building_id"]) == {building}
        _looks_at(chosen["eye"], chosen["picked"])
        said = run(FIELD, "window-estimates", field, {"picked": chosen["picked"], "windows": _windows(chosen["picked"])}, city)
        facing_west = np.array([normal[0] < -0.9 for normal in said["normal"]])
        assert said["share_water"][facing_west].mean() > 0.3 > 0.1 > said["share_water"][~facing_west & np.array([normal[0] > 0.9 for normal in said["normal"]])].mean()

    # Between two rows of buildings, where one stands as asked, and in the middle of one, out of whose wall one then looks.
    for x, height, toward, eye in (((430, 210), 20, 270, (430, 210)), ((610, 160), 1.7, 270, (579, 160)), ((610, 160), 1.7, 0, (610, 186)), ((610, 160), 18, 0, (610, 160))):
        lon, lat = _in_degrees(shapely.Point(WEST + x[0], SOUTH + x[1]))
        place = run(FIELD, "one-place", city, place={"lat": lat, "lon": lon}, height=height, bearing=toward)
        assert shapely.get_coordinates(place.geometry, include_z=True)[0] == pytest.approx([WEST + eye[0], SOUTH + eye[1], height], abs=0.01)
        here = run(FIELD, "one-estimate", field, place, city)
        assert here["share_water"].iloc[0] == pytest.approx(_by_the_rule(place)["water"].iloc[0], abs=0.06)

    shore = gpd.GeoDataFrame({"name": ["The shore"]}, geometry=[shapely.box(WEST + 150, SOUTH + 100, WEST + 420, SOUTH + 860)], crs=ZONE)
    stand = run(FIELD, "ground-to-stand", {**city, "area": shore})
    assert set(stand["class"]) == {"road", "sidewalk", "surface"} and stand.within(shore.union_all().buffer(0.01)).all()
    found = run(FIELD, "view-search", field, stand, city, count=30, share=[25, 35])
    seen = found.assign(compute=[{"render": {"classes": row}} for row in _by_the_rule(found).to_dict("records")])
    both = run(FIELD, "estimate-and-truth", {"seen": seen})
    table, blocks = both["found"], both["blocks"]
    assert {"rank", "check", "field_water", "autark_water", "eye", "bearing"} <= set(table) and len(table) == len(blocks) == len(found) > 10
    assert (table["check"] == "as asked").mean() > 0.8 and list(table["rank"]) == list(range(1, len(table) + 1))
    assert (blocks["min_height"] < blocks["height"]).all() and set(blocks["view_id"]) == set(found["view_id"])
    _looks_at(both["eye"], blocks)
    _all_in_a_square_tile(both["eye"], blocks)
    stored = run(FIELD, "stored-and-found", field, both)
    assert stored["view"].value_counts().to_dict() == {"stored": len(field["views"]), "found": len(found)} and stored["view_id"].is_unique


def test_a_place_that_misses_what_was_asked_comes_last(run):
    """By whole points, and those alike in the field's own order. A range open at one end is measured from the other."""
    import geopandas as gpd

    shares = [0.31, 0.45, 0.2, 0.452, 0.6]
    seen = gpd.GeoDataFrame({"view_id": [f"f{i}" for i in range(5)], "bearing": 0.0, "eye": 1.7, "share_water": 0.4, "share_sky": 0.6, "wanted": json.dumps({"water": [0.3, None]}),
                             "compute": [{"render": {"classes": {"water": share, "sky": 1 - share}}} for share in shares]},
                            geometry=gpd.points_from_xy([WEST + 40 * i for i in range(5)], [SOUTH] * 5, [1.7] * 5), crs=ZONE)
    table = run(FIELD, "estimate-and-truth", {"seen": seen})["found"]
    assert list(table["view_id"]) == ["f4", "f1", "f3", "f0", "f2"]
    assert list(table["check"]) == ["as asked"] * 4 + ["not quite"]


def test_each_class_that_a_window_can_lose_has_its_color_in_the_chart(run):
    """Windows lose sight of a building that is taken away. A bar of a class with no color is not drawn."""
    scale = json.loads(_nodes(TOWER)["loss-chart"]["content"])["encoding"]["color"]["scale"]
    assert scale["domain"] == CLASSES and len(set(scale["range"])) == len(CLASSES)


def test_what_a_person_leaves_out_or_mistypes_is_taken_care_of(run, quarter):
    """A pick that stands no more, a rank past the last building, an index with no formula, and one of a class no view shows."""
    city, _views, field = quarter
    for picked, more in ((["way/gone"], {}), ((), {"rank": 1})):
        assert set(run(FIELD, "chosen-buildings", city, picked=picked, **more)["picked"]["building_id"]) == {"way/0"}
    lowest = run(FIELD, "chosen-buildings", city, rank=500)["picked"]
    assert lowest["height"].max() == city["buildings"].groupby("building_id")["height"].max().min()
    with pytest.raises(AssertionError, match="This line has none: openness"):
        run(FIELD, "index-formulas", field, formulas=["openness"])
    counted = run(FIELD, "index-formulas", field, formulas=["bridges = bridge + sky", "seen = 1 - sky"])
    assert (counted["index_bridges"] - counted["share_sky"]).abs().max() < 1e-3 and (counted["index_seen"] + counted["share_sky"] - 1).abs().max() < 1e-3


def test_a_class_of_any_name_is_checked_against_what_autark_saw(run):
    import geopandas as gpd

    seen = gpd.GeoDataFrame({"view_id": ["f0"], "bearing": 0.0, "eye": 1.7, "share_low-rise": 0.4, "share_sky": 0.6, "wanted": json.dumps({"low-rise": [0.3, None], "sky / 2": [None, 0.4]}),
                             "compute": [{"render": {"classes": {"low-rise": 0.35, "sky": 0.65}}}]}, geometry=gpd.points_from_xy([WEST], [SOUTH], [1.7]), crs=ZONE)
    (row,) = run(FIELD, "estimate-and-truth", {"seen": seen})["found"].to_dict("records")
    assert (row["check"], row["field_low-rise"], row["autark_low-rise"], row["autark_sky / 2"]) == ("as asked", 0.4, 0.35, 0.325)


def test_a_tower_of_44_is_told_from_the_city_it_stands_in(run, quarter):
    """One drawn, one taken away and one made higher, and what a pass sees of them, by hand."""
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import shapely

    city, _views, _field = quarter
    buildings = city["buildings"]
    tower = gpd.GeoDataFrame({"part_id": ["new-1"], "building_id": ["new-1"], "name": ["New tower"], "height": [80.0], "min_height": [0.0], "class": ["building"]},
                             geometry=[shapely.box(WEST + 640, SOUTH + 405, WEST + 670, SOUTH + 435)], crs=ZONE)
    raised = buildings.assign(height=np.where(buildings["part_id"] == "way/3", 70.0, buildings["height"]))
    for after, removed, added in ((pd.concat([buildings, tower], ignore_index=True), [], ["new-1"]), (buildings[buildings["part_id"] != "way/3"], ["way/3"], []), (raised, ["way/3"], ["way/3"])):
        around = run(TOWER, "near-the-proposal", city, {**city, "buildings": after}, distance=120)
        assert (list(around["removed"]["part_id"]), list(around["added"]["part_id"])) == (removed, added)
        assert not set(around["buildings"]["part_id"]) & {*removed, *added} and set() < set(around["near"]["part_id"]) < set(around["buildings"]["part_id"])
        site = pd.concat([around["removed"], around["added"]]).union_all()
        assert around["near"].dissolve("building_id").distance(site).max() <= 120
        _looks_at(around["eye"], gpd.GeoDataFrame(geometry=[site], crs=ZONE))
    with pytest.raises(AssertionError, match="The proposal changes nothing"):
        run(TOWER, "near-the-proposal", city, city)
    # A base alone that is raised, and a building drawn with nothing but its shape and its height.
    lifted = buildings.assign(min_height=np.where(buildings["part_id"] == "way/3", 5.0, buildings["min_height"]))
    around = run(TOWER, "near-the-proposal", city, {**city, "buildings": lifted}, distance=120)
    assert (list(around["removed"]["min_height"]), list(around["added"]["min_height"])) == ([0.0], [5.0])
    bare = tower.assign(min_height=np.nan, **{"class": None})
    added = run(TOWER, "near-the-proposal", city, {**city, "buildings": pd.concat([buildings, bare], ignore_index=True)}, distance=120)["added"]
    assert (added["class"].item(), added["min_height"].item(), added["height"].item()) == ("building", 0.0, 80.0)
    far = tower.set_geometry(tower.translate(0, 400))
    with pytest.raises(AssertionError, match="No other building stands within 80 m of the proposal"):
        run(TOWER, "near-the-proposal", city, {**city, "buildings": pd.concat([buildings, far], ignore_index=True)})

    # A window of every building loses sky, and one of the first building trees as well.
    windows = _windows(around["near"])
    change = windows.assign(**{f"change_{name}": 0.123456 for name in CLASSES}, **{f"result_{name}": "same" for name in CLASSES})
    first = change.groupby("building_id").head(1).index
    change.loc[first, "result_sky"] = "loss"
    change.loc[first[:1], "result_tree"] = "loss"
    lost = run(TOWER, "loss-by-class", {"change": change})
    assert lost["windows"].sum() == len(first) + 1 and lost["total"].iloc[0] == 2 and lost["building_id"].iloc[0] == change.loc[first[0], "building_id"]
    # Two buildings of one name have a bar each.
    twins = run(TOWER, "loss-by-class", {"change": change.assign(name="The Twins")})
    assert twins.groupby("name")["building_id"].nunique().max() == 1 and twins["name"].str.fullmatch(r"The Twins \(\d+\)").all()
    # A kiosk can take nothing from anyone. The chart then has the rows it always has, a building and a class each, with no window.
    nothing = run(TOWER, "loss-by-class", {"change": change.assign(**{f"result_{name}": "same" for name in CLASSES})})
    assert len(nothing) == len(lost) == windows["building_id"].nunique() * len(CLASSES) and (nothing[["windows", "total"]] == 0).all(axis=None)
    kept = run(TOWER, "window-changes", {"change": change})
    assert {"windowId", "building_id", "sourceFeatureIndex", "geometryIndex", "polygonIndex", "ringIndex", "edgeIndex", "center", "normal", "width", "height", "geometry"} | {
        f"change_{name}" for name in CLASSES} == set(kept.columns) and len(kept) == len(windows)
    assert set(kept["change_sky"]) == {0.12}


def _praca_da_republica(run) -> tuple[list, object]:
    """What the two loading nodes hand on for the blocks around it. OpenStreetMap has no water and no tree there, so an Autark
    node hands on no table of either."""
    import geopandas as gpd
    import shapely

    from utk_curio.backend.tests._support.osm_pbf import read_pbf
    from utk_curio.backend.tests._support.shadow_accrual import SAO_PAULO

    pieces, extract = run(FIELD, "extract-buildings", extract=str(SAO_PAULO), bounds=[]), read_pbf(SAO_PAULO)
    lines = {"roads": [], "sidewalks_polylines": []}
    for refs, tags in extract.ways.values():
        kind = "sidewalks_polylines" if tags.get("footway") == "sidewalk" else "roads" if tags.get("highway", "").removesuffix("_link") in STREETS else None
        at = [extract.nodes[ref][:2] for ref in refs if ref in extract.nodes]
        if kind and len(at) > 1:
            lines[kind].append((shapely.LineString(at), tags))
    area = gpd.GeoSeries([shapely.box(*pieces.total_bounds)], crs=4326).to_crs(SAO_PAULO_ZONE).envelope
    layers = [_as_loaded(area, SAO_PAULO_ZONE, "surface", "surface")]
    for name, held in lines.items():
        shapes = gpd.GeoSeries([shape for shape, _ in held], crs=4326).to_crs(SAO_PAULO_ZONE)
        layers.append(_as_loaded(shapes, SAO_PAULO_ZONE, name, name.split("_")[-1], **{key: [tags.get(key) for _, tags in held] for key in ("highway", "tunnel")}))
    return layers, pieces


#: São Paulo's zone of UTM, and the kinds of way that Autark loads as streets.
SAO_PAULO_ZONE, STREETS = "EPSG:32723", {"trunk", "primary", "secondary", "tertiary", "residential", "service", "unclassified", "living_street"}


def test_a_dense_part_of_a_real_city_goes_through_them_too(run):
    """Buildings that stand wall to wall, two of them slivers of a tenth of a square metre, one named in one of its pieces alone,
    and nine with no height, with streets in tunnels, no water and no tree."""
    import geopandas as gpd
    import numpy as np
    import shapely

    layers, pieces = _praca_da_republica(run)
    assert [layer["name"] for layer in layers] == ["city_surface", "city_roads", "city_sidewalks_polylines"]
    city = run(FIELD, "city-shapes", layers, pieces)
    buildings, ground = city["buildings"], city["ground"]
    assert (len(pieces), pieces["building_id"].nunique(), len(buildings), buildings["building_id"].nunique(), len(city["trees"])) == (930, 897, 928, 895, 0)
    assert (buildings.groupby("building_id")["name"].nunique(dropna=False) == 1).all() and "Edifício Itália" in set(buildings["name"])
    assert "water" not in set(ground["class"]) and ground.area.sum() == pytest.approx(ground.union_all().area, rel=1e-6)

    # A pass counts the classes that have a row, and here is no water, no tree and, as in many a city, no sidewalk.
    there = ["building", "road", "surface", "beyond", "sky"]
    shares = _by_the_rule(looks := run(VIEWS, "places-to-look-from", city, walls=2000, street=2000, heights=4))[there]
    seen = looks.assign(compute=[{"render": {"classes": row}} for row in shares.div(shares.sum(axis=1), axis=0).to_dict("records")])
    field = run(FIELD, "field-training", run(VIEWS, "named-shares", {"seen": seen}), passes=8)
    errors = field["errors"].set_index("class")
    assert errors.loc["all", "field"] < errors.loc["all", "nearest"] and sorted(field["classes"]) == sorted(there)
    indices = run(FIELD, "index-formulas", field)
    assert (indices["index_greenness"] == 0).all() and (indices["index_walkability"] == 0).all() and np.allclose(indices["index_openness"], indices["share_sky"], atol=1e-3)

    # The tallest building's windows, then places on the ground of the middle blocks, out of every building.
    chosen = run(FIELD, "chosen-buildings", city)
    assert chosen["picked"]["height"].max() == buildings["height"].max()
    _looks_at(chosen["eye"], chosen["picked"])
    windows = _windows(chosen["picked"])
    said = run(FIELD, "window-estimates", field, {"picked": chosen["picked"], "windows": windows}, city)
    sees = said[[f"share_{name}" for name in there]].dropna()
    assert len(said) == len(windows) and len(sees) > 100 and np.allclose(sees.sum(axis=1), 1, atol=1e-3)
    x, y = buildings.union_all().centroid.coords[0]
    middle = gpd.GeoDataFrame({"name": ["The middle"]}, geometry=[shapely.box(x - 200, y - 200, x + 200, y + 200)], crs=SAO_PAULO_ZONE)
    stand = run(FIELD, "ground-to-stand", {**city, "area": middle})
    found = run(FIELD, "view-search", field, stand, city, look_for="building", count=20, share=[40, 60])
    assert len(found) == 20 and all(buildings.distance(place).min() >= 1 for place in shapely.force_2d(found.geometry))

    # The tallest building taken away.
    gone = chosen["picked"]["building_id"].iloc[0]
    around = run(TOWER, "near-the-proposal", city, {**city, "buildings": buildings[buildings["building_id"] != gone]})
    assert set(around["removed"]["building_id"]) == {gone} and not len(around["added"]) and around["near"]["building_id"].nunique() > 10
    _looks_at(around["eye"], around["removed"])


def _in_degrees(point) -> tuple[float, float]:
    import geopandas as gpd

    at = gpd.GeoSeries([point], crs=ZONE).to_crs(4326).iloc[0]
    return at.x, at.y


def _all_in_a_square_tile(eye, things) -> None:
    """A map's height spans 45 degrees, and so does the width of a square one, as the dashboard's tile of the places found is.
    A place it cut off would be missed, and one that Autark did not confirm would look as if there were none."""
    import numpy as np
    import shapely

    way, down = np.radians(eye["bearing"].iloc[0]), np.radians(-eye["pitch"].iloc[0])
    x, y, z = (shapely.get_coordinates(things.centroid) - shapely.get_coordinates(eye.geometry)[0]).T.tolist() + [(things["height"] - eye.geometry.z.iloc[0]).tolist()]
    ahead, aside = np.multiply(x, np.sin(way)) + np.multiply(y, np.cos(way)), np.multiply(x, np.cos(way)) - np.multiply(y, np.sin(way))
    deep = ahead * np.cos(down) - np.asarray(z) * np.sin(down)
    assert deep.min() > 0 and np.degrees(np.arctan2(np.abs(aside), deep)).max() < 22.5


def _looks_at(eye, things) -> None:
    """The one eye, high enough and far enough, looks at the middle of *things*."""
    import numpy as np
    import shapely

    assert len(eye) == 1 and eye.crs == things.crs
    x, y, z = shapely.get_coordinates(eye.geometry, include_z=True)[0]
    west, south, east, north = things.total_bounds
    way = np.degrees(np.arctan2((west + east) / 2 - x, (south + north) / 2 - y)) % 360
    assert way == pytest.approx(eye["bearing"].iloc[0], abs=1) and eye["pitch"].iloc[0] < 0 < z
    assert not shapely.contains_xy(things.union_all(), x, y)
