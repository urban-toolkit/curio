"""``curio.activity-pulses@1``: Urban Pulse's method in Curio.

Three proofs. The photos Curio ships give the pulses that the paper's first
code and Autark's version gave on them, recorded once in
``fixtures/urban_pulse/`` by the script beside them. A made-up town south of
the equator and east of Greenwich, whose few events are placed at the middles
of cells, gives numbers worked out by hand here, so the method knows no city.
And each quirk of the originals the package keeps, and each mistake it mends
(``SOURCE.json``), has a test of its own.

Each node's own code runs as the sandbox runs it, its widgets at their
defaults unless a test sets them. The libraries are imported inside the tests,
so a checkout without one fails its tests alone.
"""
from __future__ import annotations

import json
import math
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.activity-pulses@1"
MODULE = "activity_pulses"
RECORDED = Path(__file__).resolve().parent / "fixtures" / "urban_pulse" / "pulses.json"
PHOTOS = ("data.urban-pulse.new-york-photos", "data.urban-pulse.san-francisco-photos")
#: Every resolution the originals recorded, in the order of their time steps.
RESOLUTIONS = ("hour", "weekday", "month")

#: The town's box (west, south, east, north), 40 cells of 50 m wide and 30 high.
HALF = math.pi * 6378137
CELL = 50 / math.cos(math.radians(9))
TOWN = "Msitu"
#: Its places, as cells counted from the north-west: over 10 cells apart, so no event of one counts at another.
MARKET, BAR, BEACH = (5, 5), (18, 12), (30, 23)
#: Its events: where, when, and how many. Monday to Friday, then a weekend.
EVENTS = [
    (MARKET, "2024-07-01 09:15", 4), (MARKET, "2024-07-02 10:40", 2),
    (BEACH, "2024-01-06 17:05", 3), (BEACH, "2024-01-07 10:20", 1), (BAR, "2024-01-05 23:50", 2),
]


# ---------------------------------------------------------------------------
# A node's own code, run as the sandbox runs it
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def run_node(tmp_path_factory):
    """``run_node(template id, *inputs, **widgets)``: a node's output, with the package's module staged as a run stages it."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
    from utk_curio.sandbox.util.input_names import call_as_node
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path_factory.mktemp("activity-pulses")
    templates = {template["id"]: template for template in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]}
    namespace: dict = {}
    install_catalog_helpers(
        namespace, data_path={name: str(REPO / "datasets" / f"{name}@1" / "data" / "bundle.json") for name in PHOTOS}.__getitem__,
        formats={name: {"format": "bundle"} for name in PHOTOS}, collections=None, media_dir=None, models=None, output_dir=str(run),
    )
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))

    def node(template_id, *inputs, **widgets):
        template = templates[template_id]
        code, problems = resolve_references(
            (PACKAGE / template["source"]).read_text(encoding="utf-8"),
            [{**widget, "value": widgets.pop(widget["name"], widget["default"])} for widget in template["widgets"]], "python")
        assert not problems and not widgets, (problems, widgets)
        return call_as_node(textwrap.indent(code, "    "), dict(namespace), inputs[0] if len(inputs) == 1 else list(inputs), list(range(len(inputs))))

    node.load = lambda dataset: call_as_node(f'    return curio_load_data("{dataset}")', dict(namespace))
    with importable(str(run / staged["root"]), staged["names"]):
        yield node


def _town(events=None, south_of_the_equator=True):
    """What a loading node hands on for the town: its events, each at the middle of its cell, and its area."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import box

    # 9 degrees, 39 degrees east, in EPSG:3857: the box's north-west corner, whole cells east and south of it.
    middle = math.asinh(math.tan(math.radians(9))) / math.pi * HALF * (-1 if south_of_the_equator else 1)
    x0, y1 = 39 / 180 * HALF, middle + 15 * CELL

    def lonlat(column, row):
        return (x0 + column * CELL) / HALF * 180, math.degrees(math.atan(math.sinh((y1 - row * CELL) / HALF * math.pi)))

    rows = [(cell, when) for cell, when, many in (events or EVENTS) for _ in range(many)]
    at = [lonlat(column + 0.5, row + 0.5) for (column, row), _ in rows]
    (west, north), (east, south) = lonlat(0, 0), lonlat(39.9, 29.9)
    return {
        "events": gpd.GeoDataFrame({"time": pd.to_datetime([when for _, when in rows])}, geometry=gpd.points_from_xy(*zip(*at)), crs=4326),
        "area": gpd.GeoDataFrame({"name": [TOWN], "short": ["msitu"]}, geometry=[box(west, south, east, north)], crs=4326),
        "places": None,
    }


