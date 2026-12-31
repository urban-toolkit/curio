"""Example 46 and the dataflow that makes its streets: the files the builder writes, the nodes that compute against what the
original gives for the same data (``_support/urbane.py``), and another city, São Paulo, through every one of them.

What the graphics card does, and what a person does, are ``test_frontend/test_urbane_e2e.py``'s.
"""
from __future__ import annotations

import importlib.util
import json
import re
from functools import lru_cache

import pytest

from utk_curio.backend.tests._support.osm_pbf import read_pbf
from utk_curio.backend.tests._support.urbane import (
    EXAMPLE,
    FLOW,
    KINDS,
    METERS,
    NODES,
    REPO,
    RESTAURANTS_LEFT_OUT,
    SAO_PAULO,
    SITE,
    SMALL,
    SMALL_FLOW,
    SMALL_NODES,
    feeds,
    no_points_of_ones_own,
    of_the_original,
    original,
    run,
    streets_of_the_original,
)

#: The nodes that know the city: what loads, the neighborhood opened first, the site picked on its map, and the lot's two
#: designs, whose sizes are those of the paper's.
CITY = {"city-ground", "city-buildings", "indicators", "street-sky", "picked-buildings", "tower-site"}


# ---------------------------------------------------------------------------
# The files
# ---------------------------------------------------------------------------

