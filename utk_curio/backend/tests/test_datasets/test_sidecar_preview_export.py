"""Regression tests for review finding B6 — preview/export must honor the
parquet object-column decode sidecar (<file>.decode.json), not show/emit raw JSON.
"""
from __future__ import annotations

import pandas as pd
import pytest

from utk_curio.sandbox.util import parsers


def _write_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    df = pd.DataFrame({"name": ["a", "b"], "tags": [{"k": "v"}, ["x", "y"]]})
    filename = parsers.save_dataset_parquet(df, "dataframe")
    assert filename is not None
    return tmp_path / filename


#: The isolation each Export below is made with: off, or on, where the read
#: that writes it (``geo.geojson``) is asked of the sandbox's ``/read``.
ISOLATION = pytest.mark.parametrize("isolation", ["off", "on"])


def _exported(path, monkeypatch, isolation):
    """``(payload, extension, mimetype)`` of the Export of the Parquet file
    at *path* (``listing._serialize_parquet_for_export``), with isolation
    off, or on, each ``/read`` the backend asks the sandbox for answered by
    its route in this process (``_support/sandbox_reads.py``)."""
    from utk_curio.backend.app.datasets.application.listing import _serialize_parquet_for_export
    from utk_curio.backend.tests._support import sandbox_reads

    with monkeypatch.context() as inside:
        if isolation == "on":
            inside.setenv("CURIO_ISOLATION", "fork")
            sandbox_reads.answered_here(inside)
        else:
            inside.delenv("CURIO_ISOLATION", raising=False)
        return _serialize_parquet_for_export(path)


def test_preview_decodes_object_columns(tmp_path, monkeypatch):
    from utk_curio.sandbox.util.tabular_preview import load_parquet_frame

    path = _write_dataset(tmp_path, monkeypatch)
    frame, total = load_parquet_frame(path)
    assert total == 2
    assert frame["tags"].tolist()[0] == {"k": "v"}
    assert frame["tags"].tolist()[1] == ["x", "y"]


@ISOLATION
def test_export_csv_decodes_object_columns(tmp_path, monkeypatch, isolation):
    path = _write_dataset(tmp_path, monkeypatch)
    payload, ext, _mime = _exported(path, monkeypatch, isolation)
    assert ext == ".csv"
    text = payload.decode("utf-8")
    # The dict cell must not appear double-quoted/JSON-escaped as "{""k"":""v""}".
    assert '""' not in text
    assert "{'k': 'v'}" in text or '{"k": "v"}' in text


def _saved_by_borough(tmp_path, monkeypatch):
    """A table saved from ``groupby('borough')``, and its file."""
    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    trips = pd.DataFrame({"borough": ["Bronx", "Queens", "Bronx"], "n": [1, 2, 3]})
    filename = parsers.save_dataset_parquet(trips.groupby("borough")[["n"]].sum(), "dataframe")
    assert filename is not None
    return tmp_path / filename


def test_the_preview_shows_the_index_of_a_saved_table(tmp_path, monkeypatch):
    """The file keeps the index (``codec._index_as_stored``), and the
    preview shows its levels as the first columns."""
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    rows, total, parsed = preview_parquet_file(_saved_by_borough(tmp_path, monkeypatch), row_limit=10)

    assert total == 2
    assert parsed["columns"] == ["borough", "n"]
    assert rows == [{"borough": "Bronx", "n": 4}, {"borough": "Queens", "n": 2}]


@ISOLATION
def test_the_export_writes_the_index_of_a_saved_table(tmp_path, monkeypatch, isolation):
    """The CSV export writes the index's levels under the names that the
    preview shows."""
    payload, ext, _mime = _exported(_saved_by_borough(tmp_path, monkeypatch), monkeypatch, isolation)

    assert ext == ".csv"
    assert payload.decode("utf-8") == "borough,n\nBronx,4\nQueens,2\n"


@ISOLATION
def test_the_export_of_a_saved_pivot_table_has_one_header_row(tmp_path, monkeypatch, isolation):
    """The labels of a ``pivot_table`` read back as a ``MultiIndex``, and
    pandas writes a header row for each level of it: the catalog's download
    gave ``pd.read_csv`` three rows for one. The CSV names each column as
    the preview shows it."""
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    trips = pd.DataFrame({"borough": ["Bronx", "Bronx"], "year": [2023, 2024], "value": [1, 2]})
    pivot = trips.pivot_table(index="borough", columns="year", values=["value"], aggfunc="sum")
    path = tmp_path / parsers.save_dataset_parquet(pivot, "dataframe")

    payload, _ext, _mime = _exported(path, monkeypatch, isolation)
    _rows, _total, parsed = preview_parquet_file(path, row_limit=10)

    assert payload.decode("utf-8") == 'borough,"(\'value\', 2023)","(\'value\', 2024)"\nBronx,1,2\n'
    assert parsed["columns"] == ["borough", "('value', 2023)", "('value', 2024)"]