def _raster(path, bands):
    """A raster of made-up grids, each band named."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    grids = np.array(list(bands.values()), dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", count=len(grids), height=grids.shape[1], width=grids.shape[2],
                       dtype="float32", crs="EPSG:3857", transform=from_origin(0, 0, 50, 50), nodata=0) as raster:
        raster.write(grids)
        raster.descriptions = tuple(bands)
    return rasterio.open(path)


def _region(pulses, name):
    """A box around one pulse, as a layer of areas."""
    import geopandas as gpd

    (shape,) = pulses.loc[pulses["pulse"] == name, "geometry"]
    return gpd.GeoDataFrame({"id": ["new-1"]}, geometry=[shape.buffer(0.001).envelope], crs=pulses.crs)


def _beats(found, pulse, resolution, beat="significant"):
    """The labels of the steps at which a pulse has a beat, or its values by label."""
    rows = found["beats"].query("pulse == @pulse and resolution == @resolution")
    return dict(zip(rows["label"], rows[beat])) if beat in ("share", "activity", "events") else rows.loc[rows[beat], "label"].tolist()


# ---------------------------------------------------------------------------
# The photos Curio ships, against the two originals
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cities(run_node):
    """Each city's activity and pulses, with every widget at its default."""
    found = {}
    for dataset in PHOTOS:
        activity = run_node("activity-grids", run_node.load(dataset))
        found[dataset] = (activity, run_node("find-pulses", activity))
    return found


@pytest.mark.parametrize("dataset", PHOTOS)
def test_the_shipped_photos_give_the_pulses_the_originals_gave(cities, dataset):
    """The same 95 places in the same order, each with the first code's cells.
    Every significant beat is both originals'. Every maximum is Autark's, and
    the first code's are among them. Ranks and shares are within 1e-6."""
    import numpy as np

    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))[dataset]
    pulses, beats = cities[dataset][1]["pulses"], cities[dataset][1]["beats"]
    assert len(recorded) == 95 and pulses["number"].tolist() == list(range(95))
    assert [pulse_id.rpartition("-")[2] for pulse_id in pulses["pulse_id"]] == [str(pulse["cells"][0]) for pulse in recorded]
    assert pulses["cells"].tolist() == [len(pulse["cells"]) for pulse in recorded]
    np.testing.assert_allclose(pulses["rank"], [pulse["rank"] for pulse in recorded], atol=1e-6, rtol=0)

    rows = beats[beats["resolution"].isin(RESOLUTIONS)]
    assert [name for name, _ in rows.groupby("resolution", sort=False)] == list(RESOLUTIONS)
    for beat in ("significant", "maximum"):
        ours = ["".join(str(int(value)) for value in of) for _, of in rows.groupby("pulse_id", sort=False)[beat]]
        assert ours == [pulse[beat] for pulse in recorded], beat
    assert all(first <= ours for pulse in recorded for first, ours in zip(pulse["first_maximum"], pulse["maximum"]))
    np.testing.assert_allclose(rows["share"], np.concatenate([pulse["share"] for pulse in recorded]) / 1e6, atol=1e-6, rtol=0)


def test_the_rasters_of_the_shipped_photos_count_every_photo(cities):
    """44 bands each, on the grids the paper's first code makes for its bounds, and the photos of a resolution's bands add up to all of them."""
    for dataset, size, photos in ((PHOTOS[0], (291, 489), 496_675), (PHOTOS[1], (335, 405), 406_802)):
        activity, _ = cities[dataset]
        assert (activity.count, activity.width, activity.height, activity.crs.to_epsg()) == (44, *size, 3857)
        counts = [int(activity.tags(band)["events"]) for band in range(1, 45)]
        assert counts[0] == photos and [sum(counts[1:25]), sum(counts[25:32]), sum(counts[32:])] == [photos] * 3


