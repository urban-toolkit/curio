"""``51-taxivis-new-york-trips.json``: where New York's taxis drop off but rarely pick up.

The first tests read the file. The two loading nodes alone know the city, and a menu of amounts holds columns by their own
names, by which a brush over a chart finds its trips on the maps.

The others run the dataflow's Python nodes as the sandbox runs them, in the order of its edges. First on the data that Curio
ships: the answer, each way to choose trips and to ask about a place, and what the views read of them. Then on São Paulo: a
few trips made up there, as rough as a real city's file, whose numbers were worked out by hand, and trips between its real
buildings, with every other node as it is. The charts, the maps, the brushes and what a visitor does are the browser's.
Match Trips has a test of its own, ``test_trips_package.py``.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import math
import re
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
EXAMPLE = REPO / "docs" / "examples" / "51-taxivis-new-york-trips.json"
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
NODES = {node["id"]: node for node in FLOW["nodes"]}
#: The nodes that load, which alone know the city.
LOADING = ("taxi-records", "city-places")
#: What each menu lists that does not take its list from the data, by its node and its name.
CHOICES = {(name, widget["name"]): widget["options"]["choices"] for name, node in NODES.items()
           for widget in node["metadata"].get("widgets", []) if widget["type"] == "choice" and "choices" in widget["options"]}
#: The amounts of a trip that *What trips are like* can show.
AMOUNTS = CHOICES["amount-panes", "amount"]
#: Of the trips from the place asked about, the share that goes to each place, and of those to it, the share that comes from there.
GOING, COMING = CHOICES["place-maps", "measure"][:2]
#: The share that the left one of *Place map* colors by.
START_SHARE = "of its trips, start there (%)"
#: What the small maps can show: where the trips from the place asked about go, and where those to it come from.
SHOWS = CHOICES["small-maps", "show"]
#: The nodes that work out what the views draw.
VIEWED = ("counts-by-place", "counts-by-time", "amounts-of-trips", "trip-ends", "small-map-cells")


def ask(**values) -> dict:
    """The settings of *Ask about*, by their node and name."""
    return {("asked-about", name): value for name, value in values.items()}


def which(**values) -> dict:
    """The settings of *Which trips*, by their node and name."""
    return {("trips-that-pass", name): value for name, value in values.items()}


class Run:
    """The dataflow's Python nodes, each run once for each code and input it is given, with a folder of its own to write in."""

    def __init__(self, folder: Path):
        self.folder, self.kept, self.into, self.held, self.files, self.formats = folder, {}, {}, [], {}, {}
        for edge in FLOW["edges"]:
            if edge.get("type") != "Interaction":
                self.into.setdefault(edge["target"], []).append(edge["source"])
        for dataset in FLOW["datasets"]:
            root = REPO / "datasets" / dataset["dirName"]
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            self.files[dataset["datasetId"]] = str(root / manifest["dataFile"])
            self.formats[dataset["datasetId"]] = {"format": manifest["format"]}

    def of(self, node_id: str, settings: dict | None = None, given: dict | None = None):
        """What *node_id* hands on. *settings* sets widgets, by ``(node, widget)``, and *given* what a node hands on in place of its own."""
        return self._made(node_id, settings or {}, given or {})[1]

    def _names(self, folder: Path) -> dict:
        from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
        from utk_curio.sandbox.util.feature_edits import edit_features
        from utk_curio.sandbox.util.input_layers import curio_layer

        folder.mkdir()
        names = {"curio_edit_features": edit_features, "curio_layer": curio_layer}
        install_catalog_helpers(names, data_path=self.files.__getitem__, formats=self.formats, collections=None, media_dir=None, models=None, output_dir=str(folder))
        return names

    def _made(self, node_id, settings, given):
        from utk_curio.backend.app.execution.code_references import resolve_references
        from utk_curio.sandbox.util.input_names import call_as_node

        if node_id in given:
            self.held.append(given[node_id])  # so its id stays its own
            return f"given {node_id} {id(given[node_id])}", given[node_id]
        above = [self._made(source, settings, given) for source in self.into.get(node_id, [])]
        node = NODES[node_id]
        widgets = [{**widget, "value": settings.get((node_id, widget["name"]), widget.get("value", widget["default"]))} for widget in node["metadata"].get("widgets", [])]
        slots = list(range(len(above)))
        code, problems = resolve_references(node["content"], widgets, "python", [{"slot": slot} for slot in slots])
        assert not problems, (node_id, problems)
        key = hashlib.sha256(json.dumps([node_id, code, [one for one, _ in above]]).encode("utf-8")).hexdigest()
        if key not in self.kept:
            values = [value for _, value in above]
            self.kept[key] = call_as_node(textwrap.indent(code, "    "), self._names(self.folder / key[:16]), values[0] if len(values) == 1 else values, slots)
        return key, self.kept[key]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    folder = tmp_path_factory.mktemp("taxivis")
    staged = stage_package_modules({"root": str(REPO / "packages" / "curio.trips@1" / "sources"), "names": ["match_trips"]}, str(folder))
    with importable(str(folder / staged["root"]), staged["names"]):
        yield Run(folder)


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def test_only_the_two_loading_nodes_name_the_city():
    """No other node's code, document, settings, title or goal holds a place, a date, a money, a unit or a coordinate of it."""
    words = re.compile(r"new.york|\bnyc\b|manhattan|harlem|midtown|village|\bjfk\b|laguardia|newark|dollar|\bmiles?\b|epsg:(?!4326)|\b20\d\d\b|-7[34]\.\d|\b40\.\d", re.IGNORECASE)
    for name, node in NODES.items():
        said = json.dumps([node["content"], node["title"], node["goal"], node["metadata"]], ensure_ascii=False)
        assert bool(words.search(said)) == (name in LOADING), (name, words.findall(said))


