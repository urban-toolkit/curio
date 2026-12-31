"""Example 47, the shade of seven towers on Central Park, without a browser.

``docs/examples/47-central-park-tower-shadows.json`` is the study of Shadow
Accrual Maps with the nodes of the Shade package, which compute on a graphics
card, so what they give is ``test_frontend/test_shadow_accrual_e2e.py``'s. That
package's own tests hold it to the recorded run of Autark's page of the paper
(``test_frontend/test_shade_nodes_e2e.py``). Here:

- only the nodes that load know the city, and each Shade node is the package's;
- the towers go whole and come back half as tall, with the floor area they had;
- the nodes that add up, compare and weigh do so on a small made-up ground in
  São Paulo whose answers are worked out by hand, their code unchanged;
- exact rays through the same buildings give the walkthrough's answer.

The libraries are imported inside the tests.
"""

from __future__ import annotations

import importlib.util
import json
import math
import re

import pytest

from utk_curio.backend.tests._support.shadow_accrual import EXAMPLE, FLOW, GAINED, NODES, PARK, REPO, SAO_PAULO, SCENARIOS, STREETS, feeds, gained_by_rays, made, run

#: The nodes that load: the city and its buildings, the ground and its clock, what a person draws on this city's map, and
#: in which months its shade is welcome.
LOADING = {"city-ground", "city-buildings", "city-layers", "the-area", "study-area", "month-weights", "without-proposal", "half-proposal"}
SHADE = {node_id: node for node_id, node in NODES.items() if node["type"].startswith("curio.shade/")}
TOWERS = ["relation/14745244", "way/261504064", "relation/15578644", "way/261504062", "way/260283692", "way/636639123", "way/265345788"]


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def test_the_builder_writes_the_shipped_example():
    spec = importlib.util.spec_from_file_location("_scripts_build_example_shadow_accrual", REPO / "scripts" / "build_example_shadow_accrual.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    assert json.dumps(builder.build(), indent=2, ensure_ascii=False) + "\n" == EXAMPLE.read_text(encoding="utf-8")


def test_the_loading_nodes_alone_know_the_city():
    """The city, the park, a tower, the file, the clock, and any coordinate or system of that place. The note says what is
    asked, so it names the park."""
    names = re.compile(r"Central Park|Manhattan|New.York|57th|osm\.pbf|America/|EPSG:(?!4326)|32618|\b58[5-7]\d{3}\b|\b451\d{4}\b|-73\.|40\.7|(?:way|relation)/\d")
    knows = {node_id for node_id, node in NODES.items() if names.search(json.dumps([node["title"], node["content"], node["metadata"]]))}
    # Filling in heights and weighing months name no place, but what they give is this city's: another one changes them.
    assert knows == LOADING - {"city-layers", "month-weights"} | {"the-question"}


def test_the_days_and_the_hours_are_set_once_for_the_three_scenarios():
    says = re.compile(r"November|December|\b20\d\d\b|\b\d\d:\d\d\b|\b[1-9] ?[AP]M")
    others = {node_id: says.findall(node["content"]) for node_id, node in NODES.items() if node_id != "the-question"}
    assert not {node_id: found for node_id, found in others.items() if found}
    measured = ["without-shade", "built-shade", "half-shade", "shade-on-buildings", "who-casts-it"]
    assert all(feeds(node_id)[1] == "days-and-hours" for node_id in measured)
    assert feeds("shade-each-month")[1] == "twelve-months"


def test_each_shade_node_is_the_packages_own():
    """Its code and its widgets as the package has them, with values picked in the widgets and, where a circle brings the
    study area beside the ground, the layer's name in its chip, as the package's README says to."""
    manifest = json.loads((REPO / "packages" / "curio.shade@1" / "manifest.json").read_text(encoding="utf-8"))
    templates = {f"curio.shade/{template['id']}": template for template in manifest["templates"]}
    for node_id, node in SHADE.items():
        template = templates[node["type"]]
        source = (REPO / "packages" / "curio.shade@1" / template["source"]).read_text(encoding="utf-8")
        drawn = node["content"].count("[!! input_2:study_area !!]")
        assert drawn == (feeds(node_id)[-1] == "study-area"), node_id
        assert node["content"].replace("[!! input_2:study_area !!]", "[!! input_2 !!]") == source, node_id
        assert [{key: value for key, value in widget.items() if key != "value"} for widget in node["metadata"]["widgets"]] == template["widgets"], node_id


def test_the_scenarios_differ_in_the_towers_alone():
    """One Measure Shade three times over, and before it nothing but what is done to the towers."""
    one, *others = (NODES[node_id] for node_id in ("without-shade", "built-shade", "half-shade"))
    for other in others:
        assert (other["content"], other["metadata"]) == (one["content"], one["metadata"])
    assert [feeds(node_id)[0] for node_id in ("without-shade", "built-shade", "half-shade")] == list(SCENARIOS.values())
    boxes = {scenario["name"]: scenario["nodes"] for scenario in FLOW["scenarios"]}
    assert boxes == {
        "Without the seven towers": ["without-proposal", "without-city", "without-shade"],
        "As built": ["built-shade", "buildings-on-the-area", "shade-on-buildings", "what-to-show", "shade-map"],
        "Half as tall": ["half-proposal", "half-city", "half-tower", "half-shade"],
    }
    # Run scenario runs a scenario's own nodes, so what one scenario alone feeds is in its box.
    fed_by_one = {node_id for node_id in NODES for box in boxes.values()
                  if feeds(node_id) and node_id not in box and any(source in box for source in feeds(node_id))
                  and not any(source in other for other in boxes.values() if other is not box for source in feeds(node_id))}
    assert not fed_by_one
    # The measure's color scale and what a cell must have to be drawn are the same code before both maps that use them.
    assert NODES["what-to-show"]["content"] == NODES["what-changed"]["content"]


# ---------------------------------------------------------------------------
# The city
# ---------------------------------------------------------------------------

def test_every_piece_of_a_building_has_a_height():
    """155 of the 13,832 pieces have none in the extract. Each building's estimate is its own, the same at every run, and
    within a quarter of the mean of the others."""
    loaded, filled = made("city-buildings"), made("city-layers")
    assert (len(loaded), loaded["building_id"].nunique(), int(loaded["height"].isna().sum())) == (13832, 9787, 155)
    assert filled["height"].notna().all() and (filled["height"] > filled["min_height"]).all()
    known = loaded["height"].notna()
    assert (filled.loc[known, "height"] == loaded.loc[known, "height"]).all()
    estimated = filled[~known]
    assert set(estimated["height_from"]) == {"estimated"} and set(filled.loc[known, "height_from"]) == {"mapped", "levels"}
    mean = loaded[known].groupby("building_id")["height"].max().mean()
    thick = estimated["height"] - estimated["min_height"].where(estimated["min_height"] >= estimated["height"] / 2, 0)
    assert thick.between(0.75 * mean - 0.1, 1.25 * mean + 0.1).all()
    assert estimated.groupby("building_id")["height"].nunique().max() == 1 and estimated["height"].nunique() > 50
    assert run("city-layers", loaded)["height"].equals(filled["height"])
    assert filled.metadata == {"layerType": "buildings"}


def test_the_towers_go_whole_and_nothing_goes_with_them():
    city, without = made("city-layers"), made("without-proposal")
    assert set(city["building_id"]) - set(without["building_id"]) == set(TOWERS)
    assert len(city) - len(without) == 75
    # The part of the tallest that hangs over its neighbor, from 89 m up, is the tower's own.
    tallest = city[city["building_id"] == TOWERS[0]]
    assert (tallest["min_height"] == 89).sum() == 4 and tallest["height"].max() == 472
    # What is left is what was there, to the last corner.
    kept = city[~city["building_id"].isin(TOWERS)].reset_index(drop=True)
    assert kept.geometry.reset_index(drop=True).geom_equals_exact(without.geometry.reset_index(drop=True), 1e-9).all()


def test_each_tower_comes_back_half_as_tall_with_the_floor_area_it_had():
    """All seven, though the Map Editor leaves out an outline it cannot draw. Each stands on the ground, at half the height
    of the tower it stands for, and holds as much."""
    import numpy as np
    import shapely

    city, again = made("city-layers").to_crs(32618), made("half-proposal").to_crs(32618)
    drawn = again[again["building_id"].astype(str).str.startswith("drawn/")]
    assert drawn["building_id"].tolist() == [f"drawn/{number}" for number in range(1, 8)]
    # The base of a drawn outline is empty, as the Map Editor leaves it, and Shade reads that as the ground.
    assert drawn["min_height"].isna().all() and drawn.geometry.is_valid.all()
    for tower, (_, half) in zip(TOWERS, drawn.iterrows()):
        pieces = city[city["building_id"] == tower]
        top = pieces["height"].max()
        assert half["height"] == pytest.approx(top / 2, abs=0.06), tower
        edges = np.unique(pieces[["min_height", "height"]].to_numpy())
        volume = sum(shapely.union_all(pieces.geometry[(pieces["min_height"] <= low) & (pieces["height"] >= high)].values).area * (high - low)
                     for low, high in zip(edges, edges[1:]))
        assert half.geometry.area * half["height"] == pytest.approx(volume, rel=0.005), tower


def test_the_tallest_ones_blocks_come_from_stack_blocks():
    """It alone is marked, so the other six pass as they are, and its block is as high as the outline says."""
    again, built = made("half-proposal"), made("half-tower")
    assert again.loc[again["design"] == 1, "building_id"].tolist() == ["drawn/1"]
    blocks = built[built["design_block"].notna()]
    assert blocks["building_id"].tolist() == ["drawn/1"]
    assert (blocks["min_height"].iloc[0], blocks["height"].iloc[0]) == (0, again.loc[again["design"] == 1, "height"].iloc[0]) == (0, 236)
    assert len(built) == len(again)


# ---------------------------------------------------------------------------
# What is added up, on a ground worked out by hand
# ---------------------------------------------------------------------------

#: São Paulo's zone, and a corner by Praça da República.
ZONE, HERE = 32723, (331900, 7394900)


def _ground(tmp_path, name: str, bands: dict, tolerance: str = "2", side: int = 100):
    """A raster as Measure Shade hands one on: a band for each measure, named, over cells of *side* meters in São Paulo."""
    import numpy as np
    import rasterio

    (x, y), (rows, cols) = HERE, np.shape(next(iter(bands.values())))
    path = tmp_path / f"{name}.tif"
    with rasterio.open(path, "w", driver="GTiff", width=cols, height=rows, count=len(bands), dtype="float32", crs=ZONE, nodata=float("nan"),
                       transform=rasterio.transform.from_origin(x, y + rows * side, side, side)) as raster:
        for number, (band, values) in enumerate(bands.items(), start=1):
            raster.write(np.array(values, "float32"), number)
            raster.set_band_description(number, band)
        raster.update_tags(sun_tolerance=tolerance)
    return rasterio.open(path)


def _shade(tmp_path, name: str, minutes, **more):
    """One of *minutes* a day of 480, with a longest unbroken shade of half of it. None is a cell under a building."""
    import numpy as np

    minutes = np.array(minutes, float)
    return _ground(tmp_path, name, {"shade_minutes": minutes, "longest_shade_minutes": minutes / 2, "shade_share": minutes / 480}, **more)


def _cells(raster) -> list[list]:
    """The first band of a raster in whole numbers, None in a cell with no value."""
    return [[None if math.isnan(value) else round(float(value)) for value in row] for row in raster.read(1)]


def _parks():
    """Two study areas, of two and one cells, in degrees, one of them named by a number."""
    import geopandas as gpd
    from shapely.geometry import box

    x, y = HERE
    return gpd.GeoDataFrame({"name": ["North Lawn", 7]}, geometry=[box(x, y + 100, x + 200, y + 200), box(x, y, x + 100, y + 100)], crs=ZONE).to_crs(4326)


NO = None
#: Six cells of a hectare each, two rows of three, and what they get in each scenario.
CELLS = {"Without the towers": [[0, 48, 480], [240, NO, 96]], "As built": [[48, 144, 480], [240, 96, 96]], "Half as tall": [[31, 48, NO], [200, NO, 96]]}


@pytest.fixture
def sao_paulo(tmp_path):
    return {name: _shade(tmp_path, name.replace(" ", "-"), minutes) for name, minutes in CELLS.items()}


def test_the_shade_of_each_area_and_of_the_rest_counts_open_ground_alone(sao_paulo):
    table = run("study-area-shade", _parks(), *sao_paulo.values())["scenarios"]
    told = table.drop(columns="geometry").to_dict("records")
    keys = ("area", "scenario", "open_ground_ha", "shade_ha", "mean_minutes", "most_minutes")
    assert [tuple(row[key] for key in keys) for row in told] == [
        ("North Lawn", "Without the towers", 2, 0.1, 24, 48), (7, "Without the towers", 1, 0.5, 240, 240), (STREETS, "Without the towers", 2, 1.2, 288, 480),
        ("North Lawn", "As built", 2, 0.4, 96, 144), (7, "As built", 1, 0.5, 240, 240), (STREETS, "As built", 3, 1.4, 224, 480),
        ("North Lawn", "Half as tall", 2, 0.2, 39.5, 48), (7, "Half as tall", 1, 0.4, 200, 200), (STREETS, "Half as tall", 1, 0.2, 96, 96),
    ]
    assert table["number"].tolist() == [1, 1, 1, 2, 2, 2, 3, 3, 3]
    assert table.geometry.isna().tolist() == [False, False, True] * 3


def test_a_change_counts_each_area_and_the_cells_that_both_scenarios_leave_open(sao_paulo):
    """North Lawn gains 48 and 96 minutes of 480, so 0.3 ha of shade, both past 30 and one past 60. The middle cell of the
    second row is open in one scenario alone, so it has no change."""
    areas = run("study-area-shade", _parks(), *sao_paulo.values())
    change = run("change-in-shade", areas, *sao_paulo.values())
    assert [tuple(row) for row in change["changes"].itertuples(index=False)] == [
        ("North Lawn", "Without the towers", "As built", 0.3, 0, 0.3, 2, 1, 72, 96),
        (7, "Without the towers", "As built", 0, 0, 0, 0, 0, 0, 0),
        (STREETS, "Without the towers", "As built", 0, 0, 0, 0, 0, 0, 0),
    ]
    raster = change["shade"]
    assert raster.descriptions == ("shade_minutes", "longest_shade_minutes", "shade_share")
    assert _cells(raster) == [[48, 96, 0], [0, None, 0]]
    assert round(float(raster.read(2)[0, 1])) == 48

    # Two others by their numbers, where shade goes as well as comes.
    back = run("change-in-shade", areas, *sao_paulo.values(), before=2, after=3)["changes"]
    assert back["from"].unique().tolist() == ["As built"] and back["to"].unique().tolist() == ["Half as tall"]
    lawn, seven, _rest = back.itertuples(index=False)
    assert (lawn.added_ha, lawn.removed_ha, lawn.in_all_ha, lawn.past_30_minutes_ha) == (0, 0.2, -0.2, 0)
    assert (seven.removed_ha, seven.mean_minutes) == (0.1, -40)


def test_a_change_refuses_scenarios_that_were_not_measured_alike(sao_paulo, tmp_path):
    areas = run("study-area-shade", _parks(), *sao_paulo.values())
    one, _, three = sao_paulo.values()
    finer = _shade(tmp_path, "finer", CELLS["As built"], tolerance="5")
    with pytest.raises(ValueError, match="the same Sun directions as one within"):
        run("change-in-shade", areas, one, finer, three)
    smaller = _shade(tmp_path, "smaller", CELLS["As built"], side=50)
    with pytest.raises(ValueError, match="the same area and spacing"):
        run("change-in-shade", areas, one, smaller, three)


def test_areas_drawn_by_hand_are_told_apart_by_their_names(sao_paulo):
    """Two shapes with one name are one area, a shape with no name gets one, areas that take all the ground leave no rest,
    and an area drawn beside the ground that was measured is said by its name."""
    import geopandas as gpd
    from shapely.geometry import box

    def told(*areas):
        x, y = HERE
        shapes = [box(x + left, y + low, x + right, y + high) for _name, left, low, right, high in areas]
        drawn = gpd.GeoDataFrame({"name": [name for name, *_ in areas]}, geometry=shapes, crs=ZONE)
        given = run("study-area-shade", drawn, *sao_paulo.values())
        table, change = given["scenarios"], run("change-in-shade", given, *sao_paulo.values())["changes"]
        assert change["area"].tolist() == table.loc[table["number"] == 1, "area"].tolist()
        return [(row.area, row.open_ground_ha) for row in table[table["number"] == 2].itertuples()]

    assert told(("Lawn", 0, 100, 100, 200), ("Lawn", 200, 100, 300, 200), (None, 0, 0, 100, 100)) == [("Lawn", 2), ("Another area", 1), (STREETS, 3)]
    assert told(("All of it", 0, 0, 300, 200)) == [("All of it", 6)]
    with pytest.raises(ValueError, match="Far away holds none of the open ground that was measured"):
        told(("Lawn", 0, 100, 100, 200), ("Far away", 900, 900, 1000, 1000))


def test_a_scenario_with_no_name_is_said(sao_paulo):
    with pytest.raises(ValueError, match="there are 3, and 2 names"):
        run("study-area-shade", _parks(), *sao_paulo.values(), names=["One", "Two"])


def test_what_a_map_shows_is_one_measure_on_the_ground_and_on_the_buildings(sao_paulo):
    """And with nothing on the ground under the least minutes, whichever way they changed."""
    import geopandas as gpd
    from shapely.geometry import box

    buildings = gpd.GeoDataFrame({"building_id": ["a"], "shade_minutes": [300.0], "longest_shade_minutes": [90.0], "minutes": [15]}, geometry=[box(0, 0, 1, 1)], crs=ZONE)
    shown = run("what-to-show", sao_paulo["As built"], buildings, measure="Continuous", least=45)
    assert shown["ground"].descriptions == ("minutes",)
    assert _cells(shown["ground"]) == [[None, 72, 240], [120, 48, 48]]
    assert shown["buildings"]["minutes"].tolist() == [90] and shown["buildings"].metadata == {"layerType": "buildings"}
    assert run("what-to-show", sao_paulo["As built"], buildings)["buildings"]["minutes"].tolist() == [300]

    # The same node after a change, with no buildings on its second circle.
    areas = run("study-area-shade", _parks(), *sao_paulo.values())
    change = run("change-in-shade", areas, *sao_paulo.values(), before=2, after=3)
    shown = run("what-changed", change, least=40)
    assert list(shown) == ["ground"]
    assert _cells(shown["ground"]) == [[None, -96, None], [-40, None, None]]


def test_the_months_are_added_up_and_weighed(tmp_path):
    """Two cells of a hectare. In the south the shade is long in June, where a weight says it is not welcome."""
    import pandas as pd

    share = {month: 0.8 if month in (5, 6, 7) else 0.2 for month in range(1, 13)}
    # The bands of a raster by month come in the order of the steps, which need not be January's first.
    shade = _ground(tmp_path, "months", {f"shade_share_{month}": [[share[month], NO, share[month] / 2]] for month in (*range(7, 13), *range(1, 7))})
    weights = run("month-weights", weights=[1, 1, 0.5, 0, -0.5, -1, -1, -1, -0.5, 0, 0.5, 1])
    table = run("month-by-month", shade, weights)
    assert table["month"].tolist() == list(range(1, 13)) and table["name"].tolist()[:2] == ["Jan", "Feb"]
    assert table["shade_ha"].tolist() == [0.3] * 4 + [1.2] * 3 + [0.3] * 5
    assert table.loc[table["month"] == 6, "weighted_ha"].item() == -1.2
    assert isinstance(table, pd.DataFrame)

    score = run("score-by-weight", shade, weights)
    assert score.descriptions == ("score",)
    whole = sum(share[month] * weight for month, weight in zip(range(1, 13), weights["weight"]))
    assert [round(float(value), 4) for value in score.read(1)[0]][::2] == [round(whole, 4), round(whole / 2, 4)]
    assert math.isnan(score.read(1)[0, 1]), "a cell under a building has no score"


def test_weights_are_twelve_and_end_at_one():
    assert run("month-weights", weights=[2] * 6 + [-3] * 6)["weight"].tolist() == [1] * 6 + [-1] * 6
    with pytest.raises(ValueError, match="there are 11"):
        run("month-weights", weights=[0] * 11)


def test_another_city_goes_through_the_nodes_before_the_shade():
    """A made-up street in São Paulo, its ids whole numbers, one height missing and one raised piece, by its own clock."""
    import geopandas as gpd
    from shapely.geometry import box

    x, y = HERE
    town = gpd.GeoDataFrame({
        "building_id": [1, 1, 2, 3], "height": [80.0, 12.0, None, 30.0], "min_height": [0.0, 0.0, 0.0, 20.0], "height_from": ["mapped", "mapped", None, "levels"],
    }, geometry=[box(x, y, x + 20, y + 20), box(x + 20, y, x + 60, y + 20), box(x + 80, y, x + 90, y + 20), box(x + 900, y, x + 920, y + 20)], crs=ZONE)
    filled = run("city-layers", town)
    # 80 m and 30 m, a building each: a mean of 55, moved by at most a quarter of it, which is less than their deviation of 25.
    assert 41.2 <= filled["height"].iloc[2] <= 68.8 and filled["height_from"].tolist() == ["mapped", "mapped", "estimated", "levels"]

    area = gpd.GeoDataFrame({"name": ["area"], "time_zone": ["America/Sao_Paulo"]}, geometry=[box(x - 50, y - 50, x + 10, y + 100)], crs=ZONE)
    assert run("buildings-on-the-area", filled, area)["building_id"].tolist() == [1, 1], "a building that reaches in keeps each of its pieces"
    steps = run("days-and-hours", area)
    assert (steps["counted_from"].iloc[0], len(steps)) == ("8:00 AM UTC-03", 1952)
    year = run("twelve-months", area)
    assert (year["day"].nunique(), sorted(year["month"].unique())) == (365, list(range(1, 13)))


def test_a_dense_part_of_another_city_goes_through_them_too():
    """The real blocks around Praça da República, where buildings stand wall to wall: 897 of them, nine with no height."""
    import geopandas as gpd
    from shapely.geometry import box

    loaded = run("city-buildings", extract=str(SAO_PAULO))
    assert (len(loaded), loaded["building_id"].nunique(), int(loaded["height"].isna().sum())) == (930, 897, 9)
    filled, known = run("city-layers", loaded), loaded["height"].notna()
    mean = loaded[known].groupby("building_id")["height"].max().mean()
    assert filled.loc[~known, "height"].between(0.75 * mean - 0.1, 1.25 * mean + 0.1).all() and filled.loc[~known, "height"].nunique() == 9
    assert (filled.loc[known, "height"] == loaded.loc[known, "height"]).all() and (filled["height_from"] == "estimated").sum() == 9

    square = gpd.GeoDataFrame({"name": ["Praça da República"], "time_zone": ["America/Sao_Paulo"]}, geometry=[box(-46.6440, -23.5445, -46.6415, -23.5425)], crs=4326).to_crs(ZONE)
    reach_in = set(filled.loc[filled.to_crs(ZONE).intersects(square.union_all()), "building_id"])
    on = run("buildings-on-the-area", filled, square)
    assert len(reach_in) == 53 and set(on["building_id"]) == reach_in and len(on) == filled["building_id"].isin(reach_in).sum() == 57


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------

def test_november_and_december_from_eight_to_four():
    steps = made("days-and-hours")
    assert (len(steps), steps["day"].iloc[0], steps["day"].iloc[-1]) == (1952, "2026-11-01", "2026-12-31")
    assert (set(steps["counted_from"]), set(steps["counted_to"])) == ({"8:00 AM EST"}, {"4:00 PM EST"})


@pytest.mark.parametrize("scenario", ["As built", "Half as tall"])
def test_exact_rays_give_the_walkthroughs_answer(scenario):
    """From one cell in a hundred of the park and one day in twelve, by a way of its own. So few cells can miss the hectares
    past 30 minutes by two or three. What they show is that the towers as built take far more."""
    past_30, past_60 = gained_by_rays(scenario, "2026-11-01", every=10, days=12)
    told_30, told_60 = GAINED[("2026-11-01", PARK, scenario)]
    assert past_30 == pytest.approx(told_30, abs=3) and past_60 == pytest.approx(told_60, abs=1.2)


def test_the_walkthrough_tells_these_numbers():
    text = " ".join(EXAMPLE.with_suffix(".md").read_text(encoding="utf-8").split())
    for (first_day, where, scenario), hectares in GAINED.items():
        for value in hectares:
            assert f"{value} ha" in text or f"| {value} |" in text, (first_day, where, scenario, value)


def test_what_the_dashboard_carries_fits_its_page():
    """A dashboard's page holds what its tiles draw, up to 25 MB, by the server's own rule. What a graphics card measures is
    weighed by its cells, 32 bits each in base64, and by its buildings, each with its shape and its pieces under 1.3 kB."""
    from utk_curio.backend.app.projects.dashboard_payload import DEFAULT_PAYLOAD_LIMIT_BYTES, dashboard_source_node_ids

    west, south, east, north = made("the-area").total_bounds
    raster = (east - west) / 4 * (north - south) / 4 * 4 * 4 / 3
    weighs = {
        **dict.fromkeys(("the-area", "study-area", "study-area-shade", "change-in-shade", "month-by-month"), 100_000),
        "city-ground": 1_000_000,  # the parks, the water and the streets
        "what-to-show": raster + made("buildings-on-the-area")["building_id"].nunique() * 1300,
        "what-changed": raster, "score-by-weight": raster,  # the score's cells are wider
        "who-casts-it": 1000 * 1300,
    }
    # The controls among the tiles bring none of their inputs: the shade of each scenario, and the shaded buildings.
    assert dashboard_source_node_ids({"dataflow": FLOW}) == set(weighs)
    assert sum(weighs.values()) < DEFAULT_PAYLOAD_LIMIT_BYTES * 0.6