def test_the_first_rows_that_a_fresh_process_samples_show_periods_and_intervals(tmp_path, monkeypatch):
    """The agents sample a dataset's first rows with pyarrow alone
    (``DatasetPreviewService.first_rows``). A fresh backend process had not
    registered pandas' types for periods and intervals, so it sampled
    January 2024 as ``648`` and ``(0, 2]`` as ``{"left": 0, "right": 2}``,
    where the catalog's preview shows their text. A new process samples the
    file that this process wrote."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = pd.DataFrame({
        "month": pd.PeriodIndex(["2024-01", None], freq="M"),
        "bin": pd.arrays.IntervalArray.from_breaks([0, 2, 5]),
    })
    path = tmp_path / parsers.save_dataset_parquet(frame, "dataframe")
    sampler = (
        "import json, sys\n"
        "from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService\n"
        "print(json.dumps(DatasetPreviewService().first_rows(sys.argv[1], 'parquet', limit=2, account=None)))\n"
    )
    root = Path(__file__).resolve().parents[4]

    run = subprocess.run(
        [sys.executable, "-c", sampler, str(path)], capture_output=True, text=True,
        cwd=root, env={**os.environ, "PYTHONPATH": str(root)}, timeout=120,
    )

    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout.strip().splitlines()[-1]) == [
        {"month": "2024-01", "bin": "(0, 2]"}, {"month": None, "bin": "(2, 5]"},
    ]


def test_the_first_rows_of_a_saved_table_with_no_columns_hold_nothing(tmp_path, monkeypatch):
    """A table with no columns (``df[[]]``) did not save: DuckDB stores no
    table with no columns. Its file holds its row numbers as its one column
    (``codec.holds_only_row_numbers``), which the agents' sample of its
    first rows leaves out: each row holds nothing."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    trips = pd.DataFrame({"n": [1, 2, 3]})
    filename = parsers.save_dataset_parquet(trips[[]], "dataframe")
    assert filename is not None, "a table with no columns did not save"
    path = tmp_path / filename

    assert DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None) == [{}, {}]
    assert DatasetPreviewService().first_rows(path, "parquet", limit=5, account=None) == [{}, {}, {}]


def test_the_first_rows_of_a_json_dataset_whose_read_cannot_be_made_now_are_its_refusal(tmp_path, monkeypatch):
    """The first rows of a JSON dataset whose read cannot be made now, here
    as the folder its page is written to cannot be made, are not rows it
    holds none of: the read's refusal is raised, 503
    ``runner-unavailable`` in its words, for the caller to tell."""
    import errno
    import json
    import os
    import tempfile

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.reads import ReadRefused

    path = tmp_path / "counts.json"
    path.write_text(json.dumps([{"area": "Loop", "count": 1}]), encoding="utf-8")
    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        if kwargs.get("prefix") == "curio-preview-":
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    with pytest.raises(ReadRefused) as refused:
        DatasetPreviewService().first_rows(path, "json", limit=2, account=None)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        503, "runner-unavailable", f"Could not make a folder for this read: {os.strerror(errno.ENOSPC)}",
    )


def test_the_first_rows_of_a_parquet_dataset_whose_read_cannot_be_made_now_are_its_refusal(tmp_path, monkeypatch):
    """The first rows of a Parquet dataset whose read cannot be made now,
    here as the folder its rows are written to cannot be made, are not rows
    it holds none of: the read's refusal is raised, 503
    ``runner-unavailable`` in its words, for the caller to tell."""
    import errno
    import os
    import tempfile

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.reads import ReadRefused

    path = tmp_path / "counts.parquet"
    pd.DataFrame({"area": ["Loop", "Pilsen"], "count": [1, 2]}).to_parquet(path)
    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        if kwargs.get("prefix") == "curio-preview-":
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    with pytest.raises(ReadRefused) as refused:
        DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        503, "runner-unavailable", f"Could not make a folder for this read: {os.strerror(errno.ENOSPC)}",
    )


