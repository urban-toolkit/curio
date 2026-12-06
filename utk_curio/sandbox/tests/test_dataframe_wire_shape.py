"""The wire shape of a DataFrame, pinned (#194).

``parseOutput`` is the only thing that decides what a ``dataframe`` payload
looks like to the browser, and every custom-UI node that reads one depends on
the answer. A node written against the *other* plausible encoding, a row map,
which a bare ``DataFrame.to_dict()`` produces, finds no frame: it renders its
"connect something upstream" hint forever, and nothing throws.

The ``--with-ui`` scaffold (``scripts/new_package.py``) accepts both encodings.
This file pins the one Curio actually sends, so a change here fails loudly
instead of silently emptying every custom-UI node that consumes a DataFrame.
"""
import json

import pandas as pd
import pytest

from utk_curio.sandbox.util.parsers import parseOutput


def test_a_dataframe_is_column_to_list():
    df = pd.DataFrame(
        {"population": [2746, 8804, 12], "name": ["Andersonville", "Loop", "Tiny"]}
    )

    out = parseOutput(df)

    assert out["dataType"] == "dataframe"
    # Column-oriented, and each column an ARRAY (`to_dict(orient='list')`), not
    # an object keyed by row index. This is the whole contract.
    assert out["data"] == {
        "population": [2746, 8804, 12],
        "name": ["Andersonville", "Loop", "Tiny"],
    }
    for column in out["data"].values():
        assert isinstance(column, list), (
            "a column arrived as something other than a list; every custom-UI "
            "node that reads a DataFrame is written against the list form"
        )


def test_row_order_is_positional():
    # The row index is the position in each column's list. A node filtering
    # rows relies on the columns staying aligned with one another.
    df = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})

    data = parseOutput(df)["data"]

    assert data["a"] == [1, 2, 3]
    assert data["b"] == ["x", "y", "z"]
    assert len(data["a"]) == len(data["b"])


def test_an_empty_dataframe_still_names_its_columns():
    # An empty result must not look like "no columns" — a node would then show
    # its connect-upstream hint rather than an honest zero-row state.
    df = pd.DataFrame({"population": [], "name": []})

    out = parseOutput(df)

    assert out["dataType"] == "dataframe"
    assert set(out["data"]) == {"population", "name"}
    assert out["data"]["population"] == []


def test_the_columns_keep_the_frames_own_order_through_json():
    # Example 26's Summarize returns its means as [sensor, pm25_mean]. The
    # schema and the data are JSON objects, whose keys the sandbox's jsonify
    # sorts, so pm25_mean came first in every preview. The frame's columns ride
    # along as a list, which keeps its order.
    from flask import Flask

    means = pd.DataFrame({"sensor": ["sensor_A", "sensor_B"], "pm25_mean": [8.041667, 10.041667]})
    out = parseOutput(means)
    assert out["columns"] == ["sensor", "pm25_mean"]

    # As /get-preview answers it: a tuple of two frames, through Flask's JSON.
    peaks = pd.DataFrame({"sensor": ["sensor_A", "sensor_B"], "pm25_peak": [11.0, 13.0]})
    sent = json.loads(Flask(__name__).json.dumps(parseOutput((means, peaks))))
    assert [part["columns"] for part in sent["data"]] == [["sensor", "pm25_mean"], ["sensor", "pm25_peak"]]


def test_the_envelope_names_the_index_levels_among_the_columns():
    # trips.groupby(['borough', 'mode'])[['n']].sum() shows borough and mode
    # as its first columns, beside n, but the next node holds them as its
    # index: input_0['borough'] raises KeyError there. The envelope names
    # them, as the page shows them, so their chips can say so.
    trips = pd.DataFrame({
        "borough": ["Bronx", "Queens", "Bronx"], "mode": ["bike", "bus", "bus"], "n": [1, 2, 3],
    })

    by_borough = parseOutput(trips.groupby("borough")[["n"]].sum())
    by_mode = parseOutput(trips.groupby(["borough", "mode"])[["n"]].sum())
    by_text = parseOutput(trips.set_axis(pd.Index(["a", "b", "c"])))

    assert by_borough["columns"] == ["borough", "n"]
    assert by_borough["indexColumns"] == ["borough"]
    assert by_mode["columns"] == ["borough", "mode", "n"]
    assert by_mode["indexColumns"] == ["borough", "mode"]
    # An index with no name is the level the page shows as `index`.
    assert by_text["columns"] == ["index", "borough", "mode", "n"]
    assert by_text["indexColumns"] == ["index"]


