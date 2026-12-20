"""``/output-match`` with ``checks``: what each of an agent's checks answers
on the whole of a stored table (the read ``output.check``,
``sandbox/reads/checks.py``), which its ``node.check`` asks for.

Each check, from a fixed list, answers whether it passed, how many rows fail
it and the first 5 of them, each with the checked column first, then the
table's first columns. A column is found by its name alone and a value is
compared as a value, so a name or a value that reads as SQL is only a name or
a value. A check of a column the table does not hold, or holds values of two
kinds in, fails saying so; a check that is malformed, or a value that does
not compare with its column, is refused. The tests that store a table make
the read with isolation off, two of them on a table handed to the read
itself; :func:`test_checks_are_read_in_a_child` makes it in a process of its
own, as a hosted sandbox does.
"""
from __future__ import annotations

import json

import pytest


def _buildings():
    """A table of buildings: an id that names each row, a name, a height, the
    day each was measured and a column whose name reads as SQL."""
    import pandas as pd

    return pd.DataFrame({
        "building_id": [1142, 1207, 1099, 1500, 2231],
        "name": ["Loop", "Ridge", "1 OR 1=1", "Elm", "Pier"],
        "height_m": [250.0, 210.5, 12.0, 90.0, 40.0],
        "measured": pd.to_datetime(["2021-03-01", "2021-03-02", "2021-04-01", "2022-01-09", "2022-02-10"]),
        'x"; DROP': [1, 2, 3, 4, 5],
    })


def _stored(value, session="mine"):
    """*value* stored as a node's output under *session*: its id."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, session_id=session)


def _post(art_id, body, session="mine", **params):
    """What ``/output-match`` answers for *art_id* under *session* with
    *body*: its status, and its body as JSON."""
    from utk_curio.common.kept_sessions import SESSION_HEADER
    from utk_curio.sandbox.app import app

    response = app.test_client().post(
        "/output-match", query_string={"fileName": art_id, **params}, headers={SESSION_HEADER: session}, json=body,
    )
    try:
        text = response.get_data(as_text=True)
        try:
            return response.status_code, json.loads(text)
        except ValueError:
            return response.status_code, text
    finally:
        response.close()


def _check(art_id, checks, session="mine", **params):
    return _post(art_id, {"checks": checks}, session, **params)


def _answers(art_id, *checks):
    """Each check's answer, the read answered 200."""
    status, body = _check(art_id, list(checks))
    assert status == 200, body
    return body["checks"]


@pytest.fixture
def here(workspace, monkeypatch):
    """A sandbox whose isolation is off: its reads are made in its process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


def test_a_table_that_holds_every_check_passes_them(here):
    """Each check of the list passes on a table that holds it, and the
    answer counts the table's rows."""
    art_id = _stored(_buildings())

    status, body = _check(art_id, [
        {"check": "column", "column": "height_m"},
        {"check": "type", "column": "height_m", "type": "number"},
        {"check": "type", "column": "name", "type": "text"},
        {"check": "type", "column": "measured", "type": "time"},
        {"check": "notEmpty", "column": "name"},
        {"check": "unique", "column": "building_id"},
        {"check": "range", "column": "height_m", "above": 0, "max": 500},
        {"check": "among", "column": "name", "values": ["Loop", "Ridge", "1 OR 1=1", "Elm", "Pier", "Dock"]},
        {"check": "rows", "min": 1, "max": 5_000},
    ])

    assert status == 200, body
    assert body["rows"] == 5
    assert [answer["passed"] for answer in body["checks"]] == [True] * 9
    assert body["checks"][1]["type"] == "number" and body["checks"][3]["type"] == "time"
    assert body["checks"][4] == {"passed": True, "failing": 0, "rows": []}
    assert body["checks"][8] == {"passed": True, "count": 5}


