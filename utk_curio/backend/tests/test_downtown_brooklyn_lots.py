"""Example 52, how the lots of Downtown Brooklyn split, merged and changed use,
run node by node without a browser.

Each test runs the example's own node code, from
``docs/examples/52-downtown-brooklyn-lots.json``: its widgets, its selection
tags and its chips written in as a run writes them, on what the nodes above it
return, as the sandbox runs node code (``input_names.call_as_node``).

- Against Autark's Urban Chronicles, on the lots the Data Catalog ships: the
  yearly totals of each block in each measure, and the periods of each lineage,
  as Autark's own code and files gave them (``test_packages/fixtures/
  parcel_history/``, see its ``ATTRIBUTION.md``). The links and the lineages
  are ``test_packages/test_parcel_history_package.py``'s.
- Another city. Loading alone knows the city: a small one made up here, in the
  south of Brazil, with three releases two and five years apart and its values
  in reais, comes out of the two loading nodes, and every other node runs as it
  is, its code and its settings unchanged. What it gives was worked out by hand.
- The filters, the clicks and the settings, which differ from Autark's page:
  a filter changes the totals, each year by itself, as in the paper.
- The numbers the walkthrough prints.

The libraries are imported inside the tests.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
EXAMPLE = REPO / "docs" / "examples" / "52-downtown-brooklyn-lots.json"
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
NODES = {node["id"]: node for node in FLOW["nodes"]}
PACKAGE = REPO / "packages" / "curio.parcel-history@1"
RECORDED = Path(__file__).resolve().parent / "test_packages" / "fixtures" / "parcel_history"
LOADING = [name for name, node in NODES.items() if node["type"] == "curio.builtin/data-loading"]
#: The nodes that draw, whose content is a document.
DRAWING = [name for name, node in NODES.items() if node["type"] in ("curio.builtin/vis-vega", "curio.builtin/autk-grammar")]
COMPUTING = [name for name in NODES if name not in LOADING + DRAWING]
SQUARE_FOOT = 0.3048 ** 2


def _wired() -> dict[str, list[str]]:
    """The nodes that feed each node, in the order of its circles."""
    found: dict[str, dict[int, str]] = {}
    for edge in FLOW["edges"]:
        if edge.get("type") != "Interaction":
            slot = 0 if edge["targetHandle"] == "in" else int(edge["targetHandle"].split("_")[1])
            found.setdefault(edge["target"], {})[slot] = edge["source"]
    return {node: [sources[slot] for slot in sorted(sources)] for node, sources in found.items()}


WIRED = _wired()


class Run:
    """The example's nodes, each run once on what the nodes above it return.

    *loaded* gives what the loading nodes return, in place of the shipped
    datasets. *picks* are the ids of the selection tags, by node and tag, and
    *settings* the widgets' values, by node and widget. A run of other settings
    is made with :meth:`again`, which keeps what they do not reach."""

    def __init__(self, loaded: dict | None = None, picks: dict | None = None, **settings):
        self.loaded, self.picks, self.settings = loaded or {}, picks or {}, settings
        self.results: dict[str, object] = {}

    def again(self, picks: dict | None = None, **settings) -> "Run":
        other = Run(self.loaded, {**self.picks, **(picks or {})}, **{**self.settings, **settings})
        moved = {node.replace("_", "-") for node in settings} | set(picks or {})
        while more := {node for node, sources in WIRED.items() if node not in moved and moved & set(sources)}:
            moved |= more
        other.results = {node: result for node, result in self.results.items() if node not in moved}
        return other

    def __getitem__(self, name: str):
        import copy

        if name not in self.results:
            self.results[name] = self.loaded[name] if name in self.loaded else self.call(
                name, [copy.deepcopy(self[source]) for source in WIRED.get(name, [])])
        return self.results[name]

    def call(self, name: str, values: list):
        """What the node *name* returns for *values*, one for each circle."""
        import geopandas as gpd

        from utk_curio.backend.app.execution.code_references import resolve_references
        from utk_curio.sandbox.util.input_layers import curio_layer
        from utk_curio.sandbox.util.input_names import call_as_node

        def load(dataset_id):
            root = REPO / "datasets" / f"{dataset_id}@1"
            return gpd.read_parquet(root / json.loads((root / "manifest.json").read_text(encoding="utf-8"))["dataFile"])

        held, set_here, picked = NODES[name]["metadata"], self.settings.get(name.replace("-", "_"), {}), self.picks.get(name, {})
        assert set(set_here) <= {widget["name"] for widget in held.get("widgets", [])}, (name, set_here)
        assert set(picked) <= {tag["name"] for tag in held.get("selections", [])}, (name, picked)
        widgets = [{**w, "value": set_here[w["name"]]} if w["name"] in set_here else w for w in held.get("widgets", [])]
        tags = [{**tag, "ids": picked.get(tag["name"], tag["ids"])} for tag in held.get("selections", [])]
        slots = list(range(len(values)))
        code, problems = resolve_references(
            NODES[name]["content"], widgets, "python", [{"slot": slot} for slot in slots], selections=tags)
        assert problems == [], (name, problems)
        body = "\n".join("    " + line for line in code.splitlines())
        return call_as_node(body, {"curio_load_data": load, "curio_layer": curio_layer},
                            values if len(values) != 1 else values[0], slots)


@pytest.fixture(scope="module")
def package_module(tmp_path_factory):
    """The package's module, staged as a run stages it, for Link Lots Across Years."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path_factory.mktemp("run")
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": ["parcel_history"]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield


@pytest.fixture(scope="module")
def brooklyn(package_module) -> Run:
    """The example as it ships, with nothing clicked."""
    return Run()


# ---------------------------------------------------------------------------
# Against Autark's version
# ---------------------------------------------------------------------------

#: Each measure of Study settings that Autark has, the column of its totals,
#: and what one unit of it is here.
AUTARK_MEASURES = {
    "floor area of homes": ("resarea", SQUARE_FOOT), "floor area of offices": ("officearea", SQUARE_FOOT),
    "land": ("lotarea", SQUARE_FOOT), "buildings": ("numbldgs", 1), "lots": ("lots", 1),
    "assessed value of the land": ("assessland", 1), "assessed value in all": ("assesstot", 1),
}


@pytest.mark.parametrize("measure", AUTARK_MEASURES)
def test_the_yearly_totals_of_every_block_are_autarks(brooklyn, measure):
    import pandas as pd

    recorded = pd.read_parquet(RECORDED / "blocks.parquet").set_index(["block", "year"])
    column, unit = AUTARK_MEASURES[measure]
    history = brooklyn.again(study_settings={"measure": measure, "rows": 1000})["blocks-in-view"][0]
    ours = (history.set_index(["block", "year"])["value"] / unit).round().astype("int64")
    theirs = recorded[column].reindex(ours.index)
    assert len(ours) == len(recorded) == 3_495
    assert (ours == theirs).all(), ours[ours != theirs].head()


