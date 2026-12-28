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
  in reais, goes into the two loading nodes as the walkthrough says, and every
  other node runs as it is, its code and its settings unchanged. Its table is as
  rough as a city's: names of its own for the columns, numbers for the lots'
  names, a lot that comes from nothing, one with no shape in a release, one whose
  outline crosses itself and one in no neighborhood. What it gives was worked
  out by hand.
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

    *tables* are what the loading nodes load, by node, in place of the shipped
    datasets, and *code* the code of a loading node that loads another city.
    *picks* are the ids of the selection tags, by node and tag, and *settings*
    the widgets' values, by node and widget. A run of other settings is made
    with :meth:`again`, which keeps what they do not reach."""

    def __init__(self, tables: dict | None = None, code: dict | None = None, picks: dict | None = None, **settings):
        self.tables, self.code, self.picks, self.settings = tables or {}, code or {}, picks or {}, settings
        assert set(self.tables) | set(self.code) <= set(LOADING), "another city goes into the loading nodes alone"
        self.results: dict[str, object] = {}

    def again(self, picks: dict | None = None, **settings) -> "Run":
        other = Run(self.tables, self.code, {**self.picks, **(picks or {})}, **{**self.settings, **settings})
        moved = {node.replace("_", "-") for node in settings} | set(picks or {})
        while more := {node for node, sources in WIRED.items() if node not in moved and moved & set(sources)}:
            moved |= more
        other.results = {node: result for node, result in self.results.items() if node not in moved}
        return other

    def __getitem__(self, name: str):
        import copy

        if name not in self.results:
            self.results[name] = self.call(name, [copy.deepcopy(self[source]) for source in WIRED.get(name, [])])
        return self.results[name]

    def call(self, name: str, values: list):
        """What the node *name* returns for *values*, one for each circle."""
        import geopandas as gpd

        from utk_curio.backend.app.execution.code_references import resolve_references
        from utk_curio.sandbox.util.input_layers import curio_layer
        from utk_curio.sandbox.util.input_names import call_as_node

        def load(dataset_id):
            if name in self.tables:
                return self.tables[name].copy()
            root = REPO / "datasets" / f"{dataset_id}@1"
            return gpd.read_parquet(root / json.loads((root / "manifest.json").read_text(encoding="utf-8"))["dataFile"])

        held, set_here, picked = NODES[name]["metadata"], self.settings.get(name.replace("-", "_"), {}), self.picks.get(name, {})
        assert set(set_here) <= {widget["name"] for widget in held.get("widgets", [])}, (name, set_here)
        assert set(picked) <= {tag["name"] for tag in held.get("selections", [])}, (name, picked)
        widgets = [{**w, "value": set_here[w["name"]]} if w["name"] in set_here else w for w in held.get("widgets", [])]
        tags = [{**tag, "ids": picked.get(tag["name"], tag["ids"])} for tag in held.get("selections", [])]
        slots = list(range(len(values)))
        code, problems = resolve_references(
            self.code.get(name, NODES[name]["content"]), widgets, "python", [{"slot": slot} for slot in slots], selections=tags)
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


def column_of(measure: str) -> str:
    """The column of the lots that *measure* adds up."""
    return {"floor area of homes": "home_area", "floor area of offices": "office_area", "land": "land_area", "buildings": "buildings",
            "lots": "lot", "assessed value of the land": "land_value", "assessed value in all": "total_value"}[measure]


@pytest.mark.parametrize("measure", AUTARK_MEASURES)
def test_the_yearly_totals_of_every_block_are_autarks(brooklyn, measure):
    import pandas as pd

    recorded = pd.read_parquet(RECORDED / "blocks.parquet").set_index(["block", "year"])
    column, unit = AUTARK_MEASURES[measure]
    history = brooklyn.again(study_settings={"measure": measure, "rows": 1000})["blocks-in-view"][0]
    ours = history.set_index(["block", "year"])["value"] / unit
    # Autark adds nothing known up to 0. Here it is empty: no lot of that block has a known amount in that year.
    known = brooklyn["linked-lots"]["lots"].dropna(subset=column_of(measure)).groupby(["block", "year"]).size()
    assert set(ours.index[ours.isna()]) == set(ours.index) - set(known.index)
    ours = ours.fillna(0).round().astype("int64")
    theirs = recorded[column].reindex(ours.index)
    assert len(ours) == len(recorded) == 3_495
    assert (ours == theirs).all(), ours[ours != theirs].head()


def test_the_periods_of_every_lineage_are_autarks(brooklyn):
    """A click on each block and then on each of its lineages gives the shapes
    of Autark's Geometry panel: the same periods, with the same lots, shapes
    and parents. That panel opens by a lot's number, and the city gave one of
    those numbers to a second lot years later. There Autark shows the lineages
    of both lots at once, and here a click follows the one that is clicked.
    No lot has a parent in 2011, so Autark's first period is that year alone.
    Here it goes on for as long as the lots and their shapes stay the same."""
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
            first, second = ({held for held in theirs if held[0] == year} for year in (2011, 2012))
            assert {end for _begins, end, *_ in first} == {2011}
            if {(lot, shape, lot) for _begins, _end, lot, shape, _parent in first} == {held[2:] for held in second}:
                theirs = theirs - first - second | {(2011, end, lot, shape, None) for _begins, end, lot, shape, _parent in second}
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
#: What that city calls three of them.
THEIR_NAMES = {"lot": "parcela", "year": "ano", "block": "quadra"}


def _another_city() -> dict:
    """What a city would put in the loading nodes: Porto Alegre's ground, two
    neighborhoods, three blocks, lots 30 m deep, whose numbers and blocks are
    whole numbers, whose years came as fractions, and columns by its own names.

    In block 1, 101 and 102 (10 m each) merge into 101 by 2003, under a tower of
    900 m² of homes, and 103 (30 m) is cut into 103 and 104 by 2008. 105 is a
    street until then, and 106 has no shape in the release of 2003. In block 2,
    201 takes the new number 202 in 2003. In block 3 nothing changes: 301 is a
    park, of the other neighborhood, 302 is in no neighborhood, and the outline
    of 303 crosses itself."""
    import geopandas as gpd
    from shapely.geometry import Polygon, box

    def lot(west, east, south):
        return box(478000 + west, 6677000 + south, 478000 + east, 6677000 + south + 30)

    bow = Polygon([(478620, 6677100), (478630, 6677130), (478630, 6677100), (478620, 6677130)])
    gone, unknown = None, "no shape"
    drawn = [  # lot, block, area, and the use, the shape and the homes in each release
        (101, 1, "Cais", [("homes", lot(0, 10, 0), 200), ("homes", lot(0, 20, 0), 900), ("homes", lot(0, 20, 0), 900)]),
        (102, 1, "Cais", [("offices and shops", lot(10, 20, 0), 0), gone, gone]),
        (103, 1, "Cais", [("parking", lot(20, 50, 0), 0), ("parking", lot(20, 50, 0), 0), ("homes", lot(20, 35, 0), 300)]),
        (104, 1, "Cais", [gone, gone, ("vacant", lot(35, 50, 0), 0)]),
        (105, 1, "Cais", [gone, gone, ("homes", lot(50, 60, 0), 5000)]),
        (106, 1, "Cais", [("homes", lot(60, 70, 0), 50), ("homes", unknown, 50), ("homes", lot(60, 70, 0), 50)]),
        (201, 2, "Cais", [("homes", lot(0, 10, 100), 150), gone, gone]),
        (202, 2, "Cais", [gone, ("homes", lot(0, 10, 100), 150), ("homes", lot(0, 10, 100), 150)]),
        (301, 3, "Morro", [("open space", lot(500, 600, 100), 0)] * 3),
        (302, 3, None, [("vacant", lot(600, 610, 100), 0)] * 3),
        (303, 3, "Cais", [("parking", bow, 0)] * 3),
    ]
    rows = []
    for number, block, area, releases in drawn:
        for year, held in zip(RELEASES, releases):
            if held:
                use, shape, homes = held
                shape = None if shape == unknown else shape
                land = shape.area if shape else None
                rows.append({"lot": number, "year": float(year), "block": block, "area": area, "use": use, "building_kind": None, "special_area": None,
                             "land_area": land, "office_area": 80.0 if number == 102 else 0.0, "home_area": float(homes),
                             "buildings": int(homes > 0), "land_value": 10 * int(land or 50), "total_value": 10 * int(land or 50) + homes,
                             "currency": "reais", "geometry": shape})
    lots = gpd.GeoDataFrame(rows, crs=31982)
    measures = ["land_area", "office_area", "home_area", "buildings", "land_value", "total_value"]
    places = lots.groupby(["area", "year"])[measures].sum().assign(lots=lots.groupby(["area", "year"]).size()).reset_index()
    outlines = lots[lots.geometry.notna()].assign(geometry=lambda table: table.make_valid()).dissolve("area").convex_hull
    places = gpd.GeoDataFrame(places.assign(currency="reais", group=places["area"].map({"Cais": "Centro", "Morro": "Norte"})),
                              geometry=places["area"].map(outlines).to_numpy(), crs=31982)
    tables = {"yearly-lots": lots[LOTS_COLUMNS], "yearly-neighborhoods": places[PLACES_COLUMNS[:-1]]}
    return {name: table.rename(columns=THEIR_NAMES) for name, table in tables.items()}


def _run_of(tables: dict) -> Run:
    """The example with another city's *tables* in its loading nodes, put there
    as the walkthrough says: with its line that gives the columns their names
    here, and with the part of that city to color."""
    (renames,) = re.findall(r"`(data = data\.rename\([^`]+\))`", EXAMPLE.with_suffix(".md").read_text(encoding="utf-8"))
    loads, part, code = "data = curio_load_data([!! data !!])\n", '"Brooklyn"', {name: NODES[name]["content"] for name in LOADING}
    assert all(held.count(loads) == 1 for held in code.values()) and code["yearly-neighborhoods"].count(part) == 1
    return Run(tables=tables, code={name: held.replace(loads, f"{loads}{renames}\n").replace(part, '"Centro"') for name, held in code.items()})


@pytest.fixture(scope="module")
def elsewhere(package_module) -> Run:
    return _run_of(_another_city())


def test_the_loading_nodes_hand_on_the_columns_the_others_read(brooklyn, elsewhere):
    for run in (brooklyn, elsewhere):
        lots, places = run["yearly-lots"], run["yearly-neighborhoods"]
        assert (list(lots.columns), list(places.columns)) == (LOTS_COLUMNS, PLACES_COLUMNS)
        # Names are text and years are whole, whatever the table holds them as.
        assert all(isinstance(name, str) for name in (*lots["lot"], *lots["block"], *places["area"]))
        assert lots["year"].dtype.kind == places["year"].dtype.kind == "i"


def test_another_city_goes_through_the_same_nodes(elsewhere):
    """No code and no setting is changed. The merger, the split and the new
    number are found, and the views name the city's own years and money."""
    lots = elsewhere["linked-lots"]["lots"].set_index("lot_year")
    assert lots["became"].to_dict() == {
        "2001/101": "as it was", "2003/101": "merged", "2008/101": "merged", "2001/102": "as it was",
        "2001/103": "as it was", "2003/103": "as it was", "2008/103": "split", "2008/104": "split", "2008/105": "no lot before",
        "2001/106": "as it was", "2003/106": "no lot before", "2008/106": "no lot before",
        "2001/201": "as it was", "2003/202": "new number", "2008/202": "new number",
        "2001/301": "as it was", "2003/301": "as it was", "2008/301": "as it was",
        "2001/302": "as it was", "2003/302": "as it was", "2008/302": "as it was",
        "2001/303": "as it was", "2003/303": "as it was", "2008/303": "as it was",
    }

    history, places, _ = elsewhere["blocks-in-view"]
    history = history.set_index("cell")
    assert history["value"].to_dict() == {
        "2001/1": 250, "2003/1": 950, "2008/1": 6250, "2001/2": 150, "2003/2": 150, "2008/2": 150, "2001/3": 0, "2003/3": 0, "2008/3": 0}
    assert history["change"].to_dict() == {
        "2001/1": 0, "2003/1": 700, "2008/1": 6000, "2001/2": 0, "2003/2": 0, "2008/2": 0, "2001/3": 0, "2003/3": 0, "2008/3": 0}
    assert history["title"].unique().tolist() == ["Blocks: floor area of homes (m²), change since 2001"]
    assert history["limit"].iloc[0].endswith("The map shows 2008.")
    # An outline is of all the ground its lots had: 70 by 30 m, 10 by 30 m, and 110 by 30 m with the two halves of a bow.
    outlines = places.set_index("block").to_crs(31982).area
    assert outlines.to_dict() == pytest.approx({"1": 2100, "2": 300, "3": 3450}, abs=1)

    # The block with the most mergers and splits opens, and its lineage with the most lots.
    points, _ = elsewhere["block-lineages"]
    assert points["title"].iloc[0] == "Block 1: its lots that split, merged or took a new number"
    assert points.drop_duplicates("lot")["lot"].tolist() == ["101", "102", "103", "104"]
    shapes = elsewhere["shapes-by-period"]
    assert shapes[shapes["kind"] == "label"]["label"].tolist() == ["2001", "2003 to 2008"]
    assert shapes[shapes["kind"] == "shape"][["lot", "begins", "ends", "ground"]].round().to_numpy().tolist() == [
        ["101", 2001, 2001, 300], ["102", 2001, 2001, 300], ["101", 2003, 2008, 600]]
    # A click on another block, as a chart writes it: one with a new number, and one of no lineage, which shows each lot once.
    clicked = {block: elsewhere.again(picks={"block-lineages": {"block": [block]}}) for block in ("2", "3")}
    assert [run["block-lineages"][0]["title"].iloc[0] for run in clicked.values()] == [
        "Block 2: its lots that split, merged or took a new number", "Block 3: none of its lots split, merged or took a new number"]
    shapes = {block: run["shapes-by-period"][lambda drawn: drawn["kind"] == "shape"] for block, run in clicked.items()}
    assert shapes["2"][["lot", "begins", "ends"]].to_numpy().tolist() == [["201", 2001, 2001], ["202", 2003, 2008]]
    assert dict(zip(shapes["3"]["lot"], shapes["3"]["ground"].round())) == {"301": 3000, "302": 300, "303": 150}

    history, places, no_value = elsewhere["lots-in-view"]
    assert history["title"].iloc[0] == "Lots of block 1: floor area of homes (m²), change since 2001"
    assert sorted(places["lot"]) == ["101", "103", "104", "105", "106", "202", "301", "302", "303"]
    # Three of them have no value in 2001, so they have no change since then.
    assert sorted(no_value["lot"]) == ["104", "105", "202"]
    assert history.set_index("cell")["became"]["2008/105"] == "no lot before"

    history, places, no_value = elsewhere["neighborhoods-in-view"]
    assert history["area"].unique().tolist() == ["Cais"]
    assert sorted(places["area"]) == ["Cais", "Morro"] and no_value["area"].tolist() == ["Morro"]

    # Every lot counts in the floors, whatever became of it and wherever it is.
    floors = elsewhere["floor-area"]
    answer = floors.set_index(["floors_of", "area", "year", "lineage_became"])["floor_area"]
    assert answer["homes", "Cais"].to_dict() == {
        (2001, "as it was"): 50, (2001, "merged or split"): 200, (2001, "new number"): 150,
        (2003, "as it was"): 0, (2003, "merged or split"): 900, (2003, "new number"): 150, (2003, "no lot before"): 50,
        (2008, "as it was"): 0, (2008, "merged or split"): 1200, (2008, "new number"): 150, (2008, "no lot before"): 5050}
    whole = elsewhere["yearly-lots"].groupby("year")[["home_area", "office_area"]].sum()
    assert floors.groupby(["year", "floors_of"])["floor_area"].sum().unstack()[["homes", "offices"]].to_numpy().tolist() == whole.to_numpy().tolist()
    assert elsewhere["lots-to-plot"]["bar_title"].iloc[0] == "Lots of 2008 by use"

    in_money = elsewhere.again(study_settings={"measure": "assessed value of a square metre", "show": "value"})["blocks-in-view"][0]
    assert in_money["title"].iloc[0] == "Blocks: assessed value of a square metre (reais per m²)"
    # The sum of the values over the sum of the ground: 15,000 and 900 of the homes, over 1,500 m². The land of 106 is not known that year.
    assert in_money.set_index("cell")["value"]["2003/1"] == pytest.approx(15_900 / 1_500)


