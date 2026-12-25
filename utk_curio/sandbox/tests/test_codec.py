"""Value <-> bytes conversion, independent of the artifact store.

``codec.py`` was split out of ``parsers.py`` so a process can convert node
values without any access to DuckDB or ``.curio/data``. These tests pin two
things:

1. The conversion round-trips every kind ``detect_kind`` can return, including
   the two ordering traps the implementation depends on.
2. The module stays store-free. If someone reintroduces an import of
   ``util.db`` or an artifact-path helper, ``test_codec_does_not_reach_the_store``
   fails, because that property is what lets an isolated child import it.
"""

import json
import re

import duckdb
import sys
import types
import unittest.mock

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

from utk_curio.sandbox.util import codec


class TestDetectKind(unittest.TestCase):
    """Kind detection is a pure type dispatch with two order-sensitive cases."""

    def test_scalar_and_container_kinds(self):
        cases = [
            (None, "null"),
            ("hello", "str"),
            (1.5, "float"),
            ([1, 2], "list"),
            ({"a": 1}, "dict"),
            ((1, 2), "outputs"),
            (object(), "unknown"),
        ]
        for value, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(codec.detect_kind(value), expected)

    def test_bool_is_checked_before_int(self):
        """bool subclasses int, so the order in detect_kind is load-bearing.

        If the int check ran first, True would be stored as an integer and come
        back as 1 rather than True.
        """
        self.assertEqual(codec.detect_kind(True), "bool")
        self.assertEqual(codec.detect_kind(False), "bool")
        self.assertEqual(codec.detect_kind(1), "int")
        self.assertEqual(codec.detect_kind(0), "int")

    def test_geodataframe_is_checked_before_dataframe(self):
        """GeoDataFrame subclasses DataFrame; the order preserves geometry."""
        gdf = gpd.GeoDataFrame({"a": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326")
        self.assertEqual(codec.detect_kind(gdf), "geodataframe")
        self.assertEqual(codec.detect_kind(pd.DataFrame({"a": [1]})), "dataframe")

    def test_raster_only_when_rasterio_is_imported(self):
        """The raster branch is guarded on 'rasterio' in sys.modules."""
        if "rasterio" not in sys.modules:
            self.assertEqual(codec.detect_kind(object()), "unknown")

    def test_a_value_is_told_while_another_thread_imports_rasterio(self):
        """An import puts the module in ``sys.modules`` before what it holds,
        and a JavaScript node that ended meanwhile failed on it."""
        from utk_curio.sandbox.util import parsers, rasters

        with unittest.mock.patch.dict(sys.modules, {"rasterio": types.ModuleType("rasterio")}):
            self.assertEqual(codec.detect_kind((1, 2)), "outputs")
            self.assertEqual(parsers.parseOutput((1, 2))["dataType"], "outputs")
            self.assertFalse(parsers._holds_frames({"n": [1]}))
            rasters.close_datasets({"n": [1]})


class TestJsonSafeValue(unittest.TestCase):
    """NaN and Infinity are not valid JSON and must not reach an artifact."""

    def test_non_finite_floats_become_none(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                self.assertIsNone(codec._json_safe_value(value))

    def test_finite_floats_are_untouched(self):
        for value in (0.0, -1.5, 1e300):
            self.assertEqual(codec._json_safe_value(value), value)

    def test_numpy_floats_are_handled(self):
        self.assertIsNone(codec._json_safe_value(np.float32("nan")))
        self.assertIsNone(codec._json_safe_value(np.float64("inf")))
        self.assertEqual(codec._json_safe_value(np.float64(2.5)), 2.5)

    def test_scrubbing_is_recursive(self):
        scrubbed = codec._json_safe_value(
            {"a": [1.0, float("nan")], "b": {"c": float("inf")}}
        )
        self.assertEqual(scrubbed, {"a": [1.0, None], "b": {"c": None}})
        # The whole point: the result must survive a strict JSON encoder.
        json.dumps(scrubbed, allow_nan=False)

    def test_scrubbed_output_is_strict_json(self):
        with self.assertRaises(ValueError):
            json.dumps({"x": float("nan")}, allow_nan=False)


class TestObjectColumnEncoding(unittest.TestCase):
    """Object columns holding real objects are JSON-encoded for parquet."""

    def test_plain_string_column_is_not_encoded(self):
        frame = pd.DataFrame({"s": ["a", "b"]})
        prepared, encoded = codec._prepare_frame_for_parquet(frame)
        self.assertEqual(encoded, [])
        # Untouched means not even copied.
        self.assertIs(prepared, frame)

    def test_object_column_round_trips(self):
        frame = pd.DataFrame({"payload": [{"k": 1}, [1, 2, 3]]})
        prepared, encoded = codec._prepare_frame_for_parquet(frame)
        self.assertEqual(encoded, ["payload"])
        self.assertTrue(all(isinstance(v, str) for v in prepared["payload"]))

        restored = codec._restore_frame_from_parquet(prepared.copy(), encoded)
        self.assertEqual(restored["payload"].tolist(), [{"k": 1}, [1, 2, 3]])

    def test_preparing_does_not_mutate_the_caller_s_frame(self):
        frame = pd.DataFrame({"payload": [{"k": 1}]})
        codec._prepare_frame_for_parquet(frame)
        self.assertEqual(frame["payload"].iloc[0], {"k": 1})

    def test_missing_values_survive_as_none(self):
        self.assertIsNone(codec._encode_object_cell_for_parquet(None))
        self.assertIsNone(codec._encode_object_cell_for_parquet(float("nan")))
        self.assertIsNone(codec._decode_object_cell_from_parquet(None))

    def test_numpy_types_are_made_serializable(self):
        encoded = codec._encode_object_cell_for_parquet(
            {"i": np.int64(3), "f": np.float64(1.5), "b": np.bool_(True),
             "arr": np.array([1, 2])}
        )
        self.assertEqual(
            json.loads(encoded), {"i": 3, "f": 1.5, "b": True, "arr": [1, 2]}
        )

    def test_geometry_column_is_never_encoded(self):
        gdf = gpd.GeoDataFrame(
            {"a": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326"
        )
        _prepared, encoded = codec._prepare_frame_for_parquet(
            gdf, geometry_col="geometry"
        )
        self.assertNotIn("geometry", encoded)

    def test_a_category_duckdb_registers_is_passed_on_as_it_is(self):
        """A category of text, numbers, booleans, naive timestamps or
        durations goes to the writer as it is: only a category DuckDB cannot
        register is written as its plain values."""
        frame = pd.DataFrame({
            "text": pd.Series(["a", None, "b"], dtype="category"),
            "count": pd.Series([1, 2, 1], dtype="category"),
            "rate": pd.Series([0.5, None, 1.5], dtype="category"),
            "flag": pd.Series([True, False, True], dtype="category"),
            "when": pd.Series(pd.to_datetime(["2024-05-01", None, "2024-05-02"]), dtype="category"),
            "span": pd.Series(pd.to_timedelta([60, None, 90], unit="s"), dtype="category"),
        })
        prepared, encoded = codec._prepare_frame_for_parquet(frame)
        # Untouched means not even copied.
        self.assertIs(prepared, frame)
        self.assertEqual(encoded, [])

    def test_a_geodataframes_category_geoparquet_reads_back_is_passed_on_as_it_is(self):
        """In a GeoDataFrame, a category of text, numbers, booleans, naive
        timestamps or dates goes to GeoParquet as it is: only one of
        durations or of zoned timestamps is written as its plain values."""
        import datetime

        gdf = gpd.GeoDataFrame({
            "text": pd.Series(["a", None, "b"], dtype="category"),
            "count": pd.Series([1, 2, 1], dtype="category"),
            "flag": pd.Series([True, False, True], dtype="category"),
            "when": pd.Series(pd.to_datetime(["2024-05-01", None, "2024-05-02"]), dtype="category"),
            "day": pd.Series([datetime.date(2024, 5, 1), None, datetime.date(2024, 5, 3)], dtype="category"),
        }, geometry=[Point(0, 0), Point(1, 1), Point(2, 2)], crs="EPSG:4326")
        prepared, encoded = codec._prepare_frame_for_parquet(gdf, geometry_col="geometry")
        # Untouched means not even copied.
        self.assertIs(prepared, gdf)
        self.assertEqual(encoded, [])


class TestParquetMeta(unittest.TestCase):

    def test_round_trip(self):
        meta = codec._serialize_parquet_meta({"title": "x"}, ["col"])
        frame_metadata, encoded = codec._parse_parquet_meta(meta)
        self.assertEqual(frame_metadata, {"title": "x"})
        self.assertEqual(encoded, ["col"])

    def test_empty_meta_serializes_to_none(self):
        self.assertIsNone(codec._serialize_parquet_meta(None, []))
        self.assertEqual(codec._parse_parquet_meta(None), (None, []))

    def test_malformed_meta_does_not_raise(self):
        self.assertEqual(codec._parse_parquet_meta("{not json"), (None, []))

    def test_legacy_payload_is_treated_as_frame_metadata(self):
        """Older geodataframe rows stored only gdf.metadata, with no wrapper."""
        frame_metadata, encoded = codec._parse_parquet_meta(json.dumps({"title": "old"}))
        self.assertEqual(frame_metadata, {"title": "old"})
        self.assertEqual(encoded, [])


class TestParquetWriting(unittest.TestCase):
    """_write_dataframe_parquet uses an in-memory DuckDB, not the shared store."""

    def test_dataframe_round_trips_through_a_file(self):
        import tempfile
        from pathlib import Path

        frame = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            self.assertTrue(path.exists())
            pd.testing.assert_frame_equal(pd.read_parquet(path), frame)

    def test_geodataframe_geometry_and_crs_survive(self):
        import tempfile
        from pathlib import Path

        gdf = gpd.GeoDataFrame(
            {"a": [1, 2]},
            geometry=[Point(0, 0), Point(1, 1)],
            crs="EPSG:4326",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            gdf.to_parquet(path)
            restored = gpd.read_parquet(path)
        self.assertEqual(restored.crs, gdf.crs)
        self.assertTrue(restored.geometry.equals(gdf.geometry))

    def test_a_duration_column_round_trips_as_durations(self):
        """A trip time (dropoff minus pickup) reads back as durations, in its
        own unit, with its NaT. DuckDB writes a duration as a parquet
        INTERVAL, which pyarrow reads as 12 bytes a cell."""
        import tempfile
        from pathlib import Path

        pickup = pd.to_datetime(["2024-05-01 08:00:00", "2024-05-01 09:00:00", None])
        dropoff = pd.to_datetime(["2024-05-01 08:25:30", "2024-05-01 10:01:00", None])
        frame = pd.DataFrame({
            "trip": [1, 2, 3],
            "trip_time": dropoff - pickup,
            "nanos": pd.to_timedelta([1, None, 3], unit="ns").astype("timedelta64[ns]"),
            "seconds": pd.to_timedelta([90, 3600, None], unit="s").astype("timedelta64[s]"),
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            restored = pd.read_parquet(path)
        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(
            restored["trip_time"].dt.total_seconds().tolist()[:2], [1530.0, 3660.0]
        )

    def test_a_duration_column_leaves_the_other_columns_as_they_were(self):
        """The other columns of a table that holds a duration read back as
        they read without it. The writer names only the duration columns'
        types; it gives the others the null type, which pyarrow restores
        nothing from."""
        import tempfile
        from pathlib import Path

        others = pd.DataFrame({
            "when": pd.to_datetime(["2024-05-01 08:00", None, "2024-05-02 09:30"]).tz_localize("UTC"),
            "naive": pd.to_datetime(["2024-05-01 08:00", "2024-05-01 09:00", None]),
            "zone": pd.Series(["a", "b", "a"], dtype="category"),
            "name": ["x", None, "z"],
            "flag": [True, False, True],
            "rate": [0.5, float("nan"), 2.0],
            "count": pd.array([1, None, 3], dtype="Int64"),
        })
        with_duration = others.assign(trip_time=pd.to_timedelta([60, None, 90], unit="s"))
        with tempfile.TemporaryDirectory() as tmp:
            alone, beside = Path(tmp) / "alone.parquet", Path(tmp) / "beside.parquet"
            codec._write_dataframe_parquet(others, alone, spill_folder=codec.spill_folder_beside(alone))
            codec._write_dataframe_parquet(with_duration, beside, spill_folder=codec.spill_folder_beside(beside))
            expected = pd.read_parquet(alone)
            restored = pd.read_parquet(beside)
        pd.testing.assert_frame_equal(restored.drop(columns="trip_time"), expected)
        self.assertEqual(str(restored["trip_time"].dtype), str(with_duration["trip_time"].dtype))

    def test_a_pyarrow_duration_column_round_trips_as_durations(self):
        """A duration column of pyarrow's type (``pd.ArrowDtype``) reads back
        as numpy durations in its own unit, with its missing cell, as a numpy
        duration column does. DuckDB wrote it as a parquet INTERVAL, which
        pyarrow reads as 12 bytes a cell."""
        import tempfile
        from pathlib import Path

        import pyarrow as pa

        frame = pd.DataFrame({
            "trip": [1, 2, 3],
            "trip_time": pd.Series(
                [pd.Timedelta(minutes=25, seconds=30), pd.Timedelta(hours=1, minutes=1), None],
                dtype=pd.ArrowDtype(pa.duration("us")),
            ),
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            restored = pd.read_parquet(path)
        self.assertEqual(str(restored["trip_time"].dtype), "timedelta64[us]")
        self.assertEqual(
            restored["trip_time"].dt.total_seconds().tolist()[:2], [1530.0, 3660.0]
        )
        self.assertTrue(pd.isna(restored["trip_time"].iloc[2]))
        self.assertEqual(restored["trip"].tolist(), [1, 2, 3])

    def test_an_object_column_of_timedeltas_round_trips_as_durations(self):
        """A column of ``Timedelta`` cells, a missing one beside them, reads
        back as numpy durations, as a numpy duration column does. DuckDB
        wrote it as a parquet INTERVAL, which pyarrow reads as 12 bytes a
        cell."""
        import tempfile
        from pathlib import Path

        frame = pd.DataFrame({
            "trip": [1, 2, 3],
            "trip_time": pd.Series(
                [pd.Timedelta(minutes=25, seconds=30), pd.Timedelta(hours=1, minutes=1), None],
                dtype=object,
            ),
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            restored = pd.read_parquet(path)
        self.assertEqual(restored["trip_time"].dtype.kind, "m")
        self.assertEqual(
            restored["trip_time"].dt.total_seconds().tolist()[:2], [1530.0, 3660.0]
        )
        self.assertTrue(pd.isna(restored["trip_time"].iloc[2]))
        self.assertEqual(restored["trip"].tolist(), [1, 2, 3])

    def test_a_category_of_durations_round_trips_as_durations(self):
        """A ``category`` column of durations reads back as numpy durations,
        as a category of timestamps reads back as timestamps. DuckDB wrote it
        as a parquet INTERVAL, which pyarrow reads as 12 bytes a cell."""
        import tempfile
        from pathlib import Path

        frame = pd.DataFrame({
            "trip": [1, 2, 3],
            "trip_time": pd.Series(
                pd.to_timedelta([1530, 3660, None], unit="s"), dtype="category"
            ),
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            restored = pd.read_parquet(path)
        self.assertEqual(restored["trip_time"].dtype.kind, "m")
        self.assertEqual(
            restored["trip_time"].dt.total_seconds().tolist()[:2], [1530.0, 3660.0]
        )
        self.assertTrue(pd.isna(restored["trip_time"].iloc[2]))
        self.assertEqual(restored["trip"].tolist(), [1, 2, 3])

    def test_empty_frame_round_trips(self):
        import tempfile
        from pathlib import Path

        frame = pd.DataFrame({"a": pd.Series(dtype="int64")})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            self.assertEqual(len(pd.read_parquet(path)), 0)


#: Trips by borough and mode, the table the index tests group and select.
TRIPS = pd.DataFrame({
    "borough": ["Bronx", "Queens", "Bronx", "Kings", "Queens"],
    "mode": ["bike", "bus", "bus", "bike", "bike"],
    "n": [1, 2, 3, 4, 5],
    "when": pd.to_datetime([
        "2024-01-05 08:00", "2024-01-05 09:00", "2024-02-07 10:00",
        "2024-03-01 11:00", "2024-03-02 12:00",
    ]),
    "trip_time": pd.to_timedelta([60, 120, 30, 90, 45], unit="s"),
})


class TestATablesIndex(unittest.TestCase):
    """A table's index reads back from its file as its index, as pandas'
    ``to_parquet`` and GeoParquet keep it. DuckDB's ``COPY`` drops the
    index, so ``groupby('borough')`` reached the next node with no borough
    at all, and no error.
    """

    def setUp(self):
        import tempfile

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def written(self, frame):
        """``(path, encoded)``: the file *frame* is written to as a node's
        table is (``_prepare_frame_for_parquet``, then
        ``_write_dataframe_parquet``), and the encoded columns its decode
        record names."""
        import uuid
        from pathlib import Path

        prepared, encoded = codec._prepare_frame_for_parquet(frame)
        path = Path(self.folder) / f"{uuid.uuid4().hex}.parquet"
        codec._write_dataframe_parquet(prepared, path, spill_folder=codec.spill_folder_beside(path))
        return path, encoded

    def stored(self, frame):
        """``(read_back, file_columns)``: *frame* written as a node's table is
        (:meth:`written`), read back as the readers read it
        (``pd.read_parquet``, then ``_restore_frame_from_parquet``), and the
        names of the file's columns."""
        import pyarrow.parquet as pq

        path, encoded = self.written(frame)
        restored = codec._restore_frame_from_parquet(pd.read_parquet(path), encoded)
        return restored, pq.read_schema(path).names

    def test_a_named_index_reads_back_as_the_index(self):
        frame = TRIPS.groupby("borough")[["n"]].sum()

        restored, columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(restored.loc["Bronx", "n"], 4)
        self.assertEqual(columns, ["borough", "n"])

    def test_a_multiindex_reads_back_as_the_index(self):
        frame = TRIPS.groupby(["borough", "mode"])[["n"]].sum()

        restored, columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(restored.loc[("Queens", "bike"), "n"], 5)
        self.assertEqual(columns, ["borough", "mode", "n"])

    def test_the_row_numbers_of_a_selection_read_back_from_0(self):
        """A filter, a sort or a slice leaves the numbers of its rows as an
        index with no name. They are row numbers, not data: the file holds
        no column for them, and the rows read back in their order, numbered
        from 0. The rows of a selection evenly apart are a ``RangeIndex`` in
        pandas 3, and they read back from 0 too."""
        selections = {
            "rows not evenly apart": TRIPS.loc[[0, 1, 3]],
            "a sort": TRIPS.sort_values("borough"),
            "rows from the second": TRIPS.iloc[1:],
            "every second row": TRIPS.iloc[::2],
        }
        for label, frame in selections.items():
            with self.subTest(label):
                restored, columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame.reset_index(drop=True))
                self.assertIsInstance(restored.index, pd.RangeIndex)
                self.assertEqual(columns, list(TRIPS.columns))

    def test_the_index_of_a_selection_reads_back_as_its_index(self):
        """A selection whose index has a name keeps the labels of its rows,
        as pandas' ``to_parquet`` keeps them, so a next node that aligns on
        them (a column of another frame of the same rows, ``.loc``) reads
        the same rows. The index shows, as the file's first column, however
        its rows are spaced: pandas 3 makes rows evenly apart a
        ``RangeIndex``."""
        named = TRIPS.rename_axis("trip")
        selections = {
            "a named RangeIndex": named,
            "named rows evenly apart": named.iloc[::2],
            "named rows not evenly apart": named.loc[[0, 1, 3]],
        }
        for label, frame in selections.items():
            with self.subTest(label):
                restored, columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame)
                self.assertEqual(str(restored.index.dtype), "int64")
                self.assertEqual(restored.index.name, "trip")
                self.assertEqual(codec.index_column_names(frame), ["trip"])
                self.assertEqual(columns, ["trip", *TRIPS.columns])

    def test_a_default_index_adds_no_column_and_no_key(self):
        """A ``RangeIndex`` from 0 by 1 with no name says nothing: the file
        is as before, with no ``pandas`` key."""
        import tempfile
        from pathlib import Path

        import pyarrow.parquet as pq

        frame = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            codec._write_dataframe_parquet(frame, path, spill_folder=codec.spill_folder_beside(path))
            schema = pq.read_schema(path)
        self.assertEqual(schema.names, ["a", "b"])
        self.assertNotIn(b"pandas", schema.metadata or {})

    def test_a_table_with_no_columns_reads_back_with_its_rows_numbered_from_0(self):
        """``pd.DataFrame()``, ``pd.DataFrame(index=range(3))``, ``df[[]]``
        and a filter's ``df[[]]`` did not store: DuckDB stores no table with
        no columns ("Need a DataFrame with at least one column"). The file
        holds the table's row numbers as its one column, which the readers
        of its columns leave out (``codec.holds_only_row_numbers``), and the
        table reads back with no columns and its rows, numbered from 0."""
        import pyarrow.parquet as pq

        tables = {
            "no rows": (pd.DataFrame(), 0),
            "rows with no columns": (pd.DataFrame(index=range(3)), 3),
            "a table's columns left out": (TRIPS[[]], 5),
            "a filter's rows with the columns left out": (TRIPS[TRIPS.n > 3][[]], 2),
        }
        for label, (frame, rows) in tables.items():
            path = self.written(frame)[0]
            restored = codec._restore_frame_from_parquet(pd.read_parquet(path), [])

            self.assertEqual(restored.shape, (rows, 0), label)
            pd.testing.assert_index_equal(restored.index, pd.RangeIndex(rows), exact=True, obj=label)
            self.assertTrue(codec.holds_only_row_numbers(pq.read_schema(path)), label)

    def test_a_table_with_no_columns_and_an_index_of_text_holds_no_row_numbers(self):
        """pandas' own ``to_parquet`` of a table with no columns and an index
        of text with no name, as a file uploaded to the Data Catalog can be,
        holds that index under the name the writer gives row numbers
        (``codec.ROW_NUMBERS_COLUMN``), which its key names as the index. Its
        labels are text: it holds no row numbers, and its readers show it."""
        from pathlib import Path

        import pyarrow.parquet as pq

        path = Path(self.folder) / "uploaded.parquet"
        pd.DataFrame(index=pd.Index(["a", "b", "c"])).to_parquet(path)
        schema = pq.read_schema(path)

        self.assertEqual(schema.names, [codec.ROW_NUMBERS_COLUMN])
        self.assertFalse(codec.holds_only_row_numbers(schema))

    def test_a_table_with_an_index_and_no_columns_reads_back_as_before(self):
        """An index with a name, or of text, is a column of the file, so a
        table with no other column stores, and reads back with its index."""
        tables = {
            "a named index": pd.DataFrame(index=pd.Index(["a", "b"], name="k")),
            "an index of text": pd.DataFrame(index=pd.Index(["a", "b"])),
        }
        for label, frame in tables.items():
            restored, columns = self.stored(frame)

            self.assertEqual(restored.shape, frame.shape, label)
            pd.testing.assert_index_equal(restored.index, frame.index, obj=label)
            self.assertEqual(columns, codec.index_column_names(frame), label)

    def test_a_column_named_as_pyarrow_names_a_level_stays_a_column(self):
        """A table whose column is labelled ``__index_level_0__``, the name
        pyarrow gives an index level with no name, keeps it as a column: the
        file holds the column and no key that names it as the index."""
        frame = pd.DataFrame({"__index_level_0__": [7, 8]})

        restored, columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(columns, ["__index_level_0__"])

    def test_a_datetime_index_reads_back_as_the_index(self):
        """A table ``resample`` gives, by month."""
        frame = TRIPS.set_index("when")[["n"]].resample("MS").sum()

        restored, columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame, check_freq=False)
        self.assertEqual(columns, ["when", "n"])

    def test_a_category_index_reads_back_as_its_values(self):
        """As a category column of text reads back as text."""
        frame = TRIPS.astype({"borough": "category"}).groupby("borough", observed=True)[["n"]].sum()

        restored, _columns = self.stored(frame)

        self.assertEqual(restored.index.name, "borough")
        self.assertEqual(restored.index.tolist(), ["Bronx", "Kings", "Queens"])
        self.assertEqual(restored["n"].tolist(), [4, 4, 7])

    def test_an_index_duckdb_cannot_store_reads_back_as_its_text(self):
        """Months (periods) and the bins of ``pd.cut`` (a category of
        intervals): DuckDB refuses both, and no reader decodes an index. A
        node that returned one stored on main, without its index; it must
        not fail now."""
        by_month = TRIPS.groupby(TRIPS["when"].dt.to_period("M"))[["n"]].sum()
        by_bin = TRIPS.groupby(pd.cut(TRIPS["n"], [0, 2, 5]), observed=True)[["mode"]].count()

        restored, _columns = self.stored(by_month)
        self.assertEqual(restored.index.name, "when")
        self.assertEqual(restored.index.tolist(), ["2024-01", "2024-02", "2024-03"])
        self.assertEqual(restored["n"].tolist(), [3, 3, 9])

        restored, _columns = self.stored(by_bin)
        self.assertEqual(restored.index.name, "n")
        self.assertEqual(restored.index.tolist(), ["(0, 2]", "(2, 5]"])
        self.assertEqual(restored["mode"].tolist(), [2, 3])

    def test_an_index_duckdb_cannot_register_is_stored_as_its_text(self):
        """A level of geometries, of complex numbers or of sparse values:
        DuckDB refuses each type. A node that returned such a table stored on
        main, without its index. It must not fail now. A geometry reads back
        as its WKT, a complex number as its text, a sparse value as its
        value."""
        cases = {
            "geometries": (
                pd.Index(gpd.GeoSeries([Point(0, 0), Point(1, 1)]), name="g"),
                ["POINT (0 0)", "POINT (1 1)"],
            ),
            "complex numbers": (pd.Index([1 + 2j, 3j], name="c"), ["(1+2j)", "3j"]),
            "sparse values": (pd.Index(pd.arrays.SparseArray([0, 5]), name="s"), [0, 5]),
        }
        for label, (index, labels) in cases.items():
            with self.subTest(label):
                restored, columns = self.stored(pd.DataFrame({"n": [1, 2]}, index=index))

                self.assertEqual(restored.index.name, index.name)
                self.assertEqual(restored.index.tolist(), labels)
                self.assertEqual(columns, [index.name, "n"])

    def test_labels_with_the_same_text_stay_apart(self):
        """The labels ``1`` and ``"1"``, or two tuples: the file holds them
        as JSON text, as it holds a column of such objects, and the readers
        decode them. The text of each label would make ``1`` and ``"1"``
        one label."""
        cases = {
            "a number and its text": pd.Index([1, "1"], dtype=object, name="m"),
            "tuples": pd.Index([(1, 2), (1, "2")], dtype=object, name="t", tupleize_cols=False),
        }
        for label, index in cases.items():
            with self.subTest(label):
                restored, _columns = self.stored(pd.DataFrame({"n": [1, 2]}, index=index))

                pd.testing.assert_index_equal(restored.index, index)

    def test_an_integer_level_with_a_missing_entry_is_stored_as_it_is(self):
        """The file holds each integer as it is, 2**53 + 1 among them, in a
        nullable index and in a ``MultiIndex`` level with a missing entry.
        ``get_level_values`` gives such a level as floats, and a float holds
        no integer above 2**53."""
        import pyarrow.parquet as pq

        big = 2**53 + 1
        cases = {
            "a nullable index": (
                pd.Index([big, None], dtype="Int64", name="k"), [big, None],
            ),
            "a MultiIndex level": (
                pd.MultiIndex(levels=[[big, 3], ["a", "b", "c"]], codes=[[0, -1, 1], [0, 1, 2]], names=["k", "s"]),
                [big, None, 3],
            ),
        }
        for label, (index, stored) in cases.items():
            with self.subTest(label):
                path, _encoded = self.written(pd.DataFrame({"n": range(len(index))}, index=index))

                self.assertEqual(pq.read_table(path).column("k").to_pylist(), stored)

    def test_a_level_keeps_a_name_the_file_cannot_hold(self):
        """An empty name, a name that pyarrow keeps for itself and a name
        that is not text read back as they are. The level's column in the
        file takes the name that the page shows
        (:func:`codec.index_column_names`)."""
        cases = {
            "an empty name": (pd.Index(["x", "y"], name=""), ["index", "n"]),
            "an empty name of a second level": (
                pd.MultiIndex.from_arrays([["a", "b"], ["x", "y"]], names=["k", ""]), ["k", "level_1", "n"],
            ),
            "a name pyarrow keeps for itself": (
                pd.Index(["x", "y"], name="__index_level_0__"), ["index", "n"],
            ),
            "a number": (pd.Index(["x", "y"], name=7), ["7", "n"]),
            "a RangeIndex named with a number": (pd.RangeIndex(0, 2, name=7), ["7", "n"]),
        }
        for label, (index, columns) in cases.items():
            with self.subTest(label):
                frame = pd.DataFrame({"n": [1, 2]}, index=index)

                restored, file_columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame)
                self.assertEqual(file_columns, columns)

    def test_an_index_leaves_the_names_of_the_columns_as_they_are(self):
        """A column whose name a column before it holds with no case, and a
        column with an empty name, have another name in the file
        (:func:`codec._stored_column_names`). The columns of a table with an
        index get the names that they get with no index, no level takes the
        name of a column, and each column reads back under its label."""
        cases = {
            "names that differ in case alone": (
                pd.DataFrame({"x": [1, 2], "X": [3, 4]}), "X_1", ["x", "X_1"], ["level_0"],
            ),
            "an empty name": (pd.DataFrame({"": [1, 2]}), "k", ["C0"], ["k"]),
        }
        for label, (frame, name, stored_columns, level_columns) in cases.items():
            with self.subTest(label):
                indexed = frame.set_axis(pd.Index(["a", "b"], name=name))

                _plain, plain_columns = self.stored(frame)
                restored, file_columns = self.stored(indexed)

                self.assertEqual(plain_columns, stored_columns)
                self.assertEqual(file_columns, [*level_columns, *stored_columns])
                self.assertEqual(list(restored.columns), list(frame.columns))
                self.assertEqual(restored.index.name, name)
                self.assertEqual(restored.index.tolist(), ["a", "b"])

    def test_an_index_named_as_a_column_reads_back_beside_it(self):
        """The level's column in the file takes another name
        (:func:`codec.index_column_names`); it reads back as the index under
        its own name, beside the column."""
        frame = TRIPS.set_index("borough", drop=False)[["borough", "n"]]

        restored, columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(columns, ["level_0", "borough", "n"])

    def test_an_index_named_as_a_column_in_another_case_outside_a_to_z_keeps_its_name(self):
        """DuckDB tells column names apart by case in A to Z alone, so
        ``Straße`` beside ``strasse`` is two names in the file, as on the
        page (:func:`codec.index_column_names`)."""
        frame = pd.DataFrame({"strasse": [1, 2]}).set_axis(pd.Index(["a", "b"], name="Straße"))

        restored, columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(columns, ["Straße", "strasse"])

    def test_an_unnamed_level_of_objects_with_no_value_reads_back_as_text(self):
        """An index with no name, of objects with no value, as a filter that
        keeps no row leaves, or whose values are all missing, is a column of
        text in the file, and it reads back as an index of text. DuckDB typed
        it as integers, so the next node, the page's JSON route and a CSV
        export took it for row numbers, while the Arrow route showed it."""
        trips = TRIPS[["borough", "n"]]
        frames = {
            "no rows": trips.set_axis(pd.Index([1, "a", 3, "b", (5,)], dtype=object)).iloc[:0],
            "all missing": trips.set_axis(pd.Index([None] * len(trips), dtype=object)),
        }
        for label, frame in frames.items():
            with self.subTest(label):
                restored, columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame.set_axis(pd.Index([None] * len(frame), dtype="str")))
                self.assertEqual(columns, ["index", "borough", "n"])
                self.assertEqual(codec.index_column_names(restored), ["index"])
                self.assertEqual(codec.index_column_names(frame), ["index"])

    def test_a_duration_beside_an_index_reads_back(self):
        """Both keys at once: ``pandas`` for the index and ``ARROW:schema``
        for the duration. pyarrow reads the schema's metadata from the
        ``ARROW:schema`` key alone when the file has one."""
        frames = {
            "a duration column": TRIPS.groupby("borough")[["trip_time", "n"]].sum(),
            "a duration index": TRIPS.set_index("trip_time")[["n"]],
        }
        for label, frame in frames.items():
            with self.subTest(label):
                restored, _columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame)

    def test_an_index_level_is_named_as_the_page_shows_it(self):
        frame = pd.DataFrame({"n": [1, 2], "Index": [3, 4]})
        cases = {
            "a RangeIndex": (frame, []),
            "a named level": (frame.set_axis(pd.Index(["a", "b"], name="zone")), ["zone"]),
            "row numbers": (TRIPS.loc[[0, 1, 3]], []),
            "row numbers beside a column called Index": (frame.set_axis(pd.Index([5, 9])), []),
            "row numbers in a category": (frame.set_axis(pd.CategoricalIndex([5, 9])), []),
            "row numbers as objects": (frame.set_axis(pd.Index([5, 9], dtype=object)), []),
            "row numbers in a category beside a category of text": (
                frame.set_axis(pd.CategoricalIndex([5, 9], categories=[5, 9, "other"])), [],
            ),
            "row numbers as sparse integers": (frame.set_axis(pd.Index(pd.arrays.SparseArray([5, 9]))), []),
            "row numbers as sparse objects": (
                frame.set_axis(pd.Index(pd.arrays.SparseArray([5, 9], dtype=object))), [],
            ),
            "an unnamed level of objects with no value": (
                frame[["n"]].iloc[:0].set_axis(pd.Index([], dtype=object)), ["index"],
            ),
            "a named RangeIndex": (frame.rename_axis("zone"), ["zone"]),
            "a level named as a column in another case outside A to Z": (
                pd.DataFrame({"strasse": [1, 2]}).set_axis(pd.Index(["a", "b"], name="Straße")), ["Straße"],
            ),
            "an unnamed level": (frame[["n"]].set_axis(pd.Index(["a", "b"])), ["index"]),
            "an unnamed level beside a column called Index": (frame.set_axis(pd.Index(["x", "y"])), ["level_0"]),
            "unnamed levels": (
                frame.set_axis(pd.MultiIndex.from_arrays([["a", "b"], [1, 2]])), ["level_0", "level_1"],
            ),
            "a level named as a column, in another case": (
                frame.set_axis(pd.Index(["a", "b"], name="N")), ["level_0"],
            ),
            "a level named as a column, beside a column called level_0": (
                pd.DataFrame({"n": [1, 2], "level_0": [3, 4]}).set_axis(pd.Index(["a", "b"], name="n")),
                ["level_0_1"],
            ),
            "two levels of one name": (
                frame.set_axis(pd.MultiIndex.from_arrays([["a", "b"], [1, 2]], names=["zone", "zone"])),
                ["zone", "level_1"],
            ),
            "an empty name": (frame[["n"]].set_axis(pd.Index(["a", "b"], name="")), ["index"]),
            "an empty name of a second level": (
                frame.set_axis(pd.MultiIndex.from_arrays([["a", "b"], [1, 2]], names=["zone", ""])),
                ["zone", "level_1"],
            ),
            "a name pyarrow keeps for itself": (
                frame[["n"]].set_axis(pd.Index(["a", "b"], name="__index_level_0__")), ["index"],
            ),
            "a name that is not text": (frame.set_axis(pd.Index(["a", "b"], name=7)), ["7"]),
        }
        for label, (table, names) in cases.items():
            with self.subTest(label):
                self.assertEqual(codec.index_column_names(table), names)
                self.assertEqual(
                    list(codec.index_as_columns(table).columns), [*names, *table.columns]
                )


class TestStoredIndexLevels(unittest.TestCase):
    """A table's index levels as its file's ``pandas`` key names them, with
    no row read (``codec.stored_index_levels``): both routes of ``/get``
    name a stored table's levels so, and the Data Catalog's preview an
    uploaded file's. They are the names a reader of the file's rows shows
    the levels as, and those of them that the next node's ``reset_index()``
    makes a column of under exactly that name, as it does on the whole
    table with no rows that pyarrow reads from the file.
    """

    def setUp(self):
        import tempfile

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    @staticmethod
    def shapes():
        """``{label: (table, pandas_writes)}``: tables whose index is no row
        numbers, and whether pandas' own ``to_parquet`` writes each too, as
        a file uploaded to the Data Catalog can be. pandas warns that a
        level named by a number, or labels of text and numbers, do not read
        back as they were, and it writes two levels of one name, or a level
        named 1 beside the label 1, as two columns of one name, which
        pyarrow cannot read back."""
        trips = TRIPS[["borough", "mode", "n"]]
        text = pd.Index(list("abcde"))
        two_ks = trips.set_index(["borough", "mode"])
        two_ks.index = two_ks.index.set_names(["k", "k"])
        numbers = pd.DataFrame(np.arange(15).reshape(5, 3))
        dated = pd.DataFrame(np.arange(10).reshape(5, 2), columns=pd.to_datetime(["2024-01-01", "2024-01-02"]))
        wide = pd.DataFrame({f"c{i}": range(5) for i in range(300)})
        return {
            "a named index": (trips.groupby("borough")[["n"]].sum(), True),
            "a MultiIndex": (trips.groupby(["borough", "mode"])[["n"]].sum(), True),
            "an index of text with no name": (trips.set_axis(text), True),
            "text beside a column called index": (trips.assign(index=1).set_axis(text), True),
            "text beside columns called index and level_0": (trips.assign(index=1, level_0=2).set_axis(text), True),
            "a level kept beside its column": (trips.set_index("borough", drop=False), True),
            "Borough beside borough": (trips.set_index(trips["borough"].rename("Borough")), True),
            "a level named as a column in another case": (
                trips[["borough", "n"]].assign(Mode=1).set_index(trips["mode"]), True,
            ),
            "labels of one name in two cases": (trips.assign(Mode=1).set_index("borough"), True),
            "a named column index": (trips.set_index("borough").rename_axis(columns="attr"), True),
            "a level named by a number": (trips.set_index(trips["borough"].rename(2023)), False),
            "levels named by numbers": (trips.set_index(["borough", "mode"]).rename_axis([0, 1]), False),
            "two levels of one name": (two_ks, False),
            "labels of numbers": (numbers.set_axis(pd.Index(list("abcde"), name="k")), True),
            "labels of numbers, a level named 1": (numbers.set_axis(pd.Index(list("abcde"), name=1)), False),
            "labels of numbers, levels named True and x": (
                numbers.set_axis(pd.MultiIndex.from_arrays([list("abcde"), list("vwxyz")], names=[True, "x"])), False,
            ),
            "a pivot table": (trips.pivot_table(index="borough", columns="mode", values=["n"], aggfunc="sum"), True),
            "labels of dates, a level named as one": (
                dated.set_axis(pd.Index(list("abcde"), name="2024-01-01")), True,
            ),
            "labels of floats, a level named 1": (
                pd.DataFrame(np.zeros((5, 2)), columns=[0.5, 1.0]).set_axis(pd.Index(list("abcde"), name=1)), False,
            ),
            "labels of text and numbers, a level named True": (
                pd.DataFrame(np.zeros((5, 2)), columns=["a", 1]).set_axis(pd.Index(list("abcde"), name=True)), False,
            ),
            "300 columns, a level named as one in another case": (
                wide.set_axis(pd.Index(list("abcde"), name="C7")), True,
            ),
            "300 columns, text beside columns called index and level_0": (
                wide.assign(index=1, level_0=2).set_axis(text), True,
            ),
            "Status beside status, a level named status_1": (
                pd.DataFrame({"Status": range(5), "status": range(5, 10)}).set_axis(
                    pd.Index(list("abcde"), name="status_1"),
                ),
                True,
            ),
            # pandas writes the labels True and False as "True" and "False",
            # which pyarrow casts back to booleans: both True, which a reader
            # calls True and True_1.
            "labels of booleans, a level named True_1": (
                pd.DataFrame([[1, 2]] * 5, columns=[True, False]).set_axis(pd.Index(list("abcde"), name="True_1")),
                True,
            ),
            "labels of booleans, a level named False": (
                pd.DataFrame([[1, 2]] * 5, columns=[True, False]).set_axis(pd.Index(list("abcde"), name="False")),
                True,
            ),
        }

    def files(self):
        """``(label, writer, path)``: each table of :meth:`shapes` as the
        writer stores a node's table (``_prepare_frame_for_parquet``, then
        ``_write_dataframe_parquet``), and as pandas' own ``to_parquet``
        writes it where it does."""
        import uuid
        from pathlib import Path

        for label, (frame, pandas_writes) in self.shapes().items():
            prepared, _encoded = codec._prepare_frame_for_parquet(frame)
            path = Path(self.folder) / f"{uuid.uuid4().hex}.parquet"
            codec._write_dataframe_parquet(prepared, path, spill_folder=codec.spill_folder_beside(path))
            yield label, "Curio", path
            if pandas_writes:
                path = Path(self.folder) / f"{uuid.uuid4().hex}.parquet"
                frame.to_parquet(path)
                yield label, "pandas", path

    @staticmethod
    def made_columns(schema, levels):
        """Those of *levels* that ``reset_index()`` makes a column of under
        exactly that name, on the whole table with no rows that pyarrow
        reads from the file whose schema is *schema*: none when either
        raises."""
        try:
            made = list(schema.empty_table().to_pandas().reset_index().columns[: len(levels)])
        except Exception:  # noqa: BLE001 - pyarrow or reset_index() raises: no level is made a column
            return []
        return [name for name, label in zip(levels, made) if isinstance(label, str) and label == name]

    def test_the_levels_are_named_as_a_reader_of_the_rows_shows_them(self):
        """pandas' own ``to_parquet`` stores a level named as a column
        (``set_index('borough', drop=False)``) under the name pyarrow gives
        a level with no name, ``__index_level_0__``, and its own name in
        the key. That level was named ``index``, where a reader of the rows
        shows ``level_0``."""
        import pyarrow.parquet as pq

        for label, writer, path in self.files():
            with self.subTest(label, writer=writer):
                levels, _resettable = codec.stored_index_levels(pq.read_schema(path))
                self.assertEqual(levels, codec.index_column_names(pd.read_parquet(path)))

    def test_the_levels_reset_index_makes_columns_of_are_the_whole_tables(self):
        """Wide tables among them, labelled by text, numbers, dates or a
        ``MultiIndex``, beside a level that clashes with a column or with
        another level, or does not."""
        import pyarrow.parquet as pq

        for label, writer, path in self.files():
            with self.subTest(label, writer=writer):
                schema = pq.read_schema(path)
                levels, resettable = codec.stored_index_levels(schema)
                self.assertTrue(levels)
                self.assertEqual(resettable, self.made_columns(schema, levels))

    def test_a_key_with_two_entries_for_one_column_names_its_level_by_the_last(self):
        """pyarrow names a column by the last of its entries in the
        ``pandas`` key; the level was named by the first."""
        from pathlib import Path

        import pyarrow as pa
        import pyarrow.parquet as pq

        def entry(name, field):
            return {"name": name, "field_name": field, "pandas_type": "unicode", "numpy_type": "object", "metadata": None}

        key = {
            "index_columns": ["__index_level_0__"],
            "column_indexes": [],
            "columns": [entry("v", "v"), entry("first", "__index_level_0__"), entry("last", "__index_level_0__")],
        }
        table = pa.table({"v": ["x", "y"], "__index_level_0__": ["a", "b"]})
        path = Path(self.folder) / "two entries.parquet"
        pq.write_table(table.replace_schema_metadata({"pandas": json.dumps(key)}), path)

        self.assertEqual(pd.read_parquet(path).index.name, "last")
        self.assertEqual(codec.stored_index_levels(pq.read_schema(path))[0], ["last"])

    def test_schemas_alike_but_for_their_key_are_each_named_by_their_own_read_in_turn(self):
        """The table with no rows that pyarrow reads from a file is kept for
        the schema it was read from, so the names of a file's columns and of
        its levels read it once. pandas' own ``to_parquet`` of the labels
        ``True`` and ``False`` keeps their text, which pyarrow casts back to
        booleans; the same schema with a key that calls the labels text reads
        them as text. Read in turn, each is named by its own key."""
        from pathlib import Path

        import pyarrow.parquet as pq

        path = Path(self.folder) / "flags.parquet"
        pd.DataFrame([[1, 2]] * 2, columns=[True, False]).set_axis(pd.Index(["a", "b"], name="k")).to_parquet(path)
        flags = pq.read_schema(path)
        key = json.loads(flags.metadata[b"pandas"])
        key["column_indexes"][0].update(pandas_type="unicode", numpy_type="object")
        text = flags.with_metadata({**flags.metadata, b"pandas": json.dumps(key).encode()})
        expected = {
            "flags": codec._stored_column_names(flags.empty_table().to_pandas().columns),
            "text": codec._stored_column_names(text.empty_table().to_pandas().columns),
        }

        named = [(label, list(codec.stored_column_names(schema).values()))
                 for label, schema in (("flags", flags), ("text", text), ("flags", flags), ("text", text))]

        self.assertNotEqual(expected["flags"], expected["text"])
        self.assertEqual(named, [(label, expected[label]) for label, _names in named])

    def test_stored_levels_named_as_a_column_of_the_table_read_name_none_of_its_levels(self):
        """A page takes the levels its file stores (``codec.index_levels``)
        beside its columns, named as a reader of its rows names them
        (``codec.index_as_columns``). When the file and the reader named a
        column apart, a stored level took that column's name, the page held
        two columns of one name, and every page of the catalog's preview
        failed with "'DataFrame' object has no attribute 'dtype'". Stored
        levels that meet a column's name, with no ASCII case as DuckDB
        compares names, or each other's, are not taken: the table read is
        judged by itself. Any others are."""
        frame = pd.DataFrame({"a": [1, 2], "B": [3, 4]}, index=pd.Index(["x", "y"], name="k"))
        two = frame.set_axis(pd.MultiIndex.from_arrays([["x", "y"], ["v", "w"]], names=["k", "m"]), axis=0)

        self.assertEqual(codec.index_levels(frame, (["a"], ["a"])), (["k"], ["k"]))
        self.assertEqual(codec.index_levels(frame, (["b"], [])), (["k"], ["k"]))
        self.assertEqual(codec.index_levels(two, (["j", "J"], [])), (["k", "m"], ["k", "m"]))
        self.assertEqual(list(codec.index_as_columns(frame, codec.index_levels(frame, (["a"], ["a"]))[0]).columns), ["k", "a", "B"])
        self.assertEqual(codec.index_levels(frame, (["level_0"], [])), (["level_0"], []))
        self.assertEqual(codec.index_levels(two, (["j", "l"], ["j"])), (["j", "l"], ["j"]))


class TestLevelHoldsLabels(unittest.TestCase):
    """Whether the column of a level kept as JSON text holds index labels
    alone (``codec.level_holds_labels``), decided as ``_decoded_level``
    decides it of all the column's values, decoding only the values whose
    text can be a dict or a list that holds one."""

    def setUp(self):
        import tempfile

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_a_column_typed_as_a_dictionary_of_text_or_string_view_is_filtered_as_text(self):
        """A file another writer made can type the level's column as a
        dictionary of text or as ``string_view``, for which
        ``pyarrow.compute``'s regex has no kernel, so every value of such a
        column was decoded. It is read as text first: as in a column of
        ``string``, only the values that can be no label are decoded, and
        the level is decided as before."""
        from pathlib import Path

        import pyarrow as pa
        import pyarrow.parquet as pq

        typed = {
            "dictionary": lambda texts: texts.dictionary_encode(),
            "string_view": lambda texts: texts.cast(pa.string_view()),
        }
        levels = {
            "labels, a text that holds a brace among them": ([*range(998), "{x}", "a"], True, 0),
            "a list that holds a dict last": ([*range(999), [{"k": 1}]], False, 1),
        }
        decode = codec._decode_object_cell_from_parquet
        for type_name, as_typed in typed.items():
            for level_name, (labels, holds, decodes) in levels.items():
                with self.subTest(type=type_name, level=level_name):
                    texts = pa.array([codec._encode_object_cell_for_parquet(label) for label in labels], type=pa.string())
                    path = Path(self.folder) / f"{type_name}-{holds}.parquet"
                    pq.write_table(pa.table({"tag": as_typed(texts)}), path)
                    parquet_file = pq.ParquetFile(path)
                    self.assertNotEqual(parquet_file.schema_arrow.field("tag").type, pa.string())

                    with unittest.mock.patch.object(codec, "_decode_object_cell_from_parquet", wraps=decode) as counted:
                        self.assertIs(codec.level_holds_labels(parquet_file, "tag"), holds)

                    self.assertEqual(counted.call_count, decodes)


class TestAColumnsLabels(unittest.TestCase):
    """Each column reads back from its file under its own label, with its
    own cells. DuckDB named each column by the text of its label and added
    ``_1`` to a name that a column before it held with no case. So the label
    ``0`` read back as ``"0"``, and ``status`` beside ``Status`` as
    ``status_1``. The decode record named neither, so their objects read
    back as JSON text. Two columns of one label stopped the write with
    ``AttributeError``.
    """

    setUp = TestATablesIndex.setUp
    written = TestATablesIndex.written
    stored = TestATablesIndex.stored

    def test_a_label_that_is_not_text_reads_back_as_it_is(self):
        """The file holds the text of the label, and the label reads back,
        the decode of its objects with it."""
        cases = {
            "a number beside text, with objects": (
                pd.DataFrame({0: [{"kind": "A"}, {"kind": "B"}], "t": ["a", "b"]}), ["0", "t"],
            ),
            "numbers": (pd.DataFrame([[1, 2]], columns=[3, 7]), ["3", "7"]),
            "a float": (pd.DataFrame({1.5: [1, 2]}), ["1.5"]),
            "booleans": (pd.DataFrame({True: [1], False: [2]}), ["True", "False"]),
        }
        for label, (frame, names) in cases.items():
            with self.subTest(label):
                restored, file_columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame)
                self.assertEqual(file_columns, names)

    def test_labels_that_differ_in_case_alone_read_back_as_they_are(self):
        frame = pd.DataFrame([[{"k": 1}, {"k": 2}]], columns=["Status", "status"])

        _path, encoded = self.written(frame)
        restored, file_columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(file_columns, ["Status", "status_1"])
        self.assertEqual(encoded, ["Status", "status_1"])

    def test_labels_that_differ_in_a_case_outside_ascii_keep_their_names(self):
        """DuckDB compares names with no case in the letters A to Z alone:
        it keeps ``Straße`` beside ``Strasse``, and ``Émile`` beside
        ``émile``. A file written before the file kept the labels has these
        names, and its decode record names both columns."""
        frame = pd.DataFrame(
            [[{"k": 1}, {"k": 2}, {"k": 3}, {"k": 4}]], columns=["Straße", "Strasse", "Émile", "émile"],
        )

        _path, encoded = self.written(frame)
        restored, file_columns = self.stored(frame)
        legacy = codec._restore_frame_from_parquet(
            pd.DataFrame([['{"k": 1}', '{"k": 2}']], columns=["Straße", "Strasse"]), ["Straße", "Strasse"],
        )

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(file_columns, ["Straße", "Strasse", "Émile", "émile"])
        self.assertEqual(encoded, ["Straße", "Strasse", "Émile", "émile"])
        self.assertEqual(legacy.iloc[0].tolist(), [{"k": 1}, {"k": 2}])

    def test_labels_that_read_back_as_one_label_go_as_their_text(self):
        """pyarrow reads the labels ``1`` and ``1.0`` both as ``1.0``. The
        readers then named the columns ``1.0`` and ``1.0_1``, which the file
        does not hold: they decoded the text ``"123"`` as the number 123,
        and left the dict as JSON text. Such labels go as their text."""
        frame = pd.DataFrame([["123", {"k": 2}]], columns=pd.Index([1, 1.0], dtype=object))

        _path, encoded = self.written(frame)
        restored, file_columns = self.stored(frame)

        self.assertEqual(file_columns, ["1", "1.0"])
        self.assertEqual(encoded, ["1.0"])
        self.assertEqual(list(restored.columns), ["1", "1.0"])
        self.assertEqual(restored.iloc[0].tolist(), ["123", {"k": 2}])
        self.assertEqual(list(codec.index_as_columns(restored).columns), ["1", "1.0"])

    def test_a_tuple_label_with_a_missing_part_reads_back(self):
        """``MultiIndex.from_tuples([("x", 1), ("y", None)])``: the key held
        the text ``"nan"`` in a level of integers, which pyarrow could not
        read, so no reader read the file."""
        labels = pd.MultiIndex.from_tuples([("x", 1), ("y", None)])
        frame = pd.DataFrame([[1.0, 2.0]], columns=labels)

        restored, file_columns = self.stored(frame)

        self.assertEqual(file_columns, ["('x', 1.0)", "('y', nan)"])
        self.assertEqual(restored.iloc[0].tolist(), [1.0, 2.0])
        self.assertEqual(
            [str(label) for label in restored.columns], ["('x', 1.0)", "('y', nan)"],
        )

    def test_two_columns_of_one_label_read_back_as_two(self):
        """pandas' ``to_parquet`` refuses such a table. A node's table keeps
        both columns, as ``pd.concat`` of two tables gives them."""
        frame = pd.DataFrame([[{"k": 1}, 2, "x"], [{"k": 3}, 4, "y"]], columns=["a", "a", "a"])

        restored, file_columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(file_columns, ["a", "a_1", "a_2"])

    def test_the_labels_of_a_pivot_table_read_back_as_they_are(self):
        """Numbers, tuples of several values, days, zoned days and
        durations, and the name of the labels, such as ``year``."""
        trips = TRIPS.assign(
            year=[2023, 2023, 2024, 2024, 2024],
            day=TRIPS["when"].dt.normalize(),
            zoned_day=TRIPS["when"].dt.normalize().dt.tz_localize("UTC"),
        )
        cases = {
            "by year": trips.pivot_table(index="borough", columns="year", values="n", aggfunc="sum"),
            "two values by year": trips.pivot_table(
                index="borough", columns="year", values=["n", "mode"], aggfunc="count",
            ),
            "by day": trips.pivot_table(index="borough", columns="day", values="n", aggfunc="sum"),
            "by zoned day": trips.pivot_table(index="borough", columns="zoned_day", values="n", aggfunc="sum"),
            "by trip time": trips.pivot_table(index="borough", columns="trip_time", values="n", aggfunc="sum"),
            "unstack": trips.groupby(["borough", "mode"])["n"].sum().unstack(),
        }
        for label, frame in cases.items():
            with self.subTest(label):
                restored, _file_columns = self.stored(frame)

                pd.testing.assert_frame_equal(restored, frame)

    def test_a_label_with_no_text_reads_back(self):
        """An empty label and a missing one are ``C<n>`` in the file, as
        DuckDB names an empty one."""
        frame = pd.DataFrame([[1, 2, 3]], columns=["", np.nan, "t"])

        restored, file_columns = self.stored(frame)

        pd.testing.assert_frame_equal(restored, frame)
        self.assertEqual(file_columns, ["C0", "C1", "t"])

    def test_a_column_of_periods_or_intervals_reads_back_in_its_type(self):
        """DuckDB refuses both types, so such a table did not store. The
        file holds them as pandas' ``to_parquet`` does, beside an index and
        a duration."""
        frame = pd.DataFrame({
            "month": pd.PeriodIndex(["2024-01", None, "2024-03"], freq="M"),
            "week": pd.period_range("2024-01-01", periods=3, freq="W"),
            "bin": pd.arrays.IntervalArray.from_breaks([0, 2, 5, 9]),
            "share": pd.arrays.IntervalArray.from_tuples([(0.0, 0.5), None, (0.5, 1.0)], closed="left"),
            "day": pd.interval_range(pd.Timestamp("2024-01-01"), periods=3, freq="D"),
        })
        cases = {
            "alone": frame,
            "beside an index and a duration": frame.set_axis(pd.Index(["a", "b", "c"], name="k")).assign(
                trip_time=pd.to_timedelta([60, None, 30], unit="s"),
            ),
        }
        for label, table in cases.items():
            with self.subTest(label):
                restored, _file_columns = self.stored(table)

                pd.testing.assert_frame_equal(restored, table)

    def test_an_interval_of_times_reads_back_in_its_type_or_as_its_text(self):
        """By unit, with no zone and with a zone. DuckDB writes a time in
        seconds, and a zoned time in milliseconds, in microseconds, so
        pyarrow cannot read back the interval type that the file declares
        for them. A zoned interval in milliseconds then read back as a
        column of dicts, which a JavaScript node's input refused with
        ``Object of type datetime is not JSON serializable``. Such an
        interval goes as its text."""
        kept = {("ms", None), ("us", None), ("ns", None), ("us", "Europe/Paris"), ("ns", "Europe/Paris")}
        for unit in ("s", "ms", "us", "ns"):
            for zone in (None, "Europe/Paris"):
                with self.subTest(unit=unit, zone=zone):
                    breaks = pd.date_range("2024-01-01", periods=3, freq="D", tz=zone).as_unit(unit)
                    frame = pd.DataFrame({"span": pd.arrays.IntervalArray.from_breaks(breaks)})

                    restored, _file_columns = self.stored(frame)

                    if (unit, zone) in kept:
                        pd.testing.assert_frame_equal(restored, frame)
                    else:
                        self.assertEqual(restored["span"].tolist(), [str(value) for value in frame["span"]])

    def test_an_interval_duckdb_cannot_write_back_is_stored_as_its_text(self):
        """DuckDB writes a duration as a parquet INTERVAL, so an interval of
        durations goes as the text of each interval, as an index level of
        intervals does."""
        frame = pd.DataFrame({"span": pd.interval_range(pd.Timedelta("1D"), periods=2, freq="D")})

        restored, _file_columns = self.stored(frame)

        self.assertEqual(restored["span"].tolist(), [str(value) for value in frame["span"]])

    def test_a_decode_record_that_names_a_label_decodes_its_column(self):
        """A file written before the file kept the labels holds the label
        ``0`` as the column ``"0"``, and its decode record names ``0``."""
        frame = pd.DataFrame({"0": ['{"k": 1}'], "t": ['{"k": 2}']})

        restored = codec._restore_frame_from_parquet(frame, [0])

        self.assertEqual(restored["0"].tolist(), [{"k": 1}])
        self.assertEqual(restored["t"].tolist(), ['{"k": 2}'])

    def test_a_table_of_text_labels_has_no_key(self):
        """A file whose labels are the names of its columns is as before,
        with no ``pandas`` key."""
        import pyarrow.parquet as pq

        path, _encoded = self.written(pd.DataFrame({"a": [{"k": 1}], "b": ["x"]}))

        self.assertNotIn(b"pandas", pq.read_schema(path).metadata or {})

    def test_a_column_is_named_as_the_page_shows_it(self):
        """The page shows each column under its name in the file
        (:func:`codec.index_as_columns`), on both routes."""
        cases = {
            "a number beside text": (pd.DataFrame({0: [1], "t": [2]}), ["0", "t"]),
            "labels that differ in case alone": (
                pd.DataFrame([[1, 2]], columns=["Status", "status"]), ["Status", "status_1"],
            ),
            "two columns of one label": (pd.DataFrame([[1, 2]], columns=["a", "a"]), ["a", "a_1"]),
            "a name that a later name takes": (
                pd.DataFrame([[1, 2, 3]], columns=["a", "A", "a_1"]), ["a", "A_1", "a_1_1"],
            ),
            "labels that differ in a case outside ASCII": (
                pd.DataFrame([[1, 2]], columns=["Straße", "Strasse"]), ["Straße", "Strasse"],
            ),
            "thousands of columns of one label": (
                pd.DataFrame([range(3000)], columns=["a"] * 3000),
                ["a", *(f"a_{number}" for number in range(1, 3000))],
            ),
            "labels with no text": (pd.DataFrame([[1, 2]], columns=["", np.nan]), ["C0", "C1"]),
            "tuples": (
                pd.DataFrame([[1, 2]], columns=pd.MultiIndex.from_tuples([("n", 2023), ("n", 2024)])),
                ["('n', 2023)", "('n', 2024)"],
            ),
            "an index beside labels that differ in case alone": (
                pd.DataFrame([[1, 2]], columns=["Status", "status"], index=pd.Index(["a"], name="status_1")),
                ["level_0", "Status", "status_1"],
            ),
        }
        for label, (frame, columns) in cases.items():
            with self.subTest(label):
                self.assertEqual(list(codec.index_as_columns(frame).columns), columns)


class TestParquetWriterFootprint(unittest.TestCase):
    """The writer runs inside an address-space-capped child (#334).

    ``child._apply_rlimits`` caps RLIMIT_AS at the interpreter's footprint plus
    the operator's budget, and serialization happens inside that cap. DuckDB's
    defaults are sized for owning the machine: ``threads`` follows the host's
    core count and ``memory_limit`` is ~80% of system RAM, so writing three
    integers on a 64-core runner reserved enough address space to fail with
    ``OutOfMemoryException: Failed to allocate block of 32768 bytes``. Measured
    locally on 8 cores: default 7040 KB of peak RSS for one write, against
    496 KB constrained — and a runner has far more cores than that.

    Nothing here needs parallelism: it is one COPY of one frame.
    """

    @staticmethod
    def _limit_mb(config):
        return int(re.match(r"^(\d+)\s*(MB|MiB)$", config["memory_limit"]).group(1))

    def test_the_writer_budget_fits_inside_the_child_budget(self):
        """The two numbers have to stay in a sane relation (#358).

        The writer's ``memory_limit`` is spent INSIDE the RLIMIT_AS cap that
        ``--exec-memory-mb`` sets, so a writer budget at or above the child's
        budget puts the failure back exactly where #334 found it - DuckDB
        reserving address space the child does not have. Neither value is
        pinned to a literal here; what is pinned is that one leaves room for
        the other.
        """
        from utk_curio.sandbox.isolation import supervisor

        child_mb = supervisor.DEFAULT_LIMITS["memory_mb"]
        writer_mb = self._limit_mb(codec._writer_config({}))

        self.assertLess(
            writer_mb, child_mb,
            f"the writer may reserve {writer_mb}MB inside a {child_mb}MB child "
            "budget - that is #334's shape again",
        )
        # Half is arbitrary as a number and not as an idea: the writer is one
        # of several things sharing the child's address space, so it must not
        # be most of it.
        self.assertLessEqual(writer_mb, child_mb // 2, (writer_mb, child_mb))

    def test_the_relation_holds_at_every_budget_an_operator_can_set(self):
        """The real #334 fix, rather than the default-only version above.

        ``--exec-memory-mb`` is a documented knob and USAGE.md sells the host
        ceiling as budget x parallelism, which actively invites lowering it to
        fit more parallelism on a small host. While the writer's limit was a
        module constant it did not move when the budget did, so a low enough
        budget handed the child less headroom than DuckDB had been told it
        could spend - #334 again with the host swapped for a stale constant.
        """
        from utk_curio.sandbox.isolation import supervisor

        for child_mb in (supervisor.MIN_EXEC_MEMORY_MB, 100, 256, 512, 1024,
                         supervisor.DEFAULT_LIMITS["memory_mb"], 65536):
            with self.subTest(child_mb=child_mb):
                writer_mb = self._limit_mb(
                    codec._writer_config({"CURIO_EXEC_MEMORY_MB": str(child_mb)})
                )
                self.assertLessEqual(
                    writer_mb, child_mb // 2,
                    f"a {child_mb}MB child budget let the writer claim "
                    f"{writer_mb}MB",
                )

    def test_the_launcher_floor_keeps_the_writer_floor_from_biting(self):
        """Why ``MIN_EXEC_MEMORY_MB`` is the number it is.

        The writer will not derive below ``_WRITER_MEMORY_FLOOR_MB``, because
        under that DuckDB has no workable arena. That floor is only safe while
        the launcher refuses budgets small enough for it to bind: below twice
        the writer's floor, the clamp stops holding and the writer starts
        claiming most of the child's address space.
        """
        from utk_curio.sandbox.isolation import supervisor

        self.assertGreaterEqual(
            supervisor.MIN_EXEC_MEMORY_MB,
            codec._WRITER_MEMORY_FLOOR_MB * codec._WRITER_BUDGET_DIVISOR,
        )

    def test_an_unset_or_unusable_budget_falls_back_to_the_cap(self):
        """codec also runs where no budget is set - the in-process path.

        An unparseable value means "unset", not "zero", which is how
        ``IsolationConfig.from_environment`` reads the same variable. Reading
        it as zero would derive a limit of nothing at all.
        """
        for env in ({}, {"CURIO_EXEC_MEMORY_MB": ""},
                    {"CURIO_EXEC_MEMORY_MB": "lots"},
                    {"CURIO_EXEC_MEMORY_MB": "-1"}):
            with self.subTest(env=env):
                self.assertEqual(
                    self._limit_mb(codec._writer_config(env)),
                    codec._WRITER_MEMORY_CAP_MB,
                )

    def test_a_large_budget_does_not_raise_the_writer_above_its_cap(self):
        """The derivation lowers the limit; it never raises it.

        #334 was DuckDB sizing itself against a machine it did not own. A
        256GB host must not walk that back in through the budget.
        """
        config = codec._writer_config({"CURIO_EXEC_MEMORY_MB": "262144"})
        self.assertEqual(self._limit_mb(config), codec._WRITER_MEMORY_CAP_MB)

    def _captured_config(self, frame=None):
        import tempfile
        from pathlib import Path

        seen = {}
        real_connect = duckdb.connect

        def spy(*args, **kwargs):
            seen.update(kwargs.get("config") or {})
            return real_connect(*args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.parquet"
            with unittest.mock.patch.object(duckdb, "connect", spy):
                codec._write_dataframe_parquet(
                    frame if frame is not None else pd.DataFrame({"a": [1, 2, 3]}), path,
                    spill_folder=codec.spill_folder_beside(path),
                )
            self.assertTrue(path.exists())
        return seen

    def test_the_writer_runs_single_threaded(self):
        self.assertEqual(self._captured_config().get("threads"), 1)

    def test_the_writer_declares_a_bounded_memory_limit(self):
        limit = self._captured_config().get("memory_limit")
        self.assertIsNotNone(limit, "no memory_limit: DuckDB would size itself from host RAM")
        # A number plus a unit, and not gigabytes of it.
        self.assertRegex(str(limit), r"^\d+\s*(MB|MiB)$")

    def test_a_lowered_budget_reaches_the_real_write(self):
        """End to end through os.environ, not just the pure helper.

        The child inherits ``CURIO_EXEC_MEMORY_MB`` from the sandbox (the
        zygote is spawned without an ``env=``, and nothing scrubs it), so this
        is the path that actually runs under RLIMIT_AS.
        """
        import os

        with unittest.mock.patch.dict(os.environ, {"CURIO_EXEC_MEMORY_MB": "128"}):
            config = self._captured_config()
        self.assertEqual(config.get("memory_limit"), "64MB")
        self.assertEqual(config.get("threads"), 1)

    def test_a_large_frame_still_writes_under_that_limit(self):
        # The bound must not turn a big output into a failure: `register` is
        # zero-copy and COPY streams row groups, so the limit is not a ceiling
        # on the frame. 150 MB of frame through a 256 MB limit, locally 0.5 s.
        import numpy as np

        rows = 2_000_000
        frame = pd.DataFrame({"a": np.arange(rows), "b": np.random.rand(rows)})
        config = self._captured_config(frame)
        self.assertEqual(config.get("threads"), 1)


class TestStoreIndependence(unittest.TestCase):
    """The property that makes codec.py usable from an isolated process."""

    def test_codec_does_not_reach_the_store(self):
        source = __import__("pathlib").Path(codec.__file__).read_text(encoding="utf-8")
        # Strip the module docstring, which legitimately mentions util/db.py.
        body = source.split('"""', 2)[-1]
        for forbidden in ("util.db", "get_connection", "get_read_connection",
                          "init_db", "_shared_data_dir",
                          "_resolve_stored_artifact_path"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)

    def test_importing_codec_does_not_import_db(self):
        """A fresh interpreter, so a previously-imported db cannot mask this."""
        import subprocess

        result = subprocess.run(
            [sys.executable, "-c",
             ("import sys; import utk_curio.sandbox.util.codec; "
              "print('utk_curio.sandbox.util.db' in sys.modules)")],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "False", result.stdout)


class TestParsersReExports(unittest.TestCase):
    """parsers.py must keep exposing every moved name.

    worker.py imports detect_kind from parsers and seeds it into every node's
    namespace; test_sandbox_namespace.py pins that. The re-export shim is what
    keeps the split invisible to callers.
    """

    MOVED = (
        "NOT_KEPT_NOW", "PARQUET_DECODE_SIDECAR_SUFFIX", "_decode_object_cell_from_parquet",
        "_encode_object_cell_for_parquet", "_is_missing_value",
        "_json_safe_value", "_make_serializable",
        "_object_column_needs_json_encoding", "_parse_parquet_meta",
        "_prepare_frame_for_parquet", "_restore_frame_from_parquet",
        "_serialize_parquet_meta", "_write_dataframe_parquet",
        "detect_kind", "make_json_safe", "safe_json_loads",
    )

    def test_every_moved_name_is_still_importable_from_parsers(self):
        from utk_curio.sandbox.util import parsers

        for name in self.MOVED:
            with self.subTest(name=name):
                self.assertTrue(hasattr(parsers, name), name)

    def test_re_exports_are_the_same_objects(self):
        from utk_curio.sandbox.util import parsers

        for name in self.MOVED:
            if name.isupper():
                continue
            with self.subTest(name=name):
                self.assertIs(getattr(parsers, name), getattr(codec, name))


if __name__ == "__main__":
    unittest.main()


# ── shapely geometry in an ordinary cell ───────────────────────────────────

def test_make_serializable_converts_a_shapely_geometry_to_geojson():
    from shapely.geometry import Point

    result = codec._make_serializable(Point(0.5, 1.5))

    assert result == {"type": "Point", "coordinates": [0.5, 1.5]}


def test_make_serializable_uses_lists_not_tuples_for_coordinates():
    """shapely hands back tuples; JSON has no tuple, and callers compare
    against lists. The conversion has to happen here, not at dump time."""
    from shapely.geometry import Polygon

    result = codec._make_serializable(
        Polygon([(0, 0), (0, 1), (1, 1), (0, 0)])
    )

    assert result["type"] == "Polygon"
    assert isinstance(result["coordinates"], list)
    assert all(isinstance(ring, list) for ring in result["coordinates"])
    assert result["coordinates"][0][0] == [0.0, 0.0]


def test_make_serializable_handles_nested_geometry():
    from shapely.geometry import Point

    result = codec._make_serializable({"where": Point(1, 2), "n": 3})

    assert result == {"where": {"type": "Point", "coordinates": [1.0, 2.0]}, "n": 3}


def test_a_plain_dataframe_holding_shapely_survives_normalization():
    """D2: a plain DataFrame carrying shapely objects.

    `pd.DataFrame(gdf)` produces exactly this, and it used to emit the raw
    shapely object and die at `jsonify`.
    """
    import pandas as pd
    from shapely.geometry import Point

    from utk_curio.sandbox.util.parsers import normalize_dataframe_for_json, parseOutput

    df = pd.DataFrame({"name": ["A"], "where": [Point(1, 2)]})

    normalized = normalize_dataframe_for_json(df)
    assert normalized["where"].iloc[0] == {"type": "Point", "coordinates": [1.0, 2.0]}

    out = parseOutput(df)
    assert out["dataType"] == "dataframe"
    assert out["data"]["where"][0]["type"] == "Point"


def test_existing_containers_are_untouched_by_the_geometry_branch():
    """The geometry branch sits ahead of the dict/list cases; ordinary
    containers must reach them unchanged."""
    import numpy as np

    assert codec._make_serializable({"a": [1, 2]}) == {"a": [1, 2]}
    assert codec._make_serializable([{"b": (1, 2)}]) == [{"b": [1, 2]}]
    assert codec._make_serializable(np.array([1, 2])) == [1, 2]
