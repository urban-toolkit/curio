"""Where the lines a map draws do not join, and the edits that join them: the
read ``map.network``, through its route ``/network``, which ``network.check``,
``network.fix`` and ``view.select`` ask.

- **The geometry** (``util/network_check.py``) on small made networks in metres
  around a place in Chicago, turned so that no line runs along an axis: each
  kind of problem, none in a sound network, and the same ones in degrees, in
  two Mercator systems, in UTM and in a state plane.
- **The read** (``reads/networks.py``): the layers a map draws from its input by
  the names a tab gives them, the Map Editor's edits applied as its node
  applies them, the column that tells the lines apart, those that say which
  lines are on different levels, as a bridge over a street, and so neither meet
  nor are drawn twice, what the lines of a problem say in words, the pages of
  an answer and each refusal; the features a selection names, and the lines in
  problems of some kinds, by the values a selection goes by.
- **The fixes** (``util/network_fix.py``): the edits each writes, put into the
  node's code as its caller puts them, run by the node's own function and
  checked again; the reasons one does not fit, one between two levels among
  them, and what a call may not do.
- **Its bounds**: the largest network a check and 50 fixes take, with 400
  edits, in a process of its own.
- **Every place of some kinds**: what one call mends in rounds, the places it
  leaves and those it cannot mend, each counted once, where it stops, and 250
  fixes of the largest network in a process of its own.
"""
from __future__ import annotations

import contextlib
import json
import math

import pytest

from .conftest import _raster

X0, Y0, TURN = 447_000.0, 4_636_000.0, math.radians(20)
UTM = "EPSG:32616"
SYSTEMS = ["EPSG:4326", "EPSG:3395", "EPSG:3857", UTM, "EPSG:26971"]


def _at(x, y):
    """The place *x* metres along and *y* metres across the made streets."""
    return (X0 + x * math.cos(TURN) - y * math.sin(TURN), Y0 + x * math.sin(TURN) + y * math.cos(TURN))


def _line(*points):
    from shapely.geometry import LineString

    return LineString([_at(*point) for point in points])


def _pieces(*lines):
    from shapely.geometry import MultiLineString

    return MultiLineString([[_at(*point) for point in line] for line in lines])


def _lonlat(x, y):
    import geopandas as gpd
    from shapely.geometry import Point

    place = gpd.GeoSeries([Point(_at(x, y))], crs=UTM).to_crs("EPSG:4326").iloc[0]
    return [place.x, place.y]


# ── the geometry ─────────────────────────────────────────────────────────────

def _found(lines, crs=UTM, tolerance=3):
    """What a check of *lines*, moved to *crs*, finds."""
    import geopandas as gpd

    from utk_curio.sandbox.util import network_check

    shapes = gpd.GeoSeries(lines, crs=UTM).to_crs(crs)
    return network_check.problems(network_check.Network(shapes.to_numpy(), shapes.crs), tolerance)


def _told(found):
    """Each problem's kind, its line, and the lines it names beside it."""
    return [(p["kind"], p["line"], p["lines"] if p["kind"] in ("touch", "part") else p["to"]) for p in found["problems"]]


def _sound():
    """A block of streets whose lines share a corner wherever they meet."""
    return [
        _line((0, 0), (100, 0)), _line((100, 0), (200, 0)), _line((100, 0), (100, 50), (100, 100)),
        _line((100, 100), (0, 100), (0, 0)), _line((100, 100), (200, 100)), _line((200, 100), (200, 50), (200, 0)),
        _line((100, 50), (150, 50), (200, 50)),
    ]


def _unsound():
    """A network with each kind of problem."""
    return [
        _line((0, 0), (100, 0), (300, 0)),        # 0: a street
        _line((100, 0), (100, 98.2)),             # 1: ends 1.8 m short of 2
        _line((0, 100), (200, 100), (300, 100)),  # 2: a second street
        _line((50, 0), (50, 60)),                 # 3: ends on 0, which has no corner there
        _line((150, 0), (150, 60)),               # 4: ends on 0 too, told once
        _line((220, -40), (240, 140)),            # 5: crosses 0 and 2 with no corner
        _line((10, 100.6), (90, 100.6)),          # 6: 2 again, 0.6 m beside it
        _line((400, 300), (440, 300)),            # 7: a part of its own, with 8
        _line((440, 300), (440, 330)),            # 8
        _line((300, 0), (300, 100)),              # 9: joins 0 and 2 at their corners
        _line((0, 0), (0, 40)),                   # 10: 2 m from 11, whose end faces it
        _line((0, 42), (0, 100)),                 # 11
    ]


@pytest.mark.parametrize("crs", SYSTEMS)
def test_a_sound_network_has_no_problem(crs):
    assert _found(_sound(), crs) == {"problems": [], "openEnds": 0, "lines": 0}


@pytest.mark.parametrize("crs", SYSTEMS)
def test_each_line_is_told_the_group_it_is_in(crs):
    """By the group's first line. A sound network is one group, and a line
    far from it another."""
    import geopandas as gpd

    from utk_curio.sandbox.util import network_check

    shapes = gpd.GeoSeries([*_sound(), _line((0, 500), (40, 500))], crs=UTM).to_crs(crs)
    network = network_check.Network(shapes.to_numpy(), shapes.crs)
    found, groups = network_check.problems_and_groups(network, 3)

    assert groups == [0] * 7 + [7]
    assert found == network_check.problems(network, 3)
    assert [(problem["kind"], problem["line"]) for problem in found["problems"]] == [("part", 7)]


@pytest.mark.parametrize("crs", SYSTEMS)
def test_each_kind_of_problem_is_found_the_same_in_each_coordinate_system(crs):
    """Lengths are metres of the area's UTM zone whatever the layer's system,
    a degree being no length and Mercator's metres a third too long in
    Chicago, and a place is told in longitude and latitude."""
    found = _found(_unsound(), crs)

    assert _told(found) == [
        ("end", 1, 2), ("end", 10, 11), ("crossing", 0, 5), ("crossing", 2, 5), ("touch", 0, [3, 4]),
        ("duplicate", 6, 2), ("part", 7, [7, 8]),
    ]
    end, facing, _crossing, _other, touch, duplicate, part = found["problems"]
    assert [round(p["metres"], 2) for p in (end, facing, duplicate)] == [1.8, 2.0, 0.6]
    assert (round(part["length"]), part["to"], round(part["gap"], 1), part["atEdge"]) == (70, 2, 223.6, True)
    assert end["at"] == pytest.approx(_lonlat(100, 98.2), abs=1e-6)
    assert touch["at"] == pytest.approx(_lonlat(50, 0), abs=1e-6)
    # Eleven lines are in a problem, 9 in none; five ends are near no line.
    assert (found["lines"], found["openEnds"]) == (11, 5)


@pytest.mark.parametrize("lines, told, open_ends", [
    pytest.param(
        [[(0, 0), (50, 0)], [(50.03, 0), (90, 0)], [(50, 0.03), (50, 60)], [(50.02, 0.01), (50, -60)]],
        [("touch", 0, [1, 2, 3])], 0, id="ends-3-cm-apart-are-told-once"),
    pytest.param(
        [[(0, 0), (50, 0)], [(50, 0), (50.03, 0), (90, 0)], [(50.03, 0), (50, 60)]],
        [("touch", 0, [2])], 0, id="a-corner-beside-an-end-joins-two-of-three"),
    pytest.param(
        [[(0, 0), (50, 0), (50, 50), (0, 50), (0, 0)], [(0, 0), (-40, 0), (-40, -40), (-20, -40), (-20, 0), (-40, 0)]],
        [], 0, id="a-closed-line-and-one-that-ends-on-itself"),
    pytest.param(
        [[(0, 0), (30, 0), (60, 0), (90, 40)], [(0, 30), (30, 0), (60, 0), (90, -40)]],
        [], 1, id="a-stretch-two-lines-share-with-its-corners"),
    pytest.param(
        [[(0, 0), (90, 0), (120, 60)], [(0, 30), (30, 0), (60, 0), (90, -40)]],
        [("crossing", 0, 1)], 1, id="a-stretch-two-lines-share-with-no-corner-of-both"),
    pytest.param(
        [[(0, 0), (50, 0)], [(50, 0), (90, 0)], [(50, 0), (50.5, 0.4)]],
        [], 1, id="a-stub-is-no-duplicate-of-the-line-it-leaves"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 0), (50, 2.5)]],
        [], 1, id="a-short-spur-is-not-short-of-the-line-it-leaves"),
    pytest.param(
        [[(0, 0), (90, 0)], [(50, 60), (50, -2)]],
        [("crossing", 0, 1)], 1, id="a-line-2-m-past-another-crosses-it-once"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 0), (50, 2.5)], [(0, 4), (90, 4)], [(0, 0), (0, 4)]],
        [("end", 1, 2)], 0, id="a-spur-short-of-another-line"),
    pytest.param(
        [[(0, 0), (50, 0), (52.2, 0)], [(50, 0), (50, 0.5)], [(50, 0.5), (90, 0.5)]],
        [], 1, id="a-tip-past-the-connection-to-the-line-beside-it"),
    pytest.param(
        [[(0, 0), (50, 0), (52, 0)], [(50, 0), (50, 0.5)], [(50.02, 0.52), (50, 1)], [(50, 1), (90, 1)]],
        [("touch", 1, [2])], 1, id="a-tip-past-a-connection-of-two-lines-3-cm-apart"),
    pytest.param(
        [[(0, 0), (50, 0), (52.2, 0)], [(50, 0), (50, 0.5)], [(50, 0.5), (90, 0.5)], [(30, 0.4), (52.2, 0)]],
        [("duplicate", 3, 0)], 0, id="a-tip-that-ends-on-its-lines-double"),
    pytest.param(
        [[(0, 0), (50, 0), (51, 0.3)], [(52, 0.3), (53, 0), (90, 0)], [(50, 0), (53, 0)]],
        [], 2, id="two-tips-a-metre-apart-with-a-connection-between-their-lines"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 0), (53.8, 2.4)]],
        [], 1, id="a-stub-of-4.5-m-at-a-sharp-angle"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 0), (53.8, 1.2), (57.6, 2.4)], [(53.8, 1.2), (53.8, 3.2)]],
        [("end", 1, 0)], 1, id="a-stub-of-8-m-short-of-the-line-it-leaves"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 0), (20, 40), (80, 40), (53.5, 2)]],
        [("end", 1, 0)], 0, id="a-line-round-a-block-short-of-the-street-it-starts-on"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0), (90, 5.5), (0, 5.5)], [(50, 0), (50, 4)]],
        [("end", 1, 0)], 0, id="a-stub-short-of-the-second-pass-of-the-line-it-leaves"),
    pytest.param(
        [[(0, 0), (50, 0)], [(0, 0.5), (49, 0.5)], [(0, -0.5), (48, -0.5)], [(50, 0), (50, 40)]],
        [("duplicate", 1, 0), ("duplicate", 2, 0)], 0, id="of-three-alike-the-longest-stays"),
    pytest.param(
        [[(0, 0), (90, 0)], [(20, 0.5), (48, 0.5), (50, -0.5)], [(0, -40), (0, 0), (0, 40)]],
        [("duplicate", 1, 0)], 1, id="a-double-that-crosses-its-line-near-its-end"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 60), (50, 1.8), (50, 1.8)]],
        [("end", 1, 0)], 0, id="an-end-written-twice-stops-short"),
    pytest.param(
        [[(0, 0), (90, 0)], [(50, 60), (50, 0), (50, 0)]],
        [("touch", 0, [1])], 0, id="an-end-written-twice-lies-on-another"),
])
def test_lines_that_meet_in_an_odd_way(lines, told, open_ends):
    """What is one place on the ground is one problem, and an end is not short
    of a line it is joined to within 6 m of it: the line it comes from, one it
    goes past, or one beside it that a connection near by leads to. An open
    end at the edge of these small areas is not counted."""
    found = _found([_line(*points) for points in lines])

    assert _told(found) == told
    assert found["openEnds"] == open_ends


def test_a_line_of_several_pieces_has_the_ends_of_each():
    """The gap inside it joins to nothing, so its two inner ends are open. Two
    pieces that share a corner are joined there, written twice or once."""
    around = [_line((50, 0), (50, 80)), _line((0, 0), (0, 80), (50, 80))]
    found = _found([_pieces([(0, 0), (20, 0)], [(40, 30), (50, 0)]), *around])

    assert found["problems"] == []
    assert found["openEnds"] == 2
    for corners in ([(0, 0), (20, 0)], [(0, 0), (20, 0), (20, 0)]):
        assert _found([_pieces(corners, [(20, 0), (50, 0)]), *around]) == {"problems": [], "openEnds": 0, "lines": 0}


def test_the_tolerance_says_how_near_an_end_and_a_double_are():
    """An end 1.8 m short is none at 1.5 m, and a double 0.6 m away is one
    only while half the tolerance reaches it."""
    lines = _unsound()

    assert ("end", 1, 2) not in _told(_found(lines, tolerance=1.5))
    assert ("duplicate", 6, 2) in _told(_found(lines, tolerance=1.5))
    assert ("duplicate", 6, 2) not in _told(_found(lines, tolerance=1))
    assert ("end", 1, 2) in _told(_found(lines, tolerance=10))


def test_the_tolerance_says_how_near_its_end_a_line_is_joined():
    """At 1 m, a check looks 2 m around the end: a line joined to the one
    beside it 2.2 m back is short of it there, and is not at 3 m."""
    lines = [_line((0, 0), (50, 0), (52.2, 0)), _line((50, 0), (50, 0.5)), _line((50, 0.5), (90, 0.5))]

    assert _told(_found(lines, tolerance=1)) == [("end", 0, 2)]
    assert _told(_found(lines)) == []


def test_a_part_and_an_end_at_the_edge_of_the_area_are_told_from_those_inside():
    """An area cut out of a city cuts its lines: a part there says it is at
    the edge, and its ends are not counted as open."""
    around = _line((0, 0), (400, 0), (400, 400), (0, 400), (0, 0))
    inside = _line((150, 200), (250, 200))
    found = _found([around, inside])

    assert [(p["line"], p["atEdge"], round(p["gap"])) for p in found["problems"]] == [(1, False, 150)]
    assert found["openEnds"] == 2
    outside = _found([_line((0, 0), (400, 0)), _line((0, 300), (300, 300)), _line((0, 0), (0, 200))])
    assert [(p["line"], p["atEdge"]) for p in outside["problems"]] == [(1, True)]


def test_coordinates_that_are_no_place_in_their_system_are_refused():
    """Metres read as degrees lie outside every zone, and degrees read as
    metres all within a metre of each other."""
    import geopandas as gpd

    from utk_curio.sandbox.util import network_check

    metres = gpd.GeoSeries(_sound(), crs=UTM)
    degrees = metres.to_crs("EPSG:4326")
    for shapes, crs in ((metres, "EPSG:4326"), (degrees, UTM)):
        with pytest.raises(network_check.Misplaced):
            network_check.problems(network_check.Network(shapes.to_numpy(), crs), 3)


def test_a_tangle_of_lines_is_refused_before_it_is_compared():
    """1,001 lines through one place are more pairs than a check compares."""
    from utk_curio.sandbox.util import network_check

    turns = [math.pi * k / 1001 for k in range(1001)]
    star = [_line((-9 * math.cos(turn), -9 * math.sin(turn)), (9 * math.cos(turn), 9 * math.sin(turn))) for turn in turns]

    with pytest.raises(network_check.TooDense):
        _found(star)


def test_one_way_recorded_too_often_is_refused_before_it_is_measured(monkeypatch):
    """Lines that run together are measured all along, pair by pair. Twenty
    recordings of a walk of 1 km are nineteen doubles of the first; sixty, of
    a thousand corners each, are refused with no pair measured."""
    from utk_curio.sandbox.util import network_check

    def recordings(count, corners):
        return [_line(*((k * 1000 / (corners - 1), n * 0.01) for k in range(corners))) for n in range(count)]

    assert _told(_found(recordings(20, 18))) == [("duplicate", n, 0) for n in range(1, 20)]
    monkeypatch.setattr(network_check, "_runs_beside", lambda *_given: pytest.fail("a pair was measured"))
    with pytest.raises(network_check.TooDense):
        _found(recordings(60, 1000))


# ── the read ─────────────────────────────────────────────────────────────────

def _streets():
    """Two streets and what joins them, but for the second line, which ends
    1.8 m short of the third."""
    return [
        _line((0, 0), (100, 0), (200, 0)), _line((100, 0), (100, 98.2)), _line((0, 100), (200, 100)),
        _line((200, 0), (200, 100)),
    ]


def _table(lines=None, crs="EPSG:4326", ids=None, **columns):
    """*lines* as a table in *crs*, each with an id, a note and its *columns*."""
    import geopandas as gpd

    lines = _streets() if lines is None else lines
    ids = [f"s{k}" for k in range(len(lines))] if ids is None else ids
    frame = gpd.GeoDataFrame({"segment_id": ids, "note": ["private"] * len(lines), **columns}, geometry=lines, crs=UTM)
    return frame.to_crs(crs)


def _features(table):
    """*table* as the GeoJSON a node hands on, which names no system."""
    data = json.loads(table.to_json())
    data.pop("crs", None)
    return data


def _shape(line, crs="EPSG:4326"):
    import geopandas as gpd
    from shapely.geometry import mapping

    return json.loads(json.dumps(mapping(gpd.GeoSeries([line], crs=UTM).to_crs(crs).iloc[0])))


CHIP = {"table": "input_0", "oneTable": "input_0", "selects": "segment_id", "title": "Sidewalks"}


def _editor(*edits, circles=1, **settings):
    """A Map Editor whose code holds *edits*, keyed by the lines' ids."""
    return {"settings": {"key": "segment_id", "edits": list(edits), **settings}, "circles": circles}


def _ask(
    folder, value, network, *, slots=(0,), one_table=(True,), layers=(CHIP,), editor=None, place=0, several=False, among=1,
):
    """What the read answers of a node's input *value*."""
    from utk_curio.sandbox.reads import networks

    return networks.answered(value, {
        "slots": list(slots), "dataType": "outputs" if len(slots) > 1 else "", "oneTable": list(one_table),
        "editor": editor, "place": place, "several": several, "among": among,
        "layers": None if layers is None else list(layers), **network,
    }, str(folder))


def _checked(folder, value, *, ask=None, **how):
    return _ask(folder, value, {"check": ask or {}}, **how)


def _refused(folder, value, network, **how):
    """``(status, code, meta)`` of the read's refusal."""
    from utk_curio.sandbox.reads import ReadRefused

    with pytest.raises(ReadRefused) as refused:
        _ask(folder, value, network, **how)
    return refused.value.status, refused.value.code, refused.value.meta


def test_a_check_answers_ids_numbers_kinds_places_and_notes_alone(tmp_path):
    """Of the lines in a problem, beside their ids, it tells what says
    something in words, their notes here, and no other column of the data."""
    answer = _checked(tmp_path, _table(owner=["parks"] * 4))

    assert answer == {
        "layer": "input_0", "key": "segment_id", "selects": "segment_id", "edits": 0, "editsUnmatched": 0,
        "tolerance": 3, "lines": 4, "linesInProblems": 2, "sharedIds": 0,
        "counts": {"end": 1, "crossing": 0, "touch": 0, "duplicate": 0, "part": 0}, "openEnds": 0,
        "endsOnLines": 0, "partsAtEdge": 0, "next": None,
        "problems": [{
            "n": 1, "kind": "end", "line": "s1", "to": "s2", "metres": 1.8,
            "at": pytest.approx(_lonlat(100, 98.2), abs=1e-6),
            "notes": {"s1": {"note": "private"}, "s2": {"note": "private"}},
        }],
        "card": {"beside": 1.5, "parts": []},
    }
    each_kind = json.dumps(_checked(tmp_path, _table(_unsound(), owner=["parks"] * 12)))
    assert "parks" not in each_kind and "owner" not in each_kind and "owner" not in json.dumps(answer)


