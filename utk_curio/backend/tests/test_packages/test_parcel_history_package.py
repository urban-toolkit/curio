"""``curio.parcel-history@1``: the lots of a city followed from one year to the
next, by its one node, Link Lots Across Years.

The proof: on the lots the Data Catalog ships of two neighborhoods of
Brooklyn, 2011 to 2025, the node gives what Autark's Urban Chronicles gave on
them, recorded once from its own code (``fixtures/parcel_history/``, see its
``ATTRIBUTION.md``): the same 57,975 links, the same shape, parent and lineage
for each of the 61,974 rows. Autark's files hold shapes that are matched
already, so its matching is compared on 11 lots made up for it as well.

The method knows no city. A small area drawn here in Porto Alegre, in the
southern hemisphere, with releases in 2001, 2003 and 2008 and columns of other
names, has every rule worked out by hand: a merger, a split, new numbers, an
outline that drifts, a lot that is missing for a release, one with no shape,
one that comes from nothing, a boundary that moves by a little more and by a
little less than a quarter of a lot, and ground that goes to another block.
Beside it are the units of a condominium drawn on one another, which Autark's
files do not have.

The node is run as a run runs it: its template's source with its widgets
written in, its package's module staged. The libraries are imported inside the
tests, so a checkout without one fails its tests alone.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.parcel-history@1"
MODULE = "parcel_history"
LOTS = REPO / "datasets" / "data.nyc.downtown-brooklyn-lots@1" / "data" / "lots.parquet"
RECORDED = Path(__file__).resolve().parent / "fixtures" / "parcel_history"
#: The columns the node adds to the lots, and those of its links.
ADDED = ["lot_year", "shape_id", "came_from", "lineage", "became", "lineage_became"]
LINK_COLUMNS = ["from", "to", "block", "lineage", "overlap", "share"]

#: The area made up in Porto Alegre: its coordinate system, SIRGAS 2000 / UTM
#: zone 22S, a corner to draw from, its releases and its columns' names.
CRS, EAST, NORTH = 31982, 478000, 6677000
RELEASES = (2001, 2003, 2008)
NAMES = {"number": "parcela", "year": "ano", "block": "quadra"}
#: A lot that a release does not have.
GONE = "gone"


@pytest.fixture(scope="module")
def link_lots_node(tmp_path_factory):
    """Link Lots Across Years, called with a table and its widgets' values, as
    a run of the node runs its code."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    (template,) = manifest["templates"]
    source = (PACKAGE / template["source"]).read_text(encoding="utf-8")

    def node(table, **values):
        assert set(values) <= {widget["name"] for widget in template["widgets"]}, values
        widgets = [{**w, "value": values[w["name"]]} if w["name"] in values else w for w in template["widgets"]]
        code, problems = resolve_references(source, widgets)
        assert problems == [], problems
        return call_as_node("\n".join("    " + line for line in code.splitlines()), {}, table, [0])

    run = tmp_path_factory.mktemp("run")
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield node


# ---------------------------------------------------------------------------
# What Autark gave
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def shipped():
    import geopandas as gpd

    return gpd.read_parquet(LOTS)


@pytest.fixture(scope="module")
def linked(link_lots_node, shipped):
    """The shipped lots through the node, its widgets as they come."""
    return link_lots_node(shipped)


def test_the_node_hands_on_the_lots_it_was_given_and_their_links(shipped, linked):
    """Two tables, each under its name: the rows as they came, in their order
    and their coordinate system, with the columns the node adds."""
    assert list(linked) == ["lots", "links"]
    lots, links = linked["lots"], linked["links"]
    assert list(lots.columns) == [*shipped.columns, *ADDED]
    assert lots.crs == shipped.crs and lots[list(shipped.columns)].equals(shipped)
    assert list(links.columns) == LINK_COLUMNS
    assert lots["lot_year"].is_unique
    assert set(links["from"]) | set(links["to"]) <= set(lots["lot_year"])


def test_the_links_are_autarks(linked):
    import pandas as pd

    recorded = pd.read_parquet(RECORDED / "links.parquet")
    theirs = set(zip(recorded["year"].astype(str) + "/" + recorded["lot"],
                     (recorded["year"] + 1).astype(str) + "/" + recorded["next_lot"]))
    ours = list(zip(linked["links"]["from"], linked["links"]["to"]))
    assert len(theirs) == len(recorded) == 57_975
    assert len(ours) == len(set(ours))
    assert set(ours) - theirs == set() and theirs - set(ours) == set()