def test_the_periods_of_every_lineage_are_autarks(brooklyn):
    """A click on each block and then on each of its lineages gives the shapes
    of Autark's Geometry panel: the same periods, with the same lots, shapes
    and parents. That panel opens by a lot's number, and the city gave one of
    those numbers to a second lot years later. There Autark shows the lineages
    of both lots at once, and here a click follows the one that is clicked."""
    import pandas as pd

    recorded = pd.read_parquet(RECORDED / "periods.parquet")
    lots = brooklyn["linked-lots"]["lots"]
    blocks = lots[lots["lineage"].notna()].groupby("block")["lineage"].unique()
    assert (len(blocks), blocks.map(len).sum(), recorded["lineage"].nunique()) == (115, 212, 212)
    different = {}
    for block, lineages in blocks.items():
        clicked = brooklyn.again(picks={"block-lineages": {"block": [block]}})
        for lineage in lineages:
            shapes = clicked.again(picks={"shapes-by-period": {"lineage": [lineage]}})["shapes-by-period"]
            shapes = shapes[shapes["kind"] == "shape"]
            ours = {(int(r.begins), int(r.ends), r.lot, r.shape_id, r.came_from if isinstance(r.came_from, str) else None)
                    for r in shapes.itertuples()}
            theirs = recorded[recorded["lineage"] == lineage]
            theirs = {(r.start, r.end, r.lot, r.shape_id, r.came_from if isinstance(r.came_from, str) else None) for r in theirs.itertuples()}
            assert len(ours) == len(shapes), lineage
            if ours != theirs:
                different[lineage] = [{lot for _begins, _ends, lot, *_ in periods} for periods in (ours, theirs)]
    twice = lots.loc[lots["lot"] == "3002297501", "lineage"].unique()
    of_both = lots[lots["lineage"].isin(twice)].groupby("lineage")["lot"].unique().map(set)
    assert different == {"2011/3002297501": [of_both["2011/3002297501"], set.union(*of_both)]} and len(twice) == 2


# ---------------------------------------------------------------------------
# Another city
# ---------------------------------------------------------------------------

#: What the loading nodes hand on, as the issue's page lists it.
LOTS_COLUMNS = ["lot", "year", "block", "area", "use", "building_kind", "special_area", "land_area", "office_area", "home_area",
                "buildings", "land_value", "total_value", "currency", "geometry"]
PLACES_COLUMNS = ["area", "group", "year", "lots", "land_area", "office_area", "home_area", "buildings", "land_value", "total_value",
                  "currency", "geometry", "in_study"]
RELEASES = (2001, 2003, 2008)


def _another_city() -> dict:
    """What the loading nodes would hand on for a small city: Porto Alegre's
    ground, two neighborhoods, three blocks, lots 30 m deep.

    In block R1, A and B (10 m each) merge into A by 2003, under a tower of
    900 m² of homes; C (30 m) is cut into C and D by 2008. In R2, E takes the
    new number F in 2003. In R3, of the other neighborhood, G stays a park."""
    import geopandas as gpd
    from shapely.geometry import box

    def lot(west, east, south):
        return box(478000 + west, 6677000 + south, 478000 + east, 6677000 + south + 30)

    drawn = [  # lot, block, area, the use, the shape and the homes in each release
        ("A", "R1", "Cais", [("homes", lot(0, 10, 0), 200), ("homes", lot(0, 20, 0), 900), ("homes", lot(0, 20, 0), 900)]),
        ("B", "R1", "Cais", [("offices and shops", lot(10, 20, 0), 0), None, None]),
        ("C", "R1", "Cais", [("parking", lot(20, 50, 0), 0), ("parking", lot(20, 50, 0), 0), ("homes", lot(20, 35, 0), 300)]),
        ("D", "R1", "Cais", [None, None, ("vacant", lot(35, 50, 0), 0)]),
        ("E", "R2", "Cais", [("homes", lot(0, 10, 100), 150), None, None]),
        ("F", "R2", "Cais", [None, ("homes", lot(0, 10, 100), 150), ("homes", lot(0, 10, 100), 150)]),
        ("G", "R3", "Morro", [("open space", lot(500, 600, 100), 0)] * 3),
    ]
    rows = []
    for name, block, area, releases in drawn:
        for year, held in zip(RELEASES, releases):
            if held:
                use, shape, homes = held
                rows.append({"lot": name, "year": year, "block": block, "area": area, "use": use, "building_kind": None, "special_area": None,
                             "land_area": shape.area, "office_area": 80.0 if name == "B" else 0.0, "home_area": float(homes),
                             "buildings": int(homes > 0), "land_value": 10 * int(shape.area), "total_value": 10 * int(shape.area) + homes,
                             "currency": "reais", "geometry": shape})
    lots = gpd.GeoDataFrame(rows, crs=31982)
    measures = ["land_area", "office_area", "home_area", "buildings", "land_value", "total_value"]
    places = lots.groupby(["area", "year"])[measures].sum().assign(lots=lots.groupby(["area", "year"]).size()).reset_index()
    outlines = lots.dissolve("area").convex_hull
    places = gpd.GeoDataFrame(places.assign(currency="reais", group="Centro", in_study=places["area"] == "Cais"),
                              geometry=places["area"].map(outlines).to_numpy(), crs=31982)
    return {"yearly-lots": lots[LOTS_COLUMNS], "yearly-neighborhoods": places[PLACES_COLUMNS]}