def test_each_kind_names_its_lines_by_their_ids(tmp_path):
    """And tells the note of each."""
    answer = _checked(tmp_path, _table(_unsound(), note=[f"line {k}" for k in range(12)]))

    def notes(*lines):
        return {"notes": {f"s{k}": {"note": f"line {k}"} for k in lines}}

    told = [{k: v for k, v in problem.items() if k not in ("n", "at")} for problem in answer["problems"]]
    assert [problem["n"] for problem in answer["problems"]] == list(range(1, 8))
    assert told == [
        {"kind": "end", "line": "s1", "to": "s2", "metres": 1.8, **notes(1, 2)},
        {"kind": "end", "line": "s10", "to": "s11", "metres": 2.0, **notes(10, 11)},
        {"kind": "crossing", "line": "s0", "to": "s5", **notes(0, 5)},
        {"kind": "crossing", "line": "s2", "to": "s5", **notes(2, 5)},
        {"kind": "touch", "line": "s0", "lines": ["s3", "s4"], "count": 2, **notes(0, 3, 4)},
        {"kind": "duplicate", "line": "s6", "to": "s2", "metres": 0.6, **notes(2, 6)},
        {"kind": "part", "line": "s7", "lines": ["s7", "s8"], "count": 2, "length": 70, "to": "s2", "metres": 223.6,
         "atEdge": True, **notes(2, 7, 8)},
    ]
    assert answer["counts"] == {"end": 2, "crossing": 2, "touch": 1, "duplicate": 1, "part": 1}
    assert (answer["linesInProblems"], answer["openEnds"], answer["endsOnLines"], answer["partsAtEdge"]) == (11, 5, 2, 1)
    assert answer["card"] == {"beside": 1.5, "parts": [2]}
    assert _checked(tmp_path, _table(), ask={"tolerance": 1})["card"]["beside"] == 0.5


@pytest.mark.parametrize("said, told", [
    pytest.param({"note": "wall"}, {"note": "wall"}, id="a-note-of-one-word"),
    pytest.param({"Notes": "gate", "COMMENT": "kerb", "comments": "steps"}, None, id="notes-and-comments"),
    pytest.param({"Description": "ramp", "remark": "door", "Remarks": "wall"}, None, id="a-description-and-remarks"),
    pytest.param({"FIXME": "joined?"}, None, id="a-fixme"),
    pytest.param({"surface": "packed earth", "owner": "parks", "seen": "from\na train", "side": "left\u00a0bank"},
                 {"surface": "packed earth", "seen": "from\na train", "side": "left\u00a0bank"}, id="texts-with-white-space"),
    pytest.param({"note": 7, "comment": True, "remark": "  a wall\n", "fixme": "", "surface": " \t"}, {"remark": "a wall"},
                 id="no-number-and-no-blank"),
    pytest.param({"street": "Elm Street", "side": "left side", "use": "on foot", "Comment": "a wall"},
                 {"Comment": "a wall", "street": "Elm Street", "side": "left side"}, id="three-and-notes-first"),
    pytest.param({"note": "x" * 120, "remark": "y" * 121, "fixme": "steps down " * 20},
                 {"note": "x" * 120, "fixme": "steps down " * 10 + "steps …"}, id="120-characters-cut-at-white-space"),
])
def test_a_line_says_in_its_notes_what_its_texts_say_in_words(tmp_path, said, told):
    """Any text of a column named as one of notes, in any case, and a text that
    holds white space of any other but the lines' key, whose ids hold some
    here. With *told* None, all that is *said* is told. The line it ends short
    of says nothing, and has no notes."""
    columns = {name: [None, value, None, None] for name, value in said.items()}
    [problem] = _checked(tmp_path, _table(ids=[f"line {k}" for k in range(4)], **{"note": [None] * 4, **columns}))["problems"]

    assert (problem["line"], problem["to"]) == ("line 1", "line 2")
    assert problem.get("notes") == {"line 1": said if told is None else told}


def test_a_note_that_holds_half_an_emoji_does_not_fail_the_check(tmp_path):
    """JavaScript that shortens a text can cut an emoji in two, and the answer
    is written as UTF-8, which holds no half. The other lines hold no text in
    that column, as ``said.length > 0 && said[0].slice(0, 25)`` leaves
    them."""
    walks = _features(_table(note=[False] * 4))
    walks["features"][1]["properties"]["note"] = "a wall \ud83d"
    records = [{"name": "walks", "type": "polylines", "geojson": walks}]

    answer = _checked(tmp_path, records, one_table=(False,), layers=[{"table": "walks", "selects": "segment_id"}])

    assert json.dumps(answer, ensure_ascii=False).encode("utf-8")
    [problem] = answer["problems"]
    assert problem.get("notes") == {"s1": {"note": "a wall \ufffd"}}


def test_a_problem_of_many_lines_tells_the_notes_of_the_first_five_of_them(tmp_path):
    """And those of its own two: here nine lines end on a street, and the last
    of a part of seven lines is nearest one of the nine. The table's first row
    has no shape, so it is no line, and its note is told of none."""
    ends = [_line((130, 0), (130, 100)), *(_line((k * 50, 0), (k * 50, 60)) for k in range(3, 11))]
    part = [_line((k * 20, 300), ((k + 1) * 20, 300)) for k in range(7)]
    lines = [_line((0, 0), (600, 0)), *ends, *part]
    table = _table([None, *lines], ids=["none", *(f"s{k}" for k in range(17))], note=["no line", *(f"line {k}" for k in range(17))])

    touch, cut_off = _checked(tmp_path, table)["problems"]

    assert (touch["kind"], touch["line"], touch["count"]) == ("touch", "s0", 9)
    assert touch.get("notes") == {f"s{k}": {"note": f"line {k}"} for k in range(6)}
    assert (cut_off["kind"], cut_off["line"], cut_off["to"], cut_off["count"]) == ("part", "s16", "s1", 7)
    assert cut_off.get("notes") == {f"s{k}": {"note": f"line {k}"} for k in (1, 10, 11, 12, 13, 14, 16)}


def test_the_notes_are_those_of_the_lines_with_the_edits_the_map_editor_holds_now(tmp_path):
    """A note an edit wrote, and that of a line one drew."""
    drawn = {"op": "add", "id": "new-1", "geometry": _shape(_line((150, 0), (150, 98))), "crs": "EPSG:4326"}
    editor = _editor({"op": "set", "ids": ["s1"], "column": "note", "value": "a wall"}, {**drawn, "values": {"note": "by hand"}})

    told = [problem.get("notes") for problem in _checked(tmp_path, _table(), editor=editor, ask={"kind": "end"})["problems"]]

    assert told == [{line: {"note": note}, "s2": {"note": "private"}} for line, note in (("s1", "a wall"), ("new-1", "by hand"))]


def test_two_lines_that_share_an_id_tell_what_each_of_them_says(tmp_path):
    """The first of them its own word where both say something."""
    street = [_line((-10, 52), (10, 52)), *(_line((k * 10, 52), ((k + 1) * 10, 52)) for k in range(1, 39))]
    lines, others = [_line((0, 0), (0, 50)), *street], [None] * 38
    table = _table(lines, ids=["twice", "twice", *(f"s{k}" for k in range(38))],
                   note=["a wall", "a kerb", *others], remark=[None, "a ramp", *others])

    [problem] = _checked(tmp_path, table)["problems"]

    assert (problem["line"], problem["to"]) == ("twice", "twice")
    assert problem.get("notes") == {"twice": {"note": "a wall", "remark": "a ramp"}}


@pytest.mark.parametrize("lines, touches, ends", [
    pytest.param([[(0, 0), (300, 0)], [(50, 0), (50, 60)], [(150, 0), (150, 60)]], 1, 2, id="two-lines-end-on-one"),
    pytest.param([[(0, 0), (300, 0)], [(50, 0), (50, 60), (150, 60), (150, 0)]], 1, 2, id="both-ends-of-a-line-on-one"),
    pytest.param([[(0, 0), (300, 0)], [(0, 100), (300, 100)], [(150, 0), (150, 100)]], 2, 2, id="a-line-from-one-to-another"),
    pytest.param([[(0, 0), (300, 0)], [(100, -50), (200, 50)], [(150, 0), (150, 60)]], 2, 1, id="an-end-where-two-lines-cross"),
    pytest.param([[(0, 0), (150, 0), (300, 0)], [(150, 0), (150, 60)]], 0, 0, id="an-end-on-a-corner"),
])
def test_the_ends_that_lie_on_lines_with_no_corner_there_are_counted_once_each(tmp_path, lines, touches, ends):
    """A line that others end on is one problem however many ends lie on it,
    and an answer lists some problems of many, so the ends have a number of
    their own, whichever kind is asked."""
    answer = _checked(tmp_path, _table([_line(*points) for points in lines]))

    assert (answer["counts"]["touch"], answer["endsOnLines"]) == (touches, ends)
    assert _checked(tmp_path, _table([_line(*points) for points in lines]), ask={"kind": "part"})["endsOnLines"] == ends


@pytest.mark.parametrize("ask, listed", [({}, 4), ({"kind": "end"}, 0), ({"from": 3}, 2)], ids=["all", "one-kind", "from-3"])
def test_the_parts_at_the_edge_of_the_data_are_counted_whatever_an_answer_lists(tmp_path, ask, listed):
    """An answer lists the longest parts first and some of many, so how many of
    them all reach the edge has a number of its own: here the second longest
    and the shortest of four do."""
    streets = [[(0, 0), (400, 0)], [(0, 0), (0, 400)], [(400, 0), (400, 350)]]
    parts = [[(150, 150), (290, 150)], [(300, 400), (400, 400)], [(200, 60), (240, 60)], [(410, 0), (440, 0)]]
    answer = _checked(tmp_path, _table([_line(*points) for points in [*streets, *parts]]), ask=ask)

    assert (answer["counts"]["part"], answer["partsAtEdge"], len(answer["problems"])) == (4, 2, listed)


#: A street, and a line that passes over it or under it halfway along.
ALONG, PAST = [(0, 0), (100, 0)], [(50, -40), (50, 40)]


def _counted(answer):
    """How many problems of each kind a check finds, of those there are any,
    and what the levels of its lines set aside, None for nothing: how many
    crossings, ends and lines beside each other, by which tags."""
    aside = answer.get("aside")
    return {kind: count for kind, count in answer["counts"].items() if count}, aside and (
        aside["crossings"], aside["ends"], aside["beside"], aside["tags"])


@pytest.mark.parametrize("columns, tags", [
    pytest.param({"bridge": [None, "yes"]}, ["bridge"], id="a-bridge-over-a-street"),
    pytest.param({"tunnel": [None, "yes"]}, ["tunnel"], id="a-tunnel-under-one"),
    pytest.param({"osm_id": [1, 2], "level": ["0", "1"]}, ["level"], id="corridors-on-two-floors"),
    pytest.param({"osm_id": [1, 2], "layer": [None, -1]}, ["layer"], id="a-layer-below-the-ground"),
    pytest.param({"bridge": [None, 1.0]}, ["bridge"], id="a-column-of-1-with-gaps"),
    pytest.param({"bridge": ["F", "T"], "tunnel": ["F", "F"]}, ["bridge"], id="the-T-and-F-of-a-shapefile"),
    pytest.param({"bridge": [None, "yes"], "tunnel": ["no", "building_passage"]}, ["bridge"], id="a-tunnel-that-neither-is"),
    pytest.param({"osm_id": [1, 2], "other_tags": [None, '"bridge"=>"yes","layer"=>"1"']}, ["layer", "bridge"],
                 id="the-other_tags-of-an-upload"),
    pytest.param({"osm_id": [1, 2], "bridge": [None, None],
                  "other_tags": ['"note"=>"\\"layer\\"=>\\"2\\""', '"layer"=>"1"']}, ["layer"], id="other_tags-beside-a-column"),
])
def test_lines_on_different_levels_do_not_cross(tmp_path, columns, tags):
    """Nor does one join the other there: with nothing else to join them they
    are two parts. The columns told are those that say another thing of each."""
    answer = _checked(tmp_path, _lines(ALONG, PAST, **columns))

    assert _counted(answer) == ({"part": 1}, (1, 0, 0, tags))


@pytest.mark.parametrize("columns", [
    pytest.param({"tunnel": [None, "building_passage"]}, id="a-passage-through-a-building"),
    pytest.param({"layer": [0, 1], "level": ["0", "1"]}, id="a-layer-and-a-level-with-no-osm_id"),
    pytest.param({"osm_id": [1, 2], "layer": ["nan", "minor"], "level": ["ground", None]}, id="a-layer-that-is-nan-or-a-word"),
    pytest.param({"osm_id": [1, 2], "level": ["0-500", None]}, id="more-floors-than-a-line-is-on"),
    pytest.param({"bridge": [0.0, None], "tunnel": ["No", ""]}, id="no-bridge-and-no-tunnel"),
    pytest.param({"bridge": ["F", None]}, id="the-F-of-a-shapefile-beside-a-line-with-no-value"),
    pytest.param({"bridge": ["null", None], "tunnel": [None, "<NA>"]}, id="the-text-of-no-value"),
    pytest.param({"bridge": ["yes", "viaduct"]}, id="two-bridges"),
])
def test_lines_on_one_level_cross_whatever_their_columns_hold(tmp_path, columns):
    assert _counted(_checked(tmp_path, _lines(ALONG, PAST, **columns))) == ({"crossing": 1}, None)


@pytest.mark.parametrize("levels", [["0", "1", "0;1"], ["-1", "1", "-1-1"], ["1", "2", "0.5-2.5"]],
                         ids=["a-list", "a-range", "a-range-between-half-floors"])
def test_stairs_meet_the_corridor_of_each_floor_they_name(tmp_path, levels):
    table = _lines(ALONG, [(0, 10), (100, 10)], [(50, 0), (50, 10)], osm_id=[1, 2, 3], level=levels)

    assert _counted(_checked(tmp_path, table)) == ({"touch": 2}, None)


@pytest.mark.parametrize("bridge, roads, counts, aside", [
    pytest.param([(50, 0), (100, 0)], [[(0, 0), (48.3, 0)]], {"end": 1}, None, id="a-ramp-short-of-its-bridge"),
    pytest.param([(0, 0), (50, 0), (100, 0)], [[(50, 0), (50, -40)]], {}, None, id="a-ramp-from-a-corner-of-its-bridge"),
    pytest.param(ALONG, [[(50, 0), (50, -40)], [(0, 0), (0, -40), (50, -40)]], {}, (0, 1, 0, ["bridge"]),
                 id="a-street-that-ends-below-a-bridge"),
    pytest.param(ALONG, [[(50, -2), (50, -40)], [(0, 0), (0, -40), (50, -40)]], {}, (0, 1, 0, ["bridge"]),
                 id="a-street-that-ends-beside-a-bridge"),
])
def test_an_end_meets_a_bridge_at_the_bridges_ends_and_at_a_corner_they_share(tmp_path, bridge, roads, counts, aside):
    """Anywhere else along the bridge it is neither short of it nor on it."""
    answer = _checked(tmp_path, _lines(bridge, *roads, bridge=["yes", *[None] * len(roads)]))

    assert _counted(answer) == (counts, aside)


def test_a_bridge_over_two_streets_does_not_join_them(tmp_path):
    """They stop 2 m short of each other below it, which it crosses both to go
    over."""
    table = _lines([(0, 0), (50, 0)], [(50, 2), (50, 40)], [(30, -16), (70, 24)], bridge=[None, None, "yes"])
    answer = _checked(tmp_path, table)

    assert _counted(answer) == ({"end": 1, "part": 1}, (2, 0, 0, ["bridge"]))
    assert {name: answer["problems"][0][name] for name in ("line", "to", "metres")} == {"line": "s0", "to": "s1", "metres": 2.0}


def test_a_sidewalk_over_a_tunnel_is_not_drawn_twice_with_it(tmp_path):
    """It runs half a metre beside it all the way."""
    answer = _checked(tmp_path, _lines(ALONG, [(10, 0.5), (90, 0.5)], tunnel=["yes", None]))

    assert _counted(answer) == ({"part": 1}, (0, 0, 1, ["tunnel"]))


def test_a_part_is_nearest_a_line_it_could_join_and_not_a_bridge_above_it(tmp_path):
    """The bridge starts at the street's end, so it is joined to the street,
    and passes over a path 20 m from that street."""
    table = _lines([(0, 0), (200, 0)], [(200, 0), (200, 40), (60, 40)], [(100, 20), (100, 60)], bridge=[None, "yes", None])
    problems = _checked(tmp_path, table)["problems"]

    assert [(one["kind"], one["line"], one["to"], one.get("metres")) for one in problems] == [("part", "s2", "s0", 20.0)]
    assert problems[0]["at"] == pytest.approx(_lonlat(100, 20), abs=1e-6)


def test_each_of_many_lines_may_be_on_a_level_of_its_own(tmp_path):
    """A thousand floors, where the line of each second one passes over the line
    of the one before."""
    lines = [line for k in range(0, 20_000, 40) for line in ([(k, 0), (k + 15, 0)], [(k + 5, -9), (k + 5, 9)])]
    answer = _checked(tmp_path, _lines(*lines, osm_id=range(1000), level=[str(floor) for floor in range(1000)]))

    assert _counted(answer) == ({"part": 999}, (500, 0, 0, ["level"]))


def test_a_check_reads_the_lines_with_the_edits_the_map_editor_holds_now(tmp_path, capfd):
    """A line redrawn to the other one no longer ends short of it, with no run
    between. An edit switched off is not applied, one a run skips is counted,
    and no line of the edits' own is printed: a read's log holds no id."""
    joined = {"op": "geometry", "ids": ["s1"], "geometry": _shape(_line((100, 0), (100, 100))), "crs": "EPSG:4326"}

    mended = _checked(tmp_path, _table(), editor=_editor(joined))
    assert (mended["counts"]["end"], mended["counts"]["touch"], mended["edits"], mended["editsUnmatched"]) == (0, 1, 1, 0)
    off = _checked(tmp_path, _table(), editor=_editor({**joined, "enabled": False}))
    assert (off["counts"]["end"], off["edits"]) == (1, 0)

    taken = {"op": "add", "id": "s1", "geometry": joined["geometry"], "values": {}, "crs": "EPSG:4326"}
    gone = {"op": "remove", "ids": ["s3", "nowhere"]}
    skipped = _checked(tmp_path, _table(), editor=_editor(taken, gone))
    assert (skipped["lines"], skipped["edits"], skipped["editsUnmatched"]) == (3, 2, 2)
    said = capfd.readouterr()
    assert "nowhere" not in said.out + said.err and "s1" not in said.out


def test_nothing_a_run_says_of_its_edits_is_printed(tmp_path, capfd):
    """A run of the Map Editor prints what it could not do as an edit is
    written, with a value or an id of the data in the line: a label a row has
    or that is none, a fraction of a duration, an id no line holds."""
    import pandas as pd

    from utk_curio.sandbox.util import feature_edits

    # Labels that are no plain range of numbers, which the node shows as no column.
    table = _table(took=pd.to_timedelta([10, 20, 30, 40], unit="s")).set_index(pd.Index([4, 5, 6, 9], name="row"))
    drawn ={"op": "add", "geometry": _shape(_line((100, 0), (100, 100))), "crs": "EPSG:4326"}
    edits = [
        {"op": "set", "ids": ["s1"], "column": "took", "value": 2.5},
        {**drawn, "id": "new-1", "values": {"row": 6, "took": 3.5}}, {**drawn, "id": "new-2", "values": {"row": "text"}},
        {"op": "remove", "ids": ["nowhere"]},
    ]
    feature_edits.edit_features(table.copy(), edits, key="segment_id")
    said = capfd.readouterr().out
    assert [word in said for word in ("nowhere", "new-1", "new-2")] == [True] * 3, said

    answer = _checked(tmp_path, table, editor=_editor(*edits))
    assert (answer["lines"], answer["edits"], answer["editsUnmatched"]) == (6, 4, 1)
    assert capfd.readouterr().out == ""