def _panes(**values) -> list[dict]:
    """The histogram and the scatter plot of *What trips are like*, with the *values* of its menus written in."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    node = NODES["amount-panes"]
    widgets = [{**widget, "value": values.get(widget["name"], widget["default"])} for widget in node["metadata"]["widgets"]]
    text, problems = resolve_references(node["content"], widgets, "json", [{"slot": 0}], grammar="vega-lite")
    assert not problems, problems
    return json.loads(text)["vconcat"][1]["hconcat"]


def test_a_brush_names_a_column_that_the_dots_of_the_maps_carry(run):
    """A brush reaches a map as a column and its range. The axis under it is the column that the menu names, and both the chart
    and the maps have it."""
    assert AMOUNTS == CHOICES["amount-panes", "across"] == CHOICES["amount-panes", "up"]
    dots, rows, _ = run.of("amounts-of-trips")
    ends = run.of("trip-ends")
    for amount in AMOUNTS:
        bars, points = _panes(amount=amount, across=amount, up="minutes")
        (brushed,) = [layer for layer in bars["layer"] if "params" in layer]
        assert brushed["encoding"]["x"]["field"] == amount and "bin" not in brushed["encoding"]["x"]
        assert [points["encoding"][axis]["field"] for axis in "xy"] == [amount, "minutes"]
        assert all(amount in table.columns for table in (dots, rows, ends["starts"], ends["ends"])), amount


def test_the_charts_first_table_is_the_small_one(run):
    """A chart that is linked marks each row of its first table at every move of a brush: 6,000 dots, not 104,304 trips."""
    bars, points = _panes()
    assert (points["data"]["name"], bars["data"]["name"]) == ("input_0", "input_1")
    dots, rows, _ = run.of("amounts-of-trips")
    assert (len(dots), len(rows)) == (6_000, 104_304)


def test_each_measure_of_the_second_map_is_a_column(run):
    places, _, _ = run.of("counts-by-place")
    assert set(CHOICES["place-maps", "measure"]) <= set(places.columns)


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------

def _per_hundred(row) -> float:
    return round(100 * row["start there"] / row["end there"], 1)


def test_in_harlem_45_trips_start_for_every_100_that_end(run):
    hours, series, _ = run.of("counts-by-time")
    totals = hours.drop_duplicates("number").set_index("query")[["start there", "end there"]]
    assert totals.to_dict("index") == {
        "Harlem, East Harlem": {"start there": 91_000, "end there": 201_000}, "Midtown": {"start there": 2_433_000, "end there": 2_363_600},
        "Upper East Side": {"start there": 2_012_100, "end there": 1_914_800}, "The Villages": {"start there": 1_589_200, "end there": 1_343_800}}
    assert [_per_hundred(row) for _, row in totals.iterrows()] == [45.3, 102.9, 105.1, 118.3]
    # Far fewer start there at night than in the morning.
    harlem = hours[hours["number"] == 1].pivot(index="hour", columns="of", values="trips")
    by_part = {part: _per_hundred(harlem.loc[held].sum()) for part, held in (("7 to 9", [7, 8, 9]), ("10 to 21", list(range(10, 22))), ("22 to 4", [22, 23, 0, 1, 2, 3, 4]))}
    assert by_part == {"7 to 9": 82.7, "10 to 21": 46.0, "22 to 4": 28.4}
    # The hours of the day and the days of the month hold the same trips.
    assert (series.groupby(["number", "of"])["trips"].sum() == hours.groupby(["number", "of"])["trips"].sum()).all()


def test_the_places_with_the_fewest_starts_for_their_ends(run):
    """Of the 40 places where most trips end, as *Places compared* ranks them, held to a count of the trips themselves."""
    places, few, _ = run.of("counts-by-place")
    trips = run.of("matched-trips")["trips"]
    known = places.dropna(subset="starts for every 100 ends")
    lowest = known.nlargest(40, "trips that end").nsmallest(8, "starts for every 100 ends")
    assert lowest["place"].tolist() == ["Bushwick", "Bedford-Stuyvesant", "Washington Heights", "Park Slope", "Fort Greene", "Jackson Heights", "Harlem", "East Harlem"]
    for _, row in lowest.iterrows():
        starts, ends = ((trips[end] == row["place"]).sum() for end in ("start_place", "end_place"))
        assert (row["trips that start"], row["trips that end"], row["starts for every 100 ends"]) == (100 * starts, 100 * ends, round(100 * starts / ends, 2))
    # Too few trips say nothing: that place has no number, and the map draws it under a gray.
    assert (len(places), len(known), len(few)) == (132, 60, 72) and (places.loc[places["starts for every 100 ends"].isna(), START_SHARE] == 50).all()
    # The map's share says the same of each place: 50 is as many starts as ends, and twice as many lies as far from it as half.
    ratio = known["starts for every 100 ends"] / 100
    assert ((known[START_SHARE] - 100 * ratio / (1 + ratio)).abs() < 0.02).all()
    share = known.set_index("place")[START_SHARE].round()
    assert share[["Bushwick", "Midtown", "LaGuardia Airport", "JFK Airport"]].tolist() == [8, 51, 62, 71]
    assert known["trips that end"].min() >= 5_000 > places.loc[places["starts for every 100 ends"].isna(), "trips that end"].max()


# ---------------------------------------------------------------------------
# Which trips, and what is asked of them
# ---------------------------------------------------------------------------

def _hours(trips, *hours):
    return trips["started"].dt.strftime("%H").isin([f"{hour:02d}" for hour in hours])


MONTH = "1 to 31 January 2013"
#: Some settings of *Which trips*, the trips they keep, said in another way, and the words the charts' titles get.
KEPT = {
    "every trip": ({}, lambda trips: trips["trip"].notna(), MONTH),
    "a day": ({"first": "Tuesday 8 January 2013", "span": "a day"}, lambda trips: trips["started"].dt.day == 8, "8 January 2013"),
    "a week": ({"first": "Friday 4 January 2013", "span": "a week"}, lambda trips: trips["started"].dt.day.between(4, 10), "4 to 10 January 2013"),
    "past the last day": ({"first": "Wednesday 30 January 2013", "span": "two weeks"}, lambda trips: trips["started"].dt.day >= 30, "30 to 31 January 2013"),
    "weekends": ({"days": "weekends"}, lambda trips: trips["started"].dt.day_name().str.startswith("S"), f"{MONTH}, weekends"),
    "rush hours": ({"hours": "rush hours"}, lambda trips: _hours(trips, 7, 8, 9, 16, 17, 18), f"{MONTH}, rush hours"),
    "nights": ({"hours": "nights"}, lambda trips: _hours(trips, 22, 23, 0, 1, 2, 3, 4), f"{MONTH}, nights"),
    "ticked": ({"days": "the ticked days", "ticked_days": ["Mon", "Wed"], "hours": "the ticked hours", "ticked_hours": ["15", "16"]},
               lambda trips: trips["started"].dt.day_name().isin(["Monday", "Wednesday"]) & _hours(trips, 15, 16), f"{MONTH}, Mon, Wed, from 15:00, 16:00"),
    "none ticked": ({"days": "the ticked days", "hours": "the ticked hours"}, lambda trips: trips["trip"].notna(), MONTH),
    "two amounts": ({"amount": "minutes", "range": [0, 10], "and_amount": "fare", "and_range": [5, 20]},
                    lambda trips: (trips["ended"] >= trips["started"]) & (trips["ended"] - trips["started"] <= "10min") & (trips["fare"] >= 5) & (trips["fare"] <= 20),
                    f"{MONTH}, minutes from 0 to 10, fare from 5 to 20"),
}


@pytest.mark.parametrize("settings, passes, said", KEPT.values(), ids=KEPT)
def test_which_trips_keeps_what_it_says(run, settings, passes, said):
    trips, kept = run.of("taxi-records"), run.of("trips-that-pass", which(**settings))
    assert kept["trip"].tolist() == trips.loc[passes(trips), "trip"].tolist() and len(kept) > 0
    assert kept["shown"].unique().tolist() == [said]


def _tables(made) -> list:
    """The tables among what a node hands on, in their order."""
    return [held for held in (made.values() if isinstance(made, dict) else made) if hasattr(held, "columns")]


@pytest.mark.parametrize("settings", [{}, ask(place="all trips", others=False), ask(place="Harlem", going_to="Midtown")], ids=["the four", "all trips alone", "from one to another"])
def test_when_nothing_passes_no_node_stops_and_the_titles_say_so(run, settings):
    """A visitor can ask for a range that no trip has. Each view then gets the columns it reads, and no trip."""
    nothing = {**settings, **which(amount="minutes", range=[-5, -1])}
    assert run.of("trips-that-pass", nothing).empty
    for view in VIEWED:
        usual, empty = _tables(run.of(view, settings)), _tables(run.of(view, nothing))
        assert [list(table.columns) for table in empty] == [list(table.columns) for table in usual], view
    places, few, _ = run.of("counts-by-place", nothing)
    _, series, queries = run.of("counts-by-time", nothing)
    maps, *_ = run.of("small-map-cells", nothing)
    assert places["trips that start"].sum() == places["trips that end"].sum() == maps["trips"].sum() == 0 and len(few) == len(places) == 132 and series.empty
    assert queries["shown"].unique().tolist() == maps["shown"].unique().tolist() == ["no trip passes: choose more days or hours, or a wider range"]


def test_when_nothing_passes_the_node_prints_what_was_asked(run, capsys):
    run.of("trips-that-pass", which(days="weekends", amount="fare", range=[-5, -1]))
    assert "No trip passes: 1 to 31 January 2013, weekends, fare from -5 to -1. Choose more days or hours, or a wider range." in capsys.readouterr().out


#: Some settings of *Ask about*: the query that they ask about, how many trips it takes, and how many queries there are.
ASKED = {
    "the first": ({}, "Harlem, East Harlem", 2_718, 4),
    "the first, by its starts": ({"end": "start there"}, "From Harlem, East Harlem", 910, 5),
    "the first, by its ends": ({"end": "end there"}, "To Harlem, East Harlem", 2_010, 5),
    "from the first to another": ({"going_to": "Midtown"}, "Harlem, East Harlem to Midtown", 61, 5),
    "one that is there already": ({"place": "Midtown"}, "Midtown", 42_854, 4),
    "one place of the first": ({"place": "Harlem"}, "Harlem", 1_724, 5),
    "another place": ({"place": "JFK Airport"}, "JFK Airport", 3_005, 5),
    "another place alone": ({"place": "JFK Airport", "others": False}, "JFK Airport", 3_005, 1),
    "from one to another": ({"place": "Harlem", "going_to": "JFK Airport"}, "Harlem to JFK Airport", 4, 5),
    "all trips": ({"place": "all trips"}, "All trips", 144_897, 5),
    "a place of no trip": ({"place": "Woodrow"}, "Woodrow", 0, 5),
    "few trips alone": ({"place": "Bay Ridge", "end": "start there", "others": False}, "From Bay Ridge", 6, 1),
}


@pytest.mark.parametrize("settings, about, taken, queries", ASKED.values(), ids=ASKED)
def test_ask_about_makes_the_query_it_says(run, settings, about, taken, queries):
    """The others stay as they were, in their order and with their numbers, so no color changes."""
    asked, matched = run.of("asked-about", ask(**settings)), run.of("matched-trips", ask(**settings))
    table = matched["queries"]
    assert asked["about"]["name"].tolist() == [about] and len(table) == queries
    assert table.loc[table["query"] == about, "trips"].tolist() == [taken] == [(matched["matches"]["query"] == about).sum()]
    if settings.get("others", True):
        assert table["query"].tolist()[:4] == ["Harlem, East Harlem", "Midtown", "Upper East Side", "The Villages"]


def test_a_neighborhood_moved_into_a_group_is_asked_for_with_it(run, monkeypatch):
    """The edit that *Queries* gets when a person picks a group for a neighborhood under **Edit areas**."""
    node = NODES["drawn-queries"]
    edits, rest = node["content"].split("], key=")
    moved = '    {"op": "set", "ids": ["Chelsea"], "column": "query", "value": "The Villages"},\n'
    monkeypatch.setitem(node, "content", f"{edits}{moved}], key={rest}")
    queries, (hours, _, _) = run.of("matched-trips")["queries"], run.of("counts-by-time")
    assert dict(zip(queries["query"], queries["trips"])) == {"Harlem, East Harlem": 2_718, "Midtown": 42_854, "Upper East Side": 32_561, "The Villages": 40_458}
    villages = hours[hours["query"] == "The Villages"].iloc[0]
    assert (villages["start there"], villages["end there"]) == (2_572_100, 2_230_400)


def test_the_menus_list_the_days_of_the_trips_and_the_names_of_the_places(run):
    lists = run.of("menu-lists")
    assert lists["days"][:2] == ["the first day", "Tuesday 1 January 2013"] and len(lists["days"]) == 1 + 31
    assert lists["places"][:3] == ["the first one asked about", "all trips", "Annandale"] and len(lists["places"]) == 2 + 132
    assert lists["going_to"] == ["anywhere", *lists["places"][2:]]


# ---------------------------------------------------------------------------
# What the views draw
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("settings", [{}, {**ask(place="JFK Airport"), **which(hours="nights")}], ids=["as it opens", "JFK at night"])
def test_the_dots_of_the_chart_and_of_the_maps_are_the_same_trips(run, settings):
    """Two nodes draw the sample, one for *What trips are like* and one for the maps, so a brush lights the same trips on both."""
    import numpy as np
    import pandas as pd

    dots, rows, _ = run.of("amounts-of-trips", settings)
    ends, matches = run.of("trip-ends", settings), run.of("matched-trips", settings)["matches"].set_index("match")
    per_query = matches.groupby("number").size().clip(upper=1500)
    assert dots.groupby("number").size().to_dict() == per_query.to_dict() and len(rows) == len(matches)
    dots = dots.set_index("match")
    assert dots.index.is_unique and set(dots.index) <= set(matches.index)
    for end in ("start", "end"):
        drawn, trips = ends[f"{end}s"].set_index("match"), matches.loc[dots.index]
        assert drawn.index.tolist() == trips.index[trips[f"{end}_lon"].notna()].tolist()
        pd.testing.assert_frame_equal(pd.DataFrame(drawn[AMOUNTS]), dots.loc[drawn.index, AMOUNTS])
        assert np.allclose(drawn.get_coordinates(), trips.loc[drawn.index, [f"{end}_lon", f"{end}_lat"]])


def test_the_farthest_hundredth_of_an_amount_is_left_out(run):
    _, rows, _ = run.of("amounts-of-trips")
    matches = run.of("matched-trips")["matches"]
    for amount, column in (("fare", "fare"), ("kilometres", "distance"), ("tip", "tip")):
        most = matches[column].round(2).quantile(0.99)
        assert rows[amount].max() <= most < matches[column].max() and rows[amount].notna().sum() == (matches[column].round(2) <= most).sum()
    assert rows["hour of the day"].notna().all() and rows["hour of the day"].between(0, 24).all()


def test_the_two_maps_of_trip_ends_share_one_range_that_says_trips(run):
    """The busiest 3% of the cells have the darkest color, for as many trips on both maps. A cell holds the trips inside it."""
    import geopandas as gpd
    import numpy as np
    from shapely import box

    density = run.of("trip-ends")["density"]
    bands, trips = density.read(), run.of("matched-trips")["matches"].drop_duplicates("trip")
    assert [band.max() for band in bands] == [2_800, 2_800] and [band[band > 0].min() for band in bands] == [100, 100]
    assert min((band == 2_800).sum() / (band > 0).sum() for band in bands) == pytest.approx(0.03, abs=0.005)
    for band, end in zip(bands, ("start", "end")):
        row, column = divmod(int(np.where(band < 2_800, band, 0).argmax()), density.width)
        (west, north), (east, south) = density.transform * (column, row), density.transform * (column + 1, row + 1)
        points = gpd.GeoSeries(gpd.points_from_xy(trips[f"{end}_lon"], trips[f"{end}_lat"]), crs=4326).to_crs(density.crs)
        assert 100 * points.within(box(west, south, east, north)).sum() == band[row, column] > 1_000


@pytest.mark.parametrize("settings, of_the_area", [({}, 0.51), (ask(others=False), 0.47), (ask(place="JFK Airport"), 1.12)], ids=["as it opens", "Harlem alone", "with JFK"])
def test_both_maps_of_trip_ends_open_over_what_is_asked_about(run, settings, of_the_area):
    """They stand at a row that looks down. From there a map three quarters as wide as high shows every outline asked about and
    nearly all the trips' ends. As it opens, that is about half of the area each way."""
    import numpy as np
    from shapely import box

    made, matches = run.of("trip-ends", settings), run.of("matched-trips", settings)["matches"]
    (view,) = made["seen_from"].geometry
    assert made["seen_from"][["bearing", "pitch"]].to_numpy().tolist() == [[0, -90]] and made["seen_from"].crs.axis_info[0].unit_name == "metre"
    high = 2 * view.z * math.tan(math.radians(45) / 2)
    west, south, east, north = made["area"].to_crs(made["seen_from"].crs).total_bounds
    assert high / (north - south) == pytest.approx(of_the_area, abs=0.01)
    shown = box(view.x - 0.375 * high, view.y - high / 2, view.x + 0.375 * high, view.y + high / 2)
    assert made["queries"].to_crs(made["seen_from"].crs).within(shown).all()
    ends = np.r_[matches[["start_lon", "start_lat"]].dropna(), matches[["end_lon", "end_lat"]].dropna()]
    west, south, east, north = made["seen_from"].set_geometry([shown]).to_crs(4326).total_bounds
    inside = (ends[:, 0] > west) & (ends[:, 0] < east) & (ends[:, 1] > south) & (ends[:, 1] < north)
    assert inside.mean() > 0.94


