"""``/output-match``: the key values of the rows of a stored table a
selection names (the read ``output.match``, ``sandbox/reads/matches.py``),
which an agent's ``view.select`` asks for.

A condition on one column (``where``) and the rows with the largest or the
smallest values of a column (``top``) give the key column's values, each
once, as JSON keeps them (a number as a number, a text as a text); a list of
key values (``values``) gives those the column holds, as it holds them, and
those it does not. A ``top`` whose cut falls in a tie names what ties past
it. At most 10,000: more is refused with the count. A column
is found by its name alone and a value is compared as a value, so a name or
a value that reads as SQL is only a name or a value. The tests from
:func:`test_where_gives_each_key_of_the_rows_it_holds_once` to
:func:`test_a_value_that_is_no_table_is_refused` make the read with
isolation off; :func:`test_a_match_is_read_in_a_child` makes it in a
process of its own, as a hosted sandbox does.
"""
from __future__ import annotations

import json

import pytest


def _buildings():
    """A table of buildings: an id that names each row, a few of them twice,
    a name, a height and a column whose name reads as SQL."""
    import pandas as pd

    return pd.DataFrame({
        "building_id": [1142, 1207, 1099, 1500, 1142],
        "name": ["Loop", "Ridge", "1 OR 1=1", "Elm", "Loop annex"],
        "height_m": [250.0, 210.5, None, 90.0, 260.0],
        'x"; DROP': [1, 2, 3, 4, 5],
    })


def _stored(value, session="mine"):
    """*value* stored as a node's output under *session*: its id."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, session_id=session)


def _match(art_id, match, session="mine", **params):
    """What ``/output-match`` answers for *art_id* under *session*: its
    status, and its body as JSON."""
    from utk_curio.common.kept_sessions import SESSION_HEADER
    from utk_curio.sandbox.app import app

    response = app.test_client().post(
        "/output-match", query_string={"fileName": art_id, **params}, headers={SESSION_HEADER: session},
        json={"match": match},
    )
    try:
        return response.status_code, json.loads(response.get_data(as_text=True))
    finally:
        response.close()


@pytest.fixture
def here(workspace, monkeypatch):
    """A sandbox whose isolation is off: its reads are made in its process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


def test_where_gives_each_key_of_the_rows_it_holds_once(here):
    """A condition gives the key of each row it holds, each once, in the
    order of their first row, and counts the rows; a number given as a text
    compares as the number."""
    art_id = _stored(_buildings())

    for value in (200, "200"):
        status, body = _match(art_id, {"field": "building_id", "where": {"column": "height_m", "op": ">", "value": value}})
        assert status == 200, body
        assert body == {"field": "building_id", "values": [1142, 1207], "rows": 3}


def test_each_comparison_and_in(here):
    """Each comparison ``where`` takes, and ``in`` with a list."""
    art_id = _stored(_buildings())

    def keys(op, value, column="height_m"):
        status, body = _match(art_id, {"field": "building_id", "where": {"column": column, "op": op, "value": value}})
        assert status == 200, body
        return body["values"]

    assert keys("=", 90) == [1500]
    assert keys("!=", 90) == [1142, 1207]
    assert keys("<", 250) == [1207, 1500]
    assert keys("<=", 250) == [1142, 1207, 1500]
    assert keys(">=", 260) == [1142]
    assert keys("in", ["Elm", "Ridge", "Nowhere"], column="name") == [1207, 1500]


