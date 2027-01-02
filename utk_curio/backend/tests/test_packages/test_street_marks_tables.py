"""``curio.street-marks@1``: what Cut Streets, Add Nearby and Street Corners give.

The three hold a document that only makes tables, so a run on the server runs
them: compiled by the browser's own compiler and run by Autark's database in
the sandbox's Node. Here they run so over a made-up town, one after the other,
each on what the one before it handed on, and what they give is held to plain
geometry: the streets and the points in meters, in a zone of UTM, measured with
Shapely. What they refuse is held to the words that the package's skill quotes.

The documents, the maps and what is written of them are
``test_street_marks_package.py``'s.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.street-marks@1"
TEMPLATES = {template["id"]: template for template in json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))["templates"]}
CUT, NEAR, CORNERS = "cut-streets", "add-nearby", "street-corners"
#: The town's own system, a zone of UTM, and where its corner lies there.
ZONE, CORNER = "EPSG:32631", (500_000, 4_650_000)
#: Each street's name, its lanes and its points, in meters from the town's corner. Cedar has a bend, and Mill Lane ends nowhere.
STREETS = [
    ("First", 2, [(0, 0), (150, 0), (300, 0)]), ("Second", 4, [(0, 120), (150, 120), (300, 120)]), ("Ash", 1, [(0, 0), (0, 120)]),
    ("Birch", 0, [(150, 0), (150, 120)]), ("Cedar", 3, [(300, 0), (330, 60), (300, 120)]), ("Mill Lane", None, [(150, 120), (150, 204)]),
]
#: The blocks between the corners, by street, as the places along it where each begins and ends.
BLOCKS = {"First": [(0, 150), (150, 300)], "Second": [(0, 150), (150, 300)], "Ash": [(0, 120)], "Birch": [(0, 120)], "Cedar": [(0, 134.164)], "Mill Lane": [(0, 84)]}
#: How many blocks meet at each corner, by its place.
MEET = {(0, 0): 2, (150, 0): 3, (300, 0): 2, (0, 120): 2, (150, 120): 4, (300, 120): 2, (150, 204): 1}
MONTHS = ["2020_jan", "2020_feb", "2021_jan"]
#: How far the points count, in meters, in these tests.
REACH = 20


def _streets():
    import geopandas as gpd
    from shapely.geometry import LineString

    return gpd.GeoDataFrame(
        {"name": [name for name, _lanes, _places in STREETS], "lanes": [lanes for _name, lanes, _places in STREETS]},
        geometry=[LineString([(CORNER[0] + x, CORNER[1] + y) for x, y in places]) for _name, _lanes, places in STREETS], crs=ZONE,
    )


def _reports():
    """Points all over the town and past its edges, none of them so near to the
    end of a reach that a rounding decides whether it counts."""
    import geopandas as gpd
    import numpy as np

    rng = np.random.default_rng(7)
    x, y = rng.uniform(-40, 370, 260), rng.uniform(-40, 250, 260)
    columns = {"reports": rng.integers(0, 5, 260), "noise": rng.uniform(40, 80, 260).round(1), "kind": rng.choice(["broken", "blocked"], 260),
               **{month: rng.integers(0, 9, 260) for month in MONTHS}}
    made = gpd.GeoDataFrame(columns, geometry=gpd.points_from_xy(CORNER[0] + x, CORNER[1] + y), crs=ZONE)
    lines = _streets().geometry
    near = np.array([made.distance(line).to_numpy() for line in lines])
    return made[(np.abs(near - REACH) > 0.5).all(axis=0)].reset_index(drop=True)


def _document(template_id: str, layer: str | None = None, **values) -> str:
    """The document as a run on the server sends it, its widgets at *values*,
    else at their defaults, and the tag of *layer*, when it is one of several
    that the first circle brings, where the tag of that circle stands."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    template = TEMPLATES[template_id]
    assert set(values) <= {widget["name"] for widget in template["widgets"]}
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in template["widgets"]]
    written = (PACKAGE / template["source"]).read_text(encoding="utf-8").replace("[!! input_0 !!]", f"[!! input_0:{layer} !!]" if layer else "[!! input_0 !!]")
    text, problems = resolve_references(written, widgets, "json", inputs=[{"slot": slot} for slot in range(len(template["inputPorts"]))], grammar="autk-grammar")
    assert problems == [], problems
    return text