def test_a_failing_check_counts_its_rows_and_shows_the_first_five(here):
    """A check that fails says how many rows fail it and shows the first 5,
    in the table's order, each with the checked column first, then the
    table's first columns, 8 in all."""
    import pandas as pd

    from utk_curio.sandbox.reads import checks

    assert (checks.ROWS_SHOWN, checks.ROW_COLUMNS) == (5, 8)
    wide = pd.DataFrame({f"c{i}": range(12) for i in range(10)})
    wide["height_m"] = [0.0, 5.0, -1.0, 7.0, -2.0, -3.0, 9.0, -4.0, -5.0, -6.0, 1.0, -7.0]
    art_id = _stored(wide)

    (answer,) = _answers(art_id, {"check": "range", "column": "height_m", "min": 0})

    assert (answer["passed"], answer["failing"]) == (False, 7)
    assert [row["height_m"] for row in answer["rows"]] == [-1.0, -2.0, -3.0, -4.0, -5.0]
    assert list(answer["rows"][0]) == ["height_m", "c0", "c1", "c2", "c3", "c4", "c5", "c6"]
    assert answer["rows"][0]["c0"] == 2


def test_empty_values_fail_not_empty_alone(here):
    """A missing value, a number that is not one and a text of white space
    alone are empty: they fail notEmpty, and unique, range and among leave
    them out."""
    import pandas as pd

    art_id = _stored(pd.DataFrame({
        "k": [1, 2, 3, 4, 5],
        "name": ["Loop", None, " \t", "", "Elm"],
        "height_m": [1.0, float("nan"), None, 2.0, 3.0],
    }))

    name, height, unique, within, among = _answers(
        art_id,
        {"check": "notEmpty", "column": "name"},
        {"check": "notEmpty", "column": "height_m"},
        {"check": "unique", "column": "height_m"},
        {"check": "range", "column": "height_m", "min": 1},
        {"check": "among", "column": "height_m", "values": [1, 2, 3]},
    )

    assert (name["failing"], [row["k"] for row in name["rows"]]) == (3, [2, 3, 4])
    assert (height["failing"], [row["height_m"] for row in height["rows"]]) == (2, [None, None])
    assert [answer["passed"] for answer in (unique, within, among)] == [True, True, True]


def test_unique_fails_every_row_whose_value_another_row_holds(here):
    """Each row whose value another row holds too fails unique, and its rows
    show the rows of one value together."""
    import pandas as pd

    art_id = _stored(pd.DataFrame({"building_id": [7, 3, 9, 3, 7, 7, 1], "n": range(7)}))

    (answer,) = _answers(art_id, {"check": "unique", "column": "building_id"})

    assert (answer["passed"], answer["failing"]) == (False, 5)
    assert [(row["building_id"], row["n"]) for row in answer["rows"]] == [(7, 0), (7, 4), (7, 5), (3, 1), (3, 3)]


def test_each_bound_of_a_range(here):
    """min and max hold their value, above and below do not, and a date
    given as a text bounds a column of times."""
    art_id = _stored(_buildings())

    def failing(**bounds):
        (answer,) = _answers(art_id, {"check": "range", "column": "height_m", **bounds})
        return sorted(row["height_m"] for row in answer["rows"])

    assert failing(min=40) == [12.0]
    assert failing(above=40) == [12.0, 40.0]
    assert failing(max=210.5) == [250.0]
    assert failing(below=210.5) == [210.5, 250.0]
    assert failing(min=20, max=100) == [12.0, 210.5, 250.0]
    (answer,) = _answers(art_id, {"check": "range", "column": "measured", "min": "2021-03-02", "below": "2022-01-09"})
    assert [row["name"] for row in answer["rows"]] == ["Loop", "Elm", "Pier"]


def test_among_and_rows(here):
    """among fails each row whose value is not in its list; rows passes a
    row count within its bounds and answers the count."""
    art_id = _stored(_buildings())

    among, few, many = _answers(
        art_id,
        {"check": "among", "column": "name", "values": ["Loop", "Ridge"]},
        {"check": "rows", "min": 6},
        {"check": "rows", "max": 5},
    )

    assert (among["failing"], [row["name"] for row in among["rows"]]) == (3, ["1 OR 1=1", "Elm", "Pier"])
    assert few == {"passed": False, "count": 5}
    assert many == {"passed": True, "count": 5}