def test_the_first_rows_of_a_json_dataset_that_is_not_there_are_none(tmp_path):
    """A JSON dataset whose file is not there has no first rows to read:
    they are None, as for a file that cannot be read, not rows it holds
    none of."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    assert DatasetPreviewService().first_rows(tmp_path / "gone.json", "json", limit=2, account=None) is None


def test_the_first_rows_of_an_uploaded_table_with_an_index_of_text_show_it_as_the_preview_does(tmp_path):
    """pandas' own ``to_parquet`` of a table with no columns and an index of
    text with no name, as a file uploaded to the Data Catalog can be, holds
    that index under the name of the writer's row numbers,
    ``__index_level_0__``. The agents' sample of its first rows took it for
    a table with no columns and gave rows that hold nothing; it shows the
    index as the catalog's preview does."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    path = tmp_path / "uploaded.parquet"
    pd.DataFrame(index=pd.Index(["a", "b", "c"])).to_parquet(path)

    rows, _total, parsed = preview_parquet_file(path, row_limit=2)

    assert parsed["columns"] == ["index"]
    assert rows == [{"index": "a"}, {"index": "b"}]
    assert DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None) == rows


_TRIPS = pd.DataFrame({"borough": ["Bronx", "Queens", "Bronx", "Kings"], "mode": ["bike", "bus", "bus", "bike"], "n": [1, 2, 3, 4]})
#: Two columns whose names are one name with no case: a reader calls the
#: second ``status_1``.
_TWINS = pd.DataFrame({"Status": [1, 2, 3, 4], "status": [5, 6, 7, 8]})
#: ``{label: (table, levels)}``: a table uploaded to the Data Catalog as
#: pandas' own ``to_parquet`` writes it, and the index levels the catalog's
#: preview shows as its first columns.
UPLOADED = {
    "a level kept beside its column": (_TRIPS.set_index("borough", drop=False), ["level_0"]),
    "Borough beside borough": (_TRIPS.set_index(_TRIPS["borough"].rename("Borough")), ["level_0"]),
    "a groupby": (_TRIPS.groupby(["borough", "mode"])[["n"]].sum(), ["borough", "mode"]),
    "an index of numbers with no name": (_TRIPS.set_axis(pd.Index([10, 20, 30, 40])), []),
    "an index of text with no name": (_TRIPS.set_axis(pd.Index(list("abcd"))), ["index"]),
    "a named RangeIndex": (_TRIPS.set_axis(pd.RangeIndex(10, 18, 2, name="r")), ["r"]),
    "a RangeIndex named as a column": (_TRIPS.set_axis(pd.RangeIndex(4, name="borough")), ["level_0"]),
    "a RangeIndex with no name": (_TRIPS, []),
    "Status beside status, a level named status_1": (
        _TWINS.set_axis(pd.Index(list("abcd"), name="status_1")), ["level_0"],
    ),
}


@pytest.mark.parametrize("frame, levels", list(UPLOADED.values()), ids=list(UPLOADED))
def test_the_first_rows_of_an_uploaded_table_show_its_index_levels_as_the_preview_does(tmp_path, frame, levels):
    """The agents' sample of an uploaded file's first rows names and holds
    its index levels as the catalog's preview does. It named a level kept
    beside its column (``set_index('borough', drop=False)``) ``index``,
    where the preview shows ``level_0``, and left out a ``RangeIndex`` with
    a name, which pandas keeps in its key alone, where the preview shows
    it."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    path = tmp_path / "uploaded.parquet"
    frame.to_parquet(path)

    rows, _total, parsed = preview_parquet_file(path, row_limit=3)
    first = DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None)

    assert parsed["indexColumns"] == levels
    assert [list(row)[: len(levels)] for row in rows] == [levels] * 3
    assert first == rows
    assert [list(row) for row in first] == [list(row) for row in rows]


def test_every_page_of_a_saved_table_shows_the_index_levels_its_file_stores(tmp_path, monkeypatch):
    """A saved table whose index has no name and holds 50 numbers, then
    ``'a'``: its file names that index a level, and every page of the
    catalog's preview shows it as ``index``. The first page holds only
    numbers, which the preview took for row numbers and left out, where the
    page at row 50 showed it. The agents' sample of the first rows names it
    as the first page does."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = pd.DataFrame({"v": range(51)}, index=pd.Index([*range(50), "a"], dtype=object))
    filename = parsers.save_dataset_parquet(frame, "dataframe")
    assert filename is not None
    path = tmp_path / filename

    first_page, total, parsed = preview_parquet_file(path, row_limit=2)
    assert (total, parsed["indexColumns"], parsed["columns"]) == (51, ["index"], ["index", "v"])
    assert first_page == [{"index": 0, "v": 0}, {"index": 1, "v": 1}]

    last_page, total, parsed = preview_parquet_file(path, row_limit=2, offset=50)
    assert (total, parsed["indexColumns"], parsed["columns"]) == (51, ["index"], ["index", "v"])
    assert last_page == [{"index": "a", "v": 50}]

    first = DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None)
    assert [list(row) for row in first] == [list(row) for row in first_page]