def test_top_ranks_rows_and_names_each_key_once(here):
    """``top`` takes the n rows with the largest or the smallest values of a
    column, a row with no value left out, and names each key once."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"field": "building_id", "top": {"column": "height_m", "n": 3, "order": "largest"}})
    assert status == 200, body
    assert body == {"field": "building_id", "values": [1142, 1207], "rows": 3}
    status, body = _match(art_id, {"field": "building_id", "top": {"column": "height_m", "n": 1, "order": "smallest"}})
    assert (status, body["values"]) == (200, [1500])


def test_a_top_whose_cut_falls_in_a_tie_names_what_ties_past_it(here):
    """When rows past a ``top``'s cut hold the value of the last row it took,
    only their order in the table left them out, and the match says so
    (``tie``): that value, how many key values of those rows it did not take,
    and the first of them; with ``rows``, how many of those rows and their
    positions. A cut that falls between two values says nothing more."""
    import pandas as pd

    from utk_curio.sandbox.reads import matches

    art_id = _stored(pd.DataFrame({"building_id": [11, 36, 22, 78, 36, 64],
                                   "height_m": [200.0, 140.8, 90.0, 140.8, 140.8, 140.8]}))
    top = {"column": "height_m", "n": 2, "order": "largest"}

    status, body = _match(art_id, {"field": "building_id", "top": top})
    assert status == 200, body
    # 36 ties past the cut too, and was taken: it is no value left out.
    assert body == {"field": "building_id", "values": [11, 36], "rows": 2,
                    "tie": {"at": 140.8, "count": 2, "values": [78, 64]}}
    status, body = _match(art_id, {"top": top, "rows": 50})
    assert status == 200, body
    assert (body["count"], [row["row"] for row in body["rows"]]) == (2, [0, 1])
    assert body["tie"] == {"at": 140.8, "count": 3, "positions": [3, 4, 5]}

    status, body = _match(art_id, {"field": "building_id", "top": {**top, "n": 1}})
    assert (status, body) == (200, {"field": "building_id", "values": [11], "rows": 1})
    status, body = _match(art_id, {"top": {**top, "n": 5}, "rows": 50})
    assert (status, body["count"]) == (200, 5) and "tie" not in body

    level = _stored(pd.DataFrame({"building_id": list(range(30)), "height_m": [100.0] * 30}))
    status, body = _match(level, {"field": "building_id", "top": {"column": "height_m", "n": 3}})
    assert (status, body["values"]) == (200, [0, 1, 2])
    assert body["tie"] == {"at": 100.0, "count": 27, "values": list(range(3, 3 + matches.TIED_NAMED))}
    status, body = _match(level, {"top": {"column": "height_m", "n": 3}, "rows": 50})
    assert body["tie"] == {"at": 100.0, "count": 27, "positions": list(range(3, 3 + matches.TIED_NAMED))}


def test_values_gives_those_the_key_column_holds_and_those_it_does_not(here):
    """A list of key values gives those the column holds, each as the column
    holds it (a number given as a text as the number), those it does not, and
    how many rows hold them."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"field": "building_id", "values": [1142, "1207", 999, "Loop"]})

    assert status == 200, body
    assert body == {"field": "building_id", "values": [1142, 1207], "missing": [999, "Loop"], "missingCount": 2,
                    "rows": 3}


def test_a_key_keeps_its_kind(here):
    """A key column's values come back as JSON keeps the column's kind: a
    text as a text, a number with a fraction as that number."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"field": "name", "where": {"column": "height_m", "op": ">", "value": 200}})
    assert (status, body["values"]) == (200, ["Loop", "Ridge", "Loop annex"])
    status, body = _match(art_id, {"field": "height_m", "where": {"column": "height_m", "op": "<", "value": 250}})
    assert (status, body["values"]) == (200, [210.5, 90.0])


def test_an_index_level_is_a_column(here):
    """A table's index level is a column, as the page shows it."""
    art_id = _stored(_buildings().set_index("building_id"))

    status, body = _match(art_id, {"field": "building_id", "where": {"column": "height_m", "op": ">", "value": 200}})

    assert (status, body["values"]) == (200, [1142, 1207])


def test_at_most_ten_thousand_keys_and_more_is_refused_with_the_count(here):
    """A match names at most 10,000 key values: 10,000 are answered, and one
    more is refused 413 with the count."""
    import pandas as pd

    from utk_curio.sandbox.reads import matches

    assert matches.MOST == 10_000
    many = _stored(pd.DataFrame({"k": range(10_001), "v": [1] * 10_001}))
    enough = _stored(pd.DataFrame({"k": range(10_000), "v": [1] * 10_000}))

    status, body = _match(enough, {"field": "k", "where": {"column": "v", "op": "=", "value": 1}})
    assert (status, len(body["values"])) == (200, 10_000)
    status, body = _match(many, {"field": "k", "where": {"column": "v", "op": "=", "value": 1}})
    assert status == 413
    assert body["error"] == "too-many" and body["meta"] == {"count": 10_001}
    assert "10,001" in body["message"]


@pytest.mark.parametrize("match", [
    {"field": "k", "values": list(range(10_001))},
    {"field": "k", "where": {"column": "v", "op": "in", "value": list(range(10_001))}},
    {"field": "k", "top": {"column": "v", "n": 10_001}},
], ids=["values", "in", "top"])
def test_more_than_ten_thousand_asked_is_refused(here, match):
    """A list of more than 10,000 values, an ``in`` list of more, and ``top``
    of more rows are refused 400."""
    import pandas as pd

    art_id = _stored(pd.DataFrame({"k": [1, 2], "v": [1, 2]}))

    status, body = _match(art_id, match)

    assert (status, body["error"]) == (400, "bad-read")


