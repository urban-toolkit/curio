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
        their cells (``worker._to_js_value``). ``json.dumps`` refused a date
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
        (``worker._to_js_value``), and a NaT as null. ``json.dumps`` refused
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


class JavaScriptInputTest(ArrowRouteTestCase):
    """What a JavaScript node gets of a table with no time, date or duration
    column is what it got before, to the byte: the inputs line of its script
    (``worker.run_js_script``). Its NaN stays a bare ``NaN``, and its
    JSON-looking text stays text, where the JSON route sends null and an
    object.
    """

    def test_a_table_reaches_a_javascript_node_as_before(self):
        from utk_curio.sandbox.app.worker import _to_js_value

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

        from utk_curio.sandbox.app.worker import _to_js_value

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


if __name__ == "__main__":
    unittest.main()