#: Labels that pandas writes as the text ``"True"`` and ``"False"``, which
#: pyarrow casts back to booleans: both ``True``, which a reader calls
#: ``True`` and ``True_1``.
_FLAGS = pd.DataFrame([[1, 2]] * 4, columns=[True, False])
#: ``{label: (table, levels, columns)}``: a table uploaded to the Data
#: Catalog as pandas' own ``to_parquet`` writes it, whose index is named as
#: a reader calls one of its columns, or whose labels a reader reads back as
#: other labels than their text in the file, and the levels and the columns
#: that the catalog's preview shows.
RENAMED = {
    "Status beside status, a level named status_1": (
        _TWINS.set_axis(pd.Index(list("abcd"), name="status_1")), ["level_0"], ["level_0", "Status", "status_1"],
    ),
    "labels a and '', a level named C1": (
        pd.DataFrame([[1, 2]] * 4, columns=["a", ""]).set_axis(pd.Index(list("abcd"), name="C1")),
        ["level_0"], ["level_0", "a", "C1"],
    ),
    "labels a and None, a level named C1": (
        pd.DataFrame([[1, 2]] * 4, columns=["a", None]).set_axis(pd.Index(list("abcd"), name="C1")),
        ["level_0"], ["level_0", "a", "C1"],
    ),
    "LEVEL_0 beside level_0, a level named borough": (
        pd.DataFrame({"borough": list("wxyz"), "LEVEL_0": [1, 2, 3, 4], "level_0": [5, 6, 7, 8]}).set_axis(
            pd.Index(list("abcd"), name="borough"),
        ),
        ["level_0_2"], ["level_0_2", "borough", "LEVEL_0", "level_0_1"],
    ),
    "Status beside status, a RangeIndex named status_1": (
        _TWINS.set_axis(pd.RangeIndex(4, name="status_1")), ["level_0"], ["level_0", "Status", "status_1"],
    ),
    "labels True and False, a level named True_1": (
        _FLAGS.set_axis(pd.Index(list("abcd"), name="True_1")), ["level_0"], ["level_0", "True", "True_1"],
    ),
    "labels True and False, a level named False": (
        _FLAGS.set_axis(pd.Index(list("abcd"), name="False")), ["False"], ["False", "True", "True_1"],
    ),
    "labels True and False, no level": (_FLAGS, [], ["True", "True_1"]),
    "a pivot table by year": (
        pd.DataFrame({"borough": list("wxyzwxyz"), "year": [2023] * 4 + [2024] * 4, "n": range(8)}).pivot_table(
            index="borough", columns="year", values=["n"], aggfunc="sum",
        ),
        ["borough"], ["borough", "('n', 2023)", "('n', 2024)"],
    ),
}