@pytest.fixture(scope="module")
def sandbox(tmp_path_factory):
    """A store of the sandbox's for this module, and DuckDB's extensions where its Node finds them."""
    from utk_curio.cli import dependencies
    from utk_curio.sandbox.app.worker import _worker_init
    from utk_curio.sandbox.util.db import init_db, release_connection

    root = tmp_path_factory.mktemp("street-marks")
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {"CURIO_LAUNCH_CWD": root, "CURIO_SHARED_DATA": root / "data", "HOME": root}.items():
            patch.setenv(name, str(value))
        patch.setattr(Path, "home", lambda: root)
        # An address nothing answers at: a node that takes its input alone asks no server.
        patch.setenv("FLASK_BACKEND_HOST", "curio-backend.invalid")
        patch.setenv("FLASK_BACKEND_PORT", "1")
        release_connection()
        init_db()
        dependencies.seed_duckdb_extensions()
        _worker_init()
        yield root
        release_connection()


def _stored(value) -> str:
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id="in")


def _ran(template_id: str, *given: str, **values) -> dict:
    """What a run on the server of the node makes of the outputs *given*, one for each circle."""
    from utk_curio.common.autk_data_compiler import compile_data_spec
    from utk_curio.sandbox.app.worker import execute_js_code

    (path, kind) = (given[0], "") if len(given) == 1 else (repr([{"path": one} for one in given]), "outputs")
    return execute_js_code(compile_data_spec(_document(template_id, **values), len(given)), path, "AUTK_GRAMMAR", kind, launch_dir=str(REPO), input_slots=list(range(len(given))))


def _handed(template_id: str, *given: str, **values) -> tuple[str, str, object]:
    """The output of such a run, and the one table it hands on: its name, and its rows in the town's system."""
    import geopandas as gpd

    from utk_curio.sandbox.util.parsers import load_from_duckdb

    result = _ran(template_id, *given, **values)
    assert result["output"]["path"], result["stderr"]
    (layer,) = load_from_duckdb(result["output"]["path"])
    rows = layer["geojson"]
    crs = ((rows.get("crs") or {}).get("properties") or {}).get("name") or "EPSG:3395"
    return result["output"]["path"], layer["name"], gpd.GeoDataFrame.from_features(rows["features"], crs=crs).to_crs(ZONE)


def _place(point) -> tuple[int, int]:
    return round(point.x - CORNER[0]), round(point.y - CORNER[1])


@pytest.fixture(scope="module")
def town(sandbox):
    """The blocks of the town, and what the reports within reach of each add up to, by the outputs that hold them."""
    streets, reports = _stored(_streets()), _stored(_reports())
    blocks = _handed(CUT, streets)
    near = _handed(NEAR, blocks[0], reports, amount=REACH, sum=["reports", "2020_*"], mean=["noise"], max=["2021_jan"])
    return {"streets": streets, "reports": reports, "blocks": blocks, "near": near}


# ---------------------------------------------------------------------------
# Cut Streets
# ---------------------------------------------------------------------------


def _along(rows) -> dict:
    """Where each row lies on its street, as the places along it where it begins and ends, by street."""
    lines = {name: line for name, line in zip(_streets()["name"], _streets().geometry)}
    found: dict = {}
    for name, piece in zip(rows["name"], rows.geometry):
        from shapely.geometry import Point

        ends = sorted(lines[name].project(Point(piece.coords[end])) for end in (0, -1))
        assert lines[name].distance(piece.interpolate(0.5, normalized=True)) < 0.05, f"a piece of {name} lies off it"
        found.setdefault(name, []).append(tuple(ends))
    return {name: sorted(pieces) for name, pieces in found.items()}


def _near(got: dict, wanted: dict) -> bool:
    return set(got) == set(wanted) and all(
        len(got[name]) == len(wanted[name]) and all(abs(a - b) < 0.1 for one, other in zip(got[name], wanted[name]) for a, b in zip(one, other)) for name in wanted)


def test_as_it_comes_it_cuts_streets_at_their_corners_into_whole_blocks(town):
    _path, name, blocks = town["blocks"]
    assert name == "pieces"
    assert _near(_along(blocks), BLOCKS), _along(blocks)
    assert blocks["piece_id"].is_unique and blocks.groupby("name")["street_id"].nunique().eq(1).all()
    assert all(abs(length - line.length) < 0.1 for length, line in zip(blocks["length"], blocks.geometry))
    # North is 0 degrees and east 90, and each piece keeps its street's columns.
    assert {round(bearing) % 180 for bearing in blocks.loc[blocks["name"] == "First", "bearing"]} == {90}
    assert {round(bearing) % 180 for bearing in blocks.loc[blocks["name"] == "Ash", "bearing"]} == {0}
    assert dict(zip(blocks["name"], blocks["lanes"]))["Second"] == 4


def _pieces(per_200_m, middle: float) -> dict:
    """The blocks cut as the package's guide says: each into the whole number of equal pieces nearest to what is asked, in its middle."""
    wanted = {}
    for name, blocks in BLOCKS.items():
        asked = per_200_m(name)
        for begin, end in blocks if asked else []:
            count = max(1, round((end - begin) * asked / 200))
            start, step = begin + (end - begin) * (1 - middle) / 2, (end - begin) * middle / count
            wanted.setdefault(name, []).extend((start + k * step, start + (k + 1) * step) for k in range(count))
    return wanted