def test_some_years_before_is_years_and_not_releases(elsewhere):
    """The releases are of 2001, 2003 and 2008. Five years before 2008 there is
    one, and two years before it there is none."""
    def changes(**settings):
        history = elsewhere.again(study_settings=settings)["blocks-in-view"][0]
        return history["title"].iloc[0], history[history["block"] == "1"].set_index("year")["change"].fillna(-1).to_dict()

    assert changes(since="some years before", years=5) == (
        "Blocks: floor area of homes (m²), change since 5 years before", {2001: -1, 2003: -1, 2008: 5300})
    assert changes(since="some years before", years=2)[1] == {2001: -1, 2003: 700, 2008: -1}
    # One year for all is the last release that is as many years back, and the title names it.
    assert changes(since="one year for all", years=4) == (
        "Blocks: floor area of homes (m²), change since 2003", {2001: -700, 2003: 0, 2008: 5300})


def test_a_city_that_gives_its_lots_and_nothing_else_goes_through_too(package_module):
    """With no column but those the walkthrough asks for, every node runs, and
    nothing that is not known is shown as 0."""
    tables = _another_city()
    for table, needed in (("yearly-lots", ["parcela", "ano", "quadra", "geometry"]), ("yearly-neighborhoods", ["area", "group", "ano", "lots", "geometry"])):
        tables[table] = tables[table].assign(**{column: None for column in tables[table].columns if column not in needed})
    run = _run_of(tables)
    for name in ("neighborhoods-in-view", "blocks-in-view", "lots-in-view"):
        history, places, no_value = run[name]
        assert history["value"].isna().all() and len(no_value) == len(places) > 0
    assert run["shapes-by-period"]["kind"].value_counts().to_dict() == {"shape": 3, "link": 2, "label": 2}
    assert run["lots-to-plot"]["bar"].isna().all() and run["filter-lots"]["passes"].all()
    assert run["floor-area"]["area"].unique().tolist() == ["no neighborhood given"] and run["floor-area"]["floor_area"].isna().all()