@pytest.mark.parametrize("frame, levels, columns", list(RENAMED.values()), ids=list(RENAMED))
def test_every_page_of_an_uploaded_table_whose_level_is_named_as_a_reader_calls_a_column_previews(
    tmp_path, frame, levels, columns,
):
    """A reader calls ``status`` beside ``Status`` ``status_1``, and an
    empty or missing label at position 1 ``C1``. The file's levels were
    named beside the file's own names of its columns, so a level named
    ``status_1`` or ``C1`` kept that name, the page held two columns of one
    name, and every page of the catalog's preview failed with "'DataFrame'
    object has no attribute 'dtype'". Every page shows the same levels and
    columns, as a reader of the whole file names them, and the agents'
    first rows hold the first page.

    Labels a reader reads back cast by their type, the text ``"False"`` as
    ``True`` and ``"('n', '2023')"`` as ``('n', 2023)``, were named by
    their text in the file: the first rows called a column ``False`` where
    the preview calls it ``True_1``, and a level named ``True_1`` failed
    every page."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.codec import index_column_names
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    path = tmp_path / "uploaded.parquet"
    frame.to_parquet(path)

    pages = []
    for offset in (0, 2, 3):
        answer = DatasetPreviewService().preview({"path": str(path), "format": "parquet"}, row_limit=2, offset=offset)
        assert not answer.get("unsupported"), answer.get("message")
        rows, _total, parsed = preview_parquet_file(path, row_limit=2, offset=offset)
        assert (parsed["indexColumns"], parsed["columns"]) == (levels, columns), offset
        assert [list(row) for row in answer["rows"]] == [columns] * len(rows), offset
        pages.append(rows)
    assert DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None) == pages[0]
    assert index_column_names(pd.read_parquet(path)) == levels


#: ``{label: (table, rows)}``: a table whose file holds a column or an index
#: level as JSON text, which its ``.decode.json`` record lists, and how many
#: of its first rows to read. Its other column holds integers, which the
#: catalog's preview and Arrow give alike.
DECODED = {
    "a column of numbers and text": (pd.DataFrame({"n": [1, 2, 3], "v": [1, "a", 2.5]}), 3),
    "a column of dicts": (pd.DataFrame({"n": [1, 2], "d": [{"x": 1}, {"y": [1, 2]}]}), 2),
    "an index of 50 numbers, then 'a'": (
        pd.DataFrame({"v": range(51)}, index=pd.Index([*range(50), "a"], dtype=object)), 2,
    ),
    "an index of lists": (pd.DataFrame({"n": [1, 2]}, index=pd.Index([[1, 2], [3]], dtype=object, name="tag")), 2),
    "a MultiIndex with a level of numbers and text": (
        pd.DataFrame({"n": [1, 2]}, index=pd.MultiIndex.from_arrays(
            [["x", "y"], pd.Index([1, "a"], dtype=object)], names=["s", "m"],
        )),
        2,
    ),
    # A dict is no index label, so every reader keeps a level that holds
    # one as its JSON text, the whole level: the first rows decoded each
    # cell by itself.
    "an index of dicts": (pd.DataFrame({"n": [1, 2]}, index=pd.Index([{"k": 1}, {"j": 2}], dtype=object, name="tag")), 2),
    "an index of a dict and a number": (
        pd.DataFrame({"n": [1, 2]}, index=pd.Index([{"k": 1}, 2], dtype=object, name="tag")), 2,
    ),
    "an index of a dict and text": (
        pd.DataFrame({"n": [1, 2]}, index=pd.Index([{"k": 1}, "a"], dtype=object, name="tag")), 2,
    ),
    "an index of lists of dicts": (
        pd.DataFrame({"n": [1, 2]}, index=pd.Index([[{"a": 1}], [{"b": 2}]], dtype=object, name="tag")), 2,
    ),
    "an index of numbers, then a dict past the first rows": (
        pd.DataFrame({"n": [1, 2, 3]}, index=pd.Index([1, 2, {"k": 1}], dtype=object, name="tag")), 2,
    ),
}


@pytest.mark.parametrize("frame, limit", list(DECODED.values()), ids=list(DECODED))
def test_the_first_rows_of_a_saved_table_decode_what_its_record_lists_as_the_preview_does(
    tmp_path, monkeypatch, frame, limit,
):
    """The writer keeps a column or an index level of mixed objects as JSON
    text, which the file's ``.decode.json`` record lists. The agents' first
    rows read the file by Arrow and decoded none of it: ``'"a"'`` for
    ``'a'``, ``'{"x": 1}'`` for a dict, and ``'0'`` and ``'1'`` for an index
    of 50 numbers, then ``'a'``. They hold the catalog preview's first
    page."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    filename = parsers.save_dataset_parquet(frame, "dataframe")
    assert filename is not None
    path = tmp_path / filename

    rows, _total, _parsed = preview_parquet_file(path, row_limit=limit)

    assert DatasetPreviewService().first_rows(path, "parquet", limit=limit, account=None) == rows


@pytest.mark.parametrize(
    "labels, decodes",
    [
        ([*range(999), "a"], 3),
        ([*range(998), "{x}", "a"], 3),
        ([*range(997), {"k": 1}, {"j": 2}, 5], 1),
    ],
    ids=["no label holds a brace", "a text holds a brace", "two dicts"],
)
def test_the_first_rows_decode_no_label_of_a_listed_level_past_their_rows_but_those_that_hold_a_brace(
    tmp_path, monkeypatch, labels, decodes,
):
    """The writer keeps a level of 1,000 numbers and texts as JSON text, which
    the file's ``.decode.json`` record lists. The readers keep such a level
    as its text, all of it, when any label is a dict. The agents' first rows
    decoded every label of the level's column to tell, one ``json.loads``
    a row in Python. Only a label whose text starts with ``{``, or starts
    with ``[`` and holds ``{``, can be a dict or a list that holds one, so
    they decode their own 3 rows and those labels, up to the first dict, and
    no row of a level kept as text. The label ``'{x}'`` is kept as
    ``'"{x}"'``, which holds a brace and starts with a quote: it is not
    decoded."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util import codec
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = pd.DataFrame({"n": range(len(labels))}, index=pd.Index(labels, dtype=object, name="zip"))
    filename = parsers.save_dataset_parquet(frame, "dataframe")
    assert filename is not None
    path = tmp_path / filename
    rows, _total, _parsed = preview_parquet_file(path, row_limit=3)
    decode = codec._decode_object_cell_from_parquet
    decoded = []

    def counted(value):
        decoded.append(value)
        return decode(value)

    monkeypatch.setattr(codec, "_decode_object_cell_from_parquet", counted)

    first = DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None)

    assert first == rows
    assert len(decoded) == decodes


def test_the_first_rows_keep_a_listed_level_as_text_for_a_dict_past_the_first_batch(tmp_path, monkeypatch):
    """A level of 20,000 numbers, then a dict: its column in the file is read
    a batch at a time, and the dict in the last batch keeps the whole level
    as its text in the first rows, as in the catalog's preview."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    labels = pd.Index([*range(20_000), {"k": 1}], dtype=object, name="zip")
    filename = parsers.save_dataset_parquet(pd.DataFrame({"n": range(len(labels))}, index=labels), "dataframe")
    assert filename is not None
    path = tmp_path / filename

    rows, _total, _parsed = preview_parquet_file(path, row_limit=3)

    assert [row["zip"] for row in rows] == ["0", "1", "2"]
    assert DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None) == rows


