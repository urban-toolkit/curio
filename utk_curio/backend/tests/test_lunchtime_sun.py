"""Example 54, where it is sunny at lunchtime, without a browser.

``docs/examples/54-lunchtime-sun.json`` measures sun and shade at five kinds of
place with the nodes of the Shade package, which compute on a graphics card, so
what they give is ``test_frontend/test_lunchtime_sun_e2e.py``'s. Here:

- only its four loading nodes know the city, and no view writes a day or an hour
  of its own, since both can change;
- its Python nodes run on the shipped extract, and on a town made up here in the
  south of Brazil, with no change;
- exact rays through the same buildings give the answers of its walkthrough
  (``_support/lunchtime_sun.py``), a bench and a street among them.

The libraries are imported inside the tests.
"""

from __future__ import annotations

import importlib.util
import json
import re

import pytest

from utk_curio.backend.tests._support.lunchtime_sun import EXAMPLE, FLOW, NODES, REPO, TOLD, benches_by_hand, feeds, made, run, streets_by_hand

LOADING = ["city-buildings", "the-park", "city-streets", "city-benches"]
SHADE = {node_id: node for node_id, node in NODES.items() if node["type"] in ("curio.shade/measure-shade", "curio.shade/shade-casters")}
VIEWS = [node_id for node_id, node in NODES.items() if node["type"] in ("curio.builtin/vis-vega", "curio.builtin/autk-grammar")]