def test_rockefeller_centers_nearest_places_are_those_the_walkthrough_gives(run_node, cities):
    """Alcatraz, which the paper's Figure 1 sets beside it, is nearest over every resolution, by weekday and by month, and Oracle Park by hour."""
    import geopandas as gpd

    new_york, san_francisco = (cities[dataset][1] for dataset in PHOTOS)
    places = {dataset: run_node.load(dataset)["places"].set_index("name") for dataset in PHOTOS}
    names = {}
    for place in ("Alcatraz", "Oracle Park", "City Hall", "Moscone Center"):
        metric = san_francisco["pulses"].to_crs(32610)
        at = places[PHOTOS[1]].to_crs(32610).geometry[place]
        names[metric.loc[metric.distance(at).idxmin(), "pulse"]] = place
    metres = places[PHOTOS[0]].loc[["Rockefeller Center"]].to_crs(32618)
    asked = {**new_york, "regions": gpd.GeoDataFrame(geometry=metres.buffer(200), crs=32618)}

    def nearest(**widgets):
        pulses = run_node("similar-pulses", asked, san_francisco, **widgets)["pulses"]
        assert pulses.loc[pulses["is_reference"], "pulse"].tolist() == ["nyc-2"]
        found = pulses[pulses["nearness"] <= 4].sort_values("nearness")
        return [(names.get(pulse, pulse), round(distance, 2)) for pulse, distance in zip(found["pulse"], found["distance"])]

    assert nearest() == [("Alcatraz", 4.19), ("Oracle Park", 4.32), ("City Hall", 4.34), ("Moscone Center", 4.62)]
    assert nearest(compare_by=["hour"])[0] == ("Oracle Park", 2.52)
    assert nearest(compare_by=["weekday"])[0] == ("Alcatraz", 1.08)
    assert nearest(compare_by=["month"])[0] == ("Alcatraz", 2.04)


# ---------------------------------------------------------------------------
# The town, by hand
# ---------------------------------------------------------------------------

def test_an_event_weighs_what_the_papers_gaussian_says(run_node):
    """1 at its own cell, e to the minus one quarter 50 m away, a half on the diagonal, 1 at the reach of 100 m, and nothing past 500 m."""
    raster = run_node("activity-grids", _town([(MARKET, "2024-07-01 09:15", 1)]))
    grid = raster.read(raster.descriptions.index("hour 09") + 1)
    column, row = MARKET
    assert (raster.width, raster.height) == (40, 30)
    for right, down, weight in ((0, 0, 1), (1, 0, math.exp(-0.25)), (0, 1, math.exp(-0.25)), (1, 1, math.exp(-0.5)), (2, 0, math.exp(-1)), (0, 11, 0), (11, 0, 0)):
        assert grid[row + down, column + right] == pytest.approx(weight, abs=1e-6), (right, down)


def test_a_raster_names_its_steps_its_counts_and_its_area(run_node):
    raster = run_node("activity-grids", _town())
    assert raster.descriptions[:2] == ("all", "hour 00") and raster.descriptions[25:27] == ("weekday Mon", "weekday Tue")
    assert raster.descriptions[-2:] == ("month Nov", "month Dec") and raster.count == 44
    counts = {name: int(raster.tags(band)["events"]) for band, name in enumerate(raster.descriptions, 1)}
    assert {name: count for name, count in counts.items() if count} == {
        "all": 12, "hour 09": 4, "hour 10": 3, "hour 17": 3, "hour 23": 2,
        "weekday Mon": 4, "weekday Tue": 2, "weekday Fri": 2, "weekday Sat": 3, "weekday Sun": 1, "month Jan": 6, "month Jul": 6,
    }
    assert (raster.tags()["name"], raster.tags()["short"], raster.tags()["only"]) == (TOWN, "msitu", "All")


@pytest.fixture(scope="module")
def town(run_node):
    return run_node("find-pulses", run_node("activity-grids", _town()))


