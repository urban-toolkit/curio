"""``curio.view-field@1``: the neural view field in Curio.

Three proofs. The network and the search are the original's: with the numbers of
the network that its server loads, the port gives its answers and takes its
steps, recorded once in ``fixtures/view_field/`` by the script beside them. A
made-up town in the far south, given in degrees and as rough as a real one, is
seen by a rule that can be worked out by hand, in classes of its own, so the
method knows no city and no class: what the field learns there, and what a
search finds, is held to that rule. And each part of the nodes, with each thing
they refuse, has a test of its own.

Each node's own code runs as the sandbox runs it, its widgets at their defaults
unless a test sets them. The libraries are imported inside the tests, so a
checkout without one fails its tests alone.
"""
from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest

from utk_curio.backend.tests._support import torch_threads

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.view-field@1"
MODULE = "view_field"
RECORDED = Path(__file__).resolve().parent / "fixtures" / "view_field"
ORIGINAL = json.loads((RECORDED / "original.json").read_text(encoding="utf-8"))

#: The town: a square of 600 m near Ushuaia, in the zone 19 of UTM south of the equator.
ZONE, WEST, SOUTH, SIDE = "EPSG:32719", 545_000.0, 3_926_000.0, 600.0
#: Its buildings, by their south-west corner from the town's, their size, their height and their foot, in metres.
HOUSES = [((100, 100), (40, 40), 30, 0), ((300, 120), (60, 30), "12", None), ((420, 380), (50, 50), None, None), ((200, 400), (30, 80), 45, 0),
          # Two against each other, whose wall between them has no window, and an arch to walk under.
          ((350, 250), (20, 20), 18, 0), ((370, 250), (20, 20), 18, 0), ((500, 500), (40, 10), 14, 8)]
CLASSES = ["lake", "brick", "sky"]


# ---------------------------------------------------------------------------
# A node's own code, run as the sandbox runs it
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module", autouse=True)
def _a_runners_share():
    with torch_threads.at_most(8):
        yield


@pytest.fixture(scope="module")
def run_node(tmp_path_factory):
    """``run_node(template id, *inputs, **widgets)``: a node's output, with the package's module staged as a run stages it.
    *more* is a line its call is given beside its template's, as an edit on the canvas gives it one."""
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path_factory.mktemp("view-field")
    templates = {template["id"]: template for template in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]}
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))

    def node(template_id, *inputs, more="", **widgets):
        template, slots = templates[template_id], list(range(len(inputs)))
        code = (PACKAGE / template["source"]).read_text(encoding="utf-8")
        code = code.replace("    conditions=", f"    {more}\n    conditions=") if more else code
        code = resolve_code_references(code, [{**widget, "value": widgets.pop(widget["name"], widget["default"])} for widget in template["widgets"]], "python", slots)
        assert not widgets, f"{template_id} has no widget {sorted(widgets)}"
        return call_as_node(textwrap.indent(code, "    "), {"curio_layer": curio_layer}, inputs[0] if len(inputs) == 1 else list(inputs), slots)

    with importable(str(run / staged["root"]), staged["names"]):
        yield node


# ---------------------------------------------------------------------------
# The original
# ---------------------------------------------------------------------------

def _originals_network():
    """The original's network in double precision, as the package runs its own."""
    import numpy as np
    import torch
    from view_field.network import ViewField

    net = ViewField(len(ORIGINAL["classes"]))
    with np.load(RECORDED / "encoder_100.npz") as layers:
        net.load_state_dict({name: torch.as_tensor(layers[name]) for name in layers.files})
    return net.double().requires_grad_(False)


def _on_its_scale(views):
    import numpy as np

    views = np.asarray(views, float)
    return np.concatenate([(views[:, :3] - ORIGINAL["center"]) / ORIGINAL["size"], (views[:, 3:] - ORIGINAL["angle"]) / ORIGINAL["turn"]], axis=1)


def test_the_network_answers_as_the_originals(run_node):
    """200 views that its training never saw: each share within a ten-thousandth."""
    import numpy as np
    import torch

    net = _originals_network()
    answers = net(net.waves(torch.as_tensor(_on_its_scale(ORIGINAL["views"])))).numpy()
    assert sum(part.numel() for part in net.parameters()) == 599_177
    assert np.abs(answers - np.array(ORIGINAL["answers"])).max() < 2e-4  # from -1 to 1, so twice a share