@pytest.mark.parametrize("column, values", [("shape_id", 4_561), ("came_from", None), ("lineage", 212)])
def test_each_lots_shape_parent_and_lineage_are_autarks(linked, column, values):
    import pandas as pd

    recorded = pd.read_parquet(RECORDED / "lots.parquet")
    lots = linked["lots"]
    assert len(recorded) == len(lots) == 61_974
    theirs = pd.Series(recorded[column].to_numpy(), recorded["year"].astype(str) + "/" + recorded["lot"])
    ours = lots.set_index("lot_year")[column].reindex(theirs.index)
    different = theirs[(ours.fillna("none") != theirs.fillna("none")).to_numpy()]
    assert different.empty, f"{len(different)} rows, such as {different.head(3).to_dict()}"
    if values:
        assert lots[column].nunique() == values


def test_what_became_of_the_lots_agrees_with_their_links(linked):
    """The two columns Autark does not have, held to its links: a lineage of
    merged or split lots has a lot with several before it or several after."""
    lots, links = linked["lots"], linked["links"]
    branches = set(links["to"][links["to"].duplicated()]) | set(links["from"][links["from"].duplicated()])
    in_lineages = lots[lots["lineage"].notna()]
    branched = in_lineages["lot_year"].isin(branches).groupby(in_lineages["lineage"]).any()
    said = in_lineages.groupby("lineage")["lineage_became"].agg(["first", "nunique"])
    assert (said["nunique"] == 1).all()
    assert (said["first"] == branched.map({True: "merged or split", False: "new number"})).all()
    assert said["first"].value_counts().to_dict() == {"merged or split": 108, "new number": 104}
    assert set(lots[lots["lineage"].isna()]["lineage_became"]) == {"as it was"}
    last = lots[lots["year"] == lots["year"].max()]
    assert last["became"].value_counts().to_dict() == {"as it was": 3_785, "new number": 104, "split": 93, "merged": 88}
    # In these files every lot after the first year has one before it.
    assert set(lots["became"]) == {"as it was", "new number", "split", "merged"}