def test_the_towns_pulses_have_the_beats_and_ranks_worked_out_by_hand(town):
    """At 9:00 the market has 4 events, the most of any hour, and at 10:00 2 of them. Its rank is the length of the paper's vector: for each
    resolution, the share of the steps with a maximum, with a significant one, and the greatest value."""
    pulses = town["pulses"]
    assert pulses["pulse"].tolist() == ["msitu-0", "msitu-1", "msitu-2"] and set(pulses["area"]) == {TOWN} and pulses["cells"].tolist() == [1, 1, 1]
    assert [_beats(town, "msitu-0", of) for of in ("all", *RESOLUTIONS)] == [["all"], ["09", "10"], ["Mon", "Tue"], ["Jul"]]  # the market
    assert [_beats(town, "msitu-1", of) for of in ("all", *RESOLUTIONS)] == [["all"], ["10", "17"], ["Sat", "Sun"], ["Jan"]]  # the beach
    assert [_beats(town, "msitu-2", of) for of in ("all", *RESOLUTIONS)] == [["all"], ["23"], ["Fri"], ["Jan"]]  # the bar
    share = _beats(town, "msitu-1", "hour", "share")
    assert (share["10"], share["17"], share["09"]) == (pytest.approx(1 / 4), pytest.approx(3 / 4), 0)
    assert _beats(town, "msitu-0", "month", "activity")["Jul"] == pytest.approx(6)

    ranks = pulses.set_index("pulse").loc["msitu-0"]
    by_hand = {"all": 1 + 1 + 1, "hour": 2 * (2 / 24) ** 2 + 1, "weekday": 2 * (2 / 7) ** 2 + 1, "month": 2 * (1 / 12) ** 2 + 1}
    for resolution, square in by_hand.items():
        assert ranks[f"rank_{resolution}"] == pytest.approx(math.sqrt(square)), resolution
    assert ranks["rank"] == pytest.approx(math.sqrt(sum(by_hand.values())))


def test_a_cell_is_placed_at_its_middle(town):
    """The events stand at the middles of their cells, and so do the pulses. Both originals put them at the cells' southwest corners."""
    events = _town()["events"].geometry
    first = dict(zip(town["pulses"]["pulse"], town["pulses"].geometry))
    for pulse, event in (("msitu-0", events.iloc[0]), ("msitu-1", events.iloc[6]), ("msitu-2", events.iloc[-1])):
        assert first[pulse].geom_type == "MultiPoint" and first[pulse].distance(event) < 1e-6


def test_a_quiet_hour_does_not_cap_the_next_and_an_empty_one_has_no_peak(town):
    """One place peaks at 9:00 and two at 10:00: the first code would let 10:00 have one, as the hour before. At midnight nothing goes on, and no place peaks."""
    assert "10" in _beats(town, "msitu-0", "hour", "maximum") and "10" in _beats(town, "msitu-1", "hour", "maximum")
    assert not town["beats"].query("label == '00'")[["significant", "maximum"]].to_numpy().any()


@pytest.mark.parametrize("right, down, one_place", [(1, 0, True), (2, 0, True), (3, 0, False), (0, 1, True), (0, 2, False), (2, 1, True), (2, 2, False)])
def test_peaks_join_two_cells_apart_from_west_to_east_and_one_from_south_to_north(run_node, tmp_path, right, down, one_place):
    """Two peaks of cells of 50 m, each at an hour of its own. As in both originals, where the paper says within 100 m."""
    spikes = [[[int((column, row) == at) for column in range(9)] for row in range(9)] for at in ((4, 4), (4 + right, 4 + down))]
    pulses = run_node("find-pulses", _raster(tmp_path / "spikes.tif", dict(zip(("hour 09", "hour 17"), spikes))))["pulses"]
    assert pulses["cells"].tolist() == ([2] if one_place else [1, 1])


# ---------------------------------------------------------------------------
# Peaks and conditions
# ---------------------------------------------------------------------------

#: A ridge of three peaks: 10, then 7 beyond a saddle of 3, then 4 beyond one of 2.
RIDGE = [[0] * 13, [0, 0, 10, 6, 3, 5, 7, 4, 2, 3, 4, 0, 0], [0] * 13]


