"""A change a package's tool makes of the lines a map draws, in the sandbox.

- **The edits it gives** (``util/line_edits.py``, the ask ``edits`` of
  ``map.network``): each is of a line of the layer as the edits before it leave
  them, a line that is a part of another keeps that one's values, and the Map
  Editor's own function makes of them the lines they say.
- **The rows it selects** (the ask ``rows``): by the values the map selects its
  lines by.
- **What its function is handed** of the Map Editor (``util/tool_calls.py``):
  ids for new lines, the room its list has, the lines without what the agent
  took out before, and what the tool did for the message so far.
- **What it may answer** (``util/tool_answers.py``): one kind of change, each
  part of it checked.

``test_networks.py`` holds the same rules for ``network.fix``, which shares
them.
"""
from __future__ import annotations

import json
import time

import pytest

from .test_networks import (
    CHIP,
    NETWORK,
    UTM,
    _ask,
    _editor,
    _largest,
    _line,
    _lines,
    _pieces,
    _post,
    _refused,
    _shape,
    _stored,
    _streets,
    _table,
)
from .test_package_tools import MAP, _answer, _call, _modules, _refusal, folder  # noqa: F401 - a fixture


def _redraw(line_id, *points, crs="EPSG:4326"):
    return {"op": "geometry", "ids": [line_id], "geometry": _shape(_line(*points), crs)}


def _add(line_id, *points, crs="EPSG:4326", **more):
    return {"op": "add", "id": line_id, "geometry": _shape(_line(*points), crs), **more}


def _remove(*ids):
    return {"op": "remove", "ids": list(ids)}


def _worked_out(tmp_path, table, *changes, editor=None, ask=None, **how):
    """What the read answers of *changes*, the edits of each."""
    return _ask(tmp_path, table, {"edits": {"changes": list(changes), **(ask or {})}}, editor=editor or _editor(), **how)


# ── the edits ────────────────────────────────────────────────────────────────

def test_the_edits_come_back_as_the_nodes_code_takes_them(tmp_path):
    """By change, in their order, with what the node calls the layer. A line
    that is a part of another has that one's values, but for a column of lists,
    which an edit cannot hold; one that is a part of none has none."""
    from utk_curio.sandbox.util import feature_edits, feature_edits_code

    table = _table(width=[1.5, 2, 3, 4], tags=[["a"]] * 4)
    cut = [_redraw("s0", (0, 0), (50, 0)), _add("new-11", (50, 0), (200, 0), **{"from": "s0"})]
    drawn, gone = _add("new-12", (0, 50), (90, 50)), _remove("s2", "s3")

    answer = _worked_out(tmp_path, table, cut, [drawn, gone])

    of = {"note": "private", "width": 1.5}
    assert answer == {
        "layer": "input_0", "key": "segment_id", "columnsLeft": ["tags"],
        "editor": {"layer": "input_0", "key": "segment_id", "crs": "EPSG:4326", "made": False},
        "edits": [[cut[0], {**{name: value for name, value in cut[1].items() if name != "from"}, "values": of}], [drawn, gone]]}
    settings = feature_edits_code.settings_with(
        _editor()["settings"], [edit for its in answer["edits"] for edit in its], **answer["editor"])
    out = feature_edits.edit_features(
        table, settings["edits"], key=settings["key"], layer=settings["layer"], keys=settings["keys"], crs=settings["crs"])
    assert out["segment_id"].tolist() == ["s0", "s1", "new-11", "new-12"]
    assert out["width"].tolist()[:3] == [1.5, 2, 1.5] and out["width"].isna().tolist()[3]


def test_each_edit_is_of_the_lines_as_those_before_it_leave_them(tmp_path):
    """A line one change adds is redrawn and taken out by those after it."""
    added, redrawn = _add("new-1", (0, 50), (90, 50)), _redraw("new-1", (0, 60), (90, 60))

    answer = _worked_out(tmp_path, _table(), [added], [redrawn], [_remove("new-1", "s1")])

    assert answer["edits"] == [[added], [redrawn], [_remove("new-1", "s1")]]