@pytest.mark.parametrize(("values", "per_200_m"), [
    ({"density": "15"}, lambda name: 15),
    ({"density": "10", "middle": 0.6}, lambda name: 10),
    # By a column, the greatest value of which gives 100, and 0 or none no piece at all.
    ({"density": "lanes"}, lambda name: 25 * (dict((street, lanes) for street, lanes, _places in STREETS)[name] or 0)),
])
def test_it_cuts_each_block_into_equal_pieces_as_many_as_asked_or_by_a_column(town, values, per_200_m):
    _path, _name, pieces = _handed(CUT, town["streets"], **values)
    wanted = _pieces(per_200_m, values.get("middle", 1))
    assert _near(_along(pieces), wanted), {name: (len(found), len(wanted.get(name, []))) for name, found in _along(pieces).items()}


def test_it_cuts_the_roads_of_a_city_by_the_tag_the_guide_names(town):
    import geopandas as gpd

    ground = gpd.GeoDataFrame(geometry=[_streets().union_all().envelope.buffer(50)], crs=ZONE)
    city = _stored({"table_osm_surface": ground, "table_osm_roads": _streets()})
    _path, name, blocks = _handed(CUT, city, layer="table_osm_roads")
    assert name == "pieces" and _near(_along(blocks), BLOCKS), _along(blocks)
    for guide in ("README.md", "skills/street-marks/SKILL.md"):
        assert "`[!! input_0:table_osm_roads !!]`" in PACKAGE.joinpath(guide).read_text(encoding="utf-8"), guide


def test_at_bends_it_cuts_a_street_where_it_turns_too(town):
    _path, _name, pieces = _handed(CUT, town["streets"], at="bends")
    half = BLOCKS["Cedar"][0][1] / 2
    assert _near(_along(pieces), {**BLOCKS, "Cedar": [(0, half), (half, 2 * half)]}), _along(pieces)


# ---------------------------------------------------------------------------
# Add Nearby
# ---------------------------------------------------------------------------


def _within(rows, reach: float):
    """For each row, the reports within *reach* meters of it."""
    reports = _reports()
    return [reports[reports.distance(shape) <= reach] for shape in rows.geometry]


def test_each_block_gets_the_sum_the_mean_and_the_greatest_of_what_lies_near_it(town):
    _path, _name, near = town["near"]
    assert list(near["piece_id"]) == list(town["blocks"][2]["piece_id"])
    found = _within(near, REACH)
    for month in ["reports", "2020_jan", "2020_feb"]:
        assert list(near[month]) == [reports[month].sum() for reports in found], month
    assert list(near["noise"]) == [pytest.approx(reports["noise"].mean()) for reports in found]
    assert list(near["2021_jan"]) == [reports["2021_jan"].max() for reports in found]
    # Points near two streets count for both, and those past the last street count too.
    reports = _reports()
    alone = reports[reports.distance(_streets().union_all()) <= REACH]
    assert near["reports"].sum() > alone["reports"].sum() > 0
    assert (alone.geometry.y < CORNER[1]).any() and "kind" not in near


def test_a_street_with_nothing_near_gets_a_sum_of_0_and_no_mean(town):
    far = _reports().iloc[[0]].assign(reports=3).set_geometry(_streets().geometry.iloc[[0]].translate(0, -5_000).centroid.values)
    _path, _name, near = _handed(NEAR, town["blocks"][0], _stored(far), sum=["reports"], mean=["noise"])
    assert list(near["reports"]) == [0] * len(near) and near["noise"].isna().all()


def test_it_takes_the_nearest_points_and_measures_from_halfway_along(town):
    reports = _reports()
    _path, _name, near = _handed(NEAR, town["blocks"][0], town["reports"], take="nearest", amount=3, around="middle", min=["noise"])
    for shape, least in zip(near.geometry, near["noise"]):
        three = reports.distance(shape.interpolate(0.5, normalized=True)).nsmallest(3).index
        assert least == reports.loc[three, "noise"].min()


@pytest.mark.parametrize("drawn_beside", [False, True], ids=["straight", "through-a-map-editor-that-drew-beside-them"])
def test_it_takes_from_the_points_another_add_nearby_handed_on(town, drawn_beside):
    """Each hands on the table it added to as ``input_0``, which on the second
    circle of the next one is the number of the first."""
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.parsers import load_from_duckdb
    from utk_curio.sandbox.util.stored_inputs import read_stored

    path, name, corners = _handed(NEAR, _handed(CORNERS, town["blocks"][0])[0], town["reports"], amount=REACH, sum=["reports"])
    assert name == "input_0" and set(corners.geom_type) == {"Point"}
    if drawn_beside:
        note = {"op": "add", "layer": "notes", "id": "n1", "geometry": {"type": "Point", "coordinates": [3.0, 0.0]}}
        path = _stored(edit_features(read_stored(load_from_duckdb(path)), [note], new_layers=[{"name": "notes", "geometry": "Point"}]))
    _path, name, near = _handed(NEAR, town["blocks"][0], path, amount=REACH, max=["reports"])
    assert name == "input_0" and list(near["piece_id"]) == list(town["blocks"][2]["piece_id"])
    assert list(near["reports"]) == [corners[corners.distance(block) <= REACH]["reports"].max() for block in near.geometry]