def test_the_small_maps_add_up_to_the_trips_asked_about(run):
    maps, cells, hours, outlines = run.of("small-map-cells")
    assert maps.groupby("split")["of"].unique().map(list).to_dict() == {"part of the day": [6], "day": [14], "weekday": [7], "query": [4]}
    totals = maps.groupby(["split", "show"])["trips"].sum()
    for show, trips in (("where its trips go", 91_000), ("where its trips come from", 201_000)):
        assert totals["part of the day", show] == totals["weekday", show] == trips
    assert maps.loc[(maps["split"] == "query") & (maps["show"] == "where its trips go"), "trips"].tolist() == [91_000, 2_433_000, 2_012_100, 1_589_200]
    assert (hours.groupby("map")["trips"].sum() == maps.set_index("map")["trips"]).all()
    # A square of 120 by 120 cells holds most of them, each cell once for each map.
    assert cells[["x", "y"]].min().min() >= 0 and cells[["x", "y"]].max().max() <= 119 and not cells.duplicated(["map", "x", "y"]).any()
    drawn = 100 * cells.groupby("map")["count"].sum() / maps.set_index("map")["trips"]
    assert drawn.max() <= 1 and drawn.min() > 0.8 and drawn.mean() > 0.9
    assert outlines["shape"].nunique() > 40 and outlines[["x", "y"]].min().min() >= 0 and outlines[["x", "y"]].max().max() <= 120


