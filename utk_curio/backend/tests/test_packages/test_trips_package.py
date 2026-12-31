"""``curio.trips@1``: trips asked for by their two ends, by its one node, Match
Trips.

The proof: on the 144,897 taxi trips and the 132 neighborhoods the Data Catalog
ships, the node takes the trips that Autark's TaxiVis takes, recorded once from
its own code (``fixtures/taxivis/``, see its ``ATTRIBUTION.md``). There are 84
answers: 24 queries by either end or both, over neighborhoods, drawn regions
and arrows, each in one to five time windows.

- With the neighborhood that Autark's file gives each end, all 84 have the same
  trips, every one of them, and the same counts by hour and by neighborhood.
- With the neighborhoods found from the coordinates, as a dataflow finds them,
  48 have the same trips, and none of the others is off by more than 29. The
  file's neighborhoods were found before its coordinates were rounded.

The method knows no city. The blocks around Praça da República in São Paulo
have every rule worked out by hand, on places that are numbers, one with no
shape, one whose outline crosses itself, trips that lack an end and an arrow to
nowhere. Then come trips between that area's 930 real buildings, held to a
search with no index, and records that give stations by name.

The node is run as a run runs it: its template's source with its widgets
written in, its package's module staged. The libraries are imported inside the
tests, so a checkout without one fails its tests alone.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.trips@1"
MODULE = "match_trips"
DATASETS = REPO / "datasets"
TRIPS = DATASETS / "data.nyc.yellow-taxi-trips-2013-01@1" / "data" / "trips.parquet"
PLACES = DATASETS / "data.taxivis.new-york-neighborhoods@1" / "data" / "neighborhoods.geojson"
RECORDED = Path(__file__).resolve().parent / "fixtures" / "taxivis"
#: What Autark calls the ends of a trip, and what a layer's ``counts`` calls them.
COUNTS = {"pickup": "start", "dropoff": "end", "both": "either"}
#: The settings for the names that the trips' file has.
FILE = {"trip": "id", "start": ["px", "py"], "end": ["dx", "dy"]}
#: The columns that the node puts before a match's trip.
FIRST = ["match", "query", "number", "starts_here", "ends_here"]

#: A corner of the area made up around Praça da República.
WEST, SOUTH = -46.65, -23.55
#: Real blocks of the same place, as OpenStreetMap has them (© OpenStreetMap contributors, ODbL).
SAO_PAULO = REPO / "utk_curio" / "backend" / "tests" / "_support" / "sao-paulo-republica.osm.pbf"


@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    """While the tests run, the package's module imports by name, as in a run."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path_factory.mktemp("run")
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield importlib.import_module(MODULE)


@pytest.fixture(scope="module")
def node(staged):
    """Match Trips, called with its two inputs and its widgets' values."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    (template,) = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")

    def run(trips, layers, **values):
        assert set(values) <= {widget["name"] for widget in template["widgets"]}, values
        widgets = [{**w, "value": values[w["name"]]} if w["name"] in values else w for w in template["widgets"]]
        code, problems = resolve_references(source, widgets)
        assert problems == [], problems
        return call_as_node("\n".join("    " + line for line in code.splitlines()), {}, [trips, layers], [0, 1])

    return run


# ---------------------------------------------------------------------------
# What Autark took
# ---------------------------------------------------------------------------

PLAN = json.loads((RECORDED / "cases.json").read_text(encoding="utf-8"))
CASES = {case["name"]: case for case in PLAN["cases"]}


@pytest.fixture(scope="module")
def recorded():
    return json.loads((RECORDED / "answers.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def city():
    """The shipped trips, each with the neighborhood that Autark's file gives
    its ends, and the shipped neighborhoods."""
    import geopandas as gpd
    import pandas as pd

    places = gpd.read_file(PLACES).rename(columns={"name": "place"})
    names = places.set_index("id")["place"]
    ends = pd.read_parquet(RECORDED / "neighborhoods.parquet")
    trips = pd.read_parquet(TRIPS)
    assert len(trips) == len(ends) == 144_897 and len(places) == 132
    return trips.assign(from_file=ends["pu_nbhd"].map(names), to_file=ends["do_nbhd"].map(names)), places


def _asked(case, places):
    """The queries of *case* as the layers of a dataflow, each named by its
    place in the case: the city's border, the places, and what is drawn."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    queries = list(enumerate(case["queries"]))
    picked = pd.DataFrame([{"place": place, "query": str(k), "counts": COUNTS[query["role"]]}
                           for k, query in queries for place in query.get("places", [])], columns=["place", "query", "counts"])
    regions = [{"query": str(k), "counts": COUNTS[query["role"]], "geometry": shapely.Polygon(PLAN["regions"][name])}
               for k, query in queries for name in query.get("draw", [])]
    arrows = [{"query": str(k), "geometry": shapely.LineString([PLAN["inside"][one], PLAN["inside"][other]])}
              for k, query in queries for one, other in query.get("arrows", [])]
    return {
        "area": gpd.GeoDataFrame({"name": ["the city"]}, geometry=[shapely.box(*places.total_bounds).boundary], crs=4326),
        "places": places.merge(picked, on="place", how="left"),
        **{name: gpd.GeoDataFrame(rows, columns=["query", "counts", "geometry"], geometry="geometry", crs=4326)
           for name, rows in (("regions", regions), ("arrows", arrows))},
    }