def test_a_column_is_found_by_its_name_alone(here):
    """A column's name is matched exactly, never read as SQL: a name that
    ends a quote and drops a table is no column of the table, and its check
    fails saying so while the others run; a column named so is read as any
    other."""
    art_id = _stored(_buildings())

    absent, named, after = _answers(
        art_id,
        {"check": "notEmpty", "column": 'x"; DROP TABLE t; --'},
        {"check": "range", "column": 'x"; DROP', "max": 3},
        {"check": "column", "column": "building_id"},
    )

    assert absent == {"passed": False, "reason": "no-column"}
    assert (named["failing"], [row['x"; DROP'] for row in named["rows"]]) == (2, [4, 5])
    assert after == {"passed": True}


def test_a_value_is_compared_as_it_is_written(here):
    """A value is compared as a value, never read as SQL: among
    ``1 OR 1=1`` holds the one row whose name it is, and as a bound of a
    column of numbers it is refused 400, saying so."""
    art_id = _stored(_buildings())

    (answer,) = _answers(art_id, {"check": "among", "column": "name", "values": ["1 OR 1=1"]})
    assert answer["failing"] == 4
    assert "1 OR 1=1" not in [row["name"] for row in answer["rows"]]
    status, body = _check(art_id, [{"check": "range", "column": "height_m", "min": "1 OR 1=1"}])
    assert (status, body["error"], body["meta"]) == (400, "not-comparable", {"column": "height_m"})
    assert "'1 OR 1=1'" in body["message"]


def _checked(frame, folder, *checks):
    """Each check's answer on the table *frame* as the read makes it, handed
    the table itself (``checks.checked``), with DuckDB spilling in *folder*."""
    from utk_curio.sandbox.reads import checks as reads_checks

    return reads_checks.checked(frame, {"checks": list(checks)}, str(folder))["checks"]


def test_a_column_of_two_kinds_fails_its_check(tmp_path):
    """A check of a column whose values are of two kinds fails, saying so,
    and a type check names the kind it found."""
    import pandas as pd

    frame = pd.DataFrame({"w": ["a", "b"], "mixed": [1, "one"]})

    mixed, kind, text = _checked(
        frame, tmp_path,
        {"check": "notEmpty", "column": "mixed"},
        {"check": "type", "column": "mixed", "type": "number"},
        {"check": "type", "column": "w", "type": "date"},
    )

    assert mixed == {"passed": False, "reason": "mixed"}
    assert kind == {"passed": False, "reason": "mixed", "type": "mixed"}
    assert text == {"passed": False, "type": "text"}


def test_a_failing_rows_values_are_kept_as_json_holds_them(tmp_path):
    """A failing row keeps an infinity as its text, a missing time as null,
    a time as its ISO text, bytes by their count and a text longer than
    2,000 characters by its length, never a part of it."""
    import pandas as pd

    frame = pd.DataFrame({
        "height_m": [float("inf"), -1.0],
        "measured": pd.to_datetime(["2021-03-01 10:30", None]),
        "note": ["k" * 2_500, "short"],
        "raw": [b"\x00\x01\x02", b""],
    })

    (answer,) = _checked(frame, tmp_path, {"check": "range", "column": "height_m", "min": 0, "max": 100})

    assert answer["rows"] == [
        {"height_m": "inf", "measured": "2021-03-01T10:30:00", "note": "<a text of 2,500 characters>",
         "raw": "<3 bytes>"},
        {"height_m": -1.0, "measured": None, "note": "short", "raw": "<0 bytes>"},
    ]