def test_edits_a_run_refuses_are_refused_in_the_nodes_words(tmp_path):
    status, code, meta = _refused(tmp_path, _table(), {"check": {}}, editor=_editor(
        {"op": "set", "ids": ["s1"], "column": "geometry", "value": 1},
    ))

    assert (status, code) == (422, "edits-failed")
    assert meta["why"].startswith("Map Editor: ")


def test_the_lines_are_told_apart_by_the_calls_column_then_the_editors_then_the_layers(tmp_path):
    table = _table(number=[1, 2, 3, 4], whole=[1.0, 2.0, 3.0, 4.0])
    editor = {"settings": {"key": "number"}, "circles": 1}

    assert _checked(tmp_path, table)["key"] == "segment_id"
    assert _checked(tmp_path, table, editor=editor)["key"] == "number"
    assert _checked(tmp_path, table, editor=editor)["selects"] == "segment_id"
    called = _checked(tmp_path, table, editor=editor, ask={"key": "whole"})
    assert (called["key"], called["problems"][0]["line"]) == ("whole", 2)
    per_layer = {"settings": {"key": "number", "keys": {"input_0": "whole"}}, "circles": 1}
    assert _checked(tmp_path, table, editor=per_layer)["key"] == "whole"
    gone = {"settings": {"key": "gone"}, "circles": 1}
    assert _checked(tmp_path, table, editor=gone)["key"] == "segment_id"


@pytest.mark.parametrize("key, code, more", [
    ("nope", "no-key-column", {}),
    ("gap", "key-empty", {"count": 1}),
    ("same", "key-shared", {"count": 3, "lines": 4}),
    ("long", "key-too-long", {"count": 1, "most": 256}),
    ("geometry", "key-empty", {"count": 4}),
])
def test_a_column_that_does_not_tell_the_lines_apart_is_refused_with_those_that_do(tmp_path, key, code, more):
    """The refusal lists the columns of whole numbers or texts each line has
    one of its own in: one of fractions, or one lines share, would not do."""
    table = _table(
        number=[1, 2, 3, 4], half=[1.5, 2.5, 3.5, 4.5], same=["a", "a", "a", "b"], gap=["a", None, "c", "d"],
        long=["x" * 257, "b", "c", "d"],
    )

    assert _refused(tmp_path, table, {"check": {"key": key}}) == (
        400, code, {"key": key, "columns": ["segment_id", "number"], "more": 0, **more},
    )


def test_a_network_with_no_key_asks_for_one(tmp_path):
    status, code, meta = _refused(tmp_path, _table(), {"check": {}}, layers=[{"table": "input_0"}])

    assert (status, code, meta) == (400, "no-key", {"key": None, "columns": ["segment_id"], "more": 0})


def test_a_few_lines_that_share_an_id_are_checked_and_counted(tmp_path):
    """Up to one line in 20 may, as a few of Tile2Net's network do."""
    lines = [_line((k * 10, 0), ((k + 1) * 10, 0)) for k in range(40)]
    ids = ["twice", "twice", *(str(k) for k in range(38))]

    assert _checked(tmp_path, _table(lines, ids=ids))["sharedIds"] == 2
    ids[2] = "twice"
    assert _refused(tmp_path, _table(lines, ids=ids), {"check": {}})[1] == "key-shared"


def test_an_answer_goes_on_from_where_the_last_one_stopped(tmp_path):
    """At most 100 problems an answer, numbered over the whole network, whose
    counts every answer holds, whichever kind it lists."""
    teeth = [_line((k * 10, 0), (k * 10, 50)) for k in range(120)]
    table = _table([*teeth, _line((0, 52), (1200, 52)), _line((0, -100), (1200, -100))])

    first = _checked(tmp_path, table)
    assert [problem["n"] for problem in first["problems"]] == list(range(1, 101))
    assert (first["next"], first["counts"]["end"], first["counts"]["part"]) == (101, 120, 1)
    rest = _checked(tmp_path, table, ask={"from": 101})
    assert [problem["n"] for problem in rest["problems"]] == list(range(101, 122))
    assert (rest["next"], rest["counts"]) == (None, first["counts"])
    parts = _checked(tmp_path, table, ask={"kind": "part"})
    assert [(problem["n"], problem["kind"]) for problem in parts["problems"]] == [(121, "part")]
    assert (parts["counts"], parts["linesInProblems"], parts["next"]) == (first["counts"], first["linesInProblems"], None)


def _crowded():
    """120 lines that end short of a street and a part of 60 lines, all in
    problems, with ids of 200 characters."""
    teeth = [_line((k * 10, 0), (k * 10, 50)) for k in range(120)]
    chain = [_line((k * 10, 300), ((k + 1) * 10, 300)) for k in range(60)]
    street = _line((0, 52), (1200, 52))
    return _table([*teeth, street, *chain], ids=[f"{k:0>200}" for k in range(181)])


def test_an_answer_stops_before_it_is_cut(tmp_path):
    """Ids of 200 characters fill an answer before 100 problems do, and a part
    of many lines lists as many as fit beside its count."""
    from utk_curio.sandbox.reads import networks

    table = _crowded()
    answer = _checked(tmp_path, table)
    assert 1 < len(answer["problems"]) < networks.MOST_PROBLEMS
    assert answer["next"] == answer["problems"][-1]["n"] + 1
    assert len(json.dumps(answer, ensure_ascii=False)) < 30_000
    (part,) = _checked(tmp_path, table, ask={"kind": "part"})["problems"]
    assert part["count"] == 60 and 1 < len(part["lines"]) < 60


def test_the_notes_of_an_answer_fill_it_too(tmp_path):
    """Of 120 lines that end short of a street, each line with three notes of
    109 characters, an answer lists fewer than 100, and the ones after it list
    the rest, each once."""
    from utk_curio.sandbox.reads import networks

    lines = [*(_line((k * 10, 0), (k * 10, 50)) for k in range(120)), _line((0, 52), (1200, 52))]
    table = _table(lines, **dict.fromkeys(("note", "remark", "surface"), ["steps down " * 10] * 121))

    told, start = [], 1
    while start is not None:
        answer = _checked(tmp_path, table, ask={"from": start})
        assert len(answer["problems"]) < networks.MOST_PROBLEMS and len(json.dumps(answer, ensure_ascii=False)) < 30_000
        assert {len(note) for problem in answer["problems"] for said in problem["notes"].values() for note in said.values()} == {109}
        told, start = told + [problem["n"] for problem in answer["problems"]], answer["next"]
    assert told == list(range(1, 121))


def test_the_layer_is_named_when_a_map_draws_several_of_lines(tmp_path):
    """By its title, its table or any other name its document gives it: a layer
    of points or areas is none, and with one layer of lines none is named."""
    import geopandas as gpd
    from shapely.geometry import Point

    trees = gpd.GeoDataFrame({"tree": [1]}, geometry=[Point(-87.63, 41.87)], crs=4326)
    value = [_table(), trees, _table(_streets()[:3])]
    layers = [{"table": f"input_{k}", "title": title, "selects": "segment_id"} for k, title in enumerate(["Old", "Trees", "New"])]
    how = {"one_table": (False,), "layers": layers}

    assert _refused(tmp_path, value, {"check": {}}, **how) == (400, "which-layer", {"layers": ["Old", "New"]})
    assert _checked(tmp_path, value, ask={"layer": "New"}, **how)["lines"] == 3
    assert _checked(tmp_path, value, ask={"layer": "input_0"}, **how)["lines"] == 4
    twice = [*layers, {"table": "input_2", "title": "New again", "names": ["input_0:new"]}]
    for name in ("New", "New again", "input_0:new"):
        assert _checked(tmp_path, value, ask={"layer": name}, one_table=(False,), layers=twice)["lines"] == 3
    assert _refused(tmp_path, value, {"check": {"layer": "Trees"}}, **how) == (
        400, "no-layer", {"layer": "Trees", "layers": ["Old", "New"]})
    assert _checked(tmp_path, value, one_table=(False,), layers=layers[:2])["layer"] == "input_0"
    assert _refused(tmp_path, value, {"check": {}}, one_table=(False,), layers=layers[1:2])[1] == "no-lines"


@pytest.mark.parametrize("titles, offered", [
    pytest.param(("Old", "New", None), ["Old", "New", "lanes"], id="titles-of-their-own"),
    pytest.param(("Walks", "Walks", "Lanes"), ["streets", "paths", "Lanes"], id="one-title-of-two"),
    pytest.param(("paths", "New", "input_0"), ["streets", "New", "lanes"], id="anothers-table-and-the-inputs-name"),
])
def test_a_name_that_fits_several_layers_is_refused_with_one_for_each(tmp_path, titles, offered):
    """A map may draw several layers of one input, and the chip of each goes
    by the input's name. A check takes no first one of them: it offers each
    layer's title, or its table when the title fits another layer too, and
    every name it offers finds that layer."""
    value = {"streets": _table(), "paths": _table(_streets()[:3]), "lanes": _table(_streets()[:2])}
    layers = [{"table": table, "title": title, "names": ["input_0", f"input_0:{table}"], "selects": "segment_id"}
              for table, title in zip(value, titles)]
    how = {"one_table": (False,), "layers": layers}

    for ask in ({}, {"layer": "input_0"}):
        assert _refused(tmp_path, value, {"check": ask}, **how) == (400, "which-layer", {"layers": offered})
    for table, name in zip(value, offered):
        for asked in (name, table, f"input_0:{table}"):
            assert _checked(tmp_path, value, ask={"layer": asked}, **how)["layer"] == table


def test_a_name_means_the_layer_whose_very_table_it_is(tmp_path):
    """The chip of the layer beside it goes by that name too."""
    value = [_table(), {"name": "paths", "type": "polylines", "geojson": _features(_table(_streets()[:3]))}]
    layers = [{"table": "input_0", "selects": "segment_id"}, {"table": "paths", "names": ["input_0"], "selects": "segment_id"}]
    how = {"one_table": (False,), "layers": layers}

    assert _checked(tmp_path, value, ask={"layer": "input_0"}, **how)["lines"] == 4
    assert _checked(tmp_path, value, ask={"layer": "paths"}, **how)["lines"] == 3
    assert _refused(tmp_path, value, {"check": {}}, **how) == (400, "which-layer", {"layers": ["input_0", "paths"]})


def test_a_layer_is_read_by_the_name_a_tab_gives_it(tmp_path):
    """A stored table has no name of its own in a tab, so a chip names its
    input; a layer record, and a dict's layer, keep theirs; and once edits make
    a named layer one table, the chip names the input again."""
    named = {"table": "walks", "oneTable": "input_0", "selects": "segment_id"}
    records = [{"name": "walks", "type": "polylines", "geojson": _features(_table())}]
    one = _table()
    one.__dict__["metadata"] = {"name": "walks", "layerType": "walks"}
    removed = {"op": "remove", "ids": ["s3"]}

    assert _checked(tmp_path, records, one_table=(False,), layers=[named])["layer"] == "walks"
    assert _checked(tmp_path, {"walks": _table()}, one_table=(False,), layers=[named])["layer"] == "walks"
    assert _checked(tmp_path, one, one_table=(True,), layers=[named], editor=_editor())["layer"] == "input_0"
    assert _checked(tmp_path, one, one_table=(False,), layers=[named], editor=_editor())["layer"] == "walks"
    assert _checked(tmp_path, one, one_table=(False,), layers=[named], editor=_editor(removed))["layer"] == "input_0"


def test_a_layer_is_read_beside_a_new_one_that_no_run_made_yet(tmp_path):
    """The Map Editor's last run handed on one table, so a tab still reads a
    chip of it by its input's name, and draws the edits the code holds now. A
    chip of a layer that an input of named layers no longer brings is none."""
    chip = [{"table": "walks", "oneTable": "input_0", "selects": "segment_id"}]
    added = {"op": "add", "id": "new-1", "geometry": _shape(_line((0, 0), (0, 98.2))), "values": {}, "crs": "EPSG:4326"}
    editor = _editor(added, newLayers=[{"name": "trees", "geometry": "Point", "properties": []}], layer="input_0")

    answer = _checked(tmp_path, _table(), layers=chip, editor=editor)
    assert (answer["layer"], answer["lines"], answer["counts"]["end"]) == ("input_0", 5, 2)
    found = _ask(tmp_path, _table(), {"match": {"field": "segment_id", "values": ["new-1"]}}, layers=chip, editor=editor)
    assert (found["layer"], found["values"]) == ("input_0", ["new-1"])

    others = [{"name": name, "type": "polylines", "geojson": _features(_table())} for name in ("streets", "paths")]
    gone = {"layers": chip, "one_table": (False,), "editor": _editor(newLayers=editor["settings"]["newLayers"])}
    assert _refused(tmp_path, others, {"check": {}}, **gone)[1] == "no-lines"
    assert _refused(tmp_path, others, {"match": {"field": "segment_id", "values": ["s1"]}}, **gone)[1] == "layer-not-here"


def test_a_map_of_several_inputs_names_each_by_its_place(tmp_path):
    """The layers a Map Editor hands on are ``input_1`` when it feeds the map's
    second circle, and each circle's own when it reads several."""
    first, second = {"table": "input_0"}, {"table": "input_1", "selects": "segment_id"}

    fed = _checked(tmp_path, _table(), layers=[first, second], editor=_editor(), place=1, several=True)
    assert (fed["layer"], fed["lines"]) == ("input_1", 4)
    pair = [_table(), _table(_streets()[:3])]
    both = {"slots": (0, 1), "one_table": (True, True)}
    assert _checked(tmp_path, pair, ask={"layer": "input_1"}, layers=[first, second], **both)["lines"] == 3
    joined = {"op": "geometry", "ids": ["s1"], "layer": "input_1", "crs": "EPSG:4326",
              "geometry": _shape(_line((100, 0), (100, 100)))}
    edited = _checked(tmp_path, pair, layers=[second], editor=_editor(joined, circles=2, keys={"input_1": "segment_id"}), **both)
    assert (edited["layer"], edited["lines"], edited["counts"]["end"]) == ("input_1", 3, 0)


def test_a_layer_drawn_on_the_map_is_checked_by_the_ids_it_was_given(tmp_path):
    """The lines of a new layer hold their ids in ``id``, and with no map its
    Map Editor's own layers are read."""
    import geopandas as gpd
    from shapely.geometry import Point

    trees = gpd.GeoDataFrame({"tree": [1]}, geometry=[Point(-87.63, 41.87)], crs=4326)
    drawn = [
        {"op": "add", "id": k, "layer": "paths", "geometry": _shape(line), "values": {}, "crs": "EPSG:4326"}
        for k, line in enumerate(_streets())
    ]
    editor = _editor(*drawn, newLayers=[{"name": "paths", "geometry": "LineString", "properties": []}])

    answer = _checked(tmp_path, trees, layers=[{"table": "paths"}], editor=editor)
    assert (answer["key"], answer["selects"], answer["problems"][0]["line"]) == ("id", None, 1)
    alone = _checked(tmp_path, trees, layers=None, editor=editor)
    assert (alone["layer"], alone["selects"]) == ("paths", None)


@pytest.mark.parametrize("crs", ["EPSG:4326", "EPSG:3395"])
def test_geojson_that_names_no_system_is_read_as_the_map_draws_it(tmp_path, crs):
    records = [{"name": "walks", "type": "polylines", "geojson": _features(_table(crs=crs))}]

    answer = _checked(tmp_path, records, one_table=(False,), layers=[{"table": "walks", "selects": "segment_id"}])
    assert answer["counts"]["end"] == 1
    assert answer["problems"][0]["at"] == pytest.approx(_lonlat(100, 98.2), abs=1e-6)


@pytest.mark.parametrize("crs", [
    "ESRI:102003", "+proj=utm +zone=16 +datum=WGS84 +units=m +no_defs", "EPSG:32616+5703",
], ids=["another-authoritys-code", "a-proj-text", "heights-beside"])
def test_a_table_is_checked_in_each_system_the_map_places_it_by(tmp_path, crs):
    """The map draws a table by the code of its system, which PROJ finds for
    one written as a text too, and a check finds there what it finds in
    degrees."""
    found, degrees = (_checked(tmp_path, _table(_unsound(), crs=each)) for each in (crs, "EPSG:4326"))

    def told(answer):
        return [{k: v for k, v in problem.items() if k != "at"} for problem in answer["problems"]]

    assert found["counts"] == {"end": 2, "crossing": 2, "touch": 1, "duplicate": 1, "part": 1}
    assert told(found) == told(degrees)
    for problem, same in zip(found["problems"], degrees["problems"]):
        assert problem["at"] == pytest.approx(same["at"], abs=1e-6)


def test_the_lines_are_told_apart_by_row_labels_that_have_a_name(tmp_path):
    """Those of ``dissolve(by="street")`` are the column ``street`` on the map,
    in its Map Editor and for a selection, before and after an edit."""
    table = _table().rename(columns={"segment_id": "street"}).set_index("street")
    layers = [{**CHIP, "selects": "street"}]
    joined = {"op": "geometry", "ids": ["s1"], "geometry": _shape(_line((100, 0), (100, 100))), "crs": "EPSG:4326"}
    renamed = {"op": "set", "ids": ["s1"], "column": "street", "value": "Elm"}

    for editor, line in ((None, "s1"), (_editor(key="street"), "s1"), (_editor(renamed, key="street"), "Elm")):
        answer = _checked(tmp_path, table, layers=layers, editor=editor)
        assert (answer["key"], [(p["kind"], p["line"], p["to"]) for p in answer["problems"]]) == (
            "street", [("end", line, "s2")])
        found = _ask(tmp_path, table, {"match": {"field": "street", "values": [line, "zz"]}}, layers=layers, editor=editor)
        assert (found["values"], found["missing"]) == ([line], ["zz"])
    assert _checked(tmp_path, table, layers=layers, editor=_editor(joined, key="street"))["counts"]["end"] == 0
    assert _refused(tmp_path, table, {"check": {"key": "nope"}}, layers=layers)[2]["columns"] == ["street"]


def test_a_network_that_cannot_be_measured_is_refused(tmp_path):
    """A table with no coordinate system, one in a system with no code, one said
    to be in another than its coordinates are in, and an input of nothing.
    Longitude and latitude by OGC's name are taken."""
    bare = _table().set_crs(None, allow_override=True)
    own_grid = _table(crs="+proj=aea +lat_0=40 +lon_0=-96 +lat_1=20 +lat_2=60 +x_0=1000 +datum=NAD83 +units=m +no_defs")
    check = {"check": {}}

    assert _refused(tmp_path, bare, check)[:2] == (422, "no-coordinate-system")
    assert _refused(tmp_path, own_grid, check)[:2] == (422, "no-coordinate-system")
    assert _refused(tmp_path, _table(crs=UTM).set_crs("EPSG:4326", allow_override=True), check)[:2] == (422, "misplaced")
    assert _refused(tmp_path, None, check)[:2] == (422, "no-input")
    assert _checked(tmp_path, _table().set_crs("OGC:CRS84", allow_override=True))["counts"]["end"] == 1


def test_a_network_past_the_limit_is_refused_with_its_size(tmp_path):
    from utk_curio.sandbox.reads import networks

    table = _table([_line((k, 0), (k, 1)) for k in range(networks.MOST_LINES + 1)])

    assert _refused(tmp_path, table, {"check": {}}) == (422, "too-large", {
        "lines": 10_001, "corners": 20_002, "mostLines": networks.MOST_LINES, "mostCorners": networks.MOST_CORNERS,
    })


def test_a_match_finds_a_line_only_an_edit_made(tmp_path):
    """With the table a tab reads the layer by, which a selection is kept
    under."""
    added = {"op": "add", "id": "new-1", "geometry": _shape(_line((0, 0), (0, 100))), "values": {}, "crs": "EPSG:4326"}

    by_value = _ask(tmp_path, _table(), {"match": {"field": "segment_id", "values": ["new-1", "zz"]}}, editor=_editor(added))
    assert by_value == {
        "field": "segment_id", "values": ["new-1"], "missing": ["zz"], "missingCount": 1, "rows": 1, "layer": "input_0",
    }
    where = {"column": "segment_id", "op": "in", "value": ["new-1", "s1"]}
    by_where = _ask(tmp_path, _table(), {"match": {"field": "segment_id", "where": where}}, editor=_editor(added))
    assert (sorted(by_where["values"]), by_where["layer"]) == (["new-1", "s1"], "input_0")