def test_a_column_is_found_by_its_name_alone(here):
    """A column's name is matched exactly, never read as SQL: a name that
    ends a quote and drops a table is no column of the table, refused 400
    naming the columns it has, and a column named so is read as any other."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"field": "building_id",
                                   "where": {"column": 'x"; DROP TABLE t; --', "op": ">", "value": 3}})
    assert (status, body["error"]) == (400, "no-column")
    assert "'height_m'" in body["message"]
    assert body["meta"] == {"column": 'x"; DROP TABLE t; --'}
    status, body = _match(art_id, {"field": "building_id", "where": {"column": 'x"; DROP', "op": ">", "value": 3}})
    assert (status, body["values"]) == (200, [1500, 1142])


def test_a_value_is_compared_as_it_is_written(here):
    """A value is compared as a value, never read as SQL: ``1 OR 1=1`` holds
    the one row whose name it is."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"field": "building_id", "where": {"column": "name", "op": "=", "value": "1 OR 1=1"}})
    assert status == 200, body
    assert body == {"field": "building_id", "values": [1099], "rows": 1}
    status, body = _match(art_id, {"field": "building_id", "values": ["1 OR 1=1"]})
    assert (status, body["values"], body["missing"]) == (200, [], ["1 OR 1=1"])


def test_a_value_that_does_not_compare_is_refused(here):
    """A value that is no value of its column's kind is refused 400, saying
    so."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"field": "building_id", "where": {"column": "height_m", "op": ">", "value": "tall"}})

    assert (status, body["error"]) == (400, "not-comparable")
    assert "'tall'" in body["message"]
    assert body["meta"] == {"column": "height_m"}


def test_a_key_column_of_another_kind_and_the_geometry_are_refused(here):
    """A key column of times is refused 422: a selection names rows by
    numbers or texts. A geo table's geometry is refused 400."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    times = _stored(pd.DataFrame({"at": pd.to_datetime(["2020-01-01", "2021-01-01"]), "v": [1, 2]}))
    parks = _stored(gpd.GeoDataFrame({"park": ["p1", "p2"], "area": [3.0, 1.0]},
                                     geometry=[Point(0, 0), Point(1, 1)], crs="EPSG:4326"))

    status, body = _match(times, {"field": "at", "where": {"column": "v", "op": ">", "value": 0}})
    assert (status, body["error"], body["meta"]) == (422, "key-not-comparable", {"column": "at"})
    status, body = _match(parks, {"field": "park", "where": {"column": "geometry", "op": "=", "value": 1}})
    assert (status, body["error"], body["meta"]) == (400, "not-comparable", {"column": "geometry"})
    status, body = _match(parks, {"field": "park", "top": {"column": "area", "n": 1}})
    assert (status, body["values"]) == (200, ["p1"])


def test_a_value_that_is_no_table_is_refused(here):
    """A stored output that is no table, a list, is refused 422, and one
    stored under another session is not found."""
    art_id = _stored([1, 2, 3])
    table = _stored(_buildings())

    status, body = _match(art_id, {"field": "k", "values": [1]})
    assert (status, body["error"]) == (422, "not-a-table")
    status, body = _match(table, {"field": "building_id", "values": [1142]}, session="another")
    assert (status, body["error"]) == (404, "not-found")


def _cells(row: dict, *names) -> dict:
    return {name: row["cells"][name] for name in names}


