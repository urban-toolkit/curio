"""The sandbox's reader and writer of a Map Editor node's code
(``utk_curio/sandbox/util/feature_edits_code.py``), which hold what agents
write for the node to what the node itself reads and writes.

The reader is a port of the node's own, ``readEditFeaturesCode`` in
``utils/editFeatures/editFeatures.ts``, and reads every code of
``editFeaturesCode.cases.json`` as Jest checks the node reads it: the code
the node writes, other code it reads, each as the same settings, circles and
comment lines, and the code it refuses with the same problem, word for word.
The writer is a port of ``editFeaturesCode`` and writes each case's code byte
for byte, and ``settings_with`` puts edits among a node's settings as
``writeOn`` in ``EditFeaturesBody.tsx`` does.

Every test imports the reader or the writer itself, so a checkout without it
fails test by test rather than at collection.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/editFeaturesCode.cases.json"
READER = REPO_ROOT / "utk_curio/sandbox/util/feature_edits_code.py"
#: The comment lines a new node's code starts with (``EDIT_CODE_NOTE``).
NOTE = [
    "# Map Editor writes this code from its edit list: each edit, in the",
    "# order it was made, on the features whose key is one of its ids. It is",
    "# written again when the list changes.",
]


def _part(name):
    """One part of the cases file; read at collection, so a checkout without
    it fails these tests rather than the whole module."""
    try:
        return json.loads(CASES.read_text(encoding="utf-8"))[name]
    except FileNotFoundError:
        return [{"name": "editFeaturesCode.cases.json is missing", "code": None}]


@pytest.mark.parametrize("case", _part("cases"), ids=lambda c: c["name"])
def test_the_code_the_node_writes_is_read_as_the_node_reads_it(case):
    from utk_curio.sandbox.util.feature_edits_code import read_edit_features_code

    assert case["code"] is not None, case["name"]
    assert read_edit_features_code(case["code"]) == {
        "settings": case["settings"],
        "circles": case.get("circles", 1),
        "comments": case.get("comments", NOTE),
    }


@pytest.mark.parametrize("case", _part("read"), ids=lambda c: c["name"])
def test_code_the_node_did_not_write_is_read_as_the_node_reads_it(case):
    from utk_curio.sandbox.util.feature_edits_code import read_edit_features_code

    assert case["code"] is not None, case["name"]
    assert read_edit_features_code(case["code"]) == {
        "settings": case["settings"],
        "circles": case["circles"],
        "comments": case["comments"],
    }


@pytest.mark.parametrize("case", _part("refused"), ids=lambda c: c["name"])
def test_code_the_node_refuses_is_refused_with_the_same_words(case):
    from utk_curio.sandbox.util.feature_edits_code import read_edit_features_code

    assert case["code"] is not None, case["name"]
    assert read_edit_features_code(case["code"]) == {"problem": case["problem"]}


@pytest.mark.parametrize("case", _part("cases"), ids=lambda c: c["name"])
def test_the_code_is_written_byte_for_byte_as_the_node_writes_it(case):
    """An agent's edits rewrite a person's node: its code comes out as the
    canvas writes it, and the person's comment lines stay."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code

    assert case["code"] is not None, case["name"]
    assert edit_features_code(case["settings"], case.get("circles", 1), case.get("comments")) == case["code"]


@pytest.mark.parametrize("case", _part("read"), ids=lambda c: c["name"])
def test_code_the_node_did_not_write_is_written_again_with_nothing_lost(case):
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code, read_edit_features_code

    assert case["code"] is not None, case["name"]
    written = edit_features_code(case["settings"], case["circles"], case["comments"])
    assert read_edit_features_code(written) == {name: case[name] for name in ("settings", "circles", "comments")}