@pytest.mark.parametrize("settings, most", [({}, 9.5), (ask(place="all trips"), 14)], ids=["as it opens", "all trips"])
def test_the_dashboards_page_stays_far_from_its_limit(run, settings, most):
    """What the page carries, by the server's own rule, in MB of the 25 it may."""
    import rasterio
    from utk_curio.backend.app.projects.dashboard_payload import DEFAULT_PAYLOAD_LIMIT_BYTES, dashboard_source_node_ids
    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.envelopes import envelope_json

    carried = dashboard_source_node_ids({"dataflow": FLOW})
    assert carried == {"asked-about", "menu-lists", "counts-by-place", "counts-by-time", "amounts-of-trips", "trip-ends", "small-map-cells"}
    size = 0
    for name in carried:
        made = run.of(name, settings)
        size += len(envelope_json(parsers.parseOutput(made)).encode("utf-8"))
        rasters = [held for held in (made.values() if isinstance(made, dict) else ()) if isinstance(held, rasterio.io.DatasetReader)]
        size += sum(4 * Path(raster.name).stat().st_size / 3 for raster in rasters)
    assert size / 2 ** 20 < most < DEFAULT_PAYLOAD_LIMIT_BYTES / 2 ** 20 * 0.6


# ---------------------------------------------------------------------------
# What is not there gets no number, and what is there is not left out
# ---------------------------------------------------------------------------

def _with_edits(monkeypatch, *edits, at_first=True):
    """The dataflow with these edits in *Queries*, as its map's form writes them; without the one it opens with when *at_first* is off."""
    node = NODES["drawn-queries"]
    before, rest = node["content"].split("], key=")
    if not at_first:
        before = before[:before.index("[") + 1] + "\n"
    monkeypatch.setitem(node, "content", before + "".join(f"    {edit!r},\n" for edit in edits) + "], key=" + rest)


def _drawn(layer: str, kind: str, corners: list, **values) -> dict:
    return {"op": "add", "id": 1, "layer": layer, "crs": "EPSG:4326", "values": values, "geometry": {"type": kind, "coordinates": [corners] if kind == "Polygon" else corners}}


#: A region of the city's south end, and an arrow from Harlem into it.
SOUTH_END = [[-74.02, 40.70], [-73.98, 40.70], [-73.98, 40.725], [-74.02, 40.725], [-74.02, 40.70]]
ARROW = [[-73.945, 40.811], [-74.0, 40.712]]


@pytest.mark.parametrize("end, here, there, unasked, has, lacks", [
    ("start there", "start there", "end there", COMING, "91,000 start", "end"), ("end there", "end there", "start there", GOING, "201,000 end", "start"),
], ids=["by its starts", "by its ends"])
def test_an_end_that_is_not_asked_for_has_no_number(run, end, here, there, unasked, has, lacks):
    """Of a query by one end alone, no view says that the other end has no trip: it was not asked for."""
    settings = ask(end=end)
    hours, series, _ = run.of("counts-by-time", settings)
    fifth = hours[hours["number"] == 5]
    assert fifth[there].isna().all() and fifth.loc[fifth["of"] == there, "trips"].isna().all() and (fifth.loc[fifth["of"] == here, "trips"] > 0).all()
    assert series.loc[series["number"] == 5, "of"].unique().tolist() == [here]
    assert fifth["says"].unique().tolist() == [has] and lacks not in fifth["says"].iloc[0]
    assert fifth["balance"].unique().tolist() == [f"only its {end.split()[0]}s are asked for"]
    assert hours.loc[hours["number"] == 1, ["says", "balance"]].drop_duplicates().to_numpy().tolist() == [["91,000 start, 201,000 end", "45 for every 100 that end"]]
    places, _, _ = run.of("counts-by-place", settings)
    asked_for = COMING if unasked == GOING else GOING
    assert places[unasked].isna().all() and places[asked_for].notna().all() and places[asked_for].sum() > 90

    maps, _, by_hour, _ = run.of("small-map-cells", settings)
    show, other = SHOWS if unasked == GOING else SHOWS[::-1]
    own = maps[(maps["split"] != "query") & (maps["show"] == show)]
    assert own["trips"].isna().all() and not by_hour["map"].isin(own["map"]).any()
    assert own["says"].str.contains(f"only the trips that {end} are asked for. Under Show, choose {other}", regex=False).all()
    of_queries = maps[(maps["split"] == "query") & (maps["show"] == show)]
    assert of_queries["trips"].notna().tolist() == [True] * 4 + [False]


def test_a_place_where_no_trip_starts_or_ends_has_a_zero(run):
    """That was asked for. A share of no trip at all is still no number."""
    settings = ask(place="Woodrow")
    fifth = run.of("counts-by-time", settings)[0].query("number == 5")
    assert (fifth[["start there", "end there"]] == 0).all(axis=None) and fifth["balance"].unique().tolist() == ["none ends there"]
    assert run.of("counts-by-place", settings)[0][[GOING, COMING]].isna().all(axis=None)
    maps = run.of("small-map-cells", settings)[0]
    assert (maps.loc[maps["split"] != "query", "trips"] == 0).all()


def test_the_second_map_is_gray_where_its_measure_has_no_number():
    """Autark draws a layer whose measure has no number at all in the layer's own color, and refuses to run when that layer has the legend.
    The map's legend is then that of its only other layer colored by value, so there is none."""
    balance, measure = json.loads(NODES["place-maps"]["content"].replace("[!! measure !!]", "a measure"))["map"]
    (layer,) = [layer for layer in measure["layerRefs"] if layer.get("getFnv") == "a measure"]
    assert layer["color"] and layer["isColorMap"] is True and "legend" not in layer
    assert [layer["title"] for layer in measure["layerRefs"] if "getFnv" in layer] == ["a measure"]
    assert [layer["getFnv"] for layer in balance["layerRefs"] if layer.get("legend")] == [START_SHARE]


def test_trips_under_way_are_counted_in_each_hour_of_the_window(run):
    """Of the 60 trips that start from 8:00 to 8:59 on Monday and take ten minutes, ten are still under way at nine, when none starts."""
    given = _rough_city()
    _, series, _ = run.of("counts-by-time", given=given)
    assert series.groupby("of").size().to_dict() == {"end there": 48, "start there": 48}, "two days of 24 hours"
    ends = series[series["of"] == "end there"].set_index("at")
    assert ends.loc["2019-05-06 08:00", ["trips", "under way"]].tolist() == [120, 120] and ends.loc["2019-05-06 09:00", ["trips", "under way"]].tolist() == [0, 20]
    assert ends["under way"].sum() == 120 + 20 + 2 + 2
    # The hours that a visitor leaves out are no hours of the window.
    _, series, _ = run.of("counts-by-time", which(hours="the ticked hours", ticked_hours=["8", "18"]), given)
    assert series["at"].dt.hour.unique().tolist() == [8, 18] and series.loc[series["of"] == "end there", "under way"].sum() == 120
    assert "'Under way an hour, mean of each ' + step" in NODES["through-the-days"]["content"]