def test_a_part_of_the_city_that_no_neighborhood_is_in_is_told(package_module):
    code = NODES["yearly-neighborhoods"]["content"].replace('"Brooklyn"', '"The Bronx"')
    with pytest.raises(ValueError, match="choose one of these groups: Bronx, Brooklyn, Manhattan, Queens, Staten Island"):
        Run(code={"yearly-neighborhoods": code})["neighborhoods-in-view"]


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


def test_a_dot_of_a_lot_that_nothing_happened_to_is_a_lineage_of_its_own(brooklyn):
    """So a click on it lights that lot in the views linked to Lineages, and no
    other: a view matches the lineage of what is clicked."""
    quiet = brooklyn.again(picks={"block-lineages": {"block": ["270"]}})
    points, (history, places, _) = quiet["block-lineages"][0], quiet["lots-in-view"]
    dot = points.iloc[-1]
    assert set(points.loc[points["lineage"] == dot["lineage"], "lot"]) == {dot["lot"]}
    assert places.loc[places["lineage"] == dot["lineage"], "lot"].tolist() == [dot["lot"]]
    assert not any(table["lineage"].isna().any() for table in (points, history, places))
    shapes = quiet.again(picks={"shapes-by-period": {"lineage": [dot["lot_year"]]}})["shapes-by-period"]
    assert shapes[shapes["kind"] == "shape"]["lot"].unique().tolist() == [dot["lot"]]