def test_a_shape_is_in_the_coordinate_system_of_the_layer(tmp_path):
    """The node's code says which, beside the shape."""
    metres = _lines([(0, 0), (90, 0)], [(0, 9), (90, 9)])
    redrawn, added = _redraw("s0", (0, 0), (50, 0), crs=UTM), _add("new-1", (50, 0), (90, 0), crs=UTM)

    answer = _worked_out(tmp_path, metres, [redrawn, added])

    assert (answer["editor"]["crs"], answer["edits"]) == (UTM, [[redrawn, added]])


def test_a_line_of_several_pieces_is_redrawn_whole(tmp_path):
    pieces = _table([_line((0, 0), (90, 0)), _pieces([(0, 9), (40, 9)], [(50, 9), (90, 9)])])
    shape = _shape(_pieces([(0, 20), (40, 20)], [(50, 20), (90, 20)]))

    assert _worked_out(tmp_path, pieces, [{"op": "geometry", "ids": ["s1"], "geometry": shape}])["edits"][0][0]["geometry"] == shape


def _shared():
    """Lines enough that two of them may share an id, ``twice``."""
    chain = [[(k * 10, 0), ((k + 1) * 10, 0)] for k in range(41)]
    return _lines(*chain, ids=["twice", "twice", *(f"a{k}" for k in range(39))])


#: A line that no longer is, or an id another line has, and what the refusal says of it.
OUTSIDE = [
    pytest.param([[_remove("s9")]], {"why": "no-line", "id": "s9"}, id="no-line"),
    pytest.param([[_remove(0)]], {"why": "no-line", "id": 0}, id="a-place-for-an-id"),
    pytest.param([[_remove("s1")], [_redraw("s1", (0, 0), (9, 9))]], {"why": "no-line", "id": "s1"}, id="taken-out-before"),
    pytest.param([[_add("n", (0, 0), (9, 9), **{"from": "s9"})]], {"why": "no-line", "id": "s9"}, id="a-part-of-no-line"),
    pytest.param([[_add("s1", (0, 0), (9, 9))]], {"why": "taken", "id": "s1"}, id="a-lines-id"),
    pytest.param([[_remove("s1")], [_add("s1", (0, 0), (9, 9))]], {"why": "taken", "id": "s1"}, id="the-id-of-one-taken-out"),
    pytest.param([[_add("n", (0, 0), (9, 9))], [_add("n", (0, 5), (9, 5))]], {"why": "taken", "id": "n"}, id="twice"),
    pytest.param([[_add("off", (0, 0), (9, 9))]], {"why": "taken", "id": "off"}, id="the-id-of-an-edit-that-is-off"),
    pytest.param([[{"op": "geometry", "ids": ["s1"], "geometry": {"type": "Point", "coordinates": [0, 0]}}]],
                 {"why": "no-shape", "id": "s1"}, id="a-point"),
    pytest.param([[{"op": "geometry", "ids": ["s1"], "geometry": {"type": "LineString", "coordinates": [[0, 0], [0, 0]]}}]],
                 {"why": "no-shape", "id": "s1"}, id="no-length"),
    pytest.param([[{"op": "add", "id": "n", "geometry": {"type": "LineString", "coordinates": [[None, 0], [1, 1]]}}]],
                 {"why": "no-shape", "id": "n"}, id="no-number"),
    pytest.param([[{"op": "add", "id": "n", "geometry": {"coordinates": "all"}}]], {"why": "no-shape", "id": "n"}, id="no-geojson"),
]


@pytest.mark.parametrize("changes, meta", OUTSIDE)
def test_an_edit_of_anything_but_a_line_of_the_layer_refuses_them_all(tmp_path, changes, meta):
    there = _editor({**_add("off", (0, 70), (9, 70)), "enabled": False})
    good = [_remove("s3")]

    assert _refused(tmp_path, _table(), {"edits": {"changes": [good, *changes]}}, editor=there) == (422, "outside", meta)