def test_a_match_takes_any_shapes_past_the_checks_limit(tmp_path):
    """A selection is of areas or points as well as of lines, and of a layer
    larger than a check takes."""
    import geopandas as gpd
    from shapely.geometry import box

    areas = gpd.GeoDataFrame({"area": range(12_000)}, geometry=[box(k, 0, k + 0.5, 1) for k in range(12_000)], crs=3857)
    top = {"field": "area", "top": {"column": "area", "n": 2, "order": "largest"}}

    answer = _ask(tmp_path, areas, {"match": top}, editor=_editor(key="area"), layers=[{"table": "input_0"}])
    assert (answer["values"], answer["layer"]) == ([11_999, 11_998], "input_0")


def test_a_match_of_a_layer_this_input_does_not_bring_is_refused(tmp_path):
    ask = {"match": {"field": "segment_id", "values": ["s1"]}}

    assert _refused(tmp_path, _table(), ask, layers=[{"table": "roads"}])[:2] == (404, "layer-not-here")
    assert _refused(tmp_path, _table(), {"match": {"field": "nope", "values": ["s1"]}})[:2] == (400, "no-column")


# ── the lines in problems, which a selection takes ───────────────────────────

def _in_problems(folder, value, *kinds, ask=None, **how):
    """What the read answers of the lines in problems of *kinds*, or of every
    kind with none."""
    return _ask(folder, value, {"problems": {**(ask or {}), **({"kinds": list(kinds)} if kinds else {})}}, **how)