def test_a_measure_that_did_not_change_keeps_its_colors_and_its_words(brooklyn):
    """A lot is one lot in every year, so its number of lots never changes: it
    has the color of no change. With no lot left, no number is made up."""
    history, places, no_value = brooklyn.again(study_settings={"measure": "lots"})["lots-in-view"]
    assert places["shade"].dropna().unique().tolist() == [0] and len(no_value) == places["shown"].isna().sum() == 197
    assert history["limit"].iloc[0] == "The colors reach their limit at a gain or a loss of 1. The map shows 2025."
    history, places, no_value = brooklyn.again(filter_lots={"written": "land_area > 1e9"})["blocks-in-view"]
    assert len(no_value) == len(places) and "nan" not in history["limit"].iloc[0]


def test_an_amount_that_is_not_known_is_no_zero(brooklyn):
    """The city gives no land for some lots in some years. A block none of
    whose land is known is empty, and a block's value of a square metre leaves
    out the lots whose land is not known."""
    lots = brooklyn["linked-lots"]["lots"]
    land = brooklyn.again(study_settings={"measure": "land", "rows": 1000})["blocks-in-view"][0].set_index(["block", "year"])["value"]
    for block in ("5", "12"):
        assert land[block].loc[:2018].isna().all() and land[block].loc[2019:].notna().all()
    price = brooklyn.again(study_settings={"measure": "assessed value of a square metre", "show": "value", "rows": 1000})["blocks-in-view"][0]
    price = price.set_index(["block", "year"])["value"]
    known = lots[lots["land_area"] > 0].groupby(["block", "year"])[["total_value", "land_area"]].sum()
    known = (known["total_value"] / known["land_area"]).reindex(price.index)
    assert price.fillna(-1).to_numpy() == pytest.approx(known.fillna(-1).to_numpy())
    # Two condominiums of block 166 have a value and no land in 2018.
    without = lots[(lots["block"] == "166") & (lots["year"] == 2018) & lots["land_area"].isna()]
    assert len(without) == 2 and without["total_value"].sum() > 70e6 and round(price["166", 2018]) == 6_521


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
    """The check box shows ages with the settings as they ship, which show a
    change of every other measure."""
    history, places, no_value = brooklyn.again(lots_in_view={"age": True})["lots-in-view"]
    ages = history.set_index("cell")["value"]
    assert ages["2011/3001740001"] == 0 and ages["2024/3001740001"] == 13 and ages["2025/3001747503"] == 0
    assert history["title"].iloc[0] == "Lots of block 174: years since its number was first used"
    # The oldest has the strongest color, and every lot has one.
    assert places.loc[places["shown"].idxmax(), "shade"] == 1 and places["shade"].nunique() > 10 and no_value.empty