def test_all_trips_under_way_in_harlem_are_counted(run):
    """Held to a count of the trips themselves, hour by hour, of a week in which hours pass with no trip from there."""
    import pandas as pd

    settings = which(first="Friday 4 January 2013", span="a week")
    _, series, _ = run.of("counts-by-time", settings)
    trips = run.of("matched-trips", settings)["matches"].query("number == 1 and starts_here")
    counted = series[(series["number"] == 1) & (series["of"] == "start there")].set_index("at")
    first, last = trips["started"].dt.floor("h"), trips[["started", "ended"]].max(axis=1).dt.floor("h")
    assert len(counted) == 7 * 24 and (counted["trips"] == 0).any()
    for hour, row in counted.iterrows():
        assert row["under way"] == 100 * ((first <= hour) & (last >= hour)).sum(), hour
    assert counted.loc[counted["trips"] == 0, "under way"].sum() > 0 and isinstance(counted.index, pd.DatetimeIndex)


def test_going_to_starts_from_a_region_too(run, monkeypatch):
    """What the first query holds is every place and region with its name, and each is a start."""
    monkeypatch.setitem(NODES["city-places"], "content", NODES["city-places"]["content"].replace("places[\"query\"] = places[\"place\"].map(asked)", "places[\"query\"] = None"))
    _with_edits(monkeypatch, _drawn("regions", "Polygon", SOUTH_END, query="the south end", counts="either"))
    trips = run.of("matched-trips", ask(going_to="Midtown"))["queries"].set_index("query")["trips"]
    import geopandas as gpd
    from shapely.geometry import Polygon

    every = run.of("matched-trips")["trips"]
    inside = gpd.GeoSeries(gpd.points_from_xy(every["start_lon"], every["start_lat"]), crs=4326).intersects(Polygon(SOUTH_END)).to_numpy()
    assert trips.to_dict() == {"the south end": trips["the south end"], "the south end to Midtown": (inside & (every["end_place"] == "Midtown")).sum()} and trips.min() > 100


def test_going_to_starts_from_the_places_and_the_region_of_one_query(run, monkeypatch):
    _with_edits(monkeypatch, _drawn("regions", "Polygon", SOUTH_END, query="Harlem, East Harlem", counts="either"))
    alone = run.of("matched-trips", ask(going_to="Midtown"))["queries"].set_index("query")["trips"]["Harlem, East Harlem to Midtown"]
    assert alone > 61 + 100, "the 61 of the two neighborhoods, and those of the region"


def test_going_to_is_left_out_where_the_first_query_is_an_arrow(run, monkeypatch, capsys):
    monkeypatch.setitem(NODES["city-places"], "content", NODES["city-places"]["content"].replace("places[\"query\"] = places[\"place\"].map(asked)", "places[\"query\"] = None"))
    _with_edits(monkeypatch, _drawn("arrows", "LineString", ARROW, query="downtown"))
    asked = run.of("asked-about", ask(going_to="Midtown"))
    assert asked["about"]["name"].tolist() == ["downtown"]
    assert "downtown has no place and no region to go from, so Going to is left out. Pick a place under Place" in capsys.readouterr().out
    assert run.of("matched-trips", ask(going_to="Midtown"))["queries"]["query"].tolist() == ["downtown"]


def test_all_trips_to_a_place_are_those_that_end_there(run):
    table = run.of("matched-trips", ask(place="all trips", going_to="Midtown", others=False))["queries"]
    assert table[["query", "counts"]].to_numpy().tolist() == [["To Midtown", "end"]] and 0 < table["trips"].iloc[0] < 42_854


def test_a_name_with_blanks_around_it_is_the_same_name(run):
    given = _rough_city()
    places = given["city-places"]["places"]
    given["city-places"]["places"] = places.assign(place=[" Sé", "Bairro B1 ", "Luz", "Brás"], query=["centro ", None, None, " "])
    lists = run.of("menu-lists", given=given)
    assert lists["places"][2:] == ["Bairro B1", "Brás", "Luz", "Sé"]
    for settings, taken in ((ask(place="Bairro B1", others=False), {"Bairro B1": 90}), (ask(place="Bairro B1", going_to="Sé", others=False), {"Bairro B1 to Sé": 60})):
        table = run.of("matched-trips", settings, given)["queries"]
        assert dict(zip(table["query"], table["trips"])) == taken, settings
    counted = run.of("counts-by-place", given=given)[0]
    assert dict(zip(counted["place"].str.strip(), counted["trips that end"])) == {"Sé": 124, "Bairro B1": 60, "Luz": 0, "Brás": 0}


@pytest.mark.parametrize("settings", [ask(place="JFK Airport", others=False), ask(place="JFK Airport"), ask(place="Harlem", going_to="JFK Airport", others=False)],
                         ids=["alone", "beside the others", "as where they go"])
def test_a_place_that_was_taken_off_the_map_is_told_and_takes_no_trip(run, monkeypatch, capsys, settings):
    """The menus list the places as they are loaded. An answer with every trip would be of another question."""
    _with_edits(monkeypatch, {"op": "remove", "ids": ["JFK Airport"]})
    table, asked = run.of("matched-trips", settings)["queries"], run.of("asked-about", settings)
    (about,) = asked["about"]["name"]
    assert "no place here" in about and table.loc[table["query"] == about, "trips"].tolist() == [0] and "All trips" not in table["query"].tolist()
    assert "JFK Airport is no place of the map in Queries, so this query takes no trip. Pick another" in capsys.readouterr().out
    for view in VIEWED:
        run.of(view, settings)


#: Names that the nodes give to columns of their own.
OWN_NAMES = ["minutes", "kilometres", "fare a km", "km an hour", "hour of the day", "number", "query", "match", "shown", "window", "at", "of", "hour", "map", "x", "y", "count", "size",
             "trips", "starts_here", "start_x", "end_place", "geometry", "says", "level_0", "index"]


def test_a_column_of_the_trips_own_stops_no_node_whatever_its_name(run):
    given = _rough_city()
    trips = given["taxi-records"]
    usual = {view: run.of(view, given=given) for view in VIEWED}
    odd = {"taxi-records": trips.assign(**{name: 7.5 for name in OWN_NAMES}, espera=trips["started"] - trips["started"].min(), pedágio=3.5), "city-places": given["city-places"]}
    for view, told in usual.items():
        made = run.of(view, given=odd)
        assert [len(table) for table in _tables(made)] == [len(table) for table in _tables(told)], view
    dots, _, _ = run.of("amounts-of-trips", given=odd)
    assert dots["minutes"].max() == 15 and dots["kilometres"].max() == 4 and (dots["pedágio"] == 3.5).all(), "the menus' own amounts, and a toll as it came"


def _of_the_series(series, show: str) -> float:
    """What *Through the days* makes of a table of sums, all of its rows as one step, for one choice of **Show**."""
    how = re.search(rf"show === '{show}' \? (.*?) : (?:show ===|null)", NODES["through-the-days"]["content"]).group(1)
    how = re.sub(r"datum(?:\.(\w+)|\['([^']+)'\])", lambda found: f"held[{(found[1] or found[2])!r}]", how)
    return eval(how, {"held": series.sum(numeric_only=True).to_dict()})  # noqa: S307 - the example's own arithmetic


