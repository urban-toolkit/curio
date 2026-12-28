"""``48-urban-pulse-city-rhythms.json``: Urban Pulse on the photos of two cities.

The first tests read the file. Loading alone knows a city: the six nodes that
follow the two loading ones are the same in both scenarios, and nothing outside
the loading nodes names one. The menu of places holds those of the dataset, and
each has a pulse of its own in the region it asks about.

The others run the dataflow's Python nodes as the sandbox runs them, in the
order of its edges, on the photos Curio ships, and hold every number its
walkthrough gives. One puts another city in the loading nodes, made up and as
rough as a real one, and runs every other node as it is. The charts and the maps are the browser's
(``test_urban_pulse_e2e.py``).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import textwrap
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[4]
KEY = "48-urban-pulse-city-rhythms"
EXAMPLE = REPO / "docs" / "examples" / f"{KEY}.json"
WALKTHROUGH = EXAMPLE.with_suffix(".md")
PACKAGE = REPO / "packages" / "curio.activity-pulses@1"
CITIES = ("new-york", "san-francisco")
#: The nodes that load, in each city's box.
LOADING = ("photos", "places")


def _dataflow() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]


def _nodes() -> dict:
    return {node["id"]: node for node in _dataflow()["nodes"]}


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def test_the_two_scenarios_differ_in_their_loading_nodes_alone():
    nodes = _nodes()
    boxes = {scenario["id"]: {node.removeprefix(f"{city}-"): nodes[node] for node in scenario["nodes"]}
             for city, scenario in zip(CITIES, _dataflow()["scenarios"])}
    one, other = boxes.values()
    assert list(one) == list(other) and set(LOADING) < set(one) and len(one) == 8
    same = ("type", "title", "goal", "content", "metadata", "width", "height")
    for step in one:
        pair = [{key: box[step].get(key) for key in same} for box in (one, other)]
        assert (pair[0] == pair[1]) == (step not in LOADING), step


def test_only_a_loading_node_names_a_city():
    """The note says what the example asks, and no other node names a city, a dataset or an area's short name."""
    named = re.compile(r"new.york|san.francisco|\bnyc\b|\bsf\b|flickr", re.IGNORECASE)
    for node in _dataflow()["nodes"]:
        said = json.dumps([node.get("content"), node["title"], node["goal"], node["metadata"]])
        loads = node["type"] == "curio.builtin/data-loading"
        assert bool(named.search(said)) == (loads or node["type"] == "curio.builtin/note"), node["id"]


def test_every_place_of_the_menu_is_one_of_the_dataset():
    for city in CITIES:
        (asked,) = _nodes()[f"{city}-places"]["metadata"]["widgets"]
        places = json.loads((REPO / "datasets" / f"data.urban-pulse.{city}-photos@1" / "data" / "places.geojson").read_text(encoding="utf-8"))["features"]
        assert asked["options"]["choices"] == ["None", *(place["properties"]["name"] for place in places)]


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

