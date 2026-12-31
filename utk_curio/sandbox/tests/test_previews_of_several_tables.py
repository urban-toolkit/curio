"""A preview of a result that holds several tables: ``/get`` asked for its
first rows (``maxRows``) answers those of each table in it, on its own or in a
dict, a list or a tuple, with how many the table has, and reads no table
further. What is no table comes whole.

Each result is read with isolation on, where a table with shapes and a saved
bundle are read in a process of their own (``read_children`` in conftest.py),
then with it off, from the store and from a dataflow's saved output
(``savedPath``). The last test is an agent's read, which goes through the
backend's reader.
"""
from __future__ import annotations

import json
import shutil

import pytest

from .test_confined_reads import _get, _the_backend_asks_this_sandbox

#: The rows a page's preview asks for (``routes.relay_preview``).
ASKED = 100
#: The rows of a long table: its file has several row groups
#: (``codec.PARQUET_ROW_GROUP_ROWS``).
LONG = 40_000
#: The output a saved bundle or table is of.
SAVED = "1700000000000_7ab1e5e7"


def _plain(rows=LONG):
    """A table whose cells hold dicts, which its file keeps as text, read
    from a bundle's part labelled ``The trips``."""
    import pandas as pd

    frame = pd.DataFrame({
        "trip": range(rows), "note": [f"trip {index}" for index in range(rows)],
        "cells": [{"index": index} for index in range(rows)],
    })
    frame.__dict__["metadata"] = {"partLabel": "The trips"}
    return frame


def _geo(rows=LONG):
    """A table with shapes, a layer named ``places``."""
    import geopandas as gpd

    frame = gpd.GeoDataFrame(
        {"place": range(rows)}, crs="EPSG:4326",
        geometry=gpd.points_from_xy([index % 360 - 180 for index in range(rows)], [index % 170 - 85 for index in range(rows)]),
    )
    frame.__dict__["metadata"] = {"name": "places", "layerType": "points"}
    return frame


def _cut(envelope):
    """*envelope*, what ``/get`` answers for a whole value, as its preview has
    to be: each table in it cut to its first rows and marked."""
    kind, data = envelope["dataType"], envelope["data"]
    if kind == "dataframe":
        total = len(next(iter(data.values())))
        rows = {name: cells[:ASKED] for name, cells in data.items()}
    elif kind == "geodataframe":
        total = len(data["features"])
        rows = {**data, "features": data["features"][:ASKED]}
    elif kind in ("list", "outputs"):
        return {**envelope, "data": [_cut(item) for item in data]}
    elif kind == "dict" and all(isinstance(item, dict) and "dataType" in item for item in data.values()):
        return {**envelope, "data": {key: _cut(item) for key, item in data.items()}}
    else:
        return envelope
    return {**envelope, "data": rows, "preview": True, "previewRows": min(ASKED, total), "totalRows": total}


def _tables(envelope, place=""):
    """Each table in *envelope* by its place: the rows it holds, those it says
    it holds, and those it says the table has."""
    kind, data = envelope["dataType"], envelope["data"]
    if kind in ("dataframe", "geodataframe"):
        held = data["features"] if kind == "geodataframe" else next(iter(data.values()), [])
        return {place: (len(held), envelope.get("previewRows"), envelope.get("totalRows"))}
    items = data.items() if isinstance(data, dict) else enumerate(data) if isinstance(data, list) else ()
    return {
        at: rows for key, item in items if isinstance(item, dict) and "dataType" in item
        for at, rows in _tables(item, f"{place}/{key}").items()
    }


def _saved(folder, value):
    """*value*, one table, or a dict, a list or a tuple of tables, as an
    install saves one in *folder*: each table's file as the store keeps it,
    with its decode record beside it, and a bundle's ``bundle.json``. The path
    of the file the backend names for it."""
    from utk_curio.sandbox.util import parsers

    data = folder / "datasets" / "computed.node@1" / "data"
    (data / "parts").mkdir(parents=True)

    def kept(table, name):
        kind, _int, _float, file, record, _blob = parsers.stored_row(parsers.save_to_duckdb(table))
        shutil.copy(parsers._resolve_stored_artifact_path(file), data / name)
        if record:
            (data / f"{name}.decode.json").write_text(record, encoding="utf-8")
        return {"kind": kind, "format": "parquet", "file": f"data/{name}"}

    if not isinstance(value, (dict, list, tuple)):
        kept(value, f"{SAVED}.parquet")
        return data / f"{SAVED}.parquet"
    entries = value.items() if isinstance(value, dict) else ((None, table) for table in value)
    parts = [
        {"index": index, **({} if key is None else {"key": key}), **kept(table, f"parts/{index:02d}.parquet")}
        for index, (key, table) in enumerate(entries)
    ]
    bundle = data / "bundle.json"
    bundle.write_text(json.dumps({
        "version": 1, "parentArtifactId": SAVED, "container": type(value).__name__, "parts": parts,
    }), encoding="utf-8")
    return bundle


def _damage_past_the_first_rows(path):
    """Overwrite every row group of the Parquet file at *path* but its first,
    so a read of any row past that one fails."""
    import pyarrow.parquet as pq

    metadata = pq.read_metadata(path)
    assert metadata.num_row_groups > 1, f"{path} holds its {metadata.num_rows} rows in one row group"
    with open(path, "r+b") as file:
        for group in range(1, metadata.num_row_groups):
            for column in range(metadata.num_columns):
                chunk = metadata.row_group(group).column(column)
                file.seek(chunk.dictionary_page_offset or chunk.data_page_offset)
                file.write(b"\xff" * chunk.total_compressed_size)