@pytest.mark.parametrize("share", [0.3, 1], ids=["a share", "every trip on file"])
def test_a_mean_divides_by_the_trips_that_have_the_value_and_nothing_is_rounded_before(run, share):
    """Of four trips from one place, one lacks its distance, one its fare and two their tip. The map and the chart say the same."""
    import pandas as pd

    given = _rough_city()
    trips = given["taxi-records"].iloc[:4].assign(share=share, distance=[0.42, 1.37, None, 2.0], fare=[4.0, 6.5, 9.0, None], tip=[1.0, None, None, 0.5])
    given = {**given, "taxi-records": trips}
    settings = ask(place="12", others=False)
    _, series, _ = run.of("counts-by-time", settings, given)
    series = series[series["of"] == "start there"]
    right = {"fare a trip": 19.5 / 3, "tip a trip": 0.75, "fare a km": 10.5 / 1.79, "tip a km": 1.5 / 2.42, "km a trip": 3.79 / 3, "minutes a trip": 10, "km an hour": 60 * 3.79 / 30}
    assert {show: _of_the_series(series, show) for show in right} == pytest.approx(right)
    place = run.of("counts-by-place", settings, given)[0].set_index("place").loc[12]
    assert place[["fare a km", "tip a trip", "minutes a trip"]].tolist() == pytest.approx([right["fare a km"], right["tip a trip"], 10], abs=0.006)
    assert _of_the_series(series, "trips") == pytest.approx(4 / share)
    # One trip in an hour of its own keeps its own distance.
    alone = pd.concat([trips.iloc[:1].assign(started=lambda one: one["started"] + pd.Timedelta(hours=3), ended=lambda one: one["ended"] + pd.Timedelta(hours=3)), trips.iloc[1:]])
    _, series, _ = run.of("counts-by-time", settings, {**given, "taxi-records": alone})
    assert _of_the_series(series[series["at"].dt.hour == 11], "km a trip") == pytest.approx(0.42)


def test_a_day_with_no_amount_on_record_has_none(run):
    """Nobody recorded a tip there. An hour in which no trip starts does not turn that into a zero."""
    _, series, _ = run.of("counts-by-time", given=_rough_city())
    how = re.search(r"show === 'tips' \? (.*?) : show ===", NODES["through-the-days"]["content"]).group(1)
    assert series["with a tip"].sum() == 0 < series["trips"].sum() and "datum['with a tip']" in how


def test_an_end_that_lies_nowhere_near_is_left_out_of_the_maps(run):
    """Where nobody recorded an end some files say 0, 0, and others 999, 999. The zone of the city has no place for either."""
    import numpy as np

    given = _rough_city()
    trips = given["taxi-records"].copy()
    trips.loc[[0, 1], ["start_lon", "start_lat"]] = [[999.0, 999.0], [45.0, 0.0]]
    trips.loc[2, ["end_lon", "end_lat"]] = [999.0, 999.0]
    given = {**given, "taxi-records": trips}
    ends, usual = run.of("trip-ends", given=given), run.of("trip-ends", given=_rough_city())
    assert (len(ends["starts"]), len(ends["ends"])) == (90, 91) and np.isfinite(ends["starts"].get_coordinates()).all(axis=None)
    assert ends["seen_from"].distance(usual["seen_from"], align=False).iloc[0] < 200, "the maps open where they did"
    maps, cells, _, outlines = run.of("small-map-cells", given=given)
    assert len(cells) > 0 and outlines["shape"].nunique() == 2 and maps.loc[maps["split"] == "query", "trips"].tolist() == [64, 122]


@pytest.mark.parametrize("first, last, said", [
    ("2020-01-05", "2021-01-19", "5 January 2020 to 19 January 2021"), ("2020-03-02", "2021-03-01", "2 March 2020 to 1 March 2021"),
    ("2019-12-28", "2020-01-06", "28 December 2019 to 6 January 2020"), ("2020-03-02", "2020-04-01", "2 March to 1 April 2020"), ("2020-03-02", "2020-03-09", "2 to 9 March 2020"),
])
def test_a_span_over_two_years_names_both(run, first, last, said):
    import pandas as pd

    given = _rough_city()
    trips = given["taxi-records"].iloc[:2].assign(started=pd.to_datetime([f"{first} 08:00", f"{last} 09:00"]), ended=pd.to_datetime([f"{first} 08:10", f"{last} 09:10"]))
    assert run.of("trips-that-pass", given={**given, "taxi-records": trips})["shown"].unique().tolist() == [said]


def test_the_places_ask_for_either_end_without_the_edit_that_says_so(run, monkeypatch):
    _with_edits(monkeypatch, at_first=False)
    for name in ("the first", "the first, by its starts", "from the first to another", "one that is there already", "one place of the first", "another place"):
        settings, about, taken, queries = ASKED[name]
        table = run.of("matched-trips", ask(**settings))["queries"]
        assert len(table) == queries and table.loc[table["query"] == about, "trips"].tolist() == [taken], name


def test_the_first_14_days_are_named_where_there_are_more(run):
    for settings, cut in (({}, True), (which(first="Friday 4 January 2013", span="two weeks"), False)):
        maps = run.of("small-map-cells", settings)[0]
        assert maps.loc[maps["split"] == "day", "says"].str.endswith(", the first 14 days").all() == cut and maps["of"].max() == 14


# ---------------------------------------------------------------------------
# The walkthrough
# ---------------------------------------------------------------------------

def _walkthrough() -> str:
    """The walkthrough's words, each run of white space one space."""
    return " ".join(EXAMPLE.with_suffix(".md").read_text(encoding="utf-8").split())


def test_the_walkthrough_draws_every_node_and_prints_the_code_of_match_trips():
    said = EXAMPLE.with_suffix(".md").read_text(encoding="utf-8")
    assert sorted(re.findall(r"\[([a-z-]+) · ", said)) == sorted(set(NODES) - {"taxi-note"})
    assert f"```python\n{NODES['matched-trips']['content'].strip()}\n```" in said