def test_a_search_takes_the_originals_steps(run_node):
    """20 of its searches, with its own rule of what a view misses and with the place alone moving. For ten steps, of as much
    as 30 m each, the port stands beside it, a little farther off with each: the last bits of a number tell. Later they send
    some apart."""
    import numpy as np
    import torch
    from view_field.search import walk

    net = _originals_network()
    wanted = torch.tensor([2 * ORIGINAL["wanted"][name] - 1 for name in ORIGINAL["classes"]], dtype=torch.float64)

    def miss(said):
        return ((said - torch.where((said - wanted).abs() < ORIGINAL["interval"], said, wanted).detach()) ** 2).mean(1)

    for steps, many, metres in ((1, 20, 0.005), (2, 20, 0.005), (3, 20, 0.005), (5, 15, 0.02), (10, 15, 0.1)):
        still_going = [each for each in ORIGINAL["walks"] if str(steps) in each["after"]]  # one that got there stops
        starts, there = np.array([each["start"] for each in still_going]), np.array([each["after"][str(steps)] for each in still_going])
        end, _ = walk(net, torch.as_tensor(_on_its_scale(starts)), miss, [0, 1, 2], steps, ORIGINAL["rate"])
        here = end[:, :3].numpy() * ORIGINAL["size"] + ORIGINAL["center"]
        assert len(still_going) >= many and np.linalg.norm(here - there, axis=1).max() < metres, steps
        assert np.linalg.norm(there - starts[:, :3], axis=1).min() > 40, "the original stood still"


# ---------------------------------------------------------------------------
# A made-up town
# ---------------------------------------------------------------------------

def _town(crs="EPSG:4326"):
    """The town's buildings as a source gives them: in degrees, a height as text, one that nobody gave, one with no shape."""
    import geopandas as gpd
    import shapely

    shapes = [shapely.box(WEST + x, SOUTH + y, WEST + x + wide, SOUTH + y + deep) for (x, y), (wide, deep), _, _ in HOUSES]
    table = {"id": range(1, len(HOUSES) + 2), "height": [each[2] for each in HOUSES] + [90], "min_height": [each[3] for each in HOUSES] + [0]}
    return gpd.GeoDataFrame(table, geometry=[*shapes, None], crs=ZONE).to_crs(crs)


def _seen(looks):
    """What is seen in the town, by a rule: the lake lies in the west and fills up to 60% of a view that faces it. The rest is
    brick, and more and more of it sky the higher the eye."""
    import numpy as np

    lake = 0.3 * (1 + np.cos(np.radians(looks["bearing"].to_numpy(float) - 270)))
    sky = (1 - lake) * (high := looks.geometry.z.to_numpy()) / (high + 20)
    return looks.assign(share_lake=lake, share_brick=1 - lake - sky, share_sky=sky)


@pytest.fixture(scope="module")
def looks(run_node):
    return run_node("sample-views", {"buildings": _town(), "trees": None}, spacing=20, walls=2000, street=1000)


@pytest.fixture(scope="module")
def field(run_node, looks):
    return run_node("train-view-field", _seen(looks), passes=30)


def _wall_and_roof(looks):
    """The town's buildings in metres, and how far each of *looks* is from the nearest that stands on the ground."""
    town = _town(ZONE).dropna(subset="geometry")
    standing = town[town["min_height"].fillna(0) < 5].union_all()
    return town, standing, looks.distance(standing)


def test_the_looks_of_a_town_are_in_metres_wherever_it_lies(looks):
    """In the open, at twenty metres from each other and two from a building, at ten heights up to the tallest roof."""
    import numpy as np
    import shapely

    _town_in_metres, standing, away = _wall_and_roof(looks)
    assert looks.crs.to_string() == ZONE and looks["view_id"].is_unique
    kinds = looks["place_id"].str[0]
    assert kinds.value_counts()[["w", "s"]].to_dict() == {"w": 2000, "s": 1000}
    in_the_open = looks[kinds == "p"]
    places = in_the_open.drop_duplicates("place_id")
    assert len(in_the_open) == 20 * len(places) and len(places) > 200
    spots = shapely.get_coordinates(places.geometry)
    apart = np.hypot(*(spots[:, None] - spots[None]).transpose(2, 0, 1))
    assert apart[apart > 0].min() >= 19.98 and away[kinds == "p"].min() >= 1.98
    heights = np.unique(in_the_open.geometry.z)
    assert len(heights) == 10 and (heights[0], heights[-1]) == (1.7, 45.0), "the building with no shape is no roof"
    assert looks["bearing"].between(0, 360).all() and looks["pitch"].abs().max() <= 5
    # People stand anywhere at their own height, under the arch too, and never in a building.
    street = looks[kinds == "s"]
    assert set(street.geometry.z) == {1.7} and away[kinds == "s"].min() >= 1.98
    arch = shapely.box(WEST + 500, SOUTH + 500, WEST + 540, SOUTH + 510)
    assert street.within(arch).any() and in_the_open.within(arch.buffer(20)).any()