@pytest.mark.parametrize("edit, comments, problem", [
    ({"op": "remove", "ids": [7, 2 ** 53]}, None, "Line 5: 9007199254740992 is too large to read exactly."),
    ({"op": "set", "ids": [7], "column": "area", "value": 1e17}, None, "100000000000000000 is too large to read exactly."),
    ({"op": "set", "ids": [7], "column": "area", "value": float("nan")}, None, "cannot hold as it is"),
    ({"op": "remove", "ids": ["a" + chr(0xD800)]}, None, "cannot hold as it is"),
    ({"op": "remove", "where": "height >"}, None, "Edit 1 has the condition \"height >\", which is not one: "),
    ({"op": "geometry", "ids": [7]}, None, "Edit 1 redraws features with no geometry the node reads."),
    ({"op": "remove", "ids": [7]}, ["# Towers", "print(1)"], "this code holds something else."),
], ids=lambda value: value if isinstance(value, str) else None)
def test_settings_the_reader_would_not_read_back_as_they_are_are_refused(edit, comments, problem):
    """No code is written that the node could not read again, or would read as
    another edit: the writer says why instead."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code

    with pytest.raises(ValueError) as refused:
        edit_features_code({"key": "osm_id", "edits": [edit]}, 1, comments)
    assert problem in str(refused.value)


#: An edit a node holds, the two a fix makes on its layer "roads", and those as
#: the node's map writes them: on the node's own layer, and on another.
HELD = {"op": "remove", "ids": [7], "label": "By hand"}
MADE = [
    {"op": "geometry", "ids": [1], "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},
    {"op": "remove", "ids": [2]},
]
WRITTEN = [{**MADE[0], "crs": "EPSG:4326"}, MADE[1]]
NAMED = [{**edit, "layer": "roads"} for edit in WRITTEN]
ROADS = {"name": "roads", "geometry": "LineString"}


@pytest.mark.parametrize("before, made, after", [
    pytest.param(None, False, {"key": "osm", "layer": "roads", "crs": "EPSG:4326", "edits": WRITTEN}, id="a-new-node"),
    pytest.param(
        {"key": "osm", "layer": "roads", "crs": "EPSG:32616", "edits": [HELD]}, False,
        {"key": "osm", "layer": "roads", "crs": "EPSG:32616", "edits": [HELD, *WRITTEN]}, id="the-nodes-own-layer"),
    pytest.param(
        {"key": "id", "layer": "walks", "keys": {"paths": "fid"}, "edits": [HELD]}, False,
        {"key": "id", "layer": "walks", "keys": {"paths": "fid", "roads": "osm"}, "crs": "EPSG:4326", "edits": [HELD, *NAMED]},
        id="another-layer"),
    pytest.param(
        {"key": "id", "layer": "walks", "newLayers": [ROADS], "edits": [HELD]}, True,
        {"key": "id", "layer": "walks", "newLayers": [ROADS], "crs": "EPSG:4326", "edits": [HELD, *NAMED]},
        id="a-layer-the-node-made"),
    pytest.param(
        {"key": "id", "keys": {"roads": "old"}, "edits": [{**HELD, "layer": "walks"}]}, False,
        {"key": "osm", "layer": "roads", "keys": {"walks": "id"}, "crs": "EPSG:4326", "edits": [{**HELD, "layer": "walks"}, *WRITTEN]},
        id="a-node-whose-other-edits-go-by-its-column"),
])
def test_edits_go_into_a_node_as_its_map_writes_them(before, made, after):
    """After those it holds, each shape in its layer's coordinate system, each
    naming its layer when that is not the node's own. The column that tells a
    layer's features apart is the node's own or the layer's, and no edit the
    node holds comes to name its features by another."""
    from utk_curio.sandbox.util.feature_edits_code import (
        edit_features_code, normalize_edit_features, read_edit_features_code, settings_with)

    held = json.dumps(before)
    settings = normalize_edit_features(settings_with(before, MADE, "roads", "osm", "EPSG:4326", made))

    assert settings == after
    assert json.dumps(before) == held
    assert read_edit_features_code(edit_features_code(settings))["settings"] == settings


def test_a_new_nodes_code_is_the_code_the_node_writes_for_itself():
    """``new_node_code`` writes what the node writes when it is dropped
    (``editFeaturesCode(undefined, circles)``), which Solve gives a blank Map
    Editor node whose goal names no edits: every written case with no
    settings and no comment lines of its own, on one circle and on two."""
    from utk_curio.sandbox.util.feature_edits_code import EDIT_CODE_NOTE, new_node_code

    assert list(EDIT_CODE_NOTE) == NOTE
    fresh = [case for case in _part("cases") if case.get("settings") is None and "comments" not in case]
    assert sorted(case.get("circles", 1) for case in fresh) == [1, 2], [case["name"] for case in fresh]
    for case in fresh:
        assert new_node_code(case.get("circles", 1)) == case["code"], case["name"]


def test_blank_code_is_a_new_node_with_no_edits():
    from utk_curio.sandbox.util.feature_edits_code import read_edit_features_code

    assert read_edit_features_code("") == {"settings": None}
    assert read_edit_features_code("  \n") == {"settings": None}
    assert read_edit_features_code(None) == {"settings": None}


def test_values_are_spelled_as_javascript_spells_them():
    """A reason shows values as the browser writes them: these are what
    ``String`` and ``JSON.stringify`` give in Node."""
    from utk_curio.sandbox.util import js_values

    numbers = [1e21, 1e20, 0.000001, 1e-7, 123.456, -0.0, 2 ** 53, 5e-324, 1.5e300, 0.1 + 0.2, 100, 1e16]
    assert [js_values.number(n) for n in numbers] == [
        "1e+21", "100000000000000000000", "0.000001", "1e-7", "123.456", "0", "9007199254740992",
        "5e-324", "1.5e+300", "0.30000000000000004", "100", "10000000000000000",
    ]
    record = {"b": 1, "2": [1.5, None, True, 'x"y'], "a": {"10": 2, "1": 3}}
    assert js_values.stringify(record) == '{"2":[1.5,null,true,"x\\"y"],"b":1,"a":{"1":3,"10":2}}'
    spaces = "".join(chr(code) for code in (0xFEFF, 0x2028, 0x20))
    assert js_values.trim(spaces + "a b" + chr(0xA0) + chr(0x3000)) == "a b"


def test_the_keywords_the_reader_takes_are_the_steps():
    """The call takes, after its input and its edits, exactly the keywords
    ``curio_edit_features`` has, in its order."""
    import inspect

    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.feature_edits_code import KEYWORDS

    assert list(inspect.signature(edit_features).parameters)[2:] == list(KEYWORDS)


def test_the_reader_reads_by_its_own_rules_never_by_python():
    """Python would take code the node refuses (a comment inside the call, a
    triple-quoted text, a name where a value goes), so the reader reads by the
    node's rules alone: no ``ast``, no ``eval``."""
    tree = ast.parse(READER.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    functions = {func.id for func in calls if isinstance(func, ast.Name)}
    methods = {func.attr for func in calls if isinstance(func, ast.Attribute)}
    assert "ast" not in imported, imported
    assert not functions & {"eval", "exec", "compile", "__import__"}, functions
    assert "literal_eval" not in functions | methods