# ---------------------------------------------------------------------------
# Street Corners
# ---------------------------------------------------------------------------


def test_each_corner_is_where_blocks_meet_with_the_mean_of_their_columns(town):
    _path, name, corners = _handed(CORNERS, town["near"][0], mean=["reports", "2020_*"])
    assert name == "corners"
    assert {_place(point): count for point, count in zip(corners.geometry, corners["pieces"])} == MEET
    assert corners["corner_id"].is_unique
    blocks = town["near"][2]
    for point, reports, january in zip(corners.geometry, corners["reports"], corners["2020_jan"]):
        meeting = blocks[blocks.distance(point) < 0.05]
        assert len(meeting) == MEET[_place(point)]
        assert (reports, january) == (pytest.approx(meeting["reports"].mean()), pytest.approx(meeting["2020_jan"].mean()))


def test_pieces_that_keep_off_their_corners_meet_at_none(town):
    short = _handed(CUT, town["streets"], middle=0.6)
    _path, _name, corners = _handed(CORNERS, short[0])
    assert set(corners["pieces"]) == {1} and len(corners) == 2 * len(short[2])


def test_what_lies_near_a_corner_itself_is_added_up_there(town):
    corners = _handed(CORNERS, town["blocks"][0])
    _path, _name, near = _handed(NEAR, corners[0], town["reports"], amount=REACH, sum=["reports"])
    assert {_place(point): count for point, count in zip(near.geometry, near["pieces"])} == MEET
    reports = _reports()
    # Not one of these points is so near to the end of the reach that a rounding decides.
    edge = [abs(reports.distance(point) - REACH).min() for point in near.geometry]
    assert min(edge) > 0.01, edge
    assert list(near["reports"]) == [found["reports"].sum() for found in _within(near, REACH)]


# ---------------------------------------------------------------------------
# What they refuse
# ---------------------------------------------------------------------------

#: What a node is given and set to, and what it says: each in the words the skill quotes.
REFUSED = [
    pytest.param(NEAR, ("blocks", "reports"), {}, "Name a column to take from the points", id="no-column-to-take"),
    pytest.param(NEAR, ("blocks", "reports"), {"sum": ["reports"], "mean": ["reports"]}, "is taken twice", id="a-column-taken-twice"),
    pytest.param(NEAR, ("blocks", "reports"), {"sum": ["thefts"]}, "No row of table", id="a-column-the-points-lack"),
    pytest.param(NEAR, ("blocks", "reports"), {"sum": ["1999_*"]}, "fits no column with numbers of", id="a-star-that-fits-none"),
    pytest.param(NEAR, ("blocks", "reports"), {"take": "nearest", "amount": 2.5, "sum": ["reports"]}, "a whole number above 0", id="half-a-point"),
    pytest.param(CUT, ("streets",), {"density": "width"}, "No row of table", id="a-column-the-streets-lack"),
    pytest.param(CUT, ("reports",), {}, "Streets are lines, and", id="points-for-streets"),
]


def _stops_with(template_id: str, *given: str, **values) -> str:
    """What the node says: the words its document is refused with before it runs, else those its run fails with."""
    from utk_curio.common.autk_data_compiler import AutkCompileError

    try:
        result = _ran(template_id, *given, **values)
    except AutkCompileError as refused:
        return str(refused)
    assert not result["output"]["path"], result["stdout"]
    return result["stderr"]


def test_a_new_add_nearby_asks_for_a_column_in_plain_words(town):
    said = _stops_with(NEAR, town["blocks"][0], town["reports"])
    assert said == "Name a column to take from the points: sum, mean, min and max are all empty."


@pytest.mark.parametrize(("template_id", "given", "values", "said"), REFUSED)
def test_what_it_cannot_do_it_says_in_the_words_the_skill_explains(town, template_id, given, values, said):
    held = {name: town[name] if isinstance(town[name], str) else town[name][0] for name in given}
    words = _stops_with(template_id, *(held[name] for name in given), **values)
    assert said in words, words
    stops = (PACKAGE / "skills" / "street-marks" / "SKILL.md").read_text(encoding="utf-8").split("\n### When one stops\n")[1]
    assert f"*{said}" in stops, f"the skill does not say what to do about: {said}"