def test_a_look_out_of_a_wall_faces_the_open(looks):
    """It stands on a wall, between its building's foot and its roof, and looks away from it. None is on the wall between
    the two buildings that touch."""
    import numpy as np
    import shapely

    town = _town(ZONE).dropna(subset="geometry")
    out = looks[looks["place_id"].str.startswith("w")]
    assert out.distance(town.boundary.union_all()).max() < 0.02
    way = np.radians(out["bearing"].to_numpy())
    at = shapely.get_coordinates(out.geometry, include_z=True)
    in_front = shapely.points(at[:, 0] + np.sin(way), at[:, 1] + np.cos(way))
    assert not shapely.contains(town.union_all(), in_front).any()
    between = shapely.LineString([(WEST + 370, SOUTH + 251), (WEST + 370, SOUTH + 269)]).buffer(0.5)
    assert not out.within(between).any()
    # The arch starts at 8 m, and a wall of the tallest building goes up to 45.
    assert at[shapely.distance(out.geometry.to_numpy(), shapely.box(WEST + 500, SOUTH + 500, WEST + 540, SOUTH + 510)) < 0.1, 2].min() >= 7.99
    assert 40 < at[:, 2].max() <= 45


@pytest.mark.parametrize("system, kept", [
    ("EPSG:5344", True),  # Argentina's own for Tierra del Fuego, in metres
    ("EPSG:3857", False),  # Web Mercator, whose metre is 58 cm of ground there
    ("+proj=utm +zone=19 +south +datum=WGS84 +units=us-ft +no_defs", False),
])
def test_the_looks_stay_in_the_buildings_own_system_when_it_measures_in_metres(run_node, system, kept):
    """So that they and the city's other layers, in a national grid say, go into one Autark node."""
    town = _town(system)
    looks = run_node("sample-views", town, spacing=20, walls=200, street=100)
    west, south, east, north = looks.total_bounds
    assert looks.crs == (town.crs if kept else ZONE) and (east - west, north - south) == pytest.approx((440, 410), abs=3)


def test_a_seed_gives_the_same_looks_again(run_node, looks):
    import numpy as np
    import shapely

    again = run_node("sample-views", _town(), spacing=20, walls=2000, street=1000)
    other = run_node("sample-views", _town(), spacing=20, walls=2000, street=1000, seed=2)
    assert again.equals(looks) and again.crs == looks.crs
    assert not np.allclose(shapely.get_coordinates(other.geometry)[:20], shapely.get_coordinates(looks.geometry)[:20])


def _from_another_corner(shape):
    """The same outline, started two corners on and drawn the other way round, as a person or a library may give it."""
    import shapely

    at = shapely.get_coordinates(shape)[:-1]
    around = [*at[2:], *at[:2]][::-1]
    return shapely.Polygon([*around, around[0]])


def test_the_looks_and_the_places_found_do_not_depend_on_where_an_outline_starts(run_node, looks, field):
    import geopandas as gpd
    import shapely

    town = _town()
    turned = town.set_geometry([None if shape is None else _from_another_corner(shape) for shape in town.geometry], crs=town.crs)
    assert run_node("sample-views", turned, spacing=20, walls=2000, street=1000).equals(looks)
    square = gpd.GeoDataFrame(geometry=[shapely.box(WEST + 120, SOUTH + 200, WEST + 280, SOUTH + 380)], crs=ZONE)
    asked = {"look_for": "lake", "share": [30, 50], "count": 20}
    found = run_node("find-views", field, square, town, **asked)
    again = run_node("find-views", field, square.set_geometry([_from_another_corner(square.geometry.iloc[0])], crs=ZONE), turned, **asked)
    assert len(found) == 20 and found.equals(again)


def test_the_field_learns_the_town_in_its_own_classes(field, looks):
    """A tenth of the places is held out, whole. There the field is off by less than two points, and by far less than the
    nearest views."""
    held_out = field["views"]
    assert field["classes"] == CLASSES and list(field)[0] == "views"
    assert held_out["place_id"].nunique() == round(0.1 * looks["place_id"].nunique())
    assert len(held_out) == looks["place_id"].isin(held_out["place_id"]).sum()
    assert sorted(held_out["sample"]) == list(range(len(held_out)))
    errors = field["errors"].set_index("class")
    assert list(errors.index) == [*CLASSES, "all"]
    assert errors.loc["all", "field"] < 0.02 and errors.loc["all", "field"] < 0.6 * errors.loc["all", "nearest"]
    loss = field["loss"].pivot(index="pass", columns="views", values="error")
    assert len(loss) == 30 and (loss.iloc[-1] < 0.2 * loss.iloc[0]).all()