class Run:
    """The dataflow's Python nodes, each run once for each code and input it is given."""

    def __init__(self, folder: Path):
        from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
        from utk_curio.sandbox.util.feature_edits import edit_features

        flow = _dataflow()
        self.nodes, self.into, self.kept, self.held = _nodes(), {}, {}, []
        for edge in flow["edges"]:
            if edge.get("type") != "Interaction":
                self.into.setdefault(edge["target"], []).append(edge["source"])
        ids = [dataset["datasetId"] for dataset in flow["datasets"]]
        self.names: dict = {"curio_edit_features": edit_features}
        install_catalog_helpers(
            self.names, data_path={name: str(REPO / "datasets" / f"{name}@1" / "data" / "bundle.json") for name in ids}.__getitem__,
            formats={name: {"format": "bundle"} for name in ids}, collections=None, media_dir=None, models=None, output_dir=str(folder),
        )

    def of(self, node_id: str, settings: dict | None = None, given: dict | None = None):
        """What *node_id* hands on. *settings* sets widgets, by ``(node, widget)``, and *given* what a node hands on in place of its own."""
        return self._made(node_id, settings or {}, given or {})[1]

    def _made(self, node_id, settings, given):
        from utk_curio.backend.app.execution.code_references import resolve_references
        from utk_curio.sandbox.util.input_names import call_as_node

        if node_id in given:
            self.held.append(given[node_id])  # so its id stays its own
            return f"given {node_id} {id(given[node_id])}", given[node_id]
        above = [self._made(source, settings, given) for source in self.into.get(node_id, [])]
        node = self.nodes[node_id]
        widgets = [{**widget, "value": settings.get((node_id, widget["name"]), widget["default"])} for widget in node["metadata"].get("widgets", [])]
        code, problems = resolve_references(node["content"], widgets, "python")
        assert not problems, (node_id, problems)
        key = hashlib.sha256(json.dumps([node_id, code, [one for one, _ in above]]).encode("utf-8")).hexdigest()
        if key not in self.kept:
            values = [value for _, value in above]
            self.kept[key] = call_as_node(textwrap.indent(code, "    "), dict(self.names), values[0] if len(values) == 1 else values, list(range(len(values))))
        return key, self.kept[key]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    folder = tmp_path_factory.mktemp("urban-pulse")
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": ["activity_pulses"]}, str(folder))
    with importable(str(folder / staged["root"]), staged["names"]):
        yield Run(folder)


@pytest.fixture(scope="module")
def walkthrough() -> str:
    """The walkthrough's words, each run of white space one space."""
    return " ".join(WALKTHROUGH.read_text(encoding="utf-8").split())


def _nearest(run, many=3, **how) -> list[str]:
    """The names and distances of the pulses nearest to the reference, as the walkthrough writes them."""
    pulses, _ = run.of("similar-rhythms", **how)
    found = pulses[pulses["nearness"] <= many].sort_values("nearness")
    return [f"{name} {distance:.2f}" for name, distance in zip(found["name"], found["distance"])]


def _significant(run, city, name, **how) -> list[str]:
    """The hours at which the pulse of that name is significant."""
    found = run.of(f"{city}-names", **how)
    pulses, beats = found["pulses"], found["beats"]
    (pulse,) = pulses.loc[pulses["name"] == name, "pulse_id"]
    return beats.loc[(beats["pulse_id"] == pulse) & (beats["resolution"] == "hour") & beats["significant"], "label"].tolist()


def test_the_answer_is_the_short_list_the_walkthrough_gives(run, walkthrough):
    assert _nearest(run, 5) == ["Alcatraz 4.19", "Oracle Park 4.32", "City Hall 4.34", "Moscone Center 4.62", "Academy of Sciences 5.15"]
    assert "Alcatraz at 4.19, Oracle Park at 4.32, City Hall at 4.34, Moscone Center at 4.62 and the Academy of Sciences at 5.15" in walkthrough
    pulses, _ = run.of("similar-rhythms")
    assert pulses.loc[pulses["is_reference"], "name"].tolist() == ["Rockefeller Center"]
    first, third = pulses.loc[pulses["nearness"].isin([1, 3]), "distance"].sort_values()
    assert third - first < 0.15


def test_the_table_of_what_is_compared_is_the_runs(run, walkthrough):
    for by, row in ((None, "all four"), ("hour", "`hour`"), ("weekday", "`weekday`"), ("month", "`month`")):
        settings = {("similar-rhythms", "compare_by"): [by]} if by else {}
        assert f"| {row} | {', '.join(_nearest(run, settings=settings))} |" in walkthrough, row
    assert _nearest(run, 4, settings={("similar-rhythms", "compare_by"): ["hour"]})[-1] == "Alcatraz 3.50"