def test_the_builder_writes_the_shipped_example():
    spec = importlib.util.spec_from_file_location("_scripts_build_example_lunchtime_sun", REPO / "scripts" / "build_example_lunchtime_sun.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    assert json.dumps(builder.build(), indent=2, ensure_ascii=False) + "\n" == EXAMPLE.read_text(encoding="utf-8")


def test_the_four_loading_nodes_alone_know_the_city():
    """The city, the park, the file, the clock, and any coordinate or system of that place."""
    names = re.compile(r"Manhattan|New.York|City Hall|osm\.pbf|America/|EPSG:(?!4326)|32618|-7[34]\.|40\.7")
    knows = {node_id for node_id, node in NODES.items() if names.search(json.dumps([node["title"], node["content"], node["metadata"]]))}
    assert knows == set(LOADING)
    assert not [node_id for node_id in LOADING if feeds(node_id)], "a loading node reads its source alone"


def test_the_day_and_the_hours_are_set_once():
    written = re.compile(r"equinox|solstice|20\d\d|\b1[0-2] ?[AP]M|\b[1-9] ?[AP]M|\b180\b|\d\d:\d\d(?!')")
    says = {node_id: written.findall(NODES[node_id]["content"]) for node_id in [*VIEWS, *SHADE]}
    # A chart puts noon to a date of the rows to write it, and lays the hours of any day on one date.
    assert {node_id: found for node_id, found in says.items() if found} == {"benches-chart": ["2000", "2000"]}
    # Every Shade node reads the one Sun Steps, and so does the chart whose rows do not hold its columns.
    assert [node_id for node_id, node in NODES.items() if node["type"] == "curio.shade/sun-steps"] == ["day-and-hours"]
    assert all(feeds(node_id)[1] == "day-and-hours" for node_id in [*SHADE, "casters-chart"])


def test_each_case_is_the_package_node_as_it_comes_with_three_connections():
    """What the walkthrough shows: the buildings, the hours and the place, and values picked in the widgets."""
    manifest = json.loads((REPO / "packages" / "curio.shade@1" / "manifest.json").read_text(encoding="utf-8"))
    templates = {f"curio.shade/{template['id']}": template for template in manifest["templates"]}
    for node_id, node in SHADE.items():
        template = templates[node["type"]]
        assert node["content"] == (REPO / "packages" / "curio.shade@1" / template["source"]).read_text(encoding="utf-8")
        assert [{key: value for key, value in widget.items() if key != "value"} for widget in node["metadata"]["widgets"]] == template["widgets"]
    places = {node_id: feeds(node_id) for node_id in SHADE}
    assert places == {node_id: ["city-buildings", "day-and-hours", place] for node_id, place in {
        "ground-shade": "the-park", "street-shade": "nearby-streets", "bench-steps": "park-benches", "bench-shade": "park-benches",
        "building-shade": "nearby-buildings", "park-casters": "the-park"}.items()}


def test_the_dashboard_shows_the_five_cases_and_the_days_control():
    assert {node_id for node_id, node in NODES.items() if node.get("dashboardPinned")} == {*VIEWS, "day-and-hours", "the-question"}
    assert {NODES[node_id]["title"][:2] for node_id in VIEWS} == {"1.", "2.", "3.", "4.", "5."}


def test_the_loading_nodes_load_what_the_walkthrough_says():
    buildings, park, streets, benches, near = (made(node_id) for node_id in ("city-buildings", "the-park", "nearby-streets", "park-benches", "nearby-buildings"))
    assert all(layer.crs == 4326 for layer in (buildings, park, streets, benches, near)), "a visitor with no account can change the day over degrees"
    assert (len(buildings), buildings["building_id"].nunique(), int(buildings["height"].isna().sum())) == (5033, 3038, 132)
    assert (park["name"].tolist(), park["time_zone"].tolist()) == (["City Hall Park"], ["America/New_York"])
    assert (len(streets), streets["street"].is_unique, set(streets.geom_type)) == (14, True, {"LineString", "MultiLineString"})
    assert not {"Brooklyn Bridge", "Frankfort Street"} & set(streets["street"]), "a bridge, and a street that only ends there"
    assert (len(benches), benches["bench"].is_unique) == (47, True)
    assert benches.within(park.union_all()).all()
    assert (near["building_id"].nunique(), int(near["height"].isna().sum())) == (74, 5)
    assert near.metadata == {"layerType": "buildings"}


def test_lunchtime_is_twelve_quarters_of_an_hour_by_the_parks_clock():
    steps = made("day-and-hours")
    assert (len(steps), set(steps["minutes"]), set(steps["day"]), set(steps["period"])) == (12, {15}, {"2027-03-20"}, {"March equinox"})
    assert (set(steps["counted_from"]), set(steps["counted_to"])) == ({"11:00 AM EDT"}, {"2:00 PM EDT"})
    assert (steps["elevation"] > 40).all()


@pytest.mark.parametrize("day", list(TOLD))
def test_exact_rays_give_the_walkthroughs_answers(day):
    """Every bench at every step, and every street, by a way of its own. In June
    one bench stands so near the edge of a shadow that it can count or not."""
    told = TOLD[day]
    benches = [sum(minutes) for minutes in benches_by_hand(day).values()]
    near = 1 if day == "June solstice" else 0
    assert len(benches) == 47
    assert abs(sum(minutes >= 180 for minutes in benches) - told["always"]) <= near
    assert sum(minutes >= 90 for minutes in benches) == told["half"]
    streets = streets_by_hand(day)
    sunniest = max(streets, key=streets.get)
    assert sunniest == told["street"] and streets[sunniest] == pytest.approx(told["minutes"], abs=1)


def test_exact_rays_find_the_quarter_of_an_hour_with_the_fewest_benches_in_the_sun():
    """Two more numbers of the walkthrough: 22 of 47 from 1:15 to 1:30 PM in March, and 6 never in December."""
    by_step = list(zip(*benches_by_hand("March equinox").values()))
    lit = [sum(minutes > 0 for minutes in step) for step in by_step]
    assert (min(lit), lit.index(min(lit))) == (22, 9)
    assert made("day-and-hours", period="March equinox")["clock"].iloc[9] == "1:23 PM EDT"
    assert sum(not any(minutes) for minutes in benches_by_hand("December solstice").values()) == 6


def test_another_town_goes_through_every_other_node():
    """A made-up square in the south of Brazil, its buildings in meters, one in
    two pieces, one with no height and one just past the ground around it."""
    import geopandas as gpd
    from shapely.geometry import LineString, Point, box

    zone, (x, y) = 32722, (482000, 6675000)

    def at(west, south, east, north):
        return box(x + west, y + south, x + east, y + north)

    place = gpd.GeoDataFrame({"name": ["Praça"], "time_zone": ["America/Sao_Paulo"]}, geometry=[at(0, 0, 60, 40)], crs=zone)
    town = gpd.GeoDataFrame({
        "building_id": ["tower", "tower", "shop", "far"], "height": [80.0, 12.0, None, 30.0], "min_height": [0.0] * 4, "rank": [1, 1, 2, 11],
    }, geometry=[at(150, 0, 170, 20), at(170, 0, 260, 20), at(0, 60, 20, 80), at(0, 141, 20, 160)], crs=zone)

    around = run("around-the-park", place)
    assert around.crs == place.crs and around.area.iloc[0] == pytest.approx(60 * 40 + 200 * 100 + 3.14159 * 100**2, rel=0.01)
    near = run("nearby-buildings", town, around)
    assert near["building_id"].tolist() == ["tower", "tower", "shop"], "a building in reach keeps each of its pieces"
    assert near.metadata == {"layerType": "buildings"}

    streets = gpd.GeoDataFrame({"street": ["Rua A", "Rua A", "Rua B", "Rua C"]}, crs=zone, geometry=[
        LineString([(x - 300, y - 20), (x, y - 20)]), LineString([(x, y - 20), (x + 60, y - 20)]), LineString([(x + 30, y + 130), (x + 30, y + 400)]),
        LineString([(x + 500, y), (x + 900, y)])])
    kept = run("nearby-streets", streets, around)
    assert kept["street"].tolist() == ["Rua A"], "cut at the edge, its two lines in one row, and one that only ends there left out"
    assert 140 < kept.length.iloc[0] < 260
    benches = gpd.GeoDataFrame({"bench": ["1", "2"]}, geometry=[Point(x + 10, y + 10), Point(x + 10, y - 10)], crs=zone)
    assert run("park-benches", benches.to_crs(4326), place)["bench"].tolist() == ["1"]

    steps = run("day-and-hours", place)
    assert (steps["counted_from"].iloc[0], len(steps)) == ("11:00 AM UTC-03", 12)
    assert ((steps["azimuth"] > 270) | (steps["azimuth"] < 90)).all(), "the sun stands in the north there"

    shown = run("around-the-casters", town.to_crs(4326), place)
    west, south, east, north = shown.to_crs(zone).total_bounds
    assert [round(value) for value in (west - x, south - y, east - x, north - y)] == pytest.approx([0, 0, 260, 80], abs=2), "the ten first, and the place"


def test_what_the_dashboard_carries_fits_its_page():
    """A dashboard's page holds what its tiles draw, up to 25 MB, on the longest
    time that **Day and hours** offers here too. The layers of the Python nodes
    are weighed. The raster holds two measures of 32 bits a square. A row of a
    bench at a step is under 600 bytes, and one with a shape under 3 kB."""
    from utk_curio.backend.app.projects.dashboard_payload import DEFAULT_PAYLOAD_LIMIT_BYTES

    layers = ["city-buildings", "the-park", "nearby-streets", "park-benches", "around-the-park", "nearby-buildings", "day-and-hours"]
    size = sum(len(made(node_id).to_json()) for node_id in layers)
    west, south, east, north = made("the-park").to_crs(32618).total_bounds
    squares = (east - west) / 2 * (north - south) / 2
    drawn = 47 * 12 * 7 * 600 + (len(made("nearby-streets")) + 47 + 74 + 40) * 3000
    assert size + squares * 2 * 4 * 4 / 3 + drawn < DEFAULT_PAYLOAD_LIMIT_BYTES / 3


def test_day_and_hours_takes_a_week_and_no_longer():
    """The chart of the benches gets a row for each bench, day and step. The
    widgets are the package's own, so a longer time can be picked, and the node
    then says what to pick."""
    week = made("day-and-hours", period="From the first day", days=7)
    assert (week["day"].nunique(), len(week)) == (7, 84)
    for longer in ({"period": "Whole year"}, {"period": "From the first day", "days": 8}):
        with pytest.raises(ValueError, match="up to 7 with From the first day"):
            made("day-and-hours", **longer)