def test_views_that_look_alike_lie_near_each_other_on_the_map(field):
    """The two directions of the last layer part the views by what they see: a view and its nearest there differ less than
    two views by chance."""
    import numpy as np
    from scipy.spatial import cKDTree

    held_out = field["views"]
    seen, at = held_out[[f"share_{name}" for name in CLASSES]].to_numpy(), held_out[["latent_1", "latent_2"]].to_numpy()
    near = cKDTree(at).query(at, k=2)[1][:, 1]
    by_chance = np.random.default_rng(0).permutation(len(seen))
    assert np.abs(seen - seen[near]).mean() < 0.4 * np.abs(seen - seen[by_chance]).mean()


def test_one_machine_learns_the_same_twice(run_node, looks):
    few = _seen(looks).iloc[::7]
    one, again, other = (run_node("train-view-field", few, passes=2, seed=seed) for seed in (3, 3, 4))
    assert one["weights"].equals(again["weights"]) and one["views"].equals(again["views"])
    assert not one["weights"].equals(other["weights"])


def test_rows_that_nobody_filled_are_left_out(run_node, looks, capsys):
    views = _seen(looks).iloc[::5].reset_index(drop=True)
    views.loc[3, "share_lake"], views.loc[8, "bearing"] = float("nan"), float("nan")
    views.loc[11, "geometry"] = None
    field = run_node("train-view-field", views, passes=1)
    assert "3 views with no place, direction or share are left out." in capsys.readouterr().out
    assert field["errors"].notna().all().all()


# ---------------------------------------------------------------------------
# Asking the field
# ---------------------------------------------------------------------------

def test_what_is_seen_from_a_place_is_the_same_in_degrees(run_node, field, looks):
    """Its shares add up to 1, and are those of the rule within a few points. A place with no pitch looks level."""
    import numpy as np

    places = looks.iloc[5:2000:40][["view_id", "bearing", "geometry"]].reset_index(drop=True)
    said, in_degrees = (run_node("estimate-views", field, places.to_crs(crs), _town()) for crs in (ZONE, 4326))
    shares = [f"share_{name}" for name in CLASSES]
    assert said.crs == in_degrees.crs == ZONE and list(said["view_id"]) == list(places["view_id"])
    assert np.abs(said[shares].sum(axis=1) - 1).max() < 3e-4
    assert np.abs(said[shares].to_numpy() - in_degrees[shares].to_numpy()).max() < 2e-3
    assert np.sqrt(np.mean((said[shares].to_numpy() - _seen(places)[shares].to_numpy()) ** 2)) < 0.03


def test_a_window_is_the_mean_of_points_on_it_looking_straight_out(run_node, field):
    """As a windows pass hands them on: in a table named windows, the way each faces as a list or as its text."""
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    from view_field.estimates import ask, opened

    faces = {"west": [-1.0, 0.0, 0.0], "east": [1.0, 0.0, 0.0], "north": [0.0, 1.0, 0.0]}
    windows = gpd.GeoDataFrame({"windowId": list(faces), "normal": [faces["west"], json.dumps(faces["east"]), faces["north"]], "width": 3.0, "height": 4.0},
                               geometry=gpd.points_from_xy([WEST + 90] * 3, [SOUTH + 300] * 3, [20.0] * 3), crs=ZONE)
    said = run_node("estimate-views", field, {"walls": None, "windows": windows}, {"trees": None, "buildings": _town()}, points=200).set_index("windowId")
    # Facing the lake, 60% of the view, away from it nothing, and along the shore half of that.
    assert said["share_lake"].to_dict() == pytest.approx({"west": 0.6, "east": 0.0, "north": 0.3}, abs=0.05)
    net, settings = opened(field)
    rows = pd.DataFrame({"y": np.linspace(-1.5, 1.5, 41)}).merge(pd.DataFrame({"z": np.linspace(-2, 2, 41)}), how="cross")
    on_it = np.c_[np.full(len(rows), WEST + 90), SOUTH + 300 + rows["y"], 20 + rows["z"], np.zeros(len(rows)), np.full(len(rows), 270.0)]
    assert said.loc["west", [f"share_{name}" for name in CLASSES]].to_list() == pytest.approx(ask(net, settings, on_it)[0].mean(0).tolist(), abs=5e-3)