def test_the_builder_writes_both_shipped_dataflows():
    spec = importlib.util.spec_from_file_location("_scripts_build_example_urbane", REPO / "scripts" / "build_example_urbane.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    for path, made in ((EXAMPLE, builder.urbane), (SMALL, builder.small)):
        assert json.dumps(made(), indent=2, ensure_ascii=False) + "\n" == path.read_text(encoding="utf-8"), path.name


def test_the_loading_nodes_and_what_a_person_picks_alone_know_the_city():
    names = re.compile(r"Manhattan|New.York|Financial|Greenwich|World Trade|osm\.pbf|data\.nyc|EPSG|32618|-7[34]\.|40\.7|(?:way|relation)/\d", re.I)

    def knows(nodes: dict) -> set[str]:
        said = {node_id: json.dumps([node["content"], (node.get("metadata") or {}).get("widgets")]) for node_id, node in nodes.items()}
        return {node_id for node_id, text in said.items() if names.search(text)}

    assert knows(NODES) - {"the-question"} == CITY
    assert knows(SMALL_NODES) == {"city-ground", "city-buildings"}


def test_both_designs_are_the_same_nodes_but_for_their_blocks():
    for part in ("impact", "changes"):
        one, other = NODES[f"wide-{part}"], NODES[f"slender-{part}"]
        assert (one["content"], one["metadata"]) == (other["content"], other["metadata"])
    one, other = NODES["wide-tower"], NODES["slender-tower"]
    differ = {a["name"] for a, b in zip(one["metadata"]["widgets"], other["metadata"]["widgets"]) if a != b}
    assert one["content"] == other["content"] and differ == {"heights", "widths", "depths"}
    values = {widget["name"]: widget.get("value") for widget in one["metadata"]["widgets"]}
    assert values["floor_area"] == round(220_000 * 0.3048**2)
    assert [scenario["nodes"] for scenario in FLOW["scenarios"]] == [[f"{key}-tower", f"{key}-impact", f"{key}-changes"] for key in ("wide", "slender")]


def test_each_menu_lists_what_the_node_above_it_hands_on():
    """A menu that names an input reads a list that input's node returns, so it follows whatever city is loaded."""
    menus = {(node_id, widget["name"]): widget["options"]["choicesFrom"] for node_id, node in NODES.items()
             for widget in (node.get("metadata") or {}).get("widgets") or [] if "choicesFrom" in (widget.get("options") or {})}
    assert menus == {
        ("neighborhood-score", "shown"): "input_0.kinds", ("building-score", "shown"): "input_0.kinds", ("point-density", "kind"): "input_2.point_kinds",
        ("picked-buildings", "neighborhood"): "input_1.names", ("around-the-landmark", "landmark"): "input_1.tallest",
    }
    returned = {}
    for (node_id, _name), source in menus.items():
        circle, key = source.split(".")
        returned.setdefault(feeds(FLOW, node_id)[int(circle[6:])], set()).add(key)
    assert returned == {"neighborhood-measures": {"kinds", "point_kinds", "names"}, "building-measures": {"kinds", "tallest"}}
    for node_id, keys in returned.items():
        assert all(f'"{key}": [' in NODES[node_id]["content"] for key in keys), node_id


def test_what_the_dashboard_carries_fits_its_page():
    """A dashboard's page holds what its tiles draw, up to 25 MB, by the server's own rule. A run in the Financial District gives
    each of these the size it has here, and the visitor's test in ``test_urbane_e2e.py`` weighs the page itself."""
    from utk_curio.backend.app.projects.dashboard_payload import DEFAULT_PAYLOAD_LIMIT_BYTES, dashboard_source_node_ids

    weighs = {
        **dict.fromkeys(("city-ground", "measure-weights", "design-changes"), 50_000), "point-density": 500_000,
        **dict.fromkeys(("neighborhood-measures", "neighborhood-score"), 350_000),
        # Its two menus read their lists on Building measures, and the map its streets.
        "building-measures": 3_500_000, "building-score": 3_000_000, **dict.fromkeys(("wide-impact", "slender-impact"), 4_100_000),
    }
    # What reaches a control alone, all of Manhattan's buildings and points among it, is saved and stays off the page.
    assert dashboard_source_node_ids({"dataflow": FLOW}) == set(weighs)
    assert sum(weighs.values()) < DEFAULT_PAYLOAD_LIMIT_BYTES * 0.75


def test_each_map_loads_first_a_layer_around_all_it_draws():
    """A map cuts its layers to the box of the first one, and a building on a pier can stand past the streets."""
    first = {node_id: document["map"]["layerRefs"][0]["dataRef"] for node_id, node in NODES.items()
             if node["type"] == "curio.builtin/autk-grammar" and "map" in (document := json.loads(re.sub(r": \[!! \w+ !!\]", ": 0", node["content"])))}
    assert first == {**dict.fromkeys(("neighborhood-map", "density-map"), "city_surface"), **dict.fromkeys(("building-map", "existing"), "edge"), **dict.fromkeys(("wide-changes", "slender-changes"), "around_the_site")}


def test_new_weights_and_another_color_measure_no_tower_again():
    """The views and the sky are measured by the graphics card of whoever asks, a visitor of the dashboard too. So what
    follows the weights, or the measure on a map, is drawn and nothing more."""
    below = {node_id: {edge["target"] for edge in FLOW["edges"] if edge["source"] == node_id and edge.get("type") != "Interaction"} for node_id in NODES}
    follow, reached = ["measure-weights", "neighborhood-score", "building-score", "point-density"], set()
    while follow:
        new = below[follow.pop()] - reached
        reached |= new
        follow += new
    assert reached == {"neighborhood-score", "building-score", "measures-chart", "neighborhood-map", "neighborhood-table", "neighborhood-ranking", "density-map", "building-map", "building-table", "landmarks"}
    assert {"wide-impact", "slender-impact"} <= below["view-cameras"] & below["tower-site"]


# ---------------------------------------------------------------------------
# Against the original
# ---------------------------------------------------------------------------

def test_the_neighborhoods_get_the_originals_counts_and_its_sky():
    """Eight of its 38, with its points and its streets, counted whole as it counts them."""
    made = run(NODES["neighborhood-measures"], of_the_original(), streets_of_the_original(), no_points_of_ones_own(), per_area=False)
    mine = made["areas"].set_index("area_id")
    theirs = original("neighborhoods").set_index("area_id").loc[mine.index]
    for kind in KINDS:
        left_out = [RESTAURANTS_LEFT_OUT.get(area, 0) if kind == "restaurants" else 0 for area in mine.index]
        assert mine[f"value_{kind}"].tolist() == (theirs[kind] + left_out).tolist(), kind
        least, most = mine[f"value_{kind}"].min(), mine[f"value_{kind}"].max()
        assert mine[f"measure_{kind}"].tolist() == pytest.approx(((mine[f"value_{kind}"] - least) / (most - least)).tolist()), kind
    assert mine["value_Sky"].tolist() == pytest.approx(theirs["sky"].tolist(), abs=1e-9)
    assert made["kinds"] == ["The score", *KINDS, "Sky"] and made["point_kinds"] == list(KINDS)

    # As the example opens, a count is per square kilometer.
    each = run(NODES["neighborhood-measures"], of_the_original(), streets_of_the_original(), no_points_of_ones_own())["areas"].set_index("area_id")
    assert each["value_tree"].tolist() == pytest.approx((theirs["tree"] / (original("areas").set_index("area_id").area / 1e6).loc[each.index]).tolist())
    assert each["value_Sky"].tolist() == mine["value_Sky"].tolist()


def test_the_neighborhoods_get_the_originals_scores():
    """All 38, from what it counted in them, by the weights as they open: an eighth each, less of arrests and of noise."""
    import geopandas as gpd
    import shapely

    counted = original("neighborhoods").rename(columns={"sky": "Sky"})
    columns = {"area_id": counted["area_id"], "name": counted["area_id"]}
    for kind in (*KINDS, "Sky"):
        least, most = counted[kind].min(), counted[kind].max()
        columns |= {f"value_{kind}": counted[kind], f"measure_{kind}": (counted[kind] - least) / (most - least)}
    areas = gpd.GeoDataFrame(columns, geometry=[shapely.Point(k * 100, 0).buffer(1) for k in range(len(counted))], crs=METERS)
    weights = run(NODES["measure-weights"], run(NODES["neighborhood-measures"], of_the_original(), streets_of_the_original(), no_points_of_ones_own()))
    assert weights.set_index("kind")["weight"].to_dict() == {kind: -0.125 if kind in ("arrest", "noise") else 0.125 for kind in (*KINDS, "Sky")}
    scored = run(NODES["neighborhood-score"], {"areas": areas}, weights)
    average, ranked = scored.iloc[0], scored.iloc[1:].set_index("area_id")
    theirs = counted.set_index("area_id")["score"]
    assert ranked["score"].to_dict() == pytest.approx(theirs.to_dict(), abs=1e-6)
    assert ranked.index.tolist() == theirs.sort_values(ascending=False).index.tolist() and ranked["rank"].tolist() == list(range(1, 39))
    assert average["name"] == "Average" and average["score"] == pytest.approx(theirs.mean(), abs=1e-6)


def test_the_buildings_get_the_originals_counts_and_its_sky():
    """Those of the Financial District whose shapes are in its scene: the points within 300 of its units of the middle of each."""
    scene, theirs = original("scene"), original("district").set_index("building_id")
    held = scene[(scene["layer"] == "around") & scene["building_id"].isin(theirs.index)]
    buildings = held[["building_id", "geometry"]].assign(part_id=range(len(held)), name=None, height=10.0, min_height=0.0).reset_index(drop=True)
    made = run(NODES["building-measures"], buildings, of_the_original(), streets_of_the_original(), no_points_of_ones_own(), reach=300)["buildings"]
    assert len(made) == len(buildings)
    mine = made.drop_duplicates("building_id").set_index("building_id")
    theirs = theirs.loc[mine.index]
    assert len(mine) == 296
    for kind in KINDS:
        off = mine[f"value_{kind}"] - theirs[kind]
        # The one restaurant it leaves out here is near 15 of them.
        assert off.value_counts().to_dict() == ({0: 281, 1: 15} if kind == "restaurants" else {0: 296}), kind
    assert mine["value_Sky"].tolist() == pytest.approx(theirs["sky"].tolist(), abs=1e-9)


def test_the_cameras_stand_where_the_originals_do():
    """Eight heights up the landmark, and the streets near the site, in the original's own scene."""
    import numpy as np
    import shapely

    scene = original("scene")
    around, landmark, pieces = (scene[scene["layer"] == layer].reset_index(drop=True) for layer in ("around", "landmark", "pieces"))
    around = around.assign(design=(around["building_id"] == SITE).astype(int))
    landmark = landmark.assign(name="One World Trade Center")
    streets = pieces.assign(piece_id=pieces["piece"], name=None)[["piece_id", "name", "geometry"]]
    made = run(NODES["view-cameras"], {"around": around, "landmark": landmark}, streets, near=2000)
    mine, theirs = (shapely.get_coordinates(rows.geometry, include_z=True) for rows in (made["eyes"], scene[scene["layer"] == "eyes"]))
    assert mine[:, 2].tolist() == pytest.approx(theirs[:, 2].tolist()) and mine[:, 2].tolist() == pytest.approx([41.7 + k * 50.6357 for k in range(8)], abs=0.01)
    # Its middle is 4 of its units off, by rounding: it adds up products of coordinates of seven digits, as here.
    largest = landmark.loc[landmark.area.idxmax()].geometry
    twice, x, y, corners = 0.0, 0.0, 0.0, shapely.get_coordinates(largest).tolist()
    for (x0, y0), (x1, y1) in zip(corners, corners[1:]):
        cross = x0 * y1 - x1 * y0
        twice, x, y = twice + cross, x + (x0 + x1) * cross, y + (y0 + y1) * cross
    assert theirs[0, :2].tolist() == pytest.approx([x / (3 * twice), y / (3 * twice)], abs=1e-6)
    assert mine[0, :2].tolist() == pytest.approx(list(largest.centroid.coords[0])) and 4 < np.hypot(*(mine - theirs)[0, :2]) < 4.5
    mine, theirs = (shapely.get_coordinates(rows.geometry, include_z=True) for rows in (made["places"], scene[scene["layer"] == "places"]))
    # It measures along a street in the zone's meters, and this one in its own units, which run alike over 100 m.
    assert mine.shape == theirs.shape == (219, 3) and np.abs(mine - theirs).max() < 0.05


# ---------------------------------------------------------------------------
# Another city: São Paulo, around Praça da República
# ---------------------------------------------------------------------------

ITALIA, COPAN = "relation/6259703", "way/8100248"
#: What is around Edifício Itália, by its kind, its value, and how far east and north of the building's middle it is, in meters.
AROUND_ITALIA = [
    *(("Cafes", None, *at) for at in ((0, 30), (0, 60), (0, 95), (0, 140), (170, 0))), *(("Crashes", None, *at) for at in ((20, 0), (-90, 0), (-130, 0))),
    ("Rents", 40, 10, 10), ("Rents", 60, -20, 20), ("Rents", 110, 0, -200), ("Rents", 90, 180, 10), ("Seats", 12, 0, 30), ("Seats", 8, 0, 140),
]
#: The kinds of ways that Autark's loader takes for roads.
ROADS = re.compile("(trunk|primary|secondary|tertiary|residential|service|unclassified)(_link)?")
OWN_CSV = "\n".join(["Longitude,Latitude,seats", "-46.6437,-23.5452,10", "-46.6438,-23.5453,30", "-46.6437,-23.5453,"])


@lru_cache(maxsize=None)
def sao_paulo() -> dict:
    """What the loading nodes would hand on for it: its ground, its streets and its buildings from OpenStreetMap, all of them
    real, with two neighborhoods, West and East of a line 150 m east of Edifício Itália, and things of other kinds in them."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    buildings = run(NODES["city-buildings"], extract=str(SAO_PAULO))
    zone = buildings.estimate_utm_crs()
    x, y = shapely.centroid(shapely.geometrycollections(buildings[buildings["building_id"] == ITALIA].to_crs(zone).geometry.values)).coords[0]
    data = read_pbf(SAO_PAULO)
    south, west, north, east = data.box
    ground = gpd.GeoDataFrame(geometry=[shapely.box(west, south, east, north)], crs=4326)
    left, low, right, high = ground.to_crs(zone).total_bounds
    lines = [(number, tags, shapely.LineString([data.nodes[ref][:2] for ref in refs])) for number, (refs, tags) in data.ways.items() if "highway" in tags]

    def streets(wanted):
        held = [(number, tags, line) for number, tags, line in lines if wanted(tags["highway"])]
        return gpd.GeoDataFrame({"osm_id": [number for number, *_ in held], "name": [tags.get("name") for _, tags, _ in held], "highway": [tags["highway"] for _, tags, _ in held]},
                                geometry=[line for *_, line in held], crs=4326)

    measures = [("Cafes", "Cafes, 2026", "cafes", "count", "more"), ("Crashes", "Crashes, 2026", "crashes", "count", "less"), ("Rents", "Mean rent", "R$", "mean", "less"),
                ("Seats", "Seats in cafes", "seats", "sum", None)]
    return {
        "city": {"city_surface": ground, "city_roads": streets(ROADS.fullmatch), "city_walked_polylines": streets("pedestrian".__eq__)},
        "buildings": buildings, "middle": (x, y), "zone": zone,
        "data": {
            "areas": gpd.GeoDataFrame({"area_id": ["W", "E"], "name": ["West", "East"]}, geometry=[shapely.box(left, low, x + 150, high), shapely.box(x + 150, low, right, high)], crs=zone).to_crs(4326),
            "points": gpd.GeoDataFrame({"kind": [kind for kind, *_ in AROUND_ITALIA], "value": [value for _, value, *_ in AROUND_ITALIA]},
                                       geometry=[shapely.Point(x + dx, y + dy) for *_, dx, dy in AROUND_ITALIA], crs=zone).to_crs(4326),
            "measures": pd.DataFrame(measures, columns=["kind", "label", "unit", "how", "better"]),
        },
    }


@lru_cache(maxsize=None)
def its_streets():
    """Its streets as the small dataflow cuts them, each with a sky of its own, which a graphics card would measure."""
    made = run(SMALL_NODES["street-pieces"], run(SMALL_NODES["buildings-and-streets"], sao_paulo()["city"], sao_paulo()["buildings"]))
    return made["pieces"].assign(sky=lambda pieces: (pieces["piece_id"] % 5) / 4), made["cameras"]


def test_the_small_dataflow_cuts_another_citys_streets_and_keeps_those_where_people_only_walk():
    city = run(SMALL_NODES["buildings-and-streets"], sao_paulo()["city"], sao_paulo()["buildings"])
    assert {name: layer.crs.to_epsg() for name, layer in city.items()} == {"ground": 32723, "buildings": 32723, "streets": 32723}
    assert city["buildings"]["building_id"].nunique() == 897 and city["buildings"]["height"].notna().all()
    pieces, cameras = its_streets()
    # Every meter of street is in one piece, and no piece is longer than 150 m.
    assert pieces["length"].sum() == pytest.approx(city["streets"].length.sum(), abs=len(pieces) * 0.05) and pieces["length"].max() <= 150
    assert {"Rua Barão de Itapetininga", "Rua Sete de Abril", "Avenida Ipiranga"} <= set(pieces["name"])
    assert set(cameras.geometry.z) == {1.5} and cameras.distance(pieces).max() < 1e-6


def test_another_citys_neighborhoods_go_through_the_same_nodes():
    """Its own kinds, measures and names, with no code and no setting changed. West has 4 of the 5 cafes, all 3 crashes and all
    20 seats, and the lower mean rent, 70 against 90."""
    streets, _cameras = its_streets()
    made = run(NODES["neighborhood-measures"], sao_paulo()["data"], streets, no_points_of_ones_own(), per_area=False)
    west, east = made["areas"].to_dict("records")
    assert [[area[f"value_{kind}"] for kind in ("Cafes", "Crashes", "Rents", "Seats")] for area in (west, east)] == [[4, 3, 70, 20], [1, 0, 90, 0]]
    for area in (west, east):
        across = streets.to_crs(made["areas"].crs).intersects(area["geometry"])
        assert area["value_Sky"] == pytest.approx(streets["sky"][across.values].mean())
    assert made["names"] == ["East", "West"] and made["point_kinds"] == ["Cafes", "Crashes", "Rents", "Seats"]
    each = run(NODES["neighborhood-measures"], sao_paulo()["data"], streets, no_points_of_ones_own())["areas"]
    assert each["value_Cafes"].tolist() == pytest.approx([4 / (each.area[0] / 1e6), 1 / (each.area[1] / 1e6)]) and each["value_Rents"].tolist() == [70, 90]

    # A quarter each for what is good or bad, and nothing for Seats, which is there to be read.
    weights = run(NODES["measure-weights"], made)
    assert weights["weight"].tolist() == [0.25, -0.25, -0.25, 0, 0.25] and weights["in_plots"].all()
    mine = run(NODES["measure-weights"], made, weights=[0.5, 0, -0.5, 0, 0])
    assert mine["in_plots"].tolist() == [True, False, True, True, False]
    scored = run(NODES["neighborhood-score"], made, mine, shown="Rents")
    assert scored[["name", "score", "shown"]].values.tolist() == [["Average", 0.5, 80], ["West", 1, 70], ["East", 0, 90]]
    assert [column for column in scored if column.startswith("measure_")] == ["measure_Cafes", "measure_Rents", "measure_Seats"]
    # The average has a speck of a shape, so that its line is the first of the plot and of the map alike.
    assert scored.geometry.area.iloc[0] < 1 and scored["rank"].tolist()[1:] == [1, 2]


def _goes_around(edge, *layers) -> bool:
    """Whether *edge* is one closed line with all of *layers* inside."""
    import shapely

    (line,) = edge.geometry
    return line.geom_type == "LineString" and line.is_closed and all(shapely.Polygon(line).contains(shapely.box(*layer.total_bounds)) for layer in layers)


def test_every_building_of_a_dense_area_gets_what_is_around_it():
    """Edifício Itália by hand, and all the buildings of West by a count of its own, though they stand wall to wall."""
    import numpy as np
    import shapely

    held, (x, y) = sao_paulo(), sao_paulo()["middle"]
    streets, _cameras = its_streets()
    made = run(NODES["neighborhood-measures"], held["data"], streets, no_points_of_ones_own())
    city = run(NODES["buildings-and-ground"], held["city"], held["buildings"])
    # The buildings that reach into West, each whole, and those across its border are East's too.
    first, other = (run(NODES["picked-buildings"], city, made, neighborhood=name) for name in ("West", "East"))
    assert first["building_id"].nunique() == 717 and set(first["building_id"]) | set(other["building_id"]) == set(city["buildings"]["building_id"])

    near = run(NODES["building-measures"], first, held["data"], streets, no_points_of_ones_own(), reach=100)
    assert next(iter(near)) == "edge" and _goes_around(near["edge"], near["buildings"])
    buildings = near["buildings"].drop_duplicates("building_id").set_index("building_id")
    italia = buildings.loc[ITALIA]
    assert [italia[f"value_{kind}"] for kind in ("Cafes", "Crashes", "Rents", "Seats")] == [3, 2, 50, 12]
    # The restaurant on its roof has a name too, and the building goes by its own.
    assert (italia["name"], italia["value_Height (m)"]) == ("Edifício Itália", 168) and near["tallest"][:3] == ["The tallest of them", "Edifício Itália", "Edifício Copan"]
    places = np.array([(x + dx, y + dy) for kind, _value, dx, dy in AROUND_ITALIA if kind == "Cafes"])
    for key, pieces in first.groupby("building_id"):
        middle = shapely.centroid(shapely.geometrycollections(pieces.geometry.values))
        assert buildings.loc[key, "value_Cafes"] == (np.hypot(places[:, 0] - middle.x, places[:, 1] - middle.y) <= 100).sum(), key

    weights = run(NODES["measure-weights"], made)
    rows = run(NODES["building-score"], near, weights)
    assert rows["name"].iloc[0] == "Average" and len(rows) == len(first) + 1 and rows["one_row"].sum() == len(buildings) + 1
    # A person reads four digits of a measure, and the score is added up from all of them.
    assert {len(f"{value:g}".strip("-0.").replace(".", "")) <= 4 for column in rows if column.startswith("value_") for value in rows[column].dropna()} == {True}
    signs = {"Cafes": 1, "Crashes": -1, "Rents": -1, "Sky": 1}
    by_hand = sum(0.25 * (buildings[f"measure_{kind}"] if sign > 0 else 1 - buildings[f"measure_{kind}"]) for kind, sign in signs.items())
    assert rows.iloc[1:].drop_duplicates("building_id").set_index("building_id")["score"].loc[by_hand.index].tolist() == pytest.approx(by_hand.tolist())


def test_a_tower_in_another_city_stands_on_the_building_one_picks():
    """Copan's place taken by the wide tower, seen from Edifício Itália, whose height the cameras climb from the ground."""
    import numpy as np

    held = sao_paulo()
    streets, _cameras = its_streets()
    none, city = no_points_of_ones_own(), run(NODES["buildings-and-ground"], held["city"], held["buildings"])
    near = run(NODES["building-measures"], city["buildings"], held["data"], streets, none, reach=100)
    around = run(NODES["around-the-landmark"], city, near, landmark="The tallest of them", reach=200)
    assert around["landmark"]["building_id"].unique().tolist() == [ITALIA] and ITALIA not in set(around["around"]["building_id"])
    assert next(iter(around)) == "edge" and _goes_around(around["edge"], around["ground"], around["around"], around["landmark"])
    apart = city["buildings"].distance(around["landmark"].union_all()).groupby(city["buildings"]["building_id"]).min()
    assert set(around["around"]["building_id"]) == set(apart[apart <= 200].index) - {ITALIA}
    assert run(NODES["around-the-landmark"], city, near, landmark="Edifício Copan", reach=200)["landmark"]["building_id"].unique().tolist() == [COPAN]
    with pytest.raises(ValueError, match="No building is marked as the site"):
        run(NODES["view-cameras"], around, streets)

    # The Map Editor's own code, with the building one picks on this city's map.
    marked = run({**NODES["tower-site"], "content": NODES["tower-site"]["content"].replace("way/278033596", COPAN)}, around)
    built = run(NODES["wide-tower"], marked)
    blocks = built[built["design_block"].notna()]
    assert blocks["building_id"].unique().tolist() == [COPAN] and len(blocks) == 2 and blocks["design_floor_area"].tolist() == pytest.approx([20439, 20439])
    assert set(built["building_id"]) == set(around["around"]["building_id"])
    looks = run(NODES["view-cameras"], marked, streets, eyes=2, near=60)
    assert [round(point.z, 1) for point in looks["eyes"].geometry] == [16.8, 159.6]
    assert np.hypot(*(np.array(looks["eyes"].geometry.iloc[0].coords[0][:2]) - held["middle"])) < 5
    copan = marked["around"].loc[marked["around"]["building_id"] == COPAN].union_all()
    # The maps of what changes look at the site, and lose nothing around it.
    assert next(iter(looks)) == "around_the_site" and _goes_around(looks["around_the_site"], marked["around"], marked["landmark"])
    assert looks["around_the_site"].union_all().centroid.distance(copan.centroid) < 1e-6
    assert len(looks["places"]) and looks["places"].distance(copan).max() <= 60 and set(looks["pieces"]["piece_id"]) == set(looks["places"]["piece_id"])


def test_the_density_adds_up_to_what_is_there(tmp_path):
    made = run(NODES["neighborhood-measures"], sao_paulo()["data"], its_streets()[0], no_points_of_ones_own())

    def spread(**widgets):
        return run(NODES["point-density"], sao_paulo()["data"], no_points_of_ones_own(), made, output_file=lambda name: str(tmp_path / name), cell=10, **widgets)

    # Seats adds up its values, 20 of them, and Cafes counts its 5, however far they are spread.
    for kind, whole in (("Seats", 20), ("Cafes", 5)):
        given = spread(kind=kind, reach=60)
        grid = given["density"].read(1, masked=True)
        assert float(grid.sum()) * 0.01**2 == pytest.approx(whole, rel=0.03), kind
        assert given["density"].descriptions == ("per_square_kilometer",) and len(given["pins"]) == sum(kind == one for one, *_ in AROUND_ITALIA)
    assert "pins" not in spread(kind="Cafes", pins=4)


def test_points_of_ones_own_become_one_more_measure():
    """A CSV file, its columns named in any case, counted, averaged or added up beside the city's own."""
    own = run(NODES["own-points"], file=OWN_CSV, kind="Our cafes", how="mean", value="seats", unit="seats", better="more")
    assert own["points"]["value"].tolist() == [10, 30] and own["measures"].to_dict("records") == [{"kind": "Our cafes", "label": "Our cafes", "unit": "seats", "how": "mean", "better": "more"}]
    assert len(run(NODES["own-points"], file=OWN_CSV)["points"]) == 3
    made = run(NODES["neighborhood-measures"], sao_paulo()["data"], its_streets()[0], own)
    assert made["kinds"] == ["The score", "Cafes", "Crashes", "Rents", "Seats", "Our cafes", "Sky"]
    assert made["areas"]["value_Our cafes"].dropna().tolist() == [20]
    with pytest.raises(ValueError, match="needs a longitude and a latitude column. It has place, seats"):
        run(NODES["own-points"], file="place,seats\nhere,3")
    with pytest.raises(ValueError, match="Name the column to average: Longitude, Latitude, seats"):
        run(NODES["own-points"], file=OWN_CSV, how="mean")


def test_weights_are_one_for_each_measure_and_at_most_one_in_all():
    made = run(NODES["neighborhood-measures"], sao_paulo()["data"], its_streets()[0], no_points_of_ones_own())
    with pytest.raises(ValueError, match="Give 5 weights, one for each of these: Cafes, Crashes, Rents, Seats, Sky"):
        run(NODES["measure-weights"], made, weights=[1])
    with pytest.raises(ValueError, match="more than 1"):
        run(NODES["measure-weights"], made, weights=[0.5, -0.6, 0, 0, 0])


def test_streets_are_cut_where_they_meet_and_into_pieces_of_about_125_m():
    """A street of 400 m that another meets at 100 m: a piece of 100 and two of 150. The one that meets it is 60 m long. A
    loop of 200 m is cut where it closes alone, into two of 100."""
    import geopandas as gpd
    from shapely.geometry import LineString

    lines = {"Long Street": [(0, 0), (100, 0), (400, 0)], "Short Street": [(100, 0), (100, 60)], "The Loop": [(900, 0), (950, 0), (950, 50), (900, 50), (900, 0)]}
    streets = gpd.GeoDataFrame({"name": list(lines)}, geometry=[LineString(line) for line in lines.values()], crs=METERS)
    made = run(SMALL_NODES["street-pieces"], {"streets": streets})
    pieces, cameras = made["pieces"], made["cameras"]
    assert list(zip(pieces["name"], pieces["length"])) == [("Long Street", 100), ("Long Street", 150), ("Long Street", 150), ("Short Street", 60), ("The Loop", 100), ("The Loop", 100)]
    assert [(round(at.x), round(at.y), at.z) for at in cameras.geometry] == [(50, 0, 1.5), (175, 0, 1.5), (325, 0, 1.5), (100, 30, 1.5), (950, 0, 1.5), (900, 50, 1.5)]
    assert feeds(SMALL_FLOW, "sky") == ["buildings-and-streets", "street-pieces"]