def _in(window, started):
    """Which trips start in a time window of the cases, whose days count from Sunday."""
    window = PLAN["windows"][window]
    kept = (started >= window["from"]) & (started < window["to"])
    if "days" in window:
        kept &= ((started.dt.dayofweek + 1) % 7).isin(window["days"])
    return kept & started.dt.hour.isin(window.get("hours", range(24)))


def _digest(ids):
    return hashlib.sha256(",".join(map(str, ids)).encode()).hexdigest()[:16]


def _answers(recorded, matches):
    """Each recorded answer with the rows of *matches* that are its own."""
    for answer in recorded["answers"]:
        if answer["case"] in matches:
            rows = matches[answer["case"]]
            yield answer, rows[(rows["query"] == str(answer["query"])) & _in(answer["window"], rows["pickup_t"])]


def _name(answer):
    return f"{answer['case']}, {answer['window']}, query {answer['query']}"


@pytest.fixture(scope="module")
def with_the_files(staged, city):
    """The matches of each case with the neighborhoods of Autark's file, which
    the function takes beside the coordinates of the drawn regions."""
    trips, places = city
    return {name: staged.match_trips(trips, _asked(case, places), **FILE, start_place="from_file", end_place="to_file")["matches"]
            for name, case in CASES.items() if case["queries"]}


@pytest.fixture(scope="module")
def with_the_found(node, city):
    """The same by the node, which finds the neighborhoods."""
    trips, places = city
    return {name: node(trips, _asked(case, places), **FILE)["matches"] for name, case in CASES.items() if case["queries"]}


def test_the_datasets_are_autarks_files_without_the_neighborhood_of_each_end():
    """Putting the city's names and miles right is the work of the node that
    loads them, so the trips keep the file's own. The outlines are the file
    itself: their order says which of two an end belongs to."""
    import pyarrow.parquet as pq

    assert pq.read_schema(TRIPS).names == [
        "id", "pickup_t", "dropoff_t", "px", "py", "dx", "dy", "duration", "distance", "fare", "tip", "passengers", "dow", "hour"]
    assert hashlib.sha256(PLACES.read_bytes()).hexdigest() == "b75c1fc7048f282c1c3f345a649dec809196851b92c1ae90f6b98f9d61821e51"


def test_with_autarks_neighborhoods_every_query_takes_autarks_trips(recorded, with_the_files):
    others = [_name(answer) for answer, rows in _answers(recorded, with_the_files)
              if (len(rows), _digest(rows["id"])) != (answer["trips"], answer["digest"])]
    assert others == []
    assert sum(1 for _ in _answers(recorded, with_the_files)) == 84


def test_and_as_many_of_them_in_each_neighborhood(recorded, city, with_the_files):
    _trips, places = city
    names = places.set_index("id")["place"]
    for answer, rows in _answers(recorded, with_the_files):
        for end, column in (("starts", "start_place"), ("ends", "end_place")):
            theirs = {names[int(number)]: count for number, count in answer[end].items()}
            assert rows[column].value_counts().to_dict() == theirs, f"{_name(answer)}: {end}"


def test_and_as_many_of_them_in_each_hour(recorded, with_the_files):
    """The page's time series: the trips of each hour of the month, or their
    mean fare a mile, which leaves out trips under a tenth of a mile."""
    import numpy as np
    import pandas as pd

    hours = pd.date_range("2013-01-01", periods=744, freq="h")
    asked = [series for series in recorded["hours"] if series["case"] in with_the_files]
    assert [series["measure"] for series in asked].count("count") == 22 and len(asked) == 24
    for series in asked:
        rows = with_the_files[series["case"]]
        rows = rows[rows["query"] == str(series["query"])]
        by_hour = rows.groupby(rows["pickup_t"].dt.floor("h"))
        if series["measure"] == "count":
            ours = by_hour.size()
        else:
            ours = (rows["fare"] / rows["distance"]).where(rows["distance"] >= 0.1).groupby(rows["pickup_t"].dt.floor("h")).mean()
        theirs = np.array(series["month"], dtype=float)
        assert np.allclose(ours.reindex(hours).to_numpy(dtype=float), theirs, rtol=1e-12, atol=0, equal_nan=True), _name({**series, "window": "January"})