def test_a_place_in_a_building_and_a_look_too_steep_are_left_out(run_node, field, capsys):
    """A building goes from its foot to its roof, so one can stand under the arch and over a house. One with no height counts as
    6 m. The field learned looks up to 5 degrees up or down."""
    import geopandas as gpd

    asked = {"in a house": (120, 120, 1.7, 0), "over its roof": (120, 120, 31, 0), "in one of no height": (440, 400, 5, 0), "over that": (440, 400, 7, 0),
             "under the arch": (520, 505, 1.7, 0), "in the arch": (520, 505, 10, 0), "as steep as learned": (250, 300, 1.7, 5), "up": (250, 300, 1.7, 30), "down": (250, 300, 1.7, -30)}
    x, y, z, pitch = zip(*asked.values())
    places = gpd.GeoDataFrame({"view_id": list(asked), "bearing": 90.0, "pitch": pitch},
                              geometry=gpd.points_from_xy([WEST + each for each in x], [SOUTH + each for each in y], z), crs=ZONE)
    said = run_node("estimate-views", field, places, _town())
    assert list(said["view_id"]) == ["over its roof", "over that", "under the arch", "as steep as learned"] and said.filter(like="share_").notna().all(axis=None)
    told = capsys.readouterr().out
    assert "3 of 9 places lie in a building, and are left out." in told
    assert "2 of 9 places look up or down more than the views that the field learned, and are left out." in told
    for rows, why in (([0, 2], "what is seen from outside the buildings, and every place asked about lies in one"), ([7, 8], "looks from -5 to 5 degrees up, and every place asked about looks up or down more")):
        with pytest.raises(ValueError, match=f"The field knows nothing here. It learned {why}."):
            run_node("estimate-views", field, places.iloc[rows], _town())


def test_a_window_with_a_building_in_front_of_it_keeps_its_row_and_has_no_shares(run_node, field, capsys):
    """Two buildings of the town touch. A map draws a building's roof only when it has the windows of all its walls, so those of
    the wall between the two stay, and so does one where the field knows nothing."""
    import geopandas as gpd

    windows = gpd.GeoDataFrame({"windowId": ["between", "from the other side", "out", "in another town"], "normal": [[1.0, 0.0, 0.0], [-1.0, 0.0, 0.0], [-1.0, 0.0, 0.0], [1.0, 0.0, 0.0]],
                                "width": 3.0, "height": 3.0, "edgeIndex": range(4)},
                               geometry=gpd.points_from_xy([WEST + 370, WEST + 370, WEST + 350, WEST + 9000], [SOUTH + 260] * 4, [9.0] * 4), crs=ZONE)
    said = run_node("estimate-views", field, {"windows": windows}, _town()).set_index("windowId")
    shares = said.filter(like="share_")
    assert list(said["edgeIndex"]) == [0, 1, 2, 3] and shares.notna().sum(axis=1).to_dict() == {"between": 0, "from the other side": 0, "out": len(CLASSES), "in another town": 0}
    told = capsys.readouterr().out
    assert "2 of 4 windows face a building less than a metre away, and have no shares." in told and "1 of 4 windows lie outside the area" in told
    # The one that sees says what it says where no building is known.
    assert shares.loc["out"].equals(run_node("estimate-views", field, {"windows": windows}, _town().iloc[:0]).set_index("windowId").filter(like="share_").loc["out"])
    with pytest.raises(ValueError, match="every window asked about faces one less than a metre away"):
        run_node("estimate-views", field, {"windows": windows.iloc[:2]}, _town())


#: The ground to look on: a square of the town without its buildings.
def _square(crs=ZONE):
    import geopandas as gpd
    import shapely

    town = _town(ZONE).dropna(subset="geometry").union_all()
    return gpd.GeoDataFrame({"name": ["Square"]}, geometry=[shapely.box(WEST + 80, SOUTH + 80, WEST + 460, SOUTH + 460).difference(town.buffer(-4))], crs=ZONE).to_crs(crs)


def test_a_search_finds_places_with_such_a_view(run_node, field):
    """What was asked holds by the rule itself, within a few points. Each place is on the ground it was given, a metre from
    a building, ten from the next place as the eyes are, at the height asked for, and the deepest inside the range come first."""
    import numpy as np
    import shapely

    found = run_node("find-views", field, _square(4326), _town(), look_for="lake", share=[30, 50], heights=[1.7, 6], count=40)
    true = _seen(found)["share_lake"]
    assert len(found) == 40 and found.crs == ZONE and found["view_id"].is_unique
    assert found["share_lake"].between(0.3, 0.5).all() and true.between(0.26, 0.54).all() and true.between(0.3, 0.5).mean() > 0.9
    assert json.loads(found["wanted"].iloc[0]) == {"lake": [0.3, 0.5]}
    town = _town(ZONE).dropna(subset="geometry").union_all()
    assert found.distance(_square().union_all()).max() < 0.02 and found.distance(town).min() > 0.98
    at = shapely.get_coordinates(found.geometry, include_z=True)
    apart = np.hypot(*(at[:, None] - at[None]).transpose(2, 0, 1))
    assert apart[apart > 0].min() > 9.98
    assert found.geometry.z.between(1.7, 6).all() and (found["pitch"] == 0).all() and found["bearing"].between(0, 360).all()
    deep = np.minimum(found["share_lake"] - 0.3, 0.5 - found["share_lake"])
    assert (deep.diff().dropna() < 1e-4).all()
    assert found["steps"].between(0, 75).all() and found["steps"].max() > 0