def test_a_line_whose_id_other_rows_hold_is_not_edited(tmp_path):
    """An edit would reach them all, a row of no length among them, which no
    tool is handed. The others of the layer are."""
    twice = _shared()
    assert _refused(tmp_path, twice, {"edits": {"changes": [[_remove("twice")]]}}, editor=_editor()) == (
        422, "outside", {"why": "shared-id", "id": "twice", "count": 2})
    assert _worked_out(tmp_path, twice, [_remove("a7")])["edits"] == [[_remove("a7")]]

    point = _table([*_streets(), _line((5, 5), (5, 5))], ids=["s0", "s1", "s2", "s3", "s1"])
    assert _refused(tmp_path, point, {"edits": {"changes": [[_remove("s1")]]}}, editor=_editor())[2]["count"] == 2


def test_a_change_names_lines_that_are_there_once_it_is_made(tmp_path):
    """Those its Undo goes by, beside its edits: one of the layer, one an edit
    so far added, or one whose id others share, and none an edit took out."""
    cut = [_redraw("s0", (0, 0), (50, 0)), _add("n", (50, 0), (200, 0), **{"from": "s0"})]

    def named(*names):
        return {"changes": [cut, [_remove("s2")]], "names": [list(its) for its in names]}

    assert _ask(tmp_path, _table(), {"edits": named(["s0", "n", "s2"], ["n", "s1"])}, editor=_editor())["edits"][1] == [
        _remove("s2")]
    for names, line in (((["s9"], []), "s9"), (([], ["s2"]), "s2"), (([0], []), 0)):
        assert _refused(tmp_path, _table(), {"edits": named(*names)}, editor=_editor()) == (
            422, "outside", {"why": "no-line", "id": line})
    assert _worked_out(tmp_path, _shared(), [_remove("a7")], ask={"names": [["twice"]]})["edits"] == [[_remove("a7")]]


def test_edits_the_nodes_own_function_would_not_make_are_refused(tmp_path):
    """The node knows a line by the id it came with, which an edit renamed."""
    renamed = {"op": "set", "ids": ["s1"], "column": "segment_id", "value": "Elm"}

    assert _refused(tmp_path, _table(), {"edits": {"changes": [[_remove("Elm")]]}}, editor=_editor(renamed)) == (
        422, "not-applied", {"skipped": 1})


def test_the_layer_is_the_one_the_call_means_in_the_map_editor_that_holds_it(tmp_path):
    """By its name and its column of ids, which are the call's. A map no Map
    Editor feeds takes no edit, and one whose edits go by another column none
    by this one."""
    streets, others = _lines([(0, 0), (90, 0)], [(0, 9), (90, 9)], crs="EPSG:4326"), _table()
    chips = [{"table": f"input_{k}", "title": title, "selects": "segment_id"} for k, title in enumerate(("Streets", "Walks"))]
    editor = _editor(circles=2, layer="input_0")
    how = {"slots": (0, 1), "one_table": (True, True), "layers": chips, "editor": editor}

    answer = _ask(tmp_path, [streets, others], {"edits": {"layer": "Walks", "changes": [[_remove("s3")]]}}, **how)
    assert (answer["layer"], answer["editor"]["layer"]) == ("input_1", "input_1")
    assert _refused(tmp_path, [streets, others], {"edits": {"layer": "Streets", "changes": [[_remove("s3")]]}}, **how)[1:] == (
        "outside", {"why": "no-line", "id": "s3"})
    assert _refused(tmp_path, _table(), {"edits": {"changes": [[_remove("s1")]]}})[:2] == (400, "bad-read")
    by_osm = _editor({"op": "remove", "ids": [9]}, key="osm")
    assert _refused(tmp_path, _table(osm=[1, 2, 3, 4]), {"edits": {"key": "segment_id", "changes": [[_remove("s1")]]}},
                    editor=by_osm)[1:] == ("other-key", {"key": "segment_id", "editorKey": "osm"})


@pytest.mark.parametrize("changes", [None, "s1", [{"op": "remove", "ids": ["s1"]}]])
def test_an_ask_that_gives_no_list_of_edits_a_change_is_refused(tmp_path, changes):
    assert _refused(tmp_path, _table(), {"edits": {"changes": changes}}, editor=_editor())[:2] == (400, "bad-read")