def test_an_uploaded_index_of_integers_with_a_missing_value_is_named_by_every_reader(tmp_path):
    """pandas' own ``to_parquet`` keeps an index with no name of nullable
    integers (``Int64``) as a column ``__index_level_0__`` of integers, as
    it keeps row numbers. A missing value makes it read back as floats,
    which a reader shows as ``index``, and so does every page of the
    catalog's preview; the agents' first rows took it for row numbers and
    left it out. The file's statistics count the missing value, and the
    first rows name it as the preview does."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.codec import index_column_names
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    path = tmp_path / "uploaded.parquet"
    _TRIPS.set_axis(pd.Index(pd.array([1, None, 3, 4], dtype="Int64"))).to_parquet(path)

    pages = [preview_parquet_file(path, row_limit=2, offset=offset) for offset in (0, 2)]
    first = DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None)

    assert [parsed["indexColumns"] for _rows, _total, parsed in pages] == [["index"], ["index"]]
    assert [list(row) for row in first] == [list(row) for row in pages[0][0]]
    assert index_column_names(pd.read_parquet(path)) == ["index"]


def test_a_saved_level_named_by_a_numpy_float_is_decoded_by_every_reader(tmp_path, monkeypatch):
    """The writer keeps a level of ``[1, 'a', 2]`` as JSON text, and one
    named ``np.float32(0.1)`` in a column ``0.1``, by which the decode
    record lists it. Its name reads back as ``0.10000000149011612``, and the
    readers found the level by that name, so ``curio_load_data``, a saved
    output read in place and the catalog's preview held ``'1'``,
    ``'"a"'`` and ``'2'``. Each finds the level by its column."""
    import numpy as np

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.catalog_helpers import read_dataset
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = pd.DataFrame({"v": [1, 2, 3]}, index=pd.Index([1, "a", 2], dtype=object, name=np.float32(0.1)))
    filename = parsers.save_dataset_parquet(frame, "dataframe")
    assert filename is not None
    path = tmp_path / filename

    rows, _total, parsed = preview_parquet_file(path, row_limit=3)

    assert parsed["indexColumns"] == ["0.1"]
    assert rows == [{"0.1": 1, "v": 1}, {"0.1": "a", "v": 2}, {"0.1": 2, "v": 3}]
    assert list(read_dataset(str(path), "parquet").index) == [1, "a", 2]
    assert list(parsers.load_dataset_parquet(path).index) == [1, "a", 2]
    assert DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None) == rows


def _installed(frame):
    """The data file of the dataset that a node's run installs for *frame*:
    the stored artifact, linked into the Data Catalog with its decode
    sidecar (``bundle.install_node_output``)."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.bundle import install_node_output
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import store_sandbox_artifact

    result = install_node_output(
        "1", node_id="by-borough", path_ref=store_sandbox_artifact(frame), data_type="dataframe",
        node_name="By borough", dataflow_id="df-index", node_type="curio.builtin/python-computation",
    )
    assert result is not None
    return dataset_dir("1", result.manifest.dir_name) / result.manifest.data_file


@ISOLATION
def test_an_installed_table_keeps_its_index(app, monkeypatch, isolation):
    """A node's output, installed in the Data Catalog as a run installs it.
    The preview shows the index, the CSV export writes it, and
    ``curio_load_data`` gives it back as the index, labels whose text is
    the same (``1`` and ``"1"``) among them."""
    from utk_curio.sandbox.util.catalog_helpers import read_dataset
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    trips = pd.DataFrame({"borough": ["Bronx", "Queens", "Bronx"], "n": [1, 2, 3]})
    path = _installed(trips.groupby("borough")[["n"]].sum())

    _rows, _total, parsed = preview_parquet_file(path, row_limit=10)
    assert parsed["columns"] == ["borough", "n"]
    payload, _ext, _mime = _exported(path, monkeypatch, isolation)
    assert payload.decode("utf-8") == "borough,n\nBronx,4\nQueens,2\n"
    assert read_dataset(str(path), "parquet").loc["Bronx", "n"] == 4

    labels = pd.Index([1, "1"], dtype=object, name="m")
    path = _installed(pd.DataFrame({"n": [1, 2]}, index=labels))
    pd.testing.assert_index_equal(read_dataset(str(path), "parquet").index, labels)