@pytest.fixture(scope="module")
def elsewhere(package_module) -> Run:
    return Run(loaded=_another_city())


def test_the_loading_nodes_hand_on_the_columns_the_others_read(brooklyn, elsewhere):
    for run in (brooklyn, elsewhere):
        assert list(run["yearly-lots"].columns) == LOTS_COLUMNS
        assert list(run["yearly-neighborhoods"].columns) == PLACES_COLUMNS


def test_another_city_goes_through_the_same_nodes(elsewhere):
    """No code and no setting is changed. The merger, the split and the new
    number are found, and the views name the city's own years and money."""
    lots = elsewhere["linked-lots"]["lots"].set_index("lot_year")
    assert lots["became"].to_dict() == {
        "2001/A": "as it was", "2003/A": "merged", "2008/A": "merged", "2001/B": "as it was",
        "2001/C": "as it was", "2003/C": "as it was", "2008/C": "split", "2008/D": "split",
        "2001/E": "as it was", "2003/F": "new number", "2008/F": "new number",
        "2001/G": "as it was", "2003/G": "as it was", "2008/G": "as it was",
    }

    history, places, _ = elsewhere["blocks-in-view"]
    history = history.set_index("cell")
    assert history["value"].to_dict() == {
        "2001/R1": 200, "2003/R1": 900, "2008/R1": 1200, "2001/R2": 150, "2003/R2": 150, "2008/R2": 150, "2001/R3": 0, "2003/R3": 0, "2008/R3": 0}
    assert history["change"].to_dict() == {
        "2001/R1": 0, "2003/R1": 700, "2008/R1": 1000, "2001/R2": 0, "2003/R2": 0, "2008/R2": 0, "2001/R3": 0, "2003/R3": 0, "2008/R3": 0}
    assert history["title"].unique().tolist() == ["Blocks: floor area of homes (m²), change since 2001"]
    assert history["limit"].iloc[0].endswith("The map shows 2008.")
    # An outline is of all the ground its lots had, 50 by 30 m here.
    outlines = places.set_index("block").to_crs(31982).area.round()
    assert outlines.to_dict() == {"R1": 1500, "R2": 300, "R3": 3000}

    # The block with the most mergers and splits opens, and its lineage with the most lots.
    points, _ = elsewhere["block-lineages"]
    assert points["title"].iloc[0] == "Block R1: its lots that split, merged or took a new number"
    assert points.drop_duplicates("lot")["lot"].tolist() == ["A", "B", "C", "D"]
    shapes = elsewhere["shapes-by-period"]
    assert shapes[shapes["kind"] == "label"]["label"].tolist() == ["2001", "2003 to 2008"]
    assert shapes[shapes["kind"] == "shape"][["lot", "begins", "ends", "ground"]].round().to_numpy().tolist() == [
        ["A", 2001, 2001, 300], ["B", 2001, 2001, 300], ["A", 2003, 2008, 600]]

    history, places, no_value = elsewhere["lots-in-view"]
    assert history["title"].iloc[0] == "Lots of block R1: floor area of homes (m²), change since 2001"
    assert sorted(places["lot"]) == ["A", "C", "D", "F", "G"]
    # F and D have no value in 2001, so they have no change since then.
    assert sorted(no_value["lot"]) == ["D", "F"]

    history, places, no_value = elsewhere["neighborhoods-in-view"]
    assert history["area"].unique().tolist() == ["Cais"]
    assert sorted(places["area"]) == ["Cais", "Morro"] and no_value["area"].tolist() == ["Morro"]

    answer = elsewhere["floor-area"].set_index(["floors_of", "area", "year", "lineage_became"])["floor_area"]
    assert answer["homes", "Cais"].to_dict() == {
        (2001, "merged or split"): 200, (2001, "new number"): 150, (2003, "merged or split"): 900, (2003, "new number"): 150,
        (2008, "merged or split"): 1200, (2008, "new number"): 150}
    assert elsewhere["lots-to-plot"]["bar_title"].iloc[0] == "Lots of 2008 by use"

    in_money = elsewhere.again(study_settings={"measure": "assessed value of a square metre", "show": "value"})["blocks-in-view"][0]
    assert in_money["title"].iloc[0] == "Blocks: assessed value of a square metre (reais per m²)"
    # The sum of the values over the sum of the ground: 15,000 and 900 of the homes, over 1,500 m².
    assert in_money.set_index("cell")["value"]["2003/R1"] == pytest.approx(15_900 / 1_500)