# ── the rows ─────────────────────────────────────────────────────────────────

def test_rows_are_the_lines_a_tool_was_handed_by_the_values_the_map_selects_them_by(tmp_path):
    """A line of no length before them is none of its rows. A layer that takes
    no selection gives no values."""
    table = _table([_line((0, 0), (0, 0)), *_streets()], ids=["point", "s0", "s1", "s2", "s3"], way=["p", "a", None, "b", "a"])
    by_way = {**CHIP, "selects": "way"}

    assert _ask(tmp_path, table, {"rows": {"rows": [3, 1, 1]}}) == {
        "layer": "input_0", "key": "segment_id", "picked": 2, "values": ["s1", "s3"]}
    assert _ask(tmp_path, table, {"rows": {"key": "segment_id", "rows": [0, 1, 2, 3]}}, layers=[by_way]) == {
        "layer": "input_0", "key": "segment_id", "picked": 4, "values": ["a", "b"]}
    assert _ask(tmp_path, table, {"rows": {"key": "segment_id", "rows": [0]}}, layers=[{"table": "input_0"}])["values"] is None


@pytest.mark.parametrize("rows", [None, [4], [-1], ["s1"], [True], 1])
def test_a_place_that_is_no_line_of_the_layer_is_refused(tmp_path, rows):
    assert _refused(tmp_path, _table(), {"rows": {"rows": rows}})[:2] == (400, "bad-read")


# ── what the function is handed ──────────────────────────────────────────────

WORKS = '''\
import json


def told(lines, edits=(), label="cut"):
    """What *lines* tells a change, as the JSON its summary is."""
    ids = [next(lines.new_ids), next(lines.new_ids)]
    return {"title": "T", "changes": [], "summary": json.dumps({
        "ids": ids, "room": lines.room, "size": lines.size(list(edits), label), "lines": len(lines.table),
        "earlier": [len(lines.earlier), round(float(lines.earlier.to_crs("EPSG:32616").length.sum()), 1)],
        "made": lines.made})}


def gives(lines, answer):
    return answer


def drops(lines, count):
    """Takes *count* lines out, each a change of its own."""
    return {"title": "Dropped", "summary": "Dropped.", "changes": [
        {"title": f"Took out {line}", "label": "dropped", "edits": [{"op": "remove", "ids": [line]}]}
        for line in lines.ids[:count]]}
'''


def _told(folder, name, change=None, **tool):  # noqa: F811 - the fixture
    """What ``told`` says of the lines a call that changes them is handed."""
    answer = _answer(folder, name, "told", takes="lines", modules=_modules(folder, WORKS), tool={
        "change": {"by": "Line Fixer", "most": 3_000, "made": [], **(change or {})}, **tool})
    return json.loads(answer["summary"])


def test_a_change_is_handed_ids_that_no_line_has_and_none_a_split_would_take(folder):  # noqa: F811
    """After those of the lines, of what feeds the Map Editor and of its own
    adds, but for the ten a person's splits would take next."""
    table = _stored(_lines([(0, 0), (90, 0)], [(0, 9), (90, 9)], ids=[3, 7]))
    here = {"map": {**MAP, "editor": _editor(_add(20, (0, 5), (9, 5), crs=UTM), _remove(7))}}

    assert _told(folder, table, **here)["ids"] == [31, 32]
    # A map no Map Editor feeds has its lines' ids alone.
    assert _told(folder, table)["ids"] == [18, 19]