def test_an_installed_table_keeps_its_labels(app):
    """A node's output with the label ``0``, and with ``status`` beside
    ``Status``, each a column of objects, installed in the Data Catalog as
    a run installs it. ``curio_load_data`` gives each column back under its
    label with its objects, and the preview shows each under its name in
    the file."""
    from utk_curio.sandbox.util.catalog_helpers import read_dataset
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    frame = pd.DataFrame([[{"k": 1}, {"k": 2}, {"k": 3}]], columns=[0, "Status", "status"])
    path = _installed(frame)

    pd.testing.assert_frame_equal(read_dataset(str(path), "parquet"), frame)
    rows, _total, parsed = preview_parquet_file(path, row_limit=10)
    assert parsed["columns"] == ["0", "Status", "status_1"]
    assert rows == [{"0": {"k": 1}, "Status": {"k": 2}, "status_1": {"k": 3}}]


def test_the_preview_of_a_geo_table_shows_no_index(tmp_path, monkeypatch):
    """A GeoParquet file keeps its index, and the preview of a geo table
    never showed it. The preview makes the table a plain one to show its
    geometry as WKT, and a plain table's preview shows its index; this
    one still does not."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    boroughs = gpd.GeoDataFrame(
        {"n": [4, 2]}, geometry=[Point(0, 0), Point(1, 1)], index=pd.Index(["Bronx", "Queens"], name="borough"),
    )
    filename = parsers.save_dataset_parquet(boroughs, "geodataframe")
    assert filename is not None

    rows, _total, parsed = preview_parquet_file(tmp_path / filename, row_limit=10)

    assert parsed["columns"] == ["n", "geometry"]
    assert [row["n"] for row in rows] == [4, 2]


@pytest.mark.parametrize("shape", ["a RangeIndex named fid", "a dissolve by borough"])
def test_the_first_rows_of_a_saved_geo_table_show_no_index_as_the_preview_does(tmp_path, monkeypatch, shape):
    """The preview of a geo table shows no index. The agents' first rows of
    one showed a RangeIndex named ``fid``, which geopandas keeps in the key
    alone, as a column ``fid`` of row numbers, and the level a dissolve by
    ``borough`` keeps as a column, as a column ``borough``. They show the
    preview's columns, with its values but the geometry's."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    places = gpd.GeoDataFrame(
        {"name": ["a", "b", "c", "d"], "borough": ["Bronx", "Queens", "Bronx", "Kings"], "n": [1, 2, 3, 4]},
        geometry=[Point(0, 0), Point(1, 1), Point(2, 2), Point(3, 3)], crs="EPSG:4326",
    )
    frame = places.rename_axis("fid") if shape == "a RangeIndex named fid" else places.dissolve("borough")
    filename = parsers.save_dataset_parquet(frame, "geodataframe")
    assert filename is not None
    path = tmp_path / filename

    rows, _total, _parsed = preview_parquet_file(path, row_limit=3)
    first = DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None)

    assert [list(row) for row in first] == [list(row) for row in rows]
    assert [{k: v for k, v in row.items() if k != "geometry"} for row in first] == [
        {k: v for k, v in row.items() if k != "geometry"} for row in rows
    ]


@pytest.mark.parametrize("damage", ["the geometry column dropped", "a geo key that is no JSON"])
def test_the_first_rows_of_a_parquet_whose_geo_key_geopandas_refuses_show_its_index_as_the_preview_does(
    tmp_path, damage,
):
    """pyarrow keeps a GeoParquet's ``geo`` key when it drops the geometry
    column, and geopandas refuses a file whose key names no column it
    holds, or does not parse: the catalog's preview reads it as a plain
    table and shows its index. The agents' first rows took the key alone
    for a geo table and left the index out."""
    import geopandas as gpd
    import pyarrow.parquet as pq
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    places = gpd.GeoDataFrame(
        {"name": ["a", "b", "c"], "n": [1, 2, 3]}, geometry=[Point(0, 0), Point(1, 1), Point(2, 2)], crs="EPSG:4326",
    ).set_index("name")
    places.to_parquet(tmp_path / "places.parquet")
    table = pq.read_table(tmp_path / "places.parquet")
    if damage == "the geometry column dropped":
        table = table.drop_columns(["geometry"])
    else:
        table = table.replace_schema_metadata({**table.schema.metadata, b"geo": b"{not json"})
    path = tmp_path / "damaged.parquet"
    pq.write_table(table, path)

    rows, _total, parsed = preview_parquet_file(path, row_limit=2)
    first = DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None)

    assert parsed["indexColumns"] == ["name"]
    assert [list(row) for row in first] == [list(row) for row in rows]
    assert [{k: v for k, v in row.items() if k != "geometry"} for row in first] == [
        {k: v for k, v in row.items() if k != "geometry"} for row in rows
    ]


