"""Examples 06, 07, 35 and 38 against exact geometry, on the CPU.

Example 07 says how many minutes of sun each road of the Chicago Loop gets on
the June solstice, example 06 the same for Boston's Back Bay in three scenarios,
and example 38 which of the two gets more, all with the Shade package's nodes.
Example 35 says how much sky each
street around Wall Street sees. A graphics card measures all of it, so the
numbers are worked out here without one, by where a straight line to the sun, or
a line of sight, meets a building (``_support/road_sun.py``): on the layers the
examples' own loaders hand on, made as a run on the server makes them with no
socket, on the sun's steps their own Sun Steps node lists, and at the settings
their own Measure Shade nodes and render pass hold.

The browser tests hold the graphics card to these numbers
(``test_frontend/test_road_sun_e2e.py``, ``test_example06_scenarios_e2e.py``).
"""
from __future__ import annotations

import json
import re

import numpy as np
import pytest

from utk_curio.backend.tests._support import road_sun as by

HOURS = 13 * 60


def _named(frames: list, name: str):
    (found,) = [frame for frame in frames if (getattr(frame, "metadata", None) or {}).get("name") == name]
    return found


@pytest.fixture(scope="module")
def loop(tmp_path_factory):
    return by.frames(by.layers_on_the_server(by.LOOP, "sh-data", tmp_path_factory.mktemp("loop")))


@pytest.fixture(scope="module")
def back_bay(tmp_path_factory):
    return by.frames(by.layers_on_the_server(by.BACK_BAY, "whatif-data", tmp_path_factory.mktemp("back-bay")))


def _tower(west: float, south: float, side: float, height: float, base: float = 0.0) -> tuple:
    import shapely

    return np.array([shapely.box(west, south, west + side, south + side)]), np.array([base]), np.array([height])


# ---------------------------------------------------------------------------
# The method, where the answer is known
# ---------------------------------------------------------------------------

def test_a_tower_of_100_m_shades_100_m_under_a_sun_at_45_degrees():
    """With the sun in the south at 45 degrees, the ground north of the tower is
    in shade up to 100 m from its north side, and what stands east of it is not.
    Raised on a base of 40 m, the tower leaves the first 40 m in the sun."""
    noon = [{"azimuth": 180.0, "elevation": 45.0, "minutes": 60}]
    north = np.array([[10.0, 20.0 + far] for far in (1, 50, 99, 101, 150)] + [[30.0, 60.0]])
    assert by.minutes_in_the_sun(north, _tower(0, 0, 20, 100), noon, 0.0).tolist() == [0, 0, 0, 60, 60, 60]
    assert by.minutes_in_the_sun(north, _tower(0, 0, 20, 100, base=40), noon, 0.0).tolist() == [60, 0, 0, 60, 60, 60]
    # Inside a footprint that stands on the ground there is no sun.
    assert by.minutes_in_the_sun(np.array([[10.0, 10.0]]), _tower(0, 0, 20, 100), noon, 0.0).tolist() == [0]


def test_a_long_wall_100_m_high_and_100_m_away_hides_half_a_frame():
    """A frame that looks 45 degrees up through 90 degrees has the horizon at its
    foot and the zenith at its head. A long wall as high as it is far reaches 45
    degrees, the middle of the frame, so it hides the lower half of the frame
    that faces it."""
    import shapely

    wall = np.array([shapely.box(-1000, 100, 1000, 110)]), np.array([0.0]), np.array([100.0])
    assert by.sky_shares(np.array([[0.0, 0.0]]), wall, 64, directions=1).tolist() == [0.5]


# ---------------------------------------------------------------------------
# The examples
# ---------------------------------------------------------------------------

def _measure(example: str, node_id: str) -> dict:
    """The settings a Measure Shade node of *example* holds: along the roads, one
    result for all the hours."""
    held = by.widgets_of(by.node_of(example, node_id))
    assert (held["measure_on"], held["by"], held["measures"], held["id_column"]) == ("along", "period", ["sun_minutes"], "building_id"), held
    return held


