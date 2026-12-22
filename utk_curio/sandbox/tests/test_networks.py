"""Where the lines a map draws do not join: the read ``map.network``, through
its route ``/network``, which ``network.check`` and ``view.select`` ask.

- **The geometry** (``util/network_check.py``) on small made networks in metres
  around a place in Chicago, turned so that no line runs along an axis: each
  kind of problem, none in a sound network, and the same ones in degrees, in
  two Mercator systems, in UTM and in a state plane.
- **The read** (``reads/networks.py``): the layers a map draws from its input by
  the names a tab gives them, the Map Editor's edits applied as its node
  applies them, the column that tells the lines apart, the pages of an answer
  and each refusal; and the features a selection names.
- **Its bounds**: the largest network a check takes, with 400 edits, in a
  process of its own.
"""
from __future__ import annotations

import json
import math

import pytest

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
        [[(0, 0), (50, 0)], [(0, 0.5), (49, 0.5)], [(0, -0.5), (48, -0.5)], [(50, 0), (50, 40)]],
        [("duplicate", 1, 0), ("duplicate", 2, 0)], 0, id="of-three-alike-the-longest-stays"),
    pytest.param(
        [[(0, 0), (50, 0), (90, 0)], [(50, 60), (50, 1.8), (50, 1.8)]],
        [("end", 1, 0)], 0, id="an-end-written-twice-stops-short"),
    pytest.param(
        [[(0, 0), (90, 0)], [(50, 60), (50, 0), (50, 0)]],
        [("touch", 0, [1])], 0, id="an-end-written-twice-lies-on-another"),
])
def test_lines_that_meet_in_an_odd_way(lines, told, open_ends):
    """What is one place on the ground is one problem, and a short line that
    comes from another, or goes past it, is not short of it. An open end at
    the edge of these small areas is not counted."""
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
    """*lines* as a table in *crs*, each with an id and a private note."""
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


def _ask(folder, value, network, *, slots=(0,), one_table=(True,), layers=(CHIP,), editor=None, place=0, several=False):
    """What the read answers of a node's input *value*."""
    from utk_curio.sandbox.reads import networks

    return networks.answered(value, {
        "slots": list(slots), "dataType": "outputs" if len(slots) > 1 else "", "oneTable": list(one_table),
        "editor": editor, "place": place, "several": several, "layers": None if layers is None else list(layers),
        **network,
    }, str(folder))


def _checked(folder, value, *, ask=None, **how):
    return _ask(folder, value, {"check": ask or {}}, **how)


def _refused(folder, value, network, **how):
    """``(status, code, meta)`` of the read's refusal."""
    from utk_curio.sandbox.reads import ReadRefused

    with pytest.raises(ReadRefused) as refused:
        _ask(folder, value, network, **how)
    return refused.value.status, refused.value.code, refused.value.meta


def test_a_check_answers_ids_numbers_kinds_and_places_alone(tmp_path):
    """Everyone in the dataflow reads the chat, so the answer holds no other
    column of the data."""
    answer = _checked(tmp_path, _table())

    assert answer == {
        "layer": "input_0", "key": "segment_id", "selects": "segment_id", "edits": 0, "editsUnmatched": 0,
        "tolerance": 3, "lines": 4, "linesInProblems": 2, "sharedIds": 0,
        "counts": {"end": 1, "crossing": 0, "touch": 0, "duplicate": 0, "part": 0}, "openEnds": 0, "next": None,
        "problems": [{
            "n": 1, "kind": "end", "line": "s1", "to": "s2", "metres": 1.8,
            "at": pytest.approx(_lonlat(100, 98.2), abs=1e-6),
        }],
        "card": {"beside": 1.5, "parts": []},
    }
    assert "private" not in json.dumps(_checked(tmp_path, _table(_unsound()))) and "note" not in json.dumps(answer)


def test_each_kind_names_its_lines_by_their_ids(tmp_path):
    answer = _checked(tmp_path, _table(_unsound()))

    told = [{k: v for k, v in problem.items() if k not in ("n", "at")} for problem in answer["problems"]]
    assert [problem["n"] for problem in answer["problems"]] == list(range(1, 8))
    assert told == [
        {"kind": "end", "line": "s1", "to": "s2", "metres": 1.8},
        {"kind": "end", "line": "s10", "to": "s11", "metres": 2.0},
        {"kind": "crossing", "line": "s0", "to": "s5"},
        {"kind": "crossing", "line": "s2", "to": "s5"},
        {"kind": "touch", "line": "s0", "lines": ["s3", "s4"], "count": 2},
        {"kind": "duplicate", "line": "s6", "to": "s2", "metres": 0.6},
        {"kind": "part", "line": "s7", "lines": ["s7", "s8"], "count": 2, "length": 70, "to": "s2", "gap": 223.6,
         "atEdge": True},
    ]
    assert answer["counts"] == {"end": 2, "crossing": 2, "touch": 1, "duplicate": 1, "part": 1}
    assert (answer["linesInProblems"], answer["openEnds"]) == (11, 5)
    assert answer["card"] == {"beside": 1.5, "parts": [2]}
    assert _checked(tmp_path, _table(), ask={"tolerance": 1})["card"]["beside"] == 0.5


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


def test_an_answer_stops_before_it_is_cut(tmp_path):
    """Ids of 200 characters fill an answer before 100 problems do, and a part
    of many lines lists as many as fit beside its count."""
    from utk_curio.sandbox.reads import networks

    teeth = [_line((k * 10, 0), (k * 10, 50)) for k in range(120)]
    chain = [_line((k * 10, 300), ((k + 1) * 10, 300)) for k in range(60)]
    street = _line((0, 52), (1200, 52))
    table = _table([*teeth, street, *chain], ids=[f"{k:0>200}" for k in range(181)])

    answer = _checked(tmp_path, table)
    assert 1 < len(answer["problems"]) < networks.MOST_PROBLEMS
    assert answer["next"] == answer["problems"][-1]["n"] + 1
    assert len(json.dumps(answer, ensure_ascii=False)) < 30_000
    (part,) = _checked(tmp_path, table, ask={"kind": "part"})["problems"]
    assert part["count"] == 60 and 1 < len(part["lines"]) < 60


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


@pytest.mark.parametrize("network", [
    {}, {"check": {}, "match": {"field": "segment_id", "values": ["s1"]}}, {"check": {"tolerance": 0.4}},
    {"check": {"tolerance": 11}}, {"check": {"tolerance": "3"}}, {"check": {"kind": "gap"}}, {"check": {"from": 0}},
    {"check": {"from": True}},
])
def test_an_ask_that_is_not_one_check_or_match_is_refused(tmp_path, network):
    assert _refused(tmp_path, _table(), network)[:2] == (400, "bad-read")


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


def test_the_route_answers_a_refusal_with_its_code_and_what_it_names(here):
    """And reads no other session's output."""
    name = _stored(_table())

    status, answer = _post(name, {**NETWORK, "check": {"key": "nope"}})
    assert (status, answer["error"], answer["meta"]["columns"]) == (400, "no-key-column", ["segment_id"])
    status, answer = _post(name, session="another")
    assert (status, answer["error"]) == (404, "not-found")
    assert _post(name, None)[0] == 400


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