@pytest.mark.parametrize("stored", ["the pandas key", "no metadata"])
@pytest.mark.parametrize("index", ["a RangeIndex", "a named index"])
def test_the_preview_reads_a_geoparquet_whose_geo_key_is_in_its_footer_alone_as_geopandas_does(
    tmp_path, index, stored,
):
    """A writer that knows the ``geo`` key only once every row is written, as
    one that adds a bounding box does, adds it to the file's footer after
    the ``ARROW:schema`` (``ParquetWriter.add_key_value_metadata``). pyarrow
    then takes the schema's metadata from the stored schema, which holds the
    ``pandas`` key or nothing, and leaves the ``geo`` key out; geopandas reads
    it from the footer. The catalog's preview read such a file as a plain
    table, and showed its geometry as the text of its WKB bytes. It shows
    WKT and no index, as for any GeoParquet, and the agents' first rows show
    its columns."""
    import geopandas as gpd
    import pyarrow.parquet as pq
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    places = gpd.GeoDataFrame(
        {"name": ["a", "b", "c"], "n": [1, 2, 3]}, geometry=[Point(0, 0), Point(1, 1), Point(2, 2)], crs="EPSG:4326",
    )
    if index == "a named index":
        places = places.set_index("name")
    places.to_parquet(tmp_path / "places.parquet")
    table = pq.read_table(tmp_path / "places.parquet")
    geo = table.schema.metadata[b"geo"]
    kept = {} if stored == "no metadata" else {k: v for k, v in table.schema.metadata.items() if k != b"geo"}
    path = tmp_path / "footer.parquet"
    with pq.ParquetWriter(path, table.schema.with_metadata(kept)) as writer:
        writer.write_table(table.replace_schema_metadata(kept))
        writer.add_key_value_metadata({"geo": geo.decode()})
    assert b"geo" not in (pq.read_schema(path).metadata or {})
    assert pq.read_metadata(path).metadata[b"geo"] == geo

    rows, _total, parsed = preview_parquet_file(path, row_limit=2)
    first = DatasetPreviewService().first_rows(path, "parquet", limit=2, account=None)

    assert parsed["indexColumns"] == []
    assert [row["geometry"] for row in rows] == ["POINT (0 0)", "POINT (1 1)"]
    assert [list(row) for row in first] == [list(row) for row in rows]
    assert [{k: v for k, v in row.items() if k != "geometry"} for row in first] == [
        {k: v for k, v in row.items() if k != "geometry"} for row in rows
    ]


@ISOLATION
def test_export_geojson_sends_an_infinity_as_null(tmp_path, monkeypatch, isolation):
    """A GeoJSON download holds valid JSON, as the preview does: an infinite
    property, in a cell and in a list a cell holds, goes as null, and a
    geometry with an infinite coordinate goes as a null geometry. The text
    "Infinity" stays text."""
    import json

    import geopandas as gpd
    from shapely.geometry import Point

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = gpd.GeoDataFrame({
        "density": [float("inf"), 1.0],
        "ratios": [[1.0, float("-inf")], [2.0]],
        "note": ["Infinity", "plain"],
        "geometry": [Point(0, 0), Point(float("inf"), 1)],
    }, crs="EPSG:4326")
    filename = parsers.save_dataset_parquet(frame, "geodataframe")
    assert filename is not None

    payload, ext, _mime = _exported(tmp_path / filename, monkeypatch, isolation)

    assert ext == ".geojson"

    def refuse(token):
        raise ValueError(f"{token} is not JSON")

    features = json.loads(payload.decode("utf-8"), parse_constant=refuse)["features"]
    assert [feature["properties"] for feature in features] == [
        {"density": None, "ratios": [1.0, None], "note": "Infinity"},
        {"density": 1.0, "ratios": [2.0], "note": "plain"},
    ]
    assert [feature["geometry"] for feature in features] == [
        {"type": "Point", "coordinates": [0.0, 0.0]}, None,
    ]