def test_a_line_is_searched_along_and_a_tilt_is_kept(run_node, field):
    import geopandas as gpd
    import shapely

    line = gpd.GeoDataFrame(geometry=[shapely.LineString([(WEST + 110, SOUTH + 200), (WEST + 530, SOUTH + 220)])], crs=ZONE)
    found = run_node("find-views", field, line, _town(), look_for="sky", share=[0, 30], heights=[1.7, 40], tilt=5, count=20)
    assert found.distance(line.union_all()).max() < 0.52 and 0 < found["pitch"].abs().max() <= 5
    assert _seen(found)["share_sky"].max() < 0.34


def test_a_search_aims_at_a_share_that_a_view_can_have(run_node, field):
    """A tenth at most, less the margin of ten points, is a view with none of it. No view comes to that, so every walk once went
    on to its last step."""
    found = run_node("find-views", field, _square(), _town(), look_for="lake", share=[0, 10], count=40)
    assert len(found) == 40 and found["share_lake"].max() <= 0.1 and found["steps"].max() < 75


@pytest.mark.parametrize("asked, wanted", [
    ({"look_for": "lake", "share": [30, 60]}, {"lake": [0.3, 0.6]}),
    ({"look_for": "lake", "share": [0, 40]}, {"lake": [None, 0.4]}),
    ({"look_for": "lake", "share": [30, 100]}, {"lake": [0.3, None]}),
    # A condition on the class of the menu narrows its range, and never lifts its other end.
    ({"look_for": "lake", "share": [10, 40], "conditions": ["lake >= 0.2"]}, {"lake": [0.2, 0.4]}),
    ({"look_for": "lake", "share": [10, 40], "conditions": ["lake >= 0.05", "sky > 0.1"]}, {"lake": [0.1, 0.4], "sky": [0.1, None]}),
    # The whole range asks for nothing by itself.
    ({"look_for": "lake", "share": [0, 100], "conditions": ["sky/(brick+sky) <= 0.3", "sky / (brick + sky) >= 0.1"]}, {"sky / (brick + sky)": [0.1, 0.3]}),
])
def test_what_is_asked_for_is_the_menu_and_every_condition(run_node, field, asked, wanted):
    found = run_node("find-views", field, _square(), _town(), count=3, margin=0, heights=[1.7, 20], **asked)
    assert json.loads(found["wanted"].iloc[0]) == wanted


def test_a_brush_says_itself_which_axes_it_is_on(run_node, field):
    """The views it picked are those inside the ranges of the axes it is on, and of no fewer. A plot draws the first views by
    ``sample``, and one it did not draw is not missed. A condition holds beside it."""
    views = field["views"]
    drawn = views[views["sample"] < 200]
    one = drawn[drawn["share_lake"].between(0.2, 0.5)]
    two = one[one["share_sky"].between(0.1, 0.4)]
    assert len(one) > len(two) > 10

    def wanted(picked, **more):
        found = run_node("find-views", field, _square(), _town(), more=f"brushed={list(picked['view_id'])!r},", count=3, margin=0, heights=[1.7, 20], look_for="brick", **more)
        return json.loads(found["wanted"].iloc[0])

    assert wanted(one) == {"lake": [one["share_lake"].min(), one["share_lake"].max()]}
    assert wanted(two) == {name: [two[f"share_{name}"].min(), two[f"share_{name}"].max()] for name in ("lake", "sky")}
    assert wanted(one, conditions=["brick >= 0.2"]) == {"lake": [one["share_lake"].min(), one["share_lake"].max()], "brick": [0.2, None]}


def test_a_brush_on_one_view_looks_for_others_like_it(run_node, field):
    """No walk ends on one number, so the range is two points wide."""
    one = field["views"][field["views"]["share_lake"].between(0.3, 0.4)].iloc[:1]
    found = run_node("find-views", field, _square(), _town(), more=f"brushed={list(one['view_id'])!r},", count=3, heights=[1.7, 45])
    for name, (low, high) in json.loads(found["wanted"].iloc[0]).items():
        share = one[f"share_{name}"].item()
        assert (low, high) == (pytest.approx(share - 0.01), pytest.approx(share + 0.01)) and found[f"share_{name}"].between(low, high).all()