def test_the_lines_in_problems_are_those_a_check_names_of_the_kinds_asked(tmp_path):
    """Each once, in the order of the table's rows, and not the line a part is
    nearest to. The counts are of the whole network, whatever kinds are asked,
    as the check's are."""
    table = _table(_unsound())
    check = _checked(tmp_path, table)
    whole = {name: check[name] for name in ("layer", "tolerance", "lines", "linesInProblems", "counts", "openEnds")}

    every = ["s0", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s10", "s11"]
    assert _in_problems(tmp_path, table) == {**whole, "picked": 11, "values": every}
    assert check["linesInProblems"] == 11
    for kinds, lines in {
        ("end",): ["s1", "s2", "s10", "s11"], ("crossing",): ["s0", "s2", "s5"], ("touch",): ["s0", "s3", "s4"],
        ("duplicate",): ["s2", "s6"], ("part",): ["s7", "s8"], ("part", "end"): ["s1", "s2", "s7", "s8", "s10", "s11"],
    }.items():
        assert _in_problems(tmp_path, table, *kinds) == {**whole, "picked": len(lines), "values": lines}


def test_the_lines_in_problems_are_more_than_an_answer_of_a_check_lists(tmp_path):
    """An agent that writes no id selects them all, a long part's too."""
    table = _crowded()
    check = _checked(tmp_path, table)
    answer = _in_problems(tmp_path, table)

    assert len(check["problems"]) < 100 and check["next"] is not None
    assert (answer["picked"], answer["values"]) == (181, table["segment_id"].tolist())
    assert _in_problems(tmp_path, table, "part")["picked"] == 60


def test_an_answer_says_whose_workspace_the_layer_it_read_is_of(tmp_path):
    """Two of one name, which the map's document tells apart by it alone."""
    lines = {"boston": _streets(), "chicago": _streets()[:3]}
    value = [{"name": "roads", "type": "polylines", "workspace": city, "geojson": _features(_table(its))}
             for city, its in lines.items()]
    layers = [{"table": "roads", "workspace": city, "title": f"Streets of {city}", "selects": "segment_id"} for city in lines]

    for city, its in lines.items():
        how = {"ask": {"layer": f"Streets of {city}"}, "one_table": (False,), "layers": layers}
        for answer in (_checked(tmp_path, value, **how), _in_problems(tmp_path, value, **how)):
            assert (answer["layer"], answer["workspace"], answer["lines"]) == ("roads", city, len(its))
    assert _refused(tmp_path, value, {"check": {}}, one_table=(False,), layers=layers) == (
        400, "which-layer", {"layers": ["Streets of boston", "Streets of chicago"]})


def test_the_lines_in_problems_are_found_at_the_tolerance_and_with_the_edits_a_check_reads(tmp_path):
    added = {"op": "add", "id": "new-1", "geometry": _shape(_line((150, 0), (150, 98))), "values": {}, "crs": "EPSG:4326"}
    gone = {"op": "remove", "ids": ["s1"]}

    near = _in_problems(tmp_path, _table(), ask={"tolerance": 1})
    assert (near["tolerance"], near["linesInProblems"], near["picked"], near["values"]) == (1, 0, 0, [])
    assert _in_problems(tmp_path, _table())["values"] == ["s1", "s2"]
    assert _in_problems(tmp_path, _table(), "end", editor=_editor(added))["values"] == ["s1", "s2", "new-1"]
    assert _in_problems(tmp_path, _table(), "end", editor=_editor(added, gone))["values"] == ["s2", "new-1"]


@pytest.mark.parametrize("selects, values", [
    ("number", [8, 9]), ("half", [2.5]), ("block", ["b"]), ("nothing", []), (None, None),
])
def test_the_lines_in_problems_go_by_the_values_the_map_selects_them_by(tmp_path, selects, values):
    """Whatever column tells them apart: each value once, a line that holds
    none left out, and none at all for a layer that takes no selection. How
    many lines there are is told beside them."""
    table = _table(number=[7, 8, 9, 10], half=[1.5, None, 2.5, 3.5], block=["a", "b", "b", "c"], nothing=[None] * 4)
    layer = {key: value for key, value in {**CHIP, "selects": selects}.items() if value is not None}

    answer = _in_problems(tmp_path, table, layers=[layer], editor=_editor())
    assert (answer["picked"], answer["values"]) == (2, values)


@pytest.mark.parametrize("selects, refusal", [
    ("nope", (400, "no-column")), ("day", (422, "key-not-comparable")), ("long", (422, "key-too-long")),
])
def test_a_column_a_selection_cannot_go_by_is_refused_as_a_match_by_it_is(tmp_path, selects, refusal):
    import pandas as pd

    table = _table(day=pd.to_datetime(["2026-01-01"] * 4), long=["x", "y" * 257, "z", "w"])
    match = {"field": selects, "where": {"column": "segment_id", "op": "=", "value": "s1"}}

    for ask in ({"problems": {}}, {"match": match}):
        assert _refused(tmp_path, table, ask, layers=[{**CHIP, "selects": selects}], editor=_editor()) == (
            *refusal, {"column": selects})


@pytest.mark.parametrize("network", [
    {}, {"check": {}, "match": {"field": "segment_id", "values": ["s1"]}}, {"check": {"tolerance": 0.4}},
    {"check": {"tolerance": 11}}, {"check": {"tolerance": "3"}}, {"check": {"kind": "gap"}}, {"check": {"from": 0}},
    {"check": {"from": True}}, {"check": {}, "fix": {"by": "Network Fixer", "fixes": [{"fix": "snap", "to": "s2"}]}},
    {"check": {}, "problems": {}}, {"problems": {"kinds": []}}, {"problems": {"kinds": ["end", "gap"]}},
    {"problems": {"kinds": "end"}}, {"problems": {"tolerance": 11}},
])
def test_an_ask_that_is_not_one_check_or_match_is_refused(tmp_path, network):
    assert _refused(tmp_path, _table(), network)[:2] == (400, "bad-read")


# ── the fixes ────────────────────────────────────────────────────────────────

BY = "Network Fixer"
#: What an agent asks of ``_unsound()``, one fix or more for each kind.
MENDS = [
    {"fix": "remove", "line": "s6", "to": "s2"}, {"fix": "snap", "line": "s1", "to": "s2"},
    {"fix": "snap", "line": "s10", "to": "s11"}, {"fix": "split", "line": "s0", "to": "s5"},
    {"fix": "split", "line": "s2", "to": "s5"}, {"fix": "snap", "to": "s0"},
    {"fix": "remove", "line": "s7", "shorterThan": 80},
]
STREET = [(0, 0), (50, 0), (100, 0)]


def _snap(line, to):
    return {"fix": "snap", "line": line, "to": to}


def _split(line, to):
    return {"fix": "split", "line": line, "to": to}


def _join(line, to):
    return {"fix": "join", "line": line, "to": to}


def _remove(line, to=None, shorter_than=None):
    return {"fix": "remove", "line": line, **({"to": to} if to is not None else {"shorterThan": shorter_than})}


def _lines(*lines, crs=UTM, **columns):
    """Made streets as a table, in the metres they are made in."""
    return _table([_line(*points) for points in lines], crs=crs, **columns)


def _fix_ask(fixes, **ask):
    """A call of *fixes*, or of the ``kinds`` of problem *ask* names in their place."""
    return {"fix": {"by": BY, **({} if "kinds" in ask else {"fixes": list(fixes)}), **ask}}


def _unfit(folder, table, *fixes, **how):
    """The fixes of a call that do not fit, as its refusal names them."""
    status, code, meta = _refused(folder, table, _fix_ask(fixes), editor=_editor(), **how)
    assert (status, code, list(meta)) == (422, "misfit", ["fixes"])
    return meta["fixes"]


def _mended(folder, value, *fixes, editor=None, ask=None, **how):
    """``(answer, settings, out)`` of a call's *fixes*: what the read answers,
    the settings its caller writes into the node's code, read back from it,
    and what the node's own function hands on with them, in which a check
    finds what the answer says the fixes leave."""
    from utk_curio.sandbox.util import feature_edits, feature_edits_code

    editor = editor or _editor()
    answer = json.loads(json.dumps(_ask(folder, value, _fix_ask(fixes, **(ask or {})), editor=editor, **how), allow_nan=False))
    edits = [{**edit, "label": f"{BY}, {made['kind']}"} for made, its in zip(answer["fixes"], answer["edits"]) for edit in its]
    settings = feature_edits_code.normalize_edit_features(
        feature_edits_code.settings_with(editor["settings"], edits, **answer["editor"]))
    code = feature_edits_code.edit_features_code(settings, editor["circles"])
    assert feature_edits_code.read_edit_features_code(code)["settings"] == settings

    out = feature_edits.edit_features(
        value, settings["edits"], key=settings.get("key"), layer=settings.get("layer"), keys=settings.get("keys"),
        new_layers=settings.get("newLayers"), crs=settings.get("crs"), by_input=editor["circles"] > 1)
    again = _checked(folder, value, editor={**editor, "settings": settings}, **how, ask={
        "layer": answer["layer"], "key": answer["key"], "tolerance": answer["tolerance"]})
    assert ({name: again[name] for name in answer["after"]}, again["editsUnmatched"]) == (answer["after"], 0)
    return answer, settings, out


def _corners(table, line):
    """Every corner of *line* in *table*, each with all its digits."""
    import shapely

    shape = table.geometry[table["segment_id"] == line].iloc[0]
    return [tuple(point) for point in shapely.get_coordinates(shape, include_z=bool(shape.has_z)).tolist()]


def _parts(table):
    """How many parts the lines of *table* make, joined as a router joins
    them: only where two hold one point, to its last digit."""
    import shapely

    found = []
    for shape in table.geometry:
        mine = {tuple(point) for point in shapely.get_coordinates(shape).tolist()}
        joined = [part for part in found if part & mine]
        found = [part for part in found if not part & mine] + [mine.union(*joined)]
    return len(found)


@pytest.mark.parametrize("crs", [*SYSTEMS, "ESRI:102003", "EPSG:32616+5703", "OGC:CRS84"])
def test_the_fixes_of_each_kind_leave_one_network_joined_at_shared_points(tmp_path, crs):
    """In one call, in each system the map draws a table in. Each corner that
    is new is held by two lines or more, and no other corner's digits change."""
    from collections import Counter

    table = _table(_unsound(), crs=crs)
    answer, _settings, out = _mended(tmp_path, table, *MENDS)

    assert answer["before"] == {
        "lines": 12, "linesInProblems": 11, "openEnds": 5,
        "counts": {"end": 2, "crossing": 2, "touch": 1, "duplicate": 1, "part": 1},
    }
    assert answer["after"] == {
        "lines": 13, "linesInProblems": 0, "openEnds": 3,
        "counts": {"end": 0, "crossing": 0, "touch": 0, "duplicate": 0, "part": 0},
    }
    assert _parts(table) > 1 and _parts(out) == 1
    held = {point for line in table["segment_id"] for point in _corners(table, line)}
    shared = Counter(point for line in out["segment_id"] for point in {*_corners(out, line)})
    assert sorted(count for point, count in shared.items() if point not in held) == [2, 4, 4]
    for line in ("s3", "s4", "s9", "s11"):
        assert _corners(out, line) == _corners(table, line)


def test_an_answer_says_what_each_fix_changed_by_ids_and_metres(tmp_path):
    """The edits alone hold shapes and a line's values: what the agent and the
    chat's card are told holds none, nor does the log."""
    answer, _settings, _out = _mended(tmp_path, _table(_unsound()), *MENDS)

    none = {"on": [], "lines": [], "redrew": [], "cornered": [], "added": [], "removed": []}
    assert answer["fixes"] == [
        {**none, "n": 1, **MENDS[0], "kind": "near-duplicate", "metres": 80.0, "removed": ["s6"]},
        {**none, "n": 2, **MENDS[1], "kind": "snap-end", "metres": 1.8, "on": ["s2"], "redrew": ["s1"], "cornered": ["s2"]},
        {**none, "n": 3, **MENDS[2], "kind": "snap-end", "metres": 2.0, "on": ["s11"], "redrew": ["s10"]},
        {**none, "n": 4, **MENDS[3], "kind": "split", "redrew": ["s0", "s5"],
         "added": [{"id": "new-11", "of": "s0"}, {"id": "new-12", "of": "s5"}]},
        {**none, "n": 5, **MENDS[4], "kind": "split", "redrew": ["s2", "new-12"],
         "added": [{"id": "new-13", "of": "s2"}, {"id": "new-14", "of": "new-12"}]},
        {**none, "n": 6, **MENDS[5], "kind": "corner", "on": ["s0"], "lines": ["s3", "s4"], "cornered": ["s0"]},
        {**none, "n": 7, **MENDS[6], "kind": "cut-off-part", "metres": 70.0, "removed": ["s7", "s8"]},
    ]
    assert [[edit["op"] for edit in edits] for edits in answer["edits"]] == [
        ["remove"], ["geometry", "geometry"], ["geometry"], ["geometry", "add"] * 2, ["geometry", "add"] * 2, ["geometry"], ["remove"]]
    assert {name: value for name, value in answer.items() if name not in ("fixes", "edits", "before", "after")} == {
        "layer": "input_0", "key": "segment_id", "tolerance": 3, "leftOut": [], "columnsLeft": [],
        "editor": {"layer": "input_0", "key": "segment_id", "crs": "EPSG:4326", "made": False},
    }
    told = json.dumps({**answer, "edits": None})
    assert "private" not in told and "coordinates" not in told and "private" in json.dumps(answer["edits"])


def test_a_fix_prints_nothing(tmp_path, capfd):
    """A read's log holds no id."""
    _ask(tmp_path, _table(_unsound()), _fix_ask(MENDS), editor=_editor({"op": "remove", "ids": ["nowhere"]}))

    said = capfd.readouterr()
    assert said.out == "" and "nowhere" not in said.err


@pytest.mark.parametrize("street, path", [(True, False), (False, True), (True, True)], ids=["the-other", "the-line", "both"])
@pytest.mark.parametrize("asked, start", [(_snap, 2), (_join, 9), (_split, -20)])
def test_lines_with_heights_and_without_join_at_one_point(tmp_path, asked, start, street, path):
    """To the last digit of its x and y. A line keeps its heights, or has none
    still, as one with both stops every run. An end that moves takes the other
    line's height there, or keeps its own when that one has none; a line that
    is cut keeps its own there."""
    from shapely.geometry import LineString

    def line(heights, a, b, first, last):
        return LineString([(*_at(*a), *([first] if heights else [])), (*_at(*b), *([last] if heights else []))])

    table = _table([line(street, (0, 0), (100, 0), 180, 184), line(path, (25, start), (25, 40), 190, 193)], crs=UTM)
    _answer, _settings, out = _mended(tmp_path, table, asked("s1", "s0"))

    assert [bool(shape.has_z) for shape in out.geometry[:2]] == [street, path]
    its, own = ({point[:2]: point[2:] for point in _corners(out, name)} for name in ("s0", "s1"))
    (shared,) = {*its} & {*own}
    assert its[shared] == ((pytest.approx(181),) if street else ())
    if not path:
        assert own[shared] == ()
    elif asked is _split:
        assert own[shared] == (pytest.approx(191),)
    else:
        assert own[shared] == (its[shared] if street else (190,))


@pytest.mark.parametrize("asked", [{"fix": "snap", "to": "s0"}, _snap("s1", "s0"), _join("s1", "s0")], ids=["alone", "snap", "join"])
def test_an_end_that_lies_on_a_line_keeps_its_place(tmp_path, asked):
    """One 3 cm off, as Tile2Net's lines are, which a check counts as joined:
    the other line gets a corner at the end's own point."""
    table = _lines([(0, 0), (100, 0)], [(25, 0.03), (25, 40)])
    answer, settings, out = _mended(tmp_path, table, asked)

    assert (answer["fixes"][0]["kind"], answer["fixes"][0]["cornered"], len(settings["edits"])) == ("corner", ["s0"], 1)
    assert _corners(out, "s1") == _corners(table, "s1")
    assert _corners(out, "s0")[1] == _corners(table, "s1")[0]


def test_an_end_lands_on_a_corner_in_reach_else_on_the_place_nearest_it(tmp_path):
    """A corner gets no other beside it, and two ends of one short line never
    land on one place: the nearer one does, and the line keeps its length."""
    street = [(0, 0), (50, 0), (100, 0)]
    corner, _settings, out = _mended(tmp_path, _lines(street, [(51, 2), (51, 40)]), _snap("s1", "s0"))
    assert (corner["fixes"][0]["cornered"], _corners(out, "s1")[0]) == ([], _corners(out, "s0")[1])

    side, _settings, out = _mended(tmp_path, _lines(street, [(25, 2), (25, 40)]), _snap("s1", "s0"))
    assert (side["fixes"][0]["cornered"], _corners(out, "s1")[0]) == (["s0"], _corners(out, "s0")[1])
    assert _corners(out, "s1")[0] == pytest.approx(_at(25, 0), abs=1e-6)

    table = _lines(street, [(48.5, 1), (51, 2)])
    _answer, _settings, out = _mended(tmp_path, table, _snap("s1", "s0"))
    assert _corners(out, "s1") == [_corners(table, "s0")[1], _corners(table, "s1")[1]]


@pytest.mark.parametrize("street, line, mended", [
    pytest.param(
        [(0, 0), (50, 0), (90, 0)], [(50, 0), (20, 40), (80, 40), (51.5, 2)],
        [(50, 0), (20, 40), (80, 40), (50, 0)], id="a-way-round-a-block-back-beside-its-start"),
    pytest.param(
        [(0, 0), (50, 0), (90, 0)], [(49, 1), (20, 40), (80, 40), (51.5, 2)],
        [(50, 0), (20, 40), (80, 40), (50, 0)], id="both-ends-of-a-way-round-a-block"),
    pytest.param(
        [(0, 0), (50, 0), (90, 0), (90, 4), (0, 4)], [(50, 0), (50, 2.5)],
        [(50, 0), (50, 4)], id="a-short-stub-by-the-second-pass-of-the-line-it-leaves"),
    pytest.param(
        [(0, 0), (50, 0), (90, 0)], [(50, 0), (50, 10), (51, 0.5)],
        [(50, 0), (50, 10), (51, 0)], id="a-way-of-three-corners-which-would-lie-on-itself-there"),
])
def test_a_snap_a_check_asks_for_mends_each_end_it_names(tmp_path, street, line, mended):
    """Beside a corner its own line already ends at too: a long line closes on
    it, but one that would then run there and back over itself, which lands
    beside it, and a stub that starts there lands on the pass nearer its end."""
    table = _lines(street, line)
    ends = [one for one in _checked(tmp_path, table)["problems"] if one["kind"] == "end"]
    assert {(one["line"], one["to"]) for one in ends} == {("s1", "s0")}

    answer, _settings, out = _mended(tmp_path, table, _snap("s1", "s0"))
    assert set(answer["after"]["counts"].values()) == {0}
    assert _corners(out, "s1") == [pytest.approx(_at(*point), abs=1e-6) for point in mended]


def test_the_lines_that_end_where_an_end_does_move_with_it(tmp_path):
    """So no fix pulls two lines apart: at a junction short of a line, on the
    side that moves, and on a near-duplicate that goes."""
    junction, _settings, out = _mended(
        tmp_path, _lines([(0, 0), (100, 0)], [(25, 2), (25, 40)], [(25, 2), (60, 30)]), _snap("s1", "s0"))
    assert junction["fixes"][0]["redrew"] == ["s1", "s2"]
    assert _corners(out, "s0")[1] == _corners(out, "s1")[0] == _corners(out, "s2")[0]

    table = _lines([(0, 0), (100, 0)], [(25, 2), (25, 40)], [(25, 20), (60, 20)])
    _answer, _settings, out = _mended(tmp_path, table, _snap("s1", "s0"))
    assert _corners(out, "s2") == _corners(table, "s2") and _parts(out) == 1

    twice = _lines([(0, 0), (100, 0)], [(0, 1), (99, 1)], [(99, 1), (99, 40)], [(30, 1), (30, 40)], [(60, 1), (60, -20)])
    answer, _settings, out = _mended(tmp_path, twice, _remove("s1", "s0"))
    assert (answer["fixes"][0]["redrew"], answer["fixes"][0]["removed"]) == (["s2", "s3", "s4"], ["s1"])
    assert _parts(out) == 1 and set(answer["after"]["counts"].values()) == {0}


def test_an_end_that_went_past_a_line_comes_back_onto_it(tmp_path):
    """By less than the tolerance, which a check tells as a crossing: a split
    would leave a stub."""
    answer, _settings, out = _mended(tmp_path, _lines([(0, 0), (100, 0)], [(25, -2), (25, 40)]), _snap("s1", "s0"))

    assert (answer["before"]["counts"]["crossing"], answer["after"]["counts"]["crossing"]) == (1, 0)
    assert _corners(out, "s1")[0] == _corners(out, "s0")[1]


def test_the_snaps_a_check_asks_for_draw_no_line_twice(tmp_path):
    """The first line goes 2.2 m past the connection that joins it to the one
    beside it, and a snap of its end would lay it over the connection: a check
    names the third line's end alone, 1.8 m short of the fourth's."""
    table = _lines(
        [(0, 0), (50, 0), (52.2, 0)], [(50, 0), (50, 0.5)], [(50, 0.5), (90, 0.5), (90, 40)], [(0, 0), (0, 40), (88.2, 40)])
    ends = [one for one in _checked(tmp_path, table)["problems"] if one["kind"] == "end"]
    answer, _settings, _out = _mended(tmp_path, table, *[_snap(one["line"], one["to"]) for one in ends])

    assert answer["before"]["counts"]["duplicate"] == answer["after"]["counts"]["duplicate"] == 0
    assert set(answer["after"]["counts"].values()) == {0}
    assert [made["redrew"] for made in answer["fixes"]] == [["s2"]]


def test_each_fix_is_made_on_the_lines_as_the_one_before_leaves_them(tmp_path):
    """A line cut before is found by its part nearest the place, what a fix
    before did is left out, and a line one removed is named with it."""
    table = _lines([(0, 0), (100, 0)], [(60, -20), (60, 40)], [(90, 2), (90, 40)], [(5, 0.8), (55, 0.8)])
    gone = _remove("s3", "s0")
    answer, _settings, _out = _mended(tmp_path, table, _split("s1", "s0"), _snap("s2", "s0"), _split("s0", "s1"), gone, gone)

    assert [(made["n"], made["on"]) for made in answer["fixes"]] == [(1, []), (2, ["new-12"]), (4, [])]
    assert answer["fixes"][0]["added"] == [{"id": "new-11", "of": "s1"}, {"id": "new-12", "of": "s0"}]
    assert answer["leftOut"] == [{"n": 3, **_split("s0", "s1")}, {"n": 5, **gone}]
    assert _unfit(tmp_path, table, gone, _snap("s2", "s3")) == [{"n": 2, **_snap("s2", "s3"), "why": "gone", "id": "s3", "by": 1}]


def test_a_fix_writes_what_the_maps_own_tools_write(tmp_path):
    """Split's two edits for each line and Remove's one, but for their labels
    and the new ids, and an end where a drawn line's would snap to a corner."""
    from utk_curio.sandbox.util import network_tools

    table = _lines(STREET, [(50, -30), (50, 40)], [(98, 1), (98, 40)], [(300, 0), (310, 0)], crs="EPSG:4326", f_type=["sidewalk"] * 4)
    lines = {
        feature["properties"]["segment_id"]: {
            "id": feature["properties"]["segment_id"], "geometry": feature["geometry"],
            "values": {"note": "private", "f_type": "sidewalk"},
        } for feature in _features(table)["features"]
    }
    answer, _settings, _out = _mended(
        tmp_path, table, _split("s1", "s0"), _snap("s2", "s0"), _remove("s3", shorter_than=20))
    split, snap, removal = answer["edits"]

    corner = lines["s0"]["geometry"]["coordinates"][1]
    mouse = network_tools.split_edits(lines["s0"], network_tools.nearest_place(lines["s0"]["geometry"], corner), "new-12")
    assert split[2:] == [{name: value for name, value in edit.items() if name != "label"} for edit in mouse]
    before, after = network_tools.split_line(
        lines["s1"]["geometry"], network_tools.nearest_place(lines["s1"]["geometry"], corner), corner)
    assert split[:2] == [
        {"op": "geometry", "ids": ["s1"], "geometry": before},
        {"op": "add", "id": "new-11", "geometry": after, "values": lines["s1"]["values"]},
    ]
    end, *rest = lines["s2"]["geometry"]["coordinates"]
    last = lines["s0"]["geometry"]["coordinates"][-1]
    drawn = network_tools.snap_ends([(end, last), *((point, None) for point in rest)])
    assert snap == [{"op": "geometry", "ids": ["s2"], "geometry": {"type": "LineString", "coordinates": drawn}}]
    assert removal == [{"op": "remove", "ids": ["s3"]}]


def test_the_part_of_a_line_that_is_cut_keeps_its_values(tmp_path):
    """A date as a date, its column still one, and the length of the whole
    line; a column of lists, which an edit cannot hold, is named and left."""
    import pandas as pd

    dates = pd.to_datetime(["2024-05-01", "2024-05-02"])
    table = _lines([(0, 0), (100, 0)], [(25, -20), (25, 40)], surveyed=dates, width=[1.5, 2.5], tags=[["a"], ["b", "c"]], length_m=[100.0, 60.0])
    answer, _settings, out = _mended(tmp_path, table, _split("s1", "s0"))

    assert answer["columnsLeft"] == ["tags"]
    assert out["surveyed"].dtype == table["surveyed"].dtype
    rows = out.set_index("segment_id")
    for new, of in (("new-11", "s1"), ("new-12", "s0")):
        assert all(rows.loc[new, column] == rows.loc[of, column] for column in ("note", "surveyed", "width", "length_m"))
        assert rows.loc[new, "tags"] is None


@pytest.mark.parametrize("ids, there, new", [
    pytest.param([3, 7], [], [18, 19], id="numbers"),
    pytest.param([3, 7], [20], [31, 32], id="numbers-with-an-add"),
    pytest.param(["a", "new-12"], [], ["new-11", "new-13"], id="texts"),
    pytest.param(["a", "b"], ["new-1", "new-4"], ["new-13", "new-14"], id="texts-with-adds"),
])
def test_a_new_line_leaves_ten_ids_for_a_split_on_its_way(tmp_path, ids, there, new):
    """The mouse gives the first of them, counted on the code before. An add
    on the list keeps its id, switched off or named after its layer too."""
    table = _lines([(0, 0), (100, 0)], [(25, -20), (25, 40)], ids=ids)
    shape = _shape(_line((0, 0), (0, 40)), UTM)
    adds = [{"op": "add", "id": line, "geometry": shape, "enabled": False, **({"layer": "input_0"} if k else {})} for k, line in enumerate(there)]

    answer, settings, _out = _mended(tmp_path, table, _split(ids[1], ids[0]), editor=_editor(*adds, layer="input_0"))
    assert [added["id"] for added in answer["fixes"][0]["added"]] == new
    assert settings["edits"][:len(adds)] == adds


#: A street, what meets it in a way no fix mends, and a part of two lines.
BROKEN = [
    STREET, [(25, 2), (25, 40)], [(25, 0), (25, -40)], [(50, 0), (50, -40)], [(70, -5), (70, 40)], [(80, 9), (80, 40)],
    [(10, 40), (10, 60)], [(0, 1), (49, 1)], [(30, 100), (90, 100)], [(90, 100), (90, 160)],
]


@pytest.mark.parametrize("asked, why", [
    pytest.param(_snap("s99", "s0"), {"why": "no-line", "id": "s99"}, id="no-line"),
    pytest.param(_snap("s0", "s0"), {"why": "same-line"}, id="same-line"),
    pytest.param(_snap("s3", "s0"), {"why": "already"}, id="a-snap-of-lines-joined"),
    pytest.param(_join("s3", "s0"), {"why": "already"}, id="a-join-of-lines-joined"),
    pytest.param(_split("s3", "s0"), {"why": "already"}, id="a-split-of-lines-joined"),
    pytest.param(_snap("s4", "s0"), {"why": "meets"}, id="a-snap-of-lines-that-cross"),
    pytest.param(_join("s4", "s0"), {"why": "meets"}, id="a-join-of-lines-that-cross"),
    pytest.param(_snap("s5", "s0"), {"why": "too-far", "metres": 9.0, "reach": 3}, id="a-snap-too-far"),
    pytest.param(_join("s6", "s0"), {"why": "too-far", "metres": 40.0, "reach": 15}, id="a-join-too-far"),
    pytest.param({"fix": "snap", "to": "s5"}, {"why": "no-end-on-it"}, id="no-end-on-it"),
    pytest.param(_split("s1", "s0"), {"why": "do-not-cross"}, id="a-split-of-lines-that-do-not-cross"),
    pytest.param(_remove("s3", "s0"), {"why": "not-a-duplicate", "within": 1.5}, id="no-duplicate"),
    pytest.param(_remove("s0", "s7"), {"why": "not-a-duplicate", "within": 1.5}, id="the-longer-of-two"),
    pytest.param(_remove("s0", shorter_than=200), {"why": "not-loose"}, id="the-longest-part"),
    pytest.param(_remove("s8", shorter_than=50), {"why": "too-long", "kind": "cut-off-part", "metres": 120.0, "lines": 2}, id="a-part-too-long"),
    pytest.param(_remove("s2", shorter_than=30), {"why": "too-long", "kind": "dead-end", "metres": 40.0, "lines": 1}, id="a-dead-end-too-long"),
])
def test_a_fix_that_does_not_fit_says_why(tmp_path, asked, why):
    assert _unfit(tmp_path, _lines(*BROKEN), asked) == [{"n": 1, **asked, **why}]


#: A line that starts at a corner of ``STREET`` and ends 6 cm from it, on the street beside that corner.
LOOP = [(50, 0), (50, -20), (30, -20), (49.947, -0.025)]


@pytest.mark.parametrize("lines, ends, asked", [
    pytest.param(BROKEN, "s2", {"fix": "snap", "to": "s2"}, id="a-snap-that-names-the-line-that-ends"),
    pytest.param(BROKEN, "s2", _snap("s0", "s2"), id="a-snap-of-the-line-ended-on"),
    pytest.param(BROKEN, "s2", _join("s0", "s2"), id="a-join-of-the-line-ended-on"),
    pytest.param(BROKEN, "s2", _split("s0", "s2"), id="a-split"),
    pytest.param(BROKEN, "s2", _split("s2", "s0"), id="a-split-the-other-way"),
    pytest.param([STREET, LOOP], "s1", {"fix": "snap", "to": "s1"}, id="a-loop-that-names-itself"),
    pytest.param([STREET, LOOP], "s1", _snap("s0", "s1"), id="a-loop-on-the-line-it-starts-from"),
])
def test_an_end_on_a_line_mended_the_wrong_way_round_says_which_line_takes_the_corner(tmp_path, lines, ends, asked):
    """``s0`` has no corner where the other line ends on it. The fix the refusal
    names gives it one, and leaves no end on a line."""
    table = _lines(*lines)
    assert _unfit(tmp_path, table, asked) == [{"n": 1, **asked, "why": "ends-on", "ends": ends, "id": "s0"}]

    answer, _settings, _out = _mended(tmp_path, table, {"fix": "snap", "to": "s0"})
    assert (answer["before"]["counts"]["touch"], answer["after"]["counts"]["touch"]) == (1, 0)
    assert answer["fixes"][0]["lines"] == [ends]


def test_an_end_on_a_line_that_shares_its_id_names_no_fix_that_would_be_refused(tmp_path):
    """An edit of ``twice`` would redraw both its lines, so a corner on one is
    none an agent can ask for."""
    chain = [[(k * 10, 0), ((k + 1) * 10, 0)] for k in range(40)]
    table = _lines(*chain, [(5, 0), (5, 40)], ids=["twice", "twice", *(f"a{k}" for k in range(39))])
    asked = {"fix": "snap", "to": "a38"}

    assert _unfit(tmp_path, table, asked) == [{"n": 1, **asked, "why": "no-end-on-it"}]


@pytest.mark.parametrize("lines, columns, asked, why", [
    pytest.param([ALONG, PAST], {"bridge": [None, "yes"]}, _split("s0", "s1"), "other-level", id="a-split"),
    pytest.param([ALONG, [(50, -2), (50, -40)]], {"bridge": ["yes", None]}, _snap("s1", "s0"), "other-level", id="a-snap"),
    pytest.param([ALONG, [(50, -9), (50, -40)]], {"bridge": ["yes", None]}, _join("s1", "s0"), "other-level", id="a-join"),
    pytest.param([ALONG, [(10, 0.5), (90, 0.5)]], {"tunnel": ["yes", None]}, _remove("s1", "s0"), "other-level", id="a-removal"),
    pytest.param([ALONG, [(50, 0), (50, -40)]], {"bridge": ["yes", None]}, {"fix": "snap", "to": "s0"}, "no-end-on-it",
                 id="a-corner-for-the-ends-on-it"),
])
def test_no_fix_joins_cuts_or_removes_a_line_for_one_on_another_level(tmp_path, lines, columns, asked, why):
    """Where the one passes over the other, or an end lies below its middle."""
    assert _unfit(tmp_path, _lines(*lines, **columns), asked) == [{"n": 1, **asked, "why": why}]


@pytest.mark.parametrize("asked, end", [(_snap, (52, -1)), (_join, (52, -9))], ids=["a-snap", "a-join"])
def test_an_end_lands_on_the_end_of_its_bridge_and_not_on_a_corner_nearer_it(tmp_path, asked, end):
    """The bridge has a corner 2 m from its end, and keeps the corners it has."""
    table = _lines([(50, 0), (52, 0), (100, 0)], [(52, -40), end], bridge=["yes", None])
    answer, _settings, out = _mended(tmp_path, table, asked("s1", "s0"))

    assert _corners(out, "s1")[-1] == _corners(table, "s0")[0]
    assert (_corners(out, "s0"), answer["after"]["counts"]["part"]) == (_corners(table, "s0"), 0)


def test_a_line_that_comes_back_to_the_end_of_its_bridge_lands_beside_it(tmp_path):
    """It starts there, and would lie on itself, there and back, with both its
    ends at that one."""
    table = _lines([(50, 0), (90, 0)], [(50, 0), (50, 10), (51, 0.5)], bridge=["yes", None])
    answer, _settings, out = _mended(tmp_path, table, _snap("s1", "s0"))

    assert _corners(out, "s1") == [pytest.approx(_at(*point), abs=1e-6) for point in ((50, 0), (50, 10), (51, 0))]
    assert set(answer["after"]["counts"].values()) == {0}


def test_a_bridge_that_starts_on_a_line_drawn_twice_starts_on_its_twin_once_that_goes(tmp_path):
    """Straight below its start, on the part of the street that lies there, and
    not at the end of a part nearest it, where a fix before cut the street."""
    table = _lines([(0, 0), (100, 0)], [(10, 1), (60, 1)], [(60, 1), (60, 40)], [(30, -20), (30, 20)], bridge=[None, None, "yes", None])
    answer, _settings, out = _mended(tmp_path, table, _split("s0", "s3"), _remove("s1", "s0"))

    assert _corners(out, "s2")[0] == _corners(out, "new-11")[1] == pytest.approx(_at(60, 0), abs=1e-6)
    assert set(answer["after"]["counts"].values()) == {0}


def test_the_parts_of_a_line_cut_on_its_bridge_stay_on_the_bridge(tmp_path):
    """For the fixes after it in the call, and for the check of what the node
    hands on: a street passes below one of them."""
    table = _lines(ALONG, [(30, -20), (30, 20)], [(70, -40), (70, 40)], bridge=["yes", "yes", None])
    cut, street = _split("s1", "s0"), _split("s2", "s0")
    answer, _settings, _out = _mended(tmp_path, table, cut)

    assert (answer["before"]["counts"]["crossing"], answer["after"]["counts"]["crossing"]) == (1, 0)
    assert _unfit(tmp_path, table, cut, street) == [{"n": 2, **street, "why": "other-level"}]


def test_a_check_finds_nothing_more_once_each_place_it_names_is_mended(tmp_path):
    """A bridge passes over an avenue of two lines, one of which lacks 2 m below
    it; a ramp stops short of the bridge; and a tunnel starts at a corner of two
    streets and passes below one of them."""
    table = _lines(
        [(0, 0), (200, 0)], [(100, -10), (100, 10)], [(100, -60), (100, -11.5)], [(100, 10), (100, 60)],
        [(20, 40), (180, 40)], [(20, 0), (20, 40)], [(65, 40.8), (95, 40.8)], [(20, 40), (20, 60), (60, 60), (60, 20)],
        [(0, 0), (0, -5), (99, -5)], [(101, -5), (200, -5), (200, 0)],
        bridge=[None, "yes", *[None] * 8], tunnel=[*[None] * 7, "yes", None, None])
    check = _checked(tmp_path, table)
    assert _counted(check) == ({"end": 2, "crossing": 1, "touch": 1, "duplicate": 1}, (2, 0, 0, ["bridge", "tunnel"]))

    fixes = [{
        "end": lambda one: _snap(one["line"], one["to"]), "crossing": lambda one: _split(one["line"], one["to"]),
        "touch": lambda one: {"fix": "snap", "to": one["line"]}, "duplicate": lambda one: _remove(one["line"], one["to"]),
    }[one["kind"]](one) for one in check["problems"]]
    _answer, _settings, out = _mended(tmp_path, table, *fixes)

    # The bridge now passes over both lines of the avenue.
    assert _counted(_checked(tmp_path, out)) == ({}, (3, 0, 0, ["bridge", "tunnel"]))
    assert _parts(out) == 1


def test_one_fix_that_does_not_fit_refuses_the_call_with_every_reason(tmp_path):
    """The one that fits is not named, nor made."""
    found = _unfit(tmp_path, _lines(*BROKEN), _snap("s3", "s0"), _snap("s1", "s0"), _snap("s99", "s0"))

    assert [(misfit["n"], misfit["why"]) for misfit in found] == [(1, "already"), (3, "no-line")]


def test_a_line_that_shares_its_id_is_not_touched(tmp_path):
    """An edit names a line by its id alone, so it would redraw both. A number
    past what the node's code holds is no id it can name."""
    chain = [[(k * 10, 0), ((k + 1) * 10, 0)] for k in range(40)]
    table = _lines(*chain, [(5, 2), (5, 40)], ids=["twice", "twice", *(f"a{k}" for k in range(39))])
    assert _unfit(tmp_path, table, _snap("a38", "twice")) == [
        {"n": 1, **_snap("a38", "twice"), "why": "shared-id", "id": "twice", "count": 2}]

    huge = _lines([(0, 0), (100, 0)], [(25, 2), (25, 40)], ids=[2 ** 60, 1])
    assert _unfit(tmp_path, huge, _snap(1, 2 ** 60)) == [{"n": 1, **_snap(1, 2 ** 60), "why": "id-too-large", "id": 2 ** 60}]


def test_a_line_of_several_pieces_is_not_cut(tmp_path):
    """As the mouse cuts none. Its ends are snapped as any line's."""
    table = _table([_line((0, 0), (100, 0)), _pieces([(25, 2), (25, 40)], [(60, -30), (60, 40)])], crs=UTM)

    assert _unfit(tmp_path, table, _split("s0", "s1")) == [
        {"n": 1, **_split("s0", "s1"), "why": "several-pieces", "id": "s1", "pieces": 2}]
    _answer, _settings, out = _mended(tmp_path, table, _snap("s1", "s0"))
    assert out.geometry.geom_type.tolist() == ["LineString", "MultiLineString"]
    assert _corners(out, "s1")[0] == _corners(out, "s0")[1] and _corners(out, "s1")[1:] == _corners(table, "s1")[1:]


def test_no_call_leaves_more_parts_than_there_were(tmp_path):
    """Of two lines drawn alike the agent removes the one a third line meets,
    which does not reach the other."""
    table = _lines([(0, 0), (60, 0)], [(0, 0.8), (60, 0.8)], [(25, -30), (30, 0.4), (35, -30)], [(0, 0), (0, -40)], [(60, 0.8), (60, 300)])

    assert _refused(tmp_path, table, _fix_ask([_remove("s0", "s1")]), editor=_editor()) == (
        422, "cuts-off", {"lines": ["s2"], "count": 1})
    answer, _settings, _out = _mended(tmp_path, table, _remove("s1", "s0"))
    assert answer["after"]["counts"]["part"] == 0


def test_no_call_takes_apart_lines_that_are_joined(tmp_path):
    """Three streets share their corners with the shorter of two lines drawn
    alike and only cross the longer, so without it none is joined to another,
    where a check, for which a crossing joins, finds no more parts."""
    streets = [[(x, -y), (x, 0.8), (x, 40)] for x, y in ((30, 40), (60, 30), (90, 20))]
    table = _lines([(0, 0), (120, 0)], [(2, 0.8), (30, 0.8), (60, 0.8), (90, 0.8), (118, 0.8)], *streets)
    copy, splits = _remove("s1", "s0"), [_split(street, "s0") for street in ("s2", "s3", "s4")]

    assert _refused(tmp_path, table, _fix_ask([copy]), editor=_editor()) == (422, "cuts-off", {"lines": ["s3", "s4"], "count": 2})
    for fixes in ([*splits, copy], [copy, *splits]):
        answer, _settings, out = _mended(tmp_path, table, *fixes)
        assert _parts(out) == 1 and set(answer["after"]["counts"].values()) == {0}


def test_an_agent_removes_a_tenth_of_a_network_or_three_lines_over_all_its_calls(tmp_path):
    """Its own removals are those its name labels, on the node's list still and
    switched on; a person's do not count. A tenth of a long network is more
    lines."""
    stubs = [[(x, 0), (x, 9)] for x in (10, 20, 30, 40, 60)]
    table, fixes = _lines(STREET, *stubs), [_remove(f"s{k}", shorter_than=10) for k in range(1, 6)]
    too_much = (422, "removes-too-much", {"percent": 25, "most": 10, "lines": 4, "mostLines": 3})
    assert _refused(tmp_path, table, _fix_ask(fixes[:4]), editor=_editor()) == too_much

    _answer, settings, _out = _mended(tmp_path, table, *fixes[:2])
    mine, two = {"settings": settings, "circles": 1}, fixes[2:4]
    assert _refused(tmp_path, table, _fix_ask(two), editor=mine) == too_much
    assert _mended(tmp_path, table, two[0], editor=mine)[0]["after"]["lines"] == 3
    for changed, left in (({"label": "Removed by hand"}, 2), ({"label": f"{BY}s, dead end"}, 2), ({"enabled": False}, 4)):
        others = {**settings, "edits": [{**edit, **changed} for edit in settings["edits"]]}
        assert _ask(tmp_path, table, _fix_ask(two), editor={"settings": others, "circles": 1})["after"]["lines"] == left

    long = _lines([(0, 0), (400, 0)], *stubs)
    assert _mended(tmp_path, long, *fixes[:4])[0]["after"]["lines"] == 2


def test_a_fix_names_lines_by_the_column_the_nodes_edits_do(tmp_path):
    """One column tells a layer's features apart in the node's code. While it
    holds no edit of the layer, the call's own takes its place."""
    table = _lines([(0, 0), (100, 0)], [(25, 2), (25, 40)], osm=[1, 2])
    editor = _editor({"op": "remove", "ids": [9]}, key="osm")

    assert _refused(tmp_path, table, _fix_ask([_snap("s1", "s0")], key="segment_id"), editor=editor) == (
        400, "other-key", {"key": "segment_id", "editorKey": "osm"})
    assert _ask(tmp_path, table, _fix_ask([_snap(2, 1)]), editor=editor)["key"] == "osm"
    _answer, settings, _out = _mended(tmp_path, table, _snap("s1", "s0"), editor=_editor(key="osm"), ask={"key": "segment_id"})
    assert settings["key"] == "segment_id"


def test_edits_the_nodes_own_function_would_not_make_are_refused(tmp_path):
    """The node knows a line by the id it came with, which an edit renamed."""
    renamed = {"op": "set", "ids": ["s1"], "column": "segment_id", "value": "Elm"}
    table = _lines([(0, 0), (100, 0)], [(25, 2), (25, 40)])

    assert _refused(tmp_path, table, _fix_ask([_snap("Elm", "s0")]), editor=_editor(renamed)) == (422, "not-applied", {"skipped": 1})


def test_a_fix_is_written_on_the_layer_the_check_read(tmp_path):
    """By the name the node's own edits give it: a circle's among several, a
    record's own, and one the node made, with the system each is in."""
    streets, tiles = _table(), _table(crs=UTM)
    chips = [{"table": f"input_{k}", "selects": "segment_id"} for k in (0, 1)]
    first = {"op": "set", "ids": ["s0"], "column": "note", "value": "mine"}
    both = {"slots": (0, 1), "one_table": (True, True), "layers": chips}
    answer, settings, out = _mended(
        tmp_path, [streets, tiles], _snap("s1", "s2"), editor=_editor(first, circles=2, layer="input_0"), ask={"layer": "input_1"}, **both)
    assert answer["editor"] == {"layer": "input_1", "key": "segment_id", "crs": UTM, "made": False}
    assert (settings["layer"], settings["keys"], [edit.get("layer") for edit in settings["edits"]]) == (
        "input_0", {"input_1": "segment_id"}, [None, "input_1", "input_1"])
    assert [len(layer["data"]["features"]) for layer in out["data"]] == [4, 4]

    records = [{"name": "walks", "type": "polylines", "geojson": _features(_table())}]
    kept = json.dumps(records)
    answer, settings, _out = _mended(tmp_path, records, _snap("s1", "s2"), one_table=(False,), layers=[{"table": "walks", "selects": "segment_id"}])
    assert (answer["editor"]["layer"], answer["editor"]["crs"], settings["layer"]) == ("walks", "EPSG:4326", "walks")
    assert json.dumps(records) == kept

    drawn = [{"op": "add", "id": k + 1, "layer": "paths", "geometry": _shape(line), "crs": "EPSG:4326"} for k, line in enumerate(_streets())]
    made = {"settings": {"edits": drawn, "newLayers": [{"name": "paths", "geometry": "LineString", "properties": []}]}, "circles": 1}
    answer, settings, _out = _mended(tmp_path, _table(), _snap(2, 3), editor=made, layers=[{"table": "paths"}])
    assert answer["editor"] == {"layer": "paths", "key": "id", "crs": "EPSG:4326", "made": True}
    assert {edit["layer"] for edit in settings["edits"]} == {"paths"} and "layer" not in settings


def _names_itself(name, shown):
    """The streets as a table that names itself, as a Python node returns one,
    or as an Autark node then hands it on, by the name *shown*."""
    from utk_curio.sandbox.util.stored_inputs import keep_layer_identity

    table = _table()
    table.__dict__["metadata"] = {"name": name, "layerType": "polylines"}
    return keep_layer_identity(table, {"layerName": shown})


@pytest.mark.parametrize("tables, written, shown, how", [
    pytest.param(("input_0", "input_1"), "input_1", (None, None), {}, id="one-input"),
    pytest.param(("input_1", "input_1_1"), "input_1", (None, None), {"place": 1, "several": True}, id="into-a-maps-second-circle"),
    pytest.param(("input_0", "input_1", "input_1_1"), "input_1_1", (None, None), {"slots": (0, 1)}, id="on-one-of-two-circles"),
    pytest.param(("lanes", "paths"), "paths", ("lanes", "paths"), {}, id="from-an-autark-node"),
])
def test_a_fix_is_written_under_the_name_the_nodes_own_map_shows(tmp_path, tables, written, shown, how):
    """No map shows the name a table gives itself, so one draws nothing of
    edits under it before a run. An ask may call the layer by it all the
    same."""
    value, several = [_names_itself("walks", shown[0]), _names_itself("trails", shown[1])], "slots" in how
    how = {**how, "one_table": (True, False) if several else (False,), "editor": _editor(circles=2 if several else 1),
           "layers": [{"table": table, "selects": "segment_id"} for table in tables]}
    value = [_table(), value] if several else value

    for asked in (tables[-1], "trails"):
        answer, settings, _out = _mended(tmp_path, value, _snap("s1", "s2"), ask={"layer": asked}, **how)
        assert (answer["layer"], answer["editor"]["layer"], settings["layer"]) == (tables[-1], written, written)


def test_a_map_after_a_run_reads_a_layer_by_the_name_the_nodes_map_showed_it_by(tmp_path, workspace):
    """And by its place, and the name it gives itself, as it does with none.
    A table of that very name goes before it."""
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    handed_on = edit_features([_names_itself("walks", "lanes"), _names_itself("trails", "paths")], [])
    out = load_from_duckdb(_stored(handed_on), session_id="mine")
    for table in ("lanes", "input_0", "walks"):
        answer = _checked(tmp_path, out, one_table=(False,), layers=[{"table": table, "selects": "segment_id"}])
        assert (answer["layer"], answer["lines"]) == (table, 4)
    lanes = [{"name": "lanes", "type": "polylines", "geojson": _features(_table(_streets()[:2]))}]
    both = {"slots": (0, 1), "one_table": (False, False), "layers": [{"table": "lanes", "selects": "segment_id"}]}
    assert _checked(tmp_path, [out, lanes], **both)["lines"] == 2


def test_each_number_is_the_lines_of_that_circle_whatever_a_node_above_called_them(tmp_path):
    """A node that changed its ``input_0`` in place hands it on so. On the
    second circle of a map that is the first one's number, so its lines go by
    ``input_1`` and by both, and by the name they came with where no other
    table of the map has it."""
    def handed_on(**lines):
        return [{"name": name, "type": "polylines", "geojson": _features(_table(_streets()[:count]))} for name, count in lines.items()]

    def found(value, table, **how):
        answer = _checked(tmp_path, value, layers=[{"table": table, "selects": "segment_id"}], **how)
        return answer["layer"], answer["lines"]

    both = {"slots": (0, 1), "one_table": (False, False)}
    value = [handed_on(pieces=2), handed_on(input_0=4)]
    assert [found(value, table, **both) for table in ("input_0", "input_1", "input_1_input_0", "pieces")] == [
        ("input_0", 2), ("input_1", 4), ("input_1_input_0", 4), ("pieces", 2)]
    value = [handed_on(pieces=2), handed_on(input_0=4, input_1=3, paths=2)]
    assert [found(value, table, **both) for table in ("input_0", "input_1_input_0", "input_1")] == [
        ("input_0", 2), ("input_1_input_0", 4), ("input_1", 3)]
    value = [handed_on(pieces=2, paths=3), handed_on(input_0=4)]
    assert [found(value, table, **both) for table in ("input_0", "input_1")] == [("input_0", 4), ("input_1", 4)]
    # On a node's only circle, all it brings keeps its names.
    assert found(handed_on(input_1=4, paths=2), "input_1", one_table=(False,)) == ("input_1", 4)


def test_a_map_editors_layers_on_a_maps_circle_leave_the_others_their_numbers(tmp_path):
    """A Map Editor of two circles calls their tables ``input_0`` and
    ``input_1``. Which of those is another circle's on the map it feeds goes by
    how many circles that has (``among``)."""
    def found(table, **how):
        answer = _checked(tmp_path, [_table(), _table(_streets()[:3])], slots=(0, 1), one_table=(True, True), several=True,
                          editor=_editor(circles=2), layers=[{"table": table, "selects": "segment_id"}], **how)
        return answer["layer"], answer["lines"]

    second, first = {"place": 1, "among": 2}, {"place": 0, "among": 2}
    assert [found(table, **second) for table in ("input_1_input_0", "input_1")] == [("input_1_input_0", 4), ("input_1", 3)]
    assert [found(table, **first) for table in ("input_0", "input_0_input_1")] == [("input_0", 4), ("input_0_input_1", 3)]


def test_a_layer_is_read_by_the_name_a_map_showed_it_by_though_rows_go_on_under_it(tmp_path, workspace):
    """A Map Editor's map draws no rows, so the table after them on its second
    circle is ``input_1`` there. The rows go on under that name and the table
    as ``input_1_1``, and a map after the node, which draws no rows either,
    draws the table by both."""
    import pandas as pd

    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.parsers import load_from_duckdb
    from utk_curio.sandbox.util.stored_inputs import read_stored

    brought = [_table(_streets()[:2]), [pd.DataFrame({"count": [1]}), _table()]]
    handed_on = edit_features(brought, [], by_input=True)
    assert [layer["layerName"] for layer in handed_on["data"]] == ["input_0", "input_1", "input_1_1"]
    out = read_stored(load_from_duckdb(_stored(handed_on), session_id="mine"))
    for table in ("input_1", "input_1_1"):
        answer = _checked(tmp_path, out, one_table=(False,), layers=[{"table": table, "selects": "segment_id"}])
        assert (answer["layer"], answer["lines"]) == (table, 4)


def test_an_edit_under_the_name_a_layer_goes_on_under_is_one_of_the_layers(tmp_path):
    """A table after one with no shapes, on one of two circles, is ``input_1``
    on the node's map and goes on as ``input_1_1``. An edit under either is
    applied to it, so the column that edit tells the lines apart by is its."""
    import pandas as pd

    table = _lines([(0, 0), (100, 0)], [(25, 2), (25, 40)], osm=[1, 2])
    how = {"slots": (0, 1), "one_table": (True, False), "layers": [{"table": "input_1", "selects": "segment_id"}]}
    for name in ("input_1", "input_1_1"):
        editor = _editor({"op": "remove", "layer": name, "ids": [9]}, circles=2, key="osm")
        assert _refused(tmp_path, [_table(), [pd.DataFrame({"count": [1]}), table]], _fix_ask([_snap("s1", "s0")], key="segment_id"),
                        editor=editor, **how) == (400, "other-key", {"key": "segment_id", "editorKey": "osm"})


@pytest.mark.parametrize("brought, table, slots", [
    pytest.param(lambda dem: {"count": 3, "walks": _table(), "dem": dem}, "walks", (0,), id="in-a-dict"),
    pytest.param(lambda dem: (dem, _table()), "input_1", (0,), id="after-a-raster"),
    pytest.param(lambda dem: [(dem, _table()), dem], "input_0_1", (0, 1), id="on-one-of-two-circles"),
])
def test_a_network_beside_a_raster_or_a_number_is_checked_and_mended_as_the_nodes_run_reads_it(tmp_path, brought, table, slots):
    """By the name the node's own map gives it: a dict's key, or its place
    after the raster it came with."""
    how = {"slots": slots, "one_table": (False,) * len(slots), "layers": [{"table": table, "selects": "segment_id"}]}
    removed = {"op": "remove", "layer": table, "ids": ["s3"]}

    with contextlib.closing(_raster(tmp_path, "dem.tif", 2)) as dem:
        value, circles = brought(dem), len(slots)
        left = _checked(tmp_path, value, editor=_editor(removed, circles=circles), **how)
        assert (left["layer"], left["lines"], left["counts"]["end"]) == (table, 3, 1)
        answer, settings, _out = _mended(tmp_path, value, _snap("s1", "s2"), editor=_editor(circles=circles), **how)
        assert (answer["layer"], answer["editor"]["layer"], settings["layer"]) == (table, table, table)


@pytest.mark.parametrize("fix", [
    {}, {"fixes": []}, {"fixes": [_snap("s1", "s2")] * 51}, {"fixes": [_snap("s1", "s2")], "by": ""},
    {"fixes": [{**_snap("s1", "s2"), "at": [1, 2]}]}, {"fixes": [{"fix": "snap", "line": "s1"}]}, {"fixes": [{"fix": "weld", "to": "s1"}]},
    {"fixes": [{"fix": "snap", "to": True}]}, {"fixes": [{"fix": "snap", "to": ""}]}, {"fixes": [{"fix": "snap", "to": "s" * 257}]},
    {"fixes": [_remove("s1", shorter_than=201)]}, {"fixes": [_remove("s1", shorter_than="9")]}, {"fixes": ["snap"]},
    {"fixes": [_snap("s1", "s2")], "tolerance": 11},
])
def test_a_call_of_other_than_1_to_50_fixes_by_lines_and_metres_is_refused(tmp_path, fix):
    """No place, no condition and no code: a fix names lines, and a length."""
    assert _refused(tmp_path, _table(), {"fix": {"by": BY, **fix}}, editor=_editor())[:2] == (400, "bad-read")


def test_a_layer_no_map_editor_holds_is_not_mended(tmp_path):
    assert _refused(tmp_path, _table(), _fix_ask([_snap("s1", "s2")]))[:2] == (400, "bad-read")


# ── the route ────────────────────────────────────────────────────────────────

NETWORK = {"oneTable": [True], "editor": None, "layers": [CHIP], "check": {}}


def _stored(value, session="mine"):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, session_id=session)


