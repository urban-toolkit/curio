"""The Map Editor's tools for a network of lines as the sandbox has them,
``utk_curio/sandbox/util/network_tools.py``, on the cases their twin in the
browser runs too: ``networkTools.cases.json``, which Jest runs through
``utils/editFeatures/networkTools.ts`` and ``layerModel.ts``. An agent's fix of
a network writes its edits with these, so they are a mouse's: Split's two
edits, the corner an end snaps to, the id an added line takes and the values
the part of a line that is cut keeps.

A number holds to 1e-9, as the cases file says. Every test imports the module
itself, so a checkout without it fails test by test rather than at collection.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/networkTools.cases.json"
#: The groups of the pointer's two ways of picking lines, which an agent has no
#: use for: it names the lines. Only Jest runs them.
THE_PAGES_ALONE = {"corner", "box"}


def _groups():
    """The cases file's groups, read at collection; a checkout without it
    fails its tests rather than the whole module."""
    try:
        shared = json.loads(CASES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {name: cases for name, cases in shared.items() if isinstance(cases, list)}


def _group(name):
    return _groups().get(name) or [{"name": f"networkTools.cases.json holds no {name}"}]


def _to_1e_9(value):
    """*value* with each number to 1e-9: a point worked out along a segment
    compares with the one its case writes."""
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, (list, tuple)):
        return [_to_1e_9(item) for item in value]
    if isinstance(value, dict):
        return {key: _to_1e_9(item) for key, item in value.items()}
    return value


def test_every_group_of_the_cases_is_run_here_or_is_the_pages_alone():
    assert set(_groups()) == {"split", "snap", "nextId", "carriedValues"} | THE_PAGES_ALONE


@pytest.mark.parametrize("case", _group("split"), ids=lambda case: case["name"])
def test_split(case):
    from utk_curio.sandbox.util import network_tools

    place = network_tools.split_place(case["line"]["geometry"], case["at"], case.get("reach", 0))

    assert place is not None
    assert _to_1e_9(network_tools.split_edits(case["line"], place, case["newId"])) == _to_1e_9(case["edits"])


@pytest.mark.parametrize("case", _group("snap"), ids=lambda case: case["name"])
def test_snap_ends_to_corners(case):
    from utk_curio.sandbox.util import network_tools

    corners = network_tools.corners_of(line["geometry"] for line in case["lines"])
    placed = [(at, network_tools.corner_near(corners, at, case["reach"])) for at in case["points"]]

    assert network_tools.snap_ends(placed) == case["coordinates"]


@pytest.mark.parametrize("case", _group("nextId"), ids=lambda case: case["name"])
def test_the_id_an_added_line_takes(case):
    from utk_curio.sandbox.util import network_tools

    found = network_tools.next_id(case["ids"], case["edits"], case["layer"], case["own"])

    # A whole number is one, as the code writes it, whatever held the largest.
    assert (found, type(found)) == (case["id"], type(case["id"]))


@pytest.mark.parametrize("case", _group("carriedValues"), ids=lambda case: case["name"])
def test_the_values_a_part_of_a_line_keeps(case):
    from utk_curio.sandbox.util import network_tools

    assert network_tools.carried_values(case["properties"], case["key"]) == (case["values"], case["left"])


def test_a_number_the_nodes_code_cannot_hold_is_named():
    """Past 2**53 - 1 the page reads a whole number as another one, and the
    code's reader refuses it."""
    from utk_curio.sandbox.util import feature_edits_code, network_tools

    most = network_tools.LARGEST_NUMBER
    row = {"id": 1, "osm": most + 1, "way": -most - 1, "wide": 1e16, "last": most, "far": float("inf"), "gap": float("nan")}

    assert network_tools.carried_values(row, "id") == ({"last": most}, ["osm", "way", "wide"])
    line = {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}
    for value in (most + 1, -most - 1, 1e16):
        with pytest.raises(ValueError):
            feature_edits_code.edit_features_code({"key": "id", "edits": [
                {"op": "add", "id": 2, "geometry": line, "values": {"osm": value}}]})


@pytest.mark.parametrize("heights", [(), (5.0, 7.0)], ids=["flat", "with-heights"])
def test_a_line_is_cut_through_the_point_it_is_given(heights):
    """The point another line is cut at too, to the last digit, in place of
    the one worked out along this line."""
    from utk_curio.sandbox.util import network_tools

    ends = [[0.1, 0.1], [0.7, 0.3]]
    line = {"type": "LineString", "coordinates": [[*end, *heights[k:k + 1]] for k, end in enumerate(ends)]}
    at = [0.3000000004, 0.1666666663, *heights[:1]]
    place = network_tools.nearest_place(line, at)

    before, after = network_tools.split_line(line, place, at)

    assert before["coordinates"][-1] == after["coordinates"][0] == at
    assert network_tools.point_at(line, place) != at
    assert [*before["coordinates"][:-1], *after["coordinates"][1:]] == line["coordinates"]


def test_a_shape_with_no_segment_has_no_place():
    from utk_curio.sandbox.util import network_tools

    for shape in (None, {"type": "Point", "coordinates": [0, 0]}, {"type": "LineString", "coordinates": []},
                  {"type": "MultiLineString", "coordinates": []}):
        assert network_tools.nearest_place(shape, (0, 0)) is None
        assert network_tools.split_place(shape, (0, 0), 1) is None
        assert network_tools.corners_of([shape]) == []