def test_a_change_is_told_the_room_the_list_has_and_what_its_edits_take_of_it(folder):  # noqa: F811
    """The code that holds the edits, but for its comment lines, is as long as
    what the two leave of the most, or shorter by the words of its call."""
    from utk_curio.sandbox.util import feature_edits_code as code

    there = _editor({"op": "set", "ids": ["s0"], "column": "note", "value": "seen"})
    edits = [_redraw("s0", (0, 0), (50, 0)), _add("n", (50, 0), (200, 0), **{"from": "s0"})]
    values = {"note": "seen", "width": 2.5}
    table = _stored(_table(width=[2.5] * 4))

    told = _told(folder, table, map={**MAP, "editor": there}, parameters={"edits": edits, "label": "cut in two"})

    written = [{**{name: value for name, value in edit.items() if name != "from"}, "label": "Line Fixer, cut in two",
                **({"values": values} if edit["op"] == "add" else {})} for edit in edits]
    settings = code.normalize_edit_features(code.settings_with(
        there["settings"], written, layer="input_0", key="segment_id", crs="EPSG:4326"))
    longer = 3_000 - told["room"] + told["size"] - len(code.edit_features_code(settings, 1, []))
    assert told["size"] > 200 and 0 <= longer < 160, told
    assert _told(folder, table, {"most": 10}, map={**MAP, "editor": there})["room"] == 0
    # With no Map Editor there is the whole of it, and nothing to take of it yet.
    assert {name: _told(folder, table)[name] for name in ("room", "size")} == {"room": 3_000, "size": 0}


def test_a_change_is_handed_the_lines_without_what_its_agent_took_out_before(folder):  # noqa: F811
    """Its own removals are those its name labels, switched on: not a
    person's, nor another agent's."""
    table = _stored(_table())
    mine = {**_remove("s1"), "label": "Line Fixer, short"}
    others = [{**_remove("s2"), "label": "Line Fixers, short"}, {**_remove("s3"), "label": "Line Fixer, short", "enabled": False}]

    told = _told(folder, table, map={**MAP, "editor": _editor(mine, *others)})
    assert (told["lines"], told["earlier"]) == (2, [3, 398.2])
    told = _told(folder, table, map={**MAP, "editor": _editor(*others)})
    assert (told["lines"], told["earlier"][0]) == (3, 3)


def test_a_change_is_handed_what_its_tool_made_for_the_message(folder):  # noqa: F811
    made = [{"label": "short", "edits": 2, "added": 0, "removed": 1}]

    assert _told(folder, _stored(_table()), {"made": made})["made"] == made


def test_a_map_editor_whose_edits_go_by_another_column_refuses_the_call(folder):  # noqa: F811
    """In the words of a fix of such a layer, once the function asks for what
    its list takes. One that asks for nothing of it answers."""
    table = _stored(_table(osm=[1, 2, 3, 4]))
    tool = {"map": {**MAP, "editor": _editor(_remove(9), key="osm")}, "key": "segment_id", "change": {"by": "B", "most": 9}}
    how = {"takes": "lines", "modules": _modules(folder, WORKS)}

    assert _refusal(folder, table, "told", tool=tool, **how) == (400, "other-key", {"key": "segment_id", "editorKey": "osm"})
    assert _answer(folder, table, "gives", tool={**tool, "parameters": {"answer": {"summary": "S", "select": [1]}}}, **how) == {
        "summary": "S", "select": [1]}


# ── what it may answer ───────────────────────────────────────────────────────

ONE = {"title": "Took out s1", "label": "short", "edits": [_remove("s1")]}


def _given(folder, answer, *, takes="lines", **tool):  # noqa: F811 - the fixture
    """What ``/tool`` answers a change whose function returns *answer*."""
    return _call(folder, _stored(_table()), "gives", takes=takes, modules=_modules(folder, WORKS),
                 tool={"change": {}, "parameters": {"answer": answer}, **tool})


def _changes(*changes, **more):
    return {"title": "T", "summary": "S", "changes": list(changes), **more}