def test_other_places_find_the_ones_the_walkthrough_names(run, walkthrough):
    for asked, found, said in (("Times Square", "Alcatraz 4.35", "For Times Square, too, Alcatraz comes first, at 4.35."),
                               ("Washington Square Park", "Coit Tower 3.75", "For Washington Square Park it is Coit Tower, at 3.75.")):
        assert _nearest(run, 1, settings={("new-york-places", "asked"): asked}) == [found] and said in walkthrough


def test_the_beats_of_the_pair_are_as_many_as_the_walkthrough_says(run, walkthrough):
    assert (len(_significant(run, "new-york", "Rockefeller Center")), len(_significant(run, "san-francisco", "Alcatraz"))) == (21, 16)
    assert "Rockefeller Center is significant at 21 of the 24 hours, and Alcatraz at 16." in walkthrough


@pytest.mark.parametrize("city", CITIES)
def test_each_place_of_the_menu_asks_about_a_pulse_that_takes_its_name(run, city):
    """A region of 200 m around it holds the pulse, and the pulse has its name."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    pulses = run.of(f"{city}-names")["pulses"]
    loader = run.nodes[f"{city}-places"]
    (asked,) = loader["metadata"]["widgets"]
    for place in asked["options"]["choices"][1:]:
        code, _ = resolve_references(loader["content"], [{**asked, "value": place}], "python")
        region = call_as_node(textwrap.indent(code, "    "), dict(run.names))["regions"]
        inside = pulses[pulses.intersects(region.union_all())]
        assert len(region) == 1 and place in set(inside["name"]), place
    assert len(pulses) == 95 and pulses["name"].is_unique and set(asked["options"]["choices"][1:]) < set(pulses["name"])


def test_the_photos_are_as_many_and_their_hours_as_local_as_the_walkthrough_says(run, walkthrough):
    photos = {city: run.of(f"{city}-photos")["events"] for city in CITIES}
    assert [len(photos[city]) for city in CITIES] == [496_675, 406_802] and "903,477 photos" in walkthrough and "496,675 photos in New York and 406,802" in walkthrough
    for events in photos.values():
        assert (events["time"] >= "2014-05-01").sum() == 1 and events["time"].min().year == 2010
        assert sorted(events["time"].dt.hour.value_counts().nsmallest(2).index) == [4, 5]
    repeated = [int(events.assign(at=events.geometry.to_wkb()).duplicated(["at", "time"]).sum()) for events in photos.values()]
    assert repeated == [11_581, 11_750] and "11,581 rows in New York and 11,750 in San Francisco" in walkthrough


def test_the_pulse_beside_city_hall_is_mostly_one_point(run, walkthrough):
    """Without the 2,963 photos at that point it falls from fifth to eleventh, and from 15 significant hours to 3."""
    photos = run.of("new-york-photos")
    points = photos["events"].geometry.to_wkb()
    piled = points == points.value_counts().index[0]
    assert piled.sum() == 2963 and "2,963 of New York's photos" in walkthrough
    without = {"new-york-photos": {**photos, "events": photos["events"][~piled]}}
    for given, number, hours in (({}, 4, 15), (without, 10, 3)):
        pulses = run.of("new-york-names", given=given)["pulses"]
        assert pulses.loc[pulses["name"] == "City Hall", "number"].tolist() == [number]
        assert len(_significant(run, "new-york", "City Hall", given=given)) == hours
    assert "fifth to eleventh, and from 15 significant hours to 3" in walkthrough


def test_on_weekends_another_place_is_nearest(run, walkthrough):
    weekend = {(f"{city}-activity", "only"): "Weekend" for city in CITIES}
    found = _nearest(run, 4, settings=weekend)
    assert (found[0], found[3].rpartition(" ")[0]) == ("Coit Tower 4.14", "Alcatraz")
    assert "Coit Tower comes first, at 4.14, and Alcatraz fourth." in walkthrough


def test_the_papers_rule_for_a_peak_finds_fewer_pulses(run, walkthrough):
    rule = {(f"{city}-pulses", widget): value for city in CITIES for widget, value in (("most", 0), ("least", 0.2))}
    assert [len(run.of(f"{city}-pulses", settings=rule)["pulses"]) for city in CITIES] == [50, 54]
    assert "they find 50 pulses in New York and 54 in San Francisco" in walkthrough
    found = _nearest(run, 2, settings=rule)
    assert (found[0], found[1].rpartition(" ")[0]) == ("Union Square 3.73", "Alcatraz") and "Union Square comes first, at 3.73, and Alcatraz second" in walkthrough


def test_the_map_gets_one_grid_as_a_share_of_the_greatest_at_any_time_of_its_kind(run, walkthrough):
    """Half of the places that show at all lie under 0.03 of it, so the map's scale is at its darkest from 0.2 up."""
    assert "at 14:00, half of those that show at all lie under 0.03. So the green is at its darkest from 0.2 up." in walkthrough
    for city in CITIES:
        activity_layer = json.loads(re.sub(r'"\[!! scenario input_0 !!\]"', '"#000000"', _nodes()[f"{city}-map"]["content"]))["map"]["layerRefs"][0]
        assert activity_layer["colorMapRange"] == [0, 0.2]
        share = run.of(f"{city}-now").read(1)
        assert np.median(share[share > 0]) < 0.03
        activity = run.of(f"{city}-activity")
        shares = {}
        for hour in ("hour 14", "hour 03"):
            now = run.of(f"{city}-now", settings={("chosen-time", "time"): hour})
            assert (now.count, now.width, now.height, now.descriptions) == (1, activity.width, activity.height, (hour,))
            shares[hour] = float(now.read(1).max())
        greatest = max(float(activity.read(band).max()) for band in range(2, 26))
        for hour, share in shares.items():
            assert share == pytest.approx(float(activity.read(activity.descriptions.index(hour) + 1).max()) / greatest, abs=1e-6)
        assert shares["hour 03"] < shares["hour 14"] <= 1
        weekend = {(f"{city}-activity", "only"): "Weekend", ("chosen-time", "time"): "weekday Sat"}
        with pytest.raises(ValueError, match="has no grid for weekday Sat"):
            run.of(f"{city}-now", settings=weekend)