def test_with_the_neighborhoods_found_from_the_coordinates_the_trips_are_nearly_autarks(recorded, with_the_files, with_the_found):
    """138 of the 289,794 ends lie in another neighborhood than the file says,
    so 36 of the answers differ. The trips they are held to are those of the
    first test above, which are Autark's."""
    apart = {}
    for (answer, theirs), (_, ours) in zip(_answers(recorded, with_the_files), _answers(recorded, with_the_found), strict=True):
        differ = len(set(ours["id"]) ^ set(theirs["id"]))
        assert (_digest(ours["id"]) == answer["digest"]) == (differ == 0), _name(answer)
        apart[_name(answer)] = (differ, answer["trips"])
    assert len(apart) == 84 and sum(1 for differ, _ in apart.values() if differ == 0) == 48
    assert max(apart.items(), key=lambda one: one[1][0]) == ("four groups, either end, January, query 1", (29, 42_851))
    assert max(differ / count for differ, count in apart.values()) == 1 / 16


def test_of_all_ends_138_are_in_another_neighborhood_than_the_file_says(node, city):
    trips, places = city
    ours = node(trips, {"places": places}, **FILE)["trips"]
    assert [int((ours[one].fillna("") != ours[other].fillna("")).sum()) for one, other in (("start_place", "from_file"), ("end_place", "to_file"))] == [62, 76]


def test_with_no_query_it_takes_every_trip_as_autark_does(recorded, node, city):
    trips, places = city
    out = node(trips, _asked(CASES["all trips"], places), **FILE)
    matches, queries = out["matches"], out["queries"]
    assert len(matches) == len(trips) and matches["starts_here"].all() and matches["ends_here"].all()
    asked = [answer for answer in recorded["answers"] if answer["case"] == "all trips"]
    assert [_digest(matches["id"][_in(answer["window"], matches["pickup_t"])]) for answer in asked] == [answer["digest"] for answer in asked]
    assert len(asked) == 3
    assert queries.drop(columns="geometry").to_dict("records") == [{"query": "All trips", "number": 1, "trips": 144_897, "counts": "either"}]


def test_four_groups_of_neighborhoods_by_both_ends_and_every_trip_beside_them(node, city):
    """The paper's four groups, as a dataflow opens on them, then with a row
    that asks for every trip."""
    import pandas as pd

    trips, places = city
    groups = {"Harlem": "Harlem, East Harlem", "East Harlem": "Harlem, East Harlem", "Midtown": "Midtown", "Upper East Side": "Upper East Side",
              "East Village": "The Villages", "West Village": "The Villages", "Greenwich Village": "The Villages"}
    # The rows of the groups come first, in the paper's order, which numbers the queries.
    ordered = places.assign(query=places["place"].map(groups)).sort_values(
        "place", key=lambda column: column.map({place: at for at, place in enumerate(groups)}).fillna(len(groups)), kind="stable")
    layers = {"places": ordered}
    out = node(trips, layers, **FILE)
    matches = out["matches"]
    by_end = matches.groupby(["number", "query"])[["starts_here", "ends_here"]].sum()
    assert by_end.to_dict("index") == {
        (1, "Harlem, East Harlem"): {"starts_here": 910, "ends_here": 2_010},
        (2, "Midtown"): {"starts_here": 24_330, "ends_here": 23_636},
        (3, "Upper East Side"): {"starts_here": 20_121, "ends_here": 19_148},
        (4, "The Villages"): {"starts_here": 15_892, "ends_here": 13_438},
    }
    assert out["queries"]["trips"].tolist() == [2_718, 42_854, 32_561, 26_171] and len(matches) == 104_304
    assert matches["match"].is_unique
    assert list(matches.columns) == [*FIRST, *trips.columns, "start_place", "end_place"]
    assert list(out["trips"].columns) == [*trips.columns, "start_place", "end_place"] and out["trips"][list(trips.columns)].equals(trips)

    wide = node(trips, {**layers, "asked": pd.DataFrame({"query": ["Every trip"], "counts": ["all"]})}, **FILE)
    assert wide["queries"]["trips"].tolist() == [2_718, 42_854, 32_561, 26_171, 144_897]
    assert wide["matches"].iloc[:104_304].equals(matches), "the other queries take what they took"


# ---------------------------------------------------------------------------
# Another city, worked out by hand
# ---------------------------------------------------------------------------

def _rough_area():
    """Four places around Praça da República, called by whole numbers: two
    blocks side by side, one with no shape, and one whose outline crosses
    itself, which leaves two triangles that meet in a point."""
    import geopandas as gpd
    import shapely

    w, s = WEST, SOUTH
    return gpd.GeoDataFrame({"place": [11, 12, 13, 14]}, geometry=[
        shapely.box(w, s, w + .01, s + .01), shapely.box(w + .01, s, w + .02, s + .01), None,
        shapely.Polygon([(w, s + .01), (w + .02, s + .02), (w + .02, s + .01), (w, s + .02), (w, s + .01)])], crs=4326)