@pytest.mark.parametrize("given, answer", [
    (_changes(ONE), {"title": "T", "summary": "S", "left": [], "changes": [{**ONE, "n": 1, "on": [], "cornered": []}]}),
    ({"summary": "S", "changes": [], "next": None, "later": None}, {"summary": "S", "left": [], "changes": []}),
    (_changes({**ONE, "n": 3, "on": ["s0"], "cornered": ["s0"]}, ONE, next="Go on.", later="Two.", soFar="Two so far.",
              left=[{"lines": ["s2", 7], "why": "ends at a wall"}]),
     {"title": "T", "summary": "S", "next": "Go on.", "later": "Two.", "soFar": "Two so far.",
      "left": [{"lines": ["s2", 7], "why": "ends at a wall"}],
      "changes": [{**ONE, "n": 3, "on": ["s0"], "cornered": ["s0"]}, {**ONE, "n": 4, "on": [], "cornered": []}]}),
    ({"summary": "S", "settings": {"widgets": {"width": 3}}}, {"summary": "S", "settings": {"widgets": {"width": 3}}}),
    ({"summary": "S", "title": "T", "select": [3, 0]}, {"summary": "S", "title": "T", "select": [3, 0]}),
    ({"refused": "No such line. " * 500, "parameters": True}, {"refused": ("No such line. " * 500).strip(), "parameters": True}),
], ids=["a-change", "none", "numbers-and-what-is-left", "settings", "rows", "a-refusal"])
def test_a_change_answers_what_it_changes_and_what_is_said_of_it(folder, given, answer):  # noqa: F811
    assert _given(folder, given)["answer"] == answer


@pytest.mark.parametrize("given, why", [
    ({"summary": "S"}, "it gives none of changes, settings, select, where a change gives one"),
    ({"summary": "S", "settings": {}, "select": []},
     "it gives settings and select of changes, settings, select, where a change gives one"),
    ({"summary": "S", "facts": {}, "select": []}, "it holds facts, where it may hold title, summary, next, changes, settings, select"),
    ({"summary": "S", "select": [], "later": "L"}, "it holds later, where it may hold title, summary, next, changes, settings, select"),
    ({"changes": [ONE], "title": "T"}, "its summary is no text"),
    ({"changes": [ONE], "summary": "S"}, "its title is no text"),
    ({"summary": "S", "settings": [1]}, "its settings are no object"),
    ({"summary": "S", "select": [4]}, "the places of its selection are no rows of the table it was handed"),
    ({"summary": "S", "select": "all"}, "the places of its selection are no rows of the table it was handed"),
    (_changes("s1"), "its changes are no list of at most 250"),
    (_changes(*[ONE] * 251), "its changes are no list of at most 250"),
    (_changes({**ONE, "n": 2}, {**ONE, "n": 2}), "its changes are not numbered in their order"),
    (_changes({**ONE, "layer": "input_1"}), "change 1 holds layer, where it may hold n, title, label, edits, on, cornered"),
    (_changes({**ONE, "title": " "}), "the title of change 1 is no text"),
    (_changes({**ONE, "label": "x" * 61}), "the label of change 1 takes 61 characters, more than 60"),
    (_changes({**ONE, "edits": []}), "change 1 has no edits"),
    (_changes({**ONE, "on": [None]}), "on of change 1 holds what is no line's id"),
    (_changes({**ONE, "on": "s0"}), "on of change 1 gives no list of lines' ids"),
    (_changes(ONE, left=[{"lines": [], "why": "w"}]), "place 1 it left names 0 lines"),
    (_changes(ONE, left=[{"lines": ["s1"], "why": "w" * 121}]), "why place 1 it left takes 121 characters, more than 120"),
    (_changes(ONE, left=[{"lines": ["s1"], "why": "w"}] * 101), "the places it left are no list of at most 100"),
    (_changes(ONE, left=[{"lines": ["x" * 200], "why": "w"}] * 100), "the places it left take 22,900 characters, more than 16,000"),
    (_changes(*[{**ONE, "title": "t" * 1_001}] * 20),
     "the titles of its changes take 20,020 characters, more than the 20,000 they may with no later"),
    ({"refused": "w" * 8_001}, "why it refused takes 8,001 characters, more than 8,000"),
], ids=["nothing", "two-kinds", "facts", "a-later-line-of-rows", "no-summary", "no-title", "settings-in-a-list", "no-row",
        "a-word-for-rows", "a-text", "too-many", "a-number-twice", "another-field", "a-blank-title", "a-long-label",
        "no-edits", "no-id", "an-id-alone", "no-line-left", "a-long-reason", "too-many-places-left",
        "places-left-that-take-too-much", "titles-that-take-too-much", "a-long-refusal"])
def test_what_is_no_change_is_refused_and_told(folder, given, why):  # noqa: F811
    assert _given(folder, given)["refused"] == {
        "status": 422, "code": "tool-answer", "message": why, "meta": {"why": why}}


