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