def test_only_the_loading_nodes_name_the_city_its_source_or_a_year():
    """The check of the porting guide: what every other node holds, code,
    document, settings and titles alike, names no place, no column or code of
    New York's files, no coordinate system and no year."""
    words = re.compile(
        r"brooklyn|new york|nyc|dumbo|borough|dollar|mappluto|\bbbl\b|landuse|bldgclass|spdist|officearea|resarea|numbldgs|assess(?:land|tot)"
        r"|\bnta\b|epsg|\b(?:19|20)\d\d\b", re.IGNORECASE)
    for name in COMPUTING + DRAWING:
        held = NODES[name]
        text = json.dumps([held["content"], held["title"], held["goal"], held["metadata"]], ensure_ascii=False)
        assert not words.findall(text), f"{name} names {words.findall(text)}"


# ---------------------------------------------------------------------------
# Clicks, filters and settings
# ---------------------------------------------------------------------------


def test_the_block_that_opens_is_the_one_of_its_rank_until_one_is_clicked(brooklyn):
    points, _ = brooklyn["block-lineages"]
    assert points["block"].unique().tolist() == ["174"]
    second = brooklyn.again(block_lineages={"rank": 2})["block-lineages"][0]["block"].unique().tolist()
    assert second != ["174"]
    # A rank past the last block takes the last one.
    assert len(brooklyn.again(block_lineages={"rank": 100_000})["block-lineages"][0]) > 0
    # A block none of whose lots did anything shows them all, and says so, and Shapes by period shows its lots once.
    quiet = brooklyn.again(picks={"block-lineages": {"block": ["270"]}})
    points, _ = quiet["block-lineages"]
    assert points["title"].iloc[0] == "Block 270: none of its lots split, merged or took a new number"
    assert points["became"].unique().tolist() == ["as it was"]
    assert len(quiet["shapes-by-period"]) > 0


def test_a_click_on_what_is_no_longer_there_is_none(brooklyn):
    """A tag can keep a click once its chart shows other rows: a lineage of
    the block shown before, a block of other lots, a bar of another value."""
    # Of another block's lineage, the shapes are those of this block's largest.
    clicked = brooklyn.again(picks={"block-lineages": {"block": ["145"]}})
    stale = clicked.again(picks={"shapes-by-period": {"lineage": ["2011/3001740001"]}})["shapes-by-period"]
    sizes = clicked["block-lineages"][0].groupby("lineage")["lot"].nunique()
    (shown,) = stale["lineage"].dropna().unique()
    assert stale["title"].iloc[0].startswith("Block 145:") and sizes[shown] == sizes.max()

    elsewhere = brooklyn.again(picks={"block-lineages": {"block": ["R1"]}})["block-lineages"][0]
    assert elsewhere["block"].unique().tolist() == ["174"]

    gone = brooklyn.again(lots_to_plot={"one": "land"}, picks={"filter-lots": {"bars": ["vacant"]}})["filter-lots"]
    assert gone["passes"].all()


