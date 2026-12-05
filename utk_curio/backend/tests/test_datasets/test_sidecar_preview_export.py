"""Regression tests for review finding B6 — preview/export must honor the
parquet object-column decode sidecar (<file>.decode.json), not show/emit raw JSON.
"""
from __future__ import annotations

import pandas as pd

from utk_curio.sandbox.util import parsers


def _write_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    df = pd.DataFrame({"name": ["a", "b"], "tags": [{"k": "v"}, ["x", "y"]]})
    filename = parsers.save_dataset_parquet(df, "dataframe")
    assert filename is not None
    return tmp_path / filename


def test_preview_decodes_object_columns(tmp_path, monkeypatch):
    from utk_curio.sandbox.util.tabular_preview import load_parquet_frame

    path = _write_dataset(tmp_path, monkeypatch)
    frame, total = load_parquet_frame(path)
    assert total == 2
    assert frame["tags"].tolist()[0] == {"k": "v"}
    assert frame["tags"].tolist()[1] == ["x", "y"]


def test_export_csv_decodes_object_columns(tmp_path, monkeypatch):
    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )

    path = _write_dataset(tmp_path, monkeypatch)
    payload, ext, _mime = _serialize_parquet_for_export(path)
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


def test_the_export_writes_the_index_of_a_saved_table(tmp_path, monkeypatch):
    """The CSV export writes the index's levels under the names that the
    preview shows."""
    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )

    payload, ext, _mime = _serialize_parquet_for_export(_saved_by_borough(tmp_path, monkeypatch))

    assert ext == ".csv"
    assert payload.decode("utf-8") == "borough,n\nBronx,4\nQueens,2\n"


def test_the_export_of_a_saved_pivot_table_has_one_header_row(tmp_path, monkeypatch):
    """The labels of a ``pivot_table`` read back as a ``MultiIndex``, and
    pandas writes a header row for each level of it: the catalog's download
    gave ``pd.read_csv`` three rows for one. The CSV names each column as
    the preview shows it."""
    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    trips = pd.DataFrame({"borough": ["Bronx", "Bronx"], "year": [2023, 2024], "value": [1, 2]})
    pivot = trips.pivot_table(index="borough", columns="year", values=["value"], aggfunc="sum")
    path = tmp_path / parsers.save_dataset_parquet(pivot, "dataframe")

    payload, _ext, _mime = _serialize_parquet_for_export(path)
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
        "print(json.dumps(DatasetPreviewService().first_rows(sys.argv[1], 'parquet', limit=2)))\n"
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

    assert DatasetPreviewService().first_rows(path, "parquet", limit=2) == [{}, {}]
    assert DatasetPreviewService().first_rows(path, "parquet", limit=5) == [{}, {}, {}]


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
    assert DatasetPreviewService().first_rows(path, "parquet", limit=2) == rows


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


def test_an_installed_table_keeps_its_index(app):
    """A node's output, installed in the Data Catalog as a run installs it.
    The preview shows the index, the CSV export writes it, and
    ``curio_load_data`` gives it back as the index, labels whose text is
    the same (``1`` and ``"1"``) among them."""
    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )
    from utk_curio.sandbox.util.catalog_helpers import read_dataset
    from utk_curio.sandbox.util.tabular_preview import preview_parquet_file

    trips = pd.DataFrame({"borough": ["Bronx", "Queens", "Bronx"], "n": [1, 2, 3]})
    path = _installed(trips.groupby("borough")[["n"]].sum())

    _rows, _total, parsed = preview_parquet_file(path, row_limit=10)
    assert parsed["columns"] == ["borough", "n"]
    payload, _ext, _mime = _serialize_parquet_for_export(path)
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


def test_export_geojson_sends_an_infinity_as_null(tmp_path, monkeypatch):
    """A GeoJSON download holds valid JSON, as the preview does: an infinite
    property, in a cell and in a list a cell holds, goes as null, and a
    geometry with an infinite coordinate goes as a null geometry. The text
    "Infinity" stays text."""
    import json

    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = gpd.GeoDataFrame({
        "density": [float("inf"), 1.0],
        "ratios": [[1.0, float("-inf")], [2.0]],
        "note": ["Infinity", "plain"],
        "geometry": [Point(0, 0), Point(float("inf"), 1)],
    }, crs="EPSG:4326")
    filename = parsers.save_dataset_parquet(frame, "geodataframe")
    assert filename is not None

    payload, ext, _mime = _serialize_parquet_for_export(tmp_path / filename)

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