def _post(name, network=NETWORK, *, session="mine", slots=(0,), data_type="geodataframe", **body):
    """What ``/network`` answers: its status, and its body as JSON."""
    from utk_curio.common.kept_sessions import SESSION_HEADER
    from utk_curio.sandbox.app import app

    response = app.test_client().post("/network", headers={SESSION_HEADER: session}, json={
        "file_path": name, "dataType": data_type, "input_slots": list(slots), "network": network, **body,
    })
    try:
        text = response.get_data(as_text=True)
        return response.status_code, json.loads(text) if response.is_json else text
    finally:
        response.close()


@pytest.fixture
def here(workspace, monkeypatch):
    """A sandbox whose isolation is off: its reads are made in its process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


@pytest.mark.parametrize("kept", ["in-the-store", "a-saved-output", "several", "a-stored-bundle"])
def test_the_route_reads_an_input_as_its_run_would(here, kept):
    """One stored output, one its dataflow saved, whose kind its file says,
    several circles' and a bundle a node stored."""
    table = _table()
    second = {**NETWORK, "layers": [{"table": "input_1", "selects": "segment_id"}]}
    if kept == "in-the-store":
        status, answer = _post(_stored(table))
    elif kept == "a-saved-output":
        name = "1700000000000_9e0d0b1f"
        saved = here / "saved" / f"{name}.parquet"
        saved.parent.mkdir()
        table.to_parquet(saved)
        status, answer = _post(name, saved_paths={name: {"path": str(saved)}})
    elif kept == "several":
        refs = [{"path": _stored(_table(_streets()[:2]))}, {"path": _stored(table)}]
        status, answer = _post(refs, {**second, "oneTable": [True, True]}, slots=(0, 1), data_type="outputs")
    else:
        refs = [{"path": _stored(_table(_streets()[:2]))}, {"path": _stored(table)}]
        bundle = _stored({"dataType": "outputs", "data": refs})
        status, answer = _post(bundle, {**second, "oneTable": [False]}, data_type="file")

    assert status == 200, answer
    assert (answer["lines"], answer["counts"]["end"]) == (4, 1)
    assert answer["problems"][0].get("notes") == {"s1": {"note": "private"}, "s2": {"note": "private"}}