def test_rows_gives_how_many_match_and_the_first_at_their_positions(here):
    """With ``rows``, a match gives the rows themselves, as an agent's
    node.output.read reads them: how many match and at most that many of the
    first, each with its position in the table and its cells; ``where`` and
    ``values`` in the table's order, ``top`` in its rank. A name or a value
    that reads as SQL is only a name or a value."""
    art_id = _stored(_buildings())

    status, body = _match(art_id, {"where": {"column": "height_m", "op": ">", "value": 200}, "rows": 2})
    assert status == 200, body
    assert (body["count"], [row["row"] for row in body["rows"]]) == (3, [0, 1])
    assert _cells(body["rows"][0], "building_id", "name", "height_m", 'x"; DROP') == {
        "building_id": 1142, "name": "Loop", "height_m": 250.0, 'x"; DROP': 1}
    assert "notShown" not in body and "columnsElided" not in body

    status, body = _match(art_id, {"top": {"column": "height_m", "n": 2, "order": "largest"}, "rows": 50})
    assert (status, body["count"], [row["row"] for row in body["rows"]]) == (200, 2, [4, 0])
    status, body = _match(art_id, {"field": "building_id", "values": [1142, 9999], "rows": 50})
    assert (status, body["count"], [row["row"] for row in body["rows"]]) == (200, 2, [0, 4])
    assert (body["missing"], body["missingCount"]) == ([9999], 1)

    status, body = _match(art_id, {"where": {"column": "name", "op": "=", "value": "1 OR 1=1"}, "rows": 50})
    assert (status, body["count"], [row["row"] for row in body["rows"]]) == (200, 1, [2])
    assert body["rows"][0]["cells"]["height_m"] is None
    status, body = _match(art_id, {"where": {"column": 'x"; DROP', "op": ">=", "value": 4}, "rows": 50})
    assert (status, [row["row"] for row in body["rows"]]) == (200, [3, 4])


def test_rows_cuts_a_long_text_and_answers_a_rows_first_sixty_columns(here):
    import pandas as pd

    from utk_curio.sandbox.reads import matches

    wide = {"building_id": [1, 2], **{f"c{i}": ["t" * 300, "short"] for i in range(61)}}
    art_id = _stored(pd.DataFrame(wide))

    status, body = _match(art_id, {"field": "building_id", "values": [1, 2], "rows": 50})

    assert status == 200, body
    first = body["rows"][0]["cells"]
    assert first["c0"] == "t" * matches.MAX_CELL_CHARS + matches.CUT
    assert len(first) == matches.MAX_ROW_COLUMNS and "c59" not in first
    assert body["columnsElided"] == 2 and body["rows"][1]["cells"]["c0"] == "short"


def test_rows_is_a_whole_number_from_1_to_50(here):
    art_id = _stored(_buildings())

    for rows in (0, 51, True, "5", 2.5):
        status, body = _match(art_id, {"where": {"column": "height_m", "op": ">", "value": 0}, "rows": rows})
        assert (status, body["error"]) == (400, "bad-read"), rows


def test_at_gives_the_one_row_at_a_position_whole_and_refuses_one_past_the_end(here):
    """With ``at``, a match gives the row at that position, its cells whole,
    and how many rows the table holds, as node.output.picture reads the file
    a row names; a position past the end is refused with the count, and one
    that is no whole number from 0 is refused."""
    import pandas as pd

    art_id = _stored(pd.DataFrame({"photo": ["a.jpg", "b.jpg", "c.jpg"], "note": ["n" * 300, "", "c"]}))

    status, body = _match(art_id, {"at": 0})
    assert status == 200, body
    assert (body["count"], body["row"]) == (3, 0)
    assert _cells(body, "photo", "note") == {"photo": "a.jpg", "note": "n" * 300}
    status, body = _match(art_id, {"at": 2})
    assert (status, body["row"], body["cells"]["photo"]) == (200, 2, "c.jpg")

    status, body = _match(art_id, {"at": 3})
    assert (status, body["error"], body["meta"]) == (400, "no-row", {"count": 3})
    for at in (-1, "0", True, 1.5):
        status, body = _match(art_id, {"at": at})
        assert (status, body["error"]) == (400, "bad-read"), at
    status, body = _match(art_id, {"at": 0, "where": {"column": "photo", "op": "=", "value": "a.jpg"}})
    assert (status, body["error"]) == (400, "bad-read")


@pytest.mark.parametrize("kept", ["in-the-store", "a-saved-output"])
def test_a_match_is_read_in_a_child(read_children, monkeypatch, kept):
    """``/output-match`` of a table, stored or a dataflow's saved output,
    answers what it answers with isolation off, made in one child."""
    from utk_curio.sandbox.app import api

    params = {}
    if kept == "in-the-store":
        art_id = _stored(_buildings())
    else:
        art_id = "1700000000000_9e0d0b1e"
        saved = read_children.folder / "saved" / f"{art_id}.parquet"
        saved.parent.mkdir()
        _buildings().to_parquet(saved)
        params["savedPath"] = str(saved)
    match = {"field": "building_id", "top": {"column": "height_m", "n": 3, "order": "largest"}}

    isolated = _match(art_id, match, **params)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _match(art_id, match, **params)

    assert isolated == (200, {"field": "building_id", "values": [1142, 1207], "rows": 3}), isolated
    assert in_process == isolated
    assert read_children.reads() == ["output.match"], "no child made the match"