def test_a_filter_changes_the_totals_of_each_year_by_itself_and_keeps_every_lot(brooklyn):
    """As in the paper, a total is of the lots that pass in that year. No lot
    is dropped: a block keeps its outline, and what is left out is gray."""
    lots = brooklyn["yearly-lots"]
    parks = brooklyn.again(filter_lots={"uses": ["open space"]}, study_settings={"measure": "lots", "show": "value", "rows": 1000})
    assert len(parks["filter-lots"]) == len(lots)
    counted = lots[lots["use"] == "open space"].groupby(["block", "year"]).size()
    history, places, no_value = parks["blocks-in-view"]
    history = history.set_index(["block", "year"])["value"].dropna()
    assert history.astype(int).to_dict() == counted.to_dict()
    now = lots[lots["year"] == 2025]
    assert len(places) == lots["block"].nunique()
    assert set(no_value["block"]) == set(lots["block"]) - set(now[now["use"] == "open space"]["block"])
    assert set(parks["lots-in-view"][2]["lot"]) == set(now[now["use"] != "open space"]["lot"])


def test_the_filters_join_as_asked(brooklyn):
    lots = brooklyn["linked-lots"]["lots"]
    vacant, large = lots["use"] == "vacant", lots["land_area"] > 1000

    def passes(**filters):
        return brooklyn.again(filter_lots=filters)["filter-lots"]["passes"]

    both = {"uses": ["vacant"], "written": "land_area > 1000"}
    assert (passes(**both) == (vacant & large)).all()
    assert (passes(**both, combine="any of the filters") == (vacant | large)).all()
    assert (passes(written="not (use == 'vacant' or land_area > 1000)") != (vacant | large)).all()


@pytest.mark.parametrize("one, column", [("kind of building", "building_kind"), ("land", "land_area"), ("buildings", "buildings")])
def test_a_click_on_bars_keeps_the_lots_in_them(brooklyn, one, column):
    """Each lot of the maps' year is in the bar that holds its value, the bars
    count every lot that has one, and a click on two keeps the lots of any year
    whose value lies in them."""
    plotted = brooklyn.again(lots_to_plot={"one": one})
    table = plotted["lots-to-plot"]
    lots = brooklyn["yearly-lots"]
    now = lots[lots["year"] == 2025]
    bars = table.dropna(subset="bar").drop_duplicates("bar").sort_values("order")
    assert table["bar"].notna().sum() == now[column].notna().sum()
    assert not bars["order"].duplicated().any() and len(bars) > 2
    clicked = bars["bar"].tolist()[1:3]
    passes = plotted.again(picks={"filter-lots": {"bars": clicked}})["filter-lots"]
    held = passes[passes["passes"]]
    if column == "building_kind":
        assert set(held[column]) == set(clicked)
        assert len(held) == lots[column].isin(clicked).sum()
    else:
        # The last bar has no end: "or more".
        ends = bars[bars["bar"].isin(clicked)]
        low, high = ends["at_least"].min(), ends["below"].fillna(float("inf")).max()
        inside = (lots[column] >= low) & (lots[column] < high)
        assert (passes["passes"] == inside).all()