def test_the_route_answers_a_refusal_with_its_code_and_what_it_names(here):
    """And reads no other session's output."""
    name = _stored(_table())

    status, answer = _post(name, {**NETWORK, "check": {"key": "nope"}})
    assert (status, answer["error"], answer["meta"]["columns"]) == (400, "no-key-column", ["segment_id"])
    status, answer = _post(name, session="another")
    assert (status, answer["error"]) == (404, "not-found")
    assert _post(name, None)[0] == 400


def _mending(*fixes, editor=None):
    """What the route is asked to make *fixes*."""
    return {"oneTable": [True], "editor": editor or _editor(), "layers": [CHIP], **_fix_ask(fixes)}


def test_the_route_answers_a_fix_with_its_edits_and_a_refusal_with_every_misfit(here):
    """Whole, since the agent asks again by what they name."""
    name = _stored(_table())

    status, answer = _post(name, _mending(_snap("s1", "s2")))
    assert status == 200, answer
    assert [(edit["op"], edit["ids"]) for edits in answer["edits"] for edit in edits] == [("geometry", ["s2"]), ("geometry", ["s1"])]
    status, answer = _post(name, _mending(_snap("s1", "s0"), _snap("s1", "s2"), _join("s9", "s2")))
    assert (status, answer["error"]) == (422, "misfit")
    assert answer["meta"] == {"fixes": [
        {"n": 1, **_snap("s1", "s0"), "why": "already"}, {"n": 3, **_join("s9", "s2"), "why": "no-line", "id": "s9"}]}


def _largest():
    """The largest network a check takes, 10,000 lines of 185,000 corners once
    400 edits are applied, 200 adds and 200 redraws, broken in each way."""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import LineString, mapping

    rng = np.random.default_rng(9)
    side, block = 70, 80.0

    def street(a, b, corners):
        share = np.linspace(0, 1, corners)[:, None]
        points = np.array(a) * (1 - share) + np.array(b) * share
        points[1:-1] += rng.normal(0, 0.4, (corners - 2, 2))
        return points

    ways = []
    for i in range(side):
        for j in range(side):
            if i + 1 < side:
                ways.append(((i, j), (i + 1, j)))
            if j + 1 < side:
                ways.append(((i, j), (i, j + 1)))
    lines = [street((a[0] * block, a[1] * block), (b[0] * block, b[1] * block), 18 + k % 2) for k, (a, b) in enumerate(ways)]
    for k in range(200):
        # 1.8 m short of the corner it comes to.
        way = lines[k * 7][0] - lines[k * 7][-1]
        lines[k * 7][-1] += way / np.hypot(*way) * 1.8
    for k in range(9_800 - len(lines)):
        x, y = rng.uniform(200, side * block - 300, 2)
        lines.append(street((x, y), (x + 90, y + 70), 18 + k % 2))
    turned = np.array([[math.cos(TURN), math.sin(TURN)], [-math.sin(TURN), math.cos(TURN)]])
    shapes = [LineString(points @ turned + [X0, Y0]) for points in lines]
    table = gpd.GeoDataFrame(
        {"segment_id": [f"seg-{k:08x}" for k in range(len(shapes))]}, geometry=shapes, crs=UTM,
    ).to_crs("EPSG:4326")
    edits = []
    for k in range(200):
        shape = json.loads(json.dumps(mapping(table.geometry.iloc[4_000 + k])))
        edits.append({"op": "add", "id": f"new-{k}", "geometry": shape, "values": {}, "crs": "EPSG:4326"})
        edits.append({"op": "geometry", "ids": [f"seg-{6_000 + k:08x}"], "geometry": shape, "crs": "EPSG:4326"})
    return table, edits


def test_the_largest_network_is_checked_in_a_process_of_its_own(read_children):
    """10,000 lines, 185,000 corners and 400 edits within a read's memory and
    time, and answered in a page the agent is given whole."""
    from utk_curio.sandbox.reads import networks

    table, edits = _largest()
    corners = sum(len(line.coords) for line in table.geometry) + sum(
        len(edit["geometry"]["coordinates"]) for edit in edits if edit["op"] == "add")
    assert (len(table) + 200, corners) == (networks.MOST_LINES, networks.MOST_CORNERS)

    status, answer = _post(_stored(table), {**NETWORK, "editor": _editor(*edits)})

    assert status == 200, answer
    assert read_children.reads() == ["map.network"], "no child made the check"
    assert (answer["lines"], answer["edits"], answer["editsUnmatched"]) == (networks.MOST_LINES, 400, 0)
    assert answer["counts"]["end"] >= 200 and answer["counts"]["duplicate"] == 400
    assert len(answer["problems"]) == networks.MOST_PROBLEMS and answer["next"] == networks.MOST_PROBLEMS + 1
    assert len(json.dumps(answer, ensure_ascii=False)) < 30_000


def test_50_fixes_of_the_largest_network_are_made_in_a_process_of_its_own(read_children):
    """Within a read's memory and the time a start gives it, as an agent asks
    them of a page of a check, with two snaps the check does not name: of ends
    that went past the line of a crossing by less than the tolerance. The snap
    mends the crossing too, so its split is left out."""
    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.reads import networks

    read_children.config.wall_timeout = supervisor.DEFAULT_WALL_TIMEOUT_SECONDS
    table, edits = _largest()
    name, editor = _stored(table), _editor(*edits)
    status, told = _post(name, {**NETWORK, "editor": editor, "check": {"from": 198}})
    assert status == 200, told
    asked = told["problems"][:networks.MOST_FIXES - 2]
    fixes = [(_snap if one["kind"] == "end" else _split)(one["line"], one["to"]) for one in asked]
    # The lines that end just past the first crossing and past the fourth.
    fixes[23:23] = [_snap(asked[at]["to"], asked[at]["line"]) for at in (23, 26)]

    status, answer = _post(name, _mending(*fixes, editor=editor))

    assert status == 200, answer
    assert read_children.reads() == ["map.network", "map.network"], "no child made the fixes"
    assert [made["kind"] for made in answer["fixes"]] == ["snap-end"] * 25 + ["split"] * 23
    assert [left["fix"] for left in answer["leftOut"]] == ["split"] * 2
    assert answer["after"]["counts"]["end"] == told["counts"]["end"] - 23
    assert answer["after"]["lines"] == networks.MOST_LINES + 2 * 23


def test_a_match_is_read_in_a_child(read_children, monkeypatch):
    """What a match answers with isolation on, made in one child, it answers
    with isolation off."""
    from utk_curio.sandbox.app import api

    name = _stored(_table())
    network = {**NETWORK, "match": {"field": "segment_id", "values": ["s1"]}}
    del network["check"]

    isolated = _post(name, network)
    monkeypatch.setattr(api, "_isolation_state", False)

    assert isolated == (200, {
        "field": "segment_id", "values": ["s1"], "missing": [], "missingCount": 0, "rows": 1, "layer": "input_0",
    }), isolated
    assert _post(name, network) == isolated
    assert read_children.reads() == ["map.network"], "no child made the match"


# ── every place of some kinds of problem ─────────────────────────────────────

#: The kinds a call may name, in the order a round takes their places.
FOUR = ["end", "touch", "crossing", "duplicate"]
#: A street, a line drawn twice with it, and one across them both.
TWICE = [[(0, 0), (20, 0), (60, 0), (100, 0)], [(20, 0), (20, 1.2), (60, 1.2), (60, 0)], [(40, -20), (40, 40)]]
#: A long line and, along its end, a short one, a closed one that begins and
#: ends where that one does, and one that starts there and runs inside it, with
#: a line between the tops of the first two and another drawn twice.
RING = [
    [(0, -37), (0, 23)], [(-1, 18.7), (-1, 23)],
    [(-1, 18.7), (-0.4, 18.7), (-0.3, 6.9), (-2, 6.9), (-2.1, 18.7), (-1, 18.7)], [(-1, 18.7), (-1.1, 9)],
    [(-1, 23), (0, 23)], [(0.8, -30), (0.8, -10)],
]


def _every(folder, table, *kinds, left=(), editor=None, **ask):
    """``(answer, settings, out)`` of a call that asks for every place of
    *kinds* but those *left*, as :func:`_mended` gives a call's fixes, once
    its numbers add up."""
    labels = {kind: f"{BY}, {kind}" for kind in ("snap-end", "corner", "split", "near-duplicate")}
    answer, settings, out = _mended(
        folder, table, editor=editor, ask={"kinds": list(kinds), "left": list(left), "labels": labels, **ask})
    _add_up(answer, kinds)
    return answer, settings, out


def _add_up(answer, kinds):
    """Each place the first check found, and each that came up since, is
    mended, left, not mended or waiting, and the last three are what the check
    after the fixes finds. No fix mends less than a place, and those that were
    left and that another's fix mended had none of their own."""
    told, before, after, fixes = answer["byKinds"], answer["before"], answer["after"], answer["fixes"]
    still = told["left"] + told["notMended"] + told["waiting"]
    assert told["found"] == sum(before["counts"][kind] for kind in kinds)
    assert told["found"] + told["cameUp"] == told["mended"] + still
    assert still == sum(after["counts"][kind] for kind in kinds)
    assert len(fixes) + len(told["leftMended"]) <= told["mended"] and len(told["why"]) == min(told["notMended"], 8)
    assert [made["n"] for made in fixes] == list(range(1, len(fixes) + 1))
    more, fewer = (sum(len(made[what]) for made in fixes) for what in ("added", "removed"))
    assert before["lines"] + more - fewer == after["lines"]


def _numbers(answer):
    """How many places a call by kinds found, those that came up, those mended,
    left, not mended and waiting."""
    return [answer["byKinds"][name] for name in ("found", "cameUp", "mended", "left", "notMended", "waiting")]


def _by_ids(folder, table):
    """*table* once an agent mended it by ids: the fix of each place a check
    finds in one call, those that do not fit taken out of it, then a check
    again, until it finds none."""
    from utk_curio.sandbox.reads import ReadRefused

    def asked(kind, line, to=None):
        if kind == "touch":
            return {"fix": "snap", "to": line}
        return {"end": _snap, "crossing": _split, "duplicate": _remove}[kind](line, to)

    editor, out = _editor(), table
    while fixes := [asked(kind, one["line"], one.get("to")) for kind in FOUR
                    for one in _checked(folder, table, editor=editor)["problems"] if one["kind"] == kind]:
        try:
            _answer, settings, out = _mended(folder, table, *fixes, editor=editor)
        except ReadRefused as refused:
            unfit = {one["n"] for one in refused.meta["fixes"]}
            fit = [fix for number, fix in enumerate(fixes, start=1) if number not in unfit]
            _answer, settings, out = _mended(folder, table, *fit, editor=editor)
        editor = {"settings": settings, "circles": 1}
    return out


@pytest.mark.parametrize("crs", ["EPSG:4326", UTM])
@pytest.mark.parametrize("lines", [
    pytest.param(_unsound, id="each-kind"),
    pytest.param(lambda: [_line(*points) for points in (
        [(0, 0), (100, 0)], [(10, 1.2), (60, 1.2)], [(20, 2.4), (50, 2.4)], [(30, -20), (30, 40)])], id="in-two-rounds"),
])
def test_one_call_by_kinds_leaves_the_lines_that_calls_by_ids_leave(tmp_path, lines, crs):
    """To the last digit of every corner."""
    table = _table(lines(), crs=crs)

    answer, _settings, out = _every(tmp_path, table, *FOUR)

    assert sorted(out.geometry.to_wkb()) == sorted(_by_ids(tmp_path, table).geometry.to_wkb())
    assert [answer["after"]["counts"][kind] for kind in FOUR] == [0] * 4


@pytest.mark.parametrize("kind, did", [
    ("end", ["snap-end"] * 2), ("touch", ["corner"]), ("crossing", ["split"] * 2), ("duplicate", ["near-duplicate"])])
def test_a_kind_asked_alone_has_its_places_mended_and_no_other(tmp_path, kind, did):
    answer, _settings, _out = _every(tmp_path, _table(_unsound()), kind)

    assert [made["kind"] for made in answer["fixes"]] == did
    assert answer["after"]["counts"] == {**answer["before"]["counts"], kind: 0}


@pytest.mark.parametrize("entry, now", [(["s1", "s0"], ["s1", "new-11"]), (["s1"], ["s1"])], ids=["by-both-its-lines", "by-one"])
def test_a_place_left_stays_once_another_fix_cut_its_line(tmp_path, entry, now):
    """The end is near a part of the street with an id of its own by then, and
    the answer gives the entry back by the ids its lines have."""
    table = _lines([(0, 0), (100, 0)], [(80, 2), (80, 40)], [(30, -20), (30, 40)])

    answer, settings, _out = _every(tmp_path, table, "end", "crossing", left=[entry])

    assert ([made["kind"] for made in answer["fixes"]], _numbers(answer)) == (["split"], [2, 0, 1, 1, 0, 0])
    [still] = _checked(tmp_path, table, editor={"settings": settings, "circles": 1})["problems"]
    assert (still["kind"], still["line"], still["to"]) == ("end", "s1", "new-11")
    assert answer["byKinds"]["stay"] == [[0, now]]
    assert _numbers(_every(tmp_path, table, "end", "crossing")[0]) == [2, 0, 2, 0, 0, 0]


def test_a_place_left_stays_in_the_next_call_by_the_ids_the_first_one_gives_back(tmp_path, monkeypatch):
    """The first call stops once it cut the street, whose crossing with the
    last line, one the user asked to leave, is on a part with an id of its own
    then. By the ids that call was given, the next one mends it."""
    from utk_curio.sandbox.reads import networks

    table, left = _lines([(0, 0), (100, 0)], *([(x, -20), (x, 20)] for x in (30, 50, 80))), [["s0", "s3"]]
    with monkeypatch.context() as patched:
        patched.setattr(networks, "MOST_BY_KINDS", 1)
        first, settings, _out = _every(tmp_path, table, "crossing", left=left)
    assert (_numbers(first), first["byKinds"]["stay"]) == ([3, 0, 1, 1, 0, 1], [[0, ["new-11", "s3"]]])
    held = {"settings": settings, "circles": 1}

    again, settings, _out = _every(
        tmp_path, table, "crossing", left=[lines for _at, lines in first["byKinds"]["stay"]], editor=held)

    assert (_numbers(again), again["byKinds"]["unfit"]) == ([2, 0, 1, 1, 0, 0], [])
    [still] = _checked(tmp_path, table, editor={"settings": settings, "circles": 1})["problems"]
    assert (still["kind"], still["line"], still["to"]) == ("crossing", "s3", "new-14")
    assert again["byKinds"]["stay"] == [[0, ["new-14", "s3"]]]
    old, _settings, _out = _every(tmp_path, table, "crossing", left=left, editor=held)
    assert (_numbers(old), old["byKinds"]["unfit"]) == ([2, 0, 2, 0, 0, 0], [0])


@pytest.mark.parametrize("lines, numbers, rows", [
    pytest.param([[(-30, -9), (-20, 0), (100, 0)], [(5, 1), (15, 1)], [(-40, 11), (-30, 2), (50, 2), (60, 11)], [(20, -30), (20, 30)]],
                 [3, 0, 2, 1, 0, 0], [["s1", "s2"]], id="the-shorter-beside-another-line-then"),
    pytest.param([[(-30, -9), (-20, 0), (100, 0)], [(30, -1), (40, -1)], [(-30, -9), (-20, 1), (20, 1), (30, 9)], [(18, -30), (18, 30)]],
                 [3, 1, 2, 2, 0, 0], [["s0", "s2"], ["s1", "new-11"]], id="the-longer-drawn-twice-with-a-third-line-then"),
])
def test_two_lines_left_as_drawn_twice_both_stay_whatever_they_run_beside_once_others_are_cut(tmp_path, lines, numbers, rows):
    """The last line cuts the street and the one along it. A check names the
    short line beside the longest part there is then, and the street's first
    part beside the other line's. The next call takes them as this one says."""
    table = _lines(*lines)

    answer, settings, _out = _every(tmp_path, table, *FOUR, left=[["s1", "s0"]])

    assert ([made["kind"] for made in answer["fixes"]], _numbers(answer)) == (["split", "split"], numbers)
    assert (answer["byKinds"]["stay"], answer["byKinds"]["leftMended"]) == ([[0, ids] for ids in rows], [])
    again, _settings, out = _every(tmp_path, table, *FOUR, left=rows, editor={"settings": settings, "circles": 1})
    assert (again["fixes"], _numbers(again)) == ([], [len(rows), 0, 0, len(rows), 0, 0])
    assert again["byKinds"]["stay"] == list(map(list, enumerate(rows)))
    assert {"s0", "s1"} < set(out["segment_id"])


@pytest.mark.parametrize("lines, entry, did, numbers, row", [
    pytest.param([[(0, 0), (100, 0)], [(100, 0), (100, 80)], [(102, -1), (140, -40)], [(30, -30), (30, 30)]],
                 ["s2", "s0"], "split", [2, 0, 1, 1, 0, 0], ["s2", "s1"], id="once-the-one-it-was-named-by-is-cut"),
    pytest.param([[(99, 1.5), (60, 40)], [(0, 0), (100, 0)], [(102, -1), (140, -40)]],
                 ["s2", "s1"], "snap-end", [3, 0, 2, 1, 0, 0], ["s2", "s0"], id="once-an-earlier-line-ends-there-too"),
])
def test_an_end_left_beside_the_corner_of_two_lines_stays_whichever_of_them_a_check_names(
        tmp_path, lines, entry, did, numbers, row):
    """Both are as near, and a check names the first, the part of a cut line
    being the last. The next call takes the place as this one says."""
    table = _lines(*lines)

    answer, settings, _out = _every(tmp_path, table, *FOUR, left=[entry])

    assert ([made["kind"] for made in answer["fixes"]], _numbers(answer)) == ([did], numbers)
    assert (answer["byKinds"]["stay"], answer["byKinds"]["leftMended"]) == ([[0, row]], [])
    again, _settings, _out = _every(tmp_path, table, *FOUR, left=[row], editor={"settings": settings, "circles": 1})
    assert (again["fixes"], _numbers(again), again["byKinds"]["stay"]) == ([], [1, 0, 0, 1, 0, 0], [[0, row]])


def test_a_place_left_that_the_fix_of_another_mends_is_told_as_mended_and_not_as_left(tmp_path):
    """The short line goes, drawn twice with the one that crosses the street,
    and the end that lay on it moves onto the corner that one has there. The
    street gets a corner at that end, and so shares it with both."""
    table = _lines([(0, 0), (100, 0)], [(50, -30), (50, 0), (50, 30)], [(50.5, 0.3), (50.5, 6)], [(50.5, 0.3), (80, 20)])

    answer, _settings, _out = _every(tmp_path, table, *FOUR, left=[["s1", "s0"]])

    assert ([made["kind"] for made in answer["fixes"]], _numbers(answer)) == (["near-duplicate", "corner"], [2, 1, 3, 0, 0, 0])
    told = answer["byKinds"]
    assert (told["leftMended"], told["stay"], told["unfit"]) == ([["s0", "s1"]], [], [])