def _told(run) -> list[str]:
    """What the walkthrough tells of a run, each sentence written with what the nodes give."""
    matched, matches = run.of("matched-trips"), run.of("matched-trips")["matches"]
    hours, series, _ = run.of("counts-by-time")
    places = run.of("counts-by-place")[0].set_index("place")
    dots, rows, _ = run.of("amounts-of-trips")
    balance = places["starts for every 100 ends"].dropna()

    def ratio(table):
        return f"{100 * table['start there'].sum() / table['end there'].sum():.0f}"

    parts = {"morning": [7, 8, 9], "day": list(range(10, 22)), "night": [22, 23, 0, 1, 2, 3, 4]}
    by_query = {name: held.pivot(index="hour", columns="of", values="trips") for name, held in hours.groupby("query")}
    of = {name: {part: ratio(held.loc[within]) for part, within in parts.items()} for name, held in by_query.items()}
    harlem = by_query["Harlem, East Harlem"]
    closest = 100 * harlem["start there"] / harlem["end there"]
    # The trips of each query that start in it: their fares and tips over their distance and their number.
    names = matches.drop_duplicates("number").set_index("number")["query"]
    sums = series[series["of"] == "start there"].groupby("number")[["trips", "fares", "tips", "kilometres"]].sum().rename(index=names).astype(float)
    fare, tip = sums["fares"] / sums["kilometres"], sums["tips"] / sums["trips"]
    from_there = matches[matches["starts_here"]]
    with_tip = from_there[from_there["tip"] > 0].groupby("query")["tip"].agg(["mean", "size"])
    recorded = with_tip["size"] / from_there.groupby("query").size()
    # Which trips a drag over the histogram from 20 to 32 minutes keeps, and where those lie that the maps light.
    known = rows.dropna(subset="minutes")
    long = known["minutes"].between(20, 32).groupby(known["number"].map(names)).mean()
    lit = matches.set_index("match").loc[dots.loc[dots["minutes"].between(20, 32), "match"]]
    ends, starts = (lit[end].isin(["Harlem", "East Harlem"]).sum() for end in ("end_place", "start_place"))
    night = run.of("counts-by-place", which(hours="nights"))[0].set_index("place")["starts for every 100 ends"]
    assert math.isnan(night["JFK Airport"]) and night.idxmax() == "LaGuardia Airport"
    others = ["Midtown", "Upper East Side", "The Villages"]
    assert (closest < 100).all() and with_tip["mean"].idxmax() == recorded.idxmin() == "Harlem, East Harlem"
    return [
        f"for every 100 taxi trips that ended in Harlem and East Harlem, {ratio(harlem)} started there. In Midtown it was {ratio(by_query['Midtown'])}.",
        f"from 22:00 to 5:00 Harlem's number is {of['Harlem, East Harlem']['night']}, and from 7:00 to 10:00 in the morning it is {of['Harlem, East Harlem']['morning']}.",
        f"Washington Heights has {balance['Washington Heights']:.0f}, Bedford-Stuyvesant {balance['Bedford-Stuyvesant']:.0f} and Bushwick {balance['Bushwick']:.0f}, "
        f"and in {(balance < 50).sum()} of the {len(balance)} neighborhoods with enough trips to say, fewer than half as many trips start as end.",
        f"{len(matched['trips']):,} trips of yellow taxis in January 2013, one in {1 / matched['trips']['share'].iloc[0]:.0f} of all",
        f"The outlines of {len(places)} neighborhoods",
        f"The query for Harlem takes {matched['queries']['trips'].iloc[0]:,} trips of the file.",
        f"the four take {len(matches):,} rows of {matches['trip'].nunique():,} trips.",
        *(f"| {name} | {held['start there'].sum():,.0f} | {held['end there'].sum():,.0f} | {ratio(held)} | {of[name]['morning']} | {of[name]['day']} | {of[name]['night']} |"
          for name, held in by_query.items()),
        f"In Harlem they bring more people than they take in every hour of the day. It comes closest at {closest.idxmax()}:00, with {closest.max():.0f}.",
        f"Harlem and East Harlem have {100 * harlem['start there'].sum() / (harlem['start there'].sum() + harlem['end there'].sum()):.0f}%, which is {ratio(harlem)} starts for every 100 ends.",
        f"JFK Airport has {places[START_SHARE]['JFK Airport']:.0f}%, or {balance['JFK Airport']:.0f} starts for every 100 ends, and LaGuardia {places[START_SHARE]['LaGuardia Airport']:.0f}%, or {balance['LaGuardia Airport']:.0f}.",
        "{:.1f}% of those from Harlem and East Harlem stay in Harlem, {:.1f}% go to the Upper East Side and {:.1f}% to the Upper West Side.".format(
            *places[GOING].nlargest(3)[["Harlem", "Upper East Side", "Upper West Side"]]),
        f"cells of {run.of('trip-ends')['density'].res[0]:.0f} metres",
        f"{long['Harlem, East Harlem']:.0%} of Harlem's trips take that long, and {long[others].max():.0%} of the others'.",
        f"about {round(ends, -1)} of the lit trips end in Harlem or East Harlem, and about {round(starts, -1)} start there.",
        f"At **nights**, {night['LaGuardia Airport']:.0f} trips start at LaGuardia Airport for every 100 that end there, and JFK Airport has too few to say.",
        f"a tip is {tip['Harlem, East Harlem']:.2f} dollars, less than from Midtown ({tip['Midtown']:.2f}) or the Villages ({tip['The Villages']:.2f}).",
        f"Over the trips with a tip on record it is {with_tip['mean'].max():.2f}, the most of the four.",
        f"Harlem has the fewest trips with one: {recorded['Harlem, East Harlem']:.0%}, where the others have {recorded[others].min():.0%} to {recorded[others].max():.0%}.",
        f"{fare['Harlem, East Harlem']:.2f} dollars a kilometre on trips from Harlem, where the others have {fare[others].min():.2f} to {fare[others].max():.2f}.",
    ]


def test_the_walkthrough_tells_the_numbers_of_a_run(run):
    text = _walkthrough()
    missing = [sentence for sentence in _told(run) if sentence not in text]
    assert not missing, "the walkthrough does not say, word for word:\n" + "\n".join(missing)


def test_the_walkthrough_says_how_right_the_estimates_are(run):
    """The interval of 95% of a ratio of two counts, as if the trips were independent."""
    def within(starts, ends):
        return 100 * starts / ends * 1.96 * math.sqrt(1 / starts + 1 / ends)

    harlem = run.of("matched-trips")["matches"].query("number == 1")
    assert 3 < within(harlem["starts_here"].sum(), harlem["ends_here"].sum()) < 4 and within(50, 100) / 50 == pytest.approx(1 / 3, abs=0.01)
    text = _walkthrough()
    assert "Harlem's 45 is right to within 4. The number of a place with 100 ends and 50 starts in the file is right to about a third." in text


# ---------------------------------------------------------------------------
# Another city
# ---------------------------------------------------------------------------

#: A corner of the area made up around Praça da República, in São Paulo.
WEST, SOUTH = -46.65, -23.55


def _rough_city() -> dict:
    """What the two loading nodes would hand on for 93 trips there, one in two of them all, with amounts in reais.

    The places are called by whole numbers: 11 and 12 lie side by side, 13 has no shape, and the outline of 14 crosses itself.
    On Monday 60 trips go from 12 to 11 at eight, and 30 from 11 to 12 at six in the evening. On Tuesday one comes from outside
    every place, one stays in 11 past midnight, and one lacks its end, its time and its distance. Nobody recorded a tip."""
    import geopandas as gpd
    import pandas as pd
    import shapely

    w, s = WEST, SOUTH
    places = gpd.GeoDataFrame({"place": [11, 12, 13, 14], "query": ["centro", None, None, " "]}, geometry=[
        shapely.box(w, s, w + .01, s + .01), shapely.box(w + .01, s, w + .02, s + .01), None,
        shapely.Polygon([(w, s + .01), (w + .02, s + .02), (w + .02, s + .01), (w, s + .02), (w, s + .01)])], crs=4326)
    at = {11: (w + .005, s + .005), 12: (w + .015, s + .005), "outside": (w - .005, s + .005), "unknown": (None, None)}
    rows = []
    for start, end, first, minutes, distance, fare, many in (
        (12, 11, "2019-05-06 08:00", 10, 2.0, 12.0, 60), (11, 12, "2019-05-06 18:00", 15, 4.0, 20.0, 30), ("outside", 11, "2019-05-07 10:00", 5, 0.1, 4.0, 1),
        (11, "unknown", "2019-05-07 12:00", None, None, 7.0, 1), (11, 11, "2019-05-07 23:50", 30, 1.0, 5.0, 1),
    ):
        for minute in range(many):
            started = pd.Timestamp(first) + pd.Timedelta(minutes=minute)
            rows.append((f"viagem {len(rows)}", started, pd.NaT if minutes is None else started + pd.Timedelta(minutes=minutes), *at[start], *at[end], distance, fare))
    trips = pd.DataFrame(rows, columns=["trip", "started", "ended", "start_lon", "start_lat", "end_lon", "end_lat", "distance", "fare"])
    trips = trips.assign(tip=None, passengers=[None, *[2] * (len(rows) - 1)], currency="reais", share=0.5)
    area = gpd.GeoDataFrame({"name": ["São Paulo"]}, geometry=[shapely.box(w - .01, s - .01, w + .03, s + .03).boundary], crs=4326)
    return {"taxi-records": trips, "city-places": {"area": area, "places": places}}


