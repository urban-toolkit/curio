"""The Arrow artifact response: what it carries and what it refuses.

The canvas is about to start asking for this format, so the parts the JSON
body carries inline have to arrive in headers, and the one part the client
cannot yet decode -- WKB geometry -- has to be refused rather than served.

Beside the routes, what a JavaScript node gets of the same stored table: the
cells the JSON route sends for its dates, times and durations, and every
other cell as it got it before.
"""

import json
import os
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from utk_curio.sandbox.app import app
from utk_curio.sandbox.app.api import ARROW_IPC_MIME, ARROW_RESPONSE_HEADERS
from utk_curio.sandbox.util import parsers
from utk_curio.sandbox.util.db import init_db, release_connection


class ArrowRouteTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
        })
        env.start()
        self.addCleanup(env.stop)
        (Path(self._tmp.name) / ".curio" / "data").mkdir(parents=True, exist_ok=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()

    def get(self, art_id, *, arrow=True, geometry=False):
        headers = {}
        if arrow:
            headers["Accept"] = ARROW_IPC_MIME
        if geometry:
            headers["X-Curio-Accept-Geometry"] = "wkb"
        return self.client.get(
            "/get", query_string={"fileName": art_id}, headers=headers
        )

    def javascript_reads(self, code, art_id, data_type="dataframe"):
        """What a JavaScript node returns whose ``input_0`` is the stored
        artifact *art_id*, run as Play runs it (``worker.execute_js_code``)."""
        from utk_curio.sandbox.app.worker import execute_js_code

        result = execute_js_code(
            code, art_id, "curio.builtin/js-computation", data_type, save_dataset=False,
        )
        # A run with no value says why in its error: a cell json.dumps
        # refused, say, before Node started.
        self.assertTrue(result["output"]["path"], result["stderr"])
        return parsers.load_from_duckdb(result["output"]["path"])

    def frame(self):
        return pd.DataFrame({
            "n": [1, 2, 3],
            "label": ["a", "b", "c"],
            "value": [1.5, 2.5, 3.5],
        })


class SchemaHeaderTest(ArrowRouteTestCase):
    def test_the_schema_matches_what_the_json_path_sends(self):
        """Same dtypes, same spelling. vegaBehavior reads this to pick a spec."""
        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        json_body = self.get(art_id, arrow=False).get_json()
        arrow_headers = self.get(art_id).headers

        self.assertEqual(
            json.loads(arrow_headers["X-Curio-Schema"]), json_body["schema"]
        )

    def test_the_schema_survives_an_object_column(self):
        art_id = parsers.save_to_duckdb(
            pd.DataFrame({"n": [1], "tags": [{"a": 1}]}), "node-1"
        )
        schema = json.loads(self.get(art_id).headers["X-Curio-Schema"])
        self.assertEqual(set(schema), {"n", "tags"})


class SchemaMatchesAcrossDtypesTest(ArrowRouteTestCase):
    """Every dtype, both writers, compared against what the JSON path sends.

    The two paths reach parquet differently -- a DataFrame through DuckDB's
    COPY, a GeoDataFrame through pandas to_parquet -- and only one of them
    records pandas metadata, so the schema is derived from Arrow types in the
    common case. A mistake there is silent and per-column, which is what this
    exists to prevent.
    """

    def test_a_dataframes_dtypes_match_the_json_path(self):
        import numpy as np

        frame = pd.DataFrame({
            "i64": np.array([1, 2], dtype="int64"),
            "i32": np.array([1, 2], dtype="int32"),
            "f64": np.array([1.5, 2.5], dtype="float64"),
            "f32": np.array([1.5, 2.5], dtype="float32"),
            "b": [True, False],
            "s": ["x", "y"],
            "ts": pd.to_datetime(["2020-01-01", "2021-01-01"]),
        })
        art_id = parsers.save_to_duckdb(frame, "node-1")

        json_schema = self.get(art_id, arrow=False).get_json()["schema"]
        arrow_schema = json.loads(self.get(art_id).headers["X-Curio-Schema"])

        self.assertEqual(arrow_schema, json_schema)

    def test_a_geodataframes_dtypes_match_the_json_path(self):
        gpd = __import__("pytest").importorskip("geopandas")
        from shapely.geometry import Point

        gdf = gpd.GeoDataFrame({
            "n": [1, 2],
            "value": [1.5, 2.5],
            "label": ["a", "b"],
            "geometry": [Point(0, 0), Point(1, 1)],
        }, crs="EPSG:4326")
        art_id = parsers.save_to_duckdb(gdf, "node-1")

        json_schema = self.get(art_id, arrow=False).get_json()["schema"]
        arrow_schema = json.loads(
            self.get(art_id, geometry=True).headers["X-Curio-Schema"]
        )

        # Including the geometry column: GeoParquet stores it as WKB binary,
        # but both paths report geopandas' ``geometry`` dtype, because what a
        # consumer wants to know is what the column means.
        self.assertEqual(arrow_schema, json_schema)


class TemporalCellsTest(ArrowRouteTestCase):
    """What the JSON path sends for dates and timestamps, and the Arrow types
    they arrive as. The canvas's arrowEnvelope.ts turns those types back into
    exactly these strings (arrowEnvelope.test.ts); a change on either side has
    to move both, or the two paths show different values for one cell. A
    JavaScript node gets the same strings.
    """

    def frame(self):
        import datetime

        return pd.DataFrame({
            "day": [datetime.date(2024, 5, 1), None],
            "naive": pd.to_datetime(["2024-05-01 12:30:45.123456", None], format="ISO8601"),
            "zoned": pd.to_datetime(["2024-05-01 00:00:00", None], format="ISO8601")
                       .tz_localize("America/Chicago"),
            "nanos": pd.to_datetime(["2024-05-01 00:00:00.000000001", None], format="ISO8601"),
        })

    def test_dates_and_timestamps_are_isoformat_strings(self):
        import pyarrow as pa

        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        data = self.get(art_id, arrow=False).get_json()["data"]
        self.assertEqual(data["day"], ["2024-05-01", None])
        # A missing timestamp is the string "NaT", not null.
        self.assertEqual(data["naive"], ["2024-05-01T12:30:45.123456", "NaT"])
        # DuckDB keeps a zoned column as UTC.
        self.assertEqual(data["zoned"], ["2024-05-01T05:00:00+00:00", "NaT"])
        self.assertEqual(data["nanos"], ["2024-05-01T00:00:00.000000001", "NaT"])

        table = pa.ipc.open_stream(self.get(art_id).data).read_all()
        self.assertEqual(
            {field.name: str(field.type) for field in table.schema},
            {"day": "date32[day]", "naive": "timestamp[us]",
             "zoned": "timestamp[us, tz=UTC]", "nanos": "timestamp[ns]"},
        )

    def test_a_javascript_node_reads_the_strings_the_json_route_sends(self):
        """A JavaScript node's ``input_0`` is the table's rows, and these are
        their cells (``js_inputs.to_js_value``). ``json.dumps`` refused a date
        or a Timestamp cell, so the node failed before it ran."""
        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        rows = self.javascript_reads("return input_0;", art_id)
        body = self.get(art_id, arrow=False).get_json()

        self.assertEqual(
            {name: [row[name] for row in rows] for name in body["columns"]},
            body["data"],
        )


class DurationCellsTest(ArrowRouteTestCase):
    """A duration column on every read of a stored table: the next node's,
    the Arrow route's, the JSON route's and a JavaScript node's. DuckDB
    writes a duration as a parquet INTERVAL, which pyarrow reads as 12 bytes
    a cell, and the page showed those bytes as control characters.
    """

    def frame(self):
        pickup = pd.to_datetime(["2024-05-01 08:00:00", "2024-05-01 09:00:00", None])
        dropoff = pd.to_datetime(["2024-05-01 08:25:30", "2024-05-01 10:01:00", None])
        return pd.DataFrame({"trip": [1, 2, 3], "trip_time": dropoff - pickup})

    def test_the_next_node_reads_durations(self):
        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        loaded = parsers.load_from_duckdb(art_id)

        pd.testing.assert_frame_equal(loaded, self.frame())
        self.assertEqual(
            loaded["trip_time"].dt.total_seconds().tolist()[:2], [1530.0, 3660.0]
        )

    def test_the_arrow_route_serves_a_duration_column(self):
        import pyarrow as pa

        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        table = pa.ipc.open_stream(self.get(art_id).data).read_all()

        self.assertEqual(str(table.schema.field("trip_time").type), "duration[us]")
        pd.testing.assert_series_equal(
            table.to_pandas()["trip_time"], self.frame()["trip_time"]
        )

    def test_both_routes_send_the_same_cells_and_schema(self):
        """The canvas reads an int64 Arrow cell as a number (arrowEnvelope.ts),
        so the JSON route sends a duration as the same number of its unit."""
        import pyarrow as pa

        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        body = self.get(art_id, arrow=False).get_json()
        arrow = self.get(art_id)
        table = pa.ipc.open_stream(arrow.data).read_all()

        self.assertEqual(body["data"]["trip_time"], [1_530_000_000, 3_660_000_000, None])
        self.assertEqual(
            table.column("trip_time").cast(pa.int64()).to_pylist(),
            body["data"]["trip_time"],
        )
        self.assertEqual(body["schema"]["trip_time"], "timedelta64[us]")
        self.assertEqual(
            json.loads(arrow.headers["X-Curio-Schema"]), body["schema"]
        )

    def test_a_javascript_node_reads_the_numbers_the_json_route_sends(self):
        """A JavaScript node gets a duration as the same count of its unit
        (``js_inputs.to_js_value``), and a NaT as null. ``json.dumps`` refused
        a Timedelta cell, so the node failed before it ran."""
        art_id = parsers.save_to_duckdb(self.frame(), "node-1")

        rows = self.javascript_reads("return input_0;", art_id)
        body = self.get(art_id, arrow=False).get_json()

        self.assertEqual(
            [row["trip_time"] for row in rows], [1_530_000_000, 3_660_000_000, None]
        )
        self.assertEqual([row["trip_time"] for row in rows], body["data"]["trip_time"])
        self.assertEqual([row["trip"] for row in rows], [1, 2, 3])


class GeoTemporalCellsTest(ArrowRouteTestCase):
    """A GeoDataFrame's times, dates and durations, on the JSON route and in
    a JavaScript node. Both write it with ``to_json()``, which refuses a
    Timedelta: the JSON route answered 500. The JSON route turns times and
    dates into text first (``fix_json_strings``); a JavaScript node's
    ``to_json()`` refused those too, so the node failed before it ran.
    """

    def geo_frame(self, **columns):
        import geopandas as gpd
        from shapely.geometry import Point

        return gpd.GeoDataFrame(
            {"n": [1, 2, 3], **columns, "geometry": [Point(0, 0), Point(1, 1), Point(2, 2)]},
            crs="EPSG:4326",
        )

    def trip_times(self):
        pickup = pd.to_datetime(["2024-05-01 08:00:00", "2024-05-01 09:00:00", None])
        dropoff = pd.to_datetime(["2024-05-01 08:25:30", "2024-05-01 10:01:00", None])
        return dropoff - pickup

    def test_the_json_route_sends_a_duration_as_a_count_of_its_unit(self):
        """As it does for a plain table (``DurationCellsTest``)."""
        art_id = parsers.save_to_duckdb(self.geo_frame(trip_time=self.trip_times()), "node-1")

        response = self.get(art_id, arrow=False)

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_json()
        self.assertEqual(
            [feature["properties"]["trip_time"] for feature in body["data"]["features"]],
            [1_530_000_000, 3_660_000_000, None],
        )
        self.assertEqual(body["schema"]["trip_time"], "timedelta64[us]")

    def test_a_javascript_node_reads_the_properties_the_json_route_sends(self):
        """Times as ISO text, a missing one as "NaT", dates as ISO text and
        durations as counts of their unit. GeoParquet keeps a column's time
        zone."""
        import datetime

        art_id = parsers.save_to_duckdb(self.geo_frame(
            naive=pd.to_datetime(["2024-05-01 12:30:45.123456", None, "2024-05-02"], format="ISO8601"),
            zoned=pd.to_datetime(["2024-05-01 00:00:00", None, "2024-05-02"], format="ISO8601")
                    .tz_localize("America/Chicago"),
            day=[datetime.date(2024, 5, 1), None, datetime.date(2024, 5, 3)],
            trip_time=self.trip_times(),
        ), "node-1")

        properties = self.javascript_reads(
            "return input_0.features.map((feature) => feature.properties);",
            art_id, "geodataframe",
        )
        body = self.get(art_id, arrow=False).get_json()

        self.assertEqual(properties, [
            {"n": 1, "naive": "2024-05-01T12:30:45.123456", "zoned": "2024-05-01T00:00:00-05:00",
             "day": "2024-05-01", "trip_time": 1_530_000_000},
            {"n": 2, "naive": "NaT", "zoned": "NaT", "day": None, "trip_time": 3_660_000_000},
            {"n": 3, "naive": "2024-05-02T00:00:00", "zoned": "2024-05-02T00:00:00-05:00",
             "day": "2024-05-03", "trip_time": None},
        ])
        self.assertEqual(
            properties, [feature["properties"] for feature in body["data"]["features"]]
        )


class CategoryCellsTest(ArrowRouteTestCase):
    """A category column DuckDB cannot register: of dates, zoned timestamps,
    times, decimals, intervals (what ``pd.cut`` makes), periods or mixed
    values. A node whose table held one could not hand it on: the save
    failed with "Unable to cast Python instance of type <class
    'numpy.ndarray'>". It is stored as its plain values, as a category of
    text reads back as text. In a GeoDataFrame, which GeoParquet stores, a
    category of durations read back as float counts and one of zoned
    timestamps without its zone: each is stored as its plain values too.
    """

    def test_a_category_of_dates_or_of_zoned_times_is_stored_as_its_plain_values(self):
        """They read back as the plain columns do, the dates as dates and the
        times as the parquet holds them, in UTC, and the JSON route sends
        them as it sends the plain columns."""
        import datetime

        plain = pd.DataFrame({
            "trip": [1, 2, 3],
            "day": [datetime.date(2024, 5, 1), None, datetime.date(2024, 5, 3)],
            "pickup": pd.to_datetime(["2024-05-01 08:00", None, "2024-05-02 09:30"])
                        .tz_localize("America/Chicago"),
        })
        category = plain.astype({"day": "category", "pickup": "category"})

        art_id = parsers.save_to_duckdb(category, "node-1")
        plain_id = parsers.save_to_duckdb(plain, "node-1")

        loaded = parsers.load_from_duckdb(art_id)
        pd.testing.assert_frame_equal(loaded, parsers.load_from_duckdb(plain_id))
        self.assertEqual(
            loaded["day"].tolist(), [datetime.date(2024, 5, 1), None, datetime.date(2024, 5, 3)]
        )
        self.assertEqual(loaded["pickup"].iloc[0], pd.Timestamp("2024-05-01 13:00", tz="UTC"))
        self.assertTrue(pd.isna(loaded["pickup"].iloc[1]))
        sent = self.get(art_id, arrow=False).get_json()
        plain_sent = self.get(plain_id, arrow=False).get_json()
        self.assertEqual(sent["data"], plain_sent["data"])
        self.assertEqual(sent["schema"], plain_sent["schema"])

    def test_every_category_duckdb_cannot_register_is_stored_as_its_plain_values(self):
        """Times, decimals, mixed values, intervals and periods read back as
        their plain columns do."""
        import datetime
        import decimal

        cells = {
            "at": [datetime.time(8, 30), None, datetime.time(9)],
            "price": [decimal.Decimal("1.5"), None, decimal.Decimal("2.5")],
            "code": ["a", None, 3],
            "band": [pd.Interval(0.0, 2.0), None, pd.Interval(2.0, 3.0)],
            "month": [pd.Period("2024-05", "M"), None, pd.Period("2024-07", "M")],
        }
        plain = pd.DataFrame({
            "trip": [1, 2, 3],
            **{name: pd.Series(values, dtype=object) for name, values in cells.items()},
        })
        category = plain.astype({name: "category" for name in cells})

        loaded = parsers.load_from_duckdb(parsers.save_to_duckdb(category, "node-1"))

        pd.testing.assert_frame_equal(
            loaded, parsers.load_from_duckdb(parsers.save_to_duckdb(plain, "node-1"))
        )

    def test_a_geodataframes_category_of_durations_or_of_zoned_times_reads_back_as_its_plain_values(self):
        """Durations in their unit, and zoned timestamps with the zone
        GeoParquet keeps. They read back as float counts and as naive UTC."""
        import geopandas as gpd
        from geopandas.testing import assert_geodataframe_equal
        from shapely.geometry import Point

        plain = gpd.GeoDataFrame({
            "trip": [1, 2, 3],
            "span": pd.to_timedelta([1530, None, 3660], unit="s"),
            "pickup": pd.to_datetime(["2024-05-01 08:00", None, "2024-05-02 09:30"])
                        .tz_localize("America/Chicago"),
            "geometry": [Point(0, 0), Point(1, 1), Point(2, 2)],
        }, crs="EPSG:4326")
        category = plain.astype({"span": "category", "pickup": "category"})

        loaded = parsers.load_from_duckdb(parsers.save_to_duckdb(category, "node-1"))
        expected = parsers.load_from_duckdb(parsers.save_to_duckdb(plain, "node-1"))

        self.assertEqual(
            {name: str(loaded[name].dtype) for name in ("span", "pickup")},
            {name: str(expected[name].dtype) for name in ("span", "pickup")},
        )
        assert_geodataframe_equal(loaded, expected)

    def test_a_geodataframes_category_of_text_still_reads_back_as_a_category(self):
        """Every other category of a GeoDataFrame is stored as it was, and a
        category of text reads back as a category, with its values."""
        import geopandas as gpd
        from shapely.geometry import Point

        frame = gpd.GeoDataFrame({
            "zone": pd.Series(["a", None, "b"], dtype="category"),
            "geometry": [Point(0, 0), Point(1, 1), Point(2, 2)],
        }, crs="EPSG:4326")

        loaded = parsers.load_from_duckdb(parsers.save_to_duckdb(frame, "node-1"))

        self.assertEqual(str(loaded["zone"].dtype), "category")
        self.assertEqual(loaded["zone"].iloc[0], "a")
        self.assertTrue(pd.isna(loaded["zone"].iloc[1]))
        self.assertEqual(loaded["zone"].iloc[2], "b")


class IndexColumnsTest(ArrowRouteTestCase):
    """A table's index on every read of a stored table: the next node gets
    it as the index, and the page and a JavaScript node get its levels as
    the first columns, under one name on both routes. DuckDB's ``COPY``
    dropped the index, so ``groupby('borough')`` reached the next node and
    the page with no borough at all.
    """

    def trips(self):
        return pd.DataFrame({
            "borough": ["Bronx", "Queens", "Bronx", "Kings"],
            "mode": ["bike", "bus", "bus", "bike"],
            "n": [1, 2, 3, 4],
        })

    def tables(self):
        """``{label: (frame, columns the page shows, table the next node
        gets)}``. Row numbers, an index with no name whose labels are
        integers, as a selection leaves them, are no column, whatever their
        dtype, and the next node gets the rows numbered from 0. An index with
        a name is a column, a ``RangeIndex`` too. An index with no name of
        objects with no value is a column of text."""
        trips = self.trips()
        no_rows = trips.set_axis(pd.Index([1, "a", 3, "b"], dtype=object)).iloc[:0]
        all_missing = trips.set_axis(pd.Index([None] * 4, dtype=object))
        by_borough = trips.groupby("borough")[["n"]].sum()
        by_mode = trips.groupby(["borough", "mode"])[["n"]].sum()
        selection = trips.loc[[0, 1, 3]]
        named_range = trips.rename_axis("trip")
        named_as_a_column = trips.set_index("borough", drop=False)[["borough", "n"]]
        empty_name = trips.set_index("borough").rename_axis("")[["n"]]
        return {
            "a named index": (by_borough, ["borough", "n"], by_borough),
            "a MultiIndex": (by_mode, ["borough", "mode", "n"], by_mode),
            "the index of a selection": (
                selection, ["borough", "mode", "n"], selection.reset_index(drop=True),
            ),
            "row numbers in a category": (
                trips.set_axis(pd.CategoricalIndex([5, 7, 8, 9])), ["borough", "mode", "n"], trips,
            ),
            "row numbers as objects": (
                trips.set_axis(pd.Index([5, 7, 8, 9], dtype=object)), ["borough", "mode", "n"], trips,
            ),
            "row numbers in a category beside a category of text": (
                trips.set_axis(pd.CategoricalIndex([5, 7, 8, 9], categories=[5, 7, 8, 9, "other"])),
                ["borough", "mode", "n"], trips,
            ),
            "row numbers as sparse values": (
                trips.set_axis(pd.Index(pd.arrays.SparseArray([5, 7, 8, 9]))), ["borough", "mode", "n"], trips,
            ),
            "labels of objects in no row": (
                no_rows, ["index", "borough", "mode", "n"], no_rows.set_axis(pd.Index([], dtype="str")),
            ),
            "labels of objects all missing": (
                all_missing, ["index", "borough", "mode", "n"],
                all_missing.set_axis(pd.Index([None] * 4, dtype="str")),
            ),
            "a named RangeIndex": (named_range, ["trip", "borough", "mode", "n"], named_range),
            "an index named as a column": (
                named_as_a_column, ["level_0", "borough", "n"], named_as_a_column,
            ),
            "an index with an empty name": (empty_name, ["index", "n"], empty_name),
        }

    def test_the_next_node_reads_the_index(self):
        for label, (frame, _columns, next_node) in self.tables().items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(frame, "node-1")

                pd.testing.assert_frame_equal(parsers.load_from_duckdb(art_id), next_node)

    def test_both_routes_send_the_index_as_the_first_columns(self):
        """The same columns, cells and schema on both routes, and no name
        pyarrow makes up for a level (``__index_level_0__``)."""
        import pyarrow as pa

        for label, (frame, columns, _next_node) in self.tables().items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(frame, "node-1")

                body = self.get(art_id, arrow=False).get_json()
                arrow = self.get(art_id)
                table = pa.ipc.open_stream(arrow.data).read_all()

                self.assertEqual(body["columns"], columns)
                self.assertEqual(table.column_names, columns)
                self.assertEqual(table.to_pydict(), body["data"])
                self.assertEqual(json.loads(arrow.headers["X-Curio-Schema"]), body["schema"])
                self.assertEqual(sorted(body["schema"]), sorted(columns))

    def test_both_previews_send_the_index(self):
        """A preview (``maxRows``) reads the first rows of the file, and its
        index with them."""
        import pyarrow as pa

        frame = self.trips().groupby("borough")[["n"]].sum()
        art_id = parsers.save_to_duckdb(frame, "node-1")

        body = self.client.get("/get", query_string={"fileName": art_id, "maxRows": 2}).get_json()
        arrow = self.client.get(
            "/get", query_string={"fileName": art_id, "maxRows": 2},
            headers={"Accept": ARROW_IPC_MIME},
        )
        table = pa.ipc.open_stream(arrow.data).read_all()

        self.assertTrue(body["preview"])
        self.assertEqual(body["data"], {"borough": ["Bronx", "Kings"], "n": [4, 4]})
        self.assertEqual(table.to_pydict(), body["data"])

    def test_the_json_route_names_the_index_levels_on_a_read_and_a_preview(self):
        """The chips in the next node's header read the preview
        (``maxRows``), and mark the columns it names as index levels: the
        next node holds them as its index, so ``input_0['borough']`` raises
        ``KeyError`` there. Row numbers are no level."""
        frame = self.trips().groupby(["borough", "mode"])[["n"]].sum()
        art_id = parsers.save_to_duckdb(frame, "node-1")
        rows_id = parsers.save_to_duckdb(self.trips(), "node-1")

        whole = self.get(art_id, arrow=False).get_json()
        preview = self.client.get("/get", query_string={"fileName": art_id, "maxRows": 2}).get_json()
        rows = self.client.get("/get", query_string={"fileName": rows_id, "maxRows": 2}).get_json()

        self.assertEqual(whole["columns"], ["borough", "mode", "n"])
        self.assertEqual(whole["indexColumns"], ["borough", "mode"])
        self.assertTrue(preview["preview"])
        self.assertEqual(preview["indexColumns"], ["borough", "mode"])
        self.assertEqual(rows["indexColumns"], [])

    def level_cases(self):
        """``{label: (frame, levels, resettable)}``: each table of
        :meth:`tables`, a level whose name clashes with a column's or with
        another level's, levels named by numbers, and an index of numbers
        and text with no name, with the index levels both routes name
        (``levels``) and those of them that the next node's
        ``reset_index()`` turns into a column of exactly that name
        (``resettable``): none when it raises."""
        trips = self.trips()
        tables = self.tables()
        two_ks = trips.set_index(["borough", "mode"])
        two_ks.index = two_ks.index.set_names(["k", "k"])
        cases = {label: (frame, [], []) for label, (frame, _columns, _next) in tables.items()}
        cases.update({
            "a named index": (tables["a named index"][0], ["borough"], ["borough"]),
            "a MultiIndex": (tables["a MultiIndex"][0], ["borough", "mode"], ["borough", "mode"]),
            "labels of objects in no row": (tables["labels of objects in no row"][0], ["index"], ["index"]),
            "labels of objects all missing": (tables["labels of objects all missing"][0], ["index"], ["index"]),
            "a named RangeIndex": (tables["a named RangeIndex"][0], ["trip"], ["trip"]),
            # reset_index() raises: a column borough is there.
            "an index named as a column": (tables["an index named as a column"][0], ["level_0"], []),
            # reset_index() makes a column called "", not "index".
            "an index with an empty name": (tables["an index with an empty name"][0], ["index"], []),
            "a level kept beside its column": (trips.set_index("borough", drop=False), ["level_0"], []),
            "a level beside a column of another value": (
                trips.set_index("borough").assign(borough=[9, 8, 7, 6]), ["level_0"], [],
            ),
            # reset_index() makes a column Borough, beside borough.
            "Borough beside borough": (trips.set_index(trips.borough.rename("Borough")), ["level_0"], []),
            "text beside a column index": (
                trips.assign(index=[1, 2, 3, 4]).set_axis(pd.Index(list("abcd"))), ["level_0"], ["level_0"],
            ),
            # reset_index() raises: a column level_0 is there.
            "text beside columns index and level_0": (
                trips.assign(index=1, level_0=2).set_axis(pd.Index(list("abcd"))), ["level_0_1"], [],
            ),
            # reset_index() makes a column called __index_level_0__.
            "a level named as pyarrow names one": (
                trips.set_index(trips.borough.rename("__index_level_0__")), ["index"], [],
            ),
            # reset_index() makes a column labelled 2023, a number.
            "a level named by a number": (trips.set_index(trips.borough.rename(2023)), ["2023"], []),
            # reset_index() raises: the second level is named n, a column.
            "a level beside one named as a column": (
                trips.set_index(["borough", trips["mode"].rename("n")]), ["borough", "level_1"], [],
            ),
            # reset_index() raises: the two levels are both called k.
            "two levels of one name": (two_ks, ["k", "level_1"], []),
            # reset_index() makes columns labelled 0 and 1, numbers.
            "a MultiIndex named by numbers": (
                trips.set_index(["borough", "mode"]).rename_axis([0, 1]), ["0", "1"], [],
            ),
            "a MultiIndex with no names": (
                trips.set_index(["borough", "mode"]).rename_axis([None, None]),
                ["level_0", "level_1"], ["level_0", "level_1"],
            ),
            "numbers then text, with no name": (
                pd.DataFrame({"v": [1, 2, 3]}, index=pd.Index([1, 2, "a"], dtype=object)), ["index"], ["index"],
            ),
            "text then numbers, with no name": (
                pd.DataFrame({"v": [1, 2, 3]}, index=pd.Index(["a", 1, 2], dtype=object)), ["index"], ["index"],
            ),
        })
        return cases

    def test_both_routes_name_the_levels_the_file_stores_at_every_read(self):
        """The index levels, and those that ``reset_index()`` makes columns
        of, are what the stored file's ``pandas`` key names, on a read and
        on a read of the first rows alike, and on both routes: the JSON
        envelope's ``indexColumns`` and ``resettableIndexColumns``, the
        Arrow route's ``X-Curio-Index-Columns`` and
        ``X-Curio-Resettable-Index-Columns``. Each level is a column the
        route sends, and the next node's ``reset_index()`` makes a column of
        exactly that name of each level named so, and of no other."""
        import pyarrow as pa

        for label, (frame, levels, resettable) in self.level_cases().items():
            art_id = parsers.save_to_duckdb(frame, "node-1")
            for rows in (None, 0, 1, 2):
                with self.subTest(label, maxRows=rows):
                    query = {"fileName": art_id} if rows is None else {"fileName": art_id, "maxRows": rows}
                    body = self.client.get("/get", query_string=query).get_json()
                    arrow = self.client.get("/get", query_string=query, headers={"Accept": ARROW_IPC_MIME})

                    self.assertEqual(body["indexColumns"], levels)
                    self.assertEqual(body["resettableIndexColumns"], resettable)
                    self.assertEqual(body["columns"][:len(levels)], levels)
                    self.assertEqual(json.loads(arrow.headers["X-Curio-Index-Columns"]), levels)
                    self.assertEqual(json.loads(arrow.headers["X-Curio-Resettable-Index-Columns"]), resettable)
                    self.assertEqual(pa.ipc.open_stream(arrow.data).read_all().column_names[:len(levels)], levels)
            with self.subTest(label, reset_index=True):
                try:
                    reset = list(parsers.load_from_duckdb(art_id).reset_index().columns)[:len(levels)]
                except ValueError:
                    reset = []
                self.assertEqual([name for name in levels if name in reset], resettable)

    def test_a_level_whose_first_labels_are_numbers_shows_on_a_read_of_its_first_rows(self):
        """An index with no name of a number and a text, ``[1, 2, 'a']``, is
        a level: its labels are not all numbers, so they are no row numbers.
        A read of its first rows held only numbers, and the JSON route took
        them for row numbers: it sent no ``index`` column and named no level,
        where a whole read and the Arrow route send both."""
        frame = pd.DataFrame({"v": [1, 2, 3]}, index=pd.Index([1, 2, "a"], dtype=object))
        art_id = parsers.save_to_duckdb(frame, "node-1")

        for rows in (1, 2):
            body = self.client.get("/get", query_string={"fileName": art_id, "maxRows": rows}).get_json()

            self.assertEqual(body["columns"], ["index", "v"], rows)
            self.assertEqual(body["data"]["index"], [1, 2][:rows])
            self.assertEqual(body["indexColumns"], ["index"], rows)

    def test_a_level_named_by_a_numpy_float_reaches_the_next_node_and_the_page_decoded(self):
        """The writer keeps a level of ``[1, 'a', 2]`` as JSON text, and one
        named ``np.float32(0.1)`` in a column ``0.1``, by which the decode
        record lists it. Its name reads back as ``0.10000000149011612``, and
        the read found the level by that name, so the next node and the JSON
        route got ``'1'``, ``'"a"'`` and ``'2'``. The read finds the level
        by its column."""
        import numpy as np

        frame = pd.DataFrame({"v": [1, 2, 3]}, index=pd.Index([1, "a", 2], dtype=object, name=np.float32(0.1)))
        art_id = parsers.save_to_duckdb(frame, "node-1")

        self.assertEqual(list(parsers.load_from_duckdb(art_id).index), [1, "a", 2])
        for rows in (None, 2):
            query = {"fileName": art_id} if rows is None else {"fileName": art_id, "maxRows": rows}
            body = self.client.get("/get", query_string=query).get_json()

            self.assertEqual(body["indexColumns"], ["0.1"], rows)
            self.assertEqual(body["data"]["0.1"], [1, "a", 2][:rows], rows)

    def test_a_read_of_the_first_rows_keeps_a_level_as_text_for_a_dict_past_them(self):
        """A dict is no index label, so a whole read keeps a level of ``[1, 2,
        {'k': 1}]`` as its JSON text, all of it, as the next node does. A read
        of its first rows on the JSON route (``maxRows``) decided by the rows
        it read, and sent ``1`` and ``2``. It decides by the level's whole
        column in the file, as the whole read does."""
        frame = pd.DataFrame({"n": [1, 2, 3]}, index=pd.Index([1, 2, {"k": 1}], dtype=object, name="tag"))
        art_id = parsers.save_to_duckdb(frame, "node-1")

        whole = self.client.get("/get", query_string={"fileName": art_id}).get_json()
        self.assertEqual(whole["data"]["tag"], ["1", "2", '{"k": 1}'])
        self.assertEqual(list(parsers.load_from_duckdb(art_id).index), ["1", "2", '{"k": 1}'])
        for rows in (1, 2):
            body = self.client.get("/get", query_string={"fileName": art_id, "maxRows": rows}).get_json()

            self.assertEqual(body["indexColumns"], ["tag"], rows)
            self.assertEqual(body["data"]["tag"], ["1", "2"][:rows], rows)

    def test_every_header_the_arrow_route_sends_is_listed(self):
        """Each ``X-Curio-`` header of a table's stream is in
        ``ARROW_RESPONSE_HEADERS``, which the backend's CORS list covers."""
        frame = self.trips().groupby(["borough", "mode"])[["n"]].sum()
        art_id = parsers.save_to_duckdb(frame, "node-1")

        for query in ({"fileName": art_id}, {"fileName": art_id, "maxRows": 1}):
            response = self.client.get("/get", query_string=query, headers={"Accept": ARROW_IPC_MIME})
            sent = [name for name in response.headers.keys() if name.lower().startswith("x-curio-")]

            self.assertIn("X-Curio-Index-Columns", sent)
            self.assertEqual(
                [name for name in sent if name.lower() not in {h.lower() for h in ARROW_RESPONSE_HEADERS}], [],
            )

    def test_a_datetime_or_duration_index_has_one_schema_on_both_routes(self):
        trips = self.trips().assign(
            when=pd.to_datetime(["2024-01-05", "2024-01-06", "2024-02-07", "2024-03-01"]),
            trip_time=pd.to_timedelta([60, 120, 30, 90], unit="s"),
        )
        frames = {
            "by month": (trips.set_index("when")[["n"]].resample("MS").sum(), "datetime64[us]"),
            "by trip time": (trips.set_index("trip_time")[["n"]], "timedelta64[us]"),
        }
        for label, (frame, dtype) in frames.items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(frame, "node-1")

                body = self.get(art_id, arrow=False).get_json()
                arrow = self.get(art_id)

                self.assertEqual(body["columns"], [frame.index.name, "n"])
                self.assertEqual(body["schema"][frame.index.name], dtype)
                self.assertEqual(json.loads(arrow.headers["X-Curio-Schema"]), body["schema"])

    def schema(self, art_id, *, arrow):
        """The schema that a route sends for the stored table *art_id*."""
        if arrow:
            return json.loads(self.get(art_id).headers["X-Curio-Schema"])
        return self.get(art_id, arrow=False).get_json()["schema"]

    def test_an_index_level_has_the_schema_of_a_column_of_its_values(self):
        """Each route gives an index level the dtype that it gives a column
        of the same values. The level reads back as such a column does, and
        the Arrow route sends each integer as the file holds it."""
        import decimal

        import pyarrow as pa

        big = 2**53 + 1
        cases = {
            "nullable integers": pd.array([big, None], dtype="Int64"),
            "nullable booleans": pd.array([True, None], dtype="boolean"),
            "zoned times": pd.DatetimeIndex(["2024-01-01", "2024-01-02"], tz="UTC"),
            "decimals": [decimal.Decimal("1.5"), decimal.Decimal("2.0")],
            "bytes": [b"a", b"b"],
        }
        for label, values in cases.items():
            with self.subTest(label):
                as_index = parsers.save_to_duckdb(
                    pd.DataFrame({"n": [1, 2]}, index=pd.Index(values, name="k")), "node-1",
                )
                as_column = parsers.save_to_duckdb(pd.DataFrame({"k": values, "n": [1, 2]}), "node-1")

                for arrow in (False, True):
                    self.assertEqual(
                        self.schema(as_index, arrow=arrow), self.schema(as_column, arrow=arrow), f"arrow={arrow}",
                    )
                pd.testing.assert_series_equal(
                    parsers.load_from_duckdb(as_index).index.to_series(index=[0, 1]),
                    parsers.load_from_duckdb(as_column)["k"],
                )
        art_id = parsers.save_to_duckdb(
            pd.DataFrame({"n": [1, 2]}, index=pd.Index([big, None], dtype="Int64", name="k")), "node-1",
        )
        table = pa.ipc.open_stream(self.get(art_id).data).read_all()
        self.assertEqual(table.column("k").to_pylist(), [big, None])

    def test_labels_with_the_same_text_reach_the_next_node_and_the_page_apart(self):
        """The labels ``1`` and ``"1"`` are JSON text in the file, as a column
        of such objects is. The next node and the JSON route get them as they
        are, and the Arrow route names the column as encoded, so that the
        page decodes it."""
        import pyarrow as pa

        frame = pd.DataFrame({"n": [1, 2]}, index=pd.Index([1, "1"], dtype=object, name="m"))
        art_id = parsers.save_to_duckdb(frame, "node-1")

        pd.testing.assert_index_equal(parsers.load_from_duckdb(art_id).index, frame.index)
        self.assertEqual(self.get(art_id, arrow=False).get_json()["data"]["m"], [1, "1"])
        arrow = self.get(art_id)
        self.assertIn("m", json.loads(arrow.headers["X-Curio-Encoded-Object-Columns"]))
        table = pa.ipc.open_stream(arrow.data).read_all()
        self.assertEqual([json.loads(cell) for cell in table.column("m").to_pylist()], [1, "1"])

    def test_an_index_leaves_the_names_of_the_columns_as_they_are(self):
        """The columns ``x`` and ``X`` reach the next node as ``x`` and
        ``X``, and the page shows them as ``x`` and ``X_1`` (DuckDB reads
        names with no case). An index named ``X_1`` takes another name on
        the page."""
        frame = pd.DataFrame({"x": [1, 2], "X": [3, 4]}, index=pd.Index(["a", "b"], name="X_1"))
        art_id = parsers.save_to_duckdb(frame, "node-1")

        loaded = parsers.load_from_duckdb(art_id)

        self.assertEqual(list(loaded.columns), ["x", "X"])
        self.assertEqual(loaded.index.name, "X_1")
        self.assertEqual(self.get(art_id, arrow=False).get_json()["columns"], ["level_0", "x", "X_1"])

    def test_a_javascript_node_reads_bytes_and_decimals(self):
        """Bytes and decimals, as labels or as cells, go to a JavaScript node
        as the JSON route sends them: as text. ``json.dumps`` refuses both,
        so such a table stopped the node before Node started."""
        import decimal

        cases = {
            "bytes": ([b"a", b"b"], ["a", "b"]),
            "decimals": ([decimal.Decimal("1.5"), decimal.Decimal("2.0")], ["1.5", "2.0"]),
        }
        for label, (values, sent) in cases.items():
            for frame in (
                pd.DataFrame({"n": [1, 2]}, index=pd.Index(values, name="k")),
                pd.DataFrame({"k": values, "n": [1, 2]}),
            ):
                with self.subTest(label, index=frame.index.name):
                    art_id = parsers.save_to_duckdb(frame, "node-1")

                    rows = self.javascript_reads("return input_0;", art_id)

                    self.assertEqual([row["k"] for row in rows], sent)

    def test_a_javascript_node_reads_the_index_as_columns(self):
        frame = self.trips().groupby("borough")[["n"]].sum()
        art_id = parsers.save_to_duckdb(frame, "node-1")

        rows = self.javascript_reads("return input_0;", art_id)

        self.assertEqual(rows, [
            {"borough": "Bronx", "n": 4}, {"borough": "Kings", "n": 4}, {"borough": "Queens", "n": 2},
        ])


class NoColumnsTest(ArrowRouteTestCase):
    """A table with no columns whose index is row numbers, on every read of
    it. ``pd.DataFrame()``, ``pd.DataFrame(index=range(3))``, ``df[[]]`` and a
    filter's ``df[[]]`` failed to store: DuckDB stores no table with no
    columns ("Need a DataFrame with at least one column"). Its file holds its
    row numbers as its one column, which no reader shows.
    """

    def tables(self):
        """``{label: (table, rows)}``."""
        trips = pd.DataFrame({"n": [1, 2, 3]})
        return {
            "no rows": (pd.DataFrame(), 0),
            "rows with no columns": (pd.DataFrame(index=range(3)), 3),
            "a table's columns left out": (trips[[]], 3),
            "a filter's rows with the columns left out": (trips[trips.n > 1][[]], 2),
        }

    def test_the_next_node_gets_its_rows_with_no_columns_numbered_from_0(self):
        for label, (frame, rows) in self.tables().items():
            art_id = parsers.save_to_duckdb(frame, "node-1")

            loaded = parsers.load_from_duckdb(art_id)

            self.assertEqual(loaded.shape, (rows, 0), label)
            pd.testing.assert_index_equal(loaded.index, pd.RangeIndex(rows), exact=True, obj=label)

    def test_the_json_route_sends_no_columns_and_counts_its_rows(self):
        """A read and a preview (``maxRows``) send no column, and the
        preview counts the table's rows."""
        art_id = parsers.save_to_duckdb(pd.DataFrame(index=range(3)), "node-1")

        whole = self.get(art_id, arrow=False).get_json()
        preview = self.client.get("/get", query_string={"fileName": art_id, "maxRows": 2}).get_json()

        self.assertEqual(whole["dataType"], "dataframe")
        self.assertEqual(whole["data"], {})
        self.assertEqual(whole["columns"], [])
        self.assertEqual(whole["schema"], {})
        self.assertEqual(whole["indexColumns"], [])
        self.assertEqual(preview["columns"], [])
        self.assertTrue(preview["preview"])
        self.assertEqual(preview["previewRows"], 2)
        self.assertEqual(preview["totalRows"], 3)

    def test_the_arrow_route_refuses_it_and_the_page_reads_json(self):
        """The Arrow stream would carry the row numbers alone, and the page
        takes a stream with no columns for a broken one: 415, after which
        the page reads the JSON route (``services/api.ts``)."""
        art_id = parsers.save_to_duckdb(pd.DataFrame(index=range(3)), "node-1")

        response = self.get(art_id)

        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.get_json()["error"], "not_acceptable")

    def test_a_read_of_no_rows_counts_them(self):
        """A read of no rows (``maxRows=0``) sends no column and counts the
        table's rows; the Arrow route refuses it as a whole read."""
        art_id = parsers.save_to_duckdb(pd.DataFrame(index=range(3)), "node-1")
        query = {"fileName": art_id, "maxRows": 0}

        body = self.client.get("/get", query_string=query).get_json()
        arrow = self.client.get("/get", query_string=query, headers={"Accept": ARROW_IPC_MIME})

        self.assertEqual(body["columns"], [])
        self.assertEqual(body["previewRows"], 0)
        self.assertEqual(body["totalRows"], 3)
        self.assertEqual(arrow.status_code, 415)

    def test_a_javascript_node_gets_one_empty_record_per_row(self):
        """A JavaScript node reads a table as its records, one per row. A
        table with no columns gave it none (``to_dict(orient='records')``),
        so ``input_0.length`` said 0 for 3 rows. It gets an empty record for
        each row, as the agents' sample of its first rows does
        (``tabular_preview.first_parquet_rows``)."""
        from utk_curio.sandbox.util.js_inputs import to_js_value as _to_js_value

        for label, (frame, rows) in self.tables().items():
            art_id = parsers.save_to_duckdb(frame, "node-1")

            self.assertEqual(_to_js_value(parsers.load_artifact(art_id)), [{} for _ in range(rows)], label)
        art_id = parsers.save_to_duckdb(pd.DataFrame(index=range(3)), "node-1")
        self.assertEqual(self.javascript_reads("return input_0.length;", art_id), 3)

    def test_a_table_with_an_index_and_no_columns_sends_its_index_as_before(self):
        """An index with a name is a column on both routes, with no other
        column beside it."""
        import pyarrow as pa

        frame = pd.DataFrame(index=pd.Index(["a", "b"], name="k"))
        art_id = parsers.save_to_duckdb(frame, "node-1")

        body = self.get(art_id, arrow=False).get_json()
        table = pa.ipc.open_stream(self.get(art_id).data).read_all()
        loaded = parsers.load_from_duckdb(art_id)

        self.assertEqual(body["columns"], ["k"])
        self.assertEqual(table.column_names, ["k"])
        self.assertEqual(loaded.shape, (2, 0))
        pd.testing.assert_index_equal(loaded.index, frame.index)

    def test_a_column_named_as_pyarrow_names_a_level_goes_on_both_routes(self):
        """A table whose column is labelled ``__index_level_0__`` is no table
        with no columns: both routes send its column."""
        import pyarrow as pa

        art_id = parsers.save_to_duckdb(pd.DataFrame({"__index_level_0__": [7, 8]}), "node-1")

        body = self.get(art_id, arrow=False).get_json()
        response = self.get(art_id)

        self.assertEqual(body["data"], {"__index_level_0__": [7, 8]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(pa.ipc.open_stream(response.data).read_all().to_pydict(), body["data"])


class ColumnLabelsTest(ArrowRouteTestCase):
    """Each column of a stored table on every read: the next node gets it
    under its own label with its own cells, and the page and a JavaScript
    node get it under one name on both routes. DuckDB named each column by
    the text of its label and added ``_1`` to a name that a column before it
    held with no case, and the decode record named neither, so the label
    ``0`` and ``status`` beside ``Status`` reached the next node renamed,
    their objects as JSON text. Two columns of one label did not store.
    """

    def tables(self):
        """``{label: table}``: a node's table (``frame``), the table that the
        next node gets (``next_node``), the names of the columns that both
        routes send (``columns``), the cells that both send under them
        (``cells``), and the columns of objects that the Arrow route's
        header names (``encoded``), whose cells it sends as JSON text."""
        trips = pd.DataFrame({
            "borough": ["Bronx", "Queens", "Bronx"], "mode": ["bike", "bus", "bus"], "n": [1, 2, 3],
        })
        tables = {
            "a number beside text": {
                "frame": pd.DataFrame({0: [{"kind": "A"}, {"kind": "B"}], "t": ["a", "b"]}),
                "columns": ["0", "t"],
                "cells": {"0": [{"kind": "A"}, {"kind": "B"}], "t": ["a", "b"]},
                "encoded": ["0"],
            },
            "labels that differ in case alone": {
                "frame": pd.DataFrame([[{"k": 1}, {"k": 2}], [{"k": 3}, {"k": 4}]], columns=["Status", "status"]),
                "columns": ["Status", "status_1"],
                "cells": {"Status": [{"k": 1}, {"k": 3}], "status_1": [{"k": 2}, {"k": 4}]},
                "encoded": ["Status", "status_1"],
            },
            "labels that differ in a case outside ASCII": {
                "frame": pd.DataFrame([[{"k": 1}, {"k": 2}], [{"k": 3}, {"k": 4}]], columns=["Straße", "Strasse"]),
                "columns": ["Straße", "Strasse"],
                "cells": {"Straße": [{"k": 1}, {"k": 3}], "Strasse": [{"k": 2}, {"k": 4}]},
                "encoded": ["Straße", "Strasse"],
            },
            "two columns of one label": {
                "frame": pd.DataFrame([[{"k": 1}, 2], [{"k": 3}, 4]], columns=["a", "a"]),
                "columns": ["a", "a_1"],
                "cells": {"a": [{"k": 1}, {"k": 3}], "a_1": [2, 4]},
                "encoded": ["a"],
            },
            "labels that read back as one label": {
                "frame": pd.DataFrame([["123", {"k": 2}], ["4", {"k": 5}]], columns=pd.Index([1, 1.0], dtype=object)),
                "next_node": pd.DataFrame([["123", {"k": 2}], ["4", {"k": 5}]], columns=["1", "1.0"]),
                "columns": ["1", "1.0"],
                "cells": {"1": ["123", "4"], "1.0": [{"k": 2}, {"k": 5}]},
                "encoded": ["1.0"],
            },
            "a pivot table": {
                "frame": trips.pivot_table(index="borough", columns="mode", values=["n"], aggfunc="sum"),
                "columns": ["borough", "('n', 'bike')", "('n', 'bus')"],
                "cells": {"borough": ["Bronx", "Queens"], "('n', 'bike')": [1.0, None], "('n', 'bus')": [3.0, 2.0]},
                "encoded": None,
            },
            "a tuple label with a missing part": {
                "frame": pd.DataFrame(
                    [[1.0, 2.0], [3.0, 4.0]], columns=pd.MultiIndex.from_tuples([("x", 1), ("y", None)]),
                ),
                "columns": ["('x', 1.0)", "('y', nan)"],
                "cells": {"('x', 1.0)": [1.0, 3.0], "('y', nan)": [2.0, 4.0]},
                "encoded": None,
            },
            "a comma in a label": {
                "frame": pd.DataFrame({"Income, median": [{"k": 1}, {"k": 2}], "t": ["a", "b"]}),
                "columns": ["Income, median", "t"],
                "cells": {"Income, median": [{"k": 1}, {"k": 2}], "t": ["a", "b"]},
                "encoded": ["Income, median"],
            },
        }
        return tables

    def arrow_cells(self, response, encoded):
        """The cells of an Arrow route's *response*, each cell of a column in
        *encoded* decoded from its JSON text, as the page decodes it."""
        import pyarrow as pa

        table = pa.ipc.open_stream(response.data).read_all()
        return {
            name: [json.loads(cell) if name in (encoded or []) else cell for cell in values]
            for name, values in table.to_pydict().items()
        }

    def test_the_next_node_reads_each_label_and_its_cells(self):
        for label, table in self.tables().items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(table["frame"], "node-1")

                loaded = parsers.load_from_duckdb(art_id)

                if "next_node" in table:
                    pd.testing.assert_frame_equal(loaded, table["next_node"])
                elif label == "a tuple label with a missing part":
                    # NaN is not equal to NaN, so the labels compare as text.
                    self.assertEqual([str(column) for column in loaded.columns], table["columns"])
                    self.assertEqual(loaded.values.tolist(), table["frame"].values.tolist())
                else:
                    pd.testing.assert_frame_equal(loaded, table["frame"])

    def test_the_arrow_route_names_the_columns_of_objects_as_a_json_list(self):
        """A name can hold a comma (``Income, median``), so the header is a
        JSON list of the names of the columns in the file."""
        for label, table in self.tables().items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(table["frame"], "node-1")

                header = self.get(art_id).headers.get("X-Curio-Encoded-Object-Columns")

                if table["encoded"] is None:
                    self.assertIsNone(header)
                else:
                    self.assertEqual(json.loads(header), table["encoded"])

    def test_both_routes_send_each_column_and_its_cells(self):
        for label, table in self.tables().items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(table["frame"], "node-1")

                body = self.get(art_id, arrow=False).get_json()
                arrow = self.get(art_id)

                self.assertEqual(body["columns"], table["columns"])
                self.assertEqual(body["data"], table["cells"])
                self.assertEqual(self.arrow_cells(arrow, table["encoded"]), table["cells"])
                self.assertEqual(sorted(json.loads(arrow.headers["X-Curio-Schema"])), sorted(table["columns"]))
                self.assertEqual(sorted(body["schema"]), sorted(table["columns"]))

    def test_both_previews_send_each_column_and_its_cells(self):
        for label, table in self.tables().items():
            with self.subTest(label):
                art_id = parsers.save_to_duckdb(table["frame"], "node-1")
                query = {"fileName": art_id, "maxRows": 1}
                first_row = {name: cells[:1] for name, cells in table["cells"].items()}

                body = self.client.get("/get", query_string=query).get_json()
                arrow = self.client.get("/get", query_string=query, headers={"Accept": ARROW_IPC_MIME})

                self.assertTrue(body["preview"])
                self.assertEqual(body["columns"], table["columns"])
                self.assertEqual(body["data"], first_row)
                self.assertEqual(self.arrow_cells(arrow, table["encoded"]), first_row)

    def months_and_bins(self):
        return pd.DataFrame({
            "month": pd.PeriodIndex(["2024-01", None], freq="M"),
            "bin": pd.arrays.IntervalArray.from_breaks([0, 2, 5]),
            "n": [1, 2],
        })

    def test_the_next_node_reads_periods_and_intervals(self):
        """DuckDB refuses both types: a table of either did not store."""
        frame = self.months_and_bins()

        art_id = parsers.save_to_duckdb(frame, "node-1")

        pd.testing.assert_frame_equal(parsers.load_from_duckdb(art_id), frame)

    def test_both_routes_send_a_period_or_an_interval_as_its_text(self):
        """Arrow JS reads the values that pyarrow stores, the number of a
        period and the two ends of an interval, so the Arrow route sends the
        text of each value, as the JSON route does."""
        import pyarrow as pa

        art_id = parsers.save_to_duckdb(self.months_and_bins(), "node-1")

        body = self.get(art_id, arrow=False).get_json()
        arrow = self.get(art_id)
        table = pa.ipc.open_stream(arrow.data).read_all()

        cells = {"month": ["2024-01", None], "bin": ["(0, 2]", "(2, 5]"], "n": [1, 2]}
        schema = {"month": "period[M]", "bin": "interval[int64, right]", "n": "int64"}
        self.assertEqual(body["data"], cells)
        self.assertEqual(table.to_pydict(), cells)
        self.assertEqual(body["schema"], schema)
        self.assertEqual(json.loads(arrow.headers["X-Curio-Schema"]), schema)

    def test_a_fresh_sandbox_sends_a_period_or_an_interval_as_its_text(self):
        """pyarrow reads a period or an interval in its type only when pandas
        registered the type in the process, and a sandbox that read the file
        with pyarrow alone had not: the Arrow route and the JSON preview sent
        January 2024 as ``648`` and ``(0, 2]`` as ``{"left": 0, "right":
        2}``. A new process reads the file that this process wrote."""
        import subprocess
        import sys

        art_id = parsers.save_to_duckdb(self.months_and_bins(), "node-1")
        release_connection()
        reader = (
            "import json, sys\n"
            "import pyarrow as pa\n"
            "from utk_curio.sandbox.app import app\n"
            "from utk_curio.sandbox.app.api import ARROW_IPC_MIME\n"
            "client = app.test_client()\n"
            "art_id = sys.argv[1]\n"
            "arrow = client.get('/get', query_string={'fileName': art_id}, headers={'Accept': ARROW_IPC_MIME})\n"
            "preview = client.get('/get', query_string={'fileName': art_id, 'maxRows': 1}).get_json()\n"
            "print(json.dumps({\n"
            "    'arrow': pa.ipc.open_stream(arrow.data).read_all().to_pydict(),\n"
            "    'arrow_schema': json.loads(arrow.headers['X-Curio-Schema']),\n"
            "    'preview': preview['data'], 'preview_schema': preview['schema'],\n"
            "}))\n"
        )
        root = Path(__file__).resolve().parents[3]
        environment = {**os.environ, "PYTHONPATH": str(root)}

        run = subprocess.run(
            [sys.executable, "-c", reader, art_id], capture_output=True, text=True,
            cwd=root, env=environment, timeout=120,
        )

        self.assertEqual(run.returncode, 0, run.stderr)
        read = json.loads(run.stdout.strip().splitlines()[-1])
        schema = {"month": "period[M]", "bin": "interval[int64, right]", "n": "int64"}
        self.assertEqual(read["arrow"], {"month": ["2024-01", None], "bin": ["(0, 2]", "(2, 5]"], "n": [1, 2]})
        self.assertEqual(read["arrow_schema"], schema)
        self.assertEqual(read["preview"], {"month": ["2024-01"], "bin": ["(0, 2]"], "n": [1]})
        self.assertEqual(read["preview_schema"], schema)

    def test_both_geo_routes_send_a_period_or_an_interval_as_its_text(self):
        """The GeoJSON route failed with ``Object of type Period is not JSON
        serializable``, and the Arrow route sent the number of each period
        and the two ends of each interval."""
        import geopandas as gpd
        import pyarrow as pa
        from shapely.geometry import Point

        frame = gpd.GeoDataFrame(self.months_and_bins(), geometry=[Point(0, 0), Point(1, 1)], crs=4326)
        art_id = parsers.save_to_duckdb(frame, "node-1")

        body = self.get(art_id, arrow=False)
        arrow = self.get(art_id, geometry=True)

        self.assertEqual(body.status_code, 200, body.get_data(as_text=True)[:300])
        self.assertEqual(
            [feature["properties"] for feature in body.get_json()["data"]["features"]],
            [{"month": "2024-01", "bin": "(0, 2]", "n": 1}, {"month": None, "bin": "(2, 5]", "n": 2}],
        )
        table = pa.ipc.open_stream(arrow.data).read_all()
        self.assertEqual(table.column("month").to_pylist(), ["2024-01", None])
        self.assertEqual(table.column("bin").to_pylist(), ["(0, 2]", "(2, 5]"])

    def test_a_javascript_node_reads_each_column_as_the_page_names_it(self):
        frame = pd.DataFrame({0: [{"kind": "A"}, {"kind": "B"}], "Status": ["a", "b"], "status": ["c", "d"]})
        frame = frame.join(self.months_and_bins())
        art_id = parsers.save_to_duckdb(frame, "node-1")

        rows = self.javascript_reads("return input_0;", art_id)

        self.assertEqual(rows, [
            {"0": {"kind": "A"}, "Status": "a", "status_1": "c", "month": "2024-01", "bin": "(0, 2]", "n": 1},
            {"0": {"kind": "B"}, "Status": "b", "status_1": "d", "month": None, "bin": "(2, 5]", "n": 2},
        ])

    def test_a_javascript_node_reads_a_missing_period_or_interval_as_null(self):
        """A missing interval is a float NaN, which ``json.dumps`` writes as
        ``NaN``: the node got ``NaN``, and a node that returned it gave
        ``null``. So the node itself says what it read."""
        frame = pd.DataFrame({
            "month": pd.PeriodIndex(["2024-01", None], freq="M"),
            "bin": pd.arrays.IntervalArray.from_tuples([(0, 2), None]),
        })
        art_id = parsers.save_to_duckdb(frame, "node-1")

        rows = self.javascript_reads(
            "return input_0.map(row => ({month: row.month === null, bin: row.bin === null, text: row.bin}));",
            art_id,
        )

        self.assertEqual(rows, [
            {"month": False, "bin": False, "text": "(0.0, 2.0]"},
            {"month": True, "bin": True, "text": None},
        ])


class JavaScriptInputTest(ArrowRouteTestCase):
    """What a JavaScript node gets of a table with no time, date or duration
    column is what it got before, to the byte: the inputs line of its script
    (``worker.run_js_script``). Its NaN stays a bare ``NaN``, and its
    JSON-looking text stays text, where the JSON route sends null and an
    object.
    """

    def test_a_table_reaches_a_javascript_node_as_before(self):
        from utk_curio.sandbox.util.js_inputs import to_js_value as _to_js_value

        frame = pd.DataFrame({
            "n": [1, 2, 3],
            "rate": [0.5, float("nan"), 2.0],
            "name": ["x", None, "z"],
            "payload": ['{"a": 1}', "[1, 2]", "plain"],
        })
        stored = parsers.load_artifact(parsers.save_to_duckdb(frame, "node-1"))
        for table in (frame, stored):
            self.assertEqual(
                json.dumps({"input_0": _to_js_value(table)}),
                json.dumps({"input_0": table.to_dict(orient="records")}),
            )
        sent = json.dumps({"input_0": _to_js_value(frame)})
        self.assertIn('"rate": NaN', sent)
        self.assertIn('"payload": "{\\"a\\": 1}"', sent)

    def test_a_geodataframe_reaches_a_javascript_node_as_before(self):
        import geopandas as gpd
        from shapely.geometry import Point

        from utk_curio.sandbox.util.js_inputs import to_js_value as _to_js_value

        frame = gpd.GeoDataFrame({
            "n": [1, 2],
            "rate": [0.5, float("nan")],
            "payload": ['{"a": 1}', "plain"],
            "geometry": [Point(0, 0), Point(1, 1)],
        }, crs="EPSG:4326")
        stored = parsers.load_artifact(parsers.save_to_duckdb(frame, "node-1"))
        for table in (frame, stored):
            self.assertEqual(
                json.dumps({"input_0": _to_js_value(table)}),
                json.dumps({"input_0": json.loads(table.to_json())}),
            )


def page_parse(body):
    """*body* as the page's ``JSON.parse`` reads it: it refuses ``NaN``,
    ``Infinity`` and ``-Infinity``, which Python's ``json.loads`` and the
    test client's ``get_json`` accept."""
    def refuse(token):
        raise ValueError(f"{token} is not JSON")

    return json.loads(body, parse_constant=refuse)


def keep_as_pandas_parquet(frame):
    """The id of an artifact row that holds *frame* as pandas' own Parquet
    bytes, in the row's blob, as an older writer kept a table. The reader
    still reads such a row (``load_from_duckdb``), and pandas' bytes keep
    dtypes and column labels that the current writer does not."""
    import io

    from utk_curio.sandbox.util.db import get_connection

    kept = io.BytesIO()
    frame.to_parquet(kept)
    art_id = parsers.save_to_duckdb(pd.DataFrame({"x": [1]}), "node-1")
    get_connection().execute(
        "UPDATE artifacts SET value_str = NULL, value_json = NULL, blob = ? WHERE id = ?",
        [kept.getvalue(), art_id],
    )
    return art_id


class NonFiniteCellsTest(ArrowRouteTestCase):
    """An infinite value on the JSON route, which the page reads with
    ``JSON.parse``. A population over an area of 0 is ``inf``, and the route
    sent it as a bare ``Infinity``: the page could not parse the body, so a
    Data Pool's preview, a chip's hover and a dashboard's rows failed. The
    route sends it as null, as it sends a NaN, and as the page reads the
    Arrow route's ``inf`` (``arrowEnvelope.ts``).
    """

    def density(self):
        frame = pd.DataFrame({"pop": [100, 50, 7], "area": [0.0, 2.0, 0.0]})
        frame["density"] = frame["pop"] / frame["area"] * [1, 1, -1]
        return frame

    def read(self, art_id, **query):
        response = self.client.get("/get", query_string={"fileName": art_id, **query})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return page_parse(response.get_data(as_text=True))

    def test_the_json_route_sends_an_infinite_cell_as_null(self):
        """On ``/get``, and on the preview reads of ``/get-preview``
        (``maxRows``), which keep their row cap."""
        art_id = parsers.save_to_duckdb(self.density(), "node-1")

        body = self.read(art_id)
        self.assertEqual(body["data"]["density"], [None, 25.0, None])
        self.assertEqual(body["data"]["pop"], [100, 50, 7])

        preview = self.read(art_id, maxRows=2)
        self.assertEqual(preview["data"]["density"], [None, 25.0])
        self.assertEqual(preview["data"]["pop"], [100, 50])
        self.assertEqual((preview["previewRows"], preview["totalRows"]), (2, 3))

    def test_the_arrow_route_keeps_the_infinity_the_page_reads_as_null(self):
        """The Arrow route carries ``inf`` as a double, and the page reads a
        number that is not finite as null (``arrowEnvelope.ts`` ``cell``):
        both routes give the page the same cells."""
        import pyarrow as pa

        art_id = parsers.save_to_duckdb(self.density(), "node-1")

        table = pa.ipc.open_stream(self.get(art_id).data).read_all()
        body = self.read(art_id)

        cells = table.column("density").to_pylist()
        self.assertEqual(cells, [float("inf"), 25.0, float("-inf")])
        self.assertEqual(
            [cell if pd.notna(cell) and abs(cell) != float("inf") else None for cell in cells],
            body["data"]["density"],
        )

    def test_an_infinite_value_inside_a_cell_goes_as_null(self):
        """In a list a cell holds. The text ``"Infinity"`` stays text."""
        frame = pd.DataFrame({"ratios": [[1.0, float("inf")], ["Infinity", float("-inf")]]})
        art_id = parsers.save_to_duckdb(frame, "node-1")

        body = self.read(art_id)

        self.assertEqual(body["data"]["ratios"], [[1.0, None], ["Infinity", None]])

    def test_the_arrow_route_sends_the_text_the_page_reads_as_those_cells(self):
        """The Arrow route sends a list cell as the text the store keeps,
        with a bare ``Infinity``, and names its column as one to decode. The
        page decodes each bare ``NaN`` and infinity as null
        (``arrowEnvelope.ts`` ``safeParse``, whose Jest test reads these
        texts), so a full read and a preview show the same cells."""
        import pyarrow as pa

        frame = pd.DataFrame({"ratios": [[1.0, float("inf")], ["Infinity", float("-inf")]]})
        art_id = parsers.save_to_duckdb(frame, "node-1")

        response = self.get(art_id)

        self.assertEqual(json.loads(response.headers["X-Curio-Encoded-Object-Columns"]), ["ratios"])
        table = pa.ipc.open_stream(response.data).read_all()
        self.assertEqual(
            table.column("ratios").to_pylist(), ['[1.0, Infinity]', '["Infinity", -Infinity]']
        )

    def test_a_geodataframes_infinite_property_goes_as_null(self):
        import geopandas as gpd
        from shapely.geometry import Point

        frame = gpd.GeoDataFrame({
            "density": [float("inf"), 1.0, float("-inf")],
            "geometry": [Point(0, 0), Point(1, 1), Point(2, 2)],
        }, crs="EPSG:4326")
        art_id = parsers.save_to_duckdb(frame, "node-1")

        for query, rows in (({}, 3), ({"maxRows": 2}, 2)):
            body = self.read(art_id, **query)
            self.assertEqual(
                [feature["properties"]["density"] for feature in body["data"]["features"]],
                [None, 1.0, None][:rows], query,
            )
            self.assertEqual(
                body["data"]["features"][1]["geometry"],
                {"type": "Point", "coordinates": [1.0, 1.0]}, query,
            )

    def test_a_geometry_with_an_infinite_coordinate_goes_as_null(self):
        """A geometry with an infinite coordinate is not valid GeoJSON, so
        it goes as null, in the active and in a secondary geometry column.
        The feature and its other properties stay, and ``parseInput`` reads
        the envelope back."""
        import geopandas as gpd
        from shapely.geometry import LineString, Point

        frame = gpd.GeoDataFrame({
            "n": [1, 2],
            "geometry": [Point(float("inf"), 0), Point(1, 1)],
            "path": gpd.GeoSeries([Point(2, 2), LineString([(0, 0), (float("-inf"), 1)])]),
        }, crs="EPSG:4326")
        art_id = parsers.save_to_duckdb(frame, "node-1")

        body = self.read(art_id)

        features = body["data"]["features"]
        self.assertEqual([feature["geometry"] for feature in features], [
            None, {"type": "Point", "coordinates": [1.0, 1.0]},
        ])
        self.assertEqual([feature["properties"] for feature in features], [
            {"n": 1, "path": {"type": "Point", "coordinates": [2.0, 2.0]}},
            {"n": 2, "path": None},
        ])
        back = parsers.parseInput(body)
        self.assertEqual(back["n"].tolist(), [1, 2])
        self.assertEqual(back.geometry.is_empty.tolist(), [False, False])
        self.assertEqual(back.geometry.isna().tolist(), [True, False])

    def test_a_geometry_in_any_column_with_an_infinite_coordinate_goes_as_null(self):
        """A shapely geometry in an ``object`` column, of a table or of a
        GeoDataFrame, and a secondary geometry column labelled with a
        number: each holds geometries, so one with an infinite coordinate
        goes as null, as in a geometry column labelled with text."""
        import geopandas as gpd
        from shapely.geometry import Point

        table = pd.DataFrame({
            "n": [1, 2],
            "where": pd.Series([Point(float("inf"), 0), Point(1, 1)], dtype=object),
        })

        sent = parsers.parseOutput(table)

        self.assertEqual(sent["data"]["where"], [None, {"type": "Point", "coordinates": [1.0, 1.0]}])

        frame = gpd.GeoDataFrame({
            "n": [1, 2],
            "geometry": [Point(0, 0), Point(1, 1)],
            "where": pd.Series([Point(float("inf"), 0), Point(3, 3)], dtype=object),
            5: gpd.GeoSeries([Point(2, 2), Point(float("-inf"), 1)]),
        }, crs="EPSG:4326")

        sent = parsers.parseOutput(frame)

        self.assertEqual([feature["properties"] for feature in sent["data"]["features"]], [
            {"n": 1, "where": None, "5": {"type": "Point", "coordinates": [2.0, 2.0]}},
            {"n": 2, "where": {"type": "Point", "coordinates": [3.0, 3.0]}, "5": None},
        ])

    def test_a_dict_kept_with_a_bare_infinity_goes_as_null(self):
        """A list or dict output kept before its writer scrubbed it
        (``_write_json_artifact``, 2026-06-23) holds a bare ``Infinity``,
        and the route sends a dict as it reads it."""
        import zlib

        art_id = parsers.save_to_duckdb({"best": 1.0, "rows": [1.0, 2.0]}, "node-1")
        path = parsers._resolve_stored_artifact_path(parsers._json_artifact_rel_path(art_id))
        self.assertTrue(path.is_file(), path)
        # What the writer kept before: json.dumps with allow_nan=True.
        path.write_bytes(zlib.compress(
            json.dumps({"best": float("inf"), "rows": [1.0, float("-inf")]}).encode("utf-8")
        ))

        body = self.read(art_id)

        self.assertEqual(body["data"], {"best": None, "rows": [1.0, None]})

    def test_a_kept_table_with_a_nan_column_label_still_reads(self):
        """pandas' own Parquet bytes keep a column label of NaN as a float.
        The route sends it under the name the page shows a label with no
        text as (``codec._stored_column_names``), ``C0``, on ``/get`` and
        with ``maxRows``."""
        art_id = keep_as_pandas_parquet(pd.DataFrame([[1, 2.0]], columns=[float("nan"), "a"]))

        for query, rows in (({}, [1]), ({"maxRows": 100}, [1]), ({"maxRows": 0}, [])):
            body = self.read(art_id, **query)
            self.assertEqual(list(body["data"]), ["C0", "a"], query)
            self.assertEqual(body["data"]["C0"], rows, query)

    def test_a_javascript_node_still_reads_an_infinity_as_infinity(self):
        """A JavaScript node gets its input as a JavaScript literal, where
        ``Infinity`` is a number (``js_wrapper.mjs``), so its value stays."""
        art_id = parsers.save_to_duckdb(self.density(), "node-1")

        seen = self.javascript_reads(
            "return input_0.map((row) => [row.density === Infinity, row.density === -Infinity]);",
            art_id,
        )

        self.assertEqual(seen, [[True, False], [False, False], [False, True]])


class GeometryOptInTest(ArrowRouteTestCase):
    def geo_frame(self):
        gpd = __import__("pytest").importorskip("geopandas")
        from shapely.geometry import Point

        return gpd.GeoDataFrame(
            {"n": [1, 2], "geometry": [Point(0, 0), Point(1, 1)]}, crs="EPSG:4326"
        )

    def test_a_geodataframe_is_refused_without_the_opt_in(self):
        """WKB where the client expects GeoJSON renders nothing, silently."""
        art_id = parsers.save_to_duckdb(self.geo_frame(), "node-1")
        response = self.get(art_id)
        self.assertEqual(response.status_code, 415)
        self.assertIn("X-Curio-Accept-Geometry", response.get_json()["message"])

    def test_the_opt_in_serves_it(self):
        art_id = parsers.save_to_duckdb(self.geo_frame(), "node-1")
        response = self.get(art_id, geometry=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Curio-Kind"], "geodataframe")

    def test_the_json_path_is_unaffected_by_the_gate(self):
        """The fallback every client has today must keep working."""
        art_id = parsers.save_to_duckdb(self.geo_frame(), "node-1")
        body = self.get(art_id, arrow=False).get_json()
        self.assertEqual(body["dataType"], "geodataframe")
        self.assertEqual(body["data"]["type"], "FeatureCollection")

    def test_a_dataframe_needs_no_opt_in(self):
        art_id = parsers.save_to_duckdb(self.frame(), "node-1")
        self.assertEqual(self.get(art_id).status_code, 200)


class FailedReadTest(ArrowRouteTestCase):
    def test_a_table_whose_file_could_not_be_read_is_answered_with_its_failure_and_id_alone(self):
        """A stored table whose file is gone answers 500 with the name of its
        failure and the artifact's id; the sandbox's log keeps the rest."""
        art_id = parsers.save_to_duckdb(self.frame(), "node-1")
        stored = parsers._resolve_stored_artifact_path(parsers._stored_artifact_rel_path(art_id))
        stored.unlink()

        response = self.get(art_id)
        body = response.get_json()

        self.assertEqual((response.status_code, sorted(body)), (500, ["error", "fileName"]), body)
        self.assertNotIn(str(stored.parent), response.get_data(as_text=True))


class ExposedHeadersTest(unittest.TestCase):
    """A header the browser cannot read may as well not have been sent.

    The canvas runs on a different origin from the backend, so every name the
    Arrow route can emit has to be in Access-Control-Expose-Headers. Without
    this test, adding a header to the route would go unreadable in the browser
    and the envelope would quietly lose a field.
    """

    def test_every_arrow_header_is_exposed_cross_origin(self):
        from utk_curio.backend.app import CORS_HEADERS

        exposed = {
            name.strip().lower()
            for name in CORS_HEADERS["Access-Control-Expose-Headers"].split(",")
        }
        missing = [h for h in ARROW_RESPONSE_HEADERS if h.lower() not in exposed]
        self.assertEqual(missing, [], f"not exposed cross-origin: {missing}")

    def test_the_index_level_headers_are_listed_and_exposed(self):
        """A table's index levels ride the Arrow route in two headers, which
        the page reads cross-origin (``arrowEnvelope.tableToEnvelope``)."""
        from utk_curio.backend.app import CORS_HEADERS

        exposed = {
            name.strip().lower()
            for name in CORS_HEADERS["Access-Control-Expose-Headers"].split(",")
        }
        for name in ("X-Curio-Index-Columns", "X-Curio-Resettable-Index-Columns"):
            self.assertIn(name, ARROW_RESPONSE_HEADERS)
            self.assertIn(name.lower(), exposed)


if __name__ == "__main__":
    unittest.main()
