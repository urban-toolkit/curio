"""``curio.openstreetmap@1``: OpenStreetMap Buildings, run the way the canvas runs it.

Its node gives the buildings of an OpenStreetMap extract, each as its parts and
what they leave of its outline, under one id. Its code holds two settings and
one call of ``read_buildings``, from the package's module
``openstreetmap_buildings``.

Three things hold its rows to what they should be:

- **cases worked out by hand.** ``fixtures/openstreetmap/`` holds one drawing of
  seventeen plots as two small extracts, north and south of the equator, and
  the script that writes them. ``CASES`` says what each building comes out as.
- **a real extract.** Lower Manhattan's, which Curio ships, beside a trial of
  the same rule, written apart, and the few shapes where the two differ.
- **what comes before and after it.** It takes a file of a Data Catalog
  collection, a map draws each of its shapes, and a Map Editor edits a whole
  building or one piece.

The libraries are imported inside the tests, so a checkout without one fails
its tests alone.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import inspect
import json
import math
import re
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE_ID = "curio.openstreetmap"
PACKAGE = REPO / "packages" / f"{PACKAGE_ID}@1"
MODULE = "openstreetmap_buildings"
SKILL = PACKAGE / "skills" / "openstreetmap"
FIXTURES = Path(__file__).parent / "fixtures" / "openstreetmap"
#: The same plots at 40 N, 88 W and at 34 S, 151 E.
EXTRACTS = ("plots-north.osm.pbf", "plots-south.osm.pbf")
EXAMPLES = "docs/examples/data"
#: What a tag that holds a number becomes, wherever Curio loads OpenStreetMap.
NUMBERS = REPO / "utk_curio/frontend/urban-workflows/src/adapters/node/autkOsmNumbers.cases.json"
COLUMNS = ["building_id", "osm_type", "osm_id", "name", "height", "min_height", "height_from", "geometry"]

#: What the buildings of each plot come out as, by their ids: each piece's
#: base and top in meters, None for a top nobody knows, and its square meters.
#: ``make_extracts.py`` draws the plots.
CASES = {
    "a part over a neighbor's outline, listed with its own building": {
        "relation/191": {"way/102": (0, 90, 900), "way/103": (40, 80, 400)},
        "way/104": {"way/104": (0, 20, 1200)},
    },
    "an outline whose only parts are small roofs": {
        "way/201": {"way/201": (0, 150, 1600), "way/202": (150, 154, 100), "way/203": (149.2, 152, 100)},
    },
    "an outline described in part": {
        "way/301": {"way/301": (0, 40, 1200), "way/302": (0, 120, 800)},
    },
    "an outline as tall as one of its parts": {
        "way/401": {"way/401": (0, None, 800), "way/402": (0, 80, 800), "way/403": (0, 30, 400)},
    },
    "an outline 0.5 m lower than its part, the same height, and one 0.6 m lower, another": {
        "way/411": {"way/411": (0, None, 1200), "way/412": (0, 80.5, 800)},
        "way/421": {"way/421": (0, 80, 1200), "way/422": (0, 80.6, 800)},
    },
    "an outline with no height whose part has one": {
        "way/501": {"way/501": (0, None, 1200), "way/502": (0, 60, 800)},
    },
    "a part with no height, in an outline with one and in an outline with none": {
        "way/601": {"way/601": (0, 30, 900)},
        "way/611": {"way/611": (0, None, 900)},
    },
    "two buildings that touch": {
        "way/701": {"way/701": (0, 10, 400)},
        "way/702": {"way/702": (0, 12, 400)},
    },
    "a courtyard, with a part along one side": {
        "relation/890": {"relation/890": (0, 20, 800), "way/803": (0, 35, 400)},
    },
    "a part alone, with a height and with none": {
        "way/901": {"way/901": (0, 9, 225)},
        "way/911": {"way/911": (0, None, 225)},
    },
    "a rim 1.5 m wide left of an outline, which goes, and a strip 3 m wide, which stays": {
        "way/1001": {"way/1002": (0, 70, 1369)},
        "way/1011": {"way/1011": (0, 50, 120), "way/1012": (0, 70, 1480)},
    },
    "parts tagged as buildings: one that holds a part, one with no height, one with no outline beside it": {
        "relation/1191": {"way/1102": (0, 70, 900), "way/1103": (0, 25, 600), "way/1104": (0, 5, 100)},
        "relation/1192": {"way/1121": (0, 20, 1200), "way/1123": (0, 45, 400)},
        "relation/1193": {"way/1131": (0, 44, 1200), "way/1132": (44, 60, 600)},
    },
    "a part in a large outline, three quarters of it in a small one too": {
        "way/1201": {"way/1201": (0, 30, 1600), "way/1203": (0, 45, 800)},
        "way/1202": {"way/1202": (0, 8, 900)},
    },
    "a part in a small outline that lies in a large one": {
        "way/1301": {"way/1301": (0, 12, 2400)},
        "way/1302": {"way/1302": (0, 20, 200), "way/1303": (0, 28, 200)},
    },
    "underground, a pillar, and two tags that say no": {},
    "heights by levels, in feet, as two numbers, of 0 and as high as the base": {
        "way/1501": {"way/1501": (0, 17, 400)},
        "way/1502": {"way/1502": (0, 10.06, 400)},
        "way/1503": {"way/1503": (0, None, 400)},
        "way/1504": {"way/1504": (0, 6.8, 400)},
        "way/1505": {"way/1505": (3.4, 10.2, 400)},
        "way/1506": {"way/1506": (6, None, 400)},
    },
    "a relation of two outlines": {
        "relation/1691": {"way/1601": (0, 25, 400), "way/1602": (0, 28, 400)},
    },
    "a shop across two buildings, which lowers neither, and a part that reaches a little out of its outline": {
        "way/1701": {"way/1701": (0, 26, 800)},
        "way/1702": {"way/1702": (0, 33, 400)},
        "way/1703": {"way/1703": (0, 3.4, 1200)},
        "way/1711": {"way/1711": (0, 20, 200), "way/1712": (0, 28, 640)},
    },
}
#: The names of the plots' buildings, a relation's name, an address and a
#: relation's address among them. No other building has one.
NAMES = {
    "relation/191": "Tower", "way/104": "Neighbor", "relation/1191": "Block", "way/1501": "12 Long Street",
    "way/1503": "Two numbers", "relation/1691": "20 Long Street",
}
#: The pieces whose height is counted from levels.
FROM_LEVELS = {1501, 1504, 1505, 1703}


def _manifest() -> dict:
    return json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))


def _template() -> dict:
    (template,) = _manifest()["templates"]
    return template


def _source() -> str:
    return (PACKAGE / _template()["source"]).read_text(encoding="utf-8")


@pytest.fixture()
def package_modules(tmp_path):
    """While the test runs, the package's module imports by name, staged into
    a folder of the run's own as the sandbox stages it
    (``staging.stage_package_modules``). Yields what was staged."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path / "run-openstreetmap"
    run.mkdir()
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield staged