def test_a_change_is_since_the_year_that_the_settings_name(brooklyn):
    """The four ways, on one block: since the first year, the year before, some
    years before, and one year for all. With no year to compare with there is
    no change."""
    def changes(**settings):
        history = brooklyn.again(study_settings={"rows": 1000, **settings})["blocks-in-view"][0]
        return history[history["block"] == "149"].set_index("year")[["value", "change"]]

    value = changes()["value"]
    assert (changes()["change"] == value - value[2011]).all()
    before = changes(since="the year before")["change"]
    assert before.isna().tolist() == [True] + [False] * 14 and before[2014] == value[2014] - value[2013]
    three = changes(since="some years before", years=3)["change"]
    assert three.isna().tolist() == [True] * 3 + [False] * 12 and three[2025] == value[2025] - value[2022]
    fixed = changes(since="one year for all", years=5)["change"]
    assert (fixed == value - value[2020]).all()


def test_the_colors_end_where_autarks_do(brooklyn):
    """A change ends at the percentile 98 of the sizes of all the changes, on
    both sides of zero, and a value at its percentiles 2 and 98."""
    history = brooklyn.again(study_settings={"rows": 1000})["blocks-in-view"][0]
    sizes = history["change"].abs()[lambda size: size > 0]
    assert history["shade"].to_numpy() == pytest.approx((history["change"] / sizes.quantile(0.98)).clip(-1, 1).to_numpy())
    values = brooklyn.again(study_settings={"rows": 1000, "show": "value"})["blocks-in-view"][0]
    low, high = values["value"].quantile([0.02, 0.98])
    assert values["shade"].to_numpy() == pytest.approx(((values["value"] - low) / (high - low)).clip(0, 1).to_numpy())
    largest = brooklyn.again(study_settings={"rows": 1000, "percentiles": False})["blocks-in-view"][0]
    sizes = largest["change"].abs()
    assert ((largest["shade"].abs() == 1) == (sizes == sizes.max())).all() and largest["shade"].abs().max() == 1


def test_the_age_of_a_lot_counts_from_the_first_year_of_its_number(brooklyn):
    history = brooklyn.again(lots_in_view={"age": True}, study_settings={"show": "value"})["lots-in-view"][0]
    ages = history.set_index("cell")["value"]
    assert ages["2011/3001740001"] == 0 and ages["2024/3001740001"] == 13 and ages["2025/3001747503"] == 0


# ---------------------------------------------------------------------------
# The walkthrough's numbers
# ---------------------------------------------------------------------------