@pytest.mark.parametrize("widgets, peaks", [
    ({"least": 0.1}, [2, 6, 10]), ({"least": 0.2}, [2, 6, 10]), ({"least": 0.21}, [2, 6]), ({"least": 0.41}, [2]),
    ({"least": 0.1, "most": 2}, [2, 6]), ({"least": 0.1, "most": 0}, [2, 6, 10]),
])
def test_a_peak_stands_out_as_far_as_the_saddle_to_a_higher_one(run_node, tmp_path, widgets, peaks):
    """Its persistence: 10 stands 1 above the lowest value as a share of the greatest, 7 stands 0.4 above its saddle, and 4 stands 0.2."""
    found = run_node("find-pulses", _raster(tmp_path / "ridge.tif", {"hour 09": RIDGE}), **widgets)
    columns = sorted(int(point.x // 50) for shape in found["pulses"].to_crs(3857).geometry for point in shape.geoms)
    assert columns == peaks


def test_the_conditions_are_whole_and_leave_out_the_resolution_they_split(run_node):
    """The weekend is Saturday and Sunday, and the week Monday to Friday, where the first code leaves out the last day of each."""
    def kept(only):
        raster = run_node("activity-grids", _town(), only=only)
        return int(raster.tags(1)["events"]), sorted({name.split()[0] for name in raster.descriptions})

    assert kept("Weekend") == (4, ["all", "hour", "month"]) and kept("Weekdays") == (8, ["all", "hour", "month"])
    assert kept("Morning") == (7, ["all", "month", "weekday"]) and kept("Evening") == (2, ["all", "month", "weekday"])
    with pytest.raises(ValueError, match="No event falls in Night"):
        kept("Night")


def test_the_seasons_turn_around_south_of_the_equator(run_node):
    """July is winter in the town, and summer in one as far north of the equator."""
    for south, season in ((True, "Winter"), (False, "Summer")):
        raster = run_node("activity-grids", _town(south_of_the_equator=south), only=season)
        assert int(raster.tags(1)["events"]) == 6 and raster.read(1).max() == pytest.approx(6)


def test_what_a_node_cannot_read_it_says(run_node, tmp_path):
    town = _town()
    with pytest.raises(ValueError, match="a column named time"):
        run_node("activity-grids", {**town, "events": town["events"].rename(columns={"time": "taken"})})
    with pytest.raises(ValueError, match="Choose a larger cell"):
        run_node("activity-grids", town, cell=1)
    with pytest.raises(ValueError, match="No event with a time lies in the area"):
        run_node("activity-grids", {**town, "area": town["area"].translate(1).to_frame("geometry").set_geometry("geometry")})
    with pytest.raises(ValueError, match="values below 0"):
        run_node("find-pulses", _raster(tmp_path / "below.tif", {"hour 09": [[-1, 2], [0, 0]]}))
    with pytest.raises(ValueError, match="No peak stands out that far"):
        run_node("find-pulses", _raster(tmp_path / "flat.tif", {"hour 09": [[1, 1], [1, 1]]}))


# ---------------------------------------------------------------------------
# Similar pulses
# ---------------------------------------------------------------------------

def _other_town(found, short):
    """The same pulses under another area's name."""
    return {key: table.assign(**{column: table[column].str.replace("msitu", short) for column in ("pulse_id", "pulse")}) for key, table in found.items()}


def test_the_distance_between_two_pulses_is_that_of_their_beats(run_node, town):
    """By hour, the market is significant at 9:00 and 10:00 and the bar at 23:00: three beats differ, and the same three maxima. Their values
    are 1, a half and a half apart. A pulse with the same beats is at 0."""
    twin = _other_town(town, "pili")
    asked = {**town, "drawn": _region(town["pulses"], "msitu-0")}
    pulses = run_node("similar-pulses", asked, twin, compare_by=["hour"])["pulses"].set_index("pulse")
    assert pulses.loc["pili-2", "distance"] == pytest.approx(math.sqrt(3 + 3 + 1 + 0.25 + 0.25))
    assert pulses.loc["pili-0", ["distance", "nearness", "reference", "reference_id"]].tolist() == [0, 1, "msitu-0", pulses.loc["msitu-0", "pulse_id"]]
    assert pulses.loc["msitu-0", "is_reference"] and not pulses.drop(index="msitu-0")["is_reference"].any()
    # The town's other pulses are not in another area, so none is matched.
    assert pulses.loc[["msitu-1", "msitu-2"], "distance"].isna().all()


@pytest.mark.parametrize("look_in, matched", [
    ("Other areas", ["pili-0", "pili-1", "pili-2"]), ("The same area", ["msitu-1", "msitu-2"]),
    ("All areas", ["msitu-1", "msitu-2", "pili-0", "pili-1", "pili-2"]),
])
def test_matches_come_from_where_the_node_looks(run_node, town, look_in, matched):
    asked = {**town, "drawn": _region(town["pulses"], "msitu-0")}
    pulses = run_node("similar-pulses", asked, _other_town(town, "pili"), look_in=look_in)["pulses"]
    assert sorted(pulses.loc[pulses["distance"].notna() & ~pulses["is_reference"], "pulse"]) == matched


def test_a_pulse_goes_to_the_nearest_of_several_references_from_any_layer_of_areas(run_node, town):
    """A region under any name counts, as the ones a Map Editor makes do, and a layer of points, or one with nothing drawn, does not."""
    import geopandas as gpd

    asked = {
        **town, "places": gpd.GeoDataFrame(geometry=town["pulses"].representative_point()), "nothing drawn": gpd.GeoDataFrame({"id": []}, geometry=[], crs=4326),
        "asked about": _region(town["pulses"], "msitu-0"), "drawn": _region(town["pulses"], "msitu-2").to_crs(3857),
    }
    pulses = run_node("similar-pulses", asked, _other_town(town, "pili"))["pulses"].set_index("pulse")
    assert pulses.index[pulses["is_reference"]].tolist() == ["msitu-0", "msitu-2"]
    assert pulses.loc[["pili-0", "pili-2"], "reference"].tolist() == ["msitu-0", "msitu-2"]
    assert pulses.loc[["pili-0", "pili-2"], "distance"].tolist() == [0, 0]


def test_one_area_under_two_conditions_is_compared_over_what_both_have(run_node):
    """The town's weekdays and its weekend: each has pulses of its own, and neither has weekdays to compare."""
    parts = [run_node("find-pulses", run_node("activity-grids", _town(), only=only)) for only in ("Weekdays", "Weekend")]
    asked = {**parts[0], "drawn": _region(parts[0]["pulses"], "msitu-weekdays-0")}
    found = run_node("similar-pulses", asked, parts[1])
    assert found["pulses"]["area"].drop_duplicates().tolist() == [f"{TOWN}, weekdays", f"{TOWN}, weekend"]
    assert found["pulses"].loc[found["pulses"]["nearness"] == 1, "pulse"].tolist() == ["msitu-weekend-0"]
    assert len(found["beats"]) == len(parts[0]["beats"]) + len(parts[1]["beats"]) and "weekday" not in set(found["beats"]["resolution"])


def test_similar_pulses_says_what_it_lacks(run_node, town, capsys):
    pulses = run_node("similar-pulses", town, _other_town(town, "pili"))["pulses"]
    assert pulses["distance"].isna().all() and "Draw a region around a pulse" in capsys.readouterr().out
    with pytest.raises(ValueError, match="Two inputs hold the same pulses"):
        run_node("similar-pulses", town, town)
    with pytest.raises(ValueError, match="reads the pulses and beats that Find Pulses gives"):
        run_node("similar-pulses", town["pulses"])
    with pytest.raises(ValueError, match="at least one resolution"):
        run_node("similar-pulses", town, compare_by=[])


def test_a_name_the_dataflow_gives_a_pulse_is_the_one_its_matches_carry(run_node, town):
    """A column name, such as a known place's, replaces the pulse's own label, and a pulse without one keeps it."""
    named = {**town, "pulses": town["pulses"].assign(name=["The market", None, None]), "drawn": _region(town["pulses"], "msitu-0")}
    pulses = run_node("similar-pulses", named, _other_town(town, "pili"))["pulses"].set_index("pulse")
    assert pulses.loc[["msitu-0", "msitu-1", "pili-0"], "name"].tolist() == ["The market", "msitu-1", "pili-0"]
    assert set(pulses["reference"].dropna()) == {"The market"}


# ---------------------------------------------------------------------------
# The package
# ---------------------------------------------------------------------------

def test_the_package_holds_three_nodes_and_the_module_that_does_their_work():
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    manifest = load_package_manifest(PACKAGE)
    assert [(template.template_id, template.source) for template in manifest.templates] == [
        ("activity-grids", "sources/activity-grids.py"), ("find-pulses", "sources/find-pulses.py"), ("similar-pulses", "sources/similar-pulses.py"),
    ]
    assert module_names(PACKAGE, manifest) == frozenset({MODULE})


def test_the_package_names_no_place():
    """Loading alone knows the city: nothing of the package's code or its nodes names one, a time zone or a source."""
    text = "\n".join(path.read_text(encoding="utf-8").lower() for path in [*PACKAGE.rglob("*.py"), PACKAGE / "manifest.json"])
    assert not [word for word in ("york", "nyc", "san francisco", "flickr", "tz_convert", "timezone", "zoneinfo") if word in text]