def _rough_trips():
    """Seven trips there, with column names of their own and one that is empty."""
    import pandas as pd

    ends = {
        "a": (.005, .005, .015, .005),  # from 11 to 12
        "b": (.015, .005, .005, .005),  # and back
        "c": (.005, .005, .005, .005),  # inside 11
        "d": (.030, .000, .005, .005),  # from outside every place
        "e": (.010, .005, None, None),  # from the border of 11 and 12, and its end is not on record
        "f": (.002, .015, .018, .015),  # from one triangle of 14 to the other
        "g": (.010, .012, .015, .005),  # from between the triangles
    }
    rows = [(name, *(None if value is None else value + (WEST, SOUTH)[k % 2] for k, value in enumerate(four))) for name, four in ends.items()]
    return pd.DataFrame(rows, columns=["corrida", "de_lon", "de_lat", "para_lon", "para_lat"]).assign(gorjeta=None)


ROUGH = {"trip": "corrida", "start": ["de_lon", "de_lat"], "end": ["para_lon", "para_lat"]}
#: The place each of those trips starts in and the one it ends in.
ROUGH_PLACES = {"a": (11, 12), "b": (12, 11), "c": (11, 11), "d": (None, 11), "e": (11, None), "f": (14, 14), "g": (None, 12)}
#: What each query takes: a trip, and whether by its start and by its end.
ROUGH_TAKEN = {
    "from 11": {"a": (True, False), "c": (True, False), "e": (True, False)},
    "at 11": {"a": (True, False), "b": (False, True), "c": (True, True), "d": (False, True), "e": (True, False)},
    "11 to 12": {"a": (True, True)},
    "to nowhere": {},
    "drawn": {"a": (False, True), "g": (False, True)},
    "from 13": {},
    "14": {"f": (True, True)},
}


def _rough_questions():
    """A query of each kind there: by place, by each end, along an arrow and in a drawn region."""
    import geopandas as gpd
    import shapely

    w, s = WEST, SOUTH
    start = (w + .002, s + .002)
    asked = [  # query, place, counts, shape
        ("from 11", 11, "start", None), ("at 11", 11, None, None),
        ("11 to 12", None, " ", shapely.LineString([start, (w + .019, s + .002)])),
        ("to nowhere", None, None, shapely.LineString([start, (w + .5, s)])),
        ("drawn", None, "End", shapely.box(w + .012, s, w + .018, s + .01)),
        ("from 13", 13, "start", None), (14, 14, "either", None),
    ]
    return gpd.GeoDataFrame([row[:3] for row in asked], columns=["query", "place", "counts"], geometry=[row[3] for row in asked], crs=4326)


def _taken(out, trip):
    """What each query takes, as ``ROUGH_TAKEN`` says it."""
    return {query: {row[trip]: (row["starts_here"], row["ends_here"]) for row in out["matches"][out["matches"]["query"] == query].to_dict("records")}
            for query in out["queries"]["query"]}


def _places(out, trip):
    import pandas as pd

    return {row[trip]: tuple(None if pd.isna(row[end]) else row[end] for end in ("start_place", "end_place")) for row in out["trips"].to_dict("records")}


@pytest.mark.parametrize("crs", [4326, 31983], ids=["in-degrees", "in-the-meters-of-its-zone"])
def test_a_rough_city_comes_out_as_worked_out_by_hand(node, capsys, crs):
    trips = _rough_trips()
    out = node(trips, {"places": _rough_area().to_crs(crs), "asked": _rough_questions().to_crs(crs)}, **ROUGH)
    assert _places(out, "corrida") == ROUGH_PLACES
    assert _taken(out, "corrida") == ROUGH_TAKEN
    queries = out["queries"]
    assert queries["number"].tolist() == [1, 2, 3, 4, 5, 6, 7] and queries["trips"].tolist() == [len(taken) for taken in ROUGH_TAKEN.values()]
    assert out["matches"]["match"].tolist()[:4] == ["1/a", "1/c", "1/e", "2/a"] and out["matches"]["gorjeta"].isna().all()
    said = capsys.readouterr().out
    assert 'An arrow of "to nowhere" ends in no place, so it takes no trip. Draw it from inside a place or a region to inside another' in said
    assert "Places with no shape, so no end is found in them: 13." in said and "Trips with no end: 1." in said
    assert 'An arrow of "11 to 12" goes from 11 to 12.' in said


def test_each_query_has_its_outlines_and_its_arrows_as_lines(node):
    """One kind of shape for any query, so that a map can draw them all."""
    out = node(_rough_trips(), {"places": _rough_area(), "asked": _rough_questions()}, **ROUGH)
    lines = out["queries"].set_index("query").geometry
    assert out["queries"].crs.to_epsg() == 4326
    assert {query for query, shape in lines.items() if shape is None} == {"to nowhere", "from 13"}
    assert set(lines.dropna().geom_type) == {"MultiLineString"}
    # The four sides of 11, both places of the arrow with the arrow itself, and the triangles of 14.
    assert lines["at 11"].length == pytest.approx(.04) and len(lines["11 to 12"].geoms) == 3 and len(lines["14"].geoms) == 2
    assert lines["11 to 12"].length == pytest.approx(.04 + .04 + .017)