def test_the_walkthrough_prints_the_numbers_of_a_run(brooklyn):
    """Each sentence below is written with what the nodes give, and stands in
    the walkthrough word for word."""
    lots, links = brooklyn["linked-lots"]["lots"], brooklyn["linked-lots"]["links"]
    places = brooklyn["yearly-neighborhoods"]
    first, last = lots["year"].min(), lots["year"].max()
    lineages = lots[lots["lineage"].notna()].drop_duplicates("lineage")["lineage_became"].value_counts()
    at_first, now = lots[lots["year"] == first], lots[lots["year"] == last]
    floors = brooklyn["floor-area"].set_index(["floors_of", "area", "lineage_became", "year"])["floor_area"].unstack("year")[[first, last]]
    homes, offices = (floors.loc[kind].groupby("lineage_became").sum() for kind in ("homes", "offices"))
    added = homes[last] - homes[first]
    shares = added / added.sum()
    heights = floors.loc["homes", "Brooklyn Heights-Cobble Hill"]
    heights = (heights[last] - heights[first]) / (heights[last] - heights[first]).sum()
    block = brooklyn["block-lineages"][0].set_index("lot_year")
    # What the city's files take off the same old houses from 2015 to 2017, on lots that nothing happened to.
    untouched = lots[lots["lineage_became"] == "as it was"].pivot(index="lot", columns="year", values=["home_area", "buildings"])
    untouched = untouched[untouched["home_area"][2017] < untouched["home_area"][2015]]
    lost = untouched["home_area"][2015] - untouched["home_area"][2017]
    assert (untouched["buildings"][2017] == untouched["buildings"][2015]).all()
    assert (lost / untouched["home_area"][2015]).median() == pytest.approx(1 / 4, abs=0.005)
    given_back = added.copy()
    given_back["as it was"] += lost.sum()
    by_area = places[places["in_study"]].pivot(index="area", columns="year", values="home_area")
    # Lots that turn into parks, with the settings the walkthrough names: each such block is listed, and gets a color.
    parks = brooklyn.again(filter_lots={"uses": ["open space"]}, study_settings={"measure": "lots", "show": "value"})
    parks = parks["blocks-in-view"][0].pivot(index="block", columns="year", values=["value", "shade"])
    new_parks = parks[parks["value"][first].isna() & parks["value"][last].notna()]
    assert new_parks["shade"][first].isna().all() and new_parks["shade"][last].notna().all()
    assert parks["value"].loc["245", [2022, 2023, 2024, 2025]].fillna(0).tolist() == [0, 1, 3, 3]

    def thousands(value):
        return f"{round(value, -3):,.0f}"

    said = [
        f"{len(new_parks)} blocks had no park in {first} and have one in {last}.",
        f"On {len(lost):,} lots that nothing happened to, with the same buildings, {thousands(lost.sum())} m² of homes go away, a quarter of "
        f"the house in the middle case. With that given back, the first share is {(given_back / given_back.sum())['merged or split']:.0%}, not "
        f"{shares['merged or split']:.0%}. Homes shrink in {(by_area[2017] < by_area[2015]).sum()} of Brooklyn's {len(by_area)} neighborhoods",
        f"From {first} to {last}, Downtown Brooklyn, with Brooklyn Heights and Cobble Hill beside it, gained {added.sum() / 1e6:.1f} million "
        f"square metres of homes. More than half of them, {shares['merged or split']:.0%}, stand on lots that merged or split. In {first} "
        f"those were {(at_first['lineage_became'] == 'merged or split').mean():.0%} of the lots.",
        f"{len(lots):,} rows: the {lots['lot'].nunique():,} tax lots of two neighborhoods",
        f"{len(places):,} rows: the totals of all the lots of each of the city's {places['area'].nunique()} neighborhoods",
        f"It finds {len(links):,} links.",
        f"The others make {lineages.sum()} lineages, in {lots[lots['lineage'].notna()]['block'].nunique()} of the {lots['block'].nunique()} "
        f"blocks: {lineages['merged or split']} with a merger or a split, and {lineages['new number']} in which a lot only took a new number",
        *(f"| {word} | {color} | {now['became'].value_counts()[name]:,} |" for name, word, color in (
            ("as it was", "`as it was`", "gray"), ("new number", "`new number`", "green"),
            ("merged", "`merged`, from several lots", "blue"), ("split", "`split`, off a larger lot", "orange"))),
        f"the block with the most mergers and splits, block {block['block'].iloc[0]}.",
        f"one of them has {block['home_area']['2022/3001747502']:,.0f} m² of homes;",
        f"with {block['home_area']['2025/3001747503']:,.0f} m² of homes.",
        *(f"| {words} | {thousands(homes[first][name])} | {thousands(homes[last][name])} | {shares[name]:.0%} |" for name, words in (
            ("merged or split", "Merged or split at some time"), ("new number", "Only a new number"), ("as it was", "As they were"))),
        f"In Brooklyn Heights and Cobble Hill the first share is {heights['merged or split']:.0%}",
        f"they went from {thousands(offices[first]['merged or split'])} to {thousands(offices[last]['merged or split'])} m².",
        f"{lineages['new number']} of {lineages.sum()}, are only new numbers.",
    ]
    text = " ".join(EXAMPLE.with_suffix(".md").read_text(encoding="utf-8").split())
    missing = [sentence for sentence in said if " ".join(sentence.split()) not in text]
    assert not missing, "the walkthrough does not say:\n" + "\n".join(missing)