def test_the_classes_may_have_any_name(run_node, looks):
    """The menu lists what the views' columns name: two words, a hyphen or a number."""
    odd = {"lake": "open water", "brick": "low-rise", "sky": "1"}
    field = run_node("train-view-field", _seen(looks).rename(columns={f"share_{old}": f"share_{new}" for old, new in odd.items()}), passes=6)
    assert field["classes"] == list(odd.values())
    for name in odd.values():
        found = run_node("find-views", field, _square(), _town(), look_for=name, share=[20, 60], count=3, heights=[1.7, 45], conditions=["low-rise >= 0.05", " open water<0.9"])
        assert len(found) == 3 and found[f"share_{name}"].between(0.2, 0.6).all()
        assert set(json.loads(found["wanted"].iloc[0])) == {name, "low-rise", "open water"}


def test_views_in_degrees_are_learned_in_metres(run_node, field, looks):
    """As an Autark pass over places in degrees hands them on. A degree is no metre, and the heights are in metres."""
    turned = run_node("train-view-field", _seen(looks).to_crs(4326), passes=30)
    assert turned["views"].crs == ZONE
    errors, same = (each["errors"].set_index("class")["field"] for each in (turned, field))
    assert errors["all"] < 0.02 and abs(errors["all"] - same["all"]) < 0.01