def test_trips_between_real_buildings_are_found_as_a_search_with_no_index_finds_them(node, tmp_path):
    """The 930 pieces of buildings around the square, called by their numbers
    in OpenStreetMap. A tenth of them have a name, which is their query."""
    import numpy as np
    import pandas as pd
    import shapely
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    module = "openstreetmap_buildings"
    staged = stage_package_modules({"root": str(REPO / "packages" / "curio.openstreetmap@1" / "sources"), "names": [module]}, str(tmp_path))
    with importable(str(tmp_path / staged["root"]), staged["names"]):
        buildings = importlib.import_module(module).read_buildings(str(SAO_PAULO))
    shapes, numbers = buildings.geometry.to_numpy(), buildings["osm_id"].to_numpy()
    drawn = np.random.default_rng(11).integers(0, len(shapes), (2, 1500))
    ends = [shapely.point_on_surface(shapes[rows]) for rows in drawn]
    trips = pd.DataFrame({"trip": np.arange(1500), **{f"{end}_{side}": get(points) for end, points in zip(("start", "end"), ends)
                                                      for side, get in (("lon", shapely.get_x), ("lat", shapely.get_y))}})
    places = buildings.rename(columns={"osm_id": "place", "name": "query"})[["place", "query", "geometry"]].to_crs(31983)
    out = node(trips, places)

    names = dict(zip(numbers, buildings["name"].fillna("")))
    taken = {}
    for side, points, rows in zip(("start_place", "end_place"), ends, drawn):
        held = shapely.intersects(shapes[:, None], points)
        first = numbers[held.argmax(axis=0)]
        assert (out["trips"][side].to_numpy() == first).all()
        # Parts of a building stand inside its outline, so a few lie in two.
        assert (held.sum(axis=0) > 1).sum() > 10 and (first == numbers[rows]).mean() > 0.95
        for trip, place in enumerate(first):
            if names[place]:
                taken.setdefault(names[place], set()).add(trip)
    assert len(taken) > 50
    assert out["matches"].groupby("query")["trip"].agg(set).to_dict() == taken
    assert len(out["queries"]) == buildings["name"].nunique(), "a query that takes no trip has its row too"


# ---------------------------------------------------------------------------
# What the rows of a layer ask
# ---------------------------------------------------------------------------