def test_row_numbers_are_no_index_level():
    # Row numbers show as no column (codec._only_row_numbers), so the
    # envelope names no level: every column is a column of the next node.
    trips = pd.DataFrame({"borough": ["Bronx", "Queens", "Bronx"], "n": [1, 2, 3]})

    assert parseOutput(trips)["indexColumns"] == []
    assert parseOutput(trips[trips.n > 1])["indexColumns"] == []


def test_the_envelope_names_the_levels_reset_index_makes_columns_of_their_names():
    # The chips say how the next node reads a level: input_0.reset_index()
    # when it makes a column of exactly the name the page shows, else by the
    # level's place in the index. A level kept beside its own column shows as
    # level_0, and reset_index() raises (borough exists); a level named by a
    # number makes a column labelled 2023, not "2023".
    trips = pd.DataFrame({
        "borough": ["Bronx", "Queens", "Bronx"], "mode": ["bike", "bus", "bus"], "n": [1, 2, 3],
    })

    by_mode = parseOutput(trips.groupby(["borough", "mode"])[["n"]].sum())
    kept = parseOutput(trips.set_index("borough", drop=False))
    by_number = parseOutput(trips.set_index(trips.borough.rename(2023)))

    assert by_mode["resettableIndexColumns"] == ["borough", "mode"]
    assert kept["indexColumns"] == ["level_0"]
    assert kept["resettableIndexColumns"] == []
    assert by_number["indexColumns"] == ["2023"]
    assert by_number["resettableIndexColumns"] == []
    assert parseOutput(trips)["resettableIndexColumns"] == []


def test_each_table_of_a_dict_names_its_index_levels():
    # A Python node's dict of tables is its layers, each a table's envelope:
    # a layer's chips mark its levels as an input's do.
    trips = pd.DataFrame({"borough": ["Bronx", "Queens"], "n": [1, 2]})

    sent = parseOutput({"trips": trips.groupby("borough")[["n"]].sum(), "rows": trips})

    assert sent["data"]["trips"]["indexColumns"] == ["borough"]
    assert sent["data"]["trips"]["resettableIndexColumns"] == ["borough"]
    assert sent["data"]["rows"]["indexColumns"] == []
    assert sent["data"]["rows"]["resettableIndexColumns"] == []


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        (float("nan"), None),
        (float("inf"), None),
        (float("-inf"), None),
    ],
)
def test_missing_values_survive_as_null(value, expected):
    # `normalize_dataframe_for_json` runs first; a NaN or an infinity that
    # reached the browser as a raw float would break `JSON.parse` on the
    # other side.
    df = pd.DataFrame({"population": [1, value]})

    data = parseOutput(df)["data"]

    assert data["population"][1] is expected


def test_text_that_starts_with_a_brace_and_is_no_json_goes_as_it_is_and_prints_nothing(capsys):
    # The JSON route parses each text of an object column that starts with
    # "{" (codec.safe_json_loads), and printed a line for each one that is
    # no JSON: 4,700 lines for one /get of a table indexed by a level that
    # holds '{x}' every 7th row. Such text goes as it is, and text that is
    # JSON goes parsed, as before, with nothing printed.
    frame = pd.DataFrame(
        {"v": ["{name}-0", "{", ' {"k": 1}', "a", 1]},
        index=pd.Index(["{x}", "{x}-1", "b", 2, "{"], dtype=object, name="tag"),
    )

    sent = parseOutput(frame)

    assert sent["data"] == {
        "tag": ["{x}", "{x}-1", "b", 2, "{"],
        "v": ["{name}-0", "{", {"k": 1}, "a", 1],
    }
    assert capsys.readouterr() == ("", "")