def test_an_entry_of_one_line_keeps_its_other_places_once_one_of_them_is_gone(tmp_path):
    """The second line starts on the street, and the third crosses that. A cut
    leaves the second's first part drawn twice with the third, so it goes. The
    place that went with it is told by the line that ended there too."""
    table = _lines([(0, 0), (100, 0)], [(50, 0), (50, 40), (90, 60)], [(51, -20), (51, 22), (95, 40)], [(30, 20), (70, 20)],
                   [(100, 0), (100, 20), (70, 20)])

    answer, _settings, _out = _every(tmp_path, table, *FOUR, left=[["s0"]])

    before, after = (answer[then]["counts"] for then in ("before", "after"))
    assert ([before["crossing"], before["touch"]], [after["crossing"], after["touch"]]) == ([3, 1], [1, 0])
    told = answer["byKinds"]
    assert (told["stay"], told["leftMended"], _numbers(answer)) == ([[0, ["s0"]]], [["s0", "s1"]], [4, 2, 5, 1, 0, 0])


@pytest.mark.parametrize("lines, entry, was, now, rows", [
    pytest.param([[(0, 0), (100, 0)], [(30, 1), (70, 1)], [(50, -30), (50, 0.5)]], ["s1", "s0"], "duplicate", {"end": 2},
                 [["s1", "s0"], ["s1", "new-11"]], id="drawn-twice-and-then-short-of-two-parts"),
    pytest.param([[(0, 0), (100, 0)], [(20, 0), (40, 0.8), (60, 0.8), (60, 40)], [(50, 12), (70, -10)]], ["s0"], "touch",
                 {"crossing": 1, "duplicate": 1}, [["s0"]], id="ended-on-and-then-drawn-twice"),
])
def test_a_place_left_whose_kind_the_fixes_change_is_still_left(tmp_path, lines, entry, was, now, rows):
    """A cut of the street leaves the short line along neither part, each of its
    ends short of one. Or a cut of the line that starts on the street leaves
    the part of it that runs along that; the last line crosses the street
    too, a second place of the one line named."""
    answer, _settings, _out = _every(tmp_path, _lines(*lines), *FOUR, left=[entry])

    assert answer["before"]["counts"][was] == 1
    assert {kind: count for kind, count in answer["after"]["counts"].items() if count} == now
    assert _numbers(answer) == [3, 1, 2, 2, 0, 0]
    assert (answer["byKinds"]["stay"], answer["byKinds"]["leftMended"]) == ([[0, ids] for ids in rows], [])


def test_a_place_left_comes_back_once_where_its_lines_are_in_a_part_cut_off_too(tmp_path):
    """The longest line is far from the three others."""
    table = _lines([(0, 0), (100, 0)], [(20, -30), (20, 30)], [(60, -30), (60, 30)], [(-400, -400), (2000, -400)])

    answer, _settings, _out = _every(tmp_path, table, "crossing", left=[["s0", "s2"]])

    assert (answer["after"]["counts"]["part"], _numbers(answer)) == (1, [2, 0, 1, 1, 0, 0])
    assert answer["byKinds"]["stay"] == [[0, ["new-11", "s2"]]]


def test_an_entry_of_left_comes_back_once_for_each_set_of_ids_and_not_once_its_place_is_gone(tmp_path):
    """The second line crosses the street twice, on either side of the third,
    where the street is cut. The last line's end is short of one alone, whose
    own end moves away."""
    table = _lines([(0, 0), (100, 0)], [(20, -10), (20, 10), (80, 10), (80, -10)], [(50, -20), (50, 5)],
                   [(200, 0), (300, 0)], [(250, 1.5), (230, 40)], [(252, 3.2), (280, 40), (300, 0)])

    answer, _settings, _out = _every(tmp_path, table, "end", "crossing", left=[["s0", "s1"], ["s5", "s4"], ["nowhere"]])

    assert ([made["kind"] for made in answer["fixes"]], _numbers(answer)) == (["snap-end", "split"], [5, 0, 3, 2, 0, 0])
    assert answer["byKinds"]["stay"] == [[0, ["s0", "s1"]], [0, ["new-11", "s1"]]]
    assert (answer["byKinds"]["leftMended"], answer["byKinds"]["unfit"]) == ([["s5", "s4"]], [2])


def test_an_entry_of_left_that_names_no_place_is_told_by_its_place_in_the_list(tmp_path):
    """One may name a part, by a line of it, and a place of a kind the call
    does not ask for. An entry names a place when each of its lines is one of
    its own. The others come back as they were given, since no fix cut a line
    of theirs."""
    left = [["s3", "s9"], ["s8"], ["s7", "s2"], ["s5", "s0"], ["nowhere"], ["s1"]]

    answer, _settings, _out = _every(tmp_path, _table(_unsound()), "end", left=left)

    assert answer["byKinds"]["unfit"] == [0, 4]
    assert answer["byKinds"]["stay"] == [[at, left[at]] for at in (1, 2, 3, 5)]
    assert _numbers(answer) == [2, 0, 1, 1, 0, 0]


def test_a_place_that_does_not_fit_stays_with_its_reason_and_the_others_are_mended(tmp_path):
    """The street's two first lines share an id, and one that crosses it is of
    two pieces. The snap of a line whose both ends stop short mends the two."""
    street = [_line((k * 10, 0), ((k + 1) * 10, 0)) for k in range(40)]
    others = [_line((5, 2), (5, 40)), _line((201, 2), (205, 20), (209, 2)), _line((305, 1.8), (305, 40)),
              _pieces([(105, -20), (105, 20)], [(105, 30), (105, 60)])]
    ids = ["twice", "twice", *(f"a{k}" for k in range(2, 40)), "near", "both", "one", "across"]

    answer, _settings, _out = _every(tmp_path, _table([*street, *others], crs=UTM, ids=ids), *FOUR)

    assert [(made["line"], made["to"]) for made in answer["fixes"]] == [("both", "a20"), ("one", "a30")]
    assert _numbers(answer) == [5, 0, 3, 0, 2, 0]
    assert [{name: value for name, value in one.items() if name != "n"} for one in answer["byKinds"]["why"]] == [
        {**_snap("near", "twice"), "why": "shared-id", "id": "twice", "count": 2},
        {**_split("a10", "across"), "why": "several-pieces", "id": "across", "pieces": 2}]


def test_a_place_that_does_not_fit_is_named_by_the_ids_its_lines_have_when_the_call_stops(tmp_path, monkeypatch):
    """The line of two pieces is looked at before the cut that gives the part
    of the street it crosses an id of its own. A call that leaves it by the
    ids of its reason finds the place."""
    from utk_curio.sandbox.reads import networks

    table = _table([_line((0, 0), (100, 0)), _pieces([(80, -20), (80, 20)], [(80, 30), (80, 60)]), _line((30, -20), (30, 20)),
                    _line((50, -20), (50, 20))], crs=UTM)
    monkeypatch.setattr(networks, "MOST_BY_KINDS", 1)

    answer, settings, _out = _every(tmp_path, table, "crossing")

    assert ([made["to"] for made in answer["fixes"]], _numbers(answer)) == (["s2"], [3, 0, 1, 0, 1, 1])
    [why] = answer["byKinds"]["why"]
    assert (why["why"], {why["line"], why["to"]}) == ("several-pieces", {"s1", "new-11"})
    left, held = [[why["line"], why["to"]]], {"settings": settings, "circles": 1}
    assert _numbers(_every(tmp_path, table, "crossing", left=left, editor=held)[0]) == [2, 0, 1, 1, 0, 0]


def test_a_place_that_does_not_fit_in_a_round_and_is_gone_after_it_needed_no_fix(tmp_path):
    """The first line's end moves onto the street, and the second's, which was
    short of that one alone, is too far from it then."""
    table = _lines([(0, 0), (100, 0)], [(50, 1.5), (30, 40)], [(52, 3.2), (80, 40), (100, 0)])
    assert _unfit(tmp_path, table, _snap("s1", "s0"), _snap("s2", "s1")) == [
        {"n": 2, **_snap("s2", "s1"), "why": "too-far", "metres": 3.3, "reach": 3}]

    answer, _settings, _out = _every(tmp_path, table, *FOUR)

    assert (len(answer["fixes"]), _numbers(answer), answer["byKinds"]["why"]) == (1, [2, 0, 2, 0, 0, 0], [])


def test_a_part_of_a_line_that_a_later_round_cuts_keeps_the_lines_values(tmp_path):
    """Once the street is cut, no part of it runs along the whole of its
    double, whose crossing the check names then: of the part of the line
    across that the first round made. Numbers and new ids go on."""
    table = _lines(*TWICE, width=[1.5, 2.5, 3.5])

    answer, _settings, out = _every(tmp_path, table, "end", "crossing", "touch")

    assert _numbers(answer) == [1, 1, 2, 0, 0, 0]
    assert [made["added"] for made in answer["fixes"]] == [
        [{"id": "new-11", "of": "s0"}, {"id": "new-12", "of": "s2"}], [{"id": "new-13", "of": "s1"}, {"id": "new-14", "of": "new-12"}]]
    widths = dict(zip(out["segment_id"], out["width"]))
    assert widths == {"s0": 1.5, "s1": 2.5, "s2": 3.5, "new-11": 1.5, "new-12": 3.5, "new-13": 2.5, "new-14": 3.5}


def test_lines_drawn_twice_past_the_most_an_agent_removes_stay(tmp_path):
    """The rule of a call by ids: over all its calls, three lines or a tenth of
    the network."""
    doubles = [[(x, 0.8), (x + 15, 0.8)] for x in (3, 23, 43, 63, 83)]
    table = _lines(STREET, *doubles)
    too_much = {"why": "removes-too-much", "percent": 35, "most": 10, "lines": 4, "mostLines": 3}

    answer, settings, _out = _every(tmp_path, table, "duplicate")

    assert ([made["line"] for made in answer["fixes"]], _numbers(answer)) == (["s1", "s2", "s3"], [5, 0, 3, 0, 2, 0])
    assert answer["byKinds"]["why"] == [{**_remove(line, "s0"), **too_much} for line in ("s4", "s5")]
    again, _settings, _out = _every(tmp_path, table, "duplicate", editor={"settings": settings, "circles": 1})
    assert (again["fixes"], again["byKinds"]["why"]) == ([], answer["byKinds"]["why"])
    assert _numbers(_every(tmp_path, _lines([(0, 0), (900, 0)], *doubles), "duplicate")[0]) == [5, 0, 5, 0, 0, 0]


def test_the_one_fix_that_would_cut_lines_off_is_left_out(tmp_path):
    """The short line's removal moves the end of the line inside, and leaves
    the closed one, which has no end to move, joined to nothing. A check still
    takes the two for one line drawn twice."""
    table, copies = _lines(*RING), [_remove(line, "s0") for line in ("s1", "s3", "s5")]
    assert _refused(tmp_path, table, _fix_ask(copies), editor=_editor()) == (422, "cuts-off", {"lines": ["s2"], "count": 1})

    answer, _settings, out = _every(tmp_path, table, *FOUR)

    assert ([made["line"] for made in answer["fixes"]], _numbers(answer)) == (["s3", "s5"], [3, 0, 2, 0, 1, 0])
    assert answer["byKinds"]["why"] == [{**copies[0], "why": "cuts-off", "lines": ["s2"], "count": 1}]
    assert _parts(out) == 1


def test_a_call_that_stops_at_places_it_cannot_mend_goes_on_once_those_are_left(tmp_path):
    """Twelve such rings: each ends a round, and a call makes ten. The same
    call again stops at the same ten, and one that leaves those its answer
    names mends the others."""
    street = [(-2000, -37), *((100 * k, -37) for k in range(12))]
    table = _lines(street, *([(x + 100 * k, y) for x, y in line] for k in range(12) for line in RING))

    answer, settings, _out = _every(tmp_path, table, "duplicate")
    assert (_numbers(answer), answer["byKinds"]["setAside"]) == ([36, 0, 18, 0, 10, 8], 10)

    held = {"settings": settings, "circles": 1}
    answer = _ask(tmp_path, table, _fix_ask([], kinds=["duplicate"]), editor=held)
    assert (answer["fixes"], _numbers(answer)) == ([], [18, 0, 0, 0, 10, 8])
    left = [[one["line"], one["to"]] for one in answer["byKinds"]["why"]]
    assert _numbers(_every(tmp_path, table, "duplicate", left=left, editor=held)[0]) == [18, 0, 6, 8, 4, 0]


def test_a_place_that_ended_no_round_is_not_counted_among_those_that_did(tmp_path, monkeypatch):
    """A call of one round. The street's cut leaves another of its double, and
    the line of two pieces, which cannot be cut, held nothing up. In the ring
    the fixes after the one that would cut lines off wait."""
    from utk_curio.sandbox.reads import networks

    monkeypatch.setattr(networks, "MOST_ROUNDS", 1)
    streets = _table([*(_line(*points) for points in TWICE), _pieces([(80, -20), (80, 20)], [(80, 30), (80, 60)])], crs=UTM)

    answer = _ask(tmp_path, streets, _fix_ask([], kinds=["crossing"]), editor=_editor())
    assert (_numbers(answer), answer["byKinds"]["setAside"]) == ([2, 1, 1, 0, 1, 1], 0)
    answer = _ask(tmp_path, _lines(*RING), _fix_ask([], kinds=["duplicate"]), editor=_editor())
    assert (_numbers(answer), answer["byKinds"]["setAside"]) == ([3, 0, 0, 0, 1, 2], 1)


def _comb(teeth):
    """A street of short lines, each with a sidewalk that ends 1.8 m short of it."""
    return _lines(*([(k * 10, 0), ((k + 1) * 10, 0)] for k in range(teeth)), *([(k * 10 + 5, 1.8), (k * 10 + 5, 40)] for k in range(teeth)))


def test_a_call_by_kinds_stops_at_250_fixes_and_the_next_one_goes_on(tmp_path):
    table = _comb(260)

    answer, settings, _out = _every(tmp_path, table, *FOUR)

    assert (len(answer["fixes"]), _numbers(answer), answer["byKinds"]["full"]) == (250, [260, 0, 250, 0, 0, 10], False)
    answer, _settings, _out = _every(tmp_path, table, *FOUR, editor={"settings": settings, "circles": 1})
    assert _numbers(answer) == [10, 0, 10, 0, 0, 0]


def test_a_call_by_kinds_stops_before_the_nodes_code_is_full(tmp_path):
    """At the last fix the characters its caller has room for hold, what the
    node holds already counted. The same call again makes none, and one with
    more room, as another Map Editor has, goes on."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code

    table, most, a_fix = _comb(20), 5_000, 600

    answer, settings, _out = _every(tmp_path, table, *FOUR, most=most)

    assert most - a_fix < len(edit_features_code(settings, 1, [])) <= most
    done, waits = len(answer["fixes"]), 20 - len(answer["fixes"])
    assert (_numbers(answer), answer["byKinds"]["full"]) == ([20, 0, done, 0, 0, waits], True)
    held = {"settings": settings, "circles": 1}
    answer, _settings, _out = _every(tmp_path, table, *FOUR, most=most, editor=held)
    assert (_numbers(answer), answer["byKinds"]["full"]) == ([waits, 0, 0, 0, 0, waits], True)
    assert _numbers(_every(tmp_path, table, *FOUR, most=4 * most, editor=held)[0]) == [waits, 0, waits, 0, 0, 0]


def test_a_fix_that_would_cut_lines_off_takes_no_room_in_the_nodes_code(tmp_path):
    """The code has no room for all three removals, as many as go where the
    closed line is not there. The first would cut it off, so it is not made,
    and the two after it are."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code

    others = {f"s{at}": line for at, line in enumerate(RING) if at != 2}
    _answer, settings, _out = _mended(
        tmp_path, _lines(*others.values(), ids=list(others)), *(_remove(line, "s0") for line in ("s1", "s3", "s5")))
    room = len(edit_features_code(settings, 1, [])) - 1

    answer, _settings, _out = _every(tmp_path, _lines(*RING), "duplicate", most=room)

    assert ([made["line"] for made in answer["fixes"]], _numbers(answer)) == (["s3", "s5"], [3, 0, 2, 0, 1, 0])
    assert answer["byKinds"]["full"] is False


def test_the_places_of_a_call_that_has_every_sort_of_them_add_up(tmp_path):
    """The two ends of ``s2`` take one snap, which draws it twice with the
    street: that came up, and waits, since the code has no room for the last
    fix. ``s3`` is left, and ``s4``, of two pieces, cannot be cut."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code

    lines = [[(0, 0), (100, 0)], [(10, 1.2), (60, 1.2)], [(20, 2.4), (50, 2.4)], [(80, 1.8), (80, 40)]]
    table = _table([*(_line(*points) for points in lines), _pieces([(5, -20), (5, 20)], [(5, 30), (5, 60)])], crs=UTM)

    answer, settings, _out = _every(tmp_path, table, *FOUR, left=[["s3", "s0"]])
    assert (len(answer["fixes"]), _numbers(answer)) == (3, [5, 1, 4, 1, 1, 0])

    room = len(edit_features_code(settings, 1, [])) - 1
    answer, _settings, _out = _every(tmp_path, table, *FOUR, left=[["s3", "s0"]], most=room)
    assert (len(answer["fixes"]), _numbers(answer), answer["byKinds"]["full"]) == (2, [5, 1, 3, 1, 1, 1], True)


@pytest.mark.parametrize("lines, numbers", [
    pytest.param(_sound, [0] * 6, id="no-place"),
    pytest.param(lambda: [_line((0, 0), (100, 0)), _pieces([(60, -30), (60, 40)], [(60, 50), (60, 90)])], [1, 0, 0, 0, 1, 0],
                 id="none-that-fits"),
])
def test_kinds_with_nothing_to_mend_change_nothing(tmp_path, lines, numbers):
    answer = _ask(tmp_path, _table(lines(), crs=UTM), _fix_ask([], kinds=FOUR), editor=_editor())

    _add_up(answer, FOUR)
    assert (_numbers(answer), answer["fixes"], answer["edits"]) == (numbers, [], [])
    assert answer["after"] == answer["before"]


@pytest.mark.parametrize("ask", [
    {"kinds": []}, {"kinds": ["part"]}, {"kinds": ["end", "part"]}, {"kinds": ["end", "end"]}, {"kinds": "end"}, {"kinds": None},
    {"kinds": [["end"]]}, {"kinds": ["end"], "fixes": [_snap("s1", "s2")]}, {"kinds": ["end"], "by": ""},
])
def test_a_call_by_other_than_some_of_the_four_kinds_each_once_is_refused(tmp_path, ask):
    assert _refused(tmp_path, _table(), {"fix": {"by": BY, **ask}}, editor=_editor())[:2] == (400, "bad-read")


def test_250_fixes_of_the_largest_network_by_kinds_are_made_in_a_process_of_its_own(read_children):
    """Within a read's memory and the time a start gives it: its ends, two
    corners, and as many of its crossings as a call takes after them."""
    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.reads import networks

    read_children.config.wall_timeout = supervisor.DEFAULT_WALL_TIMEOUT_SECONDS
    table, edits = _largest()
    network = {"oneTable": [True], "editor": _editor(*edits), "layers": [CHIP], **_fix_ask([], kinds=FOUR)}

    status, answer = _post(_stored(table), network)

    assert status == 200, answer
    assert read_children.reads() == ["map.network"], "no child made the fixes"
    _add_up(answer, FOUR)
    assert len(answer["fixes"]) == networks.MOST_BY_KINDS == 250
    assert answer["byKinds"]["waiting"] > 0 and answer["after"]["counts"]["end"] == 0


def test_the_rounds_of_a_call_by_kinds_keep_the_level_of_each_line(tmp_path):
    """The bridge, its double and the line across them are cut in two rounds,
    and the two streets below them in neither."""
    table = _lines(*TWICE, [(50, -30), (50, 30)], [(80, -30), (80, 30)], bridge=["yes"] * 3 + [None] * 2)

    answer, _settings, out = _every(tmp_path, table, "end", "crossing", "touch")

    assert [[one["of"] for one in made["added"]] for made in answer["fixes"]] == [["s0", "s2"], ["s1", "new-12"]]
    assert _counted(_checked(tmp_path, out)) == ({"duplicate": 2, "part": 2}, (2, 0, 0, ["bridge"]))