def _cases():
    return json.loads((RECORDED / "shapes.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["case"])
def test_a_lot_keeps_its_shape_as_autark_keeps_it(link_lots_node, case):
    import geopandas as gpd

    crs = json.loads((RECORDED / "shapes.json").read_text(encoding="utf-8"))["crs"]
    table = gpd.GeoDataFrame(
        {"lot": "1", "year": case["years"], "block": "1"}, geometry=gpd.GeoSeries.from_wkt(case["shapes"]), crs=crs)
    ids = link_lots_node(table)["lots"]["shape_id"]
    assert [int(name.split("-")[1]) if isinstance(name, str) else None for name in ids] == case["kept_from"]


# ---------------------------------------------------------------------------
# Another city, worked out by hand
# ---------------------------------------------------------------------------

def _area():
    """The lots made up in Porto Alegre, 30 m deep and side by side."""
    import geopandas as gpd
    from shapely.geometry import box

    def lot(west, east, south=0):
        return box(EAST + west, NORTH + south, EAST + east, NORTH + south + 30)

    drawn = {
        ("Q1", "A1"): [lot(0, 10), lot(0, 20), lot(0, 20)],  # merged with A2, under its own number
        ("Q1", "A2"): [lot(10, 20), GONE, GONE],
        ("Q1", "A3"): [lot(20, 50), lot(20, 50), lot(20, 35)],  # cut in two, a piece keeps the number
        ("Q1", "A4"): [GONE, GONE, lot(35, 50)],
        ("Q1", "A5"): [lot(50, 60), GONE, GONE],  # a new number in each release
        ("Q1", "B5"): [GONE, lot(50, 60), GONE],
        ("Q1", "C5"): [GONE, GONE, lot(50, 60)],
        ("Q1", "A6"): [lot(60, 70), lot(60.005, 70.005), lot(60.012, 70.012)],  # drifts by 5 mm, then 12 mm in all
        ("Q1", "A7"): [lot(70, 80), GONE, lot(70, 80)],  # a release leaves it out
        ("Q1", "A8"): [lot(80, 90), None, lot(80, 90)],  # a release has no shape for it
        ("Q1", "A9"): [GONE, lot(90, 100), lot(90, 100)],  # a street until then
        ("Q2", "D1"): [lot(0, 10, 100), lot(2.6, 12.6, 100), GONE],  # takes 26% of D2
        ("Q2", "D2"): [lot(10, 20, 100), lot(12.6, 22.6, 100), GONE],
        ("Q3", "E1"): [lot(0, 10, 200), lot(2.4, 12.4, 200), GONE],  # takes 24% of E2
        ("Q3", "E2"): [lot(10, 20, 200), lot(12.4, 22.4, 200), GONE],
        ("Q4", "F1"): [lot(0, 10, 300), GONE, GONE],  # its ground goes to a lot of another block
        ("Q5", "G1"): [GONE, lot(0, 10, 300), GONE],
    }
    rows = [
        {"quadra": block, "parcela": number, "ano": release, "geometry": shape}
        for (block, number), shapes in drawn.items() for release, shape in zip(RELEASES, shapes)
        if not isinstance(shape, str)
    ]
    # In longitude and latitude, and in no order.
    return gpd.GeoDataFrame(rows, crs=CRS).to_crs(4326).sample(frac=1, random_state=3)


#: For each row of the area: the release its shape began in, the lot it came
#: from, its lineage, and what became of it and of its lineage.
WORKED_OUT = {
    "2001/A1": (2001, None, "2001/A1", "as it was", "merged or split"),
    "2003/A1": (2003, "A1", "2001/A1", "merged", "merged or split"),
    "2008/A1": (2003, "A1", "2001/A1", "merged", "merged or split"),
    "2001/A2": (2001, None, "2001/A1", "as it was", "merged or split"),
    "2001/A3": (2001, None, "2001/A3", "as it was", "merged or split"),
    "2003/A3": (2001, "A3", "2001/A3", "as it was", "merged or split"),
    "2008/A3": (2008, "A3", "2001/A3", "split", "merged or split"),
    "2008/A4": (2008, "A3", "2001/A3", "split", "merged or split"),
    "2001/A5": (2001, None, "2001/A5", "as it was", "new number"),
    "2003/B5": (2003, "A5", "2001/A5", "new number", "new number"),
    "2008/C5": (2008, "B5", "2001/A5", "new number", "new number"),
    "2001/A6": (2001, None, None, "as it was", "as it was"),
    "2003/A6": (2001, "A6", None, "as it was", "as it was"),
    "2008/A6": (2008, "A6", None, "as it was", "as it was"),
    "2001/A7": (2001, None, None, "as it was", "as it was"),
    "2008/A7": (2008, None, None, "no lot before", "no lot before"),
    "2001/A8": (2001, None, None, "as it was", "as it was"),
    "2003/A8": (None, None, None, "no lot before", "no lot before"),
    "2008/A8": (2008, None, None, "no lot before", "no lot before"),
    "2003/A9": (2003, None, None, "no lot before", "no lot before"),
    "2008/A9": (2003, "A9", None, "no lot before", "no lot before"),
    "2001/D1": (2001, None, "2001/D1", "as it was", "merged or split"),
    "2003/D1": (2003, "D1", "2001/D1", "merged", "merged or split"),
    "2001/D2": (2001, None, "2001/D1", "as it was", "merged or split"),
    "2003/D2": (2003, "D2", "2001/D1", "split", "merged or split"),
    "2001/E1": (2001, None, None, "as it was", "as it was"),
    "2003/E1": (2003, "E1", None, "as it was", "as it was"),
    "2001/E2": (2001, None, None, "as it was", "as it was"),
    "2003/E2": (2003, "E2", None, "as it was", "as it was"),
    "2001/F1": (2001, None, None, "as it was", "as it was"),
    "2003/G1": (2003, None, None, "no lot before", "no lot before"),
}
#: The links between two numbers, with the ground they share in square metres
#: and its share of the smaller lot. Every other link is of a lot to itself.
CROSSED = {
    ("2001/A2", "2003/A1"): ("Q1", 300, 1.0),
    ("2003/A3", "2008/A4"): ("Q1", 450, 1.0),
    ("2001/A5", "2003/B5"): ("Q1", 300, 1.0),
    ("2003/B5", "2008/C5"): ("Q1", 300, 1.0),
    ("2001/D2", "2003/D1"): ("Q2", 78, 0.26),
}


def test_a_city_in_the_southern_hemisphere_is_followed_as_worked_out_by_hand(link_lots_node):
    area = _area()
    out = link_lots_node(area, **NAMES)
    lots, links = out["lots"], out["links"]
    assert (lots["parcela"].to_numpy() == area["parcela"].to_numpy()).all(), "the rows keep their order"
    got = {}
    for row in lots.itertuples():
        said = [row.came_from, row.lineage, row.became, row.lineage_became]
        began = row.shape_id if isinstance(row.shape_id, str) else None
        assert began is None or began.startswith(f"{row.parcela}-")
        got[row.lot_year] = (began and int(began.split("-")[1]), *(v if isinstance(v, str) else None for v in said))
    assert got == WORKED_OUT
    assert (links["from"].str[5:] == links["to"].str[5:]).sum() == len(links) - len(CROSSED) == 11
    crossed = links[links["from"].str[5:] != links["to"].str[5:]]
    assert {(r["from"], r["to"]): (r["block"], round(r["overlap"]), round(r["share"], 3)) for _, r in crossed.iterrows()} == CROSSED
    # On the ground, to a square centimetre: longitude and latitude were turned into metres of the area's own zone.
    assert crossed["overlap"].to_numpy() == pytest.approx([CROSSED[key][1] for key in zip(crossed["from"], crossed["to"])], rel=1e-6)


def test_units_drawn_on_one_another_keep_their_own_words(link_lots_node):
    """Three units of a condominium have one shape, their building's lot. They
    are linked to one another, by Autark's rule, and nothing happens to them
    until one takes a new number. Beside them two lots merge as ever."""
    import geopandas as gpd
    from shapely.geometry import box

    whole, west, east = (box(EAST + a, NORTH, EAST + b, NORTH + 30) for a, b in ((0, 20), (30, 40), (40, 50)))
    drawn = {2001: {"U1": whole, "U2": whole, "U3": whole, "V1": west, "V2": east},
             2002: {"U1": whole, "U2": whole, "U3": whole, "V1": west.union(east)},
             2003: {"U1": whole, "U2": whole, "U4": whole, "V1": west.union(east)}}
    table = gpd.GeoDataFrame([{"lot": lot, "year": year, "block": 9, "geometry": shape} for year, held in drawn.items() for lot, shape in held.items()], crs=CRS)
    out = link_lots_node(table)
    lots = out["lots"].set_index("lot_year")
    assert lots["became"].to_dict() == {
        **{f"{year}/{lot}": "as it was" for year, lot in (
            (2001, "U1"), (2001, "U2"), (2001, "U3"), (2001, "V1"), (2001, "V2"), (2002, "U1"), (2002, "U2"), (2002, "U3"), (2003, "U1"), (2003, "U2"))},
        "2002/V1": "merged", "2003/V1": "merged", "2003/U4": "new number"}
    assert lots.groupby("lineage")["lineage_became"].unique().map(list).to_dict() == {"2001/U1": ["new number"], "2001/V1": ["merged or split"]}
    assert lots["came_from"].dropna().to_dict() == {
        "2002/U1": "U1", "2002/U2": "U2", "2002/U3": "U3", "2002/V1": "V1", "2003/U1": "U1", "2003/U2": "U2", "2003/U4": "U1", "2003/V1": "V1"}
    # Each unit to each of the next year, and a block keeps the type its column has.
    assert len(out["links"]) == 9 + 9 + 2 + 1 and out["links"]["block"].tolist() == [9] * 21


def test_the_settings_are_the_widgets(link_lots_node):
    """Each setting moves the case it is about: at 23% the boundary of E moves
    enough, at 27% that of D does not; a field of 100 m that moves by 1.5 cm
    keeps its shape at 2 cm; and a strip that gained 1.8% keeps it when 98% is
    enough."""
    import geopandas as gpd
    from shapely.geometry import box

    area = _area()

    def became(**settings):
        lots = link_lots_node(area, **NAMES, **settings)["lots"].set_index("lot_year")
        return [lots["became"][row] for row in ("2003/D1", "2003/E1")]

    assert became() == ["merged", "as it was"]
    assert became(least_share=23) == ["merged", "merged"]
    assert became(least_share=27) == ["as it was", "as it was"]

    def kept(west, east, moved_west, moved_east, **settings):
        shapes = [box(EAST + a, NORTH, EAST + b, NORTH + 100) for a, b in ((west, east), (moved_west, moved_east))]
        table = gpd.GeoDataFrame({"lot": "1", "year": [1, 2], "block": "1"}, geometry=shapes, crs=CRS)
        return link_lots_node(table, **settings)["lots"]["shape_id"].nunique() == 1

    field, strip = (0, 100, 0.015, 100.015), (0, 1, -0.009, 1.009)
    assert not kept(*field) and kept(*field, tolerance=2)
    assert not kept(*strip) and kept(*strip, same_area=98)


def test_an_area_with_nothing_to_link_gives_its_rows_and_no_link(link_lots_node):
    import geopandas as gpd

    area = _area()
    for table in (area[area["ano"] == 2001], area.iloc[:0], area.assign(geometry=gpd.GeoSeries([None] * len(area), index=area.index, crs=4326))):
        out = link_lots_node(table, **NAMES)
        assert len(out["lots"]) == len(table) and list(out["lots"].columns)[-len(ADDED):] == ADDED
        assert len(out["links"]) == 0 and list(out["links"].columns) == LINK_COLUMNS


def test_a_shape_whose_outline_crosses_itself_is_mended(link_lots_node):
    import geopandas as gpd
    from shapely.geometry import Polygon

    bow = Polygon([(EAST, NORTH), (EAST + 10, NORTH + 30), (EAST + 10, NORTH), (EAST, NORTH + 30)])
    table = gpd.GeoDataFrame({"lot": 7.0, "year": [2001.0, 2002.0], "block": 3}, geometry=[bow, bow], crs=CRS)
    out = link_lots_node(table)
    # Its number and its year came as fractions, and are whole.
    assert out["lots"]["lot_year"].tolist() == ["2001/7", "2002/7"]
    assert out["links"]["overlap"].tolist() == pytest.approx([150], rel=1e-6)


def test_the_areas_of_a_collection_are_the_lot(link_lots_node):
    """Mending an outline with a spike, or cutting a map, can leave a line
    beside a lot's area."""
    import geopandas as gpd
    from shapely.geometry import GeometryCollection, LineString, box

    whole = box(EAST, NORTH, EAST + 10, NORTH + 30)
    spiked = GeometryCollection([whole, LineString([(EAST + 10, NORTH), (EAST + 14, NORTH)])])
    out = link_lots_node(gpd.GeoDataFrame({"lot": "7", "year": [2001, 2002], "block": "3"}, geometry=[whole, spiked], crs=CRS))
    assert out["lots"]["shape_id"].tolist() == ["7-2001", "7-2001"]
    assert out["links"]["overlap"].tolist() == pytest.approx([300], rel=1e-6)


def _with_dates(area):
    import pandas as pd

    return area.assign(ano=pd.to_datetime(area["ano"].astype(str) + "-01-01"))


def _without_shapes(area):
    import pandas as pd

    return pd.DataFrame(area.drop(columns="geometry"))


@pytest.mark.parametrize("change, settings, words", [
    (_without_shapes, {}, "one table with the shape of each lot"),
    (lambda area: area, {"number": "lote"}, "have no column 'lote'. Their columns are quadra, parcela, ano, geometry"),
    (lambda area: area.set_crs(None, allow_override=True), {}, "no coordinate system"),
    (lambda area: area.assign(quadra=area["quadra"].where(area["quadra"] != "Q2")), {}, "'quadra' is empty in some rows"),
    (lambda area: area.assign(ano=area["ano"] + 0.5), {}, "must hold whole years"),
    (_with_dates, {}, "must hold whole years"),
    (lambda area: area.assign(parcela="1"), {}, "have the number 1: a lot has one row for each year"),
    (lambda area: area.assign(geometry=area.geometry.boundary), {}, "Every lot is an area"),
    (lambda area: area, {"least_share": 0}, "least_share is a percentage above 0"),
    (lambda area: area, {"same_area": 101}, "same_area is a percentage above 0 and up to 100"),
    (lambda area: area, {"tolerance": -1}, "tolerance is a distance in centimetres"),
], ids=["no-shapes", "a-wrong-name", "no-crs", "an-empty-block", "half-years", "dates", "a-lot-twice", "lines", "no-share", "too-much-area",
        "a-negative-distance"])
def test_a_table_it_cannot_follow_is_refused_with_what_to_mend(link_lots_node, change, settings, words):
    with pytest.raises((TypeError, ValueError)) as refused:
        link_lots_node(change(_area()), **{**NAMES, **settings})
    assert words in str(refused.value)


# ---------------------------------------------------------------------------
# What it says of itself
# ---------------------------------------------------------------------------

def test_its_source_names_the_original_by_commit_and_the_readme_cites_the_paper():
    source = json.loads((PACKAGE / "sources" / "SOURCE.json").read_text(encoding="utf-8"))
    assert source["upstream"] == "https://github.com/urban-toolkit/autark"
    assert source["commit"] in (RECORDED / "ATTRIBUTION.md").read_text(encoding="utf-8").replace("\n", " ")
    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    assert "https://doi.org/10.1109/SIBGRAPI59091.2023.10347138" in readme
    assert "https://doi.org/10.48550/arXiv.2112.06122" in readme