def _stations():
    """Three stations as shared bikes give them, called by numbers, with one
    that nobody has placed, and five rides that say no more than their names."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    stations = gpd.GeoDataFrame({"place": [101, 102, 103]}, geometry=[shapely.Point(WEST, SOUTH), shapely.Point(WEST + .01, SOUTH), None], crs=4326)
    rides = pd.DataFrame({"trip": [1.0, 2.0, 3.0, 4.0, 5.0], "from_station": [101.0, 102.0, 103.0, None, 101.0], "to_station": ["102", "101", "101", "102", "999"]})
    return stations, rides


def test_records_that_give_stations_by_name(node):
    """An end stands where its station does, so a region drawn around one
    takes its rides. A name that no layer has is a place too."""
    import geopandas as gpd
    import shapely

    stations, rides = _stations()
    around = shapely.box(WEST - .001, SOUTH - .001, WEST + .001, SOUTH + .001)
    asked = gpd.GeoDataFrame({
        "query": ["at 101", "around 101", "101 to 102", "101 to 999", "to 7"], "place": ["101", None, None, None, None],
        "start_place": [None, None, 101, 101, "101"], "end_place": [None, None, "102", 999, 7],
    }, geometry=[None, around, None, None, None], crs=4326)
    out = node(rides, [stations, asked], start=["from_station"], end=["to_station"])
    assert _places(out, "trip") == {1: (101, 102), 2: (102, 101), 3: (103, 101), 4: (None, 102), 5: (101, "999")}
    at = {1: (True, False), 2: (False, True), 3: (False, True), 5: (True, False)}
    assert _taken(out, "trip") == {"at 101": at, "around 101": at, "101 to 102": {1: (True, True)}, "101 to 999": {5: (True, True)}, "to 7": {}}
    assert out["matches"]["match"].tolist()[0] == "1/1", "a whole number has no fraction"


def test_the_layers_of_a_map_editor_through_the_store(node, capsys):
    """As a dataflow hands them on: a Map Editor's two new layers, with nothing
    drawn in them and then with a region and an arrow, each value written to
    the sandbox's store and read back."""
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    def stored(value):
        return load_from_duckdb(save_to_duckdb(value, node_id="match-trips-test"))

    w, s = WEST, SOUTH
    layers = stored({"places": _rough_area().assign(query=["at 11", None, None, None])})
    drawn_here = [{"name": "regions", "geometry": "Polygon", "properties": [
        {"name": "query", "type": "text"}, {"name": "counts", "type": "choice", "choices": ["either", "start", "end"], "default": "either"}]},
        {"name": "arrows", "geometry": "LineString", "properties": [{"name": "query", "type": "text"}]}]

    def run(*edits):
        edited = stored(edit_features(layers, list(edits), key="place", layer="places", new_layers=drawn_here, crs="EPSG:4326"))
        assert {name: len(layer) for name, layer in edited.items()} == {"places": 4, "regions": len(edits) // 2, "arrows": len(edits) // 2}
        return stored(node(stored(_rough_trips()), edited, **ROUGH))

    assert _taken(run(), "corrida") == {"at 11": ROUGH_TAKEN["at 11"]}
    # A region that asks for nothing itself, over the west of 12, and an arrow that ends in it.
    out = run(
        {"op": "add", "id": 1, "layer": "regions", "crs": "EPSG:4326", "values": {"counts": "either"}, "geometry": {
            "type": "Polygon", "coordinates": [[[w + .014, s], [w + .018, s], [w + .018, s + .01], [w + .014, s + .01], [w + .014, s]]]}},
        {"op": "add", "id": 1, "layer": "arrows", "crs": "EPSG:4326", "values": {"query": "11 to the region"}, "geometry": {
            "type": "LineString", "coordinates": [[w + .002, s + .002], [w + .016, s + .002]]}})
    assert _taken(out, "corrida") == {"at 11": ROUGH_TAKEN["at 11"], "11 to the region": {"a": (True, True)}}
    assert 'An arrow of "11 to the region" goes from 11 to a drawn region.' in capsys.readouterr().out
    assert _places(out, "corrida") == ROUGH_PLACES and set(out["queries"].geom_type) == {"MultiLineString"}


def test_an_arrow_starts_in_the_newest_region_there_and_the_rows_of_a_query_ask_together(node):
    """Two drawn regions over 11, the second one smaller, and a query of an
    arrow from there to 12 with a place beside it."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    w, s = WEST, SOUTH
    trips = pd.DataFrame([("near", .001, .001, .015, .005), ("far", .008, .008, .015, .005), ("14", .002, .015, .030, .000)],
                         columns=["trip", "start_lon", "start_lat", "end_lon", "end_lat"])
    trips[["start_lon", "end_lon"]] += w
    trips[["start_lat", "end_lat"]] += s
    regions = gpd.GeoDataFrame({"query": ["all of 11", None]}, geometry=[shapely.box(w, s, w + .01, s + .01), shapely.box(w, s, w + .002, s + .002)], crs=4326)
    arrow = gpd.GeoDataFrame({"query": ["together"]}, geometry=[shapely.LineString([(w + .001, s + .001), (w + .015, s + .009)])], crs=4326)
    places = _rough_area().assign(query=[None, None, None, "together"], counts="start")
    taken = _taken(node(trips, {"places": places, "regions": regions, "arrows": arrow}), "trip")
    assert taken == {"together": {"near": (True, True), "14": (True, False)}, "all of 11": {"near": (True, False), "far": (True, False)}}
    # In the other order the larger region is the newer one.
    taken = _taken(node(trips, {"places": places, "regions": regions.iloc[::-1], "arrows": arrow}), "trip")
    assert set(taken["together"]) == {"near", "far", "14"}


def test_a_place_of_several_pieces_and_a_place_asked_for_again(node):
    """A place can have a row for each of its pieces, and a layer further on
    can ask for it again, by its name, with its shape beside it or without."""
    pieces = _rough_area().assign(place=["A", "A", "C", "D"], query=["both blocks", None, None, None])
    again = pieces.iloc[[0, 3]].assign(query="again", counts=["start", "end"], geometry=[pieces.geometry[0], None])
    out = node(_rough_trips(), {"places": pieces, "again": again}, **ROUGH)
    taken = _taken(out, "corrida")
    assert taken["both blocks"] == {"a": (True, True), "b": (True, True), "c": (True, True), "d": (False, True), "e": (True, False), "g": (False, True)}
    assert taken["again"] == {**{trip: (True, False) for trip in "abce"}, "f": (False, True)}
    lines = out["queries"].geometry
    assert [len(shape.geoms) for shape in lines] == [2, 4], "each piece once, and the two triangles of D"


def test_a_query_says_which_end_it_asks_about(node):
    """No trip by an end that is not asked about is no zero. An arrow asks about both ends, and so do two rows of which each asks about one."""
    asked = _rough_questions()
    both = asked.iloc[[0, 0]].assign(query="each its own", counts=["start", "end"])
    out = node(_rough_trips(), {"places": _rough_area(), "asked": asked, "both": both}, **ROUGH)
    assert dict(zip(out["queries"]["query"], out["queries"]["counts"])) == {
        "from 11": "start", "at 11": "either", "11 to 12": "either", "to nowhere": "either", "drawn": "end", "from 13": "start", "14": "either", "each its own": "either"}
    assert node(_rough_trips(), None, **ROUGH)["queries"]["counts"].tolist() == ["either"]
    # A line with the name of a place is that place, such as a street, and no arrow.
    street = asked.iloc[[2]].assign(query="from the street", place="Rua", counts="start")
    assert node(_rough_trips(), street, **ROUGH)["queries"]["counts"].tolist() == ["start"]


def test_a_place_or_a_region_with_the_name_of_one_end_goes_there_or_comes_from_it(node):
    """So the places and the regions of a query can all start for one place, with no line drawn from each."""
    import geopandas as gpd
    import shapely

    w, s = WEST, SOUTH
    half = shapely.box(w + .012, s, w + .018, s + .01)
    asked = gpd.GeoDataFrame({
        "query": ["11 to 12", "region to 11", "11 to region", "nowhere"], "place": [11, None, None, 11],
        "start_place": [None, None, 11, None], "end_place": ["12", 11, None, "99"],
    }, geometry=[None, half, half, None], crs=4326)
    out = node(_rough_trips(), {"places": _rough_area(), "asked": asked}, **ROUGH)
    assert _taken(out, "corrida") == {"11 to 12": {"a": (True, True)}, "region to 11": {"b": (True, True)}, "11 to region": {"a": (True, True)}, "nowhere": {}}
    # A region asked for again is still the older of two.
    regions = gpd.GeoDataFrame({"query": ["large", None], "counts": "either"}, geometry=[shapely.box(w + .01, s, w + .02, s + .01), half], crs=4326)
    arrow = gpd.GeoDataFrame({"query": ["arrow"]}, geometry=[shapely.LineString([(w + .005, s + .005), (w + .015, s + .008)])], crs=4326)
    trips = _rough_trips()
    trips.loc[0, "para_lon"] = w + .011
    layers = {"places": _rough_area(), "regions": regions, "arrows": arrow, "again": regions.iloc[:1].assign(query="again")}
    assert _taken(node(trips, layers, **ROUGH), "corrida")["arrow"] == {}


def test_places_of_the_trips_own_are_told_when_they_are_written_over(node, capsys):
    out = node(_rough_trips().assign(start_place="their own"), {"places": _rough_area()}, **ROUGH)
    assert _places(out, "corrida") == ROUGH_PLACES
    assert "columns of their own named start_place. The places found here are in their stead." in capsys.readouterr().out


def test_no_layer_no_trip_and_columns_that_a_match_has_too(node, capsys):
    trips = _rough_trips().assign(number=7)
    out = node(trips, None, **ROUGH)
    assert _taken(out, "corrida") == {"All trips": {trip: (True, True) for trip in "abcdefg"}} and out["trips"]["start_place"].isna().all()
    assert (out["trips"]["number"] == 7).all() and (out["matches"]["number"] == 1).all()
    said = capsys.readouterr().out
    assert "No row of a layer has a query" in said and "columns of their own named number" in said
    layers = {"places": _rough_area(), "asked": _rough_questions()}
    empty = node(trips.iloc[:0], layers, **ROUGH)
    assert empty["queries"]["trips"].tolist() == [0] * 7 and len(empty["matches"]) == len(empty["trips"]) == 0
    assert list(empty["matches"].columns) == list(node(trips, layers, **ROUGH)["matches"].columns)


def test_a_row_that_says_nothing_of_where_takes_no_trip(node, capsys):
    """A shape that is missing is not every place: only ``all`` asks for every trip."""
    import pandas as pd

    out = node(_rough_trips(), {"places": _rough_area(), "asked": pd.DataFrame({"query": ["lost", "every one"], "counts": [None, "all"]})}, **ROUGH)
    assert out["queries"]["trips"].tolist() == [0, 7]
    assert 'A row of "lost" in the layer asked has neither a place nor an area' in capsys.readouterr().out


# ---------------------------------------------------------------------------
# What it cannot take
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("trips, layers, settings, words", [
    (lambda: {"trips": _rough_trips()}, None, {}, "The trips come as one table"),
    (_rough_trips, None, {"trip": "trip"}, "The trips have no column 'trip'. Their columns are corrida, de_lon"),
    (_rough_trips, None, {"start": ["de_lon", "de_lat", "corrida"]}, "The start of a trip is two columns"),
    (_rough_trips, None, {"end": []}, "The end of a trip is two columns"),
    (lambda: _rough_trips().assign(corrida=3.0), None, {}, "Two trips have the id 3 in the column 'corrida'"),
    (_rough_trips, None, {"trip": "gorjeta"}, "Some trips have no id"),
    (lambda: _rough_trips().assign(de_lon=331_000, de_lat=7_394_000), None, {}, "'de_lon' and 'de_lat' hold no longitude from -180 to 180"),
    (_rough_trips, lambda: {"places": _rough_area().set_crs(None, allow_override=True)}, {}, "The layer places has no coordinate system"),
    (_rough_trips, lambda: {"asked": _rough_questions().assign(counts="pickup")}, {}, "In the layer asked, counts says which end of a trip counts"),
    (_rough_trips, lambda: "places", {}, "The layers of shapes come as a dict of tables"),
    (_rough_trips, lambda: [{"name": "places", "type": "polygons", "geojson": {"features": []}}], {}, "[!! input_1:places !!]"),
], ids=["no-table", "a-wrong-name", "three-columns", "no-column", "an-id-twice", "no-id", "not-in-degrees", "no-crs", "another-word", "a-text", "from-autark"])
def test_what_it_cannot_take_is_refused_with_what_to_mend(node, trips, layers, settings, words):
    with pytest.raises((TypeError, ValueError)) as refused:
        node(trips(), layers and layers(), **{**ROUGH, **settings})
    assert words in str(refused.value)


def test_a_longitude_and_a_latitude_the_wrong_way_round_are_told(node, capsys):
    trips = _rough_trips().rename(columns={"de_lon": "de_lat", "de_lat": "de_lon"})
    node(trips, {"places": _rough_area()}, **ROUGH)
    assert "No trip has its start in any of the places. In the node's widgets, the longitude comes first" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# What it says of itself
# ---------------------------------------------------------------------------

def test_the_package_names_no_city_and_no_column_of_its_files():
    """Loading knows the city: the code and the settings hold none of the
    names of the two shipped files, nor what they are about."""
    import pyarrow.parquet as pq

    source = (PACKAGE / "sources" / f"{MODULE}.py").read_text(encoding="utf-8")
    code = re.sub(r'^"""(.*?)"""', "", source, count=1, flags=re.S)
    (template,) = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]
    said = code + (PACKAGE / template["source"]).read_text(encoding="utf-8") + json.dumps(template["widgets"])
    columns = set(pq.read_schema(TRIPS).names) - {"id"}
    assert {"px", "pickup_t", "fare"} <= columns
    assert set(re.findall(r"\w+", said)) & {*columns, "York", "Manhattan", "Harlem", "taxi", "neighborhood", "pickup", "dropoff", "miles"} == set()


def _run_code(code, value=None):
    """What the code of a Python node returns for its one input, or for none,
    with the two datasets in its Data Catalog."""
    import geopandas as gpd
    import pandas as pd
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    catalog = {TRIPS.parents[1].name: lambda: pd.read_parquet(TRIPS), PLACES.parents[1].name: lambda: gpd.read_file(PLACES)}
    slots = [] if value is None else [0]
    code = "\n".join("    " + line for line in resolve_code_references(code, [], "python", slots).splitlines())
    return call_as_node(code, {"curio_layer": curio_layer, "curio_load_data": lambda name: catalog[f"{name}@1"]()}, value, slots or None)


def _code_blocks(path):
    return re.findall(r"```python\n(.*?)```", path.read_text(encoding="utf-8"), re.S)


def test_the_example_of_the_readme_gives_the_numbers_it_says(node):
    """Its three pieces of code, run around the node with the settings it names."""
    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    trips, places, count = _code_blocks(PACKAGE / "README.md")
    named = dict(re.findall(r"\*\*(Trip|Start|End)\*\*\s+`(id|\[[^`]+\])`", readme))
    settings = {name.lower(): json.loads(value) if value.startswith("[") else value for name, value in named.items()}
    assert settings == FILE
    counted = _run_code(count, node(_run_code(trips), _run_code(places), **settings)).set_index("query")
    said = re.findall(r"\d[\d,]*", readme.partition("Of the sample's trips,")[2].partition("\n\n")[0])
    assert [int(number.replace(",", "")) for number in said] == [int(counted[end][query]) for query in ("Harlem", "Midtown") for end in FIRST[3:]]


def test_the_skills_code_counts_the_starts_for_every_100_ends(node, city):
    """What the skill gives an agent for the question, on two neighborhoods, with a query that nothing answers."""
    trips, places = city
    asked = places.assign(query=places["place"].where(places["place"].isin(["Harlem", "Midtown", "Woodrow"])))
    _loading, count = _code_blocks(PACKAGE / "skills" / "trips" / "SKILL.md")
    counted = _run_code(count, node(trips, {"places": asked}, **FILE))
    assert counted.set_index("query")["starts_for_100_ends"].round(1).to_dict() == {"Harlem": 42.5, "Midtown": 102.9}


def test_the_dataflow_of_the_skills_evaluations_holds_the_node_as_it_ships():
    flow = json.loads((PACKAGE / "skills" / "trips" / "evals" / "files" / "two-neighborhoods.json").read_text(encoding="utf-8"))["dataflow"]
    (template,) = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]
    (held,) = [node for node in flow["nodes"] if node["type"] == f"curio.trips/{template['id']}"]
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")
    assert source.endswith(held["content"]) and held["metadata"]["widgets"] == template["widgets"]


def test_its_source_names_the_original_by_commit_and_the_readme_cites_the_paper(recorded):
    source = json.loads((PACKAGE / "sources" / "SOURCE.json").read_text(encoding="utf-8"))
    assert source["upstream"] == "https://github.com/urban-toolkit/autark" and source["commit"] == recorded["commit"]
    assert source["commit"] in (RECORDED / "ATTRIBUTION.md").read_text(encoding="utf-8").replace("\n", " ")
    assert "https://doi.org/10.1109/TVCG.2013.226" in (PACKAGE / "README.md").read_text(encoding="utf-8")