def _steps(example: str, node_id: str, frames: list, zone: str):
    """The sun's steps *example* lists, which count 13 hours of its solstice by
    the city's own clock, that a point of its loader names."""
    steps = by.run_node(example, node_id, frames, "sun_steps")
    assert _named(frames, "place")["time_zone"].tolist() == [zone]
    assert steps["minutes"].sum() == HOURS and set(steps["day"]) == {"2027-06-21"}
    assert (steps["counted_from"].iloc[0][:7], steps["counted_to"].iloc[0][:7]) == ("7:00 AM", "8:00 PM")
    return steps


def test_the_loops_roads_get_as_many_minutes_of_sun_as_example_07_says(loop):
    held = _measure(by.LOOP, "sh-compute")
    assert held["height_factor"] == 1
    steps = _steps(by.LOOP, "sh-sun", loop, "America/Chicago")
    minutes = by.road_minutes(_named(loop, "table_osm_roads"), _named(loop, "table_osm_buildings"), steps, held["spacing"])
    assert len(minutes) == 2120 and not np.isnan(minutes).any()
    assert minutes.min() == 0 and minutes.max() == pytest.approx(HOURS)
    # One road, a service area, runs along a building's own outline: 26 of the 57
    # places it is asked at lie on the edge of that footprint, where the last
    # digit of a coordinate, which two machines round in their own way, says
    # whether the place is under the building. With all 26 in shade the Loop's
    # mean is 374.455, and with all in the sun 374.498. Back Bay's means and Wall
    # Street's rest on no such place.
    assert minutes.mean() == pytest.approx(by.LOOP_SUN, abs=0.03)


def test_back_bays_roads_get_as_many_minutes_of_sun_as_example_06_says(back_bay):
    """In each scenario: as built, twice as tall, and without the two towers its
    Map Editor node takes out. One of the roads is a single point, which has no
    length to measure."""
    from utk_curio.sandbox.util.stored_inputs import read_stored

    steps = _steps(by.BACK_BAY, "whatif-sun", back_bay, "America/New_York")
    edited = read_stored(by.run_node(by.BACK_BAY, "whatif-towers-edit", back_bay))
    built, without = _named(back_bay, "table_osm_buildings"), _named(edited, "table_osm_buildings")
    assert len(built) - len(without) == 7, "the two towers have seven parts"
    roads = _named(back_bay, "table_osm_roads")
    found = {}
    for name, node_id, buildings in (("Baseline", "whatif-baseline-compute", built), ("Twice as tall", "whatif-modified-compute", built),
                                     ("Two towers removed", "whatif-towers-compute", without)):
        held = _measure(by.BACK_BAY, node_id)
        assert held["height_factor"] == (2 if name == "Twice as tall" else 1), name
        found[name] = by.road_minutes(roads, buildings, steps, held["spacing"], held["height_factor"])
        assert np.isnan(found[name]).tolist() == (roads.geom_type == "Point").tolist() and np.isnan(found[name]).sum() == 1
    assert {name: round(float(np.nanmean(minutes)), 2) for name, minutes in found.items()} == pytest.approx(by.BACK_BAY_SUN, abs=0.01)
    # A taller city takes sun from a road and never gives it any, within the
    # six hours either way the map of the change has a color for.
    lost = found["Baseline"] - found["Twice as tall"]
    assert np.nanmin(lost) >= 0 and 300 < np.nanmax(lost) <= 360
    assert np.nanmin(found["Two towers removed"] - found["Baseline"]) >= 0