def test_the_other_settings_do_what_they_say(brooklyn):
    import numpy as np
    import pandas as pd

    lots = brooklyn["linked-lots"]["lots"]
    settings = {"measure": "floor area of homes", "show": "value", "rows": 1000}
    history, places, _ = brooklyn.again(study_settings={**settings, "of": "mean of a lot"})["blocks-in-view"]
    means = lots.groupby(["block", "year"])["home_area"].agg(lambda homes: homes.sum() / len(homes))
    assert history["title"].iloc[0] == "Blocks: floor area of homes, mean of a lot (m²)"
    assert history.set_index(["block", "year"])["value"].to_numpy() == pytest.approx(means.reindex(history.set_index(["block", "year"]).index).to_numpy())
    # The year of the maps, back from the last.
    history, places, _ = brooklyn.again(study_settings={**settings, "map_year": 3})["blocks-in-view"]
    then = history[history["year"] == 2022].set_index("block")["value"]
    assert history["limit"].iloc[0].endswith("The map shows 2022.") and places.set_index("block")["shown"].to_dict() == then.to_dict()
    # The order of the rows: by name, 9 before 10, and by the value in the maps' year.
    by_name = brooklyn.again(study_settings={**settings, "order": "name"})["blocks-in-view"][0]["block"].drop_duplicates().tolist()
    assert by_name == sorted(by_name, key=int)
    by_value = brooklyn.again(study_settings={**settings, "order": "value in the year of the maps"})["blocks-in-view"][0]
    assert by_value[by_value["year"] == 2025]["value"].is_monotonic_decreasing
    # The typical range leaves out the lots past the percentile 98 of either value, and keeps the others where they are.
    typical, full = (brooklyn.again(lots_to_plot={"typical": on})["lots-to-plot"] for on in (True, False))
    far = pd.concat([full[axis] > np.ceil(full.loc[full[axis] > 0, axis].quantile(0.98)) for axis in ("x", "y")], axis=1).any(axis=1)
    assert 0 < far.sum() < len(full) / 20 and typical.loc[far, ["x", "y"]].isna().all(axis=None)
    assert typical.loc[~far, ["x", "y"]].equals(full.loc[~far, ["x", "y"]])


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
    # What the lots whose land is not given do to a neighborhood's value of a square metre.
    totals, known = places.set_index(["area", "year"]), lots[lots["land_area"] > 0].groupby(["area", "year"])[["total_value", "land_area"]].sum()
    too_high = (totals["total_value"] / totals["land_area"]).reindex(known.index) / (known["total_value"] / known["land_area"]) - 1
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
        f"| `no lot before`, such as a street that became a lot | brown | {(now['became'] == 'no lot before').sum()} |",
        f"the block with the most mergers and splits, block {block['block'].iloc[0]}.",
        f"one of them has {block['home_area']['2022/3001747502']:,.0f} m² of homes;",
        f"with {block['home_area']['2025/3001747503']:,.0f} m² of homes.",
        *(f"| {words} | {thousands(homes[first][name])} | {thousands(homes[last][name])} | {shares[name]:.0%} |" for name, words in (
            ("merged or split", "Merged or split at some time"), ("new number", "Only a new number"), ("as it was", "As they were"))),
        f"In Brooklyn Heights and Cobble Hill the first share is {heights['merged or split']:.0%}",
        f"they went from {thousands(offices[first]['merged or split'])} to {thousands(offices[last]['merged or split'])} m².",
        f"{lineages['new number']} of {lineages.sum()}, are only new numbers.",
        f"The city's files give no land in {lots['land_area'].isna().sum()} of the lots' rows.",
        f"which makes it up to {too_high.max():.1%} too high, in {too_high.idxmax()[1]}.",
    ]
    text = " ".join(EXAMPLE.with_suffix(".md").read_text(encoding="utf-8").split())
    missing = [sentence for sentence in said if " ".join(sentence.split()) not in text]
    assert not missing, "the walkthrough does not say:\n" + "\n".join(missing)