def test_titles_that_a_later_line_stands_for_may_take_more(folder):  # noqa: F811
    """As much as the change and its card keep, and no more."""
    long = {**ONE, "title": "t" * 2_000}

    assert len(_given(folder, _changes(*[long] * 75, later="Many."))["answer"]["changes"]) == 75
    assert _given(folder, _changes(*[long] * 76, later="Many."))["refused"]["meta"] == {
        "why": "the titles of its changes take 152,000 characters, more than the 150,000 they may"}


@pytest.mark.parametrize("edit, why", [
    ("s1", "is none of geometry, add, remove"),
    ({"op": "set", "ids": ["s1"], "column": "width", "value": 3}, "is none of geometry, add, remove"),
    ({**_remove("s1"), "layer": "input_1"}, "holds layer, where it may hold op, ids"),
    ({"op": "remove", "where": "width < 3"}, "holds where, where it may hold op, ids"),
    ({**_redraw("s1", (0, 0), (9, 9)), "crs": "EPSG:4326"}, "holds crs, where it may hold op, ids, geometry"),
    ({"op": "geometry", "ids": ["s1"]}, "gives no geometry"),
    ({**_redraw("s1", (0, 0), (9, 9)), "ids": ["s1", "s2"]}, "names 2 lines"),
    (_remove(), "names 0 lines"),
    (_remove("x" * 257), "holds what is no line's id"),
    (_remove(True), "holds what is no line's id"),
    ({"op": "remove", "ids": "s1"}, "gives no list of lines' ids"),
    ({**_add("n", (0, 0), (9, 9)), "values": {"width": 3}}, "holds values, where it may hold op, id, from, geometry"),
], ids=["a-text", "a-value", "another-layer", "a-condition", "another-system", "no-shape", "two-lines-at-once", "no-line",
        "a-long-id", "no-id", "an-id-alone", "values-of-its-own"])
def test_an_edit_that_is_none_of_a_line_is_refused_and_told(folder, edit, why):  # noqa: F811
    refused = _given(folder, _changes(ONE, {**ONE, "edits": [_remove("s2"), edit]}))["refused"]

    assert refused["code"] == "tool-answer" and refused["message"].startswith("edit 2 of change 2 " + why), refused


def test_a_tool_on_an_output_changes_no_line(folder):  # noqa: F811
    refused = _given(folder, _changes(ONE), takes="output")["refused"]
    assert refused["message"] == "it gives changes, which only a tool on lines makes"
    assert _given(folder, {"summary": "S", "select": [3]}, takes="output")["answer"] == {"summary": "S", "select": [3]}


# ── the largest layer ────────────────────────────────────────────────────────

def test_250_changes_of_the_largest_layer_are_worked_out_in_two_processes(read_children, record_property):
    """10,000 lines of 185,000 corners, 400 edits on them: the call of the
    tool, then what Curio makes of what it gave, each within a read's memory.
    How long the two took is kept with the results."""
    from utk_curio.sandbox.isolation import supervisor

    read_children.config.wall_timeout = supervisor.DEFAULT_WALL_TIMEOUT_SECONDS
    table, edits = _largest()
    name, editor = _stored(table), _editor(*edits)
    started = time.monotonic()
    answer = _answer(read_children.folder, name, "drops", takes="lines", modules=_modules(read_children.folder, WORKS), tool={
        "map": {**MAP, "editor": editor}, "change": {"by": "Line Fixer", "most": 256 * 1024, "made": []},
        "parameters": {"count": 250}})
    called = time.monotonic()
    status, worked = _post(name, {**NETWORK, "editor": editor, "check": None, "edits": {
        "changes": [change["edits"] for change in answer["changes"]]}})
    record_property("seconds of the tool's call", round(called - started, 2))
    record_property("seconds of its edits", round(time.monotonic() - called, 2))

    assert status == 200, worked
    assert (read_children.tools(), read_children.reads()) == (["drops"], ["map.network"])
    assert worked["edits"] == [change["edits"] for change in answer["changes"]] and len(worked["edits"]) == 250