def test_back_bays_roads_get_25_minutes_more_than_the_loops_as_example_38_says(tmp_path_factory):
    """Each area on the layers, the sun and the settings that example 38 holds for
    it. Its walkthrough also says how many of the roads spend an hour or more in
    shade, and how many of Back Bay's get less than an hour of sun, most of them
    corridors inside buildings."""
    found = {}
    for area, start, zone, workspace in (("back_bay", "back-bay", "America/New_York", "boston"), ("loop", "loop", "America/Chicago", "chicago")):
        layers = by.frames(by.layers_on_the_server(by.TWO_AREAS, f"{start}-data", tmp_path_factory.mktemp(area)))
        assert {layer.metadata["workspace"] for layer in layers} == {workspace}
        held = _measure(by.TWO_AREAS, f"{start}-shade")
        assert held["height_factor"] == 1
        steps = _steps(by.TWO_AREAS, f"{start}-sun", layers, zone)
        roads = _named(layers, "table_osm_roads")
        minutes = by.road_minutes(roads, _named(layers, "table_osm_buildings"), steps, held["spacing"])
        found[area] = roads.assign(minutes=minutes)[~np.isnan(minutes)]
    assert {area: len(roads) for area, roads in found.items()} == {"back_bay": 735, "loop": 2120}
    means = {area: roads["minutes"].mean() for area, roads in found.items()}
    # The room each mean has in the two tests above.
    assert means["back_bay"] == pytest.approx(by.AREAS_SUN["back_bay"], abs=0.01)
    assert means["loop"] == pytest.approx(by.AREAS_SUN["loop"], abs=0.03)
    assert means["back_bay"] - means["loop"] == pytest.approx(by.BACK_BAY_LEADS_BY, abs=0.04)
    # Some of the Loop's roads get 12 hours to the minute.
    in_shade = {area: (roads["minutes"] <= HOURS - 60 + 0.01).mean() for area, roads in found.items()}
    assert in_shade == pytest.approx(by.AREAS_IN_SHADE, abs=0.002)
    dark = found["back_bay"][found["back_bay"]["minutes"] < 60]
    assert (len(dark), (dark["highway"] == "corridor").sum()) == (170, 126)


def test_the_streets_around_wall_street_see_as_much_sky_as_example_35_says(tmp_path_factory):
    layers = by.frames(by.layers_on_the_server(by.WALL_STREET, "sky-data", tmp_path_factory.mktemp("wall-street")))
    streets, buildings = _named(layers, "wall_st_roads"), _named(layers, "wall_st_buildings")
    # The loader keeps them in the meters of the city's zone of UTM, which the pass measures in.
    assert streets.crs.to_epsg() == buildings.crs.to_epsg() == 32618 == streets.estimate_utm_crs().to_epsg()
    (sky,) = json.loads(by.node_of(by.WALL_STREET, "sky-measure")["content"])["compute"]
    assert sky["viewpoints"] == {"dataRef": "wall_st_roads", "sampling": {"directions": 4, "pitchDeg": 45}} and "camera" not in sky
    middles = streets.geometry.centroid
    shares = by.sky_shares(np.stack([middles.x, middles.y], axis=1), by.prisms(buildings, streets.crs), 16)
    assert len(shares) == 176
    assert shares.mean() == pytest.approx(by.WALL_STREET_SKY, abs=0.001)


# ---------------------------------------------------------------------------
# What the walkthroughs say
# ---------------------------------------------------------------------------

def test_the_walkthroughs_say_the_same():
    """The mean minutes the walkthroughs give, to a whole minute, and the mean
    share of sky, to a hundredth."""
    def said(example: str) -> str:
        return re.sub(r"\s+", " ", (by.EXAMPLES / example).with_suffix(".md").read_text(encoding="utf-8"))

    assert "375 minutes" in said(by.LOOP) and abs(by.LOOP_SUN - 375) < 1
    for name, minutes in by.BACK_BAY_SUN.items():
        (row,) = re.findall(rf"\| {name} \|[^|]*\|[^|]*\|[^|]*\| (\d+) \|", said(by.BACK_BAY))
        assert abs(int(row) - minutes) < 1, (name, row)
    both = said(by.TWO_AREAS)
    assert "its 735 roads get 400 minutes of sun on average, and the Loop's 2,120 roads 375, about 25 minutes less" in both
    assert abs(by.AREAS_SUN["back_bay"] - 400) < 1 and abs(by.AREAS_SUN["loop"] - 375) < 1 and round(by.BACK_BAY_LEADS_BY) == 25
    assert f"{by.AREAS_IN_SHADE['back_bay']:.0%} of Back Bay's and {by.AREAS_IN_SHADE['loop']:.0%} of the Loop's" in both
    assert "170 of its roads get less than an hour. Of those, 126 are corridors inside buildings" in both
    assert "0.39" in said(by.WALL_STREET) and round(by.WALL_STREET_SKY, 2) == 0.39