def test_a_field_says_nothing_of_places_it_never_saw(run_node, field, looks, capsys):
    """Not of another town, nor of the air far over this one. The places it knows keep their answers."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    here = _seen(looks).iloc[:20][["view_id", "bearing", "pitch", "geometry"]]
    away = here.set_geometry(gpd.points_from_xy(here.geometry.x + 9000, here.geometry.y, here.geometry.z), crs=ZONE)
    above = here.set_geometry(gpd.points_from_xy(here.geometry.x, here.geometry.y, 500.0), crs=ZONE)
    for places in (away, above, away.to_crs(4326)):
        with pytest.raises(ValueError, match="The field knows nothing here. It learned what is seen in an area 0.4 by 0.4 km, up to 45 m above the ground"):
            run_node("estimate-views", field, places, _town())
    mixed = run_node("estimate-views", field, pd.concat([away, here], ignore_index=True), _town())
    assert "20 of 40 places lie outside the area or the heights that the field learned, and are left out." in capsys.readouterr().out
    alone = run_node("estimate-views", field, here, _town())
    assert len(mixed) == 20 and (mixed.filter(like="share_").to_numpy() == alone.filter(like="share_").to_numpy()).all()

    with pytest.raises(ValueError, match="up to 45 m above the ground. Choose a lower height"):
        run_node("find-views", field, _square(), _town(), look_for="sky", share=[50, 100], heights=[60, 90])
    found = run_node("find-views", field, _square(), _town(), look_for="sky", share=[40, 100], heights=[90, 20], count=5)
    assert shapely.get_z(found.geometry).max() <= 45 and shapely.get_z(found.geometry).min() >= 20


# ---------------------------------------------------------------------------
# What a node says when it cannot
# ---------------------------------------------------------------------------

def _views(looks, **columns):
    return _seen(looks).iloc[::50].assign(**columns)


@pytest.mark.parametrize("made, said", [
    (lambda looks: looks, "lack their shares"),
    (lambda looks: _views(looks).drop(columns=["place_id", "pitch"]), "lack place_id, pitch"),
    (lambda looks: _views(looks, share_sky=30), "A share goes from 0 to 1, and here they go from 0"),
    (lambda looks: _views(looks).drop(columns="share_brick"), "The shares of a view add up to 1, and those of [0-9,]+ of [0-9,]+ views do not: .* such as share_other"),
    (lambda looks: _views(looks).drop(columns="geometry").assign(), "The views have no places"),
    (lambda looks: _views(looks, place_id="one"), "come from 1 places"),
])
def test_the_training_says_what_the_views_lack(run_node, looks, made, said):
    with pytest.raises(ValueError, match=said):
        run_node("train-view-field", made(looks))


@pytest.mark.parametrize("widgets, said", [
    ({"spacing": 1}, "0.4 km wide, too much for places 1 m apart. Set Between places to 2 m or more"),
    ({"distance": 700}, "Hardly any ground here is 700 m from a building"),
    ({"distance": 700, "street": 0, "walls": 0}, "choose no place"),
])
def test_the_sampling_says_which_setting_leaves_no_place(run_node, widgets, said):
    with pytest.raises(ValueError, match=said):
        run_node("sample-views", _town(), **widgets)


def test_a_town_with_no_wall_and_one_with_no_building_are_told(run_node):
    town = _town(ZONE)
    with pytest.raises(ValueError, match="no wall|wall 3 m high"):
        run_node("sample-views", town.assign(height=2.0, min_height=0.0))
    with pytest.raises(ValueError, match="no buildings here"):
        run_node("sample-views", town.iloc[-1:])
    with pytest.raises(ValueError, match="no buildings here"):
        run_node("sample-views", town.set_geometry(town.centroid))
    with pytest.raises(ValueError, match="The buildings have no shapes"):
        run_node("sample-views", town.drop(columns="geometry"))
    with pytest.raises(ValueError, match="no coordinate system"):
        run_node("sample-views", town.set_crs(None, allow_override=True))


@pytest.mark.parametrize("asked, said", [
    ({"look_for": "lake", "share": [0, 100]}, "Nothing is asked for"),
    ({"look_for": "lake", "share": [50, 60], "conditions": ["lake <= 0.4"]}, "No view can have lake at 0.5 or more and at 0.4 or less"),
    ({"look_for": "lake", "share": [99, 100]}, "No place here has such a view, as far as the field knows. The nearest is off by"),
    ({"look_for": "river", "share": [30, 60]}, "these classes: lake, brick, sky"),
    ({"look_for": "lake", "share": [30, 60], "conditions": ["sky"]}, "is no condition"),
    ({"look_for": "lake", "share": [30, 60], "conditions": ["sky >"]}, "'sky >' is no condition. Write one such as: tree >= 0.1"),
    ({"look_for": "lake", "share": [30, 60], "conditions": ["sky >= brick"]}, "needs a number on its right"),
    ({"look_for": "lake", "share": [30, 60], "conditions": ["sky >= 10"]}, "'sky >= 10' asks for a share that no view has. In a condition a share goes from 0 to 1, so 10% is 0.1"),
    ({"look_for": "lake", "share": [30, 60], "conditions": ["__import__('os').getcwd() >= 1"]}, "may hold numbers"),
    ({"look_for": "lake", "share": [30, 60], "conditions": ["1 >= 0.5"]}, "'1' is no formula of these classes: lake, brick, sky"),
    ({"look_for": "open water", "share": [30, 60]}, "'open water' is no formula of these classes: lake, brick, sky"),
])
def test_a_search_says_what_it_cannot_do(run_node, field, asked, said):
    with pytest.raises(ValueError, match=said):
        run_node("find-views", field, _square(), _town(), **asked)


def test_a_search_elsewhere_and_a_question_with_no_field_or_direction_are_told(run_node, field, looks):
    import geopandas as gpd
    import shapely

    far = gpd.GeoDataFrame(geometry=[shapely.box(WEST + 9000, SOUTH, WEST + 9100, SOUTH + 100)], crs=ZONE)
    with pytest.raises(ValueError, match="outside the views that the field learned"):
        run_node("find-views", field, far, _town(), look_for="lake")
    with pytest.raises(ValueError, match="The area to look in is empty"):
        run_node("find-views", field, far.iloc[:0], _town(), look_for="lake")
    # A brush from before another training, which held other views out but for some.
    still = field["views"]["view_id"].iloc[0]
    for brushed, gone in ((["v-gone"], "1 of the 1"), ([still, "v-gone", "v-gone too"], "2 of the 3")):
        with pytest.raises(ValueError, match=f"{gone} views brushed are not among those held out now"):
            run_node("find-views", field, _square(), _town(), more=f"brushed={brushed!r},", look_for="lake")
    with pytest.raises(ValueError, match="connect Train View Field"):
        run_node("estimate-views", _seen(looks), looks, _town())
    with pytest.raises(ValueError, match="2 places say nothing of where they look"):
        run_node("estimate-views", field, _seen(looks).iloc[:5].assign(bearing=[0, None, 90, None, 180]), _town())
    with pytest.raises(ValueError, match="This table has no places"):
        run_node("estimate-views", field, looks.iloc[:5].drop(columns="geometry"), _town())
    with pytest.raises(ValueError, match="where they look"):
        run_node("estimate-views", field, looks[["view_id", "geometry"]], _town())
    with pytest.raises(ValueError, match="the eye's height"):
        run_node("estimate-views", field, looks.iloc[:3].set_geometry(gpd.points_from_xy([WEST] * 3, [SOUTH] * 3), crs=ZONE), _town())