def test_a_rough_city_comes_out_as_worked_out_by_hand(run):
    given = _rough_city()
    places, few, outlines = run.of("counts-by-place", given=given)
    measures = ["trips that start", "trips that end", "starts for every 100 ends", START_SHARE, GOING, COMING, "fare a km", "minutes a trip"]
    by_place = places.set_index("place")[measures].astype(object).where(places.set_index("place")[measures].notna(), None)
    # 32 trips of the file start in 11 and 62 end there. 30 end in 12, which is too few to say. The fare of the trip whose
    # distance nobody knows is in no kilometre's: 605 reais over 121 km.
    assert by_place.to_dict("index") == {
        11: dict(zip(measures, (64, 124, 51.61, 34.04, 3.1, 1.6, 5.0, 15.5))), 12: dict(zip(measures, (120, 60, None, 50, 93.8, 96.8, 6.0, 10.0))),
        13: dict(zip(measures, (0, 0, None, 50, 0, 0, None, None))), 14: dict(zip(measures, (0, 0, None, 50, 0, 0, None, None)))}
    assert places["tip a trip"].isna().all() and len(few) == 3 and outlines["query"].tolist() == ["centro"]

    hours, series, queries = run.of("counts-by-time", given=given)
    told = hours[["query", "shown", "currency", "share", "start there", "end there"]].drop_duplicates()
    assert told.to_numpy().tolist() == [["centro", "6 to 7 May 2019", "reais", 0.5, 64, 124]]
    by_hour = hours.dropna(subset="trips").pivot(index="hour", columns="of", values="trips")
    assert by_hour["start there"].to_dict() == {8: 0, 10: 0, 12: 2, 18: 60, 23: 2} and by_hour["end there"].to_dict() == {8: 120, 10: 2, 12: 0, 18: 0, 23: 2}
    # An amount that nobody recorded is empty, and no zero.
    ends = series[series["of"] == "end there"].set_index(series["at"].dt.strftime("%a %H")[series["of"] == "end there"])
    assert ends.loc["Mon 08", ["trips", "fares", "kilometres", "minutes", "under way"]].tolist() == [120, 1440, 240, 1200, 120]
    assert ends.loc[ends["trips"] > 0, "tips"].isna().all() and ends.loc["Mon 18", ["trips", "fares", "tips"]].tolist() == [0, 0, 0]

    dots, rows, _ = run.of("amounts-of-trips", given=given)
    assert len(dots) == len(rows) == 93 and dots["tip"].isna().all()
    # The longest of 92 is left out, and a fare for a kilometre of a trip under 160 metres is no number.
    assert dots["minutes"].max() == 15 and dots["km an hour"].value_counts().to_dict() == {12.0: 60, 16.0: 30, 1.2: 1, 2.0: 1}
    assert dots["fare a km"].value_counts().to_dict() == {6.0: 60, 5.0: 31}
    ends = run.of("trip-ends", given=given)
    assert (len(ends["starts"]), len(ends["ends"])) == (93, 92) and ends["density"].read().max() == ends["density"].read(2).max()

    maps, cells, _, outlines = run.of("small-map-cells", given=given)
    goes = maps[maps["show"] == "where its trips go"]
    assert goes.loc[goes["split"] == "day", ["name", "trips"]].to_numpy().tolist() == [["Mon 6 May", 60], ["Tue 7 May", 4]]
    assert goes.loc[(goes["split"] == "weekday") & (goes["trips"] > 0), ["name", "trips"]].to_numpy().tolist() == [["Monday", 60], ["Tuesday", 4]]
    assert goes.loc[(goes["split"] == "part of the day") & (goes["trips"] > 0), ["name", "trips"]].to_numpy().tolist() == [["12:00 to 15:59", 2], ["16:00 to 19:59", 60], ["20:00 to 23:59", 2]]
    assert outlines["shape"].nunique() == 2 and len(cells) > 0

    # Each table can be kept as the sandbox keeps it: a column holds one kind of value.
    for table in (places, few, hours, series, queries, dots, rows, ends["starts"], ends["ends"], maps, cells):
        table.to_parquet(io.BytesIO())


def test_a_rough_citys_menus_and_questions(run):
    given = _rough_city()
    lists = run.of("menu-lists", given=given)
    assert lists["days"] == ["the first day", "Monday 6 May 2019", "Tuesday 7 May 2019"] and lists["places"][2:] == ["11", "12", "13", "14"]
    for settings, taken in (
        (ask(place="12"), {"centro": 93, "12": 90}), (ask(place="12", going_to="11"), {"centro": 93, "12 to 11": 60}), (ask(place="13", others=False), {"13": 0}),
        (ask(place="all trips", others=False), {"All trips": 93}), (which(first="Tuesday 7 May 2019", span="a day"), {"centro": 3}),
        (which(amount="fare", range=[5, 12]), {"centro": 62}),
    ):
        table = run.of("matched-trips", settings, given)["queries"]
        assert dict(zip(table["query"], table["trips"])) == taken, settings
        for view in VIEWED:
            run.of(view, settings, given)


def _real_buildings(folder: Path) -> dict:
    """What the two loading nodes would hand on for 3,000 trips between the buildings around the square, which are called by
    their numbers in OpenStreetMap. The names of three are queries. A trip in the file stands for twenty."""
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import shapely
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    module = "openstreetmap_buildings"
    staged = stage_package_modules({"root": str(REPO / "packages" / "curio.openstreetmap@1" / "sources"), "names": [module]}, str(folder))
    with importable(str(folder / staged["root"]), staged["names"]):
        buildings = importlib.import_module(module).read_buildings(str(REPO / "utk_curio" / "backend" / "tests" / "_support" / "sao-paulo-republica.osm.pbf"))
    buildings = buildings.to_crs(4326).drop_duplicates("osm_id").reset_index(drop=True)
    names = buildings["name"].dropna().unique()[:3]
    places = buildings.assign(place=buildings["osm_id"], query=buildings["name"].where(buildings["name"].isin(names)))[["place", "query", "geometry"]]

    draw = np.random.default_rng(7)
    ends = [shapely.point_on_surface(places.geometry.to_numpy()[draw.integers(0, len(places), 3000)]) for _ in range(2)]
    started, away = pd.Timestamp("2021-11-29") + pd.to_timedelta(draw.uniform(0, 9 * 24 * 3600, 3000), unit="s"), draw.exponential(2, 3000)
    trips = pd.DataFrame({
        "trip": np.arange(3000), "started": started, "ended": started + pd.to_timedelta(4 * away, unit="min"),
        **{f"{end}_{side}": get(points) for end, points in zip(("start", "end"), ends) for side, get in (("lon", shapely.get_x), ("lat", shapely.get_y))},
        "distance": away, "fare": 5 + 2.5 * away, "tip": 0.0, "passengers": 1, "currency": "reais", "share": 0.05})
    area = gpd.GeoDataFrame({"name": ["São Paulo"]}, geometry=[shapely.box(*places.total_bounds).buffer(.001).envelope.boundary], crs=4326)
    return {"taxi-records": trips, "city-places": {"area": area, "places": places}}


def test_trips_between_real_buildings_go_through_the_same_nodes(run, tmp_path):
    given = _real_buildings(tmp_path)
    counted, few, _ = run.of("counts-by-place", given=given)
    # Every trip starts in a building and ends in one, and no building has ends enough to say.
    assert counted["trips that start"].sum() == counted["trips that end"].sum() == 60_000 and len(few) == len(counted) > 800
    hours, _, queries = run.of("counts-by-time", given=given)
    assert len(queries) == 3 and queries["shown"].iloc[0] == "29 November to 7 December 2021"
    taken = run.of("matched-trips", given=given)["queries"].set_index("query")["trips"].to_dict()
    maps, _, _, outlines = run.of("small-map-cells", given=given)
    of_queries = maps[maps["split"] == "query"].pivot(index="name", columns="show", values="trips")
    totals = hours.drop_duplicates("query").set_index("query")[["start there", "end there"]].to_dict("index")
    assert {name: {"start there": row["where its trips go"], "end there": row["where its trips come from"]} for name, row in of_queries.iterrows()} == totals
    assert all(20 * taken[name] <= sum(counts.values()) for name, counts in totals.items()) and outlines["shape"].nunique() > 100
    dots, _, _ = run.of("amounts-of-trips", ask(place="all trips"), given)
    made = run.of("trip-ends", ask(place="all trips"), given)
    assert len(dots) == sum(taken.values()) + 1500 and set(made["starts"]["match"]) == set(made["ends"]["match"]) == set(dots["match"])