#: How a result is kept, and what its preview then holds of each table.
FIRST = (ASKED, ASKED, LONG)
LONG_RESULTS = {
    "a-dict": (lambda: {"trips": _plain(), "places": _geo()}, {"/trips": FIRST, "/places": FIRST}),
    "a-dict-of-plain-tables": (lambda: {"trips": _plain(), "again": _plain()}, {"/trips": FIRST, "/again": FIRST}),
    "a-list": (lambda: [_geo(), _plain()], {"/0": FIRST, "/1": FIRST}),
    "a-tuple": (lambda: (_plain(), _geo()), {"/0": FIRST, "/1": FIRST}),
    "a-list-and-a-dict-in-a-dict": (
        lambda: {"both": [_plain(), _geo()], "deeper": {"one": _geo()}},
        {"/both/0": FIRST, "/both/1": FIRST, "/deeper/one": FIRST},
    ),
    "one-table": (_plain, {"": FIRST}),
    "one-geo-table": (_geo, {"": FIRST}),
}


@pytest.mark.parametrize("made, kept", [
    *((made, "in-the-store") for made in LONG_RESULTS),
    # An install saves the tables of one tuple, list or dict, none of another in it.
    *((made, "a-saved-output") for made in LONG_RESULTS if made != "a-list-and-a-dict-in-a-dict"),
])
def test_a_preview_holds_the_first_rows_of_each_table_and_reads_no_further(read_children, monkeypatch, made, kept):
    """The preview is ``/get``'s answer with each table cut to its first 100
    rows and marked with how many it has. Then every row past the first ones
    is damaged in each table's file: the preview is the same, while ``/get``
    can no longer answer."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    make, expected = LONG_RESULTS[made]
    if kept == "in-the-store":
        art_id, params = save_to_duckdb(make()), {}
    else:
        art_id, params = SAVED, {"savedPath": str(_saved(read_children.folder, make()))}
    status, whole = _get(art_id, **params)
    assert status == 200, whole[:500]
    for path in read_children.folder.rglob("*.parquet"):
        _damage_past_the_first_rows(path)

    before = len(read_children.reads())
    preview = _get(art_id, maxRows=ASKED, **params)
    in_children = read_children.reads()[before:]
    isolated = preview, _get(art_id, **params)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _get(art_id, maxRows=ASKED, **params), _get(art_id, **params)

    bundle = kept == "a-saved-output" and not made.startswith("one-")
    assert in_children == (["artifact.envelope"] if bundle or "geodataframe" in whole else [])
    for (status, body), (whole_status, _damaged) in (isolated, in_process):
        assert status == 200, body[:500]
        assert _tables(json.loads(body)) == expected
        assert json.loads(body) == _cut(json.loads(whole))
        assert whole_status == 500, "a read of every row met no damage"


def test_a_preview_holds_short_tables_whole_and_all_that_is_no_table(read_children, monkeypatch):
    """Of one dict: a table of fewer rows than a preview shows, two with
    none, one with rows and no column, one whose index only a row past the
    first ones tells from row numbers, a list of as many texts as a menu
    takes, and the other values of a node."""
    import pandas as pd

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    names = [f"name {index}" for index in range(5000)]
    levels = pd.DataFrame({"v": range(250)}, index=pd.Index([*range(249), "last"], dtype=object))
    art_id = save_to_duckdb({
        "few": _plain(3), "none": _plain(3).head(0), "no places": _geo(3).head(0), "levels": levels,
        "no columns": pd.DataFrame(index=range(250)), "names": names, "count": 3, "text": "x", "nothing": None,
        "json": {"rows": list(range(300))},
    })
    whole = json.loads(_get(art_id)[1])

    isolated = _get(art_id, maxRows=ASKED)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _get(art_id, maxRows=ASKED)

    for status, body in (isolated, in_process):
        assert status == 200, body[:500]
        preview = json.loads(body)
        assert _tables(preview) == {
            "/few": (3, 3, 3), "/none": (0, 0, 0), "/no places": (0, 0, 0), "/levels": (100, 100, 250),
            "/no columns": (0, 100, 250),
        }
        assert preview["data"]["levels"]["indexColumns"] == ["index"]
        assert [item["data"] for item in preview["data"]["names"]["data"]] == names
        for envelope in (preview, whole):
            # Its rows are no part of its envelope but for the marks.
            envelope["data"].pop("no columns", None)
        assert preview == _cut(whole)
    assert "preview" not in whole and not any("preview" in item for item in whole["data"].values())


def test_an_agent_is_told_how_many_rows_each_table_of_a_tuple_has(workspace, monkeypatch):
    """``node.output.read`` of a tuple of long tables, through the backend's
    reader and this sandbox's ``/get``: the first rows of each, and how many
    it has. Read whole, the tuple is past what a read holds, and the agent was
    told so in their place."""
    from utk_curio.backend.app.agents.application import node_outputs
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    monkeypatch.setattr(api, "_isolation_state", False)
    _the_backend_asks_this_sandbox(monkeypatch)
    monkeypatch.setattr(output_reads, "sandbox_request", sandbox_client.sandbox_request)
    read = output_reads.OutputRead(file_name=save_to_duckdb((_plain(), _geo())), session=None, saved_path=None)

    told = node_outputs.described(node_outputs.first_rows(read, account=None, kind="outputs"), {})

    assert told["kind"] == "parts", told
    assert [(part["kind"], part["rowCount"], len(part["sampleRows"])) for part in told["parts"]] == [
        ("table", LONG, 3), ("geotable", LONG, 3),
    ]