def _rough_city() -> dict:
    """What the loading nodes hand on for a city made up in the far north, in metres of its own, as rough as a real one:
    its area and its places are called by whole numbers, a place has no name and another no shape, and some of its
    events have no time, no shape or a place outside the area, beside a column with nothing in it."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point, box

    x, y, metres = 385_000, 6_672_000, 3067
    spots = [Point(x + 800, y + 700), Point(x + 2400, y + 1500), Point(x + 1500, y + 2600)]
    when = pd.Timestamp("2023-01-01 00:20")
    rows = [(spots[k % 3 if k % 5 else 0], when + pd.Timedelta(hours=37 * k)) for k in range(240)]
    rows += [(spots[0], pd.NaT)] * 5 + [(None, when)] * 3 + [(Point(x - 5000, y), when)] * 4
    places = gpd.GeoDataFrame({"name": [101, 102, None, 104]}, geometry=[*spots, None], crs=metres)
    return {
        "new-york-photos": {
            "events": gpd.GeoDataFrame({"time": [time for _, time in rows], "note": None}, geometry=[at for at, _ in rows], crs=metres),
            "area": gpd.GeoDataFrame({"name": [7], "short": [7]}, geometry=[box(x, y, x + 3200, y + 3200)], crs=metres),
        },
        "new-york-places": {"places": places, "regions": places.iloc[:1].set_geometry(places.iloc[:1].buffer(200))},
    }


def test_another_city_as_rough_as_a_real_one_runs_through_every_other_node(run):
    given = _rough_city()
    found = run.of("new-york-names", given=given)["pulses"]
    assert sorted(found["name"]) == ["101", "102", "7-2"] and set(found["area"]) == {"7"}
    pulses, beats = run.of("similar-rhythms", given=given)
    assert pulses.loc[pulses["is_reference"], "name"].tolist() == ["101"] and (pulses["nearness"] > 0).sum() == 95
    now, rows = run.of("new-york-now", given=given), run.of("beat-rows", given=given)
    assert now.count == 1 and now.read(1).max() > 0 and len(rows) == (3 + 95) * 43
    assert rows.loc[rows["chosen"] & (rows["area"] == "7"), "events"].tolist() == [sum(1 for k in range(240) if (37 * k) % 24 == 14)] * 3
    # Each table can be kept as the sandbox keeps it: a column holds one kind of value.
    for table in (found, run.of("new-york-regions", given=given)["regions"], pulses, beats, rows):
        table.to_parquet(io.BytesIO())


def test_a_brush_in_ranks_finds_its_pulses_in_every_view_it_is_linked_to(run):
    """A brush picks the rows that hold every column it names, and none of a table that lacks one."""
    panes = json.loads(_nodes()["rank-panes"]["content"])["hconcat"]
    named = {pane["encoding"][axis]["field"] for pane in panes for axis in ("x", "y")}
    assert named == {"rank", "rank_hour", "rank_weekday", "rank_month"} <= set(run.of("beat-rows").columns)
    for city in CITIES:
        assert named <= set(run.of(f"{city}-regions")["pulses"].columns)


def test_the_rows_of_the_beats_mark_the_kind_of_time_chosen(run):
    """A row for each of the 190 pulses and each of the 43 times, so the chart's filter can ask about any of them. Those of the
    kind it draws and the chosen one are marked. Each says what the chart says of the pulse."""
    for time, steps in (("hour 14", 24), ("weekday Sat", 7), ("month Jul", 12)):
        rows = run.of("beat-rows", settings={("chosen-time", "time"): time})
        assert len(rows) == 190 * 43 and rows["of_kind"].sum() == 190 * steps and set(rows.loc[rows["of_kind"], "resolution"]) == {time.split()[0]}
        assert set(rows.loc[rows["chosen"], "time"]) == {time} and rows["chosen"].sum() == 190
        assert {"name", "area", "area_number", "reference_id", "nearness", "distance", "share", "activity", "events"} <= set(rows.columns)


def test_the_charts_and_the_maps_give_a_city_one_color(run):
    """Its scenario's, by its place among Similar's inputs, in the colors Curio gives new scenarios, so a copy of a scenario agrees too."""
    from utk_curio.backend.app.projects.scenarios import SCENARIO_COLORS

    flow, palette = _dataflow(), list(SCENARIO_COLORS)
    assert [scenario["color"] for scenario in flow["scenarios"]] == palette[:2]
    assert [edge["source"] for edge in flow["edges"] if edge["target"] == "similar-rhythms"] == [f"{city}-regions" for city in CITIES]
    pulses, _ = run.of("similar-rhythms")
    assert pulses.groupby("area_number")["area"].unique().map(list).to_dict() == {1: ["New York"], 2: ["San Francisco"]}
    colors = [value for node in flow["nodes"] if node["type"].endswith("/vis-vega") for value in _colors(json.loads(_chart(node)))]
    assert len(colors) == 8 and all(color["scale"]["range"] == palette for color in colors)
    assert {color["field"]: color.get("sort") or color["scale"]["domain"] for color in colors} == {
        "area": {"field": "area_number", "op": "min"}, "area_number": list(range(1, 9))}


def _chart(node) -> str:
    """A chart's document with its widgets' values in their places."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    text, problems = resolve_references(node["content"], [{**widget, "value": widget["default"]} for widget in node["metadata"].get("widgets", [])], "json", grammar="vega-lite")
    assert not problems, (node["id"], problems)
    return text


def _colors(value) -> list[dict]:
    """Each color encoding by an area, anywhere in a chart."""
    if isinstance(value, list):
        return [color for one in value for color in _colors(one)]
    if not isinstance(value, dict):
        return []
    own = [value["color"]] if isinstance(value.get("color"), dict) and str(value["color"].get("field")).startswith("area") else []
    return own + [color for one in value.values() for color in _colors(one)]