def test_a_geo_tables_geometry(here):
    """A geo table's geometry is a column of the kind geometry, whose empty
    or missing shapes fail notEmpty, shown by their kind; a check that
    compares values of it is refused 400."""
    import geopandas as gpd
    from shapely.geometry import Point

    parks = _stored(gpd.GeoDataFrame({"park": ["p1", "p2", "p3"]},
                                     geometry=[Point(0, 0), Point(), Point(1, 1)], crs="EPSG:4326"))

    kind, empty = _answers(parks, {"check": "type", "column": "geometry", "type": "geometry"},
                           {"check": "notEmpty", "column": "geometry"})
    assert kind == {"passed": True, "type": "geometry"}
    assert (empty["failing"], empty["rows"]) == (1, [{"geometry": "<Point>", "park": "p2"}])
    status, body = _check(parks, [{"check": "unique", "column": "geometry"}])
    assert (status, body["error"]) == (400, "not-comparable")


@pytest.mark.parametrize("checks", [
    [],
    [{"check": "column", "column": "height_m"}] * 11,
    [{"check": "sum", "column": "height_m"}],
    [{"check": "range", "column": "height_m"}],
    [{"check": "range", "column": "height_m", "min": 1, "above": 0}],
    [{"check": "type", "column": "height_m", "type": "integer"}],
    [{"check": "among", "column": "name", "values": []}],
    [{"check": "rows", "min": -1}],
    [{"check": "notEmpty", "column": "name", "where": "1=1"}],
], ids=["none", "eleven", "unknown", "no-bound", "two-lower-bounds", "unknown-type", "no-values",
        "negative-rows", "unknown-field"])
def test_a_malformed_check_is_refused(here, checks):
    """No checks, more than 10, a check not on the list, one with a field it
    does not take or without one it needs, are refused 400."""
    art_id = _stored(_buildings())

    status, body = _check(art_id, checks)

    assert (status, body["error"]) == (400, "bad-read")


def test_a_body_names_its_match_or_its_checks(here):
    """A body that names both a match and checks, or checks that are no
    list, is refused 400; a match alone is answered as before; a stored
    output that is no table is refused 422, and one stored under another
    session is not found."""
    art_id = _stored(_buildings())
    listed = _stored([1, 2, 3])
    match = {"field": "building_id", "where": {"column": "height_m", "op": ">", "value": 200}}
    checks = [{"check": "column", "column": "name"}]

    assert _post(art_id, {"match": match, "checks": checks})[0] == 400
    assert _post(art_id, {"checks": {"check": "column", "column": "name"}})[0] == 400
    assert _post(art_id, {"match": match}) == (200, {"field": "building_id", "values": [1142, 1207], "rows": 2})
    status, body = _check(listed, checks)
    assert (status, body["error"]) == (422, "not-a-table")
    status, body = _check(art_id, checks, session="another")
    assert (status, body["error"]) == (404, "not-found")


@pytest.mark.parametrize("kept", ["in-the-store", "a-saved-output"])
def test_checks_are_read_in_a_child(read_children, monkeypatch, kept):
    """The checks of a table, stored or a dataflow's saved output, answer
    what they answer with isolation off, made in one child."""
    from utk_curio.sandbox.app import api

    params = {}
    if kept == "in-the-store":
        art_id = _stored(_buildings())
    else:
        art_id = "1700000000000_9e0d0b1f"
        saved = read_children.folder / "saved" / f"{art_id}.parquet"
        saved.parent.mkdir()
        _buildings().to_parquet(saved)
        params["savedPath"] = str(saved)
    checks = [{"check": "range", "column": "height_m", "min": 50}, {"check": "rows", "max": 4}]

    isolated = _check(art_id, checks, **params)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _check(art_id, checks, **params)

    assert isolated[0] == 200, isolated
    assert [answer["failing"] for answer in isolated[1]["checks"][:1]] == [2]
    assert isolated[1]["checks"][1] == {"passed": False, "count": 5}
    assert in_process == isolated
    assert read_children.reads() == ["output.check"], "no child made the checks"