@pytest.fixture()
def read(package_modules):
    """The package's ``read_buildings``."""
    return importlib.import_module(MODULE).read_buildings


@pytest.fixture(params=EXTRACTS)
def plots(request, read):
    """The rows of the plots, once in each hemisphere."""
    return read(FIXTURES / request.param)


@pytest.fixture(scope="module")
def script():
    """``make_extracts.py``, which drew the plots."""
    spec = importlib.util.spec_from_file_location("_make_extracts", FIXTURES / "make_extracts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(code: str, value=None, **functions):
    """What a Python node whose code is *code* returns for *value* on its
    first circle, run as the sandbox runs it."""
    from utk_curio.sandbox.util.input_names import call_as_node

    return call_as_node(textwrap.indent(code, "    "), dict(functions), value, None if value is None else [0])


def node_code(code: str | None = None, **values) -> str:
    """The node's code, or *code* in its place, its references written as a run
    writes them: its widgets at *values*, as a person sets them, else at their
    defaults."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    widgets = _template()["widgets"]
    unknown = sorted(set(values) - {widget["name"] for widget in widgets})
    assert not unknown, f"the node has no widget {', '.join(unknown)}"
    at = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]
    resolved, problems = resolve_references(_source() if code is None else code, at, "python", inputs=[])
    assert problems == [], problems
    return resolved


def _pieces(rows) -> dict:
    """*rows* as ``CASES`` writes them, each area as it is."""
    ground = rows.to_crs(rows.estimate_utm_crs()).area
    held: dict = {}
    for row, area in zip(rows.itertuples(), ground):
        top = None if math.isnan(row.height) else row.height
        held.setdefault(row.building_id, {})[f"{row.osm_type}/{row.osm_id}"] = (row.min_height, top, area)
    return held


def _same(rows, others) -> None:
    from geopandas.testing import assert_geodataframe_equal

    assert_geodataframe_equal(rows.reset_index(drop=True), others.reset_index(drop=True))


# ---------------------------------------------------------------------------
# The package
# ---------------------------------------------------------------------------

def test_the_package_is_one_loading_node_and_the_module_its_code_calls():
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    manifest = load_package_manifest(PACKAGE)
    assert (manifest.package_id, manifest.major, manifest.name, manifest.publisher, manifest.license) == (
        PACKAGE_ID, 1, "OpenStreetMap", "Curio", "MIT",
    )
    assert manifest.read_only is True and manifest.kind == "node"
    assert [(t.template_id, t.label) for t in manifest.templates] == [
        ("openstreetmap-buildings", "OpenStreetMap Buildings"),
    ]
    assert module_names(PACKAGE, manifest) == frozenset({MODULE})
    assert "tools" not in _manifest()
    template = _template()
    assert (template["category"], template["inputPorts"]) == ("data", [])
    # Its settings are its whole content, so it opens on them and a plan starts it whole.
    assert template["starterIsContent"] is True and template["opensOnControls"] is True


def test_its_integrity_map_holds_each_file_as_it_is():
    recorded = json.loads((PACKAGE / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    files = {
        path.relative_to(PACKAGE).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in PACKAGE.rglob("*") if path.is_file() and path.name != "integrity.json"
    }
    assert recorded == files


def test_a_run_of_the_node_is_handed_the_module(tmp_curio):
    from utk_curio.backend.app.packages.application.python_modules import modules_for_node
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_directory("guest", PACKAGE)
    assert modules_for_node("guest", f"{PACKAGE_ID}/openstreetmap-buildings") == {
        "root": str(package_dir("guest", PACKAGE.name) / "sources"), "names": [MODULE],
    }


def test_the_nodes_code_is_its_two_settings_in_one_call(read):
    """Each setting is a widget of the function's own parameter, with a label
    short enough for its one line over the control."""
    widgets = {widget["name"]: widget for widget in _template()["widgets"]}
    assert re.findall(r"\[!! (\w+) !!\]", _source()) == list(widgets) == list(inspect.signature(read).parameters)
    docstring, imported, returned = ast.parse(f"def node():\n{textwrap.indent(node_code(), '    ')}").body[0].body
    assert isinstance(docstring.value, ast.Constant)
    assert ast.unparse(imported) == f"from {MODULE} import read_buildings"
    assert ast.unparse(returned) == "return read_buildings('', bounds=[])"
    assert max(len(widget["label"]) for widget in widgets.values()) <= 30


def test_the_module_offers_one_function_and_reads_nothing_of_curios(read):
    module = inspect.getmodule(read)
    assert module.__all__ == ["read_buildings"] and inspect.getdoc(read)
    assert [name for name, held in vars(module).items() if inspect.isfunction(held) and not name.startswith("_")] == (
        module.__all__)
    source = (PACKAGE / "sources" / f"{MODULE}.py").read_text(encoding="utf-8")
    assert "utk_curio" not in source and "curio_" not in source.replace("``curio_load_collection``", "")


# ---------------------------------------------------------------------------
# The rule, worked out by hand
# ---------------------------------------------------------------------------

def test_the_extracts_are_what_their_script_writes(script, tmp_path):
    from utk_curio.backend.tests._support.osm_pbf import read_pbf

    script.write(tmp_path)
    assert sorted(path.name for path in tmp_path.glob("*.pbf")) == sorted(EXTRACTS) == sorted(script.PLACES)
    for name in EXTRACTS:
        assert read_pbf(tmp_path / name) == read_pbf(FIXTURES / name), name


@pytest.mark.parametrize("case", list(CASES))
def test_a_building_comes_out_in_the_pieces_worked_out_by_hand(plots, case):
    expected = {
        building: {piece: (base, top, pytest.approx(area, abs=1)) for piece, (base, top, area) in pieces.items()}
        for building, pieces in CASES[case].items()
    }
    found = _pieces(plots)
    assert {building: found.get(building) for building in expected} == expected


def test_the_plots_hold_no_other_building(plots):
    assert set(plots["building_id"]) == {building for case in CASES.values() for building in case}


def test_the_rows_say_what_a_building_is_called_and_where_each_height_came_from(plots):
    named = plots.dropna(subset=["name"])
    assert dict(zip(named["building_id"], named["name"])) == NAMES
    # Each piece of a building has its building's name.
    assert set(named.index) == set(plots.index[plots["building_id"].isin(NAMES)])
    unknown = plots["height"].isna()
    assert plots["height_from"][unknown].isna().all()
    ways = plots["osm_id"].isin(FROM_LEVELS)
    assert set(plots["height_from"][ways]) == {"levels"} and set(plots["height_from"][~ways & ~unknown]) == {"mapped"}


#: Each outline that a part describes some of, with the parts that do.
CUT = {
    301: [302], 401: [402, 403], 411: [412], 421: [422], 501: [502], 1011: [1012], 1102: [1104], 1121: [1123],
    1201: [1203], 1302: [1303], 1711: [1712],
}


@pytest.mark.parametrize("extract", EXTRACTS)
def test_an_outline_keeps_its_own_ground_that_no_part_describes(read, extract):
    """Against the shapes as another reader of the extract gives them. A whole
    outline keeps every corner it had, and a cut one those that no part meets."""
    import geopandas as gpd
    from shapely.geometry import Point, Polygon

    from utk_curio.backend.tests._support.osm_pbf import read_pbf

    drawn = read_pbf(FIXTURES / extract)
    rows = read(FIXTURES / extract)
    meters = rows.estimate_utm_crs()
    pieces = rows[rows["osm_type"] == "way"].set_index("osm_id").geometry
    ways = gpd.GeoSeries(
        {way: Polygon([drawn.nodes[node][:2] for node in nodes]) for way, (nodes, _tags) in drawn.ways.items()},
        crs="EPSG:4326",
    )
    flat, flat_ways = pieces.to_crs(meters), ways.to_crs(meters)
    for way, piece in pieces.items():
        described = flat_ways[CUT.get(way, [])].union_all()
        assert flat[way].symmetric_difference(flat_ways[way].difference(described)).area < 1, way
        corners = {corner for corner, at in zip(ways[way].exterior.coords, flat_ways[way].exterior.coords)
                   if way not in CUT or Point(at).distance(described) > 0.1}
        assert corners and corners <= set(piece.exterior.coords), way


def test_a_courtyard_stays_open(plots):
    import shapely

    pieces = plots[plots["building_id"] == "relation/890"]
    whole = shapely.union_all(pieces.to_crs(plots.estimate_utm_crs()).geometry.buffer(0.02))
    (court,) = whole.interiors
    assert shapely.Polygon(court).area == pytest.approx(400, abs=2)


# ---------------------------------------------------------------------------
# What a tag says
# ---------------------------------------------------------------------------

def test_each_number_is_read_as_curios_other_loaders_of_openstreetmap_read_it(read):
    heights = inspect.getmodule(read)._heights
    lengths, counts = ("height", "building:height", "min_height"), ("levels", "building:levels", "min_level", "building:min_level")
    asked, wrong = set(), {}
    for case in json.loads(NUMBERS.read_text(encoding="utf-8"))["cases"]:
        key, value, becomes = case["key"], case["value"], case["becomes"]
        if key not in lengths + counts or not isinstance(value, str):  # a tag is text
            continue
        asked.add(key)
        meters = (becomes if key in lengths else round(becomes * 3.4, 2)) if becomes and becomes > 0 else 0
        if "min_" in key:
            expected = (math.nan, meters, "")
        else:
            expected = (meters, 0, "mapped" if key in lengths else "levels") if meters else (math.nan, 0, "")
        if heights({key: value}) != pytest.approx(expected, nan_ok=True):
            wrong[case["name"]] = heights({key: value})
    assert wrong == {} and asked == {*lengths, *counts}, (wrong, asked)


@pytest.mark.parametrize(("tags", "expected"), [
    ({"height": "12", "building:height": "13", "building:levels": "5"}, (12, 0, "mapped")),
    ({"height": "tall", "building:height": "9", "levels": "2"}, (9, 0, "mapped")),
    ({"height": "-3", "levels": "3", "building:levels": "5"}, (10.2, 0, "levels")),
    ({"height": "20", "min_height": "5 m", "min_level": "3"}, (20, 5, "mapped")),
    ({"height": "20", "min_level": "1", "building:min_level": "2"}, (20, 3.4, "mapped")),
    ({"height": "20", "building:min_level": "2"}, (20, 6.8, "mapped")),
])
def test_the_first_tag_that_holds_a_height_gives_it(read, tags, expected):
    assert inspect.getmodule(read)._heights(tags) == expected


# ---------------------------------------------------------------------------
# The node's settings, and what it says
# ---------------------------------------------------------------------------

def test_the_node_gives_what_its_function_gives_and_says_how_much(read, capsys):
    path = str(FIXTURES / EXTRACTS[0])
    out = _run(node_code(extract=path))
    assert capsys.readouterr().out == "Buildings: 35. Pieces: 54. Pieces with no height: 7.\n"
    assert list(out.columns) == COLUMNS and out.crs == "EPSG:4326"
    _same(out, read(path))


@pytest.mark.parametrize("extract", EXTRACTS)
def test_a_box_keeps_each_building_that_reaches_into_it_whole(read, extract):
    """A box of 2 m in the middle of the part that hangs over its neighbor
    reaches both buildings, and gives them as they are without it."""
    every = read(FIXTURES / extract)
    middle = every.geometry[every["osm_id"] == 103].iloc[0].centroid
    box = [middle.x - 1e-5, middle.y - 1e-5, middle.x + 1e-5, middle.y + 1e-5]
    out = _run(node_code(extract=str(FIXTURES / extract), bounds=box))
    assert set(out["building_id"]) == {"relation/191", "way/104"}
    _same(out, every[every["building_id"].isin(set(out["building_id"]))])


def test_buildings_with_no_part_at_all_come_as_they_are(read, script, tmp_path):
    script.write_extract(tmp_path / "two.osm.pbf", script.PLACES[EXTRACTS[0]], {k: script.WAYS[k] for k in (701, 702)}, {})
    assert _pieces(read(tmp_path / "two.osm.pbf")) == {
        "way/701": {"way/701": (0, 10, pytest.approx(400, abs=1))},
        "way/702": {"way/702": (0, 12, pytest.approx(400, abs=1))},
    }


def test_two_outlines_each_a_part_in_the_others_relation_both_stay(read, script, tmp_path):
    """Two relations that contradict each other: neither outline describes the
    other's ground, or both would go."""
    ground = script.WAYS[101][0]
    ways = {1: script.outline(ground, height="20"), 2: script.outline(ground, height="30")}
    relations = {
        91: ([(1, "outline"), (2, "part")], {"type": "building"}),
        92: ([(2, "outline"), (1, "part")], {"type": "building"}),
    }
    script.write_extract(tmp_path / "both.osm.pbf", script.PLACES[EXTRACTS[0]], ways, relations)
    assert _pieces(read(tmp_path / "both.osm.pbf")) == {
        "relation/91": {"way/1": (0, 20, pytest.approx(900, abs=1)), "way/2": (0, 30, pytest.approx(900, abs=1))},
    }


def test_a_shape_the_extract_does_not_hold_whole_is_named(read, script, tmp_path, capsys):
    """An extract cut out of a larger one can lack a way that its relation lists."""
    ways = {101: script.WAYS[101], 104: (script.WAYS[104][0], {})}
    relations = {190: ([(104, "outer"), (199, "inner")], {"type": "multipolygon", "building": "yes", "height": "9"})}
    script.write_extract(tmp_path / "cut.osm.pbf", script.PLACES[EXTRACTS[0]], ways, relations)
    assert read(tmp_path / "cut.osm.pbf")["building_id"].tolist() == ["way/101"]
    assert capsys.readouterr().out.splitlines()[0] == (
        "Left out, since their edges cross or are not all in the extract: relation/190.")


def test_a_file_of_a_collection_is_an_extract(read):
    """As ``curio_load_collection`` gives a storage source's file, by the call
    the README has in place of the node's own."""
    import pandas as pd

    (call,) = re.findall(r"^  (return read_buildings\(curio_load_collection.*)$", _readme(), re.MULTILINE)
    code = node_code(_source().rsplit("return ", 1)[0] + call)
    files = pd.DataFrame({"dataset_id": ["d"] * 2, "kind": ["file"] * 2, "path": [str(FIXTURES / e) for e in EXTRACTS]})
    _same(_run(code, curio_load_collection=lambda _id: files.iloc[:1]), read(FIXTURES / EXTRACTS[0]))
    with pytest.raises(ValueError, match="The collection gives 2 files, and an extract is one: keep its row alone"):
        _run(code, curio_load_collection=lambda _id: files)


def test_an_extract_curio_ships_is_read_by_its_path_from_any_folder(package_modules, tmp_path, monkeypatch):
    """A pip install runs nodes in a folder of the user's, with no ``docs/``."""
    from utk_curio.sandbox.util.user_code import compile_user_code

    monkeypatch.chdir(tmp_path)
    code = textwrap.indent(node_code(extract=f"{EXAMPLES}/west_loop.osm.pbf"), "    ")
    namespace: dict = {}
    exec(compile_user_code(code, str(tmp_path)), namespace)  # noqa: S102 - as the sandbox does
    assert len(namespace["userCode"]()) > 100


def test_it_stops_with_what_is_wrong_and_what_to_do(read, script, tmp_path):
    here = FIXTURES / EXTRACTS[0]
    script.write_extract(tmp_path / "field.osm.pbf", script.PLACES[EXTRACTS[0]], {1: (script.WAYS[101][0], {"landuse": "farm"})}, {})
    order = "bounds is four numbers in degrees: west, south, east and north, in that order"
    for error, says, extract, bounds in (
        (ValueError, "No extract is named. Write the path of an OpenStreetMap extract, an .osm.pbf file", "", None),
        (FileNotFoundError, "There is no extract at no/such.osm.pbf", "no/such.osm.pbf", None),
        (ValueError, "The extract holds no buildings", tmp_path / "field.osm.pbf", None),
        (ValueError, "No building of the extract reaches into the box that bounds gives", here, [10, 50, 11, 51]),
        (ValueError, order, here, [-88, 40, -87]),
        (ValueError, order, here, [-87, 40, -88, 41]),
        (ValueError, order, here, [40, -88, 41, -100]),
    ):
        with pytest.raises(error) as refused:
            read(extract, bounds)
        assert says in str(refused.value), refused.value


# ---------------------------------------------------------------------------
# A real extract
# ---------------------------------------------------------------------------

def test_lower_manhattan_comes_out_as_in_a_trial_of_the_rule(read):
    """On 2026-12-27 a trial of the rule, written apart, gave 20,606 buildings
    in 29,117 polygons of 1 square meter or more on this extract, whose data is
    of 2026-10-14: 2,704 of them above the ground, and 9,574,644 square meters
    in all.

    The node differs for two reasons. What a relation lists as a part is one
    here when it is tagged as a building too: three buildings have one id each,
    and ten in the trial, and two of their outlines go, since those parts lie
    on all of their ground. And an outline holds a part when nine tenths of it
    lie in it, where the trial asked for one point of it. Five outlines stay
    that the trial lost to a part that is not theirs, a church's tower among
    them, and one is a polygon less. Two others lose their last 14 and 22
    square meters. Three parts, such as a shop across three buildings, are
    buildings of their own."""
    rows = read(REPO / EXAMPLES / "lower_mnt.osm.pbf")
    assert (rows["building_id"].nunique(), len(rows)) == (20_607, 29_226)
    assert (rows["height_from"] == "levels").sum() == 261
    # Three more outlines were counted from levels, each as tall as a part of its own within half a meter.
    as_tall = rows[rows["osm_id"].isin([277955123, 278325855, 586442726])]
    assert len(as_tall) == 3 and as_tall["height"].isna().all()

    polygons = rows.to_crs("EPSG:32618").explode()
    polygons = polygons[polygons.area >= 1]
    gone, back = {1193775941, 512131350, 261243297, 628329219}, {264645750, 278033615, 278033622, 288306223, 586442726}
    ways = set(polygons.loc[polygons["osm_type"] == "way", "osm_id"])
    assert not gone & ways and back <= ways
    assert polygons["building_id"].nunique() == 20_606 - 7 + 3
    assert len(polygons) == 29_117 - len(gone) + len(back) - 1
    assert (polygons["min_height"] > 0).sum() == 2_704
    assert polygons.area.sum() == pytest.approx(9_565_088, abs=20)


# ---------------------------------------------------------------------------
# Before a map and a Map Editor
# ---------------------------------------------------------------------------

def _stored(value):
    """*value* as the next node reads it: stored as a run stores an output, and read back."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    return load_from_duckdb(save_to_duckdb(value, node_id="openstreetmap-buildings-test"))


def _readme() -> str:
    return (PACKAGE / "README.md").read_text(encoding="utf-8")


def test_a_map_draws_every_row_as_a_building(plots):
    """A map refuses a whole layer for one shape that crosses itself. A piece
    is told from every other by its element, which a Map Editor edits it by."""
    from shapely.geometry import mapping

    from utk_curio.sandbox.util.area_check import area_problem

    out = _stored(plots)
    assert out.__dict__["metadata"]["layerType"] == "buildings"
    assert out.is_valid.all() and set(out.geom_type) <= {"Polygon", "MultiPolygon"}
    assert {area_problem(mapping(shape), "EPSG:4326") for shape in out.geometry} == {None}
    assert not out.duplicated(["osm_type", "osm_id"]).any()
    assert out["min_height"].notna().all() and not (out["height"] <= out["min_height"]).any()


def test_a_map_editor_edits_a_whole_building_or_one_piece(plots):
    from utk_curio.sandbox.util.feature_edits import edit_features

    out = edit_features(_stored(plots), [
        {"op": "remove", "ids": ["way/104"]},
        {"op": "set", "ids": ["relation/191"], "column": "height", "value": 95},
        {"op": "set", "where": "building_id == 'way/301' and osm_id == 302", "column": "height", "value": 60},
    ], key="building_id")
    assert len(out) == len(plots) - 1 and "way/104" not in set(out["building_id"])
    assert out["height"][out["building_id"] == "relation/191"].tolist() == [95, 95]
    assert dict(zip(out["osm_id"], out["height"]))[301] == 40 and dict(zip(out["osm_id"], out["height"]))[302] == 60


def _blocks(text: str, language: str) -> list[str]:
    """The blocks of code in *language* that start a line of *text*."""
    return re.findall(rf"^```{language}\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)


def test_the_next_node_fills_the_missing_heights_in(plots):
    """The step the README and the skill both give."""
    (step,) = _blocks(_readme(), "python")
    assert _blocks(_skill(), "python") == [step]
    out = _run(step, _stored(plots))
    missing = plots["height"].isna()
    assert missing.sum() == 7 and out["height"].notna().all()
    assert (out["height_from"] == "estimated").tolist() == missing.tolist()
    assert (out["height"] - out["min_height"])[missing].tolist() == pytest.approx([plots["height"].median()] * 7)
    _same(out[~missing], plots[~missing])
    assert out.metadata == {"layerType": "buildings"}


# ---------------------------------------------------------------------------
# The skill
# ---------------------------------------------------------------------------

def _skill() -> str:
    return (SKILL / "SKILL.md").read_text(encoding="utf-8")


def _is_a_map_document(document: str) -> bool:
    """Whether Curio's own check of an Autark document takes *document*, its chips written in."""
    from utk_curio.backend.app.agents.domain import document_validation
    from utk_curio.backend.app.execution.code_references import resolve_references

    resolved, _problems = resolve_references(document, [], "json", grammar="autk-grammar")
    found = document_validation.validate("curio.builtin/autk-grammar", resolved, grammar_id="autk-grammar")
    return found == {"status": document_validation.STATUS_VALID}


def test_what_the_skill_and_its_evaluations_say_of_wall_street_is_so(package_modules, monkeypatch):
    """The skill is evaluated on the node as its package ships it, set to a
    box around Wall Street, and a map. On that box's rows, what its prompts and
    its queries take for true is, and the skill's own expressions and Map
    Editor edits give what it says they do."""
    from utk_curio.sandbox.util.feature_edits import edit_features

    spec = json.loads((SKILL / "evals" / "files" / "wall-street.json").read_text(encoding="utf-8"))
    nodes = {node["id"]: node for node in spec["dataflow"]["nodes"]}
    loader = nodes["buildings"]
    assert loader["type"] == f"{PACKAGE_ID}/openstreetmap-buildings" and loader["content"] == _source()
    widgets = loader["metadata"]["widgets"]
    assert [{key: held for key, held in widget.items() if key != "value"} for widget in widgets] == _template()["widgets"]
    (document,) = _blocks(_skill(), "json")
    assert _is_a_map_document(document) and _is_a_map_document(nodes["wall-street-map"]["content"])

    monkeypatch.chdir(REPO)
    rows = _run(node_code(**{widget["name"]: widget["value"] for widget in widgets}))
    assert len(rows) > 5 * rows["building_id"].nunique()
    hotel, tower = (rows[rows["name"] == name] for name in ("Hotel Indigo", "70 Pine Street"))
    assert hotel["height"].isna().tolist() == [True] and rows["height"].isna().sum() > 1
    assert len(tower) == 58 and tower["building_id"].nunique() == 1 and tower["height"].nunique() > 20

    count, tallest, ground = (_run(f"return {said}", rows) for said in re.findall(r"`(input_0[^`]+)`", _skill()))
    (pine,) = set(tower["building_id"])
    assert count == len(tallest) == len(ground) == rows["building_id"].nunique()
    assert tallest[pine] == tower["height"].max() == 290
    assert 0 < ground[pine] < tower.to_crs(rows.estimate_utm_crs()).area.sum() - 100

    remove, one = (json.loads(said) for said in re.findall(r'`(\{"op": .*?\})`', _skill()))
    edited = edit_features(rows, [remove, one], key="building_id")
    assert set(rows["building_id"]) - set(edited["building_id"]) == set(hotel["building_id"])
    kept = rows[rows["building_id"] != hotel["building_id"].iloc[0]].reset_index(drop=True)
    changed = kept["height"].fillna(0) != edited.reset_index(drop=True)["height"].fillna(0)
    assert kept.loc[changed, "building_id"].tolist() == [pine] and set(edited["height"][edited["osm_id"] == 286032709]) == {200}


def test_the_skill_names_the_widgets_the_extracts_and_the_stops_as_they_are():
    for widget in _template()["widgets"]:
        (row,) = [line for line in _skill().splitlines() if line.startswith(f"| `{widget['name']}` |")]
        assert row.split("|")[2].strip() == widget["type"], row
    assert set(re.findall(r"`(\w+\.osm\.pbf)`", _skill())) == {path.name for path in (REPO / EXAMPLES).glob("*.osm.pbf")}
    source = (PACKAGE / "sources" / f"{MODULE}.py").read_text(encoding="utf-8")
    said = re.findall(r"\*([^*]+)\*", _skill().split("### When it stops")[1])
    assert len(said) == 7 and [words for stop in said for words in stop.split("...") if words not in source] == []
